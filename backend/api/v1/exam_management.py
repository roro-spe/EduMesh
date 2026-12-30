"""Keep the existing API prefix while composing role-specific routes."""

from fastapi import APIRouter

from backend.api.v1.teacher.papers import router as teacher_papers
from backend.api.v1.shared.papers import router as shared_papers

router = APIRouter()
router.include_router(teacher_papers)
router.include_router(shared_papers)
