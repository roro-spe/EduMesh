import json

from sqlalchemy import text

from backend.dependencies import AsyncSessionLocal


async def load_turns(session_id: str, current_user: dict, limit: int, course_id, *, for_context=False):
    scoped_only = (
        "AND jsonb_exists(answer, 'course_id') AND answer->'meta'->>'assistant_role' IS NULL"
        if for_context else ""
    )
    async with AsyncSessionLocal() as db:
        result = await db.execute(text(f"""
            SELECT id, question, answer - 'course_id' - 'exam_draft' AS answer
            FROM unified_chat_turns
            WHERE tenant_id = :tenant_id AND user_id = :user_id AND session_id = :session_id
              AND (answer->>'course_id') IS NOT DISTINCT FROM CAST(:course_id AS TEXT)
              AND (answer->'meta'->>'assistant_role' IS NULL OR (
                answer->'meta'->>'assistant_role' = CAST(:role AS TEXT) AND EXISTS (
                    SELECT 1 FROM users
                    WHERE id = :user_id AND tenant_id = :tenant_id AND role = CAST(:role AS TEXT) AND is_active
                )
              ))
              {scoped_only}
            ORDER BY id DESC
            LIMIT :limit
        """), {
            "tenant_id": current_user["tenant_id"],
            "user_id": current_user["user_id"],
            "session_id": session_id,
            "course_id": course_id,
            "role": current_user.get("role"),
            "limit": limit,
        })
        return list(reversed(result.mappings().all()))


async def insert_turn(db, req, current_user, answer):
    return await db.scalar(text("""
        INSERT INTO unified_chat_turns (tenant_id, user_id, session_id, question, answer)
        VALUES (:tenant_id, :user_id, :session_id, :question, :answer)
        RETURNING id
    """), {
        "tenant_id": current_user["tenant_id"],
        "user_id": current_user["user_id"],
        "session_id": req.session_id,
        "question": req.message,
        "answer": json.dumps({**answer, "course_id": req.course_id}, ensure_ascii=False),
    })
