"""Check chat model selection with isolated PostgreSQL and mocked providers."""

import asyncio
import json
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

import httpx
from fastapi import FastAPI
from langchain_core.messages import HumanMessage
from sqlalchemy import text

from tests.regression.verify_stage1 import CLUSTER, block_http, isolated_environment, sse_events


class InterruptedAnswer(httpx.AsyncByteStream):
    def __init__(self, content):
        self.content = content

    async def __aiter__(self):
        yield chunk(self.content)
        await asyncio.sleep(0.01)
        raise httpx.ReadError("synthetic-private-error")


def chunk(content):
    item = {
        "id": "test", "created": 1, "object": "chat.completion.chunk", "model": "test",
        "choices": [{"index": 0, "delta": {"content": content, "role": "assistant"}}],
    }
    return b"data: " + json.dumps(item).encode() + b"\n\n"


async def run():
    isolated_environment()
    from backend.agents.qa import graph
    from backend.api.v1 import qa, unified_chat
    from backend.core import llm_factory as factory
    from backend.dependencies import AsyncSessionLocal, engine, get_current_user

    calls = []
    cloud_failure = None
    qwen_installed = True
    user = {"user_id": str(uuid4()), "tenant_id": f"chat-models-{uuid4().hex}", "role": "student"}
    settings = factory.get_settings()
    original_key = settings.deepseek_api_key
    settings.deepseek_api_key = "synthetic-key"

    async def provider(request):
        local = request.url.port == 11434
        if request.url.path == "/api/tags":
            assert local and request.method == "GET"
            calls.append(("tags", True))
            return httpx.Response(200, json={"models": [{"name": factory._OLLAMA_MODEL}] if qwen_installed else []})
        assert request.method == "POST" and request.url.path == "/v1/chat/completions"
        assert local or request.url.port == 1
        payload = json.loads(request.content)
        is_routing = "response_format" in payload
        purpose = "route" if is_routing else "answer"
        calls.append((purpose, local))
        if not local and cloud_failure == "payment":
            return httpx.Response(402, json={"error": {"message": "synthetic-private-error"}})
        if not local and cloud_failure == "timeout":
            raise httpx.ReadTimeout("synthetic-private-error")
        if not local and cloud_failure == "connection":
            raise httpx.ConnectError("synthetic-private-error")
        if not local and cloud_failure == "after-token":
            return httpx.Response(200, stream=InterruptedAnswer("部分回答"))
        content = '{"label":"qa","reason":"测试"}' if is_routing else ("本地回答" if local else "云端回答")
        if payload["stream"]:
            return httpx.Response(200, content=chunk(content) + b"data: [DONE]\n\n")
        return httpx.Response(200, json={
            "id": "test", "model": "test", "created": 1, "object": "chat.completion",
            "choices": [{"index": 0, "message": {"role": "assistant", "content": content}, "finish_reason": "stop"}],
        })

    async def retrieve(state):
        return {"confidence": 0.0, "is_high_confidence": False, "retrieval_unavailable": True}

    async def no_search(state):
        raise AssertionError("Local Qwen must never reach web search")

    def require_meta(events, requested, actual, fallback=False):
        assert events[-1]["type"] == "done", events
        meta = next(item for item in events if item["type"] == "meta")
        assert meta["requested_model_id"] == requested, meta
        assert meta["actual_model_id"] == actual, meta
        assert meta["model_fallback_used"] is fallback, meta
        assert bool(meta["model_fallback_reason"]) is fallback, meta
        return meta

    app = FastAPI()
    app.include_router(qa.router, prefix="/api/v1/qa")
    app.include_router(unified_chat.router, prefix="/api/v1/chat")
    try:
        async with AsyncSessionLocal.begin() as db:
            location = Path(await db.scalar(text("SHOW data_directory"))).resolve()
            assert location == CLUSTER.resolve(), "PostgreSQL is not the dedicated regression cluster"
            await db.execute(text("""
                INSERT INTO users(id, tenant_id, username, email, password_hash, role)
                VALUES (:user_id, :tenant_id, CAST(CAST(:user_id AS UUID) AS TEXT),
                        CAST(CAST(:user_id AS UUID) AS TEXT) || '@example.test', 'synthetic', :role)
            """), user)

        async with (
            httpx.AsyncClient(transport=httpx.MockTransport(provider)) as provider_client,
            httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://local.test") as api,
        ):
            async def send(scene, **payload):
                path = "/api/v1/qa/chat/stream" if scene == "qa" else "/api/v1/chat/stream"
                return sse_events(await api.post(path, json={
                    "session_id": uuid4().hex, "message": "LoRA 是什么？", **payload,
                }))

            with (
                patch.object(factory, "_HTTP_ASYNC_CLIENT", provider_client),
                patch.object(httpx.HTTPTransport, "handle_request", block_http),
                patch.object(httpx.AsyncHTTPTransport, "handle_async_request", block_http),
                patch.object(graph, "retrieve_node", retrieve),
                patch.object(graph, "web_search_node", no_search),
            ):
                url = "/api/v1/chat/models"
                assert (await api.get(url, params={"scene": "qa"})).status_code in (401, 403)
                app.dependency_overrides[get_current_user] = lambda: user
                for scene in ("qa", "assistant"):
                    listing = (await api.get(url, params={"scene": scene})).json()
                    assert listing["default_model_id"] == "auto"
                    assert [(m["id"], m["available"]) for m in listing["models"]] == [
                        ("auto", True), ("deepseek-chat", True), ("local-qwen", True),
                    ]
                assert calls == [("tags", True)] * 2, calls
                assert (await api.get(url, params={"scene": "unknown"})).status_code == 422
                assert (await api.post("/api/v1/chat/stream", json={
                    "session_id": "test", "message": "test", "model_id": "unknown",
                })).status_code == 422

                for scene in ("qa", "assistant"):
                    calls.clear()
                    session = uuid4().hex
                    request = str(uuid4())
                    payload = {
                        "session_id": session, "request_id": request, "model_id": "local-qwen",
                        "enable_web_search": True, "message": "LoRA 是什么，可以联网搜索",
                    }
                    events = await send(scene, **payload)
                    meta = require_meta(events, "local-qwen", "local-qwen")
                    assert calls and all(local for _, local in calls), calls
                    assert ("route", True) in calls if scene == "assistant" else ("route", True) not in calls
                    original_calls = calls.copy()
                    require_meta(await send(scene, **payload), "local-qwen", "local-qwen")
                    assert calls == original_calls, calls
                    if scene == "qa":
                        history = await api.get(f"/api/v1/qa/sessions/{session}/history")
                    else:
                        history = await api.get("/api/v1/chat/history", params={"session_id": session})
                    assert history.json()["messages"][-1]["meta"]["actual_model_id"] == meta["actual_model_id"]

                cloud, local = await asyncio.gather(
                    send("qa", model_id="deepseek-chat"), send("qa", model_id="local-qwen"),
                )
                require_meta(cloud, "deepseek-chat", "deepseek-chat")
                require_meta(local, "local-qwen", "local-qwen")

                for failure in ("payment", "timeout", "connection"):
                    cloud_failure = failure
                    calls.clear()
                    require_meta(await send("qa"), "auto", "local-qwen", fallback=True)
                    assert calls == [("answer", False), ("answer", True)], calls
                cloud_failure = "payment"
                calls.clear()
                require_meta(await send("assistant"), "auto", "local-qwen", fallback=True)
                assert calls == [("route", False), ("route", True), ("answer", True)], calls
                calls.clear()
                failed = await send("qa", model_id="deepseek-chat")
                assert failed[-1]["code"] == "MODEL_UNAVAILABLE", failed
                assert calls == [("answer", False)], calls
                assert "synthetic-private-error" not in str(failed)

                cloud_failure = "after-token"
                calls.clear()
                partial = await send("qa")
                assert partial[-1]["code"] == "MODEL_UNAVAILABLE", partial
                assert any(item["type"] == "token" for item in partial), partial
                assert calls == [("answer", False)], calls

                settings.deepseek_api_key = ""
                calls.clear()
                require_meta(await send("qa"), "auto", "local-qwen", fallback=True)
                assert calls == [("answer", True)], calls
                calls.clear()
                require_meta(await send("assistant", message="你好"), "auto", None)
                assert not calls
                qwen_installed = False
                directory = (await api.get(url, params={"scene": "qa"})).json()
                assert not any(item["available"] for item in directory["models"]), directory
                assert all(item["reason"] for item in directory["models"]), directory

                with factory.select_chat_model("local-qwen") as selection:
                    await factory.get_llm("summarize").ainvoke([HumanMessage(content="测试摘要")])
                    assert selection.metadata()["actual_model_id"] is None
                assert factory._chat_model_selection.get() is None
    finally:
        settings.deepseek_api_key = original_key
        await engine.dispose()
    print("Chat model checks passed: directory, strict choices, local isolation, fallback, history, replay.")


if __name__ == "__main__":
    asyncio.run(run())
