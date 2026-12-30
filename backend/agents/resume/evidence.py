"""Validate extracted facts against the PDF and build evidence-based feedback."""

import re
import unicodedata


_YEAR = r"(?:19|20)[0-9]{2}"
_DATE = rf"{_YEAR}(?:\s*年(?:\s*[0-9]{{1,2}}\s*月)?|\s*[./-]\s*[0-9]{{1,2}}(?![0-9]))?"
_DATE_RANGE = re.compile(rf"{_DATE}\s*(?:[-–—－~～至到]\s*(?:{_DATE}|至今|今|现在|present)|至今)", re.I)
_PRESENT = re.compile(r"至\s*今|现在|present", re.I)
_METRIC = re.compile(
    r"(?<!\d)\d[\d,]*(?:\.\d+)?\s*(?:[千万亿]\s*)?"
    r"(?:[%％]|条|笔|用户|请求|并发|次|台|份|毫秒|秒|QPS|TPS|DAU|ms)(?![A-Za-z])",
    re.I,
)
_CLAUSE_BREAK = re.compile(r"[，,。；;!?！？]|\bbut\b|但(?:是)?", re.I)
_NEGATED_SKILL = re.compile(
    r"不(?:太|够|曾|会|懂|熟悉|擅长|了解|掌握|使用|做|具备|涉及|接触|考虑)"
    r"|没有|没(?:用|学|做|接触|经验)|未(?:用|使用|学|做|熟悉|掌握|接触|涉及|应用|具备)"
    r"|\b(?:not familiar with|unfamiliar with|never (?:used|worked with)|no experience (?:with|in))\b",
    re.I,
)
_NEGATIVE_SKILL_SUFFIX = re.compile(r"^\s*(?:[:：]\s*)?(?:不(?:熟悉|会|懂|擅长|了解|掌握)|未(?:使用|掌握)|没(?:有)?经验)")
_POSITION_LABEL = re.compile(
    r"^(?:求职意向|意向岗位|目标岗位|应聘岗位|求职岗位|"
    r"target (?:role|position)|desired (?:role|position)|job objective)\s*[:：]?\s*(.*)$", re.I,
)
_POSITION_TITLE = re.compile(r"(?:开发|工程师|架构师|设计师|分析师|实习生|经理|顾问|"
                             r"\bdeveloper|\bengineer|\barchitect|\banalyst|\bdesigner|\bintern)$", re.I)


_EXTERNAL_SECTION = re.compile(
    r"^(?:(?:目标|应聘)?岗位要求|任职(?:要求|资格)|招聘要求|职位要求|学习计划|待学技能|"
    r"job requirements|learning plan)(?:\s*[:：]|\s*$)", re.I,
)
_PERSONAL_SECTION = re.compile(
    r"^(?:(?:已有|个人|专业|技术)?技能(?:清单)?|技能栈|技术栈|项目(?:经历|经验|名称)|"
    r"工作(?:经历|经验)|教育(?:背景|经历)|个人简介|证书|实习经历|"
    r"skills|projects|work experience|education|certifications)(?:\s*[:：]|\s*$)", re.I,
)


def _personal_evidence(raw_text: str) -> str:
    """Exclude explicitly labelled vacancy requirements and learning plans from factual evidence."""
    # Keep original punctuation and line breaks so quotes still match the source.
    parts = re.split(r"(?<=[；;｜|\n])", raw_text)
    kept = []
    external = False
    for part in parts:
        heading = part.lstrip(" \t#-*•").rstrip("；;｜|\r\n ")
        if _EXTERNAL_SECTION.match(heading):
            external = True
        elif _PERSONAL_SECTION.match(heading):
            external = False
        if not external:
            kept.append(part)
    return "".join(kept)


def _normalized(text: str) -> str:
    return " ".join(unicodedata.normalize("NFKC", text).split())


def _literal(value: str, source: str) -> str:
    """Keep model extractions only when the source contains the same text."""
    needle = _normalized(value)
    if not needle:
        return ""
    pattern = re.escape(needle)
    if needle[0].isdigit():
        pattern = r"(?<![\d.,])" + pattern
    if needle[-1].isdigit():
        pattern += r"(?!\d|[.,]\d)"
    return value.strip() if re.search(pattern, _normalized(source)) else ""


def _skill_supported(value: str, source: str) -> bool:
    skill = _normalized(value)
    if not skill:
        return False
    # ASCII token boundaries permit adjoining Chinese while keeping punctuation inside technology names.
    token = re.compile(rf"(?<![A-Za-z0-9_+#.]){re.escape(skill)}(?![A-Za-z0-9_+#]|\.[A-Za-z0-9])", re.I)
    for line in source.splitlines():
        for clause in _CLAUSE_BREAK.split(_normalized(line)):
            for match in token.finditer(clause):
                if (_NEGATED_SKILL.search(clause[:match.start()])
                        or _NEGATIVE_SKILL_SUFFIX.search(clause[match.end():])):
                    continue
                return True
    return False


def _stated_position(value: str, lines: list[str]) -> str:
    position = _normalized(value)
    if not position or _NEGATED_SKILL.search(position):
        return ""
    for index, raw in enumerate(lines):
        line = _normalized(raw)
        label = _POSITION_LABEL.fullmatch(line)
        if label:
            stated = label.group(1).strip() or (_normalized(lines[index + 1]) if index + 1 < len(lines) else "")
            if position in re.split(r"\s*[/、,，|]\s*", stated):
                return value.strip()
        if index < 3 and position == line and len(line) <= 60 and _POSITION_TITLE.search(line):
            return value.strip()
    return ""


def _duration(value: str, source: str) -> str:
    years = re.findall(_YEAR, value)
    present = bool(_PRESENT.search(value))
    candidates = [
        match.group() for match in _DATE_RANGE.finditer(source)
        if years and re.findall(_YEAR, match.group()) == years
        and bool(_PRESENT.search(match.group())) == present
    ]
    return candidates[0] if len(set(candidates)) == 1 else _literal(value, source)


def grounded_resume(structured: dict, raw_text: str) -> dict:
    """Remove unsupported personal claims, and restore year-only date ranges."""
    raw_text = _personal_evidence(raw_text)
    groups = {"education": "school", "projects": "name", "work_experience": "company"}
    headings = {
        item[key] for group, key in groups.items()
        for item in structured.get(group, [])
        if item.get(key)
    }
    lines = [line.strip() for line in raw_text.splitlines() if line.strip()]
    output = {}
    for field, value in structured.items():
        if field == "target_position":
            output[field] = _stated_position(value, lines)
            continue
        if field == "skills_list":
            output[field] = [skill for skill in value if _skill_supported(skill, raw_text)]
            continue
        if field not in groups:
            output[field] = (
                [item for item in value if _literal(item, raw_text)]
                if isinstance(value, list) else _literal(value, raw_text)
            )
            continue

        output[field] = []
        for item in value:
            label = item.get(groups[field], "")
            start = next((idx for idx, line in enumerate(lines) if _literal(label, line)), None)
            if start is None:
                continue
            source_lines = [lines[start]]
            for line in lines[start + 1:]:
                if any(other != label and _literal(other, line) for other in headings):
                    break
                source_lines.append(line)
            source = "\n".join(source_lines)
            clean = {}
            for key, entry in item.items():
                if key == "duration":
                    clean[key] = _duration(entry, source)
                elif key == "tech_stack":
                    clean[key] = [part for part in entry if _skill_supported(part, source)]
                elif isinstance(entry, list):
                    clean[key] = [part for part in entry if _literal(part, source)]
                else:
                    clean[key] = _literal(entry, source)
            output[field].append(clean)
    output["name"] = output.get("name") or "未能提取"
    return output


def metric_lines(raw_text: str) -> list[str]:
    excerpts = []
    for line in _personal_evidence(raw_text).splitlines():
        match = _METRIC.search(line)
        if match:
            start = max(0, match.start() - 55)
            excerpts.append(line[start:start + 160].strip())
    return list(dict.fromkeys(excerpts))


_ADVICE = {
    "project_depth": ("阐明项目决策", "将个人职责、技术选型理由和遇到的难点对应到同一项目。"),
    "tech_match": ("把技能与经历对应", "标明技能的熟悉程度，并附上实际使用这项技能的经历。"),
    "expression": ("突出个人行动", "检查该段是否能清楚交代个人行动和结果，可按行动、结果的顺序组织。"),
    "structure": ("突出与目标岗位相关的条目", "把与目标岗位关联最强的经历放到对应栏目顶部。"),
    "quantification": ("交代数据的统计口径", "说明已有指标的统计范围、时间和测量方式；新增指标请先核实。"),
    "authenticity": ("核对时间和职责", "核对该段与其他经历的日期精度和职责表述，沿用可核实的原始信息。"),
}


def dimension_feedback(key: str, evidence: str, raw_text: str, structured: dict) -> dict:
    raw_text = _personal_evidence(raw_text)
    title, advice = _ADVICE[key]
    metrics = metric_lines(raw_text)
    if key == "quantification":
        if metrics:
            evidence = metrics[0]
        else:
            evidence = ""
            title = "补充可核实的衡量方式"
            advice = "若具备测量记录，可补充数据规模、覆盖范围或前后对比，注明统计口径。"
    else:
        if key == "tech_match":
            choices = [*(structured.get("skills_list") or []), structured.get("target_position", "")]
        elif key == "authenticity":
            choices = [item.get("duration") or item.get("role") or item.get("position")
                       for group in ("work_experience", "education", "projects")
                       for item in structured.get(group, [])]
        elif key in {"expression", "structure"}:
            choices = [line for line in raw_text.splitlines()
                       if len(line.strip()) >= 8 and "---PAGE BREAK---" not in line]
        else:
            choices = [item.get("description") or item.get("name") or item.get("company")
                       for group in ("projects", "work_experience") for item in structured.get(group, [])]
        verified_choices = [choice for choice in choices if choice and _literal(choice, raw_text)]
        if not _literal(evidence, raw_text) or (
            key not in {"expression", "structure"} and not any(
                _literal(choice, evidence) or _literal(evidence, choice) for choice in verified_choices
            )
        ):
            evidence = verified_choices[0] if verified_choices else ""

    quote = _literal(evidence, raw_text)[:160]
    return {"title": title, "advice": advice, "quote": quote}
