"""Replay completed streaming turns using the client's request ID."""

import json
from contextlib import aclosing
from typing import Annotated

from anyio import CancelScope
from pydantic import StringConstraints
from sqlalchemy import text
from sse_starlette.sse import EventSourceResponse

from backend.core.logger import get_logger
from backend.dependencies import AsyncSessionLocal

logger = get_logger(__name__)

CourseId = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=64)]
_ACTIVE_SESSIONS: set[str] = set()


class ChatEventSourceResponse(EventSourceResponse):
    async def stream_response(self, send):
        try:
            await super().stream_response(send)
        finally:
            # Disconnect may cancel ASGI send while the generator is suspended at yield.
            with CancelScope(shield=True):
                await self.body_iterator.aclose()


def stream_event(payload):
    return {"data": json.dumps(payload, ensure_ascii=False)}


def commit_event(persist):
    """Internal marker telling stream_with_receipt to persist atomically in a short DB transaction."""
    return {"_commit": persist}


async def stream_with_receipt(scope, request, user, generate):
    if request.request_id is None:
        async with aclosing(generate(None)) as stream:
            async for event in stream:
                if "_commit" in event:
                    try:
                        async with AsyncSessionLocal.begin() as db:
                            extra = await event["_commit"](db)
                    except Exception:
                        logger.error("chat.commit_failed", exc_info=True)
                        yield stream_event({"type": "error", "code": "AGENT_ERROR", "message": "回答未能保存，请重试。"})
                        return
                    for item in extra or ():
                        yield item
                    continue
                yield event
        return

    params = {
        "scope": scope, "tenant": user["tenant_id"], "student": user["user_id"],
        "session": request.session_id, "request": request.request_id,
    }
    payload = request.model_dump(mode="json", exclude={"request_id"})
    # A missing selection and explicit auto are equivalent, including for old receipts.
    if payload.get("model_id") == "auto":
        del payload["model_id"]
    # Older unified clients omitted the search switch. Its default is disabled.
    if scope == "unified" and payload.get("enable_web_search") is False:
        del payload["enable_web_search"]
    # Old receipts can contain knowledge from outside the requested course.
    payload["course_scope_version"] = 1

    key = json.dumps(["chat", scope, params["tenant"], params["student"], params["session"]])
    if key in _ACTIVE_SESSIONS:
        yield stream_event({"type": "error", "code": "SESSION_BUSY", "message": "会话正在处理，请稍后重试。"})
        return

    _ACTIVE_SESSIONS.add(key)
    replay = None
    complete = False
    try:
        # 1. Short DB read to replay an already-completed receipt without holding a connection during LLM streaming.
        async with AsyncSessionLocal() as db:
            receipt = (await db.execute(text("""
                SELECT payload, events FROM chat_request_receipts
                WHERE scope = :scope AND tenant_id = :tenant AND user_id = :student
                  AND session_id = :session AND request_id = :request
            """), params)).mappings().one_or_none()
            if receipt:
                if receipt["payload"] != payload:
                    yield stream_event({"type": "error", "code": "REQUEST_ID_CONFLICT", "message": "请求标识已用于其他内容。"})
                    return
                replay = receipt["events"]

        if replay is None:
            # 2. Stream LLM / RAG output with no open database transaction or connection.
            recorded = []
            tokens = []
            commit_fn = None
            async with aclosing(generate(None)) as stream:
                async for event in stream:
                    if "_commit" in event:
                        commit_fn = event["_commit"]
                        continue
                    data = json.loads(event["data"])
                    kind = data["type"]
                    if kind == "done":
                        complete = True
                        continue
                    if kind == "token":
                        tokens.append(data["content"])
                    elif kind not in {"progress", "error"}:
                        recorded.append(data)
                    yield event

            # 3. Short atomic transaction to commit business writes and the replay receipt together.
            if complete:
                extra_events = []
                async with AsyncSessionLocal.begin() as db:
                    locked = await db.scalar(text(
                        "SELECT pg_try_advisory_xact_lock(hashtextextended(:key, 0))"
                    ), {"key": key})
                    if not locked:
                        yield stream_event({"type": "error", "code": "SESSION_BUSY", "message": "会话正在处理，请稍后重试。"})
                        return
                    existing = (await db.execute(text("""
                        SELECT payload, events FROM chat_request_receipts
                        WHERE scope = :scope AND tenant_id = :tenant AND user_id = :student
                          AND session_id = :session AND request_id = :request
                    """), params)).mappings().one_or_none()
                    if existing:
                        if existing["payload"] != payload:
                            yield stream_event({"type": "error", "code": "REQUEST_ID_CONFLICT", "message": "请求标识已用于其他内容。"})
                            return
                        replay = existing["events"]
                    else:
                        if commit_fn is not None:
                            extra_events = list(await commit_fn(db) or ())
                        for extra in extra_events:
                            data = json.loads(extra["data"])
                            kind = data["type"]
                            if kind == "token":
                                tokens.append(data["content"])
                            elif kind not in {"progress", "error", "done"}:
                                recorded.append(data)
                        if tokens:
                            recorded.append({"type": "token", "content": "".join(tokens)})
                        await db.execute(text("""
                            INSERT INTO chat_request_receipts
                                (scope, tenant_id, user_id, session_id, request_id, payload, events)
                            VALUES (:scope, :tenant, :student, :session, :request, :payload, :events)
                        """), {
                            **params, "payload": json.dumps(payload, ensure_ascii=False),
                            "events": json.dumps(recorded, ensure_ascii=False),
                        })
                for extra in extra_events:
                    yield extra
    except Exception:
        logger.error("chat.request_receipt_failed", exc_info=True)
        yield stream_event({"type": "error", "code": "AGENT_ERROR", "message": "回答未能保存，请重试。"})
        return
    finally:
        _ACTIVE_SESSIONS.discard(key)

    if replay is not None:
        for event in replay:
            yield stream_event(event)
    if complete or replay is not None:
        yield stream_event({"type": "done"})
