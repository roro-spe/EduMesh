"""Teacher knowledge queue."""

import asyncio
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import text

from backend.core.knowledge_base import BGEMEmbedder, DocumentChunk, KnowledgeBaseClient
from backend.core.logger import get_logger
from backend.dependencies import AsyncSessionLocal
from backend.core.access import active_teacher
from backend.core.course_scope import is_managed


router = APIRouter()
logger = get_logger(__name__)


class PendingDecision(BaseModel):
    action: Literal["resolved", "dismissed"]
    answer: str = Field("", max_length=1000)
    course_id: str = Field("", max_length=64)


@router.get("/pending")
async def list_pending(user: dict = Depends(active_teacher)):
    async with AsyncSessionLocal() as db:
        rows = await db.execute(text("""
            SELECT id, question, confidence, created_at
            FROM knowledge_pending_queue
            WHERE tenant_id = :tenant AND status = 'pending'
            ORDER BY created_at DESC, id LIMIT 100
        """), {"tenant": user["tenant_id"]})
        return {"items": [dict(row) for row in rows.mappings()]}


def index_answer(item_id: UUID, question: str, answer: str, course_id: str, tenant_id: str):
    content = f"问题：{question[:200]}\n答案：{answer}"
    if len(content.encode("utf-8")) > 4096:
        raise ValueError("知识条目超过向量库长度限制")
    dense, sparse = BGEMEmbedder.get_instance().encode_query(content)
    KnowledgeBaseClient().upsert_chunks([DocumentChunk(
        id=item_id.hex, content=content, embedding=dense, sparse_embedding=sparse,
        course_id=course_id, document_id=str(item_id), source_name="教师审核补充",
        chunk_type="text", chunk_index=0, version="1.0", tenant_id=tenant_id,
    )])


@router.post("/pending/{item_id}/decision")
async def decide_pending(
    item_id: UUID, decision: PendingDecision, user: dict = Depends(active_teacher),
):
    answer = decision.answer.strip()
    course_id = decision.course_id.strip()
    if decision.action == "resolved" and not answer:
        raise HTTPException(422, "请输入审核后的答案")
    if decision.action == "resolved" and is_managed(course_id):
        raise HTTPException(422, "班级私有课程请前往「课程管理」维护讲义，不能写入公共知识库")
    params = {"id": item_id, "tenant": user["tenant_id"]}
    async with AsyncSessionLocal.begin() as db:
        current = (await db.execute(text("""
            SELECT question, status FROM knowledge_pending_queue
            WHERE id = :id AND tenant_id = :tenant FOR UPDATE
        """), params)).mappings().one_or_none()
        if current is None:
            raise HTTPException(404, "知识条目不存在")
        if current["status"] != "pending":
            raise HTTPException(409, "知识条目已处理")
        if decision.action == "resolved":
            try:
                await asyncio.to_thread(
                    index_answer, item_id, current["question"], answer,
                    course_id, user["tenant_id"],
                )
            except Exception:
                logger.error("knowledge.pending_index_failed", exc_info=True)
                raise HTTPException(503, "暂时无法写入知识库，请重试")
        await db.execute(text("""
            UPDATE knowledge_pending_queue
            SET status = :status, resolved_by = :reviewer, resolved_at = NOW()
            WHERE id = :id AND tenant_id = :tenant
        """), {**params, "status": decision.action, "reviewer": user["user_id"]})
    return {"id": item_id, "status": decision.action}
