import uuid
from datetime import datetime, timezone
from uuid import UUID

from fastapi import APIRouter, Depends, UploadFile, File, Form, HTTPException, status
from fastapi.responses import JSONResponse
from sqlalchemy import text

from backend.core.access import active_student
from backend.dependencies import AsyncSessionLocal
from backend.core.logger import get_logger
from backend.core.teaching_scope import student_exam_scope
from backend.repositories.submissions import GRADING_TIMEOUT, list_submissions, submission_details
from backend.services.results import published_result


router = APIRouter()
logger = get_logger(__name__)


@router.post("/submit", status_code=202)
async def submit_exam(
    exam_id: UUID     = Form(...),
    file:    UploadFile = File(...),
    current_user: dict = Depends(active_student),
):
    """
    学员提交作答 Word 试卷，触发 AI 三轨批改（异步后台）。
    立即返回 202 和 submission_id，批改在后台异步完成。
    """
    if not (file.filename or "").lower().endswith(".docx"):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="仅支持 .docx 格式",
        )

    max_size = 20 * 1024 * 1024
    content = await file.read(max_size + 1)
    if len(content) > max_size:
        raise HTTPException(413, "答卷最大支持 20 MB。")
    if not content:
        raise HTTPException(400, "答卷文件为空。")

    student_id = current_user["user_id"]
    tenant_id = current_user["tenant_id"]
    async with AsyncSessionLocal.begin() as session:
        exam_row = (await session.execute(
            text(f"""SELECT id, due_date FROM exams WHERE id = :exam_id AND tenant_id = :tenant_id AND is_active
                     AND {student_exam_scope("exams.id")}"""),
            {"exam_id": exam_id, "tenant_id": tenant_id, "viewer": student_id},
        )).mappings().one_or_none()
        if exam_row is None:
            raise HTTPException(400, "试卷不存在或已停止接收答卷。")
        if exam_row["due_date"] is not None and exam_row["due_date"] <= datetime.now(timezone.utc):
            raise HTTPException(409, "已超过试卷截止时间，无法提交答卷。")
        submission_id = await session.scalar(text("""
            INSERT INTO exam_submissions
                (id, tenant_id, exam_id, student_id, status, submitted_at, work_docx, work_state)
            VALUES (:id, :tenant_id, :exam_id, :student_id, 'ai_processing', clock_timestamp(), :content, '{}')
            ON CONFLICT (exam_id, student_id) DO UPDATE
            SET status = 'ai_processing', submitted_at = clock_timestamp(), updated_at = NOW(),
                work_docx = EXCLUDED.work_docx, work_state = EXCLUDED.work_state, work_stage = NULL,
                pending_review_data = NULL
            WHERE exam_submissions.tenant_id = EXCLUDED.tenant_id
              AND (exam_submissions.status = 'submitted' OR (
                  exam_submissions.status = 'ai_processing' AND exam_submissions.work_state IS NULL
                  AND exam_submissions.submitted_at <= NOW() - CAST(:grading_timeout AS interval)
              ))
            RETURNING id
        """), {"id": uuid.uuid4(), "tenant_id": tenant_id, "exam_id": exam_id,
               "student_id": student_id, "content": content, "grading_timeout": GRADING_TIMEOUT})
        if submission_id is None:
            existing_id = await session.scalar(text("""
                SELECT id FROM exam_submissions
                WHERE exam_id = :exam_id AND student_id = :student_id AND tenant_id = :tenant_id
            """), {"exam_id": exam_id, "student_id": student_id, "tenant_id": tenant_id})
            detail = "该试卷正在批改或已有批改结果，无法重复提交。"
            if existing_id is None:
                raise HTTPException(409, detail)
            return JSONResponse(status_code=409, content={"detail": detail, "submission_id": str(existing_id)})
    submission_id = str(submission_id)
    logger.info(
        "exam.submitted",
        submission_id=submission_id,
        student_id=current_user["user_id"],
        exam_id=exam_id,
    )

    return {
        "submission_id": submission_id,
        "status":        "ai_processing",
        "message":       "试卷已提交，AI 正在批改中，完成后等待教师确认。",
    }


@router.get("/my-submissions")
async def list_my_submissions(
    current_user: dict = Depends(active_student),
):
    """学员查询自己所有的试卷提交记录"""
    async with AsyncSessionLocal() as session:
        rows = await list_submissions(session, current_user)
    return {
        "items": [
            {
                "submission_id": str(r["submission_id"]),
                "exam_id":       str(r["exam_id"]),
                "exam_title":    r["exam_title"] or "",
                "status":        r["status"],
                "submitted_at":  r["submitted_at"].isoformat() if r["submitted_at"] else None,
            }
            for r in rows
        ]
    }


@router.get("/my-submissions/{submission_id}")
async def get_my_submission(
    submission_id: UUID,
    current_user:  dict = Depends(active_student),
):
    """
    学员查询批改状态与结果。
    - 未发布（ai_processing / pending_review）：只返回状态，等待
    - 已发布（published）：返回完整批改结果（逐题 + 薄弱点）
    """
    sid = str(submission_id)
    async with AsyncSessionLocal() as session:
        row, reviews = await submission_details(session, current_user, sid)
    if not row:
        raise HTTPException(status_code=404, detail="提交记录不存在")

    # 未发布：只返回状态，让学员继续轮询
    if row["status"] != "published":
        result = {"submission_id": sid, "exam_id": str(row["exam_id"]), "status": row["status"]}
        if row["status"] == "submitted" and row["error_message"]:
            result["error_message"] = row["error_message"]
        return result

    return published_result(sid, row, reviews)
