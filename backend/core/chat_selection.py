"""Request-local chat model state and automatic fallback decisions."""

from contextlib import contextmanager
from contextvars import ContextVar
from typing import Literal

import httpx
from openai import APIConnectionError, APIStatusError, APITimeoutError

from backend.core.logger import get_logger


logger = get_logger(__name__)


ChatModelId = Literal["auto", "deepseek-chat", "local-qwen"]


class ChatModelUnavailable(Exception):
    def event(self) -> dict:
        return {"type": "error", "code": "MODEL_UNAVAILABLE", "message": str(self)}


class ChatModelSelection:
    def __init__(self, requested: ChatModelId):
        self.requested = requested
        self.active = "local-qwen" if requested == "local-qwen" else "deepseek-chat"
        self.actual = None
        self.answer_started = False
        self.fallback_reason = None

    def metadata(self) -> dict:
        fallback = self.fallback_reason if self.actual == "local-qwen" else None
        return {
            "requested_model_id": self.requested,
            "actual_model_id": self.actual,
            "model_fallback_used": fallback is not None,
            "model_fallback_reason": fallback,
        }

    def use_local(self, reason: str) -> None:
        self.active = "local-qwen"
        self.fallback_reason = reason
        logger.info("chat.model_fallback", requested_model_id=self.requested, reason=reason)


_chat_model_selection: ContextVar[ChatModelSelection | None] = ContextVar(
    "chat_model_selection", default=None,
)


@contextmanager
def select_chat_model(requested: ChatModelId):
    selection = ChatModelSelection(requested)
    token = _chat_model_selection.set(selection)
    try:
        yield selection
    finally:
        _chat_model_selection.reset(token)


def chat_allows_web_search() -> bool:
    selection = _chat_model_selection.get()
    return selection is None or selection.requested != "local-qwen"


def _cloud_fallback_reason(error: Exception) -> str | None:
    if isinstance(error, (APITimeoutError, httpx.TimeoutException, TimeoutError)):
        return "DeepSeek Chat 响应超时，已转用本地 Qwen。"
    if isinstance(error, (APIConnectionError, httpx.TransportError)):
        return "无法连接 DeepSeek Chat，已转用本地 Qwen。"
    if isinstance(error, APIStatusError):
        if error.status_code == 402:
            return "DeepSeek Chat 余额不足，已转用本地 Qwen。"
        if error.status_code in {401, 403, 404, 408, 429} or error.status_code >= 500:
            return "DeepSeek Chat 暂不可用，已转用本地 Qwen。"
    return None
