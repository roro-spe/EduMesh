from typing import Any, NotRequired
from typing_extensions import TypedDict


class TeachingCopilotState(TypedDict, total=False):
    teacher_id: str
    tenant_id: str
    course_id: NotRequired[str | None]
    query: str
    task_type: str
    include_analytics: NotRequired[bool]
    subject: NotRequired[str]
    cohort_metrics: dict[str, Any]
    pending_reviews: list[dict[str, Any]]
    pending_knowledge: list[dict[str, Any]]
    analytics_summary: NotRequired[str]
    answer: str
    exam_draft: dict[str, Any] | None
    answer_mode: str
    trace: list[dict[str, Any]]
