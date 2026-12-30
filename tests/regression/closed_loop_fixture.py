"""Synthetic isolated PostgreSQL and app fixture for the learning closed loop."""

import asyncio
import json
import os
from contextlib import asynccontextmanager, ExitStack
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch
from uuid import uuid4

import httpx
from langchain_core.messages import AIMessage
from sqlalchemy import text

from tests.regression.verify_stage1 import CLUSTER, block_http, isolated_environment
from tests.regression.verify_stage4_career import SCALE, synthetic_pdf

DATABASE = "edu_closed_loop_20261229"
COURSE = "qa-closed-loop-course"
DOCUMENT = "qa-closed-loop-lecture"
TAG = "事务一致性"
TOPIC = "事务重试"


def configure():
    isolated_environment()
    os.environ.update(DB_NAME=DATABASE, JWT_SECRET_KEY=uuid4().hex + uuid4().hex)


async def check_database(engine):
    async with engine.connect() as db:
        directory = await db.scalar(text("SHOW data_directory"))
        database = await db.scalar(text("SELECT current_database()"))
        if Path(directory).resolve() != CLUSTER.resolve() or database != DATABASE:
            raise RuntimeError("Wrong acceptance database")


async def seed(db, prefix, password_hash):
    actors = {}
    for role, suffix, tenant in (
        ("student", "student", prefix),
        ("student", "peer", prefix),
        ("student", "outside", f"{prefix}-outside"),
        ("teacher", "teacher", prefix),
    ):
        actor = {"user_id": str(uuid4()), "tenant_id": tenant, "role": role, "username": f"{prefix}-{suffix}"}
        await db.execute(text("""
            INSERT INTO users(id, tenant_id, username, email, password_hash, role)
            VALUES (:user_id, :tenant_id, :username, :email, :password_hash, :role)
        """), {**actor, "email": f"{actor['username']}@example.test", "password_hash": password_hash})
        actors[suffix] = actor

    root = actors["student"]
    await db.execute(text("""
        INSERT INTO knowledge_document_versions(tenant_id, course_id, document_id, active_storage_id)
        VALUES (:tenant_id, :course, :document, :storage)
    """), {**root, "course": COURSE, "document": DOCUMENT, "storage": f"{prefix}-active"})
    await db.execute(text("""
        INSERT INTO interview_questions(tenant_id, content, target_position)
        VALUES (:tenant_id, '怎样处理事务重试？', '测试工程师')
    """), root)
    submissions = {}
    for suffix in ("student", "peer", "outside", "unpublished"):
        actor = actors["student" if suffix == "unpublished" else suffix]
        exam = str(uuid4())
        submission = str(uuid4())
        submissions[suffix] = submission
        status = "pending_review" if suffix == "unpublished" else "published"
        await db.execute(text("""
            INSERT INTO exams(id, tenant_id, title, catalog_visible)
            VALUES (:id, :tenant_id, :title, true)
        """), {**actor, "id": exam, "title": f"隔离验收试卷 {suffix}"})
        weak = [{"tag": tag, "wrong_count": 1, "question_nos": [index]} for index, tag in enumerate((TAG, TOPIC), 1)]
        await db.execute(text("""
            INSERT INTO exam_submissions(id, tenant_id, exam_id, student_id, status, published_at, weak_points)
            VALUES (:id, :tenant_id, :exam, :user_id, :status, now(), :weak)
        """), {**actor, "id": submission, "exam": exam, "status": status, "weak": json.dumps(weak)})
        for index, tag in enumerate((TAG, TOPIC), 1):
            question = str(uuid4())
            await db.execute(text("""
                INSERT INTO questions(id, tenant_id, exam_id, question_no, question_type,
                    content, correct_answer, score, knowledge_tag)
                VALUES (:id, :tenant_id, :exam, :index, 'single_choice', :content, 'B', 10, :tag)
            """), {**actor, "id": question, "exam": exam, "index": index,
                   "content": f"{tag}的正确示例？ A 不处理 B 执行校验", "tag": tag})
            await db.execute(text("""
                INSERT INTO exam_reviews(submission_id, question_id, question_type,
                    knowledge_tag, student_answer, ai_score, final_score)
                VALUES (:submission, :question, 'single_choice', :tag, 'A', 0, 0)
            """), {"submission": submission, "question": question, "tag": tag})
    legacy_review = await db.scalar(text("""
        INSERT INTO resume_reviews(tenant_id, student_id, pdf_minio_path, status, summary)
        VALUES (:tenant_id, :user_id, 'legacy.pdf', 'done', '{}') RETURNING id
    """), root)
    return actors, submissions, str(legacy_review)


def patched_dependencies(prefix):
    from backend.agents.resume import nodes
    from backend.agents.resume.state import DimensionScore, ResumeStructured
    from backend.core import assistant_workflows, knowledge_base
    from backend.agents.interview import nodes as interview_nodes

    def structured(_agent, schema):
        if schema is ResumeStructured:
            result = schema(name="赵学员", skills_list=["PostgreSQL"], target_position="",
                            education=[], projects=[{"name": "订单整理项目", "description": SCALE,
                                                      "role": "", "duration": "", "tech_stack": ["PostgreSQL"]}])
        elif schema is DimensionScore:
            result = schema(score=70, evidence=SCALE, issues=[], suggestions=["说明事务背景。"])
        else:
            raise AssertionError(f"Unexpected model schema {schema.__name__}")
        return SimpleNamespace(ainvoke=AsyncMock(return_value=result))

    def find_chunks(*_, filter, **__):
        if prefix not in filter or COURSE not in filter:
            return []
        if "chunk_index ==" in filter and "chunk_index == 0" not in filter:
            return []
        return [{"document_id": f"{prefix}-active", "source_name": "隔离验收讲义", "chunk_index": 0,
                 "content": "第一节：数据库事务。验证事务提交、回滚和重试行为。"}]

    use_local_model = os.environ.get("EDU_CLOSED_LOOP_REAL_MODEL") == "1"
    send_async = httpx.AsyncHTTPTransport.handle_async_request

    async def local_only(transport, request):
        local = (request.url.scheme, request.url.host, request.url.port) == ("http", "127.0.0.1", 11434)
        tags = request.method == "GET" and request.url.path == "/api/tags"
        completion = request.method == "POST" and request.url.path == "/v1/chat/completions"
        if local and tags and not use_local_model:
            # The offline workflow fixture must not require a running Ollama daemon.
            from backend.core.llm_factory import _OLLAMA_MODEL
            return httpx.Response(200, json={"models": [{"name": _OLLAMA_MODEL}]})
        if local and (tags or (use_local_model and completion)):
            return await send_async(transport, request)
        return block_http()

    stack = ExitStack()
    stack.enter_context(patch.object(httpx.HTTPTransport, "handle_request", block_http))
    stack.enter_context(patch.object(httpx.AsyncHTTPTransport, "handle_async_request", local_only))
    stack.enter_context(patch.object(nodes, "get_structured_llm", structured))
    from backend.api.v1 import qa
    mock_client = SimpleNamespace(_client=SimpleNamespace(query=find_chunks))
    stack.enter_context(patch.object(knowledge_base, "KnowledgeBaseClient", return_value=mock_client))
    stack.enter_context(patch.object(qa, "KnowledgeBaseClient", return_value=mock_client))
    stack.enter_context(patch.object(interview_nodes, "_generate_questions_by_llm", new=AsyncMock(return_value=[])))
    stack.enter_context(patch.object(interview_nodes, "get_llm", return_value=SimpleNamespace(
        ainvoke=AsyncMock(return_value=AIMessage(content="你好，请简单介绍你的事务项目经历。")),
    )))
    if not use_local_model:
        stack.enter_context(patch.object(assistant_workflows, "_generate_practice", new=AsyncMock(return_value={
            "title": "事务验收练习", "questions": ["解释为什么扣款失败后需要回滚？"],
        })))
    return stack


def make_app(prefix, password):
    from fastapi import FastAPI
    from backend.agents.resume.worker import run_resume_worker
    from backend.api.router import api_router
    from backend.api.v1.auth import pwd_context
    from backend.db.migrations import run_migrations
    from backend.dependencies import AsyncSessionLocal, engine

    @asynccontextmanager
    async def lifespan(app):
        await check_database(engine)
        await run_migrations()
        await run_migrations()
        async with AsyncSessionLocal.begin() as db:
            actors, submissions, legacy = await seed(db, prefix, pwd_context.hash(password))
        app.state.actors = actors
        app.state.submissions = submissions
        app.state.legacy_review = legacy
        with patched_dependencies(prefix):
            worker = asyncio.create_task(run_resume_worker())
            try:
                yield
            finally:
                worker.cancel()
                await asyncio.gather(worker, return_exceptions=True)
                await engine.dispose()

    app = FastAPI(lifespan=lifespan)
    app.include_router(api_router, prefix="/api/v1")

    @app.get("/fixture/ready")
    async def ready():
        return {"submission": app.state.submissions["student"], "legacy_review": app.state.legacy_review}

    @app.get("/fixture/resume.pdf")
    async def fixture_pdf():
        from fastapi.responses import Response
        return Response(synthetic_pdf(), media_type="application/pdf")

    return app


if __name__ == "__main__":
    import uvicorn
    configure()
    app = make_app(os.environ["EDU_CLOSED_LOOP_PREFIX"], os.environ["EDU_CLOSED_LOOP_PASSWORD"])
    uvicorn.run(app, host="127.0.0.1", port=8119, log_level="warning")
