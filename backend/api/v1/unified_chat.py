"""Unified chat HTTP endpoints, SSE delivery and receipt transaction."""

import json
import time
from contextlib import aclosing
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import text
from langchain_core.messages import AIMessage, BaseMessage, HumanMessage

from backend.agents.supervisor.nodes import is_student_handoff_request, is_teacher_copilot_request
from backend.core.orchestrator import get_orchestrator
from backend.core.llm_factory import ChatModelUnavailable, chat_model_catalog, select_chat_model
from backend.dependencies import AsyncSessionLocal, get_current_user
from backend.core.logger import get_logger
from backend.core.chat_receipts import CourseId, ChatEventSourceResponse, commit_event, stream_with_receipt
from backend.core.assistant_tasks import match_task, read_task
from backend.core.assistant_workflows import _weak_source, save_workflow, workflow_intent
from backend.core.resume_versions import owner_params
from backend.core.access import has_role
from backend.core.course_scope import check_course_access
from backend.core.usage_tracker import record_ai_usage
from backend.repositories.chat import load_turns, insert_turn
from backend.schemas.chat import UnifiedChatRequest
from backend.services.assistant.student import emit_workflow
from backend.services.assistant.teacher import teaching_draft, teaching_link
from backend.services.assistant.routing import (
    _llm_route,
    _pre_filter,
    _AGENT_DISPLAY,
    _GUIDANCE,
    _REPLY_HELLO,
    _REPLY_CAPABILITY,
    _REPLY_IDENTITY,
)
from backend.services.assistant.qa import _stream_qa_agent


router = APIRouter()
logger = get_logger(__name__)


def _sse(data: dict) -> dict:
    """把 dict 包成 sse_starlette 要的格式：{"data": "<JSON字符串>"}。ensure_ascii=False 保留中文。"""
    return {"data": json.dumps(data, ensure_ascii=False)}


@router.get("/history")
async def get_unified_chat_history(
    session_id: str = Query(min_length=1, max_length=128),
    current_user: dict = Depends(get_current_user),
    course_id: CourseId | None = None,
):
    await check_course_access(course_id, current_user)
    turns = await load_turns(session_id, current_user, 30, course_id)

    messages = []
    for turn in turns:
        answer = turn["answer"]
        task = match_task(turn["question"])
        meta = answer.get("meta") or {}
        if meta.get("assistant_role") == "teacher" and (
            meta.get("has_exam_draft") or (task and task.name == "paper" and task.subject)
        ):
            answer["meta"]["paper_turn_id"] = str(turn["id"])
        messages.append({"role": "user", "content": turn["question"]})
        messages.append({"role": "assistant", **answer})
    return {"messages": messages}


@router.get("/models")
async def get_chat_models(
    scene: Literal["qa", "assistant"],
    current_user: dict = Depends(get_current_user),
):
    return await chat_model_catalog()


@router.post("/stream")
async def unified_chat_stream(
    req: UnifiedChatRequest,                          # 请求体：session_id + message
    current_user: dict = Depends(get_current_user),   # 认证依赖
):
    """
    统一 AI 助手流式接口（SSE）。

    请求：{session_id, message}
    响应：text/event-stream，事件序列随路由结果不同而不同

    流程：
        1. 规则前置拦截（五类社交/元场景，零 Token 直接返回）
        2. LLM 路由判断（按请求的模型选择）
        3. 推送 routing_decision 事件（前端显示路由卡片）
        4a. qa 路由      → 流式执行 QA Agent
        4b. exam/resume/interview → 推送 guidance 引导跳转
        4c. multi_agent  → 推送求职全链路 pipeline 计划
        4d. clarify      → 推送追问提示
    """

    await check_course_access(req.course_id, current_user)
    task = match_task(req.message)
    teacher = current_user.get("role") == "teacher"
    actions, full_workflow, career = workflow_intent(req.message) if not teacher else ([], False, False)
    student_handoff = (not teacher) and is_student_handoff_request(req.message)
    student_workflow = bool(actions or full_workflow) and not student_handoff
    role = "student" if (student_workflow or student_handoff) else task.role if task else None
    if role is None and teacher and is_teacher_copilot_request(req.message):
        role = "teacher"
    if role and not await has_role(current_user, role):
        raise HTTPException(403, "当前身份不能执行此助手任务。")

    async def load_history():
        turns = await load_turns(req.session_id, current_user, 10, req.course_id, for_context=True)
        history: list[BaseMessage] = []
        for turn in turns:
            answer = turn["answer"]
            reply = answer["content"] or (answer.get("guidance") or {}).get("message", "")
            if not reply and answer.get("plan"):
                reply = answer["plan"]["intro"]
            history.append(HumanMessage(content=turn["question"]))
            if req.course_id is not None or (answer.get("meta") or {}).get("answer_mode") != "rag":
                history.append(AIMessage(content=reply[:2000]))
        return history

    async def route_message(message, history):
        return await _llm_route(message, history, teacher=True) if teacher else await _llm_route(message, history)

    async def reply_events(pending):
        pre_reply = _pre_filter(req.message)
        link = teaching_link(req.message) if teacher else None
        action = None
        if student_handoff:
            action = "student_handoff"
        elif student_workflow:
            action = "student_workflow"
        elif task and task.role == "teacher" and task.name in {"lesson", "paper"} and task.subject:
            action = "teacher_copilot"
        elif task:
            action = "matched_task"
        elif link:
            action = "teacher_link"
        elif pre_reply is not None:
            action = "pre_reply"
        supervisor_plan = await get_orchestrator().plan({
            "role": current_user.get("role", "student"),
            "message": req.message,
            "action": action,
            "load_history": load_history,
            "route_message": route_message,
        })
        for step in supervisor_plan.get("trace", []):
            if isinstance(step, dict):
                yield {"type": "agent_trace", "step": step}
        action = supervisor_plan.get("action")
        if action == "student_handoff":
            yield {
                "type": "routing_decision",
                "agent_type": "qa",
                "agent_display": "跨 Agent 接力协同",
                "confidence": 0.95,
                "reason": "检测到复合学习需求，将依次串联 Exam 错题证据 → QA 知识讲解 → Learning Planner 草稿。",
                "execution_mode": "pipeline",
            }
            t_exam = time.perf_counter()
            weak_topic = None
            async with AsyncSessionLocal() as db:
                weak_row = await _weak_source(db, owner_params(current_user), course_id=req.course_id)
                if weak_row and weak_row.get("knowledge_tag"):
                    weak_topic = str(weak_row["knowledge_tag"])
            yield {
                "type": "agent_trace",
                "step": {
                    "agent": "exam_agent",
                    "node": "load_weak_point",
                    "title": "读取已发布考试薄弱知识点",
                    "tools": ["db:exam_weak_points"],
                    "summary": f"定位薄弱知识点：{weak_topic}" if weak_topic else "未命中已发布错题，按原问题继续讲解",
                    "duration_ms": round((time.perf_counter() - t_exam) * 1000),
                    "status": "completed",
                },
            }
            qa_query = f"请结合课程知识详细讲解「{weak_topic}」的核心原理与常见误区。" if weak_topic else req.message
            qa_meta: dict = {}
            async with aclosing(_stream_qa_agent(req, current_user, [], qa_query)) as events:
                async for event in events:
                    if event["type"] == "meta":
                        qa_meta = {k: v for k, v in event.items() if k != "type"}
                    else:
                        yield event
            yield {"type": "token", "content": "\n\n---\n\n"}
            t_plan = time.perf_counter()
            workflow_meta: dict = {}
            async for event in emit_workflow(req, current_user, actions or ["study_plan"], True, False, pending):
                if event["type"] == "meta":
                    workflow_meta = {k: v for k, v in event.items() if k != "type"}
                else:
                    yield event
            yield {
                "type": "agent_trace",
                "step": {
                    "agent": "learning_advisor",
                    "node": "prepare_handoff_drafts",
                    "title": "生成针对性补学与复测草稿",
                    "tools": ["db:learning_progress", "db:assistant_action_drafts"],
                    "summary": f"已生成 {len(pending)} 项待确认草稿",
                    "duration_ms": round((time.perf_counter() - t_plan) * 1000),
                    "status": "completed",
                },
            }
            merged_meta = {**qa_meta, **workflow_meta, "assistant_role": "student"}
            yield {"type": "meta", **merged_meta}
            return

        if action == "student_workflow":
            yield {"type": "progress", "stage": "正在整理学习记录和待确认步骤"}
            async for event in emit_workflow(req, current_user, actions, full_workflow, career, pending):
                yield event
            return

        if action == "matched_task":
            if task.name in {"lesson", "paper"}:
                async with aclosing(teaching_draft(task)) as events:
                    async for event in events:
                        yield event
                mode = "assistant_draft"
            else:
                yield {"type": "progress", "stage": "正在读取业务数据"}
                yield {"type": "token", "content": await read_task(task, current_user, req.course_id)}
                mode = "assistant_draft" if task.name == "study_plan" else "assistant_data"
            yield {"type": "meta", "answer_mode": mode, "assistant_role": task.role}
            return

        if teacher and action == "teacher_copilot":
            draft_options = {}
            if task and task.name in {"paper", "lesson"} and task.subject:
                draft_options = {"task_type": f"{task.name}_draft", "subject": task.subject}
            result = await get_orchestrator().run_teaching_copilot({
                "teacher_id": current_user["user_id"], "tenant_id": current_user["tenant_id"],
                "course_id": req.course_id, "query": req.message,
                **draft_options,
            })
            for step in result.get("trace", []):
                yield {"type": "agent_trace", "step": step}
            if result.get("answer"):
                yield {"type": "token", "content": result["answer"]}
            if result.get("exam_draft") is not None:
                yield {"type": "paper_draft", "draft": result["exam_draft"]}
            yield {"type": "meta", "answer_mode": result.get("answer_mode", "assistant_data"),
                   "assistant_role": "teacher", "has_exam_draft": bool(result.get("exam_draft"))}
            return

        if action == "teacher_link":
            yield link
            return
        # ── Step 0：规则前置拦截（零 Token，五类模板回复）──────────
        if teacher and pre_reply in {_REPLY_CAPABILITY, _REPLY_HELLO, _REPLY_IDENTITY}:
            pre_reply = "我是 EduMesh 教师助手。你可以询问教学知识、查看考试学情和待复核答卷、生成教案或试卷草稿。"
        if action == "pre_reply":
            yield {"type": "token", "content": pre_reply}  # 模板内容当作一个 token 事件推出
            return                                    # 不再走路由（省 LLM）

        history = supervisor_plan["history"]
        decision = supervisor_plan["decision"]

        # ── Step 2：推送路由决策卡片（前端显示"已转接到 XX"）──────
        yield {
            "type":           "routing_decision",
            "agent_type":     decision.agent_type.value,
            "agent_display":  _AGENT_DISPLAY.get(decision.agent_type, ""),  # 中文名
            "confidence":     round(decision.confidence, 4),
            "reason":         decision.reason,
            "execution_mode": decision.execution_mode.value,
        }

        # ── Step 3：按路由结果分发处理 ──────────────────────
        label = decision.label                        # 用 label 决定走哪条分支

        # ── 3a：qa → 流式执行 QA Agent ──────────────────────
        if label == "qa":
            async with aclosing(_stream_qa_agent(req, current_user, history, decision.query)) as events:
                async for event in events:
                    yield event

        # ── 3b：exam / resume / interview → 引导跳转 ────────
        elif label in ("exam", "resume", "interview"):
            if teacher:
                yield {
                    "type": "guidance",
                    "message": "教师可以在教学任务中分享标准试卷、复核答卷和发布成绩。"
                    if label == "exam" else "当前是教师工作台。你可以提问课程知识或生成教学草稿。",
                    "action_label": "查看教学任务" if label == "exam" else "",
                    "action_url": "/teacher/exam-review" if label == "exam" else "",
                }
                return
            guidance = _GUIDANCE.get(decision.agent_type, {})    # 取对应引导文案
            yield {
                "type":         "guidance",
                "message":      guidance.get("message", "请前往对应功能页面操作"),
                "action_label": guidance.get("action_label", ""),
                "action_url":   guidance.get("action_url", "/dashboard"),
            }

        # ── 3c：multi_agent → 查看实际记录和下一步入口 ──────
        elif label == "multi_agent" and not teacher:
            if not await has_role(current_user, "student"):
                yield {"type": "error", "code": "FORBIDDEN", "message": "仅学生可查看个人成长流程。"}
                return
            async for event in emit_workflow(req, current_user, [], True, True, pending):
                yield event

        # ── 3d：clarify → 追问提示 ───────────────────────────
        else:
            yield {
                "type":    "guidance",
                "message": (
                    "请说明要查询的教学任务，或给出教学草稿的主题。"
                    if teacher else "请说明你想提问技术知识、提交试卷批改、审查简历，还是进行模拟面试。"
                ),
                "action_label": "",
                "action_url":   "",
            }


    async def event_generator(_receipt_db):
        started_at = time.perf_counter()
        answer = {"content": ""}
        pending = []
        trace_steps = []
        fields = {
            "routing_decision": "routing", "guidance": "guidance",
            "pipeline_plan": "plan", "meta": "meta",
        }
        try:
            with select_chat_model(req.model_id) as model_selection:
                async with aclosing(reply_events(pending)) as events:
                    async for event in events:
                        kind = event["type"]
                        if kind == "token":
                            answer["content"] += event["content"]
                        elif kind == "paper_draft":
                            answer["exam_draft"] = event["draft"]
                            continue
                        elif kind == "agent_trace":
                            step = event.get("step")
                            if isinstance(step, dict) and step.get("status") == "completed":
                                trace_steps.append(step)
                            answer.setdefault("meta", {})["agent_trace"] = trace_steps
                        elif kind in fields:
                            answer[fields[kind]] = {key: value for key, value in event.items() if key != "type"}
                        if kind != "meta":
                            yield _sse(event)
                        if kind == "error":
                            return
        except ChatModelUnavailable as error:
            yield _sse(error.event())
            return
        except Exception as error:
            logger.error("unified_chat.stream_failed", error_type=type(error).__name__)
            yield _sse({"type": "error", "code": "AGENT_ERROR", "message": "回答生成失败，请重试。"})
            return

        if not (answer["content"].strip() or "guidance" in answer or "plan" in answer):
            yield _sse({"type": "error", "code": "AGENT_ERROR", "message": "服务没有返回回答，请重试。"})
            return
        answer.setdefault("meta", {}).update(model_selection.metadata())
        if trace_steps:
            answer["meta"]["agent_trace"] = trace_steps

        async def persist(db):
            if pending:
                await save_workflow(db, pending, current_user)
            turn_id = await insert_turn(db, req, current_user, answer)
            if answer.get("exam_draft") or (task and task.name == "paper" and task.subject):
                answer["meta"]["paper_turn_id"] = str(turn_id)
                await db.execute(
                    text("""
                        UPDATE unified_chat_turns
                        SET answer = jsonb_set(
                            answer, ARRAY['meta', 'paper_turn_id'],
                            to_jsonb(CAST(:paper_turn_id AS TEXT)), true
                        )
                        WHERE id = :turn_id AND tenant_id = :tenant_id
                          AND user_id = :user_id AND session_id = :session_id
                    """),
                    {"turn_id": turn_id, "paper_turn_id": str(turn_id), "tenant_id": current_user["tenant_id"],
                     "user_id": current_user["user_id"], "session_id": req.session_id},
                )
            return [_sse({"type": "meta", **answer["meta"]})]

        yield commit_event(persist)
        primary_agent = (
            trace_steps[-1].get("agent")
            if trace_steps
            else (answer.get("routing") or {}).get("agent_type") or "qa"
        )
        await record_ai_usage(
            tenant_id=current_user["tenant_id"],
            user_id=current_user["user_id"],
            agent_type=str(primary_agent),
            model_id=str(answer["meta"].get("actual_model_id") or req.model_id),
            prompt_tokens=max(1, len(req.message) // 2),
            completion_tokens=max(1, len(answer["content"]) // 2),
            latency_ms=round((time.perf_counter() - started_at) * 1000),
            fallback_used=bool(answer["meta"].get("model_fallback_used")),
        )
        yield _sse({"type": "done"})

    async def response_events():
        workflow = None
        async with aclosing(stream_with_receipt("unified", req, current_user, event_generator)) as events:
            async for event in events:
                payload = json.loads(event["data"])
                if payload["type"] == "meta":
                    workflow = payload.get("assistant_workflow")
                if payload["type"] == "done" and workflow:
                    yield _sse({"type": "assistant_workflow", **workflow})
                yield event

    return ChatEventSourceResponse(response_events())
