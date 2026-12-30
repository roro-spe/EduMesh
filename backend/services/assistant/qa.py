import time

from langchain_core.messages import BaseMessage, HumanMessage

from backend.config import get_settings
from backend.core.course_scope import is_managed
from backend.core.llm_factory import ChatModelUnavailable
from backend.core.orchestrator import AgentType, get_orchestrator
from backend.core.logger import get_logger
from backend.schemas.chat import UnifiedChatRequest


logger = get_logger(__name__)


_PROGRESS_LABELS = {
    "classify_query":        "理解问题中...",
    "load_memory_and_embed": "检索知识库...",
    "retrieve":              "召回相关文档...",
    "rerank":                "精排中...",
    "hyde_generate":         "理解问题中...",
    "multi_query_rewrite":   "改写查询中...",
    "generate_general":      "思考中...",
}
_GENERATE_NODES = {"generate_rag", "generate_direct", "generate_general", "clarify_course"}
_TRACE_TITLES = {
    "classify_query": ("识别问题类型", ["local:query_classifier"]),
    "hyde_generate": ("生成检索假设", ["llm:qa"]),
    "multi_query_rewrite": ("改写检索查询", ["llm:qa"]),
    "retrieve": ("知识库检索与精排", []),
    "web_search": ("联网补充检索", ["mcp:web_search"]),
    "generate_rag": ("生成知识库回答", ["llm:qa"]),
    "generate_direct": ("生成直接回答", ["llm:qa"]),
    "generate_general": ("生成通用回答", ["llm:qa"]),
    "clarify_course": ("澄清课程范围", ["local:course_scope"]),
    "enqueue_pending": ("记录待补充知识", ["db:knowledge_pending_queue"]),
}


def _unified_qa_graph():
    return get_orchestrator().get_graph(AgentType.QA, checkpointed=False)


async def _stream_qa_agent(
    req: UnifiedChatRequest, current_user: dict, history: list[BaseMessage], resolved_query: str
):
    """
    在统一入口中流式执行 QA Agent，复用 qa.py 的 astream_events 逻辑。

    读取：req.message / req.session_id、current_user
    yield：progress / token / meta / error 四类 SSE 事件
    """
    graph = _unified_qa_graph()
    initial_state = {
        "messages":   [*history, HumanMessage(content=req.message)],
        "persisted_history": True,
        "resolved_query": resolved_query,
        "student_id": current_user["user_id"],
        "tenant_id":  current_user["tenant_id"],
        "session_id": req.session_id,
        "course_id":  req.course_id,
        "query_type": "PRECISE",                             # QA 查询类型
        "enable_web_search": req.enable_web_search and req.model_id != "local-qwen",
    }
    answer_mode = None
    confidence  = 0.0
    sources: list[str] = []                                 # 引用来源
    citations: list[dict] = []
    streamed_text = ""
    trace_started: dict[str, float] = {}

    try:
        # astream_events 流式跑 QA 图，逐事件处理
        async for event in graph.astream_events(initial_state, version="v2"):
            evt  = event["event"]                            # 事件类型
            node = event.get("metadata", {}).get("langgraph_node", "")  # 来自哪个节点

            if node in _TRACE_TITLES and event.get("name") == node:
                run_id = event["run_id"]
                if evt == "on_chain_start":
                    trace_started[run_id] = time.perf_counter()
                elif evt == "on_chain_end" and run_id in trace_started:
                    title, tools = _TRACE_TITLES[node]
                    output = event["data"].get("output")
                    if not isinstance(output, dict):
                        output = {}
                    summary = "已完成"
                    if node == "retrieve":
                        hit_count = len(output.get("ranked_chunks") or [])
                        summary = f"命中 {hit_count} 条片段"
                        if output.get("retrieval_unavailable"):
                            summary = "检索服务暂不可用"
                        elif is_managed(req.course_id):
                            tools = ["db:published_course", *(["local:bge_reranker"] if hit_count else [])]
                        else:
                            tools = ["local:bge_m3", "db:milvus", *(["local:bge_reranker"] if hit_count else [])]
                    elif node == "web_search" and not get_settings().web_search_mcp_url:
                        tools, summary = [], "未配置联网检索"
                    duration_ms = round((time.perf_counter() - trace_started.pop(run_id)) * 1000)
                    yield {"type": "agent_trace", "step": {
                        "agent": "qa_agent", "node": node, "title": title, "tools": tools,
                        "summary": summary, "duration_ms": duration_ms, "status": "completed",
                    }}

            # ① 节点开始且在进度表里 → 推 progress（"检索知识库..."等）
            if evt == "on_chain_start" and node in _PROGRESS_LABELS:
                yield {"type": "progress", "stage": _PROGRESS_LABELS[node]}

            # ② 生成节点的 token 流 → 推 token（答案逐字）
            elif evt == "on_chat_model_stream" and node in _GENERATE_NODES:
                chunk = event["data"].get("chunk")
                if chunk and isinstance(chunk.content, str) and chunk.content:
                    streamed_text += chunk.content
                    yield {"type": "token", "content": chunk.content}

            # ③ 生成节点结束 → 回填 answer_mode / sources / confidence（供最后 meta 用）
            elif evt == "on_chain_end" and node in _GENERATE_NODES:
                output = event["data"].get("output", {})
                answer = output.get("answer", "")
                if answer.startswith(streamed_text) and len(answer) > len(streamed_text):
                    yield {"type": "token", "content": answer[len(streamed_text):]}
                    streamed_text = answer
                # 仅在值非空时更新，防止后续 on_chain_end 覆盖已捕获的 "rag" 值
                if output.get("answer_mode"):
                    answer_mode = output["answer_mode"]
                if output.get("sources"):
                    sources = output["sources"]
                if output.get("citations"):
                    citations = output["citations"]
                confidence = (output.get("structured_output") or {}).get("confidence", confidence)

    except ChatModelUnavailable as error:
        yield error.event()
        return
    except Exception as e:
        logger.error("unified_chat.qa_stream_error", error_type=type(e).__name__)
        yield {"type": "error", "code": "AGENT_ERROR", "message": "问答服务异常，请稍后重试。"}
        return

    # ④ QA 答完 → 推 meta（答案模式 / 来源 / 置信度），前端据此显示"引用了 N 篇"
    if answer_mode:
        yield {"type": "meta", "answer_mode": answer_mode, "confidence": confidence,
               "sources": sources, "citations": citations}
