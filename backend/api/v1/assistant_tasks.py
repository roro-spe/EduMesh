"""Compatibility import for the existing API registry."""

from backend.api.v1.student.assistant_tasks import router as router
from backend.schemas.assistant import ConfirmRequest as ConfirmRequest
