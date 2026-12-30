"""Write final reports and summaries for the interview graph."""

import json
import uuid

from sqlalchemy import text

from backend.agents.interview.state import InterviewState
from backend.core.memory import build_thread_id, compress_to_summary
from backend.core.logger import get_logger
from backend.dependencies import AsyncSessionLocal


logger = get_logger(__name__)


async def save_report_node(state: InterviewState) -> dict:
    """
    将 InterviewReport 写入 interview_sessions，更新 status=finished。

    读取 state：
        student_id / session_id  拼 thread_id 定位会话行
        report                   7.9 生成的报告 dict
    返回：{}（不改 state，只落库）
    """
    if state.get("persisted_by_api"):
        return {}

    thread_id = build_thread_id(state["student_id"], state["session_id"])  # 定位会话的 key
    report    = state.get("report", {})                  # 取报告 dict

    async with AsyncSessionLocal() as session:           # 开异步 DB 会话
        try:
            await session.execute(                       # UPDATE（行已在 POST /sessions 插过）
                text("""
                    UPDATE interview_sessions
                    SET report        = :report,
                        overall_score = :overall_score,
                        status        = 'finished',
                        finished_at   = NOW(),
                        updated_at    = NOW()
                    WHERE thread_id = :thread_id
                """),
                {
                    "report":        json.dumps(report, ensure_ascii=False),  # dict→JSON 字符串（中文不转义）
                    "overall_score": report.get("overall_score", 0),          # 综合分单独存一列
                    "thread_id":     thread_id,
                },
            )
            await session.commit()                       # 提交
            logger.info("save_report.done", thread_id=thread_id)
        except Exception as e:                           # 失败回滚 + 记日志（不抛，不阻断流程）
            await session.rollback()
            logger.error("save_report.db_failed", error=str(e))

    return {}

async def save_memory_node(state: InterviewState) -> dict:
    """
    按需触发摘要压缩，将最新摘要 UPSERT 到 interview_sessions。

    读取 state：
        messages / student_id / session_id / tenant_id / target_position / resume_review_id
        existing_summary   现有摘要（压缩时与之合并）
        should_summarize   是否触发压缩
    返回：{}（不改 state，只落库）

    ON CONFLICT (thread_id) 需要表上有 UNIQUE(thread_id) 约束。
    """
    messages   = state.get("messages", [])               # 对话历史
    student_id = state["student_id"]                     # 学员 ID
    session_id = state["session_id"]                     # 会话 ID
    tenant_id  = state["tenant_id"]                      # 租户 ID
    thread_id  = build_thread_id(student_id, session_id) # 定位 key
    summary    = state.get("existing_summary")           # 现有摘要

    # 按需压缩：should_summarize 为 True 时调 LLM 把对话压成新摘要
    if state.get("should_summarize", False):
        try:
            summary = await compress_to_summary(messages, summary)  # 与旧摘要合并压缩
        except Exception as e:
            logger.warning("save_memory.compress_failed", error=str(e))

    if state.get("persisted_by_api"):
        return {"existing_summary": summary}

    async with AsyncSessionLocal() as session:           # 开异步 DB 会话
        try:
            await session.execute(                       # UPSERT：存在则更新摘要，不存在则插入
                text("""
                    INSERT INTO interview_sessions
                        (id, tenant_id, student_id, session_id, thread_id,
                         target_position, resume_review_id, summary, status)
                    VALUES
                        (:id, :tenant_id, :student_id, :session_id, :thread_id,
                         :target_position, :resume_review_id, :summary, 'in_progress')
                    ON CONFLICT (thread_id) DO UPDATE
                        SET summary    = EXCLUDED.summary,
                            updated_at = NOW()
                """),
                {
                    "id":               str(uuid.uuid4()),              # 插入时的新主键
                    "tenant_id":        tenant_id,
                    "student_id":       student_id,
                    "session_id":       session_id,
                    "thread_id":        thread_id,
                    "target_position":  state.get("target_position", ""),
                    "resume_review_id": state.get("resume_review_id"),
                    "summary":          summary,                        # 最新摘要
                },
            )
            await session.commit()                       # 提交
        except Exception as e:                           # 失败回滚 + 记日志
            await session.rollback()
            logger.warning("save_memory.db_failed", error=str(e))

    return {}
