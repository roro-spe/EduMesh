from pydantic import BaseModel, Field


class DraftRequest(BaseModel):
    action_type: str = Field(min_length=1, max_length=64)
    payload: dict
    source: dict = Field(default_factory=dict)


class RevisionRequest(BaseModel):
    revision: int = Field(ge=0)


class ConfirmRequest(RevisionRequest):
    # Keep the existing OpenAPI component name for generated clients.
    __module__ = "backend.api.v1.assistant_tasks"
    payload: dict | None = None


class EditRequest(RevisionRequest):
    payload: dict
