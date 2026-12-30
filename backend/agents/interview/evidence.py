"""Derive report scores only from available interview evidence."""

import re

from backend.agents.interview.state import InterviewState, InterviewStage, AnswerQuality, InterviewReport


_REPORT_DIMENSIONS = {
    "技术深度": (35, "说明核心原理、成立条件和实际执行步骤。"),
    "表达逻辑": (20, "先给结论，再用关键步骤和例子支撑。"),
    "项目经验": (25, "交代个人职责、技术取舍和可验证的结果。"),
    "抗压反应": (10, "回答追问时，说明限制条件以及如何验证调整后的方案。"),
    "整体印象": (10, "回顾已提交的作答，整理可以在后续面试中核对的示例。"),
}
_REPORT_ALIASES = {
    "技术理解": "技术深度", "技术能力": "技术深度", "技术水平": "技术深度",
    "表达能力": "表达逻辑", "逻辑表达": "表达逻辑", "表达": "表达逻辑",
    "项目经历": "项目经验", "项目实践": "项目经验",
    "临场应变": "抗压反应", "抗压能力": "抗压反应", "应变能力": "抗压反应",
    "综合表现": "整体印象", "整体表现": "整体印象", "综合印象": "整体印象",
}


def _report_evidence(state: InterviewState) -> list[dict]:
    observations = state.get("answer_observations") or {}
    turns = [
        {"turn": index, **pair, **observations.get(str(index), {})}
        for index, pair in enumerate(state.get("valid_answers") or [], 1)
    ]
    if not turns:
        return []
    if sum(len(pair["question"]) + len(pair["answer"]) + 50 for pair in turns) <= 4000:
        return turns
    selected = {1, len(turns)}
    stages = {}
    first_followup = next((pair for pair in turns if pair.get("followup")), None)
    if first_followup:
        selected.add(first_followup["turn"])
    for pair in turns:
        stage = pair.get("stage")
        if stage and stage not in stages:
            stages[stage] = pair["turn"]
    for index in stages.values():
        if len(selected) >= 8:
            break
        selected.add(index)
    for offset in range(1, len(turns) + 1):
        for index in (offset, len(turns) - offset + 1):
            if len(selected) >= 8:
                break
            selected.add(index)
    budget = 4000 // len(selected) - 50
    evidence = []
    for index in sorted(selected):
        turn = turns[index - 1]
        question = turn["question"][:min(160, budget // 3)]
        evidence.append({**turn, "question": question, "answer": turn["answer"][:budget - len(question)]})
    return evidence


def _assessment_basis(state: InterviewState, evidence: list[dict]) -> dict:
    return {
        "valid_answers": len(state.get("valid_answers") or []),
        "scored_answers": len(evidence),
        "excluded_replies": state.get("excluded_replies", 0),
        "pending_question": state.get("pending_at_end", False),
    }


def _unscored_summary(basis: dict) -> str:
    description = ""
    if basis["excluded_replies"]:
        description += f"另有 {basis['excluded_replies']} 次回复未形成有效作答，未计入评分。"
    if basis["pending_question"]:
        description += "主动结束时尚未回答的题目未计入评分。"
    return description


def _grounded_report(result: InterviewReport, state: InterviewState, evidence: list[dict]) -> dict:
    scores = {}
    for dimension in result.dimensions:
        label = re.sub(r"^\s*\d+[.、)\s]+", "", dimension.dimension).strip()
        name = re.split(r"[:：\s（(]", label, maxsplit=1)[0]
        name = _REPORT_ALIASES.get(name, name)
        if name in _REPORT_DIMENSIONS:
            if name in scores:
                raise ValueError("duplicate report dimension")
            scores[name] = dimension.score

    dimensions = []
    weighted_points = weighted_total = 0
    for name, (weight, advice) in _REPORT_DIMENSIONS.items():
        candidates = evidence
        if name == "项目经验":
            candidates = [pair for pair in evidence if pair.get("stage") == InterviewStage.PROJECT.value]
        elif name == "抗压反应":
            candidates = [pair for pair in evidence if pair.get("followup")]
        score = scores.get(name) if candidates else None
        if score is None:
            dimensions.append({
                "dimension": name, "score": None, "comment": "证据或评分不足，未计入综合评分。",
                "highlights": [], "weaknesses": [], "evidence": [],
            })
            continue
        example = candidates[-1]
        scoped = "只评估对追问的应答。" if name == "抗压反应" else ""
        dimensions.append({
            "dimension": name, "score": score,
            "comment": (f"本项依据 {len(candidates)} 条有效问答。{scoped}"
                        f"题目「{example['question'][:160]}」\n作答「{example['answer'][:240]}」"),
            "highlights": [], "weaknesses": [advice] if score < 75 else [],
            "evidence": [{key: pair[key] for key in ("turn", "question", "answer")} for pair in candidates],
        })
        weighted_points += weight * score
        weighted_total += weight
    if not weighted_total:
        raise ValueError("no report dimension can be matched to an answered question")

    basis = _assessment_basis(state, evidence)
    description = f"本次有 {basis['valid_answers']} 条有效作答，其中 {basis['scored_answers']} 条纳入综合评分。"
    if basis["valid_answers"] > basis["scored_answers"]:
        description += "按面试阶段及首尾作答抽样，所引摘录可能截短。"
    strengths = [
        f"已针对「{pair['question'][:100]}」提交回答「{pair['answer'][:120]}」。"
        for pair in evidence if pair.get("quality") == AnswerQuality.EXCELLENT.value
    ]
    improvements = [f"{item['dimension']}。{item['weaknesses'][0]}"
                    for item in dimensions if item["weaknesses"]]
    practice = [pair for pair in evidence if pair.get("quality") == AnswerQuality.WEAK.value]
    return {
        "evaluation_status": "evaluated", "dimensions": dimensions,
        "overall_score": round(weighted_points / weighted_total),
        "overall_comment": description + _unscored_summary(basis),
        "strengths": strengths[:3], "improvements": improvements[:3],
        "recommended_topics": list(dict.fromkeys(pair["question"][:120] for pair in (practice or evidence)))[:5],
        "next_step_advice": "对照实际题目和原作答练习，并说明关键结论、适用条件及验证步骤。",
        "assessment_basis": basis,
    }
