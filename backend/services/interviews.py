from fastapi import HTTPException
from langchain_core.messages import AIMessage, HumanMessage, messages_from_dict

from backend.agents.interview.state import InterviewStage


def decode_state(stored):
    if stored is None:
        return None
    return {**stored, "messages": messages_from_dict(stored["messages"])}


def next_turn(row, message: str) -> dict:
    if row["status"] == "finished":
        raise HTTPException(409, "面试已结束")
    state = decode_state(row["turn_state"])
    if state is None:
        raise HTTPException(409, "该会话缺少可恢复的对话记录，请重新开始面试")
    state["tenant_id"] = row["tenant_id"]
    state["messages"].append(HumanMessage(content=message))
    return state


def message_text(message) -> str:
    content = message.content
    if isinstance(content, list):
        return "".join(part.get("text", "") if isinstance(part, dict) else str(part) for part in content)
    return str(content)


def turn_response(state: dict) -> dict:
    stage = state["current_stage"]
    response = {
        "reply": next((message_text(m) for m in reversed(state["messages"]) if isinstance(m, AIMessage)), ""),
        "current_stage": stage,
        "total_turns": state.get("total_turn_count", 0),
        "is_finished": stage == InterviewStage.FINISHED.value,
    }
    if response["is_finished"]:
        report = state["report"]
        response["report_summary"] = {key: report[key] for key in ("overall_score", "strengths", "improvements")}
        response["report_summary"]["evaluation_status"] = report.get("evaluation_status", "evaluated")
        if "assessment_basis" in report:
            response["report_summary"]["assessment_basis"] = report["assessment_basis"]
        if report.get("evaluation_status") == "not_evaluated":
            response["report_summary"].update(message=report["message"], dimensions=[])
    return response
