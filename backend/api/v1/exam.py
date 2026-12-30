"""Keep the existing API prefix while composing role-specific routes."""

from fastapi import APIRouter
from backend.schemas.exam import ConfirmRequest as ConfirmRequest

from backend.api.v1.teacher.reviews import router as teacher_reviews
from backend.api.v1.shared.exam_links import router as shared_exam_links
from backend.api.v1.student.exam import router as student_exam

router = APIRouter()
router.include_router(teacher_reviews)
router.include_router(shared_exam_links)
router.include_router(student_exam)
