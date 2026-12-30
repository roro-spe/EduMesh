import uuid
from typing import Annotated

from pydantic import BaseModel, Field, StringConstraints


class StartSessionRequest(BaseModel):
    target_position: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=128)]
    resume_review_id: uuid.UUID | None = None
    resume_version_id: uuid.UUID | None = None


class ChatRequest(BaseModel):
    # Preserve the OpenAPI component name, distinct from the course QA ChatRequest.
    __module__ = "backend.api.v1.interview"
    message: str = Field(min_length=1)
