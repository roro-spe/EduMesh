"""Read Word answers and pair them with the current exam's question metadata."""

import asyncio
import re
from io import BytesIO

from sqlalchemy import text

from backend.agents.exam.state import ExamState
from backend.core.logger import get_logger
from backend.dependencies import AsyncSessionLocal


logger = get_logger(__name__)


def _chinese_to_int(s: str) -> int:
    """转换阿拉伯数字及常用中文题号。"""
    cn_map = {"一": 1, "二": 2, "三": 3, "四": 4, "五": 5,
              "六": 6, "七": 7, "八": 8, "九": 9, "十": 10}
    try:
        return int(s)
    except ValueError:
        if s in cn_map:
            return cn_map[s]
        tens, sep, units = s.partition("十")
        if sep and (not tens or tens in cn_map) and (not units or units in cn_map):
            return cn_map.get(tens, 1) * 10 + cn_map.get(units, 0)
        raise ExamAnswerUnreadable("存在无法识别的题号，请使用阿拉伯数字后重新上传。")


# ──────────────────────────────────────────────────────────────
# 节点1：parse_word — 解析学员作答 Word 文件
# ──────────────────────────────────────────────────────────────

class ExamAnswerUnreadable(ValueError):
    """The uploaded document cannot be graded safely."""


_UNREADABLE_ANSWER_MESSAGE = "未能识别有效作答，请核对试卷题号和答案后重新上传。"
_SECTION_HEADER = re.compile(
    r"^[一二三四五六七八九十]+\s*[、.．]\s*(?:单选|多选|不定项|选择|判断|填空|简答|问答|论述|分析|计算|编程|代码|综合|客观|主观)",
)
_QUESTION_HEADER = re.compile(
    r"^(?:第?\s*[一二三四五六七八九十\d]+\s*(?:[题、。]|\.(?!\d))|Q\.?\s*\d+\b|题目\s*\d+)",
    re.IGNORECASE,
)
_ANSWER_PREFIX = re.compile(r"^(?:答\s*[：:]|Answer\s*:)", re.IGNORECASE)
_INLINE_ANSWER = re.compile(r"(?<![参解])(?:答\s*[：:]|\bAnswer\s*:)", re.IGNORECASE)


def _word_lines(container, *, answer_cell=False):
    """Yield Word lines in document order. Visit merged cells once."""
    from docx.text.paragraph import Paragraph

    for block in container.iter_inner_content():
        if isinstance(block, Paragraph):
            yield from ((line, answer_cell) for line in block.text.split("\n"))
        else:
            visited = set()
            rows = block.rows
            column_labels = [cell.text.strip() for cell in rows[0].cells] if rows else []
            answer_column = next((i for i, label in enumerate(column_labels)
                                  if label in {"答案", "作答", "学生答案", "学生作答", "学员作答"}), None)
            numbered_table = bool(column_labels and column_labels[0] == "题号" and answer_column not in (None, 0))
            for row_number, row in enumerate(rows):
                if numbered_table and row_number == 0:
                    continue
                for column, cell in enumerate(row.cells):
                    if cell._tc in visited:
                        continue
                    visited.add(cell._tc)
                    if numbered_table and column == 0 and re.fullmatch(r"[一二三四五六七八九十\d]+", cell.text.strip()):
                        yield f"第{cell.text.strip()}题", False
                    elif not numbered_table or column in (0, answer_column):
                        yield from _word_lines(cell, answer_cell=answer_cell or numbered_table and column == answer_column)


def _sync_parse_word(word_path: str | BytesIO) -> list:
    from docx import Document

    parsed = []
    question = None
    seen_numbers = set()
    answer_lines = []
    code_lines = []
    in_code = False
    has_code = False

    def finish_question():
        if question is None:
            return
        if in_code:
            raise ExamAnswerUnreadable("代码块未闭合，请检查代码围栏后重新上传。")
        lines = code_lines if has_code else answer_lines
        question["student_answer"] = "\n".join(lines).strip("\n")
        if has_code:
            question["is_code"] = True
        parsed.append(question)

    for line, answer_cell in _word_lines(Document(word_path)):
        stripped = line.strip()
        if in_code:
            if stripped == '```':
                in_code = False
            else:
                code_lines.append(line)
            continue

        if not answer_cell and _SECTION_HEADER.match(stripped):
            continue

        header = None if answer_cell else _QUESTION_HEADER.match(stripped)
        if header:
            finish_question()
            number = _chinese_to_int(re.search(r"[一二三四五六七八九十\d]+", header.group()).group())
            if number in seen_numbers:
                raise ExamAnswerUnreadable("答卷含重复题号，请核对后重新上传。")
            seen_numbers.add(number)
            question = {"question_no": number, "header_text": stripped, "student_answer": ""}
            answer_lines = []
            code_lines = []
            has_code = False
            inline = _INLINE_ANSWER.search(stripped, header.end())
            if inline and stripped[inline.end():].strip():
                answer_lines.append(stripped[inline.end():].lstrip())
            continue

        if question is None:
            continue
        if stripped.startswith('```'):
            in_code = has_code = True
            continue
        if stripped.startswith(("作答区", "请在此处")):
            continue
        answer_prefix = _ANSWER_PREFIX.match(stripped)
        if answer_prefix:
            after_prefix = stripped[answer_prefix.end():].lstrip()
            if after_prefix:
                answer_lines.append(after_prefix)
        elif stripped or answer_lines:
            answer_lines.append(line.rstrip())

    finish_question()
    return parsed


async def parse_word_node(state: ExamState) -> dict:
    """
    解析学员提交的 Word 试卷文件，提取各题作答内容。

    python-docx 内部有文件 I/O（打开 .docx zip）和 XML 解析（ElementTree），
    两者都是同步阻塞操作，不能直接在 async 函数里调用。
    用 asyncio.to_thread 放入默认线程池，asyncio 事件循环继续处理
    其他协程，线程完成后 await 恢复。
    """
    word_path = state.get("word_file_path")
    payload = state.get("word_bytes")
    source = BytesIO(payload) if payload is not None else word_path

    try:
        parsed_questions = await asyncio.to_thread(_sync_parse_word, source)
    except ExamAnswerUnreadable:
        raise
    except Exception as exc:
        raise ExamAnswerUnreadable(_UNREADABLE_ANSWER_MESSAGE) from exc
    if not any(item["student_answer"].strip() for item in parsed_questions):
        raise ExamAnswerUnreadable(_UNREADABLE_ANSWER_MESSAGE)
    logger.info("parse_word.done", submission_id=state.get("submission_id"), questions_found=len(parsed_questions))
    return {"parsed_questions": parsed_questions}


# backend/agents/exam/nodes.py（接 6.3）

# ──────────────────────────────────────────────────────────────
# 节点2：load_questions_meta — 加载试卷题目元数据
# ──────────────────────────────────────────────────────────────

async def load_questions_meta_node(state: ExamState) -> dict:
    """
    从数据库加载试卷的完整题目元数据（含标准答案、得分点、知识点标签），
    与解析出的学员答案合并，覆盖写入 parsed_questions。
    """
    exam_id = state["exam_id"]
    parsed  = state["parsed_questions"]   # parse_word_node 的输出

    async with AsyncSessionLocal() as session:
        # ── ① 加载题目列表 ──────────────────────────────────────
        tenant_id = state.get("tenant_id")
        query = """
            SELECT id, question_no, question_type, content,
                   correct_answer, score, knowledge_tag
            FROM questions
            WHERE exam_id = :exam_id
        """
        query_params = {"exam_id": exam_id}
        if tenant_id:
            query += " AND tenant_id = :tenant_id"
            query_params["tenant_id"] = tenant_id
        query += " ORDER BY question_no"
        result = await session.execute(text(query), query_params)
        # print(f'result1111: {result}')
        questions = result.mappings().all()
        answered = {item["question_no"] for item in parsed if item["student_answer"].strip()}
        expected = {question["question_no"] for question in questions}
        if not answered or answered - expected:
            raise ExamAnswerUnreadable(_UNREADABLE_ANSWER_MESSAGE)
        # print(f'questions: {questions}')
        # print(f'questions: {len(questions)}')
        # ── ② 加载得分点（仅简答题有）──────────────────────────
        question_ids = [str(q["id"]) for q in questions]
        scoring_points_rows = []
        if question_ids:
            # 动态构造 IN 子句（避免 asyncpg 的 ANY(:qids::uuid[]) 类型不兼容问题）
            param_names = [f":qid_{i}" for i in range(len(question_ids))]
            # print(f'param_names: {param_names}')
            qid_params  = {f"qid_{i}": qid for i, qid in enumerate(question_ids)}
            # print(f'qid_params: {qid_params}')

            sp_result = await session.execute(
                text(f"""
                    SELECT id, question_id, point_desc, point_score
                    FROM scoring_points
                    WHERE question_id IN ({", ".join(param_names)})
                      AND is_active = TRUE
                    ORDER BY question_id, id
                """),
                qid_params,
            )
            scoring_points_rows = sp_result.mappings().all()
        # print(f'scoring_points_rows: {scoring_points_rows}')


    # ── ③ 按 question_id 聚合得分点 ─────────────────────────────
    sp_by_question: dict[str, list] = {}
    for sp in scoring_points_rows:
        qid = str(sp["question_id"])
        #if qid not in sp_by_question:sp_by_question[qid] = []sp_by_question[qid].append({...})
        sp_by_question.setdefault(qid, []).append({
            "id":    str(sp["id"]),
            "desc":  sp["point_desc"],
            "score": sp["point_score"],
        })
    # print(f'sp_by_question: {sp_by_question}')

    # ── ④ 以 DB 题目为主，合并解析结果 ─────────────────────────
    parsed_by_no = {p["question_no"]: p for p in parsed}
    merged_questions = []

    for q in questions:
        q_no = q["question_no"]
        merged_questions.append({
            "question_id":    str(q["id"]),
            "question_no":    q_no,
            "question_type":  q["question_type"],
            "content":        q["content"],
            "student_answer": parsed_by_no.get(q_no, {}).get("student_answer", ""),
            "correct_answer": q["correct_answer"] or "",
            "scoring_points": sp_by_question.get(str(q["id"]), []),
            "full_score":     q["score"],
            "knowledge_tag":  q["knowledge_tag"] or "",
        })

    logger.info(
        "load_questions_meta.done",
        exam_id=exam_id,
        total_questions=len(merged_questions),
    )

    return {"parsed_questions": merged_questions}
