"""Role-scoped evidence and draft generation for the teaching assistant."""

from __future__ import annotations

import asyncio
import time
from contextlib import aclosing
from typing import Any

from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from backend.core.assistant_tasks import AssistantTask, plain
from backend.core.logger import get_logger
from backend.core.teaching_scope import teacher_exam_scope
from backend.dependencies import AsyncSessionLocal
from backend.schemas.exam import DraftQuestion, PaperDraft
from backend.services.assistant.teacher import format_paper, teaching_draft

logger = get_logger(__name__)

TASK_RULES = (
    ("lesson_draft", ("教案", "备课", "课件", "教学设计")),
    ("paper_draft", ("补测", "出卷", "组卷", "编试卷", "生成试卷", "设计试卷", "拟试卷")),
    ("pending_reviews", ("复核", "待批", "待审核")),
    ("knowledge_gaps", ("盲区", "知识缺口", "待补充知识", "待补充问题")),
    ("remedial_plan", ("补学", "干预", "分层教学", "薄弱")),
)
TASK_TYPES = {"analytics", *(kind for kind, _ in TASK_RULES)}

# An assignment has one row per exam. The classroom and roster joins prevent
# accidental inclusion of records from unrelated classes or other tenants.
_SCOPED_EXAMS = f"""
    SELECT e.id, e.title
    FROM exams e
    JOIN teaching_exam_assignments a ON a.exam_id = e.id
    JOIN teaching_classes c ON c.id = a.class_id AND c.tenant_id = e.tenant_id
    WHERE e.tenant_id = :tenant AND c.teacher_id = CAST(:teacher AS UUID)
      AND {teacher_exam_scope("e.id")}
      AND (CAST(:course AS TEXT) IS NULL OR a.course_id = :course)
"""
_SCOPED_SUBMISSIONS = f"""
    WITH scoped_exams AS ({_SCOPED_EXAMS}),
    submissions AS (
        SELECT s.id, s.student_id, s.exam_id, s.status, s.submitted_at, e.title
        FROM exam_submissions s
        JOIN scoped_exams e ON e.id = s.exam_id
        JOIN teaching_exam_members m ON m.exam_id = s.exam_id AND m.student_id = s.student_id
        JOIN users u ON u.id = s.student_id AND u.tenant_id = s.tenant_id
        WHERE s.tenant_id = :tenant AND u.role = 'student'
    )
"""
_PUBLISHED_GRADES = f"""
    {_SCOPED_SUBMISSIONS},
    published_grades AS (
        SELECT s.id AS submission_id, s.student_id,
               COALESCE(NULLIF(q.knowledge_tag, ''), NULLIF(r.knowledge_tag, ''), '未分类') AS topic,
               q.score AS maximum, r.final_score AS earned
        FROM submissions s
        JOIN exam_reviews r ON r.submission_id = s.id
        JOIN questions q ON q.id = r.question_id AND q.exam_id = s.exam_id AND q.tenant_id = :tenant
        WHERE s.status = 'published' AND r.final_score IS NOT NULL
    )
"""


def detect_teaching_task(query: str) -> str:
    return next((kind for kind, words in TASK_RULES if any(word in query for word in words)), "analytics")


def needs_combined_analytics_and_draft(query: str, task_type: str) -> bool:
    if task_type not in {"lesson_draft", "paper_draft"}:
        return False
    return any(word in query for word in ("分析", "学情", "诊断", "薄弱", "盲区", "复核"))


def _trace(state, node, title, tools, summary, started, *, status="completed"):
    step = {
        "agent": "teaching_copilot", "node": node, "title": title, "tools": tools,
        "summary": summary,
        "duration_ms": round((time.perf_counter() - started) * 1000),
        "status": status,
    }
    return {"trace": [*state.get("trace", []), step]}


def classify_teaching_task(state: dict[str, Any]) -> dict[str, Any]:
    started = time.perf_counter()
    query = state.get("query", "")
    task_type = state.get("task_type") or detect_teaching_task(query)
    if task_type not in TASK_TYPES:
        task_type = "analytics"
    include_analytics = bool(
        state.get("include_analytics")
        or needs_combined_analytics_and_draft(query, task_type)
    )
    summary = f"{task_type}（含前置学情诊断）" if include_analytics else task_type
    return {
        "task_type": task_type,
        "include_analytics": include_analytics,
        **_trace(state, "classify_teaching_task", "识别教师任务", [], summary, started),
    }


async def gather_cohort_evidence(state: dict[str, Any]) -> dict[str, Any]:
    started = time.perf_counter()
    teacher = state["teacher_id"]
    params = {"tenant": state["tenant_id"], "teacher": teacher,
              "viewer": teacher, "course": state.get("course_id")}
    metrics: dict[str, Any] = {"student_count": 0, "average_score": None, "weak_topics": []}
    reviews = []
    knowledge = []
    tools = []
    task = state["task_type"]
    try:
        async with AsyncSessionLocal() as db:
            if task in {"analytics", "remedial_plan", "lesson_draft", "paper_draft"}:
                totals = (await db.execute(text(f"""
                    {_PUBLISHED_GRADES},
                    scores AS (
                        SELECT student_id, SUM(earned) AS score
                        FROM published_grades GROUP BY submission_id, student_id
                    )
                    SELECT COUNT(DISTINCT student_id) AS student_count,
                           ROUND(AVG(score), 2)::float AS average_score FROM scores
                """), params)).mappings().one()
                metrics.update(totals)
                tools.append("db:cohort_exam_stats")

                weak_topics = (await db.execute(text(f"""
                    {_PUBLISHED_GRADES}
                    SELECT topic, COUNT(*) FILTER (WHERE earned < maximum) AS misses
                    FROM published_grades
                    GROUP BY topic HAVING SUM(earned) < SUM(maximum)
                    ORDER BY misses DESC, topic LIMIT 10
                """), params)).mappings().all()
                metrics["weak_topics"] = [dict(row) for row in weak_topics]
                tools.append("db:cohort_weak_topics")

            if task in {"analytics", "remedial_plan", "pending_reviews"} or state.get("include_analytics"):
                rows = (await db.execute(text(f"""
                    {_SCOPED_SUBMISSIONS}
                    SELECT id::text AS submission_id, title FROM submissions
                    WHERE status = 'pending_review'
                    ORDER BY submitted_at DESC, id LIMIT 20
                """), params)).mappings().all()
                reviews = [dict(row) for row in rows]
                tools.append("db:pending_reviews_queue")

            if task in {"analytics", "remedial_plan", "knowledge_gaps"} or state.get("include_analytics"):
                rows = (await db.execute(text("""
                    SELECT k.id::text AS id, k.question, k.confidence
                    FROM knowledge_pending_queue k
                    WHERE k.tenant_id = :tenant AND k.status = 'pending'
                      AND EXISTS (
                          SELECT 1 FROM teaching_class_members m
                          JOIN teaching_classes c ON c.id = m.class_id
                          JOIN users u ON u.id = m.student_id AND u.tenant_id = c.tenant_id
                          WHERE m.student_id = k.student_id AND c.tenant_id = k.tenant_id
                            AND c.teacher_id = CAST(:teacher AS UUID)
                            AND (CAST(:course AS TEXT) IS NULL OR c.course_id = :course OR EXISTS (
                                SELECT 1 FROM teaching_class_courses cc
                                WHERE cc.class_id = c.id AND cc.course_id = :course
                            ))
                      )
                    ORDER BY k.created_at DESC, k.id LIMIT 20
                """), params)).mappings().all()
                knowledge = [dict(row) for row in rows]
                tools.append("db:knowledge_pending_queue")
    except (OSError, SQLAlchemyError, TimeoutError) as error:
        logger.warning("teaching_copilot.evidence_failed", error_type=type(error).__name__)
        metrics["degraded"] = True

    summary = "部分查询未完成" if metrics.get("degraded") else f"已取得 {len(tools)} 组教学证据"
    return {
        "cohort_metrics": metrics, "pending_reviews": reviews, "pending_knowledge": knowledge,
        **_trace(state, "gather_cohort_evidence", "汇总班级证据", tools, summary, started),
    }


def synthesize_analytics(state: dict[str, Any]) -> dict[str, Any]:
    started = time.perf_counter()
    metrics = state["cohort_metrics"]
    reviews = state["pending_reviews"]
    knowledge = state["pending_knowledge"]
    parts = []
    if metrics.get("degraded"):
        parts.append("部分教学数据读取失败，以下仅展示已取得的证据。")
    if state["task_type"] not in {"pending_reviews", "knowledge_gaps"} and metrics["average_score"] is not None:
        parts.append(f"已发布成绩覆盖 {metrics['student_count']} 名学生，平均分 {metrics['average_score']:g}。")
    if metrics["weak_topics"]:
        parts.append("高频薄弱点：" + "、".join(plain(row["topic"]) for row in metrics["weak_topics"][:3]) + "。")
    if reviews:
        parts.append("近期待复核答卷：" + "、".join(plain(row["title"]) for row in reviews) + "。")
    if knowledge:
        parts.append("近期知识盲区：\n" + "\n".join(f"- {plain(row['question'])}" for row in knowledge[:5]))
    if state["task_type"] == "remedial_plan" and metrics["weak_topics"]:
        parts.append("建议先处理高频薄弱点，按得分表现分组练习，再复核样例和安排补测。")
    report = "\n\n".join(parts) or "当前范围暂无符合条件的教学记录。"
    return {
        "analytics_summary": report,
        "answer": report,
        "answer_mode": "assistant_data", "exam_draft": None,
        **_trace(state, "synthesize_analytics", "整理教学报告", [], "已整理教学证据", started),
    }


def _fallback_paper(topics: list[str], title: str) -> PaperDraft:
    questions = []
    for topic in topics:
        questions.append(DraftQuestion(
            content=f"请说明你会怎样在一个实际项目中应用「{topic}」，并说明如何验证应用结果。",
            correct_answer="评分要点：解释适用场景（3 分）、描述可实施步骤（4 分）、给出可观察的验证标准（3 分）。",
            score=10, knowledge_tag=topic[:128],
        ))
    return PaperDraft(title=f"{title[:250]}补测卷", questions=questions)


async def generate_teaching_draft(state: dict[str, Any]) -> dict[str, Any]:
    started = time.perf_counter()
    explicit = (state.get("subject") or "").strip()
    weak = (state.get("cohort_metrics") or {}).get("weak_topics") or []
    topics = [explicit] if explicit else [row["topic"] for row in weak[:3] if row["topic"] != "未分类"]
    topics = topics or [state.get("query", "").strip()[:128] or "课程核心概念"]
    subject = "、".join(topics)
    task_name = "paper" if state["task_type"] == "paper_draft" else "lesson"
    draft = None
    content = []
    tools = []
    try:
        async with asyncio.timeout(30):
            async with aclosing(teaching_draft(AssistantTask("teacher", task_name, subject))) as events:
                async for event in events:
                    if event["type"] == "progress":
                        tools.append("llm:qa")
                    elif event["type"] == "paper_draft":
                        draft = PaperDraft.model_validate(event["draft"])
                    elif event["type"] == "token":
                        content.append(event["content"])
    except Exception as error:
        logger.warning("teaching_copilot.draft_failed", error_type=type(error).__name__)

    fallback = not (draft and draft.questions) if task_name == "paper" else not content
    if fallback:
        tools.append("local:draft_template")
        if task_name == "paper":
            draft = _fallback_paper(topics, subject)
            content = [format_paper(draft)]
        else:
            content = [
                f"### {subject} · 45 分钟教案模板\n\n"
                "- 5 分钟检查前置知识。\n- 10 分钟讲解核心概念。\n"
                "- 15 分钟演示一个课堂案例。\n- 10 分钟进行分层练习。\n- 5 分钟收集自测结果。"
            ]
        content.insert(0, "模型暂未生成可用草稿，以下为本地模板，请补充学科细节后复核。\n\n")
    draft_body = "".join(content)
    analytics_summary = (state.get("analytics_summary") or "").strip()
    final_answer = (
        f"### 班级学情诊断\n\n{analytics_summary}\n\n---\n\n{draft_body}"
        if analytics_summary and state.get("include_analytics")
        else draft_body
    )
    return {
        "answer": final_answer, "answer_mode": "assistant_draft",
        "exam_draft": draft.model_dump() if draft else None,
        **_trace(state, "generate_teaching_draft", "生成教学草稿", tools,
                 "使用本地模板" if fallback else "已生成待教师复核草稿", started),
    }
