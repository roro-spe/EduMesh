from sqlalchemy import text

from backend.core.teaching_scope import teacher_exam_scope


async def review_row(session, submission_id, user, *, lock=False):
    query = f"""
        SELECT student_id, exam_id, submitted_at, status, pending_review_data
        FROM exam_submissions
        WHERE id = :id AND tenant_id = :tenant_id
          AND {teacher_exam_scope("exam_submissions.exam_id")}
    """
    result = await session.execute(text(query + (" FOR UPDATE" if lock else "")), {
        "id": submission_id, "tenant_id": user["tenant_id"], "viewer": user["user_id"],
    })
    return result.mappings().one_or_none()
