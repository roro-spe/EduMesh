"""从已提交的阶段继续执行试卷预批改。"""

import asyncio
import json
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncConnection

from backend.agents.exam.graph import GRADING_STAGES
from backend.agents.exam.nodes import ExamAnswerUnreadable, store_pending_review
from backend.core.durable_worker import run_worker
from backend.core.logger import get_logger

logger = get_logger(__name__)
_STAGE_TIMEOUT = 15 * 60
_MAX_TRANSIENT_RETRIES = 3
_transient_failures: dict[UUID, int] = {}


async def _fail_submission(db: AsyncConnection, params: dict, error_message: str | None) -> None:
    review_data = {"error_message": error_message} if error_message else None
    await db.execute(text("""
        UPDATE exam_submissions SET status = 'submitted', updated_at = NOW(),
            pending_review_data = :review_data, work_docx = NULL, work_state = NULL, work_stage = NULL
        WHERE id = :id AND status = 'ai_processing' AND submitted_at = :attempt
    """), {**params, "review_data": json.dumps(review_data, ensure_ascii=False) if review_data else None})
    await db.commit()


async def _grade(db: AsyncConnection, submission_id: UUID) -> bool:
    row = (await db.execute(text("""
        SELECT student_id, tenant_id, exam_id, submitted_at, work_docx, work_state, work_stage
        FROM exam_submissions
        WHERE id = :id AND status = 'ai_processing' AND work_state IS NOT NULL
    """), {"id": submission_id})).mappings().one_or_none()
    await db.commit()
    if row is None:
        _transient_failures.pop(submission_id, None)
        return False

    params = {"id": submission_id, "attempt": row["submitted_at"]}
    checkpoint = row["work_state"]
    state = {
        **checkpoint, "student_id": str(row["student_id"]), "tenant_id": row["tenant_id"],
        "exam_id": str(row["exam_id"]), "submission_id": str(submission_id),
        "attempt_started": row["submitted_at"].isoformat(), "word_bytes": row["work_docx"],
    }
    names = [name for name, _ in GRADING_STAGES]
    start = names.index(row["work_stage"]) + 1 if row["work_stage"] else 0
    logger.info("exam.job_claimed", submission_id=str(submission_id), after_stage=row["work_stage"])

    for stage, run in GRADING_STAGES[start:]:
        try:
            async with asyncio.timeout(_STAGE_TIMEOUT):
                updates = await run(state)
        except (SQLAlchemyError, ConnectionError):
            attempts = _transient_failures.get(submission_id, 0) + 1
            if attempts < _MAX_TRANSIENT_RETRIES:
                _transient_failures[submission_id] = attempts
                raise
            _transient_failures.pop(submission_id, None)
            logger.error("exam.stage_retries_exhausted", submission_id=str(submission_id), stage=stage, exc_info=True)
            await _fail_submission(db, params, "批改服务连续异常，请重新提交答卷。")
            return True
        except Exception as exc:
            _transient_failures.pop(submission_id, None)
            logger.error("exam.stage_failed", submission_id=str(submission_id), stage=stage, exc_info=True)
            await _fail_submission(db, params, str(exc) if isinstance(exc, ExamAnswerUnreadable) else None)
            return True

        _transient_failures.pop(submission_id, None)
        checkpoint.update(updates)
        state.update(updates)
        saved = await db.execute(text("""
            UPDATE exam_submissions SET work_state = :checkpoint, work_stage = :stage,
                work_docx = NULL, updated_at = NOW()
            WHERE id = :id AND status = 'ai_processing' AND submitted_at = :attempt
        """), {**params, "checkpoint": json.dumps(checkpoint, ensure_ascii=False), "stage": stage})
        await db.commit()
        if not saved.rowcount:
            return True
        state.pop("word_bytes", None)
        logger.info("exam.stage_saved", submission_id=str(submission_id), stage=stage)

    written = await store_pending_review(db, state)
    await db.commit()
    if written:
        logger.info("notify_teacher.done", submission_id=str(submission_id))
    return True


async def run_exam_worker() -> None:
    await run_worker("exam_submission", """
        SELECT id FROM exam_submissions
        WHERE status = 'ai_processing' AND work_state IS NOT NULL
        ORDER BY submitted_at, id
    """, _grade)
