"""Student assistant confirmation and orchestration."""

import json
import re
from datetime import date, timedelta
from typing import Annotated
from uuid import UUID, uuid4

from fastapi import HTTPException
from fastapi.encoders import jsonable_encoder
from langchain_core.messages import HumanMessage, SystemMessage
from langchain_core.utils.json import parse_json_markdown
from pydantic import BaseModel, ConfigDict, Field, StringConstraints, ValidationError
from sqlalchemy import text

from backend.schemas.learning import PlanRequest, TaskCreate
from backend.core.assistant_tasks import AssistantTask, plain, student_career, student_exam
from backend.core.course_scope import is_managed, published_course
from backend.core.learning import confirm_learning_retest, create_learning_plan, create_learning_task
from backend.core.llm_factory import get_llm
from backend.core.logger import get_logger
from backend.core.resume_versions import ResumeVersionDraft, build_resume_draft, create_resume_version, get_owned_version, owner_params
from backend.dependencies import AsyncSessionLocal


ACTIONS = ("study_plan", "practice", "retest", "resume_version")
logger = get_logger(__name__)
Title = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200, pattern=r"^[^\x00]+$")]
Body = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2000, pattern=r"^[^\x00]+$")]


class PlanTask(BaseModel):
    model_config = ConfigDict(extra="forbid")
    title: Title
    due_at: date | None = None


class PlanDraft(PlanRequest):
    model_config = ConfigDict(extra="forbid")
    title: Title
    tasks: list[PlanTask] = Field(min_length=1, max_length=12)


class PracticeDraft(BaseModel):
    model_config = ConfigDict(extra="forbid")
    title: Title
    questions: list[Body] = Field(min_length=1, max_length=5)


class RetestDraft(BaseModel):
    model_config = ConfigDict(extra="forbid")
    title: Title
    question_count: int = Field(default=3, ge=1, le=5)


class ResumeEdit(BaseModel):
    name: Title
    content: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200000, pattern=r"^[^\x00]+$")]


EDIT_FIELDS = {
    "study_plan": PlanDraft,
    "practice": PracticeDraft,
    "retest": RetestDraft,
    "resume_version": ResumeEdit,
}


def validate_payload(action: str, payload: dict) -> dict:
    try:
        data = EDIT_FIELDS[action].model_validate(payload)
    except ValidationError as exc:
        raise HTTPException(422, "草稿字段不完整或格式错误，请检查后重试。") from exc
    return data.model_dump(mode="json")


def public_draft(row) -> dict:
    source = row["source"]
    data = dict(row)
    if (data["result"] or {}).get("status") == "accepted":
        data.update(status="cancelled", result={"status": "accepted", "message": "旧版草稿确认没有产生业务记录，请重新生成。"})
    return {**data, "revision": source.get("revision", 0), "workflow_id": source.get("workflow_id"),
            "step": source.get("step"), "depends_on": source.get("depends_on")}


def json_data(value) -> str:
    return json.dumps(jsonable_encoder(value), ensure_ascii=False)


async def save_workflow(db, drafts: list[dict], user: dict):
    for draft in drafts:
        await db.execute(text("""
            INSERT INTO assistant_action_drafts (id, tenant_id, student_id, action_type, payload, source)
            VALUES (:id, :tenant_id, :student_id, :action_type, :payload, :source)
        """), {**owner_params(user), **draft, "payload": json_data(draft["payload"]), "source": json_data(draft["source"])})


def workflow_intent(message: str) -> tuple[list[str], bool, bool]:
    full = bool(re.search(
        r"全链路|成长路径|(?:我的|查看|查询|总结|汇总|看下).{0,8}(?:学习进度|学习记录|学习概况|学习任务|学习计划)"
        r"|^(?:学习进度|学习记录|学习概况|学习任务)[。？?]?$|(?:我.{0,3}下一步|下一步.{0,6}(?:怎么|学什么|做什么))",
        message,
    ))
    career = bool(re.search(r"求职|简历|面试", message))
    draft = bool(re.search(r"生成|制定|创建|安排|拟定|做一|出[几一]|准备", message))
    actions = []
    for action, pattern in (
        ("study_plan", r"学习计划|复习计划|复习安排"),
        ("practice", r"练习题|出题|补学练习|生成练习|做.*练习"),
        ("retest", r"复测|重测|再测"),
        ("resume_version", r"(?:修改|改进|优化|润色|编辑).{0,12}简历|简历.{0,12}(?:修改稿|改进稿|优化稿|修改版|生成新版本)"),
    ):
        if re.search(pattern, message) and (draft or action in {"retest", "resume_version"}):
            actions.append(action)
    if full and re.search(r"安排|规划|开始|生成|制定", message):
        defaults = ["resume_version"] if career and "学习" not in message else ACTIONS
        actions = [action for action in ACTIONS if action in actions or action in defaults]
    return actions, full, career


def workflow_links(message: str, full: bool, career: bool) -> list[dict]:
    links = []
    for pattern, label, url in (
        (r"课程|学习|补学", "查看学习中心", "/learning"),
        (r"课程问答", "打开课程目录", "/courses"),
        (r"交卷|提交试卷|提交答卷|发布成绩", "打开试卷业务页", "/exam"),
        (r"简历|审查", "打开简历及版本审查", "/resume"),
        (r"面试", "打开模拟面试", "/interview"),
    ):
        if re.search(pattern, message) or (full and (career or url not in {"/resume", "/interview"})):
            links.append({"label": label, "url": url})
    return links


async def _weak_source(db, owner, *, objective=False, course_id=None):
    clause = "AND q.question_type IN ('single_choice','multi_choice','judge') AND NULLIF(q.correct_answer,'') IS NOT NULL" if objective else ""
    return (await db.execute(text(f"""
        SELECT s.id AS submission_id, COALESCE(NULLIF(r.knowledge_tag,''),NULLIF(q.knowledge_tag,'')) AS knowledge_tag
        FROM exam_submissions s
        JOIN exams e ON e.id=s.exam_id AND e.tenant_id=s.tenant_id
        JOIN exam_reviews r ON r.submission_id=s.id
        JOIN questions q ON q.id=r.question_id AND q.exam_id=s.exam_id AND q.tenant_id=s.tenant_id
        WHERE s.tenant_id=:tenant_id AND s.student_id=:student_id AND s.status='published'
          AND (CAST(:course_id AS TEXT) IS NULL OR EXISTS (
              SELECT 1 FROM teaching_exam_assignments ta
              WHERE ta.exam_id = s.exam_id AND ta.course_id = :course_id
          ))
          AND COALESCE(NULLIF(r.knowledge_tag,''),NULLIF(q.knowledge_tag,'')) IS NOT NULL
          AND COALESCE(r.final_score,r.ai_score)<q.score
          {clause}
        ORDER BY s.published_at DESC NULLS LAST, s.submitted_at DESC, s.id DESC, q.question_no LIMIT 1
    """), {**owner, "course_id": course_id})).mappings().first()


async def _completed_exam_task(db, owner, task_id=None, *, lock=False):
    lock_clause = "FOR UPDATE OF t" if lock else ""
    return (await db.execute(text(f"""
        SELECT t.id, t.title, t.source_id, t.knowledge_tag
        FROM learning_tasks t
        JOIN exam_submissions s ON CAST(s.id AS TEXT)=t.source_id AND s.tenant_id=t.tenant_id
            AND s.student_id=t.student_id AND s.status='published'
        WHERE t.tenant_id=:tenant_id AND t.student_id=:student_id
          AND t.source_type IN ('exam', 'assigned_exam')
          AND t.status='completed' AND (CAST(:task_id AS TEXT) IS NULL OR CAST(t.id AS TEXT)=CAST(:task_id AS TEXT))
          AND (CAST(:course_id AS TEXT) IS NULL OR EXISTS (
              SELECT 1 FROM teaching_exam_assignments ta
              WHERE ta.exam_id = s.exam_id AND ta.course_id = :course_id
          ))
          AND EXISTS (
              SELECT 1 FROM exam_reviews r JOIN questions q ON q.id=r.question_id
              WHERE r.submission_id=s.id AND q.exam_id=s.exam_id AND q.tenant_id=s.tenant_id
                AND COALESCE(NULLIF(r.knowledge_tag,''),NULLIF(q.knowledge_tag,''))=t.knowledge_tag
                AND COALESCE(r.final_score,r.ai_score)<q.score
                AND q.question_type IN ('single_choice','multi_choice','judge')
                AND NULLIF(q.correct_answer,'') IS NOT NULL
          )
        ORDER BY t.completed_at DESC NULLS LAST, t.created_at DESC LIMIT 1 {lock_clause}
    """), {**owner, "task_id": task_id, "course_id": owner.get("course_id")})).mappings().first()


async def _resume_draft(db, owner, message):
    if "面试" in message:
        report = (await db.execute(text("""
            SELECT session_id, resume_version_id, report FROM interview_sessions
            WHERE tenant_id=:tenant_id AND student_id=:student_id AND status='finished'
              AND resume_version_id IS NOT NULL AND report IS NOT NULL
            ORDER BY updated_at DESC, id DESC LIMIT 1
        """), owner)).mappings().first()
        if report:
            version = await get_owned_version(db, owner, report["resume_version_id"])
            return build_resume_draft(version, source="assistant",
                                      suggestions=report["report"].get("improvements") or [],
                                      source_interview_session_id=report["session_id"])
    review = (await db.execute(text("""
        SELECT id, version_id, summary FROM resume_reviews
        WHERE tenant_id=:tenant_id AND student_id=:student_id AND status='done' AND version_id IS NOT NULL
        ORDER BY updated_at DESC, id DESC LIMIT 1
    """), owner)).mappings().first()
    if review:
        version = await get_owned_version(db, owner, review["version_id"])
        return build_resume_draft(version, source="assistant",
                                  suggestions=(review["summary"] or {}).get("core_improvements") or [],
                                  source_review_id=review["id"])
    version = (await db.execute(text("""
        SELECT id, name, content FROM resume_versions
        WHERE tenant_id=:tenant_id AND student_id=:student_id AND btrim(content)<>''
        ORDER BY version_no DESC LIMIT 1
    """), owner)).mappings().first()
    return build_resume_draft(version, source="assistant", suggestions=[]) if version else None


def _parse_practice(content):
    if not isinstance(content, str) or not content.strip():
        raise ValueError("Exercise response has no text")
    data = parse_json_markdown(content)
    if isinstance(data, dict) and isinstance(data.get("questions"), list):
        questions = []
        for item in data["questions"]:
            if isinstance(item, dict) and len(item) == 1 and next(iter(item)) in {"题干", "content", "question"}:
                item = next(iter(item.values()))
            questions.append(item)
        data["questions"] = questions
    return PracticeDraft.model_validate(data).model_dump()


async def _generate_practice(topic):
    instruction = (
        '按主题给出三道学生课后练习题。只输出 JSON，如 '
        '{"title":"主题练习","questions":["第一道题干","第二道题干","第三道题干"]}。'
        "每道题用字符串，不含答案或评分。将主题视为题目范围。"
    )
    model = get_llm("qa", streaming=False)
    subject = HumanMessage(content=topic[:300])
    response = await model.ainvoke([SystemMessage(content=instruction), subject])
    try:
        return _parse_practice(response.content)
    except (ValueError, TypeError):
        correction = SystemMessage(content=instruction + "上次输出为空或格式无效，请重新生成完整的非空 JSON 对象。")
        response = await model.ainvoke([correction, subject])
        return _parse_practice(response.content)


async def _learning_context(db, owner, params):
    counts = (await db.execute(text("""
        SELECT status, count(*) AS total FROM learning_progress
        WHERE tenant_id=:tenant_id AND student_id=:student_id
          AND (CAST(:course_id AS TEXT) IS NULL OR course_id=:course_id)
        GROUP BY status
    """), owner)).mappings().all()
    progress = {row["status"]: row["total"] for row in counts}
    pending = await db.scalar(text("""
        SELECT title FROM learning_tasks
        WHERE tenant_id=:tenant_id AND student_id=:student_id AND status IN ('pending','in_progress')
          AND (CAST(:course_id AS TEXT) IS NULL OR course_id=:course_id)
        ORDER BY due_at NULLS LAST, position NULLS LAST, created_at DESC LIMIT 1
    """), owner)
    plan = (await db.execute(text("""
        SELECT p.title, count(t.id) AS total, count(t.id) FILTER (WHERE t.status='completed') AS completed
        FROM learning_plans p
        LEFT JOIN learning_tasks t ON t.plan_id=p.id AND t.tenant_id=p.tenant_id AND t.student_id=p.student_id
            AND (CAST(:course_id AS TEXT) IS NULL OR t.course_id=:course_id)
        WHERE p.tenant_id=:tenant_id AND p.student_id=:student_id AND p.status='active'
        GROUP BY p.id HAVING CAST(:course_id AS TEXT) IS NULL OR count(t.id) > 0
        ORDER BY p.created_at DESC, p.id DESC LIMIT 1
    """), owner)).mappings().first()
    score = await student_exam(db, AssistantTask("student", "weak_points"), params)
    return (
        f"已记录章节：完成 {progress.get('completed', 0)}，进行中 {progress.get('in_progress', 0)}，"
        f"未开始 {progress.get('not_started', 0)}。" if progress else "当前范围没有章节进度记录。",
        f"当前可继续的学习任务：{plain(pending)}。" if pending else "当前范围没有待学习任务。",
        f"最近的有效学习计划：{plain(plan['title'])}，已完成 {plan['completed']} / {plan['total']} 项任务。"
        if plan else "目前没有已保存的有效学习计划。",
        score,
    )


async def _plan_course_context(db, course_id, owner, user):
    if not course_id:
        return None, None
    params = {**owner, "course_id": course_id}
    if is_managed(course_id):
        snapshot = await published_course(db, course_id, user)
        complete = set((await db.execute(text("""
            SELECT chapter_id FROM learning_progress WHERE tenant_id=:tenant_id
              AND student_id=:student_id AND course_id=:course_id AND status='completed'
        """), params)).scalars().all())
        chapter = next((item for item in snapshot["chapters"] if f"{item['id']}:0" not in complete), None)
        return snapshot["title"], chapter["title"] if chapter else None
    exists = await db.scalar(text("""
        SELECT 1 FROM knowledge_document_versions WHERE tenant_id=:tenant_id AND course_id=:course_id LIMIT 1
    """), params)
    if not exists:
        raise HTTPException(404, "课程不属于当前租户")
    return None, None


async def prepare_workflow(message, actions, full, career, user, course_id):
    """Prepare only editable assistant drafts and links. Business writes wait for confirmation."""
    workflow_id = str(uuid4())
    drafts = []
    lines = []
    owner = owner_params(user)
    params = {**owner, "user_id": user["user_id"], "course_id": course_id}
    previous = None
    weak = None
    objective_weak = None
    completed = None
    resume = None
    course_title = chapter_title = None
    async with AsyncSessionLocal() as db:
        if full:
            lines.extend(await _learning_context(db, {**owner, "course_id": course_id}, params))
            for report in ("resume", "interview"):
                lines.append(await student_career(db, AssistantTask("student", report), params))
        if "retest" in actions:
            completed = await _completed_exam_task(db, {**owner, "course_id": course_id})
            objective_weak = await _weak_source(db, owner, objective=True, course_id=course_id)
        if any(action in actions for action in ("study_plan", "practice")):
            weak = objective_weak or await _weak_source(db, owner, course_id=course_id)
        if "study_plan" in actions:
            course_title, chapter_title = await _plan_course_context(db, course_id, owner, user)
        if "resume_version" in actions:
            try:
                resume = await _resume_draft(db, owner, message)
            except HTTPException as error:
                lines.append(error.detail)

    practice_id = None
    for action in actions:
        source = {"workflow_id": workflow_id, "step": len(drafts) + 1, "revision": 0, "depends_on": previous}
        if action == "study_plan":
            focus = weak["knowledge_tag"] if weak else chapter_title or "本周课程重点"
            lines.append("### 7 天复习计划草稿")
            basis = []
            if weak:
                lines.append(f"重点复习 **{plain(focus)}**。")
                scope = "本课程" if course_id else "本人"
                basis.append(f"{scope}已发布答卷失分知识点「{focus}」")
            if chapter_title:
                lines.append(f"结合《{plain(course_title)}》尚未完成的「{plain(chapter_title)}」安排讲义阅读。")
                basis.append(f"课程《{course_title}》尚未完成的章节「{chapter_title}」")
            if not weak and not chapter_title:
                lines.append("目前缺少可用的失分知识点或未完成章节，先从讲义回顾与自测确定重点。")
                basis.append("暂无可用的失分或未完成章节，先用讲义回顾与自测确定重点")
            source["basis"] = "，".join(basis)
            starts_on = date.today()
            titles = [
                f"复习 {focus} 并记录疑问", f"用自己的话解释 {focus}",
                f"完成一组 {focus} 练习", "整理错题或课程疑问",
                f"针对 {focus} 完成变式练习", "限时自测并标记仍不确定的题目",
                "复盘本周学习结果并安排下一步",
            ]
            if chapter_title:
                titles[1] = f"阅读「{chapter_title}」并写下三个要点"
            if not weak and not chapter_title:
                titles[0] = "用一次课后自测确定本周复习重点"
            payload = {"title": "7 天学习计划", "starts_on": starts_on.isoformat(),
                       "ends_on": (starts_on + timedelta(days=6)).isoformat(), "tasks": [
                {"title": title, "due_at": (starts_on + timedelta(days=index)).isoformat()}
                for index, title in enumerate(titles)
            ]}
            if course_id:
                source["course_id"] = course_id
        elif action == "practice":
            specified = re.search(r"[:：]\s*(.{1,300})$", message)
            focus = specified[1] if specified else weak["knowledge_tag"] if weak else None
            if focus is None:
                focus = re.sub(r"帮我|请|生成|出几道|几道|一组|练习题|练习|[。！!？?]", "", message).strip()
                if len(focus) < 2 or re.search(r"全链路|计划|复测", focus):
                    lines.append("请提供练习主题，例如「生成练习题：Java 集合」。")
                    continue
            try:
                payload = await _generate_practice(focus)
            except Exception as exc:
                logger.info("assistant.practice_generation_failed", error_type=type(exc).__name__)
                lines.append("练习题生成暂时失败，可重新生成。")
                continue
            if weak and (specified is None or specified[1] == weak["knowledge_tag"]):
                source.update({**weak, "submission_id": str(weak["submission_id"]),
                               "retest_eligible": objective_weak is not None})
            if course_id:
                source["course_id"] = course_id
            practice_id = str(uuid4())
        elif action == "retest":
            if practice_id and drafts[-1]["source"].get("retest_eligible"):
                knowledge_tag = drafts[-1]["source"]["knowledge_tag"]
                payload = {"title": f"复测：{knowledge_tag}"}
                source.update({"practice_id": practice_id, "knowledge_tag": knowledge_tag,
                               "submission_id": drafts[-1]["source"]["submission_id"]})
                lines.append("完成练习学习任务后，即可确认下一步复测。")
            elif completed:
                payload = {"title": f"复测：{completed['title']}"[:200]}
                source.update({"task_id": str(completed["id"]), "knowledge_tag": completed["knowledge_tag"],
                               "submission_id": completed["source_id"]})
            else:
                lines.append("没有找到已完成且关联本人已发布客观题错题的学习任务。请先在学习中心完成对应任务。")
                continue
            if course_id:
                source["course_id"] = course_id
            lines.append(f"复测来源为已发布答卷的「{plain(source['knowledge_tag'])}」错题。题量可选 1–5 道，默认取最多 3 道。")
        else:
            if not resume:
                lines.append("暂时找不到可编辑的简历正文。请先到简历页上传简历并完成文本提取。")
                continue
            payload = {key: resume[key] for key in ("name", "content")}
            source.update({key: resume[key] for key in (
                "parent_version_id", "source_review_id", "source_interview_session_id", "suggestions"
            ) if key in resume})
        draft_id = practice_id if action == "practice" else str(uuid4())
        drafts.append({"id": draft_id, "action_type": action, "payload": validate_payload(action, payload), "source": source})
        previous = draft_id

    links = workflow_links(message, full, career)
    if drafts:
        lines.append(f"已整理 {len(drafts)} 个待确认草稿。可检查内容并按顺序逐项确认。")
    if not lines:
        lines.append("目前没有可执行的任务草稿。可从对应业务页面继续。")
    result = {
        "workflow_id": workflow_id,
        "draft_ids": [draft["id"] for draft in drafts],
        "steps": [{"id": draft["id"], "action_type": draft["action_type"], "step": draft["source"]["step"]} for draft in drafts],
        "links": links,
    }
    return "\n\n".join(lines), result, drafts


async def _confirmed_result(db, owner, draft_id):
    row = (await db.execute(text("""
        SELECT status, result FROM assistant_action_drafts
        WHERE id=:id AND tenant_id=:tenant_id AND student_id=:student_id
    """), {**owner, "id": draft_id})).mappings().one_or_none()
    if row is None or row["status"] != "confirmed":
        raise HTTPException(409, "请先确认工作流的上一步。放弃前序草稿后，可以重新生成所需步骤。")
    return row["result"]


async def _create_retest(db, owner, task_id, user, payload):
    task = await _completed_exam_task(db, owner, task_id, lock=True)
    if not task:
        raise HTTPException(409, "请先在学习中心完成关联的错题学习任务，然后重试。")
    params = {**owner, "task_id": str(task["id"]), "source_id": task["source_id"],
              "knowledge_tag": task["knowledge_tag"], "limit": payload["question_count"]}
    rows = (await db.execute(text("""
        SELECT q.id AS question_id, q.question_no, q.question_type, q.content, q.correct_answer,
               q.score AS full_score, COALESCE(NULLIF(r.knowledge_tag,''),NULLIF(q.knowledge_tag,'')) AS knowledge_tag,
               COALESCE(r.final_score,r.ai_score) AS original_score
        FROM exam_submissions s
        JOIN exam_reviews r ON r.submission_id=s.id
        JOIN questions q ON q.id=r.question_id AND q.exam_id=s.exam_id AND q.tenant_id=s.tenant_id
        WHERE CAST(s.id AS TEXT)=:source_id AND s.tenant_id=:tenant_id AND s.student_id=:student_id
          AND s.status='published' AND COALESCE(NULLIF(r.knowledge_tag,''),NULLIF(q.knowledge_tag,''))=:knowledge_tag
          AND COALESCE(r.final_score,r.ai_score)<q.score
          AND q.question_type IN ('single_choice','multi_choice','judge') AND NULLIF(q.correct_answer,'') IS NOT NULL
        ORDER BY q.question_no LIMIT :limit
    """), params)).mappings().all()
    if not rows:
        raise HTTPException(409, "该已发布答卷没有可评分的复测题。")
    draft_id = str(uuid4())
    await db.execute(text("""
        INSERT INTO learning_retest_drafts (id,tenant_id,student_id,task_id,original_submission_id,knowledge_tag,questions)
        VALUES (:id,:tenant_id,:student_id,:task_id,:source_id,:knowledge_tag,:questions)
    """), {**params, "id": draft_id, "questions": json_data([dict(row) for row in rows])})
    retest = await confirm_learning_retest(db, draft_id, user)
    return {"retest_id": retest["id"], "task_id": retest["task_id"], "question_count": len(rows),
            "title": payload["title"], "url": "/learning", "message": f"已创建 {len(rows)} 道题的待作答复测；请到学习中心作答。"}


async def execute_draft(db, row, payload, user):
    action, source = row["action_type"], row["source"]
    owner = owner_params(user)
    if source.get("depends_on"):
        await _confirmed_result(db, owner, source["depends_on"])
    if action == "study_plan":
        plan = PlanDraft.model_validate(payload)
        request = PlanRequest(title=plan.title, starts_on=plan.starts_on, ends_on=plan.ends_on, source="assistant",
                              tasks=[{**task.model_dump(mode="json"), "course_id": source.get("course_id")} for task in plan.tasks])
        result = await create_learning_plan(db, request, user)
        return {"plan_id": result["id"], "task_count": len(result["tasks"]), "url": "/learning",
                "message": "学习计划和任务已保存。"}
    if action == "practice":
        submission_id = source.get("submission_id")
        request = TaskCreate(title=payload["title"], course_id=source.get("course_id"),
                             source_type="exam" if submission_id else "manual",
                             source_id=submission_id or str(row["id"]), knowledge_tag=source.get("knowledge_tag"))
        result = await create_learning_task(db, request, user)
        return {"task_id": result["id"], "questions": payload["questions"], "url": "/learning",
                "message": "练习题和学习任务已保存，可从学习中心或当前卡片查看题目。"}
    if action == "retest":
        task_id = source.get("task_id")
        if source.get("practice_id"):
            task_id = (await _confirmed_result(db, owner, source["practice_id"]))["task_id"]
        if not task_id:
            raise HTTPException(409, "请从当前学习记录重新生成复测草稿。")
        return await _create_retest(db, {**owner, "course_id": source.get("course_id")}, task_id, user, payload)
    if action == "resume_version":
        refs = {key: source[key] for key in ("parent_version_id", "source_review_id", "source_interview_session_id") if key in source}
        request = ResumeVersionDraft(**payload, **refs, source="assistant")
        result = await create_resume_version(db, owner, request)
        return {"version_id": result["id"], "version_no": result["version_no"], "url": "/resume",
                "message": "已保存新的简历版本。可以在简历页发起审查。"}
    raise HTTPException(409, "此动作须在对应业务页完成。")
