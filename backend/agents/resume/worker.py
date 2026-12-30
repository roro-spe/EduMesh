"""恢复 API 已接收但尚未完成的简历审查。"""

import asyncio
import json
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection

from backend.agents.resume.graph import REVIEW_STAGES
from backend.agents.resume.nodes import persist_resume_report
from backend.core.logger import get_logger
from backend.core.durable_worker import run_worker

logger = get_logger(__name__)
_STAGE_TIMEOUT = 15 * 60


async def _process(db: AsyncConnection, review_id: UUID) -> bool:
    row = (await db.execute(text("""
        SELECT r.student_id, r.tenant_id, r.work_pdf, r.work_state, r.work_stage, r.version_id,
               v.content AS version_content
        FROM resume_reviews r
        LEFT JOIN resume_versions v ON v.id = r.version_id
            AND v.tenant_id = r.tenant_id AND v.student_id = r.student_id
        WHERE r.id = :id AND r.status = 'processing' AND r.work_state IS NOT NULL
    """), {"id": review_id})).mappings().one_or_none()
    await db.commit()
    if row is None:
        return False

    checkpoint = row["work_state"]
    state = {
        **checkpoint, "student_id": str(row["student_id"]), "tenant_id": row["tenant_id"],
        "review_id": str(review_id), "pdf_bytes": row["work_pdf"],
    }
    stage_names = [name for name, _ in REVIEW_STAGES]
    start = stage_names.index(row["work_stage"]) + 1 if row["work_stage"] else 0
    logger.info("resume.job_claimed", review_id=str(review_id), after_stage=row["work_stage"])

    for stage, run in REVIEW_STAGES[start:]:
        try:
            async with asyncio.timeout(_STAGE_TIMEOUT):
                if stage == "extract_text" and row["work_pdf"] is None and row["version_id"] is not None:
                    version_content = row["version_content"] or ""
                    if not version_content.strip():
                        raise ValueError("Resume version lacks reviewable content")
                    updates = {"raw_text": version_content, "page_count": 0}
                else:
                    updates = await run(state)
                    if stage == "extract_text" and row["version_id"] is not None:
                        raw_text = updates["raw_text"].replace("\x00", "")[:200000]
                        if not raw_text.replace("---PAGE BREAK---", "").strip():
                            raise ValueError("PDF lacks extractable resume text")
                        updates["raw_text"] = raw_text
        except Exception:
            logger.error("resume.stage_failed", review_id=str(review_id), stage=stage, exc_info=True)
            await db.execute(text("""
                UPDATE resume_reviews SET status = 'failed', error_msg = :message,
                    work_pdf = NULL, work_state = NULL, work_stage = NULL, updated_at = NOW()
                WHERE id = :id AND status = 'processing'
            """), {"id": review_id, "message": "简历审查失败，请检查简历正文后重试，或联系管理员。"})
            await db.commit()
            return True

        checkpoint.update(updates)
        state.update(updates)
        saved = await db.execute(text("""
            UPDATE resume_reviews
            SET work_state = :checkpoint, work_stage = :stage, work_pdf = NULL, updated_at = NOW()
            WHERE id = :id AND status = 'processing'
        """), {"id": review_id, "checkpoint": json.dumps(checkpoint, ensure_ascii=False), "stage": stage})
        if saved.rowcount and stage == "extract_text" and row["version_id"] and row["work_pdf"] is not None:
            await db.execute(text("""
                UPDATE resume_versions SET content = :content
                WHERE id = :version_id AND tenant_id = :tenant_id AND student_id = :student_id
                  AND source = 'upload' AND content = ''
            """), {"content": updates["raw_text"],
                   "version_id": row["version_id"], "tenant_id": row["tenant_id"],
                   "student_id": row["student_id"]})
        await db.commit()
        if not saved.rowcount:
            return True
        state.pop("pdf_bytes", None)
        logger.info("resume.stage_saved", review_id=str(review_id), stage=stage)

    written = await persist_resume_report(db, state)
    await db.commit()
    if written:
        logger.info("save_results.db_written", review_id=str(review_id))
    return True


async def run_resume_worker() -> None:
    await run_worker("resume_review", """
        SELECT id FROM resume_reviews
        WHERE status = 'processing' AND work_state IS NOT NULL
        ORDER BY created_at, id
    """, _process)
