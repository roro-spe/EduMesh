from uuid import UUID

from pydantic import BaseModel, Field

from backend.core.llm_factory import ChatModelId
from backend.core.chat_receipts import CourseId


class UnifiedChatRequest(BaseModel):
    session_id: str = Field(..., min_length=1, max_length=128, description="会话 ID")
    message:    str = Field(..., min_length=1, max_length=2000, description="用户输入")  # 非空、限长
    request_id: UUID | None = None
    course_id: CourseId | None = Field(None, description="课程 ID（可选），限定检索范围")
    model_id: ChatModelId = "auto"
    enable_web_search: bool = False
