"""Persist pending reviews, apply teacher decisions and publish in the supplied transaction."""

import json
import uuid
from datetime import datetime
from decimal import Decimal

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession
from langgraph.types import interrupt

from backend.agents.exam.state import ExamState
from backend.core.logger import get_logger
from backend.dependencies import AsyncSessionLocal


logger = get_logger(__name__)


# ──────────────────────────────────────────────────────────────
# 节点6：notify_teacher — 通知教师，更新提交状态
# ──────────────────────────────────────────────────────────────

async def store_pending_review(db, state: ExamState) -> bool:
    """保存完整的预批改结果，清理工作数据并进入待复核。"""
    review_data = {
        "pre_review_summary": state.get("pre_review_summary", {}),
        "weak_points": state.get("weak_points", []),
        "weak_points_summary": state.get("weak_points_summary", ""),
    }
    attempt_started = state.get("attempt_started")
    result = await db.execute(text("""
        UPDATE exam_submissions
        SET status = 'pending_review', pending_review_data = :review_data,
            work_docx = NULL, work_state = NULL, work_stage = NULL, updated_at = NOW()
        WHERE id = :submission_id AND status = 'ai_processing'
          AND (CAST(:attempt_started AS timestamptz) IS NULL OR submitted_at = :attempt_started)
    """), {"submission_id": state["submission_id"], "review_data": json.dumps(review_data),
           "attempt_started": datetime.fromisoformat(attempt_started) if attempt_started else None})
    return result.rowcount == 1


async def notify_teacher_node(state: ExamState) -> dict:
    async with AsyncSessionLocal.begin() as db:
        written = await store_pending_review(db, state)
    if written:
        logger.info("notify_teacher.done", submission_id=state["submission_id"])
    return {"teacher_notified": written}


async def teacher_review_node(state: ExamState) -> dict:
    """
    Human-in-the-Loop 核心节点。

    interrupt(display_data) 做两件事：
        1. 把 display_data 暴露给外部（教师可通过 GET 接口读取）
        2. 冻结图执行，State 自动保存到 MemorySaver

    图在此暂停，直到教师通过 POST /confirm 传入 Command(resume=decision) 恢复。
    恢复后，interrupt() 的返回值就是 decision（teacher_decision 字段）。
    """
    display_data = {
        "submission_id":       state["submission_id"],
        "student_id":          state["student_id"],
        "pre_review_summary":  state.get("pre_review_summary", {}),
        "weak_points":         state.get("weak_points", []),
        "weak_points_summary": state.get("weak_points_summary", ""),
        "message":             "请检查 AI 预批改结果和知识薄弱点分析，确认无误后点击发布。",
    }

    # interrupt() 在此暂停图执行
    teacher_decision = interrupt(display_data)

    logger.info(
        "teacher_review.resumed",
        submission_id=state["submission_id"],
        action=teacher_decision.get("action", "unknown"),
    )

    return {"teacher_decision": teacher_decision}
# ──────────────────────────────────────────────────────────────
# 节点8：apply_teacher_decision — 合并教师修改
# ──────────────────────────────────────────────────────────────

async def apply_teacher_decision_node(state: ExamState) -> dict:
    """
    将教师决策合并到批改结果中。

    approve：直接把 AI 分数作为最终分数
    modify： 按 modifications 列表覆盖指定题目的得分和评语
    """
    decision      = state.get("teacher_decision", {})
    action        = decision.get("action", "approve")
    modifications = decision.get("modifications", [])

    # 取 pre_review_summary 中的完整题目列表作为基础
    all_results = [dict(result) for result in state["pre_review_summary"]["by_question"]]

    # 每道题先用 AI 分数初始化 final_score
    for r in all_results:
        r["final_score"] = r.get("score", 0)

    # modify 时，按 question_id 找到对应题目，覆盖分数和评语
    if action == "modify" and modifications:
        id_to_idx = {r["question_id"]: i for i, r in enumerate(all_results)}
        for mod in modifications:
            qid = mod.get("question_id")
            if qid in id_to_idx:
                idx = id_to_idx[qid]
                if "new_score" in mod:
                    all_results[idx]["teacher_score"] = mod["new_score"]
                    all_results[idx]["final_score"]   = mod["new_score"]   # 教师分覆盖 AI 分
                if "comment" in mod:
                    all_results[idx]["teacher_comment"] = mod["comment"]
                all_results[idx]["reviewed_by"] = decision.get("teacher_id", "")

    if any(r.get("requires_manual_score") and r.get("teacher_score") is None for r in all_results):
        raise ValueError("请为所有 AI 批改失败的题目录入教师分数。")

    logger.info(
        "apply_teacher_decision.done",
        action=action,
        modifications_count=len(modifications),
    )

    return {"final_results": all_results}

# ──────────────────────────────────────────────────────────────
# 节点9：publish_results — 发布批改结果
# ──────────────────────────────────────────────────────────────

async def publish_results_node(state: ExamState) -> dict:
    """从 LangGraph 发布成绩。"""
    async with AsyncSessionLocal.begin() as session:
        return await publish_results(state, session)


def _safe_score(result: dict) -> Decimal:
    raw = result.get("final_score")
    if raw is None:
        raw = result.get("score")
    return Decimal(str(0 if raw is None else raw))


def _published_weak_points(results, previous):
    """Aggregate each lost question once using its final score."""
    inferred_tags = {}
    for point in previous:
        tag = (point.get("tag") or "").strip()
        if tag:
            for question_no in point.get("question_nos") or []:
                inferred_tags.setdefault(question_no, tag)

    groups = {}
    resolved_tags = {}
    lost_questions = 0
    for result in results:
        question_no = result["question_no"]
        official_tag = (result.get("knowledge_tag") or "").strip()
        tag = official_tag or inferred_tags.get(question_no) or f"第{question_no}题"
        group = groups.setdefault(tag, {
            "tag": tag, "wrong_count": 0, "total_count": 0, "question_nos": [],
            "suggestion": (
                f"建议结合参考答案复盘 {tag} 相关失分题。"
                if official_tag or question_no in inferred_tags
                else f"建议对照参考答案复盘第{question_no}题的失分原因。"
            ),
        })
        group["total_count"] += 1
        score = _safe_score(result)
        if score < Decimal(str(result["full_score"])):
            group["wrong_count"] += 1
            group["question_nos"].append(question_no)
            resolved_tags[question_no] = tag
            lost_questions += 1

    if not lost_questions:
        return [], "按最终成绩统计，本次试卷没有失分题。", resolved_tags

    points = sorted(
        (point for point in groups.values() if point["wrong_count"]),
        key=lambda point: -point["wrong_count"],
    )
    return points, f"按最终成绩统计，共有 {lost_questions} 道失分题。请结合逐题评语复习。", resolved_tags


async def publish_results(state: ExamState, session: AsyncSession) -> dict:
    """在调用方事务内写入逐题结果并发布成绩。"""
    final_results = state.get("final_results", [])
    submission_id = state["submission_id"]
    teacher_id    = state.get("teacher_decision", {}).get("teacher_id", "") or None
    weak_points, weak_points_summary, resolved_tags = _published_weak_points(
        final_results, state.get("weak_points") or [],
    )
    total_final = Decimal(0)

    # ── 逐题写入 exam_reviews ─────────────────────────
    for r in final_results:
        final_score = _safe_score(r)
        teacher_score = r.get("teacher_score")
        total_final += final_score
        effective_tag = (r.get("knowledge_tag") or "").strip() or resolved_tags.get(r["question_no"], "")
        # 先删后插：避免重复发布时产生重复记录
        await session.execute(
            text("""
                DELETE FROM exam_reviews
                WHERE submission_id = :submission_id
                  AND question_id   = :question_id
            """),
            {"submission_id": submission_id, "question_id": r["question_id"]},
        )
        await session.execute(
            text("""
                INSERT INTO exam_reviews (
                    id, submission_id, question_id, question_type,
                    knowledge_tag, student_answer,
                    ai_score, ai_feedback, ai_raw_result,
                    teacher_score, teacher_comment, final_score,
                    needs_review, reviewed_by, reviewed_at
                ) VALUES (
                    :id, :submission_id, :question_id, :question_type,
                    :knowledge_tag, :student_answer,
                    :ai_score, :ai_feedback, :ai_raw_result,
                    :teacher_score, :teacher_comment, :final_score,
                    :needs_review, :reviewed_by, NOW()
                )
            """),
            {
                "id":              str(uuid.uuid4()),
                "submission_id":   submission_id,
                "question_id":     r["question_id"],
                "question_type":   r["question_type"],
                "knowledge_tag":   effective_tag[:128],
                "student_answer":  r.get("student_answer", ""),
                "ai_score":        r.get("score", 0),
                "ai_feedback":     r.get("ai_feedback", ""),
                "ai_raw_result":   json.dumps(r),           # 完整原始结果存 JSON
                "teacher_score":   Decimal(str(teacher_score)) if teacher_score is not None else None,
                "teacher_comment": r.get("teacher_comment"),
                "final_score":     final_score,
                "needs_review":    r.get("needs_review", False),
                "reviewed_by":     teacher_id,
            },
        )

    # ── 更新提交状态为已发布 ─────────────────────────
    await session.execute(
        text("""
            UPDATE exam_submissions
            SET status               = 'published',
                published_at         = NOW(),
                updated_at           = NOW(),
                weak_points          = :weak_points,
                weak_points_summary  = :weak_points_summary,
                pending_review_data   = NULL
            WHERE id = :submission_id
        """),
        {
            "submission_id":       submission_id,
            "weak_points":         json.dumps(weak_points),
            "weak_points_summary": weak_points_summary,
        },
    )

    full_score  = sum(r.get("full_score", 0) for r in final_results)

    logger.info(
        "publish_results.done",
        submission_id=submission_id,
        final_score=float(total_final),
        weak_points_count=len(weak_points),
    )

    # structured_output 供 API 层直接返回给教师确认接口
    return {
        "published": True,
        "structured_output": {
            "submission_id":       submission_id,
            "final_score":         float(total_final),
            "full_score":          full_score,
            "score_rate":          float(round(total_final / full_score, 4)) if full_score else 0,
            "weak_points":         weak_points,
            "weak_points_summary": weak_points_summary,
            "published":           True,
        },
    }
