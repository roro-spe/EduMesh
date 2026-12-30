from backend.core.telemetry import record_outcome
# backend/api/v1/qa.py

import json
import asyncio
from contextlib import aclosing
from hashlib import sha256
from typing import Literal
from uuid import UUID, uuid4

from sqlalchemy import text
from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from pymilvus.exceptions import MilvusException
from langchain_core.messages import AIMessage, HumanMessage

from backend.agents.qa.graph import build_qa_graph
from backend.dependencies import AsyncSessionLocal, get_current_user
from backend.core.logger import get_logger
from backend.core.chat_receipts import CourseId, ChatEventSourceResponse, commit_event, stream_event, stream_with_receipt
from backend.core.knowledge_base import COLLECTION_NAME, KnowledgeBaseClient, active_revisions
from backend.core.course_scope import catalog_entry, check_course_access, published_course, visible_courses, is_managed
from backend.core.llm_factory import ChatModelId, ChatModelUnavailable, select_chat_model

router = APIRouter()
logger = get_logger(__name__)


@router.get("/courses")
async def list_courses(view: Literal["full", "summary"] = "full", current_user: dict = Depends(get_current_user)):
    """List the courses backed by active documents in this teaching space."""
    async with AsyncSessionLocal() as db:
        rows = await db.execute(text("""
            SELECT course_id, count(*) AS document_count FROM knowledge_document_versions
            WHERE tenant_id = :tenant AND btrim(course_id) <> ''
            GROUP BY course_id ORDER BY course_id
        """), {"tenant": current_user["tenant_id"]})
        courses = [dict(row) for row in rows.mappings()]
        managed = await visible_courses(db, current_user, summary=view == "summary")

    if view == "summary":
        return {"items": [catalog_entry(key, snapshot, include_content=False) for key, snapshot in managed.items()] + courses}

    async def load_content(course_id: str) -> list[dict]:
        try:
            revisions = await active_revisions(current_user["tenant_id"], course_id)
            if not revisions:
                return []
            storage_ids = list(revisions)
            filter_text = (
                f'tenant_id == {json.dumps(current_user["tenant_id"], ensure_ascii=False)} '
                f'and course_id == {json.dumps(course_id, ensure_ascii=False)} '
                f'and document_id in [{", ".join(json.dumps(item, ensure_ascii=False) for item in storage_ids)}]'
            )
            client = KnowledgeBaseClient()
            rows = await asyncio.to_thread(
                client._client.query,
                collection_name=COLLECTION_NAME,
                filter=filter_text,
                output_fields=["document_id", "source_name", "chunk_index", "content"],
                timeout=8,
            )
            grouped: dict[str, dict] = {}
            for row in sorted(rows, key=lambda item: (str(item.get("document_id", "")), item.get("chunk_index", 0))):
                storage_id = str(row.get("document_id") or "")
                document_id = revisions.get(storage_id, (storage_id, course_id))[0]
                document = grouped.setdefault(document_id, {"document_id": document_id, "title": "", "chunks": []})
                source_name = str(row.get("source_name") or "课程讲义")
                if not document["title"]:
                    document["title"] = source_name.split(" 第", 1)[0].strip() or source_name
                content = str(row.get("content") or "").strip()
                if content and len(document["chunks"]) < 24:
                    document["chunks"].append({
                        "source_name": source_name,
                        "chunk_index": int(row.get("chunk_index") or 0),
                        "content": content,
                    })
            return list(grouped.values())
        except Exception:
            logger.warning("qa.course_content_unavailable", course_id=course_id, exc_info=True)
            return []

    for course in courses:
        course["documents"] = await load_content(course["course_id"])
    return {"items": [catalog_entry(key, snapshot) for key, snapshot in managed.items()] + courses}


@router.get("/courses/{course_id}/title")
async def classroom_course_title(course_id: str, current_user: dict = Depends(get_current_user)):
    async with AsyncSessionLocal() as db:
        course = await published_course(db, course_id, current_user)
        return {"title": course["title"]}


@router.get("/courses/{course_id}/chapters")
async def list_course_chapters(course_id: str, current_user: dict = Depends(get_current_user)):
    if is_managed(course_id):
        async with AsyncSessionLocal() as db:
            snapshot = await published_course(db, course_id, current_user)
        return {"items": [{"chapter_id": f"{item['id']}:0", "title": item["title"]} for item in snapshot["chapters"]]}
    revisions = await active_revisions(current_user["tenant_id"], course_id)
    storage_ids = list(revisions)
    if not storage_ids:
        raise HTTPException(404, "课程不存在")
    expression = (f'tenant_id == {json.dumps(current_user["tenant_id"], ensure_ascii=False)} '
                  f'and course_id == {json.dumps(course_id, ensure_ascii=False)} '
                  f'and document_id in [{", ".join(json.dumps(item, ensure_ascii=False) for item in storage_ids)}]')
    rows = await _public_chapter_query(expression, ["document_id", "source_name", "chunk_index"])
    items = []
    seen = set()
    for row in sorted(rows, key=lambda item: (str(item.get("document_id", "")), item.get("chunk_index", 0))):
        revision = revisions.get(str(row.get("document_id")))
        if revision is None:
            continue
        logical = revision[0]
        chapter_id = f"{logical}:{int(row.get('chunk_index') or 0)}"
        if chapter_id in seen:
            continue
        seen.add(chapter_id)
        items.append({"chapter_id": chapter_id, "title": row.get("source_name") or logical})
    return {"items": items}


@router.get("/courses/{course_id}/chapters/content")
async def course_chapter_content(course_id: str, chapter_id: str, current_user: dict = Depends(get_current_user)):
    if is_managed(course_id):
        async with AsyncSessionLocal() as db:
            snapshot = await published_course(db, course_id, current_user)
        document_id, suffix = chapter_id.rsplit(":", 1) if ":" in chapter_id else ("", "")
        if suffix != "0":
            raise HTTPException(400, "班级课程章节必须使用 :0")
        chapter = next((item for item in snapshot["chapters"] if item["id"] == document_id), None)
        if chapter is None:
            raise HTTPException(404, "课程章节不存在")
        return {"chapter_id": chapter_id, "title": chapter["title"], "content": chapter["content"]}
    try:
        document_id, chunk_text = chapter_id.rsplit(":", 1)
        chunk_index = int(chunk_text)
        if not document_id or chunk_index < 0:
            raise ValueError
    except (ValueError, AttributeError):
        raise HTTPException(400, "chapter_id 必须为 document_id:chunk_index") from None
    revisions = await active_revisions(current_user["tenant_id"], course_id)
    storage_id = next((storage for storage, value in revisions.items() if value[0] == document_id), None)
    if storage_id is None:
        raise HTTPException(404, "课程章节不存在")
    expression = (f'tenant_id == {json.dumps(current_user["tenant_id"], ensure_ascii=False)} '
                  f'and course_id == {json.dumps(course_id, ensure_ascii=False)} '
                  f'and document_id == {json.dumps(storage_id, ensure_ascii=False)} '
                  f'and chunk_index == {chunk_index}')
    rows = await _public_chapter_query(expression, ["source_name", "content"], limit=1)
    if not rows:
        raise HTTPException(404, "课程章节不存在")
    row = rows[0]
    return {"chapter_id": chapter_id, "title": row.get("source_name") or document_id,
            "content": row.get("content") or ""}


async def _public_chapter_query(expression, fields, **kwargs):
    def fetch():
        client = KnowledgeBaseClient()
        return client._client.query(collection_name=COLLECTION_NAME, filter=expression,
                                    output_fields=fields, timeout=8, **kwargs)

    try:
        return await asyncio.to_thread(fetch)
    except (MilvusException, OSError, TimeoutError) as error:
        logger.warning("qa.course_content_unavailable", error_type=type(error).__name__)
        raise HTTPException(503, "讲义存储暂不可用，请稍后重试") from None


# ── 请求 / 响应模型 ───────────────────────────────────────────

class ChatRequest(BaseModel):
    """客户端发送聊天请求的数据结构"""
    session_id:        str        = Field(..., description="会话 ID，用于区分不同对话窗口")
    course_id:         CourseId | None = Field(None, description="课程 ID（可选），限定检索范围")
    message:           str        = Field(..., min_length=1, max_length=2000, description="用户提问内容")
    enable_web_search: bool       = Field(False, description="低置信度时是否启用 Web 搜索补充")
    request_id:        UUID | None = None
    model_id:          ChatModelId = "auto"


class ChatResponse(BaseModel):
    """非流式聊天的响应结构"""
    session_id:    str
    answer:        str          # 最终回答文本
    answer_mode:   str          # "rag" / "web_augmented" / "llm_direct" / "general"
    confidence:    float        # 知识库检索置信度（0~1）
    sources:       list[str]    # 来源标注（文档名称或 URL）
    fallback_used: bool         # 是否触发了降级（如 Web 搜索或纯 LLM 回答）


class SessionMessage(BaseModel):
    """单条历史消息"""
    role:       str   # "user" 或 "assistant"
    content:    str
    created_at: str   # 对话完成时间
    meta:       dict | None = None


class HistoryResponse(BaseModel):
    """历史记录响应"""
    session_id:  str
    messages:    list[SessionMessage]
    summary:     str | None           # 由 save_memory_node 生成的对话摘要
    total_turns: int                  # 用户提问的总次数


_SESSION_FILTER = "tenant_id = :tenant AND user_id = :student AND session_id = :session"


def _session_params(user, session_id, course_id):
    return {
        "tenant": user["tenant_id"], "student": user["user_id"],
        "session": session_id, "course": course_id,
    }


def _summary_thread_id(params):
    scope = json.dumps(list(params.values()), ensure_ascii=False, separators=(",", ":"))
    return "qa-course-" + sha256(scope.encode("utf-8")).hexdigest()


async def _load_summary(db, params):
    return await db.scalar(text("""
        SELECT summary FROM qa_sessions
        WHERE thread_id = :thread_id AND tenant_id = :tenant AND student_id = :student
    """), {**params, "thread_id": _summary_thread_id(params)})


async def _save_summary(db, params, summary):
    if params["course"] is None or not summary:
        return
    await db.execute(text("""
        INSERT INTO qa_sessions (tenant_id, student_id, course_id, thread_id, summary, summary_version)
        VALUES (:tenant, :student, :course, :thread_id, :summary, 1)
        ON CONFLICT (thread_id) DO UPDATE
        SET summary = EXCLUDED.summary, summary_version = qa_sessions.summary_version + 1, updated_at = now()
        WHERE qa_sessions.tenant_id = EXCLUDED.tenant_id AND qa_sessions.student_id = EXCLUDED.student_id
    """), {**params, "thread_id": _summary_thread_id(params), "summary": summary})


async def _load_turns(db, params, *, recent=False):
    suffix = "ORDER BY id DESC LIMIT 20" if recent else "ORDER BY id"
    # Keep old turns visible in the unscoped timeline, but never reuse them as model context.
    scoped_only = "AND jsonb_exists(meta, 'course_id')" if recent else ""
    rows = (await db.execute(text(f"""
        SELECT question, answer, created_at, meta FROM qa_chat_turns
        WHERE {_SESSION_FILTER}
          AND (meta->>'course_id') IS NOT DISTINCT FROM CAST(:course AS TEXT)
          {scoped_only} {suffix}
    """), params)).mappings().all()
    return list(reversed(rows)) if recent else rows


async def _initial_state(db, req, user):
    params = _session_params(user, req.session_id, req.course_id)
    messages = []
    for turn in await _load_turns(db, params, recent=True):
        messages.append(HumanMessage(content=turn["question"]))
        if req.course_id is not None or turn["meta"].get("answer_mode") != "rag":
            messages.append(AIMessage(content=turn["answer"]))
    messages.append(HumanMessage(content=req.message))
    return {
        "messages": messages,
        "student_id": user["user_id"],
        "tenant_id": user["tenant_id"],
        "session_id": req.session_id,
        "course_id": req.course_id,
        "enable_web_search": req.enable_web_search and req.model_id != "local-qwen",
        "web_search_results": [],
        "persisted_history": True,
        "course_history": True,
        "existing_summary": await _load_summary(db, params) if req.course_id is not None else None,
    }


@router.post("/chat", response_model=ChatResponse)
async def chat(req: ChatRequest, current_user: dict = Depends(get_current_user)):
    await check_course_access(req.course_id, current_user)
    tokens = []
    meta = {}
    async with aclosing(_chat_events(req, current_user)) as events:
        async for event in events:
            payload = json.loads(event["data"])
            match payload["type"]:
                case "token":
                    tokens.append(payload["content"])
                case "meta":
                    meta = {key: value for key, value in payload.items() if key != "type"}
                case "done":
                    return ChatResponse(answer="".join(tokens), **meta)
                case "error":
                    code = payload.get("code", "AGENT_ERROR")
                    status_code = {
                        "SESSION_BUSY": 409, "REQUEST_ID_CONFLICT": 409, "MODEL_UNAVAILABLE": 503,
                    }.get(code, status.HTTP_500_INTERNAL_SERVER_ERROR)
                    raise HTTPException(
                        status_code=status_code,
                        detail={"code": code, "message": payload["message"]},
                    )
    raise HTTPException(status.HTTP_500_INTERNAL_SERVER_ERROR, "问答未完成，请重试。")


@router.post("/chat/stream")
async def chat_stream(req: ChatRequest, current_user: dict = Depends(get_current_user)):
    await check_course_access(req.course_id, current_user)
    return ChatEventSourceResponse(_chat_events(req, current_user))


def _chat_events(req, user):
    # Assign a request ID internally for older clients so all turns use the same session lock.
    if req.request_id is None:
        req = req.model_copy(update={"request_id": uuid4()})

    # 只对这些生成节点产生的 LLM token 进行流式输出
    _GENERATE_NODES = {"generate_rag", "generate_direct", "generate_general", "clarify_course"}

    # 节点开始时的友好进度标签（映射到中文）
    _PROGRESS_LABELS = {
        "classify_query":      "理解问题中...",
        "hyde_generate":       "理解问题中...",
        "multi_query_rewrite": "改写查询中...",
        "retrieve":            "召回相关文档...",
        "web_search":          "搜索互联网...",
        "generate_general":    "思考中...",
    }

    # 异步生成器，产出 SSE 事件（格式为 {"data": "<json>"}）
    async def event_generator(_db):
        answer_mode = "llm_direct"   # 默认值
        confidence  = 0.0
        fallback_used = False
        sources: list[str] = []
        citations: list[dict] = []
        streamed_tokens = []
        final_answer = ""

        try:
            graph = build_qa_graph(checkpointed=False)
            async with AsyncSessionLocal() as read_db:
                initial_state = await _initial_state(read_db, req, user)
            summary = initial_state.get("existing_summary")
            with select_chat_model(req.model_id) as model_selection:
                async with aclosing(graph.astream_events(initial_state, version="v2")) as graph_events:
                    async for event in graph_events:
                        evt = event["event"]
                        node = event.get("metadata", {}).get("langgraph_node", "")

                        if evt == "on_chain_start" and node in _PROGRESS_LABELS:
                            yield stream_event({"type": "progress", "stage": _PROGRESS_LABELS[node]})
                        elif evt == "on_chat_model_stream" and node in _GENERATE_NODES:
                            chunk = event["data"].get("chunk")
                            if chunk and isinstance(chunk.content, str) and chunk.content:
                                streamed_tokens.append(chunk.content)
                                yield stream_event({"type": "token", "content": chunk.content})
                        elif evt == "on_chain_end" and node in _GENERATE_NODES:
                            output = event["data"].get("output", {})
                            if isinstance(output, dict):
                                final_answer = output.get("answer", final_answer)
                                fallback_used = output.get("fallback_used", fallback_used)
                                answer_mode = output.get("answer_mode") or answer_mode
                                if output.get("sources") is not None:
                                    sources = output["sources"]
                                if output.get("citations") is not None:
                                    citations = output["citations"]
                                result_confidence = (output.get("structured_output") or {}).get("confidence")
                                if result_confidence is not None:
                                    confidence = result_confidence
                        elif evt == "on_chain_end" and node == "save_memory":
                            output = event["data"].get("output")
                            if isinstance(output, dict) and "existing_summary" in output:
                                summary = output["existing_summary"]

        except ChatModelUnavailable as error:
            yield stream_event(error.event())
            return
        except Exception as e:
            # 流式过程中发生异常 → 推送错误事件，并终止流
            logger.error("chat_stream.error", error_type=type(e).__name__)
            yield stream_event({"type": "error", "code": "AGENT_ERROR", "message": "流式输出异常，请重试。"})
            return

        if not final_answer.strip():
            yield stream_event({"type": "error", "code": "AGENT_ERROR", "message": "服务没有返回回答，请重试。"})
            return
        streamed = "".join(streamed_tokens)
        if not streamed:
            yield stream_event({"type": "token", "content": final_answer})
            streamed = final_answer
        elif final_answer.startswith(streamed) and final_answer != streamed:
            yield stream_event({"type": "token", "content": final_answer[len(streamed):]})
            streamed = final_answer

        meta = {
            "session_id": req.session_id,
            "answer_mode": answer_mode,
            "confidence": confidence,
            "sources": sources,
            "citations": citations,
            "fallback_used": fallback_used,
            **model_selection.metadata(),
        }
        params = _session_params(user, req.session_id, req.course_id)

        async def persist(write_db):
            await write_db.execute(text("""
                INSERT INTO qa_chat_turns (tenant_id, user_id, session_id, question, answer, meta)
                VALUES (:tenant, :student, :session, :question, :answer, :meta)
            """), {
                **params, "question": req.message, "answer": streamed,
                "meta": json.dumps({**meta, "course_id": req.course_id}, ensure_ascii=False),
            })
            await _save_summary(write_db, params, summary)
            record_outcome(fallback_used=fallback_used)
            return [stream_event({"type": "meta", **meta})]

        yield commit_event(persist)
        yield stream_event({"type": "done"})

    return stream_with_receipt("qa", req, user, event_generator)


@router.get("/sessions/{session_id}/history", response_model=HistoryResponse)
async def get_session_history(
    session_id: str,
    current_user: dict = Depends(get_current_user),
    course_id: CourseId | None = None,
):
    await check_course_access(course_id, current_user)
    params = _session_params(current_user, session_id, course_id)
    async with AsyncSessionLocal() as db:
        summary = await _load_summary(db, params)
        rows = await _load_turns(db, params)
    messages = [
        SessionMessage(
            role=role, content=row[field], created_at=row["created_at"].isoformat(),
            meta=row["meta"] if role == "assistant" else None,
        )
        for row in rows
        for role, field in (("user", "question"), ("assistant", "answer"))
    ]
    return HistoryResponse(
        session_id=session_id, messages=messages, summary=summary, total_turns=len(rows),
    )
