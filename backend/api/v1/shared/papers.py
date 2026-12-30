from urllib.parse import quote
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import Response
from sqlalchemy import text

from backend.core.teaching_scope import student_exam_scope
from backend.dependencies import AsyncSessionLocal, get_current_user
from backend.repositories.papers import row_params
from backend.core.access import has_role


router = APIRouter()


@router.get("/catalog")
async def student_catalog(user: dict = Depends(get_current_user)):
    async with AsyncSessionLocal() as db:
        rows = await db.execute(text(f"""
            SELECT id, title, description, due_date,
                   CASE WHEN authoring_draft->>'source_contains_answers' = 'true' THEN NULL ELSE paper_filename END AS paper_filename
            FROM exams
            WHERE tenant_id = :tenant AND is_active AND catalog_visible
              AND {student_exam_scope("exams.id")}
            ORDER BY updated_at DESC, id DESC
        """), {"tenant": user["tenant_id"], "viewer": user["user_id"]})
        return {"items": [dict(row) for row in rows.mappings()]}


@router.get("/papers/{exam_id}")
async def student_paper(exam_id: UUID, user: dict = Depends(get_current_user)):
    params = {"id": exam_id, "tenant": user["tenant_id"], "viewer": user["user_id"],
              "allow_owner": user["role"] == "teacher"}
    async with AsyncSessionLocal() as db:
        row = (await db.execute(text(f"""
            SELECT id, title, description, due_date, authoring_draft IS NOT NULL AS managed,
                   CASE WHEN authoring_draft->>'source_contains_answers' = 'true' THEN NULL ELSE paper_filename END AS paper_filename
            FROM exams WHERE id = :id AND tenant_id = :tenant AND is_active
              AND {student_exam_scope("exams.id", owner_column="exams.created_by")}
        """), params)).mappings().first()
        if not row:
            raise HTTPException(404, "试卷不可查看")
        # Original share links historically expose the submission entry only.
        questions = []
        if row["managed"]:
            items = await db.execute(text("""
                SELECT question_no, question_type, content, score
                FROM questions WHERE exam_id = :id AND tenant_id = :tenant ORDER BY question_no
            """), params)
            questions = [dict(item) for item in items.mappings()]
        return {**dict(row), "questions": questions}


@router.get("/papers/{exam_id}/pdf")
async def paper_pdf(exam_id: UUID, user: dict = Depends(get_current_user)):
    params = row_params(exam_id, user)
    owner = user["role"] == "teacher" and await has_role(user, "teacher")
    async with AsyncSessionLocal() as db:
        paper = (await db.execute(text(f"""
            SELECT paper_pdf, paper_filename FROM exams
            WHERE id = :id AND tenant_id = :tenant AND paper_pdf IS NOT NULL
              AND ((is_active AND authoring_draft->>'source_contains_answers' IS DISTINCT FROM 'true')
                   OR (:can_edit AND created_by = :owner))
              AND {student_exam_scope("exams.id", owner_column="exams.created_by")}
        """), {**params, "can_edit": owner, "viewer": user["user_id"], "allow_owner": owner})).mappings().first()
        if not paper:
            raise HTTPException(404, "没有可查看的 PDF 卷面")
        return Response(paper["paper_pdf"], media_type="application/pdf", headers={
            "Content-Disposition": "attachment; filename*=UTF-8''" + quote(paper["paper_filename"], safe=""),
            "Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff",
        })
