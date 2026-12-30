"""Offline behavior checks for personal-project question routing and evidence.

This suite does not start services, connect to PostgreSQL or Milvus, call a
model, or read private configuration.  It is intentionally small enough to
run before the isolated API and browser regressions.
"""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import AsyncMock, patch


def test_network_intent_respects_explicit_negative_and_ordinary_words() -> None:
    from langchain_core.messages import HumanMessage
    from backend.agents.qa import nodes
    from backend.core.chat_selection import select_chat_model

    def classify(message: str, enabled: bool, model="auto") -> dict:
        state = {
            "messages": [HumanMessage(content=message)],
            "persisted_history": True,
            "course_history": False,
            "enable_web_search": enabled,
            "student_id": "synthetic-student",
            "session_id": "network-intent",
        }
        with (
            select_chat_model(model),
            patch.object(nodes, "_determine_rag_strategy_fast", new=AsyncMock(return_value="PRECISE")),
            patch.object(nodes, "get_llm", side_effect=AssertionError("unexpected model call")),
        ):
            # The chosen rule paths and all their awaited dependencies complete without I/O.
            with_coro = nodes.classify_query_node(state)
            try:
                with_coro.send(None)
            except StopIteration as done:
                return {**state, **done.value}
            finally:
                with_coro.close()
        raise AssertionError("unexpected external work during classification")

    negative = classify("不要联网，今天天气怎么样？", True)
    assert negative["query_type"] == "GENERAL"
    assert negative["enable_web_search"] is False

    ordinary = classify("物联网课程有哪些协议？", False)
    assert ordinary["original_query"] == "物联网课程有哪些协议？"
    assert ordinary["enable_web_search"] is False
    assert not classify("今天几号？可以联网搜索。", False)["enable_web_search"]
    assert classify("今天几号？可以联网搜索。", True)["enable_web_search"]
    assert not classify("今天几号？可以联网搜索。", True, "local-qwen")["enable_web_search"]


def test_private_course_retrieval_does_not_drop_late_chapters() -> None:
    from backend.agents.qa.retrieval import rank_handout

    snapshot = {
        "chapters": [
            {"id": str(index), "title": f"第{index}章", "content": "该章正文"}
            for index in range(1, 21)
        ]
    }
    seen = []

    def rank(_query, candidates, top_k):
        seen.extend(item["metadata"]["document_id"] for item in candidates)
        return [SimpleNamespace(**item, score=0.9) for item in candidates[:top_k]], 0.9

    with patch(
        "backend.core.reranker.BGEReranker.get_instance",
        return_value=SimpleNamespace(rerank_with_confidence=rank),
    ):
        rank_handout("总结整门课程", "tc-" + "a" * 32, snapshot)

    assert {"1", "20"} <= set(seen), "a whole-course query must consider both ends of the course"


def test_interview_evidence_keeps_both_ends_of_a_long_session() -> None:
    from backend.agents.interview.evidence import _report_evidence

    state = {
        "valid_answers": [
            {"question": f"问题 {index} " + "题" * 80, "answer": f"回答 {index} " + "答" * 500}
            for index in range(1, 11)
        ]
    }
    turns = [item["turn"] for item in _report_evidence(state)]
    assert turns[0] == 1 and turns[-1] == 10


def run() -> None:
    checks = [
        test_network_intent_respects_explicit_negative_and_ordinary_words,
        test_private_course_retrieval_does_not_drop_late_chapters,
        test_interview_evidence_keeps_both_ends_of_a_long_session,
    ]
    failures = []
    for check in checks:
        try:
            check()
        except Exception as error:
            failures.append((check.__name__, error))
            print(f"FAIL {check.__name__}: {error}", flush=True)
        else:
            print(f"PASS {check.__name__}", flush=True)
    if failures:
        raise SystemExit(f"{len(failures)} personal contract checks failed")


if __name__ == "__main__":
    run()
