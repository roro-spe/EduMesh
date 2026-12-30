from datetime import timedelta

from sqlalchemy import text


# 升级前未持久化的答卷保留原超时重交规则。
GRADING_TIMEOUT = timedelta(minutes=15)
SUBMISSION_STATUS = """
    CASE WHEN status = 'ai_processing' AND work_state IS NULL AND submitted_at <= NOW() - CAST(:grading_timeout AS interval)
         THEN 'submitted' ELSE status END
"""


async def list_submissions(session, user):
    result = await session.execute(text(f"""
        SELECT es.id AS submission_id, e.title AS exam_title,
               es.exam_id, ({SUBMISSION_STATUS}) AS status, es.submitted_at
        FROM exam_submissions es
        LEFT JOIN exams e ON e.id = es.exam_id AND e.tenant_id = es.tenant_id
        WHERE es.student_id = :student_id AND es.tenant_id = :tenant_id
        ORDER BY es.submitted_at DESC LIMIT 20
    """), {"student_id": user["user_id"], "tenant_id": user["tenant_id"], "grading_timeout": GRADING_TIMEOUT})
    return result.mappings().all()


async def submission_details(session, user, submission_id: str):
    """Load marks only for a published submission owned by this student."""
    params = {
        "sid": submission_id, "student_id": user["user_id"],
        "tenant_id": user["tenant_id"], "grading_timeout": GRADING_TIMEOUT,
    }
    result = await session.execute(text(f"""
        SELECT es.id, es.exam_id, ta.course_id, ({SUBMISSION_STATUS}) AS status,
               es.weak_points, es.weak_points_summary,
               es.pending_review_data ->> 'error_message' AS error_message
        FROM exam_submissions es
        LEFT JOIN teaching_exam_assignments ta ON ta.exam_id = es.exam_id
        WHERE es.id = :sid AND es.student_id = :student_id AND es.tenant_id = :tenant_id
    """), params)
    row = result.mappings().first()
    if row is None or row["status"] != "published":
        return row, []

    result = await session.execute(text("""
        SELECT er.question_id, er.question_type, er.knowledge_tag,
               er.student_answer, er.ai_score, er.ai_feedback,
               er.teacher_score, er.teacher_comment, er.final_score,
               er.needs_review, er.ai_raw_result,
               q.question_no, q.content, q.correct_answer, q.score AS full_score
        FROM exam_reviews er
        JOIN questions q ON q.id = er.question_id
        WHERE er.submission_id = :sid AND q.tenant_id = :tenant_id AND q.exam_id = :exam_id
        ORDER BY q.question_no
    """), {**params, "exam_id": row["exam_id"]})
    return row, result.mappings().all()
