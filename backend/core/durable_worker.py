"""独占领取 PostgreSQL 中已持久化的后台工单。"""

import asyncio
from collections.abc import Awaitable, Callable
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection

from backend.core.logger import get_logger
from backend.dependencies import engine

logger = get_logger(__name__)


async def _run_next(queue: str, pending_sql: str,
                    process: Callable[[AsyncConnection, UUID], Awaitable[bool]]) -> bool:
    async with engine.connect() as db:
        try:
            pending = await db.scalars(text(pending_sql))
            await db.commit()
            for job_id in pending:
                params = {"key": f"{queue}:{job_id}"}
                claimed = await db.scalar(text(
                    "SELECT pg_try_advisory_lock(hashtextextended(:key, 0))"
                ), params)
                await db.commit()
                if claimed:
                    processed = await process(db, job_id)
                    await db.execute(text(
                        "SELECT pg_advisory_unlock(hashtextextended(:key, 0))"
                    ), params)
                    await db.commit()
                    if processed:
                        return True
        except BaseException:
            # 中断或连接出错时销毁会话，避免把带锁的连接还给连接池。
            await db.invalidate()
            raise
    return False


async def run_worker(queue: str, pending_sql: str,
                     process: Callable[[AsyncConnection, UUID], Awaitable[bool]]) -> None:
    while True:
        try:
            if await _run_next(queue, pending_sql, process):
                continue
        except Exception:
            logger.error("durable_worker.retry", queue=queue, exc_info=True)
        await asyncio.sleep(2)
