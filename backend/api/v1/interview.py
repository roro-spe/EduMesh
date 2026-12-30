"""Compatibility import for the existing API registry."""

from backend.api.v1.student.interview import router as router, _graph as _graph
from backend.schemas.interview import ChatRequest as ChatRequest
