"""Transaction-scoped operations for student resume versions."""

import re
from typing import Annotated, Literal
from uuid import UUID, uuid4

from fastapi import HTTPException
from pydantic import BaseModel, StringConstraints
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession


class ResumeVersionDraft(BaseModel):
    name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
    content: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200000)]
    source: Literal["edited", "resume_review", "interview_report", "assistant"] = "edited"
    parent_version_id: UUID | None = None
    source_review_id: UUID | None = None
    source_interview_session_id: UUID | None = None


def owner_params(user: dict) -> dict:
    return {"tenant_id": user["tenant_id"], "student_id": user["user_id"]}


async def get_owned_version(db: AsyncSession, owner: dict, version_id: UUID | str, *, lock: bool = False):
    query = """
        SELECT v.id, v.version_no, v.name, v.content, v.source, v.source_review_id,
               v.parent_version_id, i.session_id AS source_interview_session_id, v.created_at
        FROM resume_versions v
        LEFT JOIN interview_sessions i ON i.id = v.source_interview_session_id
            AND i.tenant_id = v.tenant_id AND i.student_id = v.student_id
        WHERE v.id = :id AND v.tenant_id = :tenant_id AND v.student_id = :student_id
    """
    if lock:
        query += " FOR UPDATE OF v"
    row = (await db.execute(text(query), {**owner, "id": version_id})).mappings().one_or_none()
    if row is None:
        raise HTTPException(404, "简历版本不存在")
    return row


async def insert_resume_version(db: AsyncSession, owner: dict, *, name: str, content: str,
                                source: str, parent_version_id=None, source_review_id=None,
                                source_interview_session_id=None) -> dict:
    # One transaction-scoped lock per owner serializes numbering, including uploads.
    await db.execute(text("SELECT pg_advisory_xact_lock(hashtextextended(:owner, 0))"),
                     {"owner": f"resume-version:{owner['tenant_id']}:{owner['student_id']}"})
    number = await db.scalar(text("""
        SELECT COALESCE(MAX(version_no), 0) + 1 FROM resume_versions
        WHERE tenant_id = :tenant_id AND student_id = :student_id
    """), owner)
    row = (await db.execute(text("""
        INSERT INTO resume_versions (
            id, tenant_id, student_id, version_no, name, content, source,
            parent_version_id, source_review_id, source_interview_session_id
        ) VALUES (
            :id, :tenant_id, :student_id, :version_no,
            :name, :content, :source, :parent_version_id, :source_review_id, :source_interview_session_id
        )
        RETURNING id, version_no, name, content, source, parent_version_id, source_review_id,
                  source_interview_session_id, created_at
    """), {**owner, "id": uuid4(), "version_no": number, "name": name, "content": content, "source": source,
           "parent_version_id": parent_version_id, "source_review_id": source_review_id,
           "source_interview_session_id": source_interview_session_id})).mappings().one()
    return dict(row)


async def create_resume_version(db: AsyncSession, owner: dict, draft: ResumeVersionDraft) -> dict:
    """Validate lineage and append a version within the caller's transaction."""
    if "\x00" in draft.content or "\x00" in draft.name:
        raise HTTPException(422, "简历标题或正文含有无效字符")
    parent_id = draft.parent_version_id
    if draft.source == "resume_review" and draft.source_review_id is None:
        raise HTTPException(422, "缺少来源简历审查")
    if draft.source == "interview_report" and draft.source_interview_session_id is None:
        raise HTTPException(422, "缺少来源面试报告")
    if draft.source_review_id:
        review = (await db.execute(text("""
            SELECT version_id FROM resume_reviews
            WHERE id = :id AND tenant_id = :tenant_id AND student_id = :student_id AND status = 'done'
            FOR KEY SHARE
        """), {**owner, "id": draft.source_review_id})).mappings().one_or_none()
        if review is None:
            raise HTTPException(404, "已完成的简历审查记录不存在")
        if review["version_id"] is None or (parent_id and parent_id != review["version_id"]):
            raise HTTPException(409, "来源审查未关联此简历版本")
        parent_id = review["version_id"]
    interview_id = None
    if draft.source_interview_session_id:
        interview = (await db.execute(text("""
            SELECT id, resume_version_id FROM interview_sessions
            WHERE session_id = :id AND tenant_id = :tenant_id AND student_id = :student_id
              AND status = 'finished' AND report IS NOT NULL
        """), {**owner, "id": str(draft.source_interview_session_id)})).mappings().one_or_none()
        if interview is None:
            raise HTTPException(404, "已完成的面试报告不存在")
        if interview["resume_version_id"] is None or (parent_id and parent_id != interview["resume_version_id"]):
            raise HTTPException(409, "来源面试未关联此简历版本")
        parent_id = interview["resume_version_id"]
        interview_id = interview["id"]
    if parent_id:
        parent = await get_owned_version(db, owner, parent_id)
        if not parent["content"].strip():
            raise HTTPException(409, "来源简历尚无可编辑正文")
    result = await insert_resume_version(
        db, owner, name=draft.name, content=draft.content, source=draft.source,
        parent_version_id=parent_id, source_review_id=draft.source_review_id,
        source_interview_session_id=interview_id,
    )
    result["source_interview_session_id"] = draft.source_interview_session_id
    return result


def build_resume_draft(version, *, source: str, suggestions: list, **references) -> dict:
    """Use original resume text and present actionable report feedback separately."""
    original = version["content"].strip()
    if not original:
        raise HTTPException(409, "该版本没有可编辑的简历正文")
    paragraphs = re.split(r"\s*---PAGE BREAK---\s*", original)
    content = "\n\n".join("\n".join(line.rstrip() for line in block.splitlines()).strip()
                          for block in paragraphs if block.strip())
    return {
        "name": f"{version['name'][:195]} 修改稿",
        "content": content, "source": source, "parent_version_id": version["id"],
        "suggestions": [item for item in suggestions if isinstance(item, str) and item.strip()],
        **references,
    }
