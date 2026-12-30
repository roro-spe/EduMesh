import asyncio
import json
import re
from datetime import datetime, timezone
from uuid import UUID, uuid4

from fastapi import HTTPException
from sqlalchemy import text

from backend.core.exam_pdf import pdf_has_answer_key
from backend.core.teaching_scope import assign_exam
from backend.dependencies import AsyncSessionLocal
from backend.schemas.exam import PaperDraft, PublishPaper
from backend.repositories.papers import row_params, owned_paper


async def editable(db, params: dict, revision: int):
    row = await owned_paper(db, params, lock=True)
    if row["is_active"] or row.get("published_once") or row["revision"] != revision:
        raise HTTPException(409, "试卷已发布或有更新，请重新打开试卷")
    return row


def answer_format_error(kind: str, answer: str) -> str | None:
    if kind == "single_choice" and not re.fullmatch(r"[A-H]", answer.upper()):
        return "的单选答案应为一个字母，例如 A"
    if kind == "multi_choice" and (
        not re.fullmatch(r"[A-H]{2,8}", answer.upper()) or len(set(answer.upper())) != len(answer)
    ):
        return "的多选答案应为不重复的字母，例如 ACD"
    if kind == "judge" and answer not in {"正确", "错误"}:
        return "的判断答案应为「正确」或「错误」"
    return None


def checked_paper(row: dict) -> PaperDraft:
    draft = PaperDraft.model_validate(row["authoring_draft"])
    if not draft.title.strip() or not draft.questions:
        raise HTTPException(422, "请填写试卷名称，至少录入一道题的题干、分值和参考答案")
    for index, question in enumerate(draft.questions, 1):
        answer = question.correct_answer.strip()
        if not question.content.strip() or not answer:
            raise HTTPException(422, f"第 {index} 题的题干和参考答案不能为空")
        if question.score is None:
            raise HTTPException(422, f"请确认第 {index} 题的分值")
        if format_error := answer_format_error(question.question_type, answer):
            raise HTTPException(422, f"第 {index} 题{format_error}")
    return draft


async def _publish_one(
    db, target_exam_id: UUID, row: dict, draft: PaperDraft, contains_answers: bool, *,
    class_id: UUID | None, course_id: str | None, catalog_visible: bool,
    due_date: datetime | None, user: dict,
):
    params = row_params(target_exam_id, user)
    if class_id:
        await assign_exam(db, target_exam_id, class_id, user, course_id=course_id)
    private_draft = {**row["authoring_draft"], "source_contains_answers": contains_answers}
    questions = [
        {**params, "qid": uuid4(), "number": number, **question.model_dump()}
        for number, question in enumerate(draft.questions, 1)
    ]
    await db.execute(text("""
        INSERT INTO questions (id, tenant_id, exam_id, question_no, question_type,
                               content, correct_answer, score, knowledge_tag)
        VALUES (:qid, :tenant, :id, :number, :question_type, :content, :correct_answer, :score, :knowledge_tag)
    """), questions)
    short_answers = [q for q in questions if q["question_type"] == "short_answer"]
    if short_answers:
        await db.execute(text("""
            INSERT INTO scoring_points (question_id, point_desc, point_score)
            VALUES (:qid, :correct_answer, :score)
        """), short_answers)
    await db.execute(text("""
        UPDATE exams SET is_active = TRUE, catalog_visible = :catalog_visible,
                         description = :description, authoring_draft = :draft,
                         due_date = :due_date, revision = revision + 1, updated_at = now()
        WHERE id = :id
    """), {
        **params, "catalog_visible": catalog_visible, "description": draft.description,
        "draft": json.dumps(private_draft, ensure_ascii=False), "due_date": due_date,
    })
    return await owned_paper(db, params)


async def _clone_paper_record(db, source_id: UUID, source_row: dict, user: dict, *, title: str, draft_dict: dict):
    new_id = uuid4()
    payload = await db.scalar(text("SELECT paper_pdf FROM exams WHERE id = :id"), {"id": source_id})
    await db.execute(text("""
        INSERT INTO exams (id, tenant_id, created_by, title, description, is_active, authoring_draft, paper_filename, paper_pdf)
        VALUES (:id, :tenant, :owner, :title, :description, FALSE, :draft, :filename, :pdf)
    """), {
        "id": new_id, "tenant": user["tenant_id"], "owner": user["user_id"],
        "title": title[:256], "description": draft_dict.get("description", ""),
        "draft": json.dumps(draft_dict, ensure_ascii=False),
        "filename": source_row.get("paper_filename"), "pdf": payload,
    })
    return new_id


async def publish(exam_id: UUID, request: PublishPaper, user: dict):
    params = row_params(exam_id, user)
    target_classes = list(dict.fromkeys(request.class_ids)) if request.class_ids else (
        [request.class_id] if request.class_id else []
    )
    due_date = request.due_date
    if due_date is not None:
        if due_date.tzinfo is None:
            due_date = due_date.replace(tzinfo=timezone.utc)
        if due_date <= datetime.now(timezone.utc):
            raise HTTPException(422, "截止时间必须晚于当前时间")
    if not target_classes and request.course_id is not None:
        raise HTTPException(422, "绑定课程时必须选择发布班级")

    async with AsyncSessionLocal.begin() as db:
        row = await editable(db, params, request.revision)
        draft = checked_paper(row)
        payload = await db.scalar(text("SELECT paper_pdf FROM exams WHERE id = :id"), params)
        contains_answers = bool(payload and await asyncio.to_thread(pdf_has_answer_key, payload))
        primary_class = target_classes[0] if target_classes else None
        primary_paper = await _publish_one(
            db, exam_id, row, draft, contains_answers,
            class_id=primary_class, course_id=request.course_id,
            catalog_visible=request.catalog_visible, due_date=due_date, user=user,
        )
        published_exams = [primary_paper]
        for extra_class_id in target_classes[1:]:
            clone_draft = {k: v for k, v in row["authoring_draft"].items() if k != "source_contains_answers"}
            clone_id = await _clone_paper_record(db, exam_id, row, user, title=draft.title.strip(), draft_dict=clone_draft)
            clone_row = {**row, "authoring_draft": clone_draft}
            sibling = await _publish_one(
                db, clone_id, clone_row, draft, contains_answers,
                class_id=extra_class_id, course_id=request.course_id,
                catalog_visible=request.catalog_visible, due_date=due_date, user=user,
            )
            published_exams.append(sibling)
        if len(published_exams) > 1:
            return {**primary_paper, "published_exams": published_exams}
        return primary_paper


async def deactivate(exam_id: UUID, revision: int, user: dict):
    params = row_params(exam_id, user)
    async with AsyncSessionLocal.begin() as db:
        row = await owned_paper(db, params, lock=True)
        if not row["is_active"] or row["revision"] != revision:
            raise HTTPException(409, "试卷已停用或有更新，请刷新后重试")
        await db.execute(text("""
            UPDATE exams SET is_active = FALSE, revision = revision + 1, updated_at = now()
            WHERE id = :id
        """), params)
        return await owned_paper(db, params)


async def duplicate(exam_id: UUID, user: dict):
    params = row_params(exam_id, user)
    async with AsyncSessionLocal.begin() as db:
        row = await owned_paper(db, params)
        draft_dict = {k: v for k, v in (row["authoring_draft"] or {}).items() if k != "source_contains_answers"}
        title = (draft_dict.get("title") or row["title"] or "未命名试卷").strip()
        copy_title = f"{title[:250]}（副本）"
        draft_dict["title"] = copy_title
        new_id = await _clone_paper_record(db, exam_id, row, user, title=copy_title, draft_dict=draft_dict)
        return await owned_paper(db, row_params(new_id, user))
