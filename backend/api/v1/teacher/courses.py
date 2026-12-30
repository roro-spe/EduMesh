import asyncio
from uuid import uuid4

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from sqlalchemy import text

from backend.core.access import active_teacher
from backend.dependencies import AsyncSessionLocal
from backend.repositories.courses import list_owned, owned_course, owner
from backend.schemas.courses import CourseChange, CourseDraft, PublishCourse, UpdateCourse
from backend.services.course_import import MAX_FILE, parse_handout


router = APIRouter(prefix="/courses")


@router.get("")
async def list_courses(teacher: dict = Depends(active_teacher)):
    async with AsyncSessionLocal() as db:
        return {"items": await list_owned(db, teacher)}


@router.post("/import")
async def import_handout(file: UploadFile = File(...), teacher: dict = Depends(active_teacher)):
    payload = await file.read(MAX_FILE + 1)
    chapters = await asyncio.to_thread(parse_handout, file.filename or "", payload)
    return {"chapters": chapters}


@router.post("", status_code=201)
async def create_course(draft: CourseDraft, teacher: dict = Depends(active_teacher)):
    params = owner(teacher, f"tc-{uuid4().hex}")
    async with AsyncSessionLocal.begin() as db:
        await db.execute(text("""
            INSERT INTO teaching_courses(id, tenant_id, teacher_id, draft)
            VALUES (:id, :tenant, :teacher, :draft)
        """), {**params, "draft": draft.model_dump_json()})
        return await owned_course(db, params)


@router.get("/{course_id}")
async def get_course(course_id: str, teacher: dict = Depends(active_teacher)):
    async with AsyncSessionLocal() as db:
        return await owned_course(db, owner(teacher, course_id))


@router.put("/{course_id}")
async def save_course(course_id: str, req: UpdateCourse, teacher: dict = Depends(active_teacher)):
    params = owner(teacher, course_id)
    async with AsyncSessionLocal.begin() as db:
        await owned_course(db, params, revision=req.revision)
        await db.execute(text("""
            UPDATE teaching_courses SET draft = :draft, revision = revision + 1, updated_at = now()
            WHERE id = :id
        """), {**params, "draft": req.draft.model_dump_json()})
        return await owned_course(db, params)


@router.post("/{course_id}/publish")
async def publish_course(course_id: str, req: PublishCourse, teacher: dict = Depends(active_teacher)):
    params = owner(teacher, course_id)
    async with AsyncSessionLocal.begin() as db:
        course = await owned_course(db, params, revision=req.revision)
        chapters = course["draft"]["chapters"]
        if not chapters or any(not c["title"].strip() or not c["content"].strip() for c in chapters):
            raise HTTPException(422, "请至少添加一章，并填写每章的标题和内容")
        ids = set(req.class_ids)
        allowed = (await db.execute(text("""
            SELECT id FROM teaching_classes WHERE tenant_id = :tenant AND teacher_id = :teacher
              AND id = ANY(CAST(:ids AS UUID[])) ORDER BY id FOR SHARE
        """), {**params, "ids": list(ids)})).scalars().all()
        if set(allowed) != ids:
            raise HTTPException(404, "所选班级不存在或不属于当前教师")
        await db.execute(text("DELETE FROM teaching_course_classes WHERE course_id = :id"), params)
        await db.execute(text("""
            INSERT INTO teaching_course_classes(course_id, class_id) VALUES (:id, :class_id)
        """), [{"id": course_id, "class_id": item} for item in allowed])
        await db.execute(text("""
            INSERT INTO teaching_class_courses(class_id, course_id, is_managed)
            VALUES (:class_id, :id, TRUE)
            ON CONFLICT DO NOTHING
        """), [{"id": course_id, "class_id": item} for item in allowed])
        await db.execute(text("""
            UPDATE teaching_courses SET published = draft, revision = revision + 1,
                published_at = now(), updated_at = now() WHERE id = :id
        """), params)
        return await owned_course(db, params)


@router.post("/{course_id}/withdraw")
async def withdraw_course(course_id: str, req: CourseChange, teacher: dict = Depends(active_teacher)):
    params = owner(teacher, course_id)
    async with AsyncSessionLocal.begin() as db:
        row = await owned_course(db, params, revision=req.revision)
        if not row["is_published"]:
            raise HTTPException(409, "课程当前未发布")
        await db.execute(text("""
            UPDATE teaching_courses SET published = NULL, revision = revision + 1, updated_at = now()
            WHERE id = :id
        """), params)
        return await owned_course(db, params)
