"""Published classroom courses are private. Legacy knowledge-base courses stay public within a tenant."""
import re

from fastapi import HTTPException
from sqlalchemy import text

from backend.dependencies import AsyncSessionLocal


def is_managed(course_id):
    return bool(course_id and re.fullmatch(r"tc-[0-9a-f]{32}", course_id))


VISIBLE_COURSES = """
    SELECT c.id, c.published FROM teaching_courses c
    JOIN users viewer ON viewer.id = :viewer AND viewer.tenant_id = c.tenant_id AND viewer.is_active
    WHERE c.tenant_id = :tenant AND c.published IS NOT NULL
      AND ((viewer.role = 'teacher' AND c.teacher_id = viewer.id) OR
           (viewer.role = 'student' AND EXISTS (
              SELECT 1 FROM teaching_course_classes scope
              JOIN teaching_classes cl ON cl.id = scope.class_id
                AND cl.tenant_id = c.tenant_id AND cl.teacher_id = c.teacher_id
              JOIN teaching_class_members m ON m.class_id = cl.id AND m.student_id = viewer.id
              WHERE scope.course_id = c.id
           )))
"""


async def visible_courses(db, user, *, summary=False):
    query = VISIBLE_COURSES
    if summary:
        query = query.replace("SELECT c.id, c.published", """SELECT c.id, jsonb_build_object(
            'title', c.published->>'title', 'description', c.published->>'description',
            'document_count', jsonb_array_length(c.published->'chapters')
        ) AS published""", 1)
    rows = await db.execute(text(query + " ORDER BY c.updated_at DESC, c.id"), {
        "tenant": user["tenant_id"], "viewer": user["user_id"],
    })
    return {row.id: row.published for row in rows}


async def visible_course_chapter_titles(db, user):
    query = VISIBLE_COURSES.replace("SELECT c.id, c.published", """SELECT c.id, jsonb_build_object(
            'title', c.published->>'title',
            'chapters', COALESCE((
                SELECT jsonb_agg(jsonb_build_object('id', ch->>'id', 'title', ch->>'title'))
                FROM jsonb_array_elements(c.published->'chapters') ch
            ), '[]'::jsonb)
        ) AS published""", 1)
    rows = await db.execute(text(query + " ORDER BY c.updated_at DESC, c.id"), {
        "tenant": user["tenant_id"], "viewer": user["user_id"],
    })
    return {row.id: row.published for row in rows}


async def published_course(db, course_id, user):
    row = (await db.execute(text(VISIBLE_COURSES + " AND c.id = :course"), {
        "tenant": user["tenant_id"], "viewer": user["user_id"], "course": course_id,
    })).first()
    if not row:
        raise HTTPException(404, "课程不存在或未向当前班级开放")
    return row.published


async def check_course_access(course_id, user):
    # Check before serving a cached response or opening an event stream.
    if is_managed(course_id):
        async with AsyncSessionLocal() as db:
            await published_course(db, course_id, user)


def catalog_entry(course_id, snapshot, *, include_content=True):
    return {
        "course_id": course_id, "title": snapshot["title"], "description": snapshot["description"],
        "document_count": len(snapshot["chapters"]) if include_content else snapshot["document_count"],
        "documents": [
            {"document_id": chapter["id"], "title": chapter["title"], "chunks": [
                {"chunk_index": 0, "source_name": chapter["title"], "content": chapter["content"]},
            ]} for chapter in snapshot["chapters"]
        ] if include_content else [],
    }
