from uuid import UUID

from sqlalchemy import text


async def review_rows(session, owner: dict, version_id: UUID | None = None):
    query = """
        SELECT id, version_id, status, created_at, scores
        FROM resume_reviews
        WHERE tenant_id = :tenant_id AND student_id = :student_id AND version_id IS NOT NULL
    """
    params = dict(owner)
    if version_id:
        query += " AND version_id = :version_id"
        params["version_id"] = version_id
    return (await session.execute(text(query + " ORDER BY created_at DESC, id DESC"), params)).mappings()


async def interview_counts(session, owner: dict, version_id: UUID | None = None) -> dict:
    query = """
        SELECT resume_version_id, COUNT(*)
        FROM interview_sessions
        WHERE tenant_id = :tenant_id AND student_id = :student_id AND resume_version_id IS NOT NULL
    """
    params = dict(owner)
    if version_id:
        query += " AND resume_version_id = :version_id"
        params["version_id"] = version_id
    rows = (await session.execute(text(query + " GROUP BY resume_version_id"), params)).all()
    return dict(rows)
