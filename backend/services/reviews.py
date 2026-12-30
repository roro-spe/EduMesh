from uuid import UUID

from fastapi import HTTPException
from sqlalchemy import text

from backend.agents.exam.nodes import apply_teacher_decision_node, publish_results
from backend.dependencies import AsyncSessionLocal
from backend.core.logger import get_logger
from backend.schemas.exam import ReturnSubmissionRequest, ConfirmRequest
from backend.repositories.reviews import review_row


logger = get_logger(__name__)


def require_pending_review(row) -> dict:
    if row is None:
        raise HTTPException(404, "找不到该提交记录")
    if row["status"] != "pending_review":
        raise HTTPException(409, "试卷当前不在待复核状态")
    review_data = row["pending_review_data"]
    if review_data is None:
        raise HTTPException(409, "这份旧答卷缺少已保存的预批改结果，无法复核。")
    return review_data


def has_readable_answers(review_data: dict | None) -> bool:
    summary = (review_data or {}).get("pre_review_summary") or {}
    return any(str(item.get("student_answer") or "").strip() for item in summary.get("by_question") or [])


async def return_submission(submission_id: UUID, req: ReturnSubmissionRequest, current_user: dict):
    """Allow a fresh upload for the same attempt only when no usable answers were saved."""
    params = {"id": submission_id, "tenant_id": current_user["tenant_id"], "viewer": current_user["user_id"]}
    async with AsyncSessionLocal.begin() as session:
        row = await review_row(session, submission_id, current_user, lock=True)
        if row is None:
            raise HTTPException(404, "找不到该提交记录")
        if row["status"] != "pending_review" or row["submitted_at"] != req.submitted_at:
            raise HTTPException(409, "答卷状态已更新，请刷新列表")
        if has_readable_answers(row["pending_review_data"]):
            raise HTTPException(409, "答卷含有效作答，请继续复核")
        await session.execute(text("""
            UPDATE exam_submissions SET status = 'submitted', updated_at = NOW(),
                pending_review_data = COALESCE(pending_review_data, '{}'::jsonb)
                    || jsonb_build_object('error_message', CAST(:message AS text))
            WHERE id = :id AND tenant_id = :tenant_id
        """), {**params, "message": "教师已退回答卷，请核对试卷题号和作答内容后重新上传。"})
    logger.info("exam.returned_for_resubmission", submission_id=str(submission_id), teacher_id=current_user["user_id"])
    return {"submission_id": str(submission_id), "status": "submitted"}


async def confirm_submission(submission_id: str, req: ConfirmRequest, current_user: dict):
    """锁定待复核答卷，合并教师修改并在同一事务中发布。"""
    if req.action not in ("approve", "modify"):
        raise HTTPException(400, "action 只能为 approve 或 modify")

    async with AsyncSessionLocal.begin() as session:
        row = await review_row(session, submission_id, current_user, lock=True)
        review_data = require_pending_review(row)
        if not has_readable_answers(review_data):
            raise HTTPException(409, "答卷未提取到有效作答，无法发布。")
        answers = review_data["pre_review_summary"]["by_question"]
        questions = {str(item["question_id"]): item["full_score"] for item in answers}
        standard_questions = {
            str(item.id): item.score for item in (await session.execute(
                text("SELECT id, score FROM questions WHERE exam_id = :exam_id AND tenant_id = :tenant_id"),
                {"exam_id": row["exam_id"], "tenant_id": current_user["tenant_id"]},
            ))
        }
        if not standard_questions or questions != standard_questions:
            raise HTTPException(409, "预批改题目或满分与当前试卷不一致，无法发布。")

        if any(
            item.question_id not in questions
            or (item.new_score is not None and (item.new_score < 0 or item.new_score > questions[item.question_id]))
            for item in req.modifications
        ):
            raise HTTPException(422, "复核题号或评分超出试卷范围")

        state = {
            **review_data,
            "submission_id": submission_id,
            "teacher_decision": {
                "action": req.action,
                "modifications": [item.model_dump(exclude_none=True) for item in req.modifications],
                "teacher_id": current_user["user_id"],
            },
        }
        try:
            state.update(await apply_teacher_decision_node(state))
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
        result = await publish_results(state, session)

    structured = result.get("structured_output", {}) or {}

    logger.info(
        "exam.published",
        submission_id=submission_id,
        teacher_id=current_user["user_id"],
        final_score=structured.get("final_score", 0),
    )

    return {
        "submission_id":       submission_id,
        "status":              "published",
        "final_score":         structured.get("final_score", 0),
        "full_score":          structured.get("full_score", 0),
        "score_rate":          structured.get("score_rate", 0),
        "weak_points":         structured.get("weak_points", []),
        "weak_points_summary": structured.get("weak_points_summary", ""),
    }
