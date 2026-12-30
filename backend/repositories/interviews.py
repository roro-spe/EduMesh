import json

from fastapi import HTTPException
from langchain_core.messages import messages_to_dict
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession

from backend.agents.interview.state import InterviewStage


_SESSION_FILTER = "session_id = :session_id AND tenant_id = :tenant_id AND student_id = :student_id"


def session_params(session_id: str, user: dict) -> dict:
    return {"session_id": session_id, "tenant_id": user["tenant_id"], "student_id": user["user_id"]}


async def load_session(db: AsyncSession, params: dict, *, lock: bool = False):
    sql = f"""
        SELECT tenant_id, target_position, status, turn_state, overall_score, report,
               resume_version_id, resume_review_id
        FROM interview_sessions WHERE {_SESSION_FILTER}
    """
    try:
        row = (await db.execute(text(sql + (" FOR UPDATE NOWAIT" if lock else "")), params)).mappings().one_or_none()
    except DBAPIError as exc:
        if lock and getattr(exc.orig, "sqlstate", None) == "55P03":
            raise HTTPException(409, "上一轮面试仍在处理中，请稍后再试") from exc
        raise
    if row is None:
        raise HTTPException(404, "面试会话不存在")
    return row


async def save_turn(db: AsyncSession, params: dict, state: dict) -> None:
    snapshot = {**state, "messages": messages_to_dict(state["messages"])}
    finished = state["current_stage"] == InterviewStage.FINISHED.value
    report = state.get("report")
    if finished and not report:
        raise RuntimeError("Finished interview is missing a report")
    await db.execute(text(f"""
        UPDATE interview_sessions
        SET turn_state = :turn_state, summary = :summary, status = :status,
            report = :report, overall_score = :overall_score,
            finished_at = CASE WHEN :finished THEN NOW() ELSE NULL END,
            updated_at = NOW()
        WHERE {_SESSION_FILTER}
    """), {
        **params,
        "turn_state": json.dumps(snapshot, ensure_ascii=False),
        "summary": state.get("existing_summary"),
        "status": "finished" if finished else "in_progress",
        "finished": finished,
        "report": json.dumps(report, ensure_ascii=False) if finished else None,
        "overall_score": report["overall_score"] if finished else None,
    })
