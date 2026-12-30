from uuid import UUID

from fastapi import HTTPException
from sqlalchemy import text


def row_params(exam_id: UUID, user: dict) -> dict:
    return {"id": exam_id, "tenant": user["tenant_id"], "owner": user["user_id"]}


async def owned_paper(db, params: dict, *, lock: bool = False):
    statement = """
        SELECT id, title, is_active, catalog_visible, revision, authoring_draft, paper_filename, due_date,
               EXISTS (SELECT 1 FROM questions WHERE exam_id = exams.id) AS published_once,
               (SELECT class_id FROM teaching_exam_assignments WHERE exam_id = exams.id) AS class_id,
               (SELECT course_id FROM teaching_exam_assignments WHERE exam_id = exams.id) AS course_id
        FROM exams
        WHERE id = :id AND tenant_id = :tenant AND created_by = :owner AND authoring_draft IS NOT NULL
    """
    row = (await db.execute(text(statement + (" FOR UPDATE" if lock else "")), params)).mappings().first()
    if row is None:
        raise HTTPException(404, "试卷草稿不存在")
    return dict(row)
