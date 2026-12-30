"""可选 Langfuse 追踪。仅上报路由、事件类型及运行状态。"""

from contextvars import ContextVar

from langchain_core.callbacks import BaseCallbackHandler

from backend.config import get_settings

_active_observation = ContextVar("active_observation", default=None)


def make_tracker():
    settings = get_settings()
    if not (settings.langfuse_public_key and settings.langfuse_secret_key):
        return None
    from langfuse import Langfuse

    return Langfuse(
        public_key=settings.langfuse_public_key,
        secret_key=settings.langfuse_secret_key,
        base_url=settings.langfuse_base_url,
    )


def record_outcome(*, fallback_used: bool):
    observation = _active_observation.get()
    if observation:
        observation.update(metadata={"fallback_used": fallback_used})


class TraceMiddleware:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or not scope["path"].startswith("/api/v1/"):
            return await self.app(scope, receive, send)
        tracker = getattr(scope["app"].state, "langfuse", None)
        if tracker is None:
            return await self.app(scope, receive, send)
        status = 500

        async def tracked_send(message):
            nonlocal status
            if message["type"] == "http.response.start":
                status = message["status"]
            await send(message)

        with tracker.start_as_current_observation(as_type="span", name="eduagent.http") as span:
            token = _active_observation.set(span)
            try:
                await self.app(scope, receive, tracked_send)
            finally:
                _active_observation.reset(token)
                route = getattr(scope.get("route"), "path", "unmatched")
                span.update(
                    name=f"{scope['method']} {route}",
                    output={"http_status": status},
                    level="ERROR" if status >= 500 else "DEFAULT",
                )


class ModelTraceCallback(BaseCallbackHandler):
    """把模型用量关联到当前 HTTP trace，避免采集提示词及生成文本。"""

    run_inline = True

    def __init__(self):
        self.observations = {}

    def on_chat_model_start(self, serialized, messages, *, run_id, **kwargs):
        parent = _active_observation.get()
        if parent:
            metadata = kwargs.get("metadata") or {}
            self.observations[run_id] = parent.start_observation(
                as_type="generation", name="llm.chat",
                model=metadata.get("ls_model_name") or get_settings().deepseek_model_chat,
            )

    def on_llm_end(self, response, *, run_id, **kwargs):
        observation = self.observations.pop(run_id, None)
        if observation is None:
            return
        try:
            usage = next((
                generation.message.usage_metadata
                for batch in response.generations
                for generation in batch
                if getattr(getattr(generation, "message", None), "usage_metadata", None)
            ), None)
            if usage:
                fields = {"input": "input_tokens", "output": "output_tokens", "total": "total_tokens"}
                observation.update(usage_details={
                    field: usage[key] for field, key in fields.items() if key in usage
                })
        finally:
            observation.end()

    def on_llm_error(self, error, *, run_id, **kwargs):
        observation = self.observations.pop(run_id, None)
        if observation:
            try:
                observation.update(level="ERROR", status_message=type(error).__name__)
            finally:
                observation.end()
