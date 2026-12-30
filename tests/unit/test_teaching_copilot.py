import pytest

from backend.agents.teaching import nodes


def test_teaching_task_detection():
    assert nodes.detect_teaching_task("结合薄弱点出补测卷") == "paper_draft"
    assert nodes.detect_teaching_task("查看待补充知识盲区") == "knowledge_gaps"
    assert nodes.detect_teaching_task("请分析最近考试成绩") == "analytics"


@pytest.mark.asyncio
async def test_paper_draft_has_questions_and_trace_duration(monkeypatch):
    async def unavailable(task):
        assert task.subject == "Python 异步编程"
        yield {"type": "progress", "stage": "test"}
        raise TimeoutError

    monkeypatch.setattr(nodes, "teaching_draft", unavailable)
    result = await nodes.generate_teaching_draft({
        "task_type": "paper_draft",
        "subject": "Python 异步编程",
        "trace": [],
    })
    assert result["exam_draft"]["questions"][0]["knowledge_tag"] == "Python 异步编程"
    assert "本地模板" in result["answer"]
    assert result["trace"][0]["duration_ms"] >= 0
    assert result["trace"][0]["status"] == "completed"


@pytest.mark.asyncio
async def test_paper_generation_uses_weak_topics_without_explicit_subject(monkeypatch):
    async def draft_events(task):
        assert task.name == "paper"
        assert task.subject == "混合检索、精排"
        yield {"type": "progress", "stage": "test"}
        yield {"type": "paper_draft", "draft": {
            "title": "检索补测",
            "questions": [{
                "question_type": "short_answer",
                "content": "混合检索合并哪些召回结果？",
                "correct_answer": "稀疏词项召回与稠密向量召回。",
            }],
        }}
        yield {"type": "token", "content": "检索补测已生成。"}

    monkeypatch.setattr(nodes, "teaching_draft", draft_events)
    result = await nodes.generate_teaching_draft({
        "task_type": "paper_draft", "query": "出一套补测卷",
        "cohort_metrics": {"weak_topics": [{"topic": "混合检索"}, {"topic": "精排"}]},
    })
    assert result["exam_draft"]["title"] == "检索补测"
    assert result["trace"][0]["tools"] == ["llm:qa"]

