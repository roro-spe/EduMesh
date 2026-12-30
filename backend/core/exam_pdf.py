"""Extract numbered questions from PDF text while leaving uncertain fields for review."""

import re
from dataclasses import dataclass, field

import fitz


_NUMBER = re.compile(
    r"^(?:第\s*(?P<explicit>[1-9]\d?)\s*[题題][\s:：.、]*"
    r"|(?P<num>[1-9]\d?)[、.)）．](?!\d)\s*)(?P<body>.*)$"
)
_SECTION = re.compile(r"^[一二三四五六七八九十]+[、.．]\s*(?P<label>单选题|多选题|判断题|简答题|代码题|编程题|选择题)(?P<rest>.*)$")
_KIND = re.compile(r"^[（(\[【]?\s*(单项选择题|多项选择题|单选题?|多选题?|判断题?|简答题?|代码题|编程题|选择题)[）)\]】]?[\s:：]*")
_SCORE = re.compile(r"(?:[（(]\s*(?P<bracket>\d{1,3})\s*分\s*[）)]|\s+(?P<column>\d{1,3})\s*分)\s*$")
_SCORE_ONLY = re.compile(r"^[（(]?\s*(\d{1,3})\s*分\s*[）)]?$")
_ANSWER_SECTION = re.compile(r"^(?:[一二三四五六七八九十]+[、.．]\s*)?(参考答案|答案与解析|答案解析|参考解答|评分参考)(?:\s*(?:[:：].*|[（(].*[）)]))?$")
_FOOTER = re.compile(r"^(?:EduAgent\s*演示资料(?:\s+\w+)?|第\s*\d+\s*页(?:[\s/]+共\s*\d+\s*页)?|\d+\s*/\s*\d+)$")
_OPTION = re.compile(r"^\s*[A-H][.．、)）:：]\s*", re.M)
_INLINE_ANSWER = re.compile(r"^\s*(?:参考答案|答案|答)\s*[:：]")
_LEADING_SCORE = re.compile(r"^[（(]\s*(\d{1,3})\s*分\s*[）)]\s*")

_TYPE_MAP = {
    "选择题": "single_choice", "单选": "single_choice", "单选题": "single_choice", "单项选择题": "single_choice",
    "多选": "multi_choice", "多选题": "multi_choice", "多项选择题": "multi_choice",
    "判断": "judge", "判断题": "judge", "简答": "short_answer", "简答题": "short_answer",
    "代码题": "code", "编程题": "code",
}


class PaperRecognitionError(ValueError):
    pass


@dataclass
class QuestionBlock:
    number: int
    kind: str | None
    score: int | None
    lines: list[str] = field(default_factory=list)


def read_pdf_lines(payload: bytes) -> list[str]:
    if not payload.startswith(b"%PDF-"):
        raise PaperRecognitionError("请选择有效的 PDF 卷面。")
    try:
        with fitz.open(stream=payload, filetype="pdf") as doc:
            if doc.needs_pass or not doc.page_count:
                raise PaperRecognitionError("请选择可以打开且不需要密码的 PDF。")
            if doc.page_count > 60:
                raise PaperRecognitionError("自动识题支持最多 60 页，请拆分试卷后重试。")
            lines = []
            length = 0
            for page in doc:
                extracted = page.get_text(sort=True)
                length += len(extracted)
                if length > 100_000:
                    raise PaperRecognitionError("PDF 文字过多，请拆分试卷后再识别。")
                lines.extend(extracted.splitlines())
            return lines
    except (RuntimeError, ValueError) as error:
        if isinstance(error, PaperRecognitionError):
            raise
        raise PaperRecognitionError("无法读取 PDF 中的文字。") from None


def recognized_question(block: QuestionBlock) -> dict | None:
    content = "\n".join(block.lines).strip()
    if not content:
        return None
    kind = block.kind
    if not kind:
        if re.search(r"多选|哪些(?:选项|说法)", content) and _OPTION.search(content):
            kind = "multi_choice"
        elif _OPTION.search(content):
            kind = "single_choice"
        elif re.match(r"(?:请)?判断[：: ]", content):
            kind = "judge"
        elif re.match(r"(?:请)?(?:实现|编写|补全).*(?:方法|函数|代码|程序)", content):
            kind = "code"
        else:
            kind = "short_answer"
    return {
        "question_type": kind, "score": block.score, "content": content[:5000],
        "correct_answer": "", "knowledge_tag": "",
    }


def pdf_has_answer_key(payload: bytes) -> bool:
    try:
        return any(_ANSWER_SECTION.fullmatch(line.strip()) or _INLINE_ANSWER.match(line)
                   for line in read_pdf_lines(payload))
    except PaperRecognitionError:
        return True


def recognize_pdf(payload: bytes) -> dict:
    lines = read_pdf_lines(payload)
    if not any(line.strip() for line in lines):
        raise PaperRecognitionError("PDF 没有可提取的文字，可能是扫描件。请先转成可搜索的 PDF。")
    blocks: list[QuestionBlock] = []
    current = None
    section_type, section_score = None, None
    contains_answers = False
    for entry in lines:
        line = entry.strip()
        if not line or _FOOTER.fullmatch(line):
            continue
        if _INLINE_ANSWER.match(line):
            contains_answers = True
            # Answer keys should not become part of the student question text.
            if line.rstrip("：:") in {"参考答案", "答案", "答"} or re.search(r"[:：]\s*(?:第\s*)?1\s*[.、题]", line):
                break
            current = None
            continue
        if _ANSWER_SECTION.fullmatch(line):
            contains_answers = True
            break
        if heading := _SECTION.match(line):
            section_type = _TYPE_MAP[heading["label"]]
            each = re.search(r"每(?:小)?题\s*(\d{1,3})\s*分", heading["rest"])
            section_score = int(each[1]) if each and 1 <= int(each[1]) <= 100 else None
            current = None
            continue
        if header := _NUMBER.match(line):
            number = int(header["explicit"] or header["num"])
            if not blocks and number != 1:
                continue
            if not header["explicit"] and blocks and number != blocks[-1].number + 1:
                if current:
                    current.lines.append(entry.rstrip())
                continue
            body = header["body"]
            score = _SCORE.search(body)
            points = int(score["bracket"] or score["column"]) if score else section_score
            body = body[:score.start()].strip() if score else body
            if leading := _LEADING_SCORE.match(body):
                points = int(leading[1])
                body = body[leading.end():]
            kind = _KIND.match(body)
            body = body[kind.end():].strip() if kind else body
            if leading := _LEADING_SCORE.match(body):
                points = int(leading[1])
                body = body[leading.end():]
            current = QuestionBlock(number, _TYPE_MAP[kind[1]] if kind else section_type,
                                    points if points and 1 <= points <= 100 else None)
            blocks.append(current)
            if len(blocks) > 50:
                raise PaperRecognitionError("识别到超过 50 题，请拆成多份试卷。")
            if body:
                current.lines.append(body)
            continue
        if current:
            if not current.lines and current.score is None and (score := _SCORE_ONLY.fullmatch(line)):
                value = int(score[1])
                current.score = value if 1 <= value <= 100 else None
            else:
                current.lines.append(entry.rstrip())

    questions = [question for block in blocks if (question := recognized_question(block)) is not None]
    if not questions:
        raise PaperRecognitionError("没有找到可确认的题号。请使用从「第 1 题」或「1.」开始、有清楚编号的文字版 PDF。")
    warnings = []
    if len(questions) != len(blocks) or [block.number for block in blocks] != list(range(1, len(blocks) + 1)):
        warnings.append("题号可能有缺失或重复，草稿按识别顺序排列，请对照原卷核对。")
    if any(len("\n".join(block.lines).strip()) > 5000 for block in blocks):
        warnings.append("有题干超过 5000 字，已截取，请核对。")
    if contains_answers:
        warnings.append("检测到原卷可能含答案。发布后学生只看结构化题目，原 PDF 不提供下载。")
    return {"questions": questions, "warnings": warnings, "contains_answers": contains_answers}
