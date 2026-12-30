# backend/main.py

import asyncio
import os
import sys

# Windows conda 专用：把 base 的 Library/bin 加入 DLL 搜索路径，
# 让 _lzma.pyd 能找到 liblzma.dll（非 Windows 跳过，不影响 Linux/Mac）
if sys.platform == "win32":
    _conda_base_lib_bin = os.path.normpath(
        os.path.join(os.path.dirname(sys.executable), "..", "..", "Library", "bin")
    )
    if os.path.isdir(_conda_base_lib_bin):
        os.add_dll_directory(_conda_base_lib_bin)

from contextlib import asynccontextmanager, suppress
from uuid import uuid4
from fastapi import FastAPI, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from pymilvus import connections, utility
from sqlalchemy import text

from backend.core.telemetry import make_tracker, TraceMiddleware
from backend.config import get_settings                          # 应用配置
from backend.core.logger import configure_logging, get_logger    # 日志
from backend.api.router import api_router                        # 8.6.1 聚合的总路由
from backend.agents.resume.worker import run_resume_worker
from backend.agents.exam.worker import run_exam_worker
from backend.core.knowledge_base import COLLECTION_NAME
from backend.db.migrations import run_migrations
from backend.dependencies import engine

settings = get_settings()
_PROBE_TIMEOUT = 2
_MIGRATION_TIMEOUT = 30

# MCP 子应用在 lifespan 定义前创建，
# 这样 lifespan 与下面的 mount 共享同一实例
from backend.mcp.knowledge_base_server import mcp as kb_mcp      # 知识库 MCP
from backend.mcp.web_search_server import mcp as ws_mcp          # 联网搜索 MCP

_kb_app = kb_mcp.streamable_http_app()                          # 把 MCP 变成 ASGI 子应用
_ws_app = ws_mcp.streamable_http_app()

@asynccontextmanager
async def lifespan(app: FastAPI):
    configure_logging()                                  # 初始化结构化日志
    logger = get_logger(__name__)
    logger.info("app.starting | env=%s port=%s", settings.app_env, settings.app_port)

    # 数据库 schema 自动迁移（幂等，每次启动执行）
    app.state.migrations_ok = False
    try:
        await asyncio.wait_for(run_migrations(), timeout=_MIGRATION_TIMEOUT)
    except Exception:
        logger.error("app.migrations_failed", exc_info=True)
    else:
        app.state.migrations_ok = True

    app.state.langfuse = make_tracker()

    # ② 并行预热三个本地模型（首次加载慢，提前热好，避免首个请求卡顿）
    if settings.warmup_models:
        await warmup_local_models(logger)

    async with _kb_app.router.lifespan_context(_kb_app):
        async with _ws_app.router.lifespan_context(_ws_app):
            workers = [
                asyncio.create_task(worker()) for worker in (run_resume_worker, run_exam_worker)
            ] if app.state.migrations_ok else []
            logger.info("app.started")
            try:
                yield
            finally:
                for worker in workers:
                    worker.cancel()
                for worker in workers:
                    with suppress(asyncio.CancelledError):
                        await worker
                from backend.core.llm_factory import LLMFactory
                LLMFactory.clear_cache()
                await engine.dispose()
                if app.state.langfuse:
                    await asyncio.to_thread(app.state.langfuse.flush)


async def warmup_local_models(logger):
    try:
        from backend.core.reranker import BGEReranker            # 重排序模型
        from backend.core.query_classifier import QueryClassifier # 意图分类器
        from backend.core.knowledge_base import BGEMEmbedder      # BGE-M3 嵌入

        loop = asyncio.get_running_loop()
        await asyncio.gather(                                    # 三个模型并行加载（各跑在线程池里）
            loop.run_in_executor(None, BGEReranker.get_instance),
            loop.run_in_executor(None, QueryClassifier.get_instance),
            loop.run_in_executor(None, BGEMEmbedder.get_instance),
        )
        logger.info("app.local_models_warmed_up")
    except Exception as e:
        logger.warning("app.local_models_warmup_failed | error=%s", e)  # 预热失败也不拦启动


app = FastAPI(
    title="EduMesh API",
    description="AI 助教智能体系统 API",
    version="1.0.0",
    docs_url="/docs",                                    # Swagger 文档
    redoc_url="/redoc",                                  # ReDoc 文档
    lifespan=lifespan,                                   # 挂上面的生命周期钩子
)

# CORS：允许前端开发端口跨域访问（3000/5173/8080）
app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost:3000", "http://localhost:5173", "http://localhost:8080",
        "http://127.0.0.1:3000", "http://127.0.0.1:5173", "http://127.0.0.1:8080",
    ],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.add_middleware(TraceMiddleware)

app.include_router(api_router, prefix="/api/v1")        # 挂总路由，所有业务接口在 /api/v1 下

app.mount("/mcp/kb",         _kb_app)                   # 挂知识库 MCP 子应用
app.mount("/mcp/web-search", _ws_app)                   # 挂联网搜索 MCP 子应用


@app.get("/health", tags=["系统"])                       # 健康检查（运维探活用）
async def health_check():
    return {"status": "ok", "env": settings.app_env}


async def _check_postgresql() -> str:
    try:
        async with asyncio.timeout(_PROBE_TIMEOUT):
            async with engine.connect() as connection:
                await connection.execute(text("SELECT 1"))
    except Exception as exc:
        get_logger(__name__).debug("readiness.postgresql_failed", error_type=type(exc).__name__)
        return "unavailable"
    return "ok"


def _check_milvus() -> str:
    alias = f"readiness-{uuid4().hex}"
    try:
        connections.connect(
            alias=alias, host=settings.milvus_host, port=settings.milvus_port,
            timeout=_PROBE_TIMEOUT,
        )
        exists = utility.has_collection(
            COLLECTION_NAME, using=alias, timeout=_PROBE_TIMEOUT,
        )
        return "ok" if exists else "collection_missing"
    except Exception as exc:
        get_logger(__name__).debug("readiness.milvus_failed", error_type=type(exc).__name__)
        return "unavailable"
    finally:
        connections.remove_connection(alias)


@app.get("/ready", tags=["系统"], responses={503: {"description": "核心服务未就绪"}})
async def readiness_check(request: Request, response: Response):
    postgresql, milvus = await asyncio.gather(
        _check_postgresql(), asyncio.to_thread(_check_milvus),
    )
    migrations = "ok" if request.app.state.migrations_ok else "failed"
    if postgresql != "ok" or migrations != "ok":
        response.status_code = 503
        status = "not_ready"
    else:
        status = "ready" if milvus == "ok" else "degraded"
    return {
        "status": status,
        "checks": {"postgresql": postgresql, "migrations": migrations, "milvus": milvus},
    }
