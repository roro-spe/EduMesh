import json
import uuid
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException
from pydantic import ValidationError
from sqlalchemy import text

from backend.core.learning import (
    confirm_learning_retest,
    create_learning_plan,
    create_learning_task,
    validate_learning_location,
)
from backend.dependencies import AsyncSessionLocal
from backend.core.access import active_student
from backend.core.course_scope import check_course_access, is_managed, visible_course_chapter_titles
from backend.repositories.learning import load_overview
from backend.schemas.learning import ProgressRequest, PlanRequest, TaskCreate, TaskUpdate, RetestAnswer


router = APIRouter()


def _user_params(user: dict) -> dict:
    return {"tenant_id": user["tenant_id"], "student_id": user["user_id"]}


def _json(value):
    if isinstance(value, str):
        return json.loads(value)
    return value


@router.get("/overview")
async def overview(current_user: dict = Depends(active_student)):
    p = _user_params(current_user)
    async with AsyncSessionLocal() as db:
        progress, tasks, plans, retests = await load_overview(db, p)
        if any(is_managed(r["course_id"]) for r in progress):
            courses = await visible_course_chapter_titles(db, current_user)
            names = {(key, c["id"] + ":0"): (snapshot["title"], c["title"])
                     for key, snapshot in courses.items() for c in snapshot["chapters"]}
            current = []
            for row in progress:
                labels = names.get((row["course_id"], row["chapter_id"]))
                if labels:
                    current.append({**row, "course_title": labels[0], "title": labels[1]})
                elif not is_managed(row["course_id"]):
                    current.append(row)
            progress = current
    task_rows = [dict(r) for r in tasks]
    by_plan = {}
    for task in task_rows:
        if task["plan_id"]:
            by_plan.setdefault(str(task["plan_id"]), []).append(task)
    plan_rows = [{**dict(r), "start_date": r["starts_on"], "end_date": r["ends_on"],
                  "tasks": by_plan.get(str(r["id"]), [])} for r in plans]
    return {"progress": [dict(r) for r in progress], "tasks": task_rows, "plans": plan_rows,
            "retests": [_public_retest_draft(r) if r["status"] == "draft" else _public_retest_summary(r)
                        for r in retests]}


@router.get("/summary")
async def summary(current_user: dict = Depends(active_student)):
    return await overview(current_user)


@router.get("/courses/{course_id}/progress")
async def course_progress(course_id: str, current_user: dict = Depends(active_student)):
    await check_course_access(course_id, current_user)
    p = {**_user_params(current_user), "course_id": course_id}
    async with AsyncSessionLocal() as db:
        rows = (await db.execute(text("""SELECT course_id, chapter_id, status, started_at, completed_at
            FROM learning_progress WHERE tenant_id=:tenant_id AND student_id=:student_id AND course_id=:course_id
            ORDER BY chapter_id"""), p)).mappings().all()
    return {"items": [dict(r) for r in rows]}


@router.post("/progress")
async def update_progress(req: ProgressRequest, current_user: dict = Depends(active_student)):
    p = {**_user_params(current_user), **req.model_dump(), "id": str(uuid.uuid4()), "now": datetime.now(timezone.utc)}
    async with AsyncSessionLocal.begin() as db:
        await validate_learning_location(db, req, current_user)
        await db.execute(text("""
            INSERT INTO learning_progress (id, tenant_id, student_id, course_id, chapter_id, status, started_at, completed_at)
            VALUES (:id, :tenant_id, :student_id, :course_id, :chapter_id, :status,
                    CASE WHEN CAST(:status AS VARCHAR) <> 'not_started' THEN CAST(:now AS TIMESTAMPTZ) ELSE NULL END,
                    CASE WHEN CAST(:status AS VARCHAR) = 'completed' THEN CAST(:now AS TIMESTAMPTZ) ELSE NULL END)
            ON CONFLICT (tenant_id, student_id, course_id, chapter_id) DO UPDATE SET
                status=EXCLUDED.status, started_at=COALESCE(learning_progress.started_at, EXCLUDED.started_at),
                completed_at=EXCLUDED.completed_at, updated_at=NOW()
        """), p)
    return {"course_id": req.course_id, "chapter_id": req.chapter_id, "status": req.status}


@router.put("/courses/{course_id}/chapters/{chapter_id}/progress")
async def update_nested_progress(course_id: str, chapter_id: str, payload: dict,
                                 current_user: dict = Depends(active_student)):
    try:
        req = ProgressRequest(course_id=course_id, chapter_id=chapter_id, status=payload.get("status", "not_started"))
    except ValidationError as exc:
        raise HTTPException(422, "课程、章节或进度状态格式无效") from exc
    return await update_progress(req, current_user)


@router.post("/plans", status_code=201)
async def create_plan(req: PlanRequest, current_user: dict = Depends(active_student)):
    async with AsyncSessionLocal.begin() as db:
        return await create_learning_plan(db, req, current_user)


@router.get("/plans/{plan_id}")
async def get_plan(plan_id: uuid.UUID, current_user: dict = Depends(active_student)):
    p = {**_user_params(current_user), "id": str(plan_id)}
    async with AsyncSessionLocal() as db:
        plan = (await db.execute(text("""SELECT id,title,source,starts_on,ends_on,status FROM learning_plans
            WHERE id=:id AND tenant_id=:tenant_id AND student_id=:student_id"""), p)).mappings().one_or_none()
        if plan is None:
            raise HTTPException(404, "学习计划不存在")
        tasks = (await db.execute(text("""SELECT t.id,t.title,t.course_id,t.chapter_id,t.source_type,t.source_id,
            t.knowledge_tag,t.status,t.due_at,t.position,practice.questions AS practice_questions
            FROM learning_tasks t
            LEFT JOIN LATERAL (
                SELECT d.result->'questions' AS questions FROM assistant_action_drafts d
                WHERE d.tenant_id=t.tenant_id AND d.student_id=t.student_id AND d.action_type='practice'
                  AND d.status='confirmed' AND d.result->>'task_id'=CAST(t.id AS TEXT)
                ORDER BY d.confirmed_at DESC LIMIT 1
            ) practice ON TRUE
            WHERE t.plan_id=:id AND t.tenant_id=:tenant_id AND t.student_id=:student_id
              AND t.status <> 'cancelled'
            ORDER BY t.position NULLS LAST, t.created_at"""), p)).mappings().all()
    return {**dict(plan), "tasks": [dict(r) for r in tasks]}


@router.post("/tasks", status_code=201)
async def create_task(req: TaskCreate, current_user: dict = Depends(active_student)):
    async with AsyncSessionLocal.begin() as db:
        row = await create_learning_task(db, req, current_user, position=req.position)
    return row


@router.patch("/tasks/{task_id}")
async def update_task(task_id: uuid.UUID, req: TaskUpdate, current_user: dict = Depends(active_student)):
    fields = req.model_dump(exclude_unset=True)
    if not fields:
        raise HTTPException(400, "没有可更新的字段")
    if any(key in fields and fields[key] is None for key in ("status", "title")):
        raise HTTPException(422, "任务标题和状态不能为空")
    sets = []
    for key in fields:
        sets.append(f"{key}=:{key}")
    if fields.get("status") == "completed":
        sets.append("completed_at=NOW()")
    elif fields.get("status") in {"pending", "in_progress", "cancelled"}:
        sets.append("completed_at=NULL")
    p = {**_user_params(current_user), "id": str(task_id), **fields}
    async with AsyncSessionLocal.begin() as db:
        if set(fields) != {"status"} or fields["status"] == "cancelled":
            assigned = await db.scalar(text("""
                SELECT 1 FROM learning_tasks
                WHERE id=:id AND tenant_id=:tenant_id AND student_id=:student_id AND source_type='assigned_exam'
            """), p)
            if assigned:
                raise HTTPException(409, "教师布置的任务仅支持更新学习状态")
        row = (await db.execute(text(f"""UPDATE learning_tasks SET {', '.join(sets)}
            WHERE id=:id AND tenant_id=:tenant_id AND student_id=:student_id
            RETURNING id,title,course_id,chapter_id,source_type,source_id,knowledge_tag,status,due_at,position"""), p)).mappings().one_or_none()
        if row is None:
            raise HTTPException(404, "学习任务不存在")
    return dict(row)


def _question_public(q):
    return {"question_id": str(q["question_id"]), "question_no": q["question_no"],
            "question_type": q["question_type"], "content": q["content"],
            "full_score": q["full_score"], "knowledge_tag": q["knowledge_tag"]}


def _public_retest_draft(row):
    questions = _json(row["questions"])
    return {
        "id": str(row["id"]), "task_id": str(row["task_id"]), "status": "draft",
        "title": f"复测：{row['title']}", "original_submission_id": row["original_submission_id"],
        "knowledge_tag": row["knowledge_tag"], "created_at": row["created_at"], "result": None,
        "question_count": len(questions), "questions": [_question_public(q) for q in questions],
    }


def _public_retest_summary(row):
    return {key: _json(value) if key == "result" else value
            for key, value in row.items() if key not in {"questions", "title"}}


@router.post("/tasks/{task_id}/retest-draft", status_code=201)
async def retest_draft(task_id: uuid.UUID, current_user: dict = Depends(active_student)):
    p = {**_user_params(current_user), "task_id": str(task_id)}
    async with AsyncSessionLocal.begin() as db:
        task = (await db.execute(text("""SELECT id,title,source_type,source_id,knowledge_tag,status
            FROM learning_tasks WHERE id=:task_id AND tenant_id=:tenant_id AND student_id=:student_id
            FOR UPDATE"""), p)).mappings().one_or_none()
        if task is None:
            raise HTTPException(404, "学习任务不存在")
        if task["status"] != "completed":
            raise HTTPException(409, "完成学习任务后才能发起复测")
        if task["source_type"] not in {"exam", "assigned_exam"} or not task["source_id"] or not task["knowledge_tag"]:
            raise HTTPException(409, "当前任务没有可复测的原试卷薄弱点")
        existing = (await db.execute(text("""
            SELECT id, task_id, original_submission_id, knowledge_tag, questions, created_at
            FROM learning_retest_drafts
            WHERE task_id=:task_id AND tenant_id=:tenant_id AND student_id=:student_id
              AND status='draft' AND retest_id IS NULL
            ORDER BY created_at DESC, id DESC LIMIT 1
        """), p)).mappings().first()
        if existing:
            return _public_retest_draft({**existing, "title": task["title"]})
        rows = (await db.execute(text("""SELECT q.id AS question_id,q.question_no,q.question_type,
            q.content,q.correct_answer,q.score AS full_score,
            COALESCE(NULLIF(er.knowledge_tag,''),NULLIF(q.knowledge_tag,'')) AS knowledge_tag,
            COALESCE(er.final_score,er.ai_score) AS original_score
            FROM exam_submissions es JOIN exams e ON e.id=es.exam_id
            JOIN exam_reviews er ON er.submission_id=es.id
            JOIN questions q ON q.id=er.question_id AND q.exam_id=es.exam_id AND q.tenant_id=es.tenant_id
            WHERE es.id=CAST(:source_id AS UUID) AND es.tenant_id=:tenant_id AND es.student_id=:student_id
              AND es.status='published' AND e.tenant_id=es.tenant_id
              AND COALESCE(NULLIF(er.knowledge_tag,''),NULLIF(q.knowledge_tag,''))=:knowledge_tag
              AND COALESCE(er.final_score,er.ai_score)<q.score
              AND q.question_type IN ('single_choice','multi_choice','judge')
              AND nullif(btrim(q.correct_answer), '') IS NOT NULL
            ORDER BY q.question_no LIMIT 5"""), {**p, "source_id": task["source_id"],
                 "knowledge_tag": task["knowledge_tag"]})).mappings().all()
        if not rows:
            raise HTTPException(409, "原试卷没有该薄弱点下可复测的错题")
        draft_id = str(uuid.uuid4())
        snapshot = [{**dict(r), "question_id": str(r["question_id"]),
                     "full_score": float(r["full_score"] or 0),
                     "original_score": float(r["original_score"] or 0)} for r in rows]
        created = (await db.execute(text("""INSERT INTO learning_retest_drafts
            (id,tenant_id,student_id,task_id,original_submission_id,knowledge_tag,questions)
            VALUES (:id,:tenant_id,:student_id,:task_id,:source_id,:knowledge_tag,:questions)
            RETURNING id,task_id,original_submission_id,knowledge_tag,questions,created_at"""),
            {**p, "id": draft_id, "source_id": task["source_id"], "knowledge_tag": task["knowledge_tag"],
             "questions": json.dumps(snapshot, ensure_ascii=False)})).mappings().one()
    return _public_retest_draft({**created, "title": task["title"]})


@router.post("/retests/drafts", status_code=201)
async def create_retest_draft(payload: dict, current_user: dict = Depends(active_student)):
    if not payload.get("task_id"):
        raise HTTPException(400, "复测必须由已完成的学习任务发起")
    try:
        tid = uuid.UUID(str(payload["task_id"]))
    except (ValueError, TypeError, AttributeError) as exc:
        raise HTTPException(422, "任务 ID 格式无效") from exc
    return await retest_draft(tid, current_user)


@router.post("/retests/drafts/{draft_id}/confirm")
async def confirm_retest_draft(draft_id: uuid.UUID, current_user: dict = Depends(active_student)):
    async with AsyncSessionLocal.begin() as db:
        result = await confirm_learning_retest(db, draft_id, current_user)
    snapshots = result.pop("questions")
    result["question_count"] = len(snapshots)
    result["questions"] = [_question_public(q) for q in snapshots]
    return result


@router.get("/retests/{retest_id}")
async def get_retest(retest_id: uuid.UUID, current_user: dict = Depends(active_student)):
    p = {**_user_params(current_user), "id": str(retest_id)}
    async with AsyncSessionLocal() as db:
        row = (await db.execute(text("SELECT * FROM learning_retests WHERE id=:id AND tenant_id=:tenant_id AND student_id=:student_id"), p)).mappings().one_or_none()
    if row is None:
        raise HTTPException(404, "复测记录不存在")
    questions = _json(row["questions"])
    return {"id": str(row["id"]), "task_id": str(row["task_id"]), "status": row["status"],
            "questions": [_question_public(q) for q in questions],
            "result": _json(row["result"]) if row["result"] else None}


@router.post("/retests/{retest_id}/answers")
async def answer_retest(retest_id: uuid.UUID, req: RetestAnswer, current_user: dict = Depends(active_student)):
    from backend.agents.exam.nodes import _normalize_answer

    p = {**_user_params(current_user), "id": str(retest_id)}
    async with AsyncSessionLocal.begin() as db:
        row = (await db.execute(text("SELECT * FROM learning_retests WHERE id=:id AND tenant_id=:tenant_id AND student_id=:student_id FOR UPDATE"), p)).mappings().one_or_none()
        if row is None:
            raise HTTPException(404, "复测记录不存在")
        if row["status"] == "completed":
            return {"id": str(row["id"]), "status": "completed", **_json(row["result"])}
        questions = _json(row["questions"])
        given = {str(a.get("question_id")): str(a.get("answer", "")).strip() for a in req.answers}
        if len(given) != len(req.answers) or set(given) != {str(q["question_id"]) for q in questions}:
            raise HTTPException(400, "answers 必须且只能包含本次复测的全部题目")
        results = []
        score = full = original = original_full = 0.0
        for q in questions:
            answer = given[str(q["question_id"])]
            expected = str(q.get("correct_answer") or "").strip()
            q_type = q.get("question_type", "")
            correct = bool(expected) and _normalize_answer(answer, q_type) == _normalize_answer(expected, q_type)
            points = float(q["full_score"] or 0)
            earned = points if correct else 0
            score += earned
            full += points
            original += float(q.get("original_score") or 0)
            original_full += points
            results.append({"question_id": str(q["question_id"]), "answer": answer, "correct_answer": expected,
                            "correct": correct,
                            "score": earned, "full_score": points,
                            "feedback": "回答正确" if correct else "未命中标准答案"})
        remaining = sorted({q.get("knowledge_tag") for q, answer in zip(questions, results)
                            if not answer["correct"] and q.get("knowledge_tag")})
        result = {"score": score, "full_score": full, "original": {"score": original, "full_score": original_full},
                  "comparison": {"score_delta": score-original,
                                 "percentage_delta": (score/full*100-original/original_full*100) if full and original_full else None},
                  "answers": results, "remaining_weak_points": remaining,
                  "scoring_method": "客观题复用试卷批改的答案标准化规则（忽略大小写、空格及逗号差异，多选题选项顺序无关）；简答题与代码题不进入复测。"}
        await db.execute(text("""UPDATE learning_retests SET status='completed',result=:result,completed_at=NOW()
            WHERE id=:id AND tenant_id=:tenant_id AND student_id=:student_id"""),
            {**p, "result": json.dumps(result, ensure_ascii=False)})
    return {"id": str(retest_id), "status": "completed", **result}
