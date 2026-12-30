from typing import Literal
from uuid import UUID
from datetime import datetime

from pydantic import BaseModel, Field


class DraftQuestion(BaseModel):
    question_type: Literal["single_choice", "multi_choice", "judge", "short_answer", "code"] = "short_answer"
    content: str = Field("", max_length=5000)
    correct_answer: str = Field("", max_length=5000)
    score: int | None = Field(5, ge=1, le=100)
    knowledge_tag: str = Field("", max_length=128)
    answer_source: Literal["model"] | None = None


class PaperDraft(BaseModel):
    title: str = Field("", max_length=256)
    description: str = Field("", max_length=3000)
    questions: list[DraftQuestion] = Field(default_factory=list, max_length=50)


class DraftUpdate(PaperDraft):
    revision: int = Field(ge=0)


class PaperRevision(BaseModel):
    revision: int = Field(ge=0)


class PublishPaper(BaseModel):
    revision: int = Field(ge=0)
    catalog_visible: bool = True
    class_id: UUID | None = None
    class_ids: list[UUID] | None = Field(default=None, max_length=20)
    course_id: str | None = Field(default=None, min_length=1, max_length=64)
    due_date: datetime | None = None


class AnswerDraftRequest(BaseModel):
    questions: list[DraftQuestion] = Field(min_length=1, max_length=12)


class ReturnSubmissionRequest(BaseModel):
    submitted_at: datetime | None


class ScoreModification(BaseModel):
    question_id: str
    new_score: float | None = Field(default=None, ge=0, allow_inf_nan=False)
    comment: str | None = Field(default=None, max_length=4000)


class ConfirmRequest(BaseModel):
    # FastAPI uses the qualified name to distinguish the two ConfirmRequest schemas.
    __module__ = "backend.api.v1.exam"
    action:        str
    modifications: list[ScoreModification] = Field(default_factory=list)
