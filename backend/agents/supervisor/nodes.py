from __future__ import annotations

import time
from typing import Any

from backend.core.llm_factory import ChatModelUnavailable, get_llm
from langchain_core.messages import HumanMessage, SystemMessage


def is_teacher_copilot_request(message: str) -> bool:
    return any(word in message for word in (
        "学情", "补测", "补学", "教案", "备课", "出卷", "组卷", "薄弱点",
        "待复核", "待补充问题", "知识盲区", "知识缺口", "成绩分布",
    ))


def is_student_handoff_request(message: str) -> bool:
    """Detect composite student requests requiring Exam Evidence -> QA RAG -> Learning Draft handoff."""
    has_exam_context = any(word in message for word in ("错题", "薄弱", "上次考试", "失分"))
    has_explanation = any(word in message for word in ("讲解", "讲一下", "讲讲", "原理", "解释"))
    has_action = any(word in message for word in ("学习计划", "复习计划", "练习", "复测", "重测"))
    return has_exam_context and has_explanation and has_action


def inspect_intent(state: dict[str, Any]) -> dict[str, Any]:
    started = time.perf_counter()
    message = (state.get("message") or "").strip().lower()
    role = state.get("role", "student")
    action = state.get("action")
    if not action and message in {"你好", "嗨", "你是谁", "能做什么"}:
        action = "pre_reply"
    elif not action and role == "teacher" and is_teacher_copilot_request(message):
        action = "teacher_copilot"
    elif not action and role == "student" and is_student_handoff_request(message):
        action = "student_handoff"
    elif not action and role == "student" and not state.get("route_message") and any(word in message for word in ("简历", "面试", "求职", "学习计划", "复测")):
        action = "student_workflow"
    elif not action and role == "teacher" and not state.get("route_message") and any(word in message for word in ("课程", "考试", "知识库")):
        action = "teacher_link"
    return {"action": action, "trace": [{"agent": "supervisor", "node": "inspect_intent", "title": "快速识别意图",
                                            "tools": ["local:rule_router"], "summary": action or "需要语义路由",
                                            "duration_ms": round((time.perf_counter() - started) * 1000),
                                            "status": "completed"}]}


async def llm_plan(state: dict[str, Any]) -> dict[str, Any]:
    if route_message := state.get("route_message"):
        history = await state["load_history"]()
        started = time.perf_counter()
        decision = await route_message(state.get("message", ""), history)
        step = {
            "agent": "supervisor", "node": "llm_plan", "title": "语义路由",
            "tools": ["llm:intent"], "summary": decision.label,
            "duration_ms": round((time.perf_counter() - started) * 1000), "status": "completed",
        }
        return {"decision": decision, "history": history, "trace": [*state.get("trace", []), step]}

    start = time.perf_counter()
    route = "qa_agent"
    try:
        llm = get_llm("intent", temperature=0)
        response = await llm.ainvoke([SystemMessage(content="将用户请求归类为 qa_agent、guidance、student_workflow 或 clarify，只输出一个标签。"),
                                      HumanMessage(content=state.get("message", ""))])
        candidate = str(getattr(response, "content", response)).strip().lower()
        if candidate in {"qa_agent", "guidance", "student_workflow", "clarify"}:
            route = candidate
    except (ChatModelUnavailable, Exception):
        route = "qa_agent"
    step = {"agent": "supervisor", "node": "llm_plan", "title": "语义路由", "tools": ["llm:intent"],
            "summary": route, "duration_ms": round((time.perf_counter() - start) * 1000), "status": "completed"}
    return {"route": route, "trace": [*state.get("trace", []), step]}
