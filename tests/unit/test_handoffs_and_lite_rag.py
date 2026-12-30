"""Unit tests for multi-step cross-agent handoffs and pluggable Lite RAG providers."""

from types import SimpleNamespace

import pytest

from backend.agents.supervisor.nodes import inspect_intent, is_student_handoff_request
from backend.agents.teaching import graph as teaching_graph
from backend.agents.teaching import nodes as teaching_nodes
from backend.core import knowledge_base, reranker


def test_student_handoff_detection_and_supervisor_route():
    prompt = "结合我上次考试错题讲解并发原理，并帮我制定复习计划"
    assert is_student_handoff_request(prompt) is True
    result = inspect_intent({"role": "student", "message": prompt})
    assert result["action"] == "student_handoff"
    assert result["trace"][0]["node"] == "inspect_intent"


@pytest.mark.asyncio
async def test_teacher_multi_step_analytics_then_paper_draft(monkeypatch):
    async def fake_evidence(state):
        return {
            "cohort_metrics": {
                "student_count": 12,
                "average_score": 74.5,
                "weak_topics": [{"topic": "混合检索", "misses": 7}, {"topic": "精排", "misses": 5}],
            },
            "pending_reviews": [{"submission_id": "sub-1", "title": "阶段测验"}],
            "pending_knowledge": [{"id": "k-1", "question": "BGE 精排阈值怎么选？", "confidence": 0.41}],
            "trace": [*state.get("trace", []), {
                "agent": "teaching_copilot", "node": "gather_cohort_evidence",
                "title": "汇总班级证据", "tools": ["db:cohort_exam_stats"],
                "summary": "mock", "duration_ms": 1, "status": "completed",
            }],
        }

    async def fake_draft(task):
        yield {"type": "progress", "stage": "generating"}
        yield {"type": "paper_draft", "draft": {
            "title": "混合检索补测卷",
            "questions": [{
                "question_type": "short_answer",
                "content": "简述稠密向量与稀疏向量融合的作用。",
                "correct_answer": "兼顾语义泛化与精确关键词命中。",
                "score": 10,
                "knowledge_tag": "混合检索",
            }],
        }}
        yield {"type": "token", "content": "### 混合检索补测卷\n\n第 1 题..."}

    monkeypatch.setattr(teaching_graph, "gather_cohort_evidence", fake_evidence)
    monkeypatch.setattr(teaching_nodes, "teaching_draft", fake_draft)

    graph = teaching_graph.build_teaching_copilot_graph()
    result = await graph.ainvoke({
        "teacher_id": "teacher-1",
        "tenant_id": "tenant_qihang",
        "query": "分析最近考试薄弱点并出一套补测卷",
    })
    nodes_ran = [step["node"] for step in result["trace"]]
    assert nodes_ran == [
        "classify_teaching_task",
        "gather_cohort_evidence",
        "synthesize_analytics",
        "generate_teaching_draft",
    ]
    assert "班级学情诊断" in result["answer"]
    assert "混合检索补测卷" in result["answer"]
    assert result["exam_draft"]["title"] == "混合检索补测卷"


def test_lexical_sparse_vector_and_lite_reranker_skip(monkeypatch):
    sparse = knowledge_base._lexical_sparse_vector("Hybrid RAG 检索增强生成")
    assert sparse
    assert all(isinstance(k, int) and k > 0 and isinstance(v, float) and v > 0 for k, v in sparse.items())

    fake_settings = SimpleNamespace(reranker_enabled=False, embedding_provider="ollama", embedding_model="bge-m3")
    monkeypatch.setattr(reranker, "get_settings", lambda: fake_settings)

    class FakeEmbedder:
        def encode_query(self, query):
            return [0.1, 0.2], {1: 1.0}

    class FakeKB:
        def _build_filter(self, tenant_id, course_id, revisions):
            return ""

        def _hybrid_search(self, **kwargs):
            return [
                {"content": "Doc A", "score": 0.88, "metadata": {"source_name": "Lecture 1"}},
                {"content": "Doc B", "score": 0.61, "metadata": {"source_name": "Lecture 2"}},
            ]

    monkeypatch.setattr(knowledge_base.BGEMEmbedder, "get_instance", classmethod(lambda cls: FakeEmbedder()))
    monkeypatch.setattr(knowledge_base, "KnowledgeBaseClient", FakeKB)

    docs, confidence = reranker._retrieve("RAG", "tenant_qihang", None, 10, 2, {})
    assert len(docs) == 2
    assert docs[0].content == "Doc A"
    assert confidence == pytest.approx(0.88)
