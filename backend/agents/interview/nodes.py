"""LLM-backed interview nodes and graph entry points."""

import asyncio
import json

from langchain_core.messages import HumanMessage, AIMessage, SystemMessage
from sqlalchemy import text

from backend.agents.interview.state import InterviewState, InterviewStage, AnswerQuality, InterviewReport
from backend.agents.interview.prompts import (
    SYSTEM_PROMPT,
    WARMUP_PROMPT,
    INTRO_EVAL_TECH_FIRST_PROMPT,
    TECH_BASE_PROMPT,
    PROJECT_PROMPT,
    CLOSING_PROMPT,
    STAGE_TRANSITION_PROMPTS,
    EVALUATE_ANSWER_PROMPT,
    EVALUATE_THINK_PROMPT,
    GENERATE_REPORT_PROMPT,
    TECH_BASE_GENERATE_PROMPT,
)
from backend.core.llm_factory import get_llm, get_structured_llm
from backend.core.memory import should_trigger_summary, trim_messages_to_window
from backend.core.logger import get_logger
from backend.dependencies import AsyncSessionLocal
from backend.agents.interview.context import load_context
from backend.agents.interview.stages import (
    InterviewTurnUnavailable,
    check_stage_node,
    _check_advance_condition,
    _next_stage,
    _is_no_answer,
    _msg_text,
    _get_last_student_answer,
)
from backend.agents.interview.evidence import (
    _report_evidence,
    _grounded_report,
    _assessment_basis,
    _unscored_summary,
)
from backend.agents.interview.persistence import save_report_node, save_memory_node


logger = get_logger(__name__)


MAX_FOLLOWUP_PER_QUESTION = 2            # 同一道题最多追问几次


async def _generate_questions_by_llm(target_position: str, count: int = 8) -> list:
    """
    根据目标岗位用 LLM 动态生成技术面试题，作为 DB 题库的替代/补充。

    参数：target_position（岗位，决定出题方向）、count（题数，默认 8）
    返回：题目字典列表，每项 = {id, content, difficulty, tags, asked}；失败返回 []。
    """
    try:                                            # 出题失败不应让整个加载崩，包 try
        llm = get_llm("interview", temperature=0.3) # 取模型（温度 0.3，出题略有多样性）
        prompt = TECH_BASE_GENERATE_PROMPT.format(  # 拼出题 Prompt
            position=target_position,               # 填岗位
            count=count,                            # 填题数
        )
        response = await llm.ainvoke([HumanMessage(content=prompt)])  # 调大模型
        text = _msg_text(response).strip()          # 安全取出回复文本

        # 兼容 LLM 有时用 ```json ... ``` 包裹输出：把里面以 [ 开头的那段抠出来
        if "```" in text:
            parts = text.split("```")               # 按围栏切开
            for part in parts:
                stripped = part.strip()
                if stripped.startswith("json"):     # 去掉可能的 "json" 语言标记
                    stripped = stripped[4:].strip()
                if stripped.startswith("["):        # 找到以 [ 开头的题目数组
                    text = stripped
                    break

        questions_raw = json.loads(text)            # 解析成 Python 列表
        result = []                                 # 收集规整后的题目
        for i, q in enumerate(questions_raw):       # 逐题处理
            if not isinstance(q, dict) or not q.get("content"):  # 跳过格式不对/无题干的
                continue
            result.append({                         # 规整成统一结构
                "id":         f"llm_{i}",           # LLM 题用 llm_0/llm_1... 当 id
                "content":    q["content"],         # 题干
                "difficulty": q.get("difficulty", "medium"),     # 难度（缺省 medium）
                "tags":       q.get("tags", [target_position]),  # 标签（缺省用岗位名）
                "asked":      False,                # 初始都没问过
            })
        logger.info("generate_questions_llm.done", count=len(result), position=target_position)
        return result                               # 返回题库
    except Exception as e:                          # 出题失败（LLM 报错/JSON 解析失败等）
        logger.warning("generate_questions_llm.failed", error=str(e))
        return []                                   # 返回空，让 load_context 降级到纯 DB 题库


async def load_context_node(state: InterviewState) -> dict:
    return await load_context(state, AsyncSessionLocal, _generate_questions_by_llm)


async def evaluate_answer_node(state: InterviewState) -> dict:
    """
    评估学员上一轮回答质量（EXCELLENT / ADEQUATE / WEAK / NO_ANSWER）。

    读取 state：
        total_turn_count / current_stage  判断是否跳过评估
        messages                          取学员最后一条回答
        current_question                  取当前题干（评估时作上下文）
        stage_turn_count                  用于 +1
    返回（写回 state）：
        last_answer_quality  本轮质量标签（给 generate_response 决定追问/换题）
        total_turn_count / stage_turn_count  各 +1（轮次真实发生）

    首轮和热身阶段不评估，直接返回 ADEQUATE。
    """
    total_turns   = state.get("total_turn_count", 0)    # 当前总轮数
    current_stage = state.get("current_stage", InterviewStage.WARMUP.value)  # 当前阶段
    messages      = state.get("messages", [])           # 对话消息

    question_text = state.get("answer_question", "")
    if not question_text:
        return {
            "last_answer_quality": AnswerQuality.ADEQUATE.value,    # 默认质量
            "total_turn_count":    total_turns + 1,                # 总轮数 +1
            "stage_turn_count":    state.get("stage_turn_count", 0) + 1,  # 阶段轮数 +1
        }
    student_answer = _get_last_student_answer(messages)   # 取学员最后一条回答文本

    # 明确未作答：空回答，或直说"不知道/不清楚/没学过" → 直接 NO_ANSWER，省一次 LLM
    if _is_no_answer(student_answer):
        return {
            "last_answer_quality": AnswerQuality.NO_ANSWER.value,  # 标记未作答
            "excluded_replies": state.get("excluded_replies", 0) + 1,
            "total_turn_count":    total_turns + 1,               # 计数照常 +1
            "stage_turn_count":    state.get("stage_turn_count", 0) + 1,
        }

    answer_text   = student_answer[:800]                  # 回答截断到 800 字，控制 token
    valid_answers = state.get("valid_answers") or []
    observations = state.get("answer_observations") or {}
    excluded = state.get("excluded_replies", 0)

    # ── 第一步：Think Tool 推理分析（不约束格式，让 LLM 写判断依据）──
    reasoning_trace = ""
    try:
        think_prompt = EVALUATE_THINK_PROMPT.format(      # 拼推理 Prompt
            question=question_text[-1200:],
            answer=answer_text,
        )
        think_llm  = get_llm("qa", temperature=0)         # 取模型（温度0，评估要稳定）
        think_resp = await think_llm.ainvoke([HumanMessage(content=think_prompt)])  # 调 LLM 推理
        reasoning_trace = _msg_text(think_resp).strip()   # 取出推理文本（"内心独白"）
        logger.debug("evaluate_think.done", stage=current_stage)
    except Exception as e:                                # 推理失败不致命，继续走主评估
        logger.warning("evaluate_think.failed", error=str(e))

    # ── 第二步：主评估，把第一步的推理结论注入 prompt 末尾 ───────
    think_context = (
        f"\n\n【评估前分析】\n{reasoning_trace}" if reasoning_trace else ""  # 有推理才追加
    )
    prompt = EVALUATE_ANSWER_PROMPT.format(               # 拼主评估 Prompt
        question=question_text[-1200:],
        answer=answer_text,
    ) + think_context                                     # 末尾接上推理依据

    try:
        llm = get_llm("qa", temperature=0)                # 同样温度0
        response = await llm.ainvoke([HumanMessage(content=prompt)])  # 调 LLM 打标签
        quality_str = _msg_text(response).strip(" \t\r\n.。`*\"").lower()
        quality = {
            "优秀": "excellent", "基本达到": "adequate", "较弱": "weak", "未作答": "no_answer",
        }.get(quality_str, quality_str)
        if quality not in {item.value for item in AnswerQuality}:
            raise ValueError("invalid answer quality")
        if quality != AnswerQuality.NO_ANSWER.value:
            valid_answers = [*valid_answers, {"question": question_text[-1200:], "answer": answer_text}]
            observations = {
                **observations,
                str(len(valid_answers)): {
                    "stage": state.get("answer_stage", current_stage), "quality": quality,
                    "followup": state.get("answer_followup", False),
                },
            }
        else:
            excluded += 1
    except Exception as e:
        logger.warning("evaluate_answer.failed", error=str(e))
        raise InterviewTurnUnavailable("本轮作答暂未完成评估，请重试") from e

    logger.info(
        "evaluate_answer.done",
        stage=current_stage,
        quality=quality,
        total_turns=total_turns + 1,
    )

    return {
        "valid_answers": valid_answers,
        "answer_observations": observations,
        "excluded_replies": excluded,
        "last_answer_quality": quality,                   # 本轮质量标签
        "total_turn_count":    total_turns + 1,           # 总轮数 +1
        "stage_turn_count":    state.get("stage_turn_count", 0) + 1,  # 阶段轮数 +1
    }


async def generate_response_node(state: InterviewState) -> dict:
    """
    分派主函数：根据当前阶段调用对应子函数生成面试官回应。

    读取 state：
        current_stage    决定分派到哪个 _respond_*
        stage_turn_count 判断是否刚切换阶段（==1 → 插过渡语）
        messages         传给子函数 + 判断是否触发摘要
    返回（写回 state）：
        messages          面试官这一轮的回复（AIMessage）
        should_summarize  本轮是否要触发摘要压缩
        以及各 _respond_* 子函数返回的字段（如 current_question / projects_asked / followup_count）

    PROJECT/CLOSING 阶段刚切换时（stage_turns==1）插入静态过渡语；
    TECH_BASE 的过渡（介绍评价+第一题）由 _respond_tech_base 内部处理。
    """
    current_stage = state.get("current_stage", InterviewStage.WARMUP.value)  # 当前阶段
    stage_turns   = state.get("stage_turn_count", 0)    # 当前阶段轮数
    messages      = state.get("messages", [])           # 对话消息

    # 阶段刚切换时（stage_turns==1）插入静态过渡语；只 PROJECT 和 CLOSING 用
    transition_prefix = ""
    if stage_turns == 1 and current_stage not in (
        InterviewStage.WARMUP.value, InterviewStage.TECH_BASE.value
    ):
        transition_prefix = STAGE_TRANSITION_PROMPTS.get(current_stage, "")  # 取该阶段过渡语

    # 按阶段分派到对应子函数，各自返回 (回复文本, 要写回的 updates)
    if current_stage == InterviewStage.WARMUP.value:
        response_text, updates = await _respond_warmup(state)
    elif current_stage == InterviewStage.TECH_BASE.value:
        response_text, updates = await _respond_tech_base(state)
    elif current_stage == InterviewStage.PROJECT.value:
        response_text, updates = await _respond_project(state)
    elif current_stage == InterviewStage.CLOSING.value:
        response_text, updates = await _respond_closing(state)
    else:                                               # FINISHED 等：兜底文案
        response_text = "感谢您参加本次模拟面试，请稍等，正在生成评估报告..."
        updates = {}

    if transition_prefix:                               # 有过渡语就拼到回复开头
        response_text = transition_prefix + "\n\n" + response_text

    updates["messages"]         = [AIMessage(content=response_text)]  # 面试官回复（追加进 messages）
    active_question = updates.get("current_question", state.get("current_question"))
    updates["question_prompted"] = bool(response_text.strip()) and (
        current_stage == InterviewStage.PROJECT.value
        or (current_stage == InterviewStage.TECH_BASE.value and bool(active_question))
    )
    updates["should_summarize"] = should_trigger_summary(messages)   # 判断是否该压缩摘要

    logger.info(
        "generate_response.done",
        stage=current_stage,
        response_length=len(response_text),
    )

    return updates                                      # 返回更新，写回 state


def _build_system_with_summary(state: InterviewState) -> str:
    """构建包含历史摘要的 System Prompt（有摘要就追加，让面试官"记得"早前对话）。"""
    position = state.get("target_position", "软件工程师")  # 岗位
    system   = SYSTEM_PROMPT.format(position=position)    # 渲染系统提示词
    summary  = state.get("existing_summary")              # 历史摘要（可能为空）
    if summary:                                           # 有摘要才追加
        system += f"\n\n【学员面试历史摘要】\n{summary}"
    return system


def _build_messages(
    system: str,            # System Prompt 文本
    history: list,          # 完整对话历史
    current_prompt: str,    # 本轮要让 LLM 做的"任务描述"
    window: int = 10,       # 滑动窗口大小（保留最近几条历史）
) -> list:
    """
    构建发送给 LLM 的消息列表：
        [SystemMessage] + 滑动窗口历史（排除最后一条学员消息）+ current_prompt
    """
    result = [SystemMessage(content=system)]             # 第一条永远是 System
    # history[:-1] 排除最后一条学员消息（它已在 evaluate_answer 处理过，且 current_prompt 已涵盖）
    windowed = trim_messages_to_window(history[:-1], window_size=window)  # 截取最近 window 条
    for msg in windowed:
        if not isinstance(msg, SystemMessage):           # 跳过历史里的 System（避免重复）
            result.append(msg)
    result.append(HumanMessage(content=current_prompt))  # 末尾追加本轮任务描述
    return result

async def _respond_warmup(state: InterviewState) -> tuple[str, dict]:
    """破冰热身阶段：只生成欢迎开场白，邀请自我介绍（WARMUP 仅 1 轮）。"""
    messages = state.get("messages", [])                 # 对话历史
    position = state.get("target_position", "软件工程师") # 岗位
    system   = _build_system_with_summary(state)         # 带摘要的 System Prompt

    prompt = WARMUP_PROMPT["opening"].format(position=position)  # 开场白 Prompt
    llm = get_llm("interview", temperature=0.7)          # 温度0.7，开场白更自然
    response = await llm.ainvoke(_build_messages(system, messages, prompt, window=4))  # 调 LLM
    return _msg_text(response).strip(), {}               # 返回(回复文本, 空updates)

async def _respond_tech_base(state: InterviewState) -> tuple[str, dict]:
    """
    技术基础阶段：出题或追问。

    读取 state：
        last_answer_quality  上轮质量（EXCELLENT 才追问）
        followup_count       当前题已追问次数（上限 2）
        current_question     当前题（None 表示要出新题）
        question_bank        题库（按 asked 标记选下一题）
        stage_turn_count     ==1 表示刚从 WARMUP 切来
        target_position      岗位
    返回 (回复文本, updates)，updates 可能含：
        question_bank（标记 asked）/ current_question / followup_count
    """
    messages       = state.get("messages", [])           # 对话历史
    quality        = state.get("last_answer_quality", AnswerQuality.ADEQUATE.value)  # 上轮质量
    followup_count = state.get("followup_count", 0)      # 当前题已追问次数
    current_q      = state.get("current_question")       # 当前题
    bank           = state.get("question_bank", [])      # 题库
    stage_turns    = state.get("stage_turn_count", 0)    # 本阶段轮数
    position       = state.get("target_position", "软件工程师")  # 岗位
    system         = _build_system_with_summary(state)   # 带摘要的 System Prompt
    updates: dict  = {}                                  # 收集要写回的字段

    # ── 路径1·特殊：刚从 WARMUP 推进而来（stage_turns==1，尚无 current_question）──
    if stage_turns == 1 and current_q is None:
        unasked = [q for q in bank if not q.get("asked", False)]  # 未问过的题
        if not unasked:                                  # 题库空：给一句兜底
            return ("感谢你的自我介绍！接下来我们开始技术基础环节。", {})

        first_q  = unasked[0]                            # 取第一道题
        new_bank = [                                     # 把这道题标记成 asked=True（生成新list）
            {**q, "asked": True} if q["id"] == first_q["id"] else q
            for q in bank
        ]
        updates["question_bank"]    = new_bank           # 写回更新后的题库
        updates["current_question"] = first_q            # 设为当前题
        updates["followup_count"]   = 0                  # 追问计数清零

        intro_text = _get_last_student_answer(messages)  # 学员的自我介绍文本
        prompt = INTRO_EVAL_TECH_FIRST_PROMPT.format(    # 过渡 Prompt：评价介绍 + 问第一题
            intro=intro_text[:500],
            position=position,
            first_question=first_q["content"],
        )
        llm = get_llm("interview", temperature=0.5)      # 温度0.5
        response = await llm.ainvoke(_build_messages(system, messages, prompt, window=4))
        return _msg_text(response).strip(), updates

    # ── 判断是否追问当前题：只有回答 EXCELLENT 且没追问满 2 次才追问 ──
    should_followup = (
        current_q is not None
        and followup_count < MAX_FOLLOWUP_PER_QUESTION
        and quality == AnswerQuality.EXCELLENT.value     # 技术环节门槛高：仅 EXCELLENT
    )

    if should_followup:                                  # 路径2·追问当前题
        tech_stack_str = ", ".join(current_q.get("tags", []))  # 把标签拼成技术栈串
        prompt = TECH_BASE_PROMPT["followup"].format(
            question=current_q["content"],
            answer=_get_last_student_answer(messages)[:600],
            quality=quality,
            tech_stack=tech_stack_str,
        )
        updates["followup_count"] = followup_count + 1   # 追问次数 +1
    else:                                                # 路径3·出下一道题
        unasked = [q for q in bank if not q.get("asked", False)]  # 未问过的题
        if not unasked:                                  # 题问完了 → 提示进入项目环节
            return (
                "好的，基础技术问题我们就聊到这里，接下来我想了解一下你的项目经历。",
                {"current_question": None},              # 清空当前题
            )

        next_q = unasked[0]                              # 取下一道题
        new_bank = [                                     # 标记成 asked=True
            {**q, "asked": True} if q["id"] == next_q["id"] else q
            for q in bank
        ]
        updates["question_bank"]    = new_bank           # 写回题库
        updates["current_question"] = next_q             # 设为当前题
        updates["followup_count"]   = 0                  # 追问计数清零

        prev_question = current_q["content"] if current_q else ""  # 上一题题干
        prev_answer   = _get_last_student_answer(messages)[:600]    # 上一题回答
        prompt = TECH_BASE_PROMPT["ask_with_feedback"].format(     # 反馈上题 + 问下题
            question=prev_question,
            answer=prev_answer,
            quality=quality,
            next_question=next_q["content"],
        )

    llm = get_llm("interview", temperature=0.4)          # 温度0.4
    response = await llm.ainvoke(_build_messages(system, messages, prompt, window=8))  # window=8
    return _msg_text(response).strip(), updates          # 返回(回复文本, updates)

async def _respond_project(state: InterviewState) -> tuple[str, dict]:
    """
    项目深挖阶段：基于简历项目针对性追问。

    读取 state：
        last_answer_quality  上轮质量（EXCELLENT 或 ADEQUATE 都可追问，门槛比技术环节低）
        followup_count       当前项目已追问次数（上限 2）
        resume_projects      简历项目列表
        projects_asked       已深挖过的项目名
        current_question     当前正在深挖的项目（动态构造的 dict）
        target_position      岗位
    返回 (回复文本, updates)，updates 可能含：
        followup_count / current_question / projects_asked
    """
    messages       = state.get("messages", [])           # 对话历史
    quality        = state.get("last_answer_quality", AnswerQuality.ADEQUATE.value)  # 上轮质量
    followup_count = state.get("followup_count", 0)      # 当前项目已追问次数
    projects       = state.get("resume_projects", [])    # 简历项目
    projects_asked = state.get("projects_asked", [])     # 已深挖的项目名
    current_q      = state.get("current_question")       # 当前项目（dict）
    position       = state.get("target_position", "工程师")  # 岗位
    system         = _build_system_with_summary(state)   # 带摘要的 System Prompt
    updates: dict  = {}                                  # 收集要写回的字段

    if projects:                                         # 有简历联动
        # 找下一个还没深挖过的项目
        next_project = None
        for p in projects:
            if p.get("name") not in projects_asked:
                next_project = p
                break

        # 项目环节追问门槛更低：EXCELLENT 或 ADEQUATE 均可追问
        should_followup = (
            current_q is not None
            and followup_count < MAX_FOLLOWUP_PER_QUESTION
            and quality in (AnswerQuality.EXCELLENT.value, AnswerQuality.ADEQUATE.value)
        )

        if should_followup:                              # 路径1·追问当前项目
            tech_stack_str = ", ".join(current_q.get("tech_stack", []))  # 技术栈串
            prompt = PROJECT_PROMPT["followup_with_feedback"].format(
                project_name=current_q.get("project_name", ""),
                question=current_q["content"],
                answer=_get_last_student_answer(messages)[:600],
                quality=quality,
                tech_stack=tech_stack_str,
                question_num=followup_count + 1,
            )
            updates["followup_count"] = followup_count + 1   # 追问次数 +1

        elif next_project:                               # 路径2·切到新项目，问第1问
            tech_stack_str = ", ".join(next_project.get("tech_stack", []))
            highlights_str = "\n".join(                  # 把亮点拼成多行
                f"- {h}" for h in next_project.get("highlights", [])
            ) or "（未提取到单独的量化亮点，请参考项目描述原文）"

            prompt = PROJECT_PROMPT["new_project"].format(
                project_name=next_project["name"],
                project_role=next_project.get("role") or "原文未提取到明确角色",
                tech_stack=tech_stack_str,
                highlights=highlights_str,
                description=next_project.get("description", "")[:200],
            )
            updates["current_question"] = {              # 动态构造当前项目 dict（非题库题）
                "content":      f"项目深挖：{next_project['name']}",
                "project_name": next_project["name"],
                "tech_stack":   next_project.get("tech_stack", []),
            }
            updates["projects_asked"] = projects_asked + [next_project["name"]]  # 记入已深挖
            updates["followup_count"] = 0                # 新项目追问计数清零

        else:                                            # 路径3·所有项目都深挖完 → 综合题
            prompt = PROJECT_PROMPT["synthesis"].format(position=position)
            updates["followup_count"] = 0

    else:                                                # 路径4·无简历联动
        # 基于学员自述出项目题（或架构设计题）
        prompt = PROJECT_PROMPT["no_resume"].format(
            position=position,
            answer=_get_last_student_answer(messages)[:400],
        )
        updates["followup_count"] = 0

    llm = get_llm("interview", temperature=0.5)          # 温度0.5
    response = await llm.ainvoke(_build_messages(system, messages, prompt, window=10))  # window=10
    return _msg_text(response).strip(), updates          # 返回(回复文本, updates)

async def _respond_closing(state: InterviewState) -> tuple[str, dict]:
    """
    反问收尾阶段：开放学员提问。

    读取 state：
        stage_turn_count  ≤1 发提问邀请，>1 回应学员的具体问题
        messages          取学员的提问
        target_position   回应时带上岗位上下文
    返回 (回复文本, {})——本阶段不更新状态字段。
    """
    messages    = state.get("messages", [])              # 对话历史
    stage_turns = state.get("stage_turn_count", 0)       # 本阶段轮数
    position    = state.get("target_position", "工程师")  # 岗位
    system      = _build_system_with_summary(state)      # 带摘要的 System Prompt

    if stage_turns <= 1:                                 # 刚进 CLOSING：邀请学员提问
        prompt = CLOSING_PROMPT["opening"]
    else:                                                # 学员已提问：回应其问题
        last_answer = _get_last_student_answer(messages) # 学员的提问
        prompt = CLOSING_PROMPT["respond_question"].format(
            question=last_answer[:300],
            position=position,
        )

    llm = get_llm("interview", temperature=0.6)          # 温度0.6，回应更灵活
    response = await llm.ainvoke(_build_messages(system, messages, prompt, window=4))  # window=4
    return _msg_text(response).strip(), {}               # 返回(回复文本, 空updates)


async def generate_report_node(state: InterviewState) -> dict:
    """
    基于已确认的技术或项目问答，生成五维度结构化评估报告。

    读取 state：
        valid_answers      已确认的技术或项目问答
        target_position    岗位
        total_turn_count   总轮数（写进 Prompt 和 structured_output）
        session_id         写进 structured_output
    返回（写回 state）：
        report             五维度报告 dict（给 save_report 存库）
        messages           面试结束通知（AIMessage）
        structured_output  给 API 层直接读的摘要数据
    """
    if state.get("answer_question"):
        # 达到轮数上限时，先核对刚提交的技术回答。
        state = {**state, **await evaluate_answer_node(state)}
    valid_answers = state.get("valid_answers") or []
    if not valid_answers:
        basis = _assessment_basis(state, [])
        message = "本次面试已结束。没有足够的技术或项目作答，暂未评估。" + _unscored_summary(basis)
        report = {
            "evaluation_status": "not_evaluated", "overall_score": None, "message": message,
            "dimensions": [], "strengths": [], "improvements": [],
            "assessment_basis": basis,
        }
        return {"report": report, "excluded_replies": basis["excluded_replies"],
                "messages": [AIMessage(content=message)],
                "structured_output": {"session_id": state.get("session_id"), "report": report,
                                      "total_turns": state.get("total_turn_count", 0)}}

    position  = state.get("target_position", "软件工程师") # 岗位

    evidence = _report_evidence(state)

    prompt = GENERATE_REPORT_PROMPT.format(              # 拼报告 Prompt（双层输入）
        position=position,
        history_summary="（只使用下列带有阶段标记的有效问答作为评分依据）",
        conversation="\n".join(
            f"第{pair['turn']}条有效作答（阶段 {pair.get('stage', '未记录')}，"
            f"追问 {'是' if pair.get('followup') else '否'}）\n"
            f"面试官：{pair['question']}\n学员：{pair['answer']}"
            for pair in evidence
        ),
        total_turns=len(evidence),
    )

    report_dict = None
    for attempt in range(2):                             # function_calling 偶发返回 None → 判空+重试
        try:
            structured_llm = get_structured_llm("interview", InterviewReport)
            result: InterviewReport = await structured_llm.ainvoke([
                SystemMessage(content=SYSTEM_PROMPT.format(position=position)),
                HumanMessage(content=prompt),
            ])
            if result is None or not result.dimensions:
                raise ValueError("structured output is missing report dimensions")
            if not 0 <= result.overall_score <= 100 or any(
                not 0 <= dimension.score <= 100 for dimension in result.dimensions
            ):
                raise ValueError("report scores must be between 0 and 100")
            report_dict = _grounded_report(result, state, evidence)
            break
        except Exception as e:
            if attempt == 0:
                logger.warning("generate_report.retry", error=str(e))
                await asyncio.sleep(1)
            else:
                logger.warning("generate_report.failed", error=str(e))

    if report_dict is None:
        raise InterviewTurnUnavailable("面试报告暂未生成，请重试")

    overall_score = report_dict["overall_score"]
    closing_message = (                                   # 拼面试结束通知（展示给前端）
        f"好的，本次模拟面试到这里就结束了，感谢你的参与！\n\n"
        f"下面是你的整体表现总结：\n\n"
        f"**综合评分：{overall_score} / 100**\n\n"
        f"详细的各维度分析和改进建议可以在面试记录中查看。"
    )

    logger.info(
        "generate_report.done",
        overall_score=overall_score,
        dimensions=len(report_dict.get("dimensions", [])),
    )

    return {
        "report":   report_dict,                          # 给 save_report 存库
        "valid_answers": valid_answers,
        "answer_observations": state.get("answer_observations") or {},
        "excluded_replies": state.get("excluded_replies", 0),
        "messages": [AIMessage(content=closing_message)], # 结束通知（追加进 messages）
        "structured_output": {                            # 给 API 层直接读的摘要
            "session_id":  state["session_id"],
            "report":      report_dict,
            "total_turns": state.get("total_turn_count", 0),
        },
    }
