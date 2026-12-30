"""Best-effort tenant-scoped AI usage telemetry recorder."""

from __future__ import annotations

from uuid import uuid4

from sqlalchemy import text

from backend.core.logger import get_logger
from backend.dependencies import AsyncSessionLocal

logger = get_logger(__name__)


async def record_ai_usage(
    *,
    tenant_id: str,
    user_id: str | None,
    agent_type: str,
    model_id: str,
    prompt_tokens: int = 0,
    completion_tokens: int = 0,
    latency_ms: int = 0,
    fallback_used: bool = False,
    status: str = "ok",
) -> None:
    """Persist one AI invocation metric row without breaking request flows."""
    try:
        async with AsyncSessionLocal.begin() as db:
            await db.execute(
                text(
                    """
                    INSERT INTO tenant_ai_usage (
                        id, tenant_id, user_id, agent_type, model_id,
                        prompt_tokens, completion_tokens, latency_ms, fallback_used, status
                    )
                    VALUES (
                        :id, :tenant_id, CAST(:user_id AS UUID), :agent_type, :model_id,
                        :prompt_tokens, :completion_tokens, :latency_ms, :fallback_used, :status
                    )
                    """
                ),
                {
                    "id": str(uuid4()),
                    "tenant_id": tenant_id,
                    "user_id": user_id,
                    "agent_type": (agent_type or "qa")[:32],
                    "model_id": (model_id or "auto")[:64],
                    "prompt_tokens": max(0, int(prompt_tokens)),
                    "completion_tokens": max(0, int(completion_tokens)),
                    "latency_ms": max(0, int(latency_ms)),
                    "fallback_used": bool(fallback_used),
                    "status": (status or "ok")[:16],
                },
            )
    except Exception as exc:
        logger.debug("usage_tracker.record_skipped", error_type=type(exc).__name__)
