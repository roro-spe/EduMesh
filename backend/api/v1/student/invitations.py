from uuid import UUID

from fastapi import APIRouter, Depends
from sqlalchemy import text

from backend.dependencies import AsyncSessionLocal
from backend.core.access import active_student
from backend.repositories.classes import invited_class


router = APIRouter()


@router.get("/invitations/{class_id}")
async def invitation(class_id: UUID, student: dict = Depends(active_student)):
    async with AsyncSessionLocal() as db:
        return await invited_class(db, class_id, student)


@router.post("/invitations/{class_id}/join")
async def join_class(class_id: UUID, student: dict = Depends(active_student)):
    async with AsyncSessionLocal.begin() as db:
        classroom = await invited_class(db, class_id, student, lock=True)
        await db.execute(text("""
            INSERT INTO teaching_class_members(class_id, student_id) VALUES (:id, :student)
            ON CONFLICT DO NOTHING
        """), {"id": class_id, "student": student["user_id"]})
    return {**classroom, "joined": True}
