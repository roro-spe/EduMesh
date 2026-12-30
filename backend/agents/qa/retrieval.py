"""Course-scoped retrieval, reranking and optional web search."""

import asyncio
import re

from backend.agents.qa.state import QAState
from backend.core.course_scope import is_managed, published_course
from backend.config import get_settings
from backend.core.logger import get_logger


logger = get_logger(__name__)


MAX_BROAD_QUERIES        = 3   # BROAD 分支最多并行的子 Query 数
RECALL_TOP_K_PRECISE     = 8   # PRECISE：直接检索召回数
RECALL_TOP_K_VAGUE       = 10  # VAGUE：HyDE 语义扩充后多召回些
RECALL_TOP_K_BROAD_PER   = 4   # BROAD：每个子 Query 的召回数
RERANK_TOP_K             = 3   # 精排后保留的最终 chunk 数


def is_handout_overview(query):
    return bool(re.search(
        r"(?:总结|概括|梳理|概览).{0,8}(?:整门|这门|本门|整个|整份|全部|所有)|"
        r"(?:整门课程|整份讲义|全课程|全部章节|所有章节).{0,8}(?:总结|概括|梳理|概览)",
        query,
    ))


def rank_handout(query, course_id, snapshot, alternatives=()):
    """Keep unpublished and class-only material out of the tenant-wide vector index."""
    from backend.core.reranker import BGEReranker

    def terms(value):
        words = re.findall(r"[a-z0-9_]+|[\u3400-\u9fff]+", value.lower())
        return {term for word in words for term in (
            [word] if word.isascii() or len(word) < 3 else [word[i:i + 2] for i in range(len(word) - 1)]
        )}

    wanted = [terms(item) for item in dict.fromkeys((query, *alternatives)) if item]
    candidates = []
    chapter_starts = []
    for chapter in snapshot["chapters"]:
        chapter_starts.append(len(candidates))
        for start in range(0, len(chapter["content"]), 700):
            excerpt = chapter["content"][start:start + 800]
            candidates.append({"content": f"{chapter['title']}\n{excerpt}", "metadata": {
                "course_id": course_id, "document_id": chapter["id"],
                "source_name": chapter["title"], "chunk_index": start // 700, "quote": excerpt,
            }})
    if not candidates:
        return [], 0.0
    reranker = BGEReranker.get_instance()
    if is_handout_overview(query):
        # Rank in separate sections so a whole-course answer includes later chapters.
        # The bounded groups also keep the amount of evidence sent to the model stable.
        boundaries = chapter_starts if len(chapter_starts) >= 3 else list(range(len(candidates)))
        groups = min(6, len(boundaries))
        results = []
        for group in range(groups):
            start = boundaries[group * len(boundaries) // groups]
            stop_index = (group + 1) * len(boundaries) // groups
            stop = boundaries[stop_index] if stop_index < len(boundaries) else len(candidates)
            section = candidates[start:stop]
            samples = min(len(section), 4)
            positions = [index * (len(section) - 1) // max(1, samples - 1) for index in range(samples)]
            ranked, _ = reranker.rerank_with_confidence(query, [section[index] for index in positions], top_k=1)
            results.extend(ranked)
        return results, max((item.score for item in results), default=0.0)

    tokenized = [terms(item["content"]) for item in candidates]
    shortlist = {}
    per_query = max(3, 12 // max(len(wanted), 1))
    for query_terms in wanted:
        indices = sorted(range(len(candidates)), key=lambda index: len(query_terms & tokenized[index]), reverse=True)
        for index in indices[:per_query]:
            shortlist[index] = candidates[index]
    return reranker.rerank_with_confidence(query, list(shortlist.values()), top_k=RERANK_TOP_K)


# ──────────────────────────────────────────────────────────────
# 节点：retrieve — 混合召回 + 精排
# ──────────────────────────────────────────────────────────────

async def retrieve_node(state: QAState) -> dict:
    """
    调用 retrieve() Pipeline 完成检索与精排，直接输出 ranked_chunks。

    三条路径：
      PRECISE → 用 original_query 直接检索
      VAGUE   → 用 hyde_document 替代 original_query（语义扩充）
      BROAD   → 对所有 rewritten_queries 并行检索，结果合并去重

    同一次问答的多路召回共用已发布版本快照。
    """
    from pymilvus.exceptions import MilvusException
    from sqlalchemy.exc import SQLAlchemyError
    from backend.core.knowledge_base import active_revisions
    from backend.core.reranker import retrieve, RankedDocument

    query_type     = state.get("query_type", "PRECISE").upper()
    tenant_id      = state["tenant_id"]
    course_id      = state.get("course_id")
    original_query = state["original_query"]

    private_course = is_managed(course_id)
    overview = private_course and is_handout_overview(original_query)
    try:
        if private_course:
            from backend.dependencies import AsyncSessionLocal
            async with AsyncSessionLocal() as db:
                snapshot = await published_course(db, course_id, {
                    "tenant_id": tenant_id, "user_id": state["student_id"],
                })
            alternatives = state.get("rewritten_queries", [])[:MAX_BROAD_QUERIES] if query_type == "BROAD" else []
            if query_type == "VAGUE" and state.get("hyde_document"):
                alternatives = [state["hyde_document"]]
            merged, _ = await asyncio.to_thread(rank_handout, original_query, course_id, snapshot, alternatives)
        else:
            revisions = await active_revisions(tenant_id, course_id)
        # ── BROAD：并行多 Query 检索，合并去重 ───────────────────────
        if not private_course and query_type == "BROAD" and state.get("rewritten_queries"):
            broad_queries = state["rewritten_queries"][:MAX_BROAD_QUERIES]

            async def retrieve_one(sub_query: str) -> tuple[list, float]:
                return await retrieve(
                    sub_query, tenant_id, course_id,
                    recall_top_k=RECALL_TOP_K_BROAD_PER,
                    rerank_top_k=RECALL_TOP_K_BROAD_PER,
                    revisions=revisions,
                )

            results = await asyncio.gather(*[retrieve_one(q) for q in broad_queries])

            # 同一课程的相同段落只保留最高分，课程不同的命中仍需检查范围。
            seen: dict[tuple[str, str], RankedDocument] = {}
            for ranked_docs, _ in results:
                for doc in ranked_docs:
                    key = (doc.metadata.get("course_id", ""), doc.content[:100])
                    if key not in seen or doc.score > seen[key].score:
                        seen[key] = doc

            merged = sorted(seen.values(), key=lambda x: x.score, reverse=True)

        # ── PRECISE / VAGUE：单路检索 ─────────────────────────────────
        elif not private_course:
            if query_type == "VAGUE" and state.get("hyde_document"):
                query_text   = state["hyde_document"]
                recall_top_k = RECALL_TOP_K_VAGUE
            else:
                query_text   = original_query
                recall_top_k = RECALL_TOP_K_PRECISE

            merged, _ = await retrieve(
                query_text, tenant_id, course_id,
                recall_top_k=recall_top_k,
                rerank_top_k=RERANK_TOP_K if course_id else recall_top_k,
                revisions=revisions,
            )
    except (MilvusException, SQLAlchemyError, OSError, TimeoutError):
        logger.warning("retrieve.knowledge_store_unavailable", exc_info=True)
        return {
            "ranked_chunks": [],
            "confidence": 0.0,
            "is_high_confidence": False,
            "retrieval_unavailable": True,
            "course_choices": [],
        }

    if course_id is not None:
        merged = [doc for doc in merged if doc.metadata.get("course_id") == course_id]
    courses = sorted({doc.metadata["course_id"] for doc in merged if doc.metadata.get("course_id")})
    if course_id is None and len(courses) > 1:
        return {
            "ranked_chunks": [], "confidence": 0.0, "is_high_confidence": False,
            "retrieval_unavailable": False, "course_choices": courses,
        }
    if course_id is None:
        selected_course = courses[0] if courses else ""
        merged = [doc for doc in merged if doc.metadata.get("course_id") == selected_course]

    # ── 转换 RankedDocument → dict，写入 State ─────────────────────
    ranked_chunks = [
        {
            "content":  doc.content,
            "score":    doc.score,
            "metadata": doc.metadata,
        }
        for doc in (merged if overview else merged[:RERANK_TOP_K])
    ]

    confidence = max((item["score"] for item in ranked_chunks), default=0.0)
    is_high_confidence = confidence >= 0.75 or bool(overview and ranked_chunks)

    logger.info(
        "retrieve.done",
        query_type=query_type,
        ranked=len(ranked_chunks),
        confidence=round(confidence, 4),
        is_high_confidence=is_high_confidence,
    )

    return {
        "ranked_chunks":      ranked_chunks,
        "retrieval_unavailable": False,
        "course_choices": [],
        "confidence":         confidence,
        "is_high_confidence": is_high_confidence,
    }


# ──────────────────────────────────────────────────────────────
# 节点：web_search — Web 搜索补充（低置信度分支）
# ──────────────────────────────────────────────────────────────

async def web_search_node(state: QAState) -> dict:
    """
    低置信度分支的 Web 搜索节点。

    知识库置信度不足时，调用 Web Search MCP Server 补充互联网信息。
    MCP Server 不可用时静默降级，返回空列表，不阻断后续生成节点。
    """
    from backend.mcp.client import call_mcp_tool

    settings = get_settings()

    if not settings.web_search_mcp_url:
        return {"web_search_results": []}

    try:
        results = await call_mcp_tool(
            server_url=settings.web_search_mcp_url,
            tool_name="web_search",
            arguments={
                "query":       state["original_query"],
                "max_results": 3,
            },
            timeout=10.0,
        )
        count = len(results or [])
        logger.info("web_search.done", count=count)
        return {"web_search_results": results or []}
    except Exception as e:
        logger.warning("web_search.failed", error=str(e))
        return {"web_search_results": []}
