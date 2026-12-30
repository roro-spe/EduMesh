"""Seed two isolated EduMesh demonstration tenants.

The script is intentionally idempotent and only writes local demo records. Run
after database initialization and migrations with ``python scripts/seed_saas_demo.py``.
"""

from __future__ import annotations

import asyncio
import json
import types
import uuid

import bcrypt as _bcrypt
import asyncpg
from passlib.context import CryptContext

from backend.config import get_settings

if not hasattr(_bcrypt, "__about__"):
    _bcrypt.__about__ = types.SimpleNamespace(__version__=getattr(_bcrypt, "__version__", "4.x"))


pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto")


async def seed() -> None:
    settings = get_settings()
    demo_password = settings.edumesh_demo_password
    conn = await asyncpg.connect(
        host=settings.db_host, port=settings.db_port, database=settings.db_name,
        user=settings.db_user, password=settings.db_password,
    )
    try:
        tenants = [
            ("tenant_qihang", "qihang", "启航技术学院", "大模型应用开发实战"),
            ("tenant_starlight", "starlight", "星辰全栈训练营", "Java 微服务架构"),
        ]
        for tenant in tenants:
            async with conn.transaction():
                await _seed_tenant(conn, *tenant, demo_password)
        print("EduMesh 双机构演示数据已写入")
    finally:
        await conn.close()


async def _seed_tenant(conn, tenant_id, slug, name, course_title, demo_password):
    await conn.execute(
        """INSERT INTO tenants(id, slug, name, plan)
           VALUES($1, $2, $3, 'pro') ON CONFLICT (id) DO UPDATE SET name=EXCLUDED.name""",
        tenant_id, slug, name,
    )
    teacher_id = await _upsert_user(conn, tenant_id, f"teacher_{slug}", f"teacher_{slug}@edumesh.local", "teacher", demo_password)
    student_id = await _upsert_user(conn, tenant_id, f"student_{slug}", f"student_{slug}@edumesh.local", "student", demo_password)
    class_id = uuid.uuid5(uuid.NAMESPACE_URL, f"edumesh:{tenant_id}:class")
    course_id = f"tc-{uuid.uuid5(uuid.NAMESPACE_URL, f'edumesh:{tenant_id}:course').hex}"
    await conn.execute(
        """INSERT INTO teaching_classes(id, tenant_id, teacher_id, course_id, name)
           VALUES($1, $2, $3, $4, $5) ON CONFLICT (id) DO UPDATE SET course_id=EXCLUDED.course_id
           WHERE teaching_classes.tenant_id = EXCLUDED.tenant_id
             AND teaching_classes.teacher_id = EXCLUDED.teacher_id""",
        class_id, tenant_id, teacher_id, course_id, f"{name}示范班",
    )
    await conn.execute(
        """INSERT INTO teaching_class_members(class_id, student_id)
           VALUES($1, $2) ON CONFLICT DO NOTHING""",
        class_id, student_id,
    )
    exam_id = uuid.uuid5(uuid.NAMESPACE_URL, f"edumesh:{tenant_id}:exam")
    title = f"{course_title}入门测验"
    description = f"{course_title}演示试卷"
    question_text, correct_answer = (
        ("检索增强生成的两个关键步骤是什么？", "检索授权知识片段，再依据证据生成回答。")
        if slug == "qihang" else
        ("服务重试时为什么需要幂等键？", "识别同一业务请求，避免重复写入或扣减。")
    )
    question_draft = {
        "question_type": "short_answer", "content": question_text,
        "correct_answer": correct_answer, "score": 10, "knowledge_tag": course_title,
    }
    await conn.execute(
        """INSERT INTO exams(id, tenant_id, created_by, title, description, is_active, catalog_visible, authoring_draft)
           VALUES($1, $2, $3, $4, $5, TRUE, TRUE, $6::jsonb)
           ON CONFLICT (id) DO UPDATE SET authoring_draft=EXCLUDED.authoring_draft
           WHERE exams.tenant_id=EXCLUDED.tenant_id AND exams.authoring_draft IS NULL""",
        exam_id, tenant_id, teacher_id, title, description,
        json.dumps({"title": title, "description": description, "questions": [question_draft]}, ensure_ascii=False),
    )
    await conn.execute(
        """INSERT INTO teaching_exam_assignments(exam_id, class_id, course_id)
           VALUES($1, $2, $3)
           ON CONFLICT (exam_id) DO UPDATE SET course_id=EXCLUDED.course_id""",
        exam_id, class_id, course_id,
    )
    await conn.execute(
        """INSERT INTO teaching_exam_members(exam_id, student_id)
           VALUES($1, $2) ON CONFLICT DO NOTHING""",
        exam_id, student_id,
    )
    question_id = uuid.uuid5(uuid.NAMESPACE_URL, f"edumesh:{tenant_id}:question")
    await conn.execute(
        """INSERT INTO questions(id, tenant_id, exam_id, question_no, question_type, content,
           correct_answer, score, knowledge_tag)
           VALUES($1,$2,$3,1,'short_answer',$4,$5,10,$6)
           ON CONFLICT (id) DO NOTHING""",
        question_id, tenant_id, exam_id, question_text, correct_answer, course_title,
    )
    submission_id = uuid.uuid5(uuid.NAMESPACE_URL, f"edumesh:{tenant_id}:submission")
    await conn.execute(
        """INSERT INTO exam_submissions(id,tenant_id,exam_id,student_id,status,published_at)
           VALUES($1,$2,$3,$4,'published',NOW()) ON CONFLICT (id) DO NOTHING""",
        submission_id, tenant_id, exam_id, student_id,
    )
    review_id = uuid.uuid5(uuid.NAMESPACE_URL, f"edumesh:{tenant_id}:review")
    await conn.execute(
        """INSERT INTO exam_reviews(id,submission_id,question_id,question_type,knowledge_tag,
           student_answer,ai_score,final_score)
           VALUES($1,$2,$3,'short_answer',$4,'演示答案',8,8) ON CONFLICT (id) DO NOTHING""",
        review_id, submission_id, question_id, course_title,
    )
    await conn.execute(
        """INSERT INTO knowledge_pending_queue(id,tenant_id,question,student_id,confidence)
           VALUES($1,$2,$3,$4,0.42) ON CONFLICT (id) DO NOTHING""",
        uuid.uuid5(uuid.NAMESPACE_URL, f"edumesh:{tenant_id}:knowledge"), tenant_id,
        f"{course_title}待补充知识点", student_id,
    )
    chapter = (
        "检索增强生成先检索经授权的相关文档，再由语言模型根据证据生成回答。"
        "练习：为一个问答请求设计引用核对步骤。"
        if slug == "qihang" else
        "微服务应围绕业务边界拆分。调用超时、熔断和幂等处理能减少跨服务故障扩散。"
        "练习：设计一个库存扣减请求的幂等键。"
    )
    course = json.dumps({
        "title": course_title, "description": "为演示环境准备的合成课堂材料。",
        "chapters": [{
            "id": str(uuid.uuid5(uuid.NAMESPACE_URL, f"edumesh:{tenant_id}:chapter")),
            "title": "入门概念与练习", "content": chapter,
        }],
    }, ensure_ascii=False)
    await conn.execute(
        """INSERT INTO teaching_courses(id,tenant_id,teacher_id,draft,published,published_at)
           VALUES($1,$2,$3,$4::jsonb,$4::jsonb,NOW()) ON CONFLICT (id) DO NOTHING""",
        course_id, tenant_id, teacher_id, course,
    )
    await conn.execute(
        """INSERT INTO teaching_course_classes(course_id,class_id)
           VALUES($1,$2) ON CONFLICT DO NOTHING""", course_id, class_id,
    )
    await conn.execute(
        """INSERT INTO teaching_class_courses(class_id,course_id,is_managed)
           VALUES($1,$2,TRUE) ON CONFLICT DO NOTHING""", class_id, course_id,
    )
    await _seed_pending_review(conn, tenant_id, teacher_id, student_id, class_id, course_id)
    await _seed_resume(conn, tenant_id, student_id, course_title)
    await _seed_ai_usage(conn, tenant_id, teacher_id, student_id)


async def _seed_ai_usage(conn, tenant_id, teacher_id, student_id):
    samples = [
        ("qa_agent", "deepseek-chat", student_id, 420, 680, 1280, False),
        ("qa_agent", "deepseek-chat", student_id, 390, 540, 1140, False),
        ("teaching_copilot", "deepseek-chat", teacher_id, 610, 890, 1520, False),
        ("exam", "deepseek-chat", student_id, 980, 720, 2150, False),
        ("resume", "deepseek-chat", student_id, 1320, 960, 2410, False),
        ("interview", "local-qwen", student_id, 510, 430, 940, True),
    ]
    for idx, (agent, model, uid, pt, ct, lat, fb) in enumerate(samples):
        usage_id = uuid.uuid5(uuid.NAMESPACE_URL, f"edumesh:{tenant_id}:usage:{idx}")
        await conn.execute(
            """INSERT INTO tenant_ai_usage(
                   id, tenant_id, user_id, agent_type, model_id,
                   prompt_tokens, completion_tokens, latency_ms, fallback_used, status
               ) VALUES($1,$2,$3,$4,$5,$6,$7,$8,$9,'ok')
               ON CONFLICT (id) DO NOTHING""",
            usage_id, tenant_id, uid, agent, model, pt, ct, lat, fb,
        )


async def _seed_pending_review(conn, tenant, teacher, student, classroom, course):
    exam = uuid.uuid5(uuid.NAMESPACE_URL, f"edumesh:{tenant}:pending-exam")
    question = uuid.uuid5(uuid.NAMESPACE_URL, f"edumesh:{tenant}:pending-question")
    submission = uuid.uuid5(uuid.NAMESPACE_URL, f"edumesh:{tenant}:pending-submission")
    await conn.execute(
        """INSERT INTO exams(id,tenant_id,created_by,title)
           VALUES($1,$2,$3,'课堂案例复核') ON CONFLICT (id) DO NOTHING""", exam, tenant, teacher,
    )
    await conn.execute(
        """INSERT INTO teaching_exam_assignments(exam_id,class_id,course_id)
           VALUES($1,$2,$3) ON CONFLICT (exam_id) DO NOTHING""", exam, classroom, course,
    )
    await conn.execute(
        """INSERT INTO teaching_exam_members(exam_id,student_id)
           VALUES($1,$2) ON CONFLICT DO NOTHING""", exam, student,
    )
    await conn.execute(
        """INSERT INTO questions(id,tenant_id,exam_id,question_no,question_type,content,correct_answer,score)
           VALUES($1,$2,$3,1,'short_answer','如何验证课堂案例的实现结果？',
                  '提供可复现步骤，并说明预期运行结果。',10) ON CONFLICT (id) DO NOTHING""",
        question, tenant, exam,
    )
    await conn.execute(
        """INSERT INTO exam_submissions(id,tenant_id,exam_id,student_id,source,status,pending_review_data)
           VALUES($1,$2,$3,$4,'online','pending_review',$5::jsonb)
           ON CONFLICT (id) DO UPDATE SET pending_review_data=EXCLUDED.pending_review_data
           WHERE exam_submissions.tenant_id=EXCLUDED.tenant_id
             AND exam_submissions.status='pending_review'
             AND exam_submissions.pending_review_data IS NULL""",
        submission, tenant, exam, student, json.dumps({
            "pre_review_summary": {
                "total_score": 6, "full_score": 10, "needs_review_count": 1,
                "by_question": [{
                    "question_id": str(question), "question_no": 1, "question_type": "short_answer",
                    "content": "如何验证课堂案例的实现结果？",
                    "correct_answer": "提供可复现步骤，并说明预期运行结果。",
                    "student_answer": "准备输入并比较实际输出。",
                    "ai_feedback": "示例评语：请补充输入和预期结果。",
                    "score": 6, "full_score": 10, "needs_review": True,
                }],
            },
            "weak_points": [], "weak_points_summary": "请完善验证步骤。",
        }, ensure_ascii=False),
    )


async def _seed_resume(conn, tenant, student, course_title):
    version_id = uuid.uuid5(uuid.NAMESPACE_URL, f"edumesh:{tenant}:resume")
    await conn.execute(
        "SELECT pg_advisory_xact_lock(hashtextextended($1, 0))", f"resume-version:{tenant}:{student}",
    )
    await conn.execute(
        """INSERT INTO resume_versions(id,tenant_id,student_id,version_no,name,content)
           SELECT $1,$2::varchar,$3::uuid,COALESCE(MAX(version_no),0)+1,'合成演示简历',$4
           FROM resume_versions WHERE tenant_id=$2::varchar AND student_id=$3::uuid
           ON CONFLICT (id) DO NOTHING""",
        version_id, tenant, student,
        f"求职方向：初级开发工程师\n项目实践：完成《{course_title}》课程实验，记录验证步骤和结果。",
    )


async def _upsert_user(conn: asyncpg.Connection, tenant_id: str, username: str, email: str, role: str, password: str):
    row = await conn.fetchrow("SELECT id FROM users WHERE tenant_id=$1 AND username=$2", tenant_id, username)
    if row:
        return row["id"]
    user_id = uuid.uuid4()
    await conn.execute(
        """INSERT INTO users(id, tenant_id, username, email, password_hash, role)
           VALUES($1, $2, $3, $4, $5, $6)""",
        user_id, tenant_id, username, email, pwd_context.hash(password), role,
    )
    return user_id


if __name__ == "__main__":
    try:
        asyncio.run(seed())
    except Exception as exc:
        raise SystemExit(f"演示数据初始化失败，请确认 PostgreSQL 已启动并完成迁移: {exc}") from exc
