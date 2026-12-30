"""Keep the existing API prefix while composing role-specific routes."""

from fastapi import APIRouter

from backend.api.v1.teacher.teaching import router as teacher_teaching
from backend.api.v1.teacher.courses import router as teacher_courses
from backend.api.v1.student.invitations import router as student_invitations

router = APIRouter()
router.include_router(teacher_teaching)
router.include_router(teacher_courses)
router.include_router(student_invitations)
