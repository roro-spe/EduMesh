from uuid import UUID

from fastapi import APIRouter, Depends
from sqlalchemy import text

from backend.core.access import active_teacher
from backend.dependencies import AsyncSessionLocal
from backend.core.teaching_scope import teacher_exam_scope
from backend.schemas.exam import ReturnSubmissionRequest, ConfirmRequest
from backend.repositories.reviews import review_row
from backend.services.reviews import (
    require_pending_review,
    has_readable_answers,
    confirm_submission,
    return_submission,
)


router = APIRouter()


@router.get("/shareable-exams")
async def list_shareable_exams(teacher: dict = Depends(active_teacher)):
    async with AsyncSessionLocal() as session:
        exams = await session.execute(text(f"""
            SELECT id, title FROM exams
            WHERE tenant_id = :tenant_id AND is_active
              AND {teacher_exam_scope("exams.id")}
            ORDER BY created_at DESC, id
        """), {"tenant_id": teacher["tenant_id"], "viewer": teacher["user_id"]})
        return {"items": [dict(row) for row in exams.mappings()]}


@router.get("/pending-reviews")
async def get_pending_reviews(
    current_user: dict = Depends(active_teacher),
):
    """教师获取所有待确认的提交（status=pending_review）"""
    async with AsyncSessionLocal() as session:
        result = await session.execute(
            text(f"""
                SELECT
                    es.id           AS submission_id,
                    es.student_id,
                    u.username      AS student_name,
                    e.title         AS exam_title,
                    es.submitted_at,
                    es.pending_review_data
                FROM exam_submissions es
                JOIN users u ON u.id = es.student_id
                JOIN exams e ON e.id = es.exam_id
                WHERE es.tenant_id = :tenant_id
                  AND es.status    = 'pending_review'
                  AND {teacher_exam_scope("es.exam_id")}
                ORDER BY es.submitted_at DESC
            """),
            {"tenant_id": current_user["tenant_id"], "viewer": current_user["user_id"]},
        )
        rows = result.mappings().all()

    items = []
    for row in rows:
        submission_id = str(row["submission_id"])
        review_data = row["pending_review_data"] or {}
        summary = review_data.get("pre_review_summary") or {}
        pre_review = {
            "total_score": summary.get("total_score", 0),
            "full_score": summary.get("full_score", 0),
            "needs_review_count": summary.get("needs_review_count", 0),
        }
        weak_points = review_data.get("weak_points", [])

        items.append({
            "submission_id": submission_id,
            "student_name":  row["student_name"],
            "exam_title":    row["exam_title"],
            "submitted_at":  row["submitted_at"].isoformat() if row["submitted_at"] else None,
            "requires_resubmission": not has_readable_answers(review_data),
            "pre_review":    pre_review,
            "weak_points":   weak_points[:3],  # 列表只显示前3条
        })

    return {"items": items, "total": len(items)}


@router.get("/submissions/{submission_id}/review")
async def get_submission_review(
    submission_id: UUID,
    current_user:  dict = Depends(active_teacher),
):
    """教师获取已保存的预批改详情。"""
    sid = str(submission_id)
    async with AsyncSessionLocal() as session:
        row = await review_row(session, sid, current_user)
    review_data = require_pending_review(row)
    return {
        "submission_id": sid,
        "student_id": str(row["student_id"]),
        **review_data,
    }


@router.post("/submissions/{submission_id}/return-for-resubmission")
async def return_for_resubmission(
    submission_id: UUID,
    req: ReturnSubmissionRequest,
    current_user: dict = Depends(active_teacher),
):
    """Allow a fresh upload for the same attempt only when no usable answers were saved."""
    return await return_submission(submission_id, req, current_user)


@router.post("/submissions/{submission_id}/confirm")
async def confirm_review(
    submission_id: UUID,
    req:           ConfirmRequest,
    current_user:  dict = Depends(active_teacher),
):
    """锁定待复核答卷，合并教师修改并在同一事务中发布。"""
    return await confirm_submission(str(submission_id), req, current_user)
