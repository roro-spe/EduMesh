"""Shared learning write operations. Pass the caller's AsyncSession to keep them transactional."""

import json
import uuid
import asyncio
from datetime import date, datetime, timedelta, timezone
from types import SimpleNamespace

from fastapi import HTTPException
from sqlalchemy import text

from backend.core.access import get_current_student
from backend.core.course_scope import is_managed, published_course


async def validate_learning_location(db, req, user: dict) -> None:
    get_current_student(user)
    if is_managed(req.course_id):
        snapshot = await published_course(db, req.course_id, user)
        if req.chapter_id and not any(req.chapter_id == c["id"] + ":0" for c in snapshot["chapters"]):
            raise HTTPException(404, "该课程没有此章节")
        return
    if req.chapter_id:
        try:
            document_id, chunk_text = req.chapter_id.rsplit(":", 1)
            chunk_index = int(chunk_text)
            if not document_id or chunk_index < 0:
                raise ValueError
        except ValueError as exc:
            raise HTTPException(400, "chapter_id 必须为 document_id:chunk_index") from exc
        row = await db.execute(text("""SELECT active_storage_id FROM knowledge_document_versions
            WHERE tenant_id=:tenant_id AND course_id=:course_id AND document_id=:document_id"""),
            {"tenant_id": user["tenant_id"], "course_id": req.course_id, "document_id": document_id})
        storage_id = row.scalar_one_or_none()
        if storage_id is None:
            raise HTTPException(404, "课程或讲义章节不属于当前租户")
        try:
            from backend.core.knowledge_base import COLLECTION_NAME, KnowledgeBaseClient
            client = KnowledgeBaseClient()
            def _escape(value):
                return str(value).replace("\\", "\\\\").replace('"', '\\"')
            expression = (f'document_id == "{_escape(storage_id)}" and '
                          f'tenant_id == "{_escape(user["tenant_id"])}" and '
                          f'course_id == "{_escape(req.course_id)}" and chunk_index == {chunk_index}')
            matches = await asyncio.to_thread(client._client.query, collection_name=COLLECTION_NAME,
                                              filter=expression, output_fields=["chunk_index"], limit=1)
        except Exception as exc:
            raise HTTPException(503, "暂时无法验证讲义章节，请稍后重试") from exc
        if not matches:
            raise HTTPException(404, "讲义章节不存在或不属于当前租户课程")
    elif req.course_id:
        row = await db.execute(text("SELECT 1 FROM knowledge_document_versions WHERE tenant_id=:tenant_id AND course_id=:course_id LIMIT 1"),
                               {"tenant_id": user["tenant_id"], "course_id": req.course_id})
        if row.scalar_one_or_none() is None:
            raise HTTPException(404, "课程不属于当前租户")


async def _validate_task_source(db, req, user: dict) -> None:
    if req.source_type not in ("manual", "plan", "exam", "interview"):
        raise HTTPException(422, "无效的学习任务来源")
    await validate_learning_location(db, req, user)
    params = {"tenant_id": user["tenant_id"], "student_id": user["user_id"],
              "source_id": req.source_id, "knowledge_tag": req.knowledge_tag, "course_id": req.course_id}
    if req.source_type == "exam":
        if not req.source_id or not req.knowledge_tag:
            raise HTTPException(400, "试卷错题任务需要 source_id 和 knowledge_tag")
        try:
            uuid.UUID(req.source_id)
        except (ValueError, TypeError, AttributeError) as exc:
            raise HTTPException(422, "试卷来源 ID 必须为 UUID") from exc
        row = await db.execute(text("""SELECT 1 FROM exam_submissions es
            JOIN exams e ON e.id=es.exam_id JOIN exam_reviews er ON er.submission_id=es.id
            JOIN questions q ON q.id=er.question_id AND q.exam_id=es.exam_id AND q.tenant_id=es.tenant_id
            WHERE es.id=CAST(:source_id AS UUID) AND es.tenant_id=:tenant_id AND es.student_id=:student_id
              AND es.status='published' AND e.tenant_id=es.tenant_id
              AND (CAST(:course_id AS TEXT) IS NULL OR EXISTS (
                  SELECT 1 FROM teaching_exam_assignments ta
                  WHERE ta.exam_id=es.exam_id AND ta.course_id=:course_id
              ))
              AND COALESCE(NULLIF(er.knowledge_tag,''),NULLIF(q.knowledge_tag,''))=:knowledge_tag
              AND COALESCE(er.final_score,er.ai_score)<q.score
            LIMIT 1"""), params)
        if row.scalar_one_or_none() is None:
            raise HTTPException(404, "没有找到本人已发布成绩中该知识点的错题")
    elif req.source_type == "interview":
        if not req.source_id:
            raise HTTPException(400, "面试建议任务需要 source_id")
        row = (await db.execute(text("""SELECT report FROM interview_sessions
            WHERE session_id=:source_id AND tenant_id=:tenant_id AND student_id=:student_id
              AND status='finished' AND report IS NOT NULL"""), params)).mappings().one_or_none()
        if row is None:
            raise HTTPException(404, "面试报告不存在或不属于当前学生")
        report = row["report"]
        if isinstance(report, str):
            report = json.loads(report)
        learning_paths = report.get("learning_paths") if isinstance(report, dict) else None
        if isinstance(learning_paths, list) and (req.course_id or req.knowledge_tag):
            matches = any(isinstance(path, dict)
                          and (not req.course_id or path.get("course_id") == req.course_id)
                          and (not req.knowledge_tag or path.get("knowledge_tag", path.get("tag")) == req.knowledge_tag)
                          for path in learning_paths)
            if not matches:
                raise HTTPException(400, "课程或知识点不在该面试报告的 learning_paths 中")
    if req.plan_id:
        row = await db.execute(text("""SELECT 1 FROM learning_plans
            WHERE id=:plan_id AND tenant_id=:tenant_id AND student_id=:student_id"""),
            {**params, "plan_id": str(req.plan_id)})
        if row.scalar_one_or_none() is None:
            raise HTTPException(404, "学习计划不存在")


async def create_learning_task(db, req, user: dict, *, position: int | None = None) -> dict:
    """Create or return an owned task in the caller's transaction."""
    await _validate_task_source(db, req, user)
    params = {
        "id": str(uuid.uuid4()), "tenant_id": user["tenant_id"], "student_id": user["user_id"],
        "plan_id": str(req.plan_id) if req.plan_id else None, "course_id": req.course_id,
        "chapter_id": req.chapter_id, "title": req.title.strip(), "source_type": req.source_type,
        "source_id": str(uuid.UUID(req.source_id)) if req.source_type == "exam" else req.source_id,
        "knowledge_tag": req.knowledge_tag, "due_at": req.due_at, "position": position,
    }
    row = (await db.execute(text("""INSERT INTO learning_tasks
        (id,tenant_id,student_id,plan_id,course_id,chapter_id,title,source_type,source_id,knowledge_tag,due_at,position)
        VALUES (:id,:tenant_id,:student_id,:plan_id,:course_id,:chapter_id,:title,:source_type,:source_id,:knowledge_tag,:due_at,:position)
        ON CONFLICT (tenant_id,student_id,source_type,source_id,(COALESCE(knowledge_tag,'')))
            WHERE source_id IS NOT NULL DO NOTHING
        RETURNING id,plan_id,title,course_id,chapter_id,source_type,source_id,knowledge_tag,status,due_at,position"""),
        params)).mappings().one_or_none()
    if row is None:
        row = (await db.execute(text("""SELECT id,plan_id,title,course_id,chapter_id,source_type,source_id,
            knowledge_tag,status,due_at,position FROM learning_tasks WHERE tenant_id=:tenant_id
            AND student_id=:student_id AND source_type=:source_type AND source_id=:source_id
            AND COALESCE(knowledge_tag,'')=COALESCE(:knowledge_tag,'')"""), params)).mappings().one()
    return {**dict(row), "id": str(row["id"]), "plan_id": str(row["plan_id"]) if row["plan_id"] else None}


async def create_learning_plan(db, req, user: dict) -> dict:
    """Create a plan and all validated tasks atomically in the caller's transaction."""
    get_current_student(user)
    starts = req.starts_on or date.today()
    ends = req.ends_on or (starts + timedelta(days=6))
    if ends < starts:
        raise HTTPException(400, "计划结束日期不能早于开始日期")
    plan_id = uuid.uuid4()
    params = {"id": str(plan_id), "tenant_id": user["tenant_id"], "student_id": user["user_id"],
              "title": req.title.strip(), "source": req.source, "starts_on": starts, "ends_on": ends}
    await db.execute(text("""INSERT INTO learning_plans
        (id,tenant_id,student_id,title,source,starts_on,ends_on)
        VALUES (:id,:tenant_id,:student_id,:title,:source,:starts_on,:ends_on)"""), params)
    tasks = []
    for position, item in enumerate(req.tasks):
        due_at = item.get("due_at")
        if isinstance(due_at, str):
            try:
                due_at = datetime.fromisoformat(due_at)
            except ValueError as exc:
                raise HTTPException(422, "学习任务截止时间必须为 ISO 8601 日期时间") from exc
        elif due_at is not None and not isinstance(due_at, datetime):
            raise HTTPException(422, "学习任务截止时间必须为 ISO 8601 日期时间")
        if due_at is not None and due_at.tzinfo is None:
            due_at = due_at.replace(tzinfo=timezone.utc)
        task = SimpleNamespace(title=str(item.get("title") or "学习任务").strip()[:200],
                               course_id=item.get("course_id"), chapter_id=item.get("chapter_id"),
                               source_type=item.get("source_type", "plan"), source_id=item.get("source_id"),
                               knowledge_tag=item.get("knowledge_tag"), due_at=due_at, plan_id=plan_id)
        tasks.append(await create_learning_task(db, task, user, position=position))
    return {"id": str(plan_id), "title": params["title"], "source": req.source,
            "starts_on": starts, "ends_on": ends, "tasks": tasks}


async def confirm_learning_retest(db, draft_id, user: dict) -> dict:
    """Confirm a saved preview idempotently inside an existing db transaction."""
    get_current_student(user)
    params = {"draft_id": str(draft_id), "tenant_id": user["tenant_id"], "student_id": user["user_id"]}
    draft = (await db.execute(text("""SELECT * FROM learning_retest_drafts WHERE id=:draft_id
        AND tenant_id=:tenant_id AND student_id=:student_id FOR UPDATE"""), params)).mappings().one_or_none()
    if draft is None:
        raise HTTPException(404, "复测草稿不存在")
    retest_id = draft["retest_id"]
    idempotent = retest_id is not None
    if retest_id is None:
        retest_id = uuid.uuid4()
        questions = draft["questions"]
        await db.execute(text("""INSERT INTO learning_retests
            (id,tenant_id,student_id,task_id,original_submission_id,knowledge_tag,questions,status)
            VALUES (:id,:tenant_id,:student_id,:task_id,:source_id,:knowledge_tag,:questions,'pending')"""), {
                **params, "id": str(retest_id), "task_id": str(draft["task_id"]),
                "source_id": draft["original_submission_id"], "knowledge_tag": draft["knowledge_tag"],
                "questions": json.dumps(questions, ensure_ascii=False) if not isinstance(questions, str) else questions,
            })
        await db.execute(text("""UPDATE learning_retest_drafts SET status='confirmed',retest_id=:retest_id,
            confirmed_at=NOW() WHERE id=:draft_id"""), {**params, "retest_id": str(retest_id)})
    row = (await db.execute(text("SELECT id,task_id,status,questions FROM learning_retests WHERE id=:id"),
                            {"id": str(retest_id)})).mappings().one()
    questions = row["questions"]
    if isinstance(questions, str):
        questions = json.loads(questions)
    return {"id": str(row["id"]), "task_id": str(row["task_id"]), "status": row["status"],
            "questions": questions, "idempotent": idempotent}
