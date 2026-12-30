from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from backend.agents.supervisor.nodes import inspect_intent
from backend.api.v1 import unified_chat
from backend.core.orchestrator import Orchestrator
from backend.schemas.chat import UnifiedChatRequest


def test_teacher_copilot_rule_route():
    result = inspect_intent({"role": "teacher", "message": "结合班级薄弱点出一套补测卷"})
    assert result["action"] == "teacher_copilot"
    assert result["trace"][0]["status"] == "completed"


def test_student_workflow_route():
    result = inspect_intent({"role": "student", "message": "帮我制定学习计划"})
    assert result["action"] == "student_workflow"


@pytest.mark.asyncio
async def test_route_graph_preserves_history_and_selected_route():
    async def load_history():
        return ["上一轮问答"]

    async def decide(message, history):
        assert message == "继续"
        assert history == ["上一轮问答"]
        return SimpleNamespace(label="resume", query="简历")

    result = await Orchestrator().plan({
        "role": "student", "message": "继续",
        "load_history": load_history, "route_message": decide,
    })
    assert result["decision"].label == "resume"
    assert [step["node"] for step in result["trace"]] == ["inspect_intent", "llm_plan"]


@pytest.mark.asyncio
async def test_student_cannot_enter_teacher_draft_stream(monkeypatch):
    async def authorize_course(course, user):
        assert course is None

    async def has_role(user, role):
        return user["role"] == role

    monkeypatch.setattr(unified_chat, "check_course_access", authorize_course)
    monkeypatch.setattr(unified_chat, "has_role", has_role)
    request = UnifiedChatRequest(session_id="testing", message="生成试卷草稿：异步编程")
    with pytest.raises(HTTPException) as denied:
        await unified_chat.unified_chat_stream(request, current_user={"role": "student"})
    assert denied.value.status_code == 403
