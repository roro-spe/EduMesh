import uuid
from datetime import date, datetime
from typing import Annotated

from pydantic import BaseModel, Field, StringConstraints

NonEmptyTitle = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]


class ProgressRequest(BaseModel):
    course_id: str = Field(min_length=1, max_length=64)
    chapter_id: str = Field(min_length=1, max_length=128)
    status: str = Field(pattern="^(not_started|in_progress|completed)$")


class PlanRequest(BaseModel):
    title: NonEmptyTitle
    starts_on: date | None = None
    ends_on: date | None = None
    source: str = Field(default="manual", max_length=64)
    tasks: list[dict] = Field(default_factory=list, max_length=50)


class TaskCreate(BaseModel):
    title: NonEmptyTitle
    course_id: str | None = Field(default=None, max_length=64)
    chapter_id: str | None = Field(default=None, max_length=128)
    source_type: str = Field(default="manual", pattern="^(manual|plan|exam|interview)$")
    source_id: str | None = Field(default=None, max_length=128)
    knowledge_tag: str | None = Field(default=None, max_length=128)
    due_at: datetime | None = None
    position: int | None = Field(default=None, ge=0, le=10000)
    plan_id: uuid.UUID | None = None


class TaskUpdate(BaseModel):
    title: NonEmptyTitle | None = None
    status: str | None = Field(default=None, pattern="^(pending|in_progress|completed|cancelled)$")
    due_at: datetime | None = None
    position: int | None = Field(default=None, ge=0, le=10000)


class RetestAnswer(BaseModel):
    answers: list[dict] = Field(min_length=1, max_length=5)
