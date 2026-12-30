import json
import uuid

from fastapi import APIRouter, Depends, HTTPException
from langchain_core.messages import AIMessage, HumanMessage
from sqlalchemy import text
from sse_starlette.sse import EventSourceResponse

from backend.agents.interview.graph import build_interview_graph
from backend.agents.interview.nodes import InterviewTurnUnavailable
from backend.core.logger import get_logger
from backend.core.memory import build_thread_id
from backend.core.resume_versions import build_resume_draft, get_owned_version, owner_params
from backend.core.access import active_student
from backend.dependencies import AsyncSessionLocal
from backend.schemas.interview import StartSessionRequest, ChatRequest
from backend.repositories.interviews import session_params, load_session, save_turn
from backend.services.interviews import decode_state, next_turn, message_text, turn_response


router = APIRouter()
logger = get_logger(__name__)
_graph = build_interview_graph(checkpointed=False)
_ACTIVE_INTERVIEWS: set[str] = set()


async def _resolve_resume_binding(
    db, params: dict, current_user: dict, review_id, version_id, explicit_version_id, *, lock: bool = False,
):
    lock_clause = " FOR KEY SHARE" if lock else ""
    if version_id:
        await get_owned_version(db, owner_params(current_user), version_id)
    if review_id:
        review = (await db.execute(text(f"""
            SELECT version_id FROM resume_reviews
            WHERE id = :review_id AND student_id = :student_id AND tenant_id = :tenant_id AND status = 'done'
            {lock_clause}
        """), {**params, "review_id": review_id})).mappings().one_or_none()
        if review is None:
            raise HTTPException(404, "已完成的简历审查记录不存在")
        if version_id and version_id != review["version_id"]:
            raise HTTPException(409, "选中的审查记录与简历版本不匹配")
        version_id = review["version_id"]
        if version_id and not explicit_version_id:
            await get_owned_version(db, owner_params(current_user), version_id)
    elif version_id:
        latest_review = await db.scalar(text(f"""
            SELECT id FROM resume_reviews
            WHERE version_id = :version_id AND student_id = :student_id AND tenant_id = :tenant_id
              AND status = 'done'
            ORDER BY created_at DESC, id DESC LIMIT 1 {lock_clause}
        """), {**params, "version_id": version_id})
        if latest_review is None:
            raise HTTPException(409, "该简历版本尚未完成审查")
        review_id = str(latest_review)
    return review_id, version_id


@router.post("/sessions", status_code=201)
async def start_session(req: StartSessionRequest, current_user: dict = Depends(active_student)):
    session_id = str(uuid.uuid4())
    params = session_params(session_id, current_user)
    review_id = str(req.resume_review_id) if req.resume_review_id else None
    version_id = req.resume_version_id
    try:
        # 1. Short read to validate resume binding before invoking LLM.
        async with AsyncSessionLocal() as db:
            review_id, version_id = await _resolve_resume_binding(
                db, params, current_user, review_id, version_id, req.resume_version_id, lock=False,
            )
        # 2. Run initial interview graph outside any database transaction.
        result = await _graph.ainvoke({
            **params, "target_position": req.target_position, "resume_review_id": review_id,
            "messages": [HumanMessage(content="[开始面试]")], "persisted_by_api": True,
        })
        # 3. Short atomic commit: re-verify binding, insert session row and save opening turn.
        async with AsyncSessionLocal.begin() as db:
            review_id, version_id = await _resolve_resume_binding(
                db, params, current_user, review_id, version_id, req.resume_version_id, lock=True,
            )
            await db.execute(text("""
                INSERT INTO interview_sessions
                    (id, tenant_id, student_id, session_id, thread_id, target_position, resume_review_id, resume_version_id)
                VALUES (:id, :tenant_id, :student_id, :session_id, :thread_id, :target_position, :review_id, :version_id)
            """), {
                **params, "id": str(uuid.uuid4()), "thread_id": build_thread_id(params["student_id"], session_id),
                "target_position": req.target_position, "review_id": review_id, "version_id": version_id,
            })
            await save_turn(db, params, result)
    except HTTPException:
        raise
    except InterviewTurnUnavailable as exc:
        raise HTTPException(503, str(exc)) from exc
    except Exception as exc:
        logger.error("interview.start_session_failed", session_id=session_id, exc_info=True)
        raise HTTPException(503, "面试服务暂时不可用，请稍后重试") from exc
    logger.info("interview.session_started", session_id=session_id)
    return {
        "session_id": session_id, "target_position": req.target_position,
        "status": "in_progress", "message": turn_response(result)["reply"],
        "resume_version_id": version_id, "resume_review_id": review_id,
    }


@router.get("/sessions")
async def list_sessions(current_user: dict = Depends(active_student)):
    async with AsyncSessionLocal() as db:
        rows = (await db.execute(text("""
            SELECT session_id, target_position, overall_score, status, finished_at, created_at,
                   resume_version_id, resume_review_id,
                   (status = 'in_progress' AND turn_state IS NOT NULL) AS can_resume
            FROM interview_sessions WHERE student_id = :student_id AND tenant_id = :tenant_id
            ORDER BY created_at DESC LIMIT 50
        """), session_params("", current_user))).mappings().all()
    return {"items": [dict(row) for row in rows], "total": len(rows)}


@router.get("/sessions/{session_id}")
async def get_session(session_id: str, current_user: dict = Depends(active_student)):
    async with AsyncSessionLocal() as db:
        row = await load_session(db, session_params(session_id, current_user))
    state = decode_state(row["turn_state"])
    finished = row["status"] == "finished"
    return {
        "session_id": session_id,
        "resume_version_id": row["resume_version_id"], "resume_review_id": row["resume_review_id"],
        "current_stage": "finished" if finished else (state or {}).get("current_stage", "warmup"),
        "total_turns": (state or {}).get("total_turn_count", 0),
        "is_finished": finished,
        "can_resume": state is not None and not finished,
        "messages": [
            {"role": "assistant" if isinstance(m, AIMessage) else "user", "content": message_text(m)}
            for m in (state or {}).get("messages", [])[1:] if isinstance(m, (HumanMessage, AIMessage))
        ],
    }


@router.post("/sessions/{session_id}/chat")
async def chat(session_id: str, req: ChatRequest, current_user: dict = Depends(active_student)):
    params = session_params(session_id, current_user)
    lock_key = f"{params['tenant_id']}:{params['student_id']}:{session_id}"
    if lock_key in _ACTIVE_INTERVIEWS:
        raise HTTPException(409, "上一轮面试回复仍在生成中，请稍候重试")
    _ACTIVE_INTERVIEWS.add(lock_key)
    try:
        async with AsyncSessionLocal() as db:
            row = await load_session(db, params)
            initial_state = next_turn(row, req.message)
            base_turns = (decode_state(row["turn_state"]) or {}).get("total_turn_count", 0)
        result = await _graph.ainvoke(initial_state)
        async with AsyncSessionLocal.begin() as db:
            locked_row = await load_session(db, params, lock=True)
            next_turn(locked_row, req.message)
            if (decode_state(locked_row["turn_state"]) or {}).get("total_turn_count", 0) != base_turns:
                raise HTTPException(409, "面试状态已更新，请重试")
            await save_turn(db, params, result)
    except HTTPException:
        raise
    except InterviewTurnUnavailable as exc:
        raise HTTPException(503, str(exc)) from exc
    except Exception as exc:
        logger.error("interview.chat_failed", session_id=session_id, exc_info=True)
        raise HTTPException(503, "面试回复生成失败，请稍后重试") from exc
    finally:
        _ACTIVE_INTERVIEWS.discard(lock_key)
    return {"session_id": session_id, **turn_response(result)}


@router.get("/sessions/{session_id}/report")
async def get_report(session_id: str, current_user: dict = Depends(active_student)):
    async with AsyncSessionLocal() as db:
        row = await load_session(db, session_params(session_id, current_user))
    if row["status"] != "finished":
        raise HTTPException(400, "面试尚未结束，报告未生成")
    report = row["report"] or {}
    return {
        "session_id": session_id, "target_position": row["target_position"],
        "resume_version_id": row["resume_version_id"], "resume_review_id": row["resume_review_id"],
        "overall_score": row["overall_score"],
        "evaluation_status": report.get("evaluation_status", "evaluated" if row["overall_score"] is not None else "not_evaluated"),
        "message": report.get("message", ""),
        "dimensions": report.get("dimensions", []), "strengths": report.get("strengths", []),
        "improvements": report.get("improvements", []), "overall_comment": report.get("overall_comment", ""),
        "recommended_topics": report.get("recommended_topics", []), "next_step_advice": report.get("next_step_advice", ""),
        **({"assessment_basis": report["assessment_basis"]} if "assessment_basis" in report else {}),
    }


@router.post("/sessions/{session_id}/report/resume-draft")
async def draft_from_interview(session_id: uuid.UUID, current_user: dict = Depends(active_student)):
    async with AsyncSessionLocal() as db:
        row = await load_session(db, session_params(str(session_id), current_user))
        if row["status"] != "finished" or row["report"] is None or not row["resume_version_id"]:
            raise HTTPException(409, "需要关联到简历版本的已完成面试报告")
        version = await get_owned_version(db, owner_params(current_user), row["resume_version_id"])
    report = row["report"]
    suggestions = list(report.get("improvements") or [])
    if report.get("next_step_advice"):
        suggestions.append(report["next_step_advice"])
    return build_resume_draft(version, source="interview_report",
                              source_interview_session_id=session_id, suggestions=suggestions)


def _sse(payload: dict) -> dict:
    return {"data": json.dumps(payload, ensure_ascii=False)}


@router.post("/sessions/{session_id}/chat/stream")
async def chat_stream(session_id: str, req: ChatRequest, current_user: dict = Depends(active_student)):
    params = session_params(session_id, current_user)
    async with AsyncSessionLocal() as db:
        row = await load_session(db, params)
    initial_state = next_turn(row, req.message)
    base_turns = (decode_state(row["turn_state"]) or {}).get("total_turn_count", 0)
    lock_key = f"{params['tenant_id']}:{params['student_id']}:{session_id}"

    async def event_generator():
        if lock_key in _ACTIVE_INTERVIEWS:
            yield _sse({"type": "error", "message": "上一轮面试回复仍在生成中，请稍候重试"})
            return
        _ACTIVE_INTERVIEWS.add(lock_key)
        try:
            state = initial_state
            async for mode, part in _graph.astream(state, stream_mode=["messages", "values"]):
                if mode == "values":
                    state = part
                else:
                    chunk, meta = part
                    if meta.get("langgraph_node") == "generate_response":
                        content = message_text(chunk)
                        if content:
                            yield _sse({"type": "token", "content": content})
            async with AsyncSessionLocal.begin() as db:
                locked_row = await load_session(db, params, lock=True)
                next_turn(locked_row, req.message)
                if (decode_state(locked_row["turn_state"]) or {}).get("total_turn_count", 0) != base_turns:
                    raise HTTPException(409, "面试状态已更新，请重试")
                await save_turn(db, params, state)
            yield _sse({"type": "done", **turn_response(state)})
        except InterviewTurnUnavailable as exc:
            yield _sse({"type": "error", "message": str(exc)})
        except HTTPException as exc:
            yield _sse({"type": "error", "message": exc.detail})
        except Exception:
            logger.error("interview.chat_stream_error", session_id=session_id, exc_info=True)
            yield _sse({"type": "error", "message": "面试回复未能保存，请重试"})
        finally:
            _ACTIVE_INTERVIEWS.discard(lock_key)

    return EventSourceResponse(event_generator())
