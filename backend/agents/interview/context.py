import asyncio
import json
import uuid

from sqlalchemy import text

from backend.agents.interview.state import InterviewState, InterviewStage, AnswerQuality
from backend.core.memory import build_thread_id
from backend.core.logger import get_logger
from backend.agents.interview.stages import DEFAULT_MAX_TURNS, InterviewTurnUnavailable


logger = get_logger(__name__)


async def load_context(state: InterviewState, session_factory, generate_questions) -> dict:
    """
    上下文加载节点（每轮第一个执行）。

    读取 state：
        student_id / session_id        定位会话（拼 thread_id）
        total_turn_count               判断是否首轮（==0 即首轮）
        resume_review_id               首轮用它读简历联动数据（可为空）
        target_position                首轮用它生成/查询题库
        resume_projects / resume_skills 首轮的兜底初始值
    返回（合并进 state）：
        首轮：current_stage / 各计数 / question_bank / resume_projects / resume_skills
              / existing_summary 等一整套初始化
        非首轮：刷新 existing_summary，核验题库快照中的题目归属

    每轮都执行：加载历史摘要（from DB）。
    首轮额外执行：初始化 State、加载简历联动数据、从题库拉题。
    """
    student_id = state.get("student_id") or ""       # 取学员 ID
    tenant_id = state.get("tenant_id")
    session_id = state.get("session_id") or ""       # 取会话 ID
    if not student_id or not session_id:             # 缺 ID 无法定位会话 → 返回空
        logger.error("load_context.missing_ids", state_keys=list(state.keys()))
        return {}
    thread_id = build_thread_id(student_id, session_id)  # 拼 thread_id（摘要表/检查点的 key）

    is_first_turn = state.get("total_turn_count", 0) == 0  # 总轮数为 0 = 首轮
    updates: dict = {}                               # 收集要写回 state 的更新

    # ── 内部查询函数（各自独立 session，可并行执行）──────────

    async def _fetch_resume(resume_review_id: str) -> dict:
        # 按 resume_review_id 从 resume_reviews 表读取简历结构化数据
        try:
            async with session_factory() as s:     # 独立 DB 会话
                result = await s.execute(
                    text("SELECT structured_data FROM resume_reviews WHERE id = :id AND student_id = :sid AND tenant_id = :tenant"),
                    {"id": resume_review_id, "sid": student_id, "tenant": tenant_id},
                )
                row = result.mappings().fetchone()
            if row and row["structured_data"]:       # 读到数据
                structured = (                       # structured_data 可能已是 dict 或 JSON 字符串
                    row["structured_data"]
                    if isinstance(row["structured_data"], dict)
                    else json.loads(row["structured_data"])
                )
                return {                             # 只取项目和技能两项
                    "resume_projects": structured.get("projects", []),
                    "resume_skills":   structured.get("skills_list", []),
                }
        except Exception as e:                       # 读失败不影响面试，记日志返回空
            logger.warning("load_context.resume_load_failed", error=str(e))
        return {}

    async def _fetch_questions(target: str) -> list:
        if not tenant_id:
            return []
        # general 也是租户内的通用题。
        try:
            async with session_factory() as s:
                result = await s.execute(
                    text("""
                        SELECT id, content, difficulty, tags
                        FROM interview_questions
                        WHERE tenant_id = :tenant
                          AND (target_position = :target OR target_position = 'general')
                          AND is_active = TRUE
                        ORDER BY
                            CASE difficulty
                                WHEN 'medium' THEN 1
                                WHEN 'easy'   THEN 2
                                ELSE 3
                            END,
                            RANDOM()
                        LIMIT 20
                    """),
                    {"target": target, "tenant": tenant_id},
                )
                rows = result.mappings().all()
            return [                                 # 规整成统一题目结构
                {
                    "id":         str(r["id"]),
                    "content":    r["content"],
                    "difficulty": r["difficulty"],
                    "tags":       r["tags"] if isinstance(r["tags"], list) else (r["tags"] or []),
                    "asked":      False,             # 初始都没问过
                }
                for r in rows
            ]
        except Exception as e:
            logger.warning("load_context.question_bank_failed", error=str(e))
            return []

    async def _filter_stored_questions() -> dict:
        # 旧会话在题库未隔离时保存的快照可能混有其他租户题目。
        bank = state.get("question_bank") or []
        current = state.get("current_question")
        candidate_ids = set()
        for question in bank + ([current] if current else []):
            try:
                candidate_ids.add(uuid.UUID(str(question.get("id"))))
            except ValueError:
                continue  # 模型题用 llm_N，项目题无题库 ID。

        allowed_ids = set()
        if candidate_ids and tenant_id:
            try:
                async with session_factory() as s:
                    rows = await s.execute(text("""
                        SELECT id FROM interview_questions
                        WHERE tenant_id = :tenant AND id = ANY(CAST(:ids AS uuid[]))
                    """), {"tenant": tenant_id, "ids": list(candidate_ids)})
                    allowed_ids = {str(question_id) for question_id in rows.scalars()}
            except Exception as exc:
                logger.warning("load_context.question_ownership_check_failed", exc_info=True)
                raise InterviewTurnUnavailable("暂时无法核验题库，请重试") from exc

        def _allowed(question: dict) -> bool:
            question_id = str(question.get("id") or "")
            return question_id in allowed_ids or (
                question_id.startswith("llm_") and question_id[4:].isdigit()
            )

        approved_bank = [question for question in bank if _allowed(question)]
        filtered = {"question_bank": approved_bank}
        if current and not (_allowed(current) or (not current.get("id") and current.get("project_name"))):
            filtered.update(current_question=None, followup_count=0)
        return filtered

    async def _fetch_summary() -> str | None:
        if state.get("persisted_by_api"):
            return state.get("existing_summary")
        # 读历史对话摘要（长对话压缩后存在 interview_sessions.summary）
        try:
            async with session_factory() as s:
                result = await s.execute(
                    text("SELECT summary FROM interview_sessions WHERE thread_id = :tid"),
                    {"tid": thread_id},
                )
                row = result.mappings().fetchone()
            return row["summary"] if row else None
        except Exception as e:
            logger.warning("load_context.summary_load_failed", error=str(e))
            return None

    # ── 并行执行所有查询 ─────────────────────────────────────
    if is_first_turn:                                # 首轮：完整初始化
        updates.update({                             # 一次性写入所有起始字段
            "current_stage":       InterviewStage.WARMUP.value,   # 起始阶段 = 热身
            "stage_turn_count":    0,                # 当前阶段轮数清零
            "total_turn_count":    0,                # 总轮数清零
            "followup_count":      0,                # 追问次数清零
            "projects_asked":      [],               # 已深挖项目清空
            "last_answer_quality": AnswerQuality.ADEQUATE.value,  # 上轮质量给中性初值
            "current_question":    None,
            "max_turns":           DEFAULT_MAX_TURNS,# 轮数上限 40
            "report":              None,             # 报告未生成
            "should_summarize":    False,            # 暂不压缩
            "resume_projects":     state.get("resume_projects") or [],  # 简历项目兜底空
            "resume_skills":       state.get("resume_skills") or [],    # 简历技能兜底空
        })

        resume_review_id = state.get("resume_review_id")  # 简历联动 ID（可能为空）
        target = state.get("target_position", "")         # 目标岗位

        async def _noop_resume():                    # 没有简历 ID 时的占位协程（返回空）
            return {}

        # 四路 I/O 各起一个协程：简历 / DB题库 / LLM出题 / 历史摘要
        resume_coro    = _fetch_resume(resume_review_id) if resume_review_id else _noop_resume()
        questions_coro = _fetch_questions(target)
        llm_q_coro     = generate_questions(target)
        summary_coro   = _fetch_summary()

        import asyncio
        # gather 同时发起四路 I/O、并行等待全部完成
        resume_data, db_questions, llm_questions, existing_summary = await asyncio.gather(
            resume_coro, questions_coro, llm_q_coro, summary_coro
        )

        # LLM 生成题优先（岗位精准），DB 题兜底/补充
        if llm_questions:
            question_bank = llm_questions + (db_questions if db_questions else [])  # LLM 题在前，DB 题补后
        else:
            question_bank = db_questions             # LLM 出题失败 → 纯用 DB 题

        if resume_data:                              # 读到了简历联动数据
            updates["resume_projects"] = resume_data.get("resume_projects", [])
            updates["resume_skills"]   = resume_data.get("resume_skills", [])
            logger.info("load_context.resume_loaded", projects=len(updates["resume_projects"]))

        updates["question_bank"]    = question_bank  # 写入题库
        updates["existing_summary"] = existing_summary  # 写入历史摘要
        logger.info("load_context.question_bank_loaded", count=len(question_bank))
    else:
        updates["existing_summary"] = await _fetch_summary()
        updates.update(await _filter_stored_questions())

    return updates                                   # 返回更新，写回 state
