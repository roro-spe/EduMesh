"""按后端配置检查 PostgreSQL 和 Milvus 连通性。"""

import asyncio

from pymilvus import MilvusClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

from backend.config import get_settings


async def main():
    settings = get_settings()
    engine = create_async_engine(settings.database_url)
    try:
        async with engine.connect() as conn:
            result = await conn.execute(text("SELECT 1"))
            print("PostgreSQL 已连接", result.scalar_one())
    finally:
        await engine.dispose()
    client = MilvusClient(uri=f"http://{settings.milvus_host}:{settings.milvus_port}", timeout=5)
    try:
        print("Milvus 已连接，集合", client.list_collections())
    finally:
        client.close()


if __name__ == "__main__":
    asyncio.run(main())
