"""Tenant-scoped SQL queries for organization member management and AI usage stats."""

from __future__ import annotations

from uuid import UUID, uuid4

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession


async def fetch_tenant_overview(db: AsyncSession, tenant_id: str) -> dict:
    tenant = (
        await db.execute(
            text("SELECT id, slug, name, plan, created_at FROM tenants WHERE id = :tenant_id"),
            {"tenant_id": tenant_id},
        )
    ).mappings().first()
    counts = (
        await db.execute(
            text(
                """
                SELECT
                    COUNT(*) AS total_members,
                    COUNT(*) FILTER (WHERE role = 'teacher') AS teacher_count,
                    COUNT(*) FILTER (WHERE role = 'student') AS student_count,
                    COUNT(*) FILTER (WHERE is_active) AS active_members
                FROM users
                WHERE tenant_id = :tenant_id
                """
            ),
            {"tenant_id": tenant_id},
        )
    ).mappings().one()
    return {
        "tenant_id": tenant_id,
        "slug": tenant["slug"] if tenant else tenant_id,
        "name": tenant["name"] if tenant else tenant_id,
        "plan": tenant["plan"] if tenant else "pro",
        "created_at": tenant["created_at"].isoformat() if tenant and tenant.get("created_at") else None,
        "total_members": int(counts["total_members"] or 0),
        "teacher_count": int(counts["teacher_count"] or 0),
        "student_count": int(counts["student_count"] or 0),
        "active_members": int(counts["active_members"] or 0),
    }


async def list_members(db: AsyncSession, tenant_id: str) -> list[dict]:
    rows = (
        await db.execute(
            text(
                """
                SELECT id::text AS id, username, email, role, is_active, created_at
                FROM users
                WHERE tenant_id = :tenant_id
                ORDER BY CASE role WHEN 'admin' THEN 0 WHEN 'teacher' THEN 1 ELSE 2 END,
                         created_at DESC, username
                """
            ),
            {"tenant_id": tenant_id},
        )
    ).mappings().all()
    return [
        {
            "id": row["id"],
            "username": row["username"],
            "email": row["email"],
            "role": row["role"],
            "is_active": bool(row["is_active"]),
            "created_at": row["created_at"].isoformat() if row.get("created_at") else None,
        }
        for row in rows
    ]


async def member_conflict(db: AsyncSession, username: str, email: str) -> bool:
    row = (
        await db.execute(
            text("SELECT 1 FROM users WHERE username = :username OR email = :email LIMIT 1"),
            {"username": username, "email": email},
        )
    ).first()
    return row is not None


async def insert_member(
    db: AsyncSession,
    *,
    tenant_id: str,
    username: str,
    email: str,
    password_hash: str,
    role: str,
) -> dict:
    member_id = str(uuid4())
    row = (
        await db.execute(
            text(
                """
                INSERT INTO users (id, tenant_id, username, email, password_hash, role, is_active)
                VALUES (CAST(:id AS UUID), :tenant_id, :username, :email, :password_hash, :role, TRUE)
                RETURNING id::text AS id, username, email, role, is_active, created_at
                """
            ),
            {
                "id": member_id,
                "tenant_id": tenant_id,
                "username": username,
                "email": email,
                "password_hash": password_hash,
                "role": role,
            },
        )
    ).mappings().one()
    return {
        "id": row["id"],
        "username": row["username"],
        "email": row["email"],
        "role": row["role"],
        "is_active": bool(row["is_active"]),
        "created_at": row["created_at"].isoformat() if row.get("created_at") else None,
    }


async def set_member_active(
    db: AsyncSession, tenant_id: str, member_id: UUID, is_active: bool
) -> dict | None:
    row = (
        await db.execute(
            text(
                """
                UPDATE users
                SET is_active = :is_active
                WHERE id = CAST(:member_id AS UUID) AND tenant_id = :tenant_id
                RETURNING id::text AS id, username, email, role, is_active, created_at
                """
            ),
            {"member_id": str(member_id), "tenant_id": tenant_id, "is_active": is_active},
        )
    ).mappings().first()
    if not row:
        return None
    return {
        "id": row["id"],
        "username": row["username"],
        "email": row["email"],
        "role": row["role"],
        "is_active": bool(row["is_active"]),
        "created_at": row["created_at"].isoformat() if row.get("created_at") else None,
    }


async def fetch_usage_summary(db: AsyncSession, tenant_id: str, days: int = 30) -> dict:
    params = {"tenant_id": tenant_id, "days": days}
    totals = (
        await db.execute(
            text(
                """
                SELECT
                    COUNT(*) AS total_calls,
                    COALESCE(SUM(prompt_tokens + completion_tokens), 0) AS total_tokens,
                    COALESCE(SUM(prompt_tokens), 0) AS prompt_tokens,
                    COALESCE(SUM(completion_tokens), 0) AS completion_tokens,
                    COALESCE(ROUND(AVG(latency_ms))::int, 0) AS avg_latency_ms,
                    COALESCE(AVG(CASE WHEN fallback_used THEN 1.0 ELSE 0.0 END), 0.0)::float AS fallback_rate
                FROM tenant_ai_usage
                WHERE tenant_id = :tenant_id
                  AND created_at >= NOW() - make_interval(days => :days)
                """
            ),
            params,
        )
    ).mappings().one()

    by_agent_rows = (
        await db.execute(
            text(
                """
                SELECT
                    agent_type,
                    COUNT(*) AS calls,
                    COALESCE(SUM(prompt_tokens + completion_tokens), 0) AS tokens,
                    COALESCE(ROUND(AVG(latency_ms))::int, 0) AS avg_latency_ms
                FROM tenant_ai_usage
                WHERE tenant_id = :tenant_id
                  AND created_at >= NOW() - make_interval(days => :days)
                GROUP BY agent_type
                ORDER BY calls DESC, agent_type
                """
            ),
            params,
        )
    ).mappings().all()

    by_model_rows = (
        await db.execute(
            text(
                """
                SELECT
                    model_id,
                    COUNT(*) AS calls,
                    COALESCE(SUM(prompt_tokens + completion_tokens), 0) AS tokens
                FROM tenant_ai_usage
                WHERE tenant_id = :tenant_id
                  AND created_at >= NOW() - make_interval(days => :days)
                GROUP BY model_id
                ORDER BY calls DESC, model_id
                """
            ),
            params,
        )
    ).mappings().all()

    return {
        "tenant_id": tenant_id,
        "window_days": days,
        "total_calls": int(totals["total_calls"] or 0),
        "total_tokens": int(totals["total_tokens"] or 0),
        "prompt_tokens": int(totals["prompt_tokens"] or 0),
        "completion_tokens": int(totals["completion_tokens"] or 0),
        "avg_latency_ms": int(totals["avg_latency_ms"] or 0),
        "fallback_rate": round(float(totals["fallback_rate"] or 0.0), 4),
        "by_agent": [
            {
                "agent_type": r["agent_type"],
                "calls": int(r["calls"]),
                "tokens": int(r["tokens"]),
                "avg_latency_ms": int(r["avg_latency_ms"]),
            }
            for r in by_agent_rows
        ],
        "by_model": [
            {"model_id": r["model_id"], "calls": int(r["calls"]), "tokens": int(r["tokens"])}
            for r in by_model_rows
        ],
    }
