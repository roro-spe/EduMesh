# backend/core/llm_factory.py
# LLM Factory：统一封装大模型调用，按 Agent 类型路由。
# 规矩：所有 Agent 必须通过此模块获取模型，禁止直接调用 init_chat_model。

from contextlib import aclosing
from typing import Type, Any
from pydantic import BaseModel, PrivateAttr
import httpx                                          # HTTP 客户端库（用来自定义网络行为）
from langchain_core.language_models import BaseChatModel  # 聊天模型的基类（类型注解用）
from langchain_core.runnables import Runnable, RunnableLambda
from langchain_openai import ChatOpenAI
from openai import APIError, APIStatusError

from backend.core.chat_selection import (
    ChatModelId, ChatModelSelection, ChatModelUnavailable, _chat_model_selection,
    _cloud_fallback_reason, chat_allows_web_search, select_chat_model,
)

from backend.config import get_settings               # 读配置（API Key、base_url 等）
from backend.core.telemetry import ModelTraceCallback
from backend.core.logger import get_logger, configure_logging            # 结构化日志
configure_logging()
logger = get_logger(__name__)                         # 本模块的日志器，name 用当前模块名

# ── 自定义 httpx 客户端：绕过系统代理 ───────────────────────────
# 背景：Windows 系统代理或 HTTPS_PROXY 环境变量会被 httpx 默认探测到，
#       导致 DeepSeek 请求经代理后 TLS 握手失败。DeepSeek 国内可直连，无需代理。
# trust_env=False 表示：完全忽略系统代理和相关环境变量。
_HTTP_ASYNC_CLIENT = httpx.AsyncClient(               # 异步客户端（给 ainvoke/astream 用）
    trust_env=False,
    timeout=httpx.Timeout(120.0, connect=15.0),       # 总超时 120 秒，建立连接超时 15 秒
)
_HTTP_SYNC_CLIENT = httpx.Client(                     # 同步客户端（给 invoke 用）
    trust_env=False,
    timeout=httpx.Timeout(120.0, connect=15.0),
)

def _ollama_url() -> str:
    return get_settings().ollama_base_url.rstrip("/") + "/v1"


def _ollama_model() -> str:
    return get_settings().ollama_model


def _local_model_kwargs(temperature: float) -> dict:
    return {
        "model": _ollama_model(),
        "base_url": _ollama_url(),
        "api_key": "ollama",
        "temperature": temperature,
        "reasoning_effort": "none",
        "max_retries": 0,
        "http_async_client": _HTTP_ASYNC_CLIENT,
        "http_client": _HTTP_SYNC_CLIENT,
    }


def _local_model(temperature: float) -> ChatOpenAI:
    return ChatOpenAI(**_local_model_kwargs(temperature))


_CLOUD_UNCONFIGURED = "DeepSeek Chat 尚未配置。"
_LOCAL_UNAVAILABLE = "本地 Qwen 不可用，请检查本地模型服务。"
_PROVIDER_ERRORS = (APIError, httpx.TransportError, TimeoutError)


def _cloud_configured(settings) -> bool:
    return all(field.strip() for field in (
        settings.deepseek_api_key, settings.deepseek_base_url, settings.deepseek_model_chat,
    ))


async def chat_model_catalog() -> dict:
    cloud_ready = _cloud_configured(get_settings())
    local_ready = False
    try:
        response = await _HTTP_ASYNC_CLIENT.get(
            _ollama_url().removesuffix("/v1") + "/api/tags", timeout=1.0,
        )
        response.raise_for_status()
        local_ready = any(
            _ollama_model() in (item.get("name"), item.get("model"))
            for item in response.json().get("models", [])
            if isinstance(item, dict)
        )
    except (httpx.HTTPError, ValueError, AttributeError, TypeError):
        pass
    return {
        "default_model_id": "auto",
        "models": [
            {
                "id": "auto", "name": "自动选择", "available": cloud_ready or local_ready,
                "capabilities": ["streaming", "web_search"],
                "reason": None if cloud_ready or local_ready else "当前没有可用的回答模型。",
            },
            {
                "id": "deepseek-chat", "name": "DeepSeek Chat", "available": cloud_ready,
                "capabilities": ["streaming", "web_search"],
                "reason": None if cloud_ready else _CLOUD_UNCONFIGURED,
            },
            {
                "id": "local-qwen", "name": "本地 Qwen", "available": local_ready,
                "capabilities": ["streaming"],
                "reason": None if local_ready else _LOCAL_UNAVAILABLE,
            },
        ],
    }




class _SelectedChatModel(ChatOpenAI):
    """Keep LangChain chat events while choosing the backup before visible output."""

    _selection: ChatModelSelection = PrivateAttr()
    _provider: str = PrivateAttr()
    _purpose: str = PrivateAttr()

    def _backup(self, error: Exception) -> ChatOpenAI:
        selection = self._selection
        reason = _cloud_fallback_reason(error)
        if (
            self._provider == "deepseek-chat" and selection.requested == "auto"
            and not selection.answer_started and self._purpose != "summarize" and reason
        ):
            selection.use_local(reason)
            return _local_model(self.temperature)
        raise self._unavailable(self._provider) from None

    @staticmethod
    def _unavailable(provider: str) -> ChatModelUnavailable:
        message = _LOCAL_UNAVAILABLE if provider == "local-qwen" else "DeepSeek Chat 暂不可用，请稍后重试。"
        return ChatModelUnavailable(message)

    def _record(self, provider: str) -> None:
        if self._purpose == "answer":
            self._selection.actual = provider
            self._selection.answer_started = True

    async def _agenerate(self, *args, **kwargs):
        provider = self._provider
        try:
            result = await super()._agenerate(*args, **kwargs)
        except _PROVIDER_ERRORS as error:
            backup = self._backup(error)
            provider = "local-qwen"
            try:
                result = await backup._agenerate(*args, **kwargs)
            except _PROVIDER_ERRORS:
                raise self._unavailable(provider) from None
        self._record(provider)
        return result

    async def _astream(self, *args, **kwargs):
        provider = self._provider
        started = False
        pending = []
        try:
            async with aclosing(super()._astream(*args, **kwargs)) as chunks:
                async for chunk in chunks:
                    if not started:
                        if not chunk.message.content:
                            pending.append(chunk)
                            continue
                        self._record(provider)
                        started = True
                        for empty_chunk in pending:
                            yield empty_chunk
                        pending.clear()
                    yield chunk
            for empty_chunk in pending:
                yield empty_chunk
            return
        except _PROVIDER_ERRORS as error:
            if started:
                raise self._unavailable(provider) from None
            backup = self._backup(error)

        try:
            async with aclosing(backup._astream(*args, **kwargs)) as chunks:
                async for chunk in chunks:
                    if chunk.message.content:
                        self._record("local-qwen")
                    yield chunk
        except _PROVIDER_ERRORS:
            raise self._unavailable("local-qwen") from None


def _use_local(error: APIStatusError) -> None:
    if error.status_code != 402:
        raise error
    logger.warning("llm_factory.cloud_payment_required", fallback_model=_ollama_model())


class _CloudChatWithLocalBackup(ChatOpenAI):
    """Keep LangChain's chat callbacks and select the backup before any streamed chunk."""

    def _generate(self, *args, **kwargs):
        try:
            return super()._generate(*args, **kwargs)
        except APIStatusError as error:
            _use_local(error)
        return _local_model(self.temperature)._generate(*args, **kwargs)

    async def _agenerate(self, *args, **kwargs):
        try:
            return await super()._agenerate(*args, **kwargs)
        except APIStatusError as error:
            _use_local(error)
        return await _local_model(self.temperature)._agenerate(*args, **kwargs)

    def _stream(self, *args, **kwargs):
        started = False
        try:
            for chunk in super()._stream(*args, **kwargs):
                started = True
                yield chunk
            return
        except APIStatusError as error:
            if started:
                raise
            _use_local(error)
        yield from _local_model(self.temperature)._stream(*args, **kwargs)

    async def _astream(self, *args, **kwargs):
        started = False
        try:
            async for chunk in super()._astream(*args, **kwargs):
                started = True
                yield chunk
            return
        except APIStatusError as error:
            if started:
                raise
            _use_local(error)
        async for chunk in _local_model(self.temperature)._astream(*args, **kwargs):
            yield chunk

# ── Agent 类型 → 模型标识符 的路由表 ────────────────────────────
# 想给某类业务换模型，只改这里一行即可。
_AGENT_MODEL_ROUTING: dict[str, str] = {
    "qa":               "deepseek-chat",   # 智能问答
    "exam_subjective":  "deepseek-chat",   # 试卷-简答题批改
    "exam_code":        "deepseek-chat",   # 试卷-代码题批改（coder 已并入 chat）
    "resume":           "deepseek-chat",   # 简历审查
    "interview":        "deepseek-chat",   # 模拟面试
    "intent":           "deepseek-chat",   # 意图识别
    "summarize":        "deepseek-chat",   # 对话摘要压缩
}

class LLMFactory:
    """大模型工厂（统一获取模型的唯一入口）。
    用 @classmethod 定义方法，意味着不用创建对象、直接用 LLMFactory.get_llm(...) 调用。

    用法：
        llm = LLMFactory.get_llm("qa")                              # 普通模型
        structured = LLMFactory.get_structured_llm("resume", 某Schema)  # 结构化输出模型
        response = await llm.ainvoke(messages)
    """

    _instances: dict[str, BaseChatModel] = {}   # 类变量：模型实例缓存（缓存键 → 模型），全类共享

    @classmethod
    def _get_settings(cls):
        """内部小工具：取配置对象。"""
        return get_settings()

    @classmethod
    def _build_model_kwargs(cls) -> dict[str, Any]:
        """内部方法：组装 init_chat_model 需要的所有参数（DeepSeek 走 OpenAI 兼容接口）。"""
        settings = cls._get_settings()             # 取配置
        model_id = settings.deepseek_model_chat        # 把模型标识符转成 API 实际的 model 名

        return {
            "callbacks": [ModelTraceCallback()] if settings.langfuse_public_key and settings.langfuse_secret_key else None,
            "model": model_id,                     # 模型名，如 "deepseek-chat"
            "temperature": 0,                      # 默认 0：评分/批改要稳定输出
            "api_key": settings.deepseek_api_key,  # 来自 .env.local
            "base_url": settings.deepseek_base_url,# DeepSeek 接口地址
            "max_retries": 0,                      # 模型层不重试；重试统一由 retry.py管
            "http_async_client": _HTTP_ASYNC_CLIENT,  # 用上面绕过代理的异步客户端
            "http_client": _HTTP_SYNC_CLIENT,         # 同步客户端
        }

    @classmethod
    def get_llm(
        cls,
        agent_type: str,             # Agent 类型，必须在路由表里
        temperature: float = 0,      # 温度：对话类可传 0.3~0.7，评分类保持 0
        streaming: bool = False,     # 是否流式输出（问答/面试对话用）
    ) -> BaseChatModel:
        """按 Agent 类型获取模型实例（带缓存）。
        相同 (模型, 温度, 是否流式) 的组合只会创建一次，之后复用。"""
        if agent_type not in _AGENT_MODEL_ROUTING:        # 校验：不认识的类型直接报错（早暴露问题）
            raise ValueError(
                f"未知 agent_type: '{agent_type}'，"
                f"可用类型：{list(_AGENT_MODEL_ROUTING.keys())}"
            )

        selection = _chat_model_selection.get()
        if selection is not None and agent_type in {"qa", "intent", "summarize"}:
            if selection.active == "deepseek-chat" and not _cloud_configured(cls._get_settings()):
                if selection.requested != "auto":
                    raise ChatModelUnavailable(_CLOUD_UNCONFIGURED)
                selection.use_local("DeepSeek Chat 尚未配置，已转用本地 Qwen。")

            if selection.active == "local-qwen":
                kwargs = _local_model_kwargs(temperature)
            else:
                kwargs = {**cls._build_model_kwargs(), "temperature": temperature}

            llm = _SelectedChatModel(**kwargs, streaming=streaming)
            llm._selection = selection
            llm._provider = selection.active
            llm._purpose = "answer" if agent_type == "qa" and streaming else agent_type
            return llm

        model_key = _AGENT_MODEL_ROUTING[agent_type]      # 查路由表，拿到模型标识符

        # 用「模型_温度_是否流式」拼一个缓存键：不同组合各缓存一份
        cache_key = f"{model_key}_{temperature}_{streaming}"
        if cache_key not in cls._instances:               # 缓存里没有才新建
            kwargs = cls._build_model_kwargs()   # 组装基础参数
            kwargs["temperature"] = temperature           # 覆盖温度
            kwargs["streaming"] = streaming               # 设置是否流式

            llm = _CloudChatWithLocalBackup(**kwargs)
            cls._instances[cache_key] = llm               # 存进缓存

            logger.info(                                  # 记一条结构化日志，便于观察
                "llm_factory.model_initialized",
                agent_type=agent_type, model_key=model_key,
                temperature=temperature, streaming=streaming,
            )

        return cls._instances[cache_key]                  # 返回缓存中的实例

    @classmethod
    def get_structured_llm(
        cls,
        agent_type: str,
        output_schema: Type[BaseModel],   # 期望的输出结构（一个 Pydantic 模型类）
        temperature: float = 0,
    ) -> Runnable:
        """获取「绑定了结构化输出 Schema」的模型。
        调用它的 ainvoke 后，直接返回一个 output_schema 类型的对象（不是文本）。"""
        if agent_type not in _AGENT_MODEL_ROUTING:
            raise ValueError(f"未知 agent_type: '{agent_type}'")
        cloud = ChatOpenAI(**{**cls._build_model_kwargs(), "temperature": temperature})
        primary = cloud.with_structured_output(output_schema, method="function_calling")
        backup = _local_model(temperature).with_structured_output(output_schema, method="json_schema")

        def invoke(messages, config):
            try:
                return primary.invoke(messages, config)
            except APIStatusError as error:
                _use_local(error)
            return backup.invoke(messages, config)

        async def ainvoke(messages, config):
            try:
                return await primary.ainvoke(messages, config)
            except APIStatusError as error:
                _use_local(error)
            return await backup.ainvoke(messages, config)

        return RunnableLambda(invoke, afunc=ainvoke)

    @classmethod
    def get_configurable_llm(cls, temperature: float = 0) -> BaseChatModel:
        """获取「运行时可动态切换模型」的实例（少数需要在运行时决定用哪个模型的场景用）。"""
        return cls.get_llm("qa", temperature=temperature)

    @classmethod
    def clear_cache(cls) -> None:
        """清空模型实例缓存（测试时用）。"""
        cls._instances.clear()
        logger.info("llm_factory.cache_cleared")


# ── 模块级便捷函数（Agent 代码里的推荐写法）────────────────────────
# 比写 LLMFactory.get_llm(...) 更简洁，直接 from llm_factory import get_llm 即可。

def get_llm(agent_type: str, temperature: float = 0, streaming: bool = False) -> BaseChatModel:
    """LLMFactory.get_llm 的便捷入口。"""
    return LLMFactory.get_llm(agent_type, temperature=temperature, streaming=streaming)


def get_structured_llm(agent_type: str, output_schema: Type[BaseModel]) -> Runnable:
    """LLMFactory.get_structured_llm 的便捷入口。"""
    return LLMFactory.get_structured_llm(agent_type, output_schema)


if __name__ == '__main__':
    # from pydantic import BaseModel, Field
    # # 先配置日志
    #
    # # ① 按类型拿到模型实例
    # llm = LLMFactory.get_llm("qa")
    # print("① 是 BaseChatModel:", isinstance(llm, BaseChatModel), "|", type(llm).__name__)
    #
    # # ② 相同参数有缓存，返回同一实例
    # print("② 缓存命中(同一实例):", LLMFactory.get_llm("qa") is llm)
    # #
    # # ③ 未知 agent_type 会报错
    # try:
    #     LLMFactory.get_llm("not_exist")
    # except ValueError as e:
    #     print("③ 未知类型报错:", str(e)[:38], "...")
    #
    #
    # # ④ 结构化输出：绑定 Pydantic，返回 Runnable
    # class Demo(BaseModel):
    #     name: str = Field(description="姓名")
    #
    #
    # print("④ 结构化模型是 Runnable:", isinstance(LLMFactory.get_structured_llm("resume", Demo), Runnable))
    #
    # # ⑤ 清空缓存
    # LLMFactory.clear_cache()
    # print("⑤ clear_cache 后缓存为空:", len(LLMFactory._instances) == 0)

    from langchain_core.messages import HumanMessage
    import asyncio
    async def main():
        llm = get_llm("qa")  # 通过工厂拿模型
        resp = await llm.ainvoke([HumanMessage(content="用一句话介绍 Python")])
        print("DeepSeek 回复:", resp.text)  # .text 取文本（回顾 2.3）

    asyncio.run(main())
