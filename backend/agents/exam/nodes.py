"""Grading tracks and public graph node imports."""

import asyncio
import json
import re

from langchain_core.messages import HumanMessage, SystemMessage

from backend.agents.exam.state import ExamState, SubjectiveReviewResult, WeakPointsReport
from backend.agents.exam.prompts import (
    SYSTEM_PROMPT,
    SUBJECTIVE_REVIEW_PROMPT,
    SUBJECTIVE_THINK_PROMPT,
    CODE_REVIEW_PROMPT,
    WEAK_POINTS_ANALYSIS_PROMPT,
)
from backend.core.llm_factory import get_llm, get_structured_llm
from backend.core.logger import get_logger
from backend.agents.exam.parsing import (
    ExamAnswerUnreadable,
    parse_word_node,
    load_questions_meta_node,
    _sync_parse_word,
)
from backend.agents.exam.publication import (
    store_pending_review,
    notify_teacher_node,
    teacher_review_node,
    apply_teacher_decision_node,
    publish_results_node,
    publish_results,
    _published_weak_points,
)


logger = get_logger(__name__)


def _get_message_content(msg) -> str:
    """统一获取消息文本内容（兼容 text 属性和 content 属性）"""
    if hasattr(msg, "text") and not callable(getattr(msg, "text", None)):
        return msg.text
    if isinstance(msg.content, str):
        return msg.content
    return str(msg.content)


_JUDGE_TRUE = {"对", "正确", "是", "TRUE", "T", "YES", "Y", "√", "✔"}
_JUDGE_FALSE = {"错", "错误", "否", "FALSE", "F", "NO", "N", "×", "✘"}


def _normalize_answer(answer: str, question_type: str = "") -> str:
    """
    标准化答案字符串，消除大小写/空格/标点差异，使多选题选项顺序无关，
    并兼容判断题的常见正误写法。
    """
    cleaned = re.sub(r"[\s,，、;；]+", "", answer.upper())
    if question_type == "judge" or cleaned in _JUDGE_TRUE or cleaned in _JUDGE_FALSE:
        if cleaned in _JUDGE_TRUE:
            return "T"
        if cleaned in _JUDGE_FALSE:
            return "F"
    return "".join(sorted(cleaned))


async def _run_objective_track(questions: list[dict]) -> list[dict]:
    """
    客观题规则批改。虽然声明为 async，内部没有 await，
    但保持 async 统一接口方便在 asyncio.gather 中与其他两轨并行。
    """
    results = []
    for q in questions:
        q_type = q.get("question_type", "")
        student_ans = _normalize_answer(q["student_answer"], q_type)
        correct_ans = _normalize_answer(q["correct_answer"], q_type)
        is_correct  = (student_ans == correct_ans)

        results.append({
            "question_id":    q["question_id"],
            "question_no":    q["question_no"],
            "question_type":  q["question_type"],
            "knowledge_tag":  q.get("knowledge_tag", ""),
            "content":        q.get("content", ""),
            "student_answer": q["student_answer"],
            "correct_answer": q["correct_answer"],
            "is_correct":     is_correct,
            "score":          q["full_score"] if is_correct else 0,
            "full_score":     q["full_score"],
            "needs_review":   False,          # 客观题不需要教师复核
            "ai_feedback":    "正确" if is_correct else f"正确答案：{q['correct_answer']}",
        })

    return results


# backend/agents/exam/nodes.py（接 6.5）

# ── 第二轨：LLM 语义评分（简答题）────────────────────────────

async def _review_one_subjective(q: dict) -> dict:
    """批改单道简答题，两步流程：先 Think Tool 推理，再结构化评分。"""
    # 构造得分点描述文本
    scoring_points_text = "\n".join([
        f"  {i + 1}. [{sp['score']}分] {sp['desc']}"
        for i, sp in enumerate(q["scoring_points"])
    ]) or "  （无预设得分点，请综合评分）"
    # print(f' scoring_points_text: {scoring_points_text}')
    student_answer_text = q["student_answer"] or "（学员未作答）"

    # ── 第一步：Think Tool 推理分析 ───────────────────────────
    reasoning_trace = ""
    try:
        think_prompt = SUBJECTIVE_THINK_PROMPT.format(
            question_content=q["content"],
            scoring_points=scoring_points_text,
            student_answer=student_answer_text,
        )
        think_llm  = get_llm("exam_subjective", temperature=0)
        think_resp = await think_llm.ainvoke([HumanMessage(content=think_prompt)])
        reasoning_trace = _get_message_content(think_resp).strip()
        logger.debug("subjective_think.done", question_no=q.get("question_no"))
    except Exception as e:
        # 推理失败不影响主评分，降级为直接评分
        logger.warning("subjective_think.failed", error=str(e))
    # print(f' reasoning_trace: {reasoning_trace}')
    # ── 第二步：结构化评分（附带推理结论）────────────────────
    think_context = (
        f"\n\n【批改前分析】\n{reasoning_trace}" if reasoning_trace else ""
    )
    review_prompt = SUBJECTIVE_REVIEW_PROMPT.format(
        question_content=q["content"],
        scoring_points=scoring_points_text,
        full_score=q["full_score"],
        student_answer=student_answer_text,
    ) + think_context

    structured_llm = get_structured_llm("exam_subjective", SubjectiveReviewResult)
    result: SubjectiveReviewResult = await structured_llm.ainvoke([
        SystemMessage(content=SYSTEM_PROMPT),
        HumanMessage(content=review_prompt),
    ])
    full_score = q["full_score"]
    clamped_score = max(0, min(result.total_score, full_score))
    return {
        "question_id":    q["question_id"],
        "question_no":    q["question_no"],
        "question_type":  "short_answer",
        "knowledge_tag":  q.get("knowledge_tag", ""),
        "content":        q.get("content", ""),
        "student_answer": q["student_answer"],
        "correct_answer": q.get("correct_answer", ""),
        "score":          clamped_score,
        "full_score":     full_score,
        "needs_review":   result.confidence < 0.7,   # 低把握度标记教师复核
        "confidence":     result.confidence,
        "ai_feedback":    result.overall_comment,
        "point_results":  [p.model_dump() for p in result.point_results],
    }

async def _run_subjective_track(questions: list[dict]) -> list[dict]:
    """
    简答题批改，每 3 题一组并行处理。

    并行策略：
        把 N 道简答题切成 ⌈N/3⌉ 个组，组内 asyncio.gather 并行，
        组间顺序执行。目的是避免同时发起几十个 LLM 请求导致 API 限速。
    """
    if not questions:
        return []

    GROUP_SIZE = 3
    groups = [questions[i:i + GROUP_SIZE] for i in range(0, len(questions), GROUP_SIZE)]
    all_results = []
    for group in groups:
        group_results = await asyncio.gather(
            *[_review_one_subjective(q) for q in group],
            return_exceptions=True,
        )
        for q, result in zip(group, group_results):
            if isinstance(result, Exception):
                # 单题失败降级：标记 needs_review=True，不阻断整批
                logger.warning(
                    "subjective_track.question_failed",
                    question_id=q["question_id"],
                    error=str(result),
                )
                all_results.append({
                    "question_id":    q["question_id"],
                    "question_no":    q["question_no"],
                    "question_type":  "short_answer",
                    "knowledge_tag":  q.get("knowledge_tag", ""),
                    "content":        q.get("content", ""),
                    "student_answer": q["student_answer"],
                    "score":          0,
                    "full_score":     q["full_score"],
                    "needs_review":   True,
                    "requires_manual_score": True,
                    "confidence":     0.0,
                    "ai_feedback":    "AI 评分失败，已标记需教师人工批改",
                    "point_results":  [],
                })
            else:
                all_results.append(result)

    return all_results

# backend/agents/exam/nodes.py（接 6.6）

# ── 第三轨：LLM（代码题）────────────────────────────
# backend/agents/exam/nodes.py（接 6.6）

async def _run_code_track(questions: list[dict]) -> list[dict]:
    """
    代码题批改入口：顺序逐题批改（代码题一般数量少，不必并行）。

    参数 questions：本卷里所有「代码题」的合并题目字典列表（来自合并结果，
                    已按题型筛选，这里只会收到 question_type == "code" 的题）。
    返回：每道代码题的批改结果字典组成的列表。
    """
    if not questions:                       # 没有代码题（空列表）
        return []                           # 直接返回空，省去后续循环
    results = []                            # 收集每道题的批改结果
    for q in questions:                     # 逐道代码题处理
        try:
            results.append(await _review_one_code(q))
        except Exception as exc:
            logger.warning("code_track.question_failed", question_id=q["question_id"], error=str(exc))
            # 汇总时保留题目并要求教师评分。
    return results                          # 返回全部代码题的批改结果


async def _review_one_code(q: dict) -> dict:
    """
    批改「单道代码题」：交给大模型综合评估功能正确性 + 代码质量。

    参数 q：一道代码题的「合并题目字典」（就是 6.4 load_questions_meta_node 产出的那种），
            本函数会读取它的下列键：
        q["question_id"]     题目 ID（str），原样写进批改结果，方便回填数据库
        q["question_no"]     题号（int）
        q["content"]         题目内容（str），喂给 LLM 当评分依据
        q["student_answer"]  学员提交的代码（str）
        q["correct_answer"]  标准答案（str）：这道题的「满分参考实现」，给 LLM 当对照标杆
        q["full_score"]      该题满分（int）
        q["knowledge_tag"]   知识点标签（str，可能缺省，用 .get 兜底）
    返回：一道代码题的批改结果字典（含 score / confidence / needs_review / quality_feedback 等）。
    """
    student_code       = q["student_answer"]                # 取出学员代码
    reference_solution = q.get("correct_answer", "") or ""  # 取出参考实现（缺省给空串）

    # 交给大模型评分：返回（逐条评语, 得分, 把握度）三元组
    feedback, score, confidence = await _llm_code_review(
        question_content=q["content"],          # 题目内容
        student_code=student_code,              # 学员代码
        full_score=q["full_score"],             # 该题满分（评分上限）
        reference_solution=reference_solution,  # 参考实现（对照标杆）
    )
    # ── 组装批改结果字典返回 ───────────────────────────────────
    return {
        "question_id":      q["question_id"],           # 题目 ID
        "question_no":      q["question_no"],           # 题号
        "question_type":    "code",                     # 题型固定 code
        "knowledge_tag":    q.get("knowledge_tag", ""), # 知识点（缺省空串）
        "content":          q.get("content", ""),       # 题目内容（缺省空串）
        "student_answer":   student_code,               # 学员代码
        "correct_answer":   reference_solution,         # 参考实现（供教师复核对照）
        "score":            score,                      # 本题最终得分（0~full_score）
        "full_score":       q["full_score"],            # 本题满分
        "confidence":       confidence,                 # LLM 评分把握度（0~1）
        "needs_review":     confidence < 0.7,           # 把握度低于 0.7 → 标记教师复核
        "sandbox_skipped":  True,                       # 代码轨走 LLM 语义评分，未运行沙箱测试
        "quality_feedback": feedback,                   # LLM 逐条评语（list[str]，下游会用到）
        "ai_feedback":      "\n".join(feedback),        # 评语拼成单个字符串，方便展示
    }


async def _llm_code_review(
    question_content:   str,        # 题目内容
    student_code:       str,        # 学员代码
    full_score:         int,        # 该题满分（评分上限）
    reference_solution: str = "",   # 参考实现（默认空串）
) -> tuple[list[str], int, float]:
    """
    大模型综合评估代码：功能正确性 + 代码质量。

    返回一个三元组 (feedback, score, confidence)：
        feedback：  list[str]，逐条评语（功能正确性 + 四个质量维度）
        score：     int，得分，范围 0 ~ full_score
        confidence：float，LLM 自报的评分把握度，范围 0 ~ 1（越不确定越低）
    """
    # 用模板拼出完整 Prompt（把题目 / 参考实现 / 学员代码 / 满分填进去）
    prompt = CODE_REVIEW_PROMPT.format(
        question=question_content,                                  # {question}
        reference_solution=reference_solution or "（无参考实现，仅按代码本身评估）",  # {reference_solution}，没有就填兜底语
        code=student_code or "（未提交代码）",                       # {code}，没提交就填兜底语
        full_score=full_score,                                      # {full_score}：满分制
    )

    llm      = get_llm("exam_code")             # 从 llm_factory 取「代码评估」用的模型实例
    response = await llm.ainvoke([              # 异步调用大模型
        SystemMessage(content=SYSTEM_PROMPT),   # 系统提示（统一人设/规则）
        HumanMessage(content=prompt),           # 把上面拼好的 Prompt 作为用户消息
    ])

    # 取出回复纯文本，并去掉模型可能多带的 ```json 代码围栏，方便 json.loads
    raw = _get_message_content(response).strip().replace("```json", "").replace("```", "").strip()
    try:                                        # 解析可能失败，包 try
        data       = json.loads(raw)            # 把回复解析成字典
        feedback   = data.get("feedback", [])   # 取逐条评语列表（缺省空列表）
        score      = max(0, min(int(data["score"]), full_score))  # 取分数，封顶到满分
        confidence = float(data.get("confidence", 0))            # 取把握度（缺省 0）
    except (ValueError, TypeError, KeyError) as exc:
        raise ValueError("代码题评分结果无法解析") from exc

    return feedback, score, confidence          # 返回（评语列表, 得分, 把握度）

# ──────────────────────────────────────────────────────────────
# 节点3：run_three_tracks — 三轨并行批改
# ──────────────────────────────────────────────────────────────

async def run_three_tracks_node(state: ExamState) -> dict:
    """
    三轨并行批改节点。

    读取 state：
        state["parsed_questions"]  6.4 合并好的完整题目列表（含 question_type）
    返回（会被 LangGraph 合并进 state）：
        objective_results / subjective_results / code_results  三轨各自的批改结果列表

    三轨：
        第一轨：规则引擎（客观题：单选/多选/判断）
        第二轨：LLM 语义评分（简答题，按 3 题一组并行）
        第三轨：大模型代码评估（代码题，顺序执行）

    asyncio.gather(return_exceptions=True)：
        某一轨抛异常不会中断其他轨，异常作为返回值处理；失败的轨结果置为空列表。
    """
    questions = state["parsed_questions"]  # 取出合并好的题目列表

    # 按题型把题目分成三组，分别喂给三条轨
    objective_qs = [q for q in questions if q["question_type"] in  # 客观题：单选/多选/判断
                    ("single_choice", "multi_choice", "judge")]
    subjective_qs = [q for q in questions if q["question_type"] == "short_answer"]  # 简答题
    code_qs = [q for q in questions if q["question_type"] == "code"]  # 代码题

    logger.info(  # 记一条日志：三轨各有多少题
        "three_tracks.start",
        objective=len(objective_qs),
        subjective=len(subjective_qs),
        code=len(code_qs),
    )

    # 三轨并行启动：gather 同时跑三个协程，任何一轨失败不影响其他轨
    raw = await asyncio.gather(
        _run_objective_track(objective_qs),  # 第一轨
        _run_subjective_track(subjective_qs),  # 第二轨
        _run_code_track(code_qs),  # 第三轨
        return_exceptions=True,  # 某轨抛异常→该位置返回异常对象而非崩溃
    )

    # 逐轨取结果：是异常就退化成空列表，正常就用返回值
    objective_results = raw[0] if not isinstance(raw[0], Exception) else []
    subjective_results = raw[1] if not isinstance(raw[1], Exception) else []
    code_results = raw[2] if not isinstance(raw[2], Exception) else []

    # 把失败的轨记到错误日志（不影响其余两轨的正常流程）
    for name, exc in zip(["objective", "subjective", "code"], raw):  # 轨名与返回值配对
        if isinstance(exc, Exception):  # 这一轨失败了
            logger.error(f"three_tracks.{name}_failed", error=str(exc))

    logger.info(  # 记一条日志：三轨各完成多少题
        "three_tracks.done",
        objective_done=len(objective_results),
        subjective_done=len(subjective_results),
        code_done=len(code_results),
    )

    return {  # 返回三轨结果，写回 state
        "objective_results": objective_results,
        "subjective_results": subjective_results,
        "code_results": code_results,
    }

# ──────────────────────────────────────────────────────────────
# 节点4：aggregate_results — 汇总预批改结果
# ──────────────────────────────────────────────────────────────

async def aggregate_results_node(state: ExamState) -> dict:
    """
    汇总节点：合并三轨结果，按题号排序，计算总分和需复核题数。

    读取 state：
        state["objective_results"] / ["subjective_results"] / ["code_results"]  三轨结果
    返回：
        pre_review_summary  一个汇总字典（总分/满分/得分率/需复核数/逐题列表），
                            它是后续 HitL展示给教师的核心数据结构。
    """
    all_results = (                                     # 三轨结果拼成一个大列表
        state.get("objective_results", [])             # 客观题结果（缺省空列表）
        + state.get("subjective_results", [])          # 简答题结果
        + state.get("code_results", [])                # 代码题结果
    )
    by_id = {result["question_id"]: result for result in all_results}
    questions = state["parsed_questions"]
    if not questions:
        raise ValueError("试卷没有可批改的题目")
    all_results = []
    for question in sorted(questions, key=lambda item: item["question_no"]):
        result = by_id.get(question["question_id"])
        if result is None:
            result = {
                **question,
                "score": 0,
                "needs_review": True,
                "requires_manual_score": True,
                "ai_feedback": "AI 批改失败，请教师录入分数。",
            }
        all_results.append({**result, "full_score": question["full_score"]})
    total_score        = sum(r.get("score", 0) for r in all_results)       # 累加每题得分 = 总分
    full_score         = sum(r.get("full_score", 0) for r in all_results)  # 累加每题满分 = 总满分
    score_rate         = round(total_score / full_score, 4) if full_score > 0 else 0.0  # 得分率（防除零）
    needs_review_count = sum(1 for r in all_results if r.get("needs_review", False))     # 统计需复核的题数

    summary = {                                         # 组装汇总字典
        "total_score":        total_score,              # 总分
        "full_score":         full_score,               # 总满分
        "score_rate":         score_rate,               # 得分率
        "needs_review_count": needs_review_count,       # 需复核题数
        "by_question":        all_results,              # 逐题结果（已按题号排好序）
    }

    logger.info(                                        # 记一条汇总日志
        "aggregate_results.done",
        total_score=total_score, full_score=full_score,
        score_rate=score_rate, needs_review=needs_review_count,
    )

    return {"pre_review_summary": summary}              # 返回汇总，写回 state
# ──────────────────────────────────────────────────────────────
# 节点5：analyze_weak_points — 知识薄弱点分析
# ──────────────────────────────────────────────────────────────

async def analyze_weak_points_node(state: ExamState) -> dict:
    """
    知识薄弱点分析节点。

    读取 state：
        state["pre_review_summary"]["by_question"]  逐题批改结果（来自批改汇总）
        state["submission_id"]                      提交记录 ID（仅用于日志）
    返回：
        weak_points          薄弱知识点列表（每个含 tag/wrong_count/question_nos/suggestion）
        weak_points_summary  整体评价文字

    两条路径：
        路径1：有 knowledge_tag 的失分题 → 按标签直接聚合（规则，不用 LLM）
        路径2：失分题整体交 LLM → 推断无标签题的知识点 + 为各薄弱点生成复习建议
    两路合并去重，按 wrong_count 降序排列。
    """
    all_results = state.get("pre_review_summary", {}).get("by_question", [])  # 取逐题结果

    if any(result.get("requires_manual_score") for result in all_results):
        return {
            "weak_points": [],
            "weak_points_summary": "部分题目由教师人工评分，本次未生成 AI 薄弱点分析。",
        }

    # 收集失分题（得分 < 满分就算失分，满分题不算薄弱）
    wrong_questions = [
        r for r in all_results
        if r.get("score", 0) < r.get("full_score", 1)
    ]
    # print(f'wrong_questions: {wrong_questions}')
    if not wrong_questions:                             # 全部答对：没有薄弱点
        # logger.info("analyze_weak_points.no_wrong_questions", submission_id=state["submission_id"])
        return {
            "weak_points":         [],                  # 空薄弱点列表
            "weak_points_summary": "本次试卷全部答对，表现优秀！",
        }
    # ── 路径1：有标签 → 按 knowledge_tag 直接聚合 ─────────────────
    tagged   = [r for r in wrong_questions if r.get("knowledge_tag")]      # 有知识点标签的失分题
    untagged = [r for r in wrong_questions if not r.get("knowledge_tag")]  # 没有标签的失分题

    tagged_weak: dict[str, dict] = {}                   # 标签 → 聚合结果
    for r in tagged:                                    # 逐道有标签的失分题
        tag = r["knowledge_tag"]                        # 这道题的知识点
        if tag not in tagged_weak:                      # 第一次见这个标签：建一个空聚合项
            tagged_weak[tag] = {
                "tag":          tag,
                "wrong_count":  0,                      # 该知识点错题数
                "total_count":  0,                      # 该知识点涉及题数
                "question_nos": [],                     # 涉及的题号
                "suggestion":   "",                     # 复习建议（稍后由 LLM 补）
            }
        tagged_weak[tag]["wrong_count"]  += 1           # 错题数 +1
        tagged_weak[tag]["total_count"]  += 1           # 题数 +1
        tagged_weak[tag]["question_nos"].append(r["question_no"])  # 记下题号

    # ── 路径2：失分题整体交 LLM（推断知识点 + 生成 suggestion / summary）──
    llm_weak_points: list[dict] = []                    # LLM 给出的薄弱点列表
    llm_summary = ""                                    # LLM 给出的整体评价

    questions_for_llm = tagged + untagged               # 全部失分题都给 LLM（有标签的也要 LLM 补建议）
    if questions_for_llm:                               # 有失分题才调 LLM
        wrong_desc = "\n".join([                        # 把失分题拼成给 LLM 看的描述文本
            f"第{r['question_no']}题（{r['question_type']}，{r['score']}/{r['full_score']}分）："
            f"\n  题目：{r.get('content', r.get('ai_feedback', ''))[:200]}"   # 题目（截断 200 字）
            f"\n  AI反馈：{r.get('ai_feedback', '')[:150]}"                    # AI 反馈（截断 150 字）
            for r in questions_for_llm
        ])

        prompt = WEAK_POINTS_ANALYSIS_PROMPT.format(wrong_questions=wrong_desc)  # 拼 Prompt
        try:                                            # LLM 获取或调用可能失败，包 try
            structured_llm = get_structured_llm("exam_subjective", WeakPointsReport)     # 结构化输出模型
            report: WeakPointsReport = await structured_llm.ainvoke([   # 调用 → 得到 WeakPointsReport
                SystemMessage(content=SYSTEM_PROMPT),
                HumanMessage(content=prompt),
            ])
            llm_weak_points = [wp.model_dump() for wp in report.weak_points]  # 转成 dict 列表
            llm_summary     = report.overall_summary    # 整体评价
        except Exception as e:                          # LLM 失败：降级，不崩
            logger.warning("analyze_weak_points.llm_failed", error=str(e))
            llm_summary = "薄弱点分析失败，请教师根据错题情况人工判断。"

    # ── 合并两路结果，去重 ────────────────────────────────────
    # 优先用规则聚合的结果（准确），LLM 只负责补 suggestion 和无标签题的知识点。
    merged_tags       = set(tagged_weak.keys())         # 已被规则聚合的标签集合
    final_weak_points = []                              # 最终薄弱点列表

    for llm_wp in llm_weak_points:                      # 遍历 LLM 给的每个薄弱点
        tag = llm_wp.get("tag", "")
        if tag in tagged_weak:                          # 这个标签规则已聚合 → 只取 LLM 的建议
            tagged_weak[tag]["suggestion"] = llm_wp.get("suggestion", "")
        elif tag not in merged_tags:                    # 纯 LLM 推断出的新知识点（无标签题）
            final_weak_points.append(llm_wp)            # 直接收入
            merged_tags.add(tag)

    # 规则聚合的结果（已补上 suggestion）也加入最终列表
    for wp in tagged_weak.values():
        if not wp["suggestion"]:                        # LLM 没给建议时给个兜底建议
            wp["suggestion"] = f"建议重点复习 {wp['tag']} 相关知识点。"
        final_weak_points.append(wp)

    # 按 wrong_count 降序排（错得最多的知识点排最前）
    final_weak_points.sort(key=lambda x: x.get("wrong_count", 0), reverse=True)

    logger.info(                                        # 记一条日志
        "analyze_weak_points.done",
        # submission_id=state["submission_id"],
        weak_count=len(final_weak_points),
    )

    return {                                            # 返回薄弱点 + 整体评价，写回 state
        "weak_points":         final_weak_points,
        "weak_points_summary": llm_summary or "已完成薄弱点分析，请查看详情。",
    }
# backend/agents/exam/nodes.py（接 6.8）


if __name__ == '__main__':
    import asyncio
    async def _run_all():
        state = {"word_file_path": "./student_answer.docx"}
        results = await parse_word_node(state)
        results["exam_id"] = "e0000001-0000-0000-0000-000000000001"
        merge_results = await load_questions_meta_node(results)
        all_results1 = await run_three_tracks_node(merge_results)
        all_results2 = await aggregate_results_node(all_results1)
        all_results3 = await analyze_weak_points_node(all_results2)
        print(f'all_results3:{all_results3}')
        return all_results3
    asyncio.run(_run_all())
