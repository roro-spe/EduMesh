"""Start EduAgent with synthetic assistant records in the isolated regression database."""

import asyncio
import json
import os
from pathlib import Path
from uuid import uuid4

import httpx
from sqlalchemy import text
import uvicorn

from tests.regression.verify_stage1 import CLUSTER, isolated_environment


async def populate(db, prefix: str, password_hash: str):
    tenant = prefix
    other = tenant + "-other"
    users = {}
    for suffix, scope, role in (
        ("student", tenant, "student"), ("peer", tenant, "student"),
        ("teacher", tenant, "teacher"), ("colleague", tenant, "teacher"), ("outside", other, "student"),
        ("outside-teacher", other, "teacher"),
    ):
        uid = uuid4()
        users[suffix] = uid
        await db.execute(text("""
            INSERT INTO users(id, tenant_id, username, email, password_hash, role)
            VALUES (:uid, :tenant, :name, :email, :password_hash, :role)
        """), {"uid": uid, "tenant": scope, "name": f"{prefix}-{suffix}",
                "email": f"{prefix}-{suffix}@example.test", "password_hash": password_hash, "role": role})
    for title, scope, submissions in (
        ("隔离测试 Java 小测", tenant, [("student", 15, "published"), ("peer", 8, "published")]),
        ("未发布专用记录", tenant, [("student", None, "pending_review")]),
        ("外租户专用记录", other, [("outside", 20, "published")]),
    ):
        exam_id, question_id = uuid4(), uuid4()
        await db.execute(text("INSERT INTO exams(id, tenant_id, title) VALUES (:id, :scope, :title)"),
                         {"id": exam_id, "scope": scope, "title": title})
        await db.execute(text("""
            INSERT INTO questions(id, tenant_id, exam_id, question_no, question_type, content, score, knowledge_tag)
            VALUES (:id, :scope, :exam, 1, 'short_answer', '说明事务的作用', 20, '事务隔离')
        """), {"id": question_id, "scope": scope, "exam": exam_id})
        for student, score, status in submissions:
            sid = uuid4()
            await db.execute(text("""
                INSERT INTO exam_submissions(id, tenant_id, exam_id, student_id, status, published_at)
                VALUES (:sid, :scope, :exam, :student, CAST(:status AS VARCHAR),
                        CASE WHEN CAST(:status AS VARCHAR) = 'published' THEN now() ELSE NULL END)
            """), {"sid": sid, "scope": scope, "exam": exam_id, "student": users[student], "status": status})
            if score is not None:
                await db.execute(text("""
                    INSERT INTO exam_reviews(submission_id, question_id, question_type, ai_score, final_score)
                    VALUES (:sid, :qid, 'short_answer', 1, :score)
                """), {"sid": sid, "qid": question_id, "score": score})
    await db.execute(text("""
        INSERT INTO knowledge_pending_queue(tenant_id, question, student_id, confidence)
        VALUES (:scope, '如何演示隔离级别', :uid, 0.3),
               (:other, '外租户待补充内容', :outside, 0.1)
    """), {"scope": tenant, "uid": users["student"], "other": other, "outside": users["outside"]})
    for student, improvement in (("student", "写明实习成果的衡量指标"), ("peer", "另一学生的改进建议")):
        await db.execute(text("""
            INSERT INTO resume_reviews(tenant_id, student_id, pdf_minio_path, status, summary)
            VALUES (:scope, :uid, 'fixture.pdf', 'done',
                    jsonb_build_object('core_improvements', jsonb_build_array(CAST(:item AS TEXT))))
        """), {"scope": tenant, "uid": users[student], "item": improvement})
    await db.execute(text("""
        INSERT INTO interview_sessions(tenant_id, student_id, session_id, thread_id,
                                       target_position, status, overall_score, report)
        VALUES (:scope, :uid, :sid, :sid, 'Java 后端', 'finished', 78,
                '{"improvements": ["多练习事务传播的案例"]}')
    """), {"scope": tenant, "uid": users["student"], "sid": str(uuid4())})
    if os.environ.get("EDU_STATUS_FIXTURE") == "1":
        await db.execute(text("""
            INSERT INTO interview_sessions(tenant_id, student_id, session_id, thread_id, target_position, status)
            VALUES (:scope, :uid, :sid, :sid, '旧版面试验收', 'in_progress')
        """), {"scope": tenant, "uid": users["student"], "sid": str(uuid4())})
        await db.execute(text("""
            INSERT INTO resume_reviews(tenant_id, student_id, pdf_minio_path, status, work_state, error_msg)
            VALUES (:scope, :uid, 'status-processing.pdf', 'processing', '{}', NULL),
                   (:scope, :uid, 'status-failed.pdf', 'failed', NULL, '隔离验收：PDF 无法读取')
        """), {"scope": tenant, "uid": users["student"]})
        dimensions = [
            {"key": key, "dimension": label, "score": score, "weight": 1 / 6}
            for key, label, score in (
                ("project_depth", "项目深度", 70), ("tech_match", "技术匹配度", 80),
                ("expression", "表达规范性", 60), ("structure", "简历结构", 75),
                ("quantification", "量化程度", 55), ("authenticity", "真实可信度", 80),
            )
        ]
        await db.execute(text("""
            UPDATE resume_reviews SET scores = CAST(:scores AS jsonb)
            WHERE tenant_id = :scope AND student_id = :uid AND status = 'done'
        """), {"scope": tenant, "uid": users["student"],
               "scores": json.dumps({"weighted_score": 70, "dimension_scores": dimensions})})
        await db.execute(text("""
            UPDATE interview_sessions SET report = report || CAST(:assessment AS jsonb)
            WHERE tenant_id = :scope AND student_id = :uid AND status = 'finished'
        """), {"scope": tenant, "uid": users["student"], "assessment": json.dumps({"dimensions": [
            {"dimension": "技术表达", "score": 78, "comment": "合成验收维度"},
            {"dimension": "问题分析", "score": 81, "comment": "合成验收维度"},
        ]})})
    if os.environ.get("EDU_COURSE_FIXTURE") == "1":
        await db.execute(text("""
            INSERT INTO knowledge_document_versions(tenant_id, course_id, document_id, active_storage_id)
            VALUES (:scope, 'demo-java-reservation', :doc, :storage),
                   (:scope, 'demo-vue-learning-dashboard', :doc, :storage),
                   (:scope, 'demo-ai-course-rag', :doc, :storage),
                   (:scope, '', :doc, :storage),
                   (:other, 'foreign-private-course', :doc, :storage)
        """), {"scope": tenant, "other": other, "doc": str(uuid4()), "storage": str(uuid4())})


async def main():
    from backend.api.v1.auth import pwd_context
    from backend.dependencies import AsyncSessionLocal, engine
    import backend.main as application

    async def idle_worker():
        await asyncio.Event().wait()

    application.run_resume_worker = idle_worker
    application.run_exam_worker = idle_worker
    password_hash = pwd_context.hash(os.environ["EDU_ASSISTANT_TEST_PASSWORD"])
    async with AsyncSessionLocal.begin() as db:
        data_dir = await db.scalar(text("SHOW data_directory"))
        if Path(data_dir).resolve() != CLUSTER.resolve():
            raise RuntimeError("Dedicated regression database required")
        await populate(db, os.environ["EDU_ASSISTANT_TEST_USER_PREFIX"], password_hash)
    try:
        await uvicorn.Server(uvicorn.Config(application.app, host="127.0.0.1", port=8019, access_log=False)).serve()
    finally:
        await engine.dispose()


if __name__ == "__main__":
    isolated_environment()
    os.environ.update(
        WARMUP_MODELS="false", APP_ENV="assistant-acceptance", APP_PORT="8019",
        JWT_SECRET_KEY=uuid4().hex + uuid4().hex, MILVUS_HOST="127.0.0.1", MILVUS_PORT="1",
        TAVILY_API_KEY="", KB_MCP_SERVER_URL="", WEB_SEARCH_MCP_URL="",
        HF_HUB_DISABLE_TELEMETRY="1",
    )

    def check_outbound(request):
        if request.url.host != "127.0.0.1" or request.url.port != 11434:
            raise httpx.ConnectError("Only local Ollama is accessible from this acceptance fixture")

    httpx_async = httpx.AsyncHTTPTransport.handle_async_request
    httpx_sync = httpx.HTTPTransport.handle_request

    async def async_local(transport, request):
        check_outbound(request)
        return await httpx_async(transport, request)

    def sync_local(transport, request):
        check_outbound(request)
        return httpx_sync(transport, request)

    httpx.AsyncHTTPTransport.handle_async_request = async_local
    httpx.HTTPTransport.handle_request = sync_local
    asyncio.run(main())
