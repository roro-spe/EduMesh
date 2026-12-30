from fastapi import HTTPException
from sqlalchemy import text


def owner(teacher, course_id=None):
    return {"tenant": teacher["tenant_id"], "teacher": teacher["user_id"], "id": course_id}


_OWNED = "c.tenant_id = :tenant AND c.teacher_id = :teacher"
_SUMMARY = """
    SELECT c.id, c.revision, c.draft->>'title' AS title, c.updated_at, c.published_at,
           c.published IS NOT NULL AS is_published,
           c.published IS DISTINCT FROM c.draft AS has_changes,
           jsonb_array_length(c.draft->'chapters') AS chapter_count,
           ARRAY(SELECT class_id FROM teaching_course_classes WHERE course_id = c.id ORDER BY class_id) AS class_ids
"""


async def list_owned(db, teacher):
    rows = await db.execute(text(_SUMMARY + f" FROM teaching_courses c WHERE {_OWNED} ORDER BY c.updated_at DESC, c.id"),
                            owner(teacher))
    return [dict(row) for row in rows.mappings()]


async def owned_course(db, params, *, revision=None):
    query = _SUMMARY + f", c.draft FROM teaching_courses c WHERE {_OWNED} AND c.id = :id"
    if revision is not None:
        query += " FOR UPDATE OF c"
    row = (await db.execute(text(query), params)).mappings().one_or_none()
    if not row:
        raise HTTPException(404, "课程不存在")
    if revision is not None and row["revision"] != revision:
        raise HTTPException(409, "课程已在其他页面变更，请刷新后再试")
    return dict(row)
