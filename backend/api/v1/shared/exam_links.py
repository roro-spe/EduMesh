from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import text

from backend.dependencies import get_current_user, AsyncSessionLocal
from backend.core.teaching_scope import student_exam_scope
from backend.repositories.submissions import SUBMISSION_STATUS, GRADING_TIMEOUT


router = APIRouter()


@router.get("/shareable-exams/{exam_id}")
async def get_shareable_exam(exam_id: UUID, user: dict = Depends(get_current_user)):
    async with AsyncSessionLocal() as session:
        exam = (await session.execute(text(f"""
            SELECT e.id, e.title, s.submission_id, s.submission_status
            FROM exams e
            LEFT JOIN LATERAL (
                SELECT id AS submission_id, ({SUBMISSION_STATUS}) AS submission_status
                FROM exam_submissions
                WHERE exam_id = e.id AND tenant_id = e.tenant_id AND student_id = :student_id
            ) s ON TRUE
            WHERE e.id = :exam_id AND e.tenant_id = :tenant_id AND e.is_active
              AND {student_exam_scope("e.id", owner_column="e.created_by")}
        """), {"exam_id": exam_id, "tenant_id": user["tenant_id"], "student_id": user["user_id"],
               "grading_timeout": GRADING_TIMEOUT, "viewer": user["user_id"],
               "allow_owner": user["role"] == "teacher"})).mappings().one_or_none()
    if exam is None:
        raise HTTPException(404, "试卷不存在或已停止接收答卷。")
    result = {"id": exam["id"], "title": exam["title"]}
    if exam["submission_id"] is not None:
        result["my_submission"] = {"submission_id": exam["submission_id"], "status": exam["submission_status"]}
    return result
