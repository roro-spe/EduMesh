from sqlalchemy import text


async def load_overview(db, p: dict):
    progress = (await db.execute(text("""
        SELECT course_id, chapter_id, status, started_at, completed_at
        FROM learning_progress WHERE tenant_id=:tenant_id AND student_id=:student_id
        ORDER BY updated_at DESC LIMIT 100
    """), p)).mappings().all()
    tasks = (await db.execute(text("""
        SELECT t.id, t.plan_id, t.title, t.course_id, t.chapter_id, t.source_type, t.source_id,
               t.knowledge_tag, t.status, t.due_at, t.position, practice.questions AS practice_questions
        FROM learning_tasks t
        LEFT JOIN LATERAL (
            SELECT d.result->'questions' AS questions FROM assistant_action_drafts d
            WHERE d.tenant_id=t.tenant_id AND d.student_id=t.student_id AND d.action_type='practice'
              AND d.status='confirmed' AND d.result->>'task_id'=CAST(t.id AS TEXT)
            ORDER BY d.confirmed_at DESC LIMIT 1
        ) practice ON TRUE
        WHERE t.tenant_id=:tenant_id AND t.student_id=:student_id
          AND t.status <> 'cancelled' ORDER BY t.position NULLS LAST, t.created_at DESC LIMIT 100
    """), p)).mappings().all()
    plans = (await db.execute(text("""
        SELECT id, title, source, starts_on, ends_on, status
        FROM learning_plans WHERE tenant_id=:tenant_id AND student_id=:student_id
        ORDER BY created_at DESC LIMIT 20
    """), p)).mappings().all()
    retests = (await db.execute(text("""
        (SELECT id, task_id, original_submission_id, knowledge_tag, status, result, created_at, completed_at,
                NULL::JSONB AS questions, NULL::TEXT AS title
         FROM learning_retests WHERE tenant_id=:tenant_id AND student_id=:student_id
         ORDER BY created_at DESC, id DESC LIMIT 20)
        UNION ALL
        (SELECT d.id, d.task_id, d.original_submission_id, d.knowledge_tag, d.status,
                NULL AS result, d.created_at, NULL AS completed_at, d.questions, t.title
         FROM learning_retest_drafts d
         JOIN learning_tasks t ON t.id=d.task_id AND t.tenant_id=d.tenant_id AND t.student_id=d.student_id
         WHERE d.tenant_id=:tenant_id AND d.student_id=:student_id
           AND d.status='draft' AND d.retest_id IS NULL
         ORDER BY d.created_at DESC, d.id DESC LIMIT 20)
        ORDER BY created_at DESC, id DESC
    """), p)).mappings().all()
    return progress, tasks, plans, retests
