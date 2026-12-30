"""Stage transitions, conversation text and answer checks."""

import re

from langchain_core.messages import HumanMessage, AIMessage
from langchain_core.messages import BaseMessage

from backend.agents.interview.state import InterviewState, InterviewStage
from backend.core.logger import get_logger


logger = get_logger(__name__)


DEFAULT_MAX_TURNS = 40                    # 一场面试的总轮数上限（兜底防止无限进行）


class InterviewTurnUnavailable(RuntimeError):
    """当前轮次暂时无法完成，调用方可重试。"""

# 各阶段「最少 / 最多」轮数（check_stage 使用）
STAGE_MIN_TURNS = {
    InterviewStage.WARMUP.value:    1,   # 热身至少 1 轮（自我介绍完即可推进）
    InterviewStage.TECH_BASE.value: 6,   # 技术环节至少 6 轮
    InterviewStage.PROJECT.value:   2,   # 项目环节至少 2 轮
    InterviewStage.CLOSING.value:   2,   # 反问环节至少 2 轮
}
STAGE_MAX_TURNS = {
    InterviewStage.WARMUP.value:    4,   # 热身最多 4 轮（避免卡住）
    InterviewStage.TECH_BASE.value: 12,  # 技术环节最多 12 轮
    InterviewStage.PROJECT.value:   14,  # 项目环节最多 14 轮
    InterviewStage.CLOSING.value:   4,   # 反问环节最多 4 轮
}


def _msg_text(msg: BaseMessage) -> str:
    """安全提取消息文本，兼容 str 和 list（多模态）content。"""
    content = msg.content                 # 取出消息内容（可能是 str 或 list）
    if isinstance(content, list):         # 多模态消息：content 是片段列表
        return "".join(                   # 把各片段的文本拼起来
            p.get("text", "") if isinstance(p, dict) else str(p)  # dict 取 text 字段，否则 str()
            for p in content
        )
    return str(content)                   # 普通字符串直接返回


async def check_stage_node(state: InterviewState) -> dict:
    """
    阶段推进节点（纯逻辑，不调 LLM）：判断当前阶段是否要推进 / 强制结束。

    读取 state：
        current_stage / stage_turn_count / total_turn_count / max_turns / messages
        （TECH_BASE 还看 question_bank，PROJECT 还看 resume_projects/projects_asked）
    返回（写回 state）：
        推进时：{current_stage: 新阶段, stage_turn_count:0, followup_count:0, current_question:None}
        不推进时只更新本轮作答对应的问题。

    阶段推进条件：
        WARMUP → TECH_BASE: turns >= 1（学员完成自我介绍）
        TECH_BASE → PROJECT: stage_turns >= 6 或题库问完
        PROJECT → CLOSING:   stage_turns >= 2 或项目全覆盖
        任意 → FINISHED(强制): total_turns >= max-2 或发送结束关键词
        CLOSING → FINISHED:  stage_turns >= 2
    """
    current_stage = state.get("current_stage", InterviewStage.WARMUP.value)  # 当前阶段
    stage_turns   = state.get("stage_turn_count", 0)    # 当前阶段已进行轮数
    total_turns   = state.get("total_turn_count", 0)    # 总轮数
    max_turns     = state.get("max_turns", DEFAULT_MAX_TURNS)  # 轮数上限
    messages      = state.get("messages", [])           # 对话消息列表

    # 已结束则不再处理（直接交给后面的条件路由去生成报告）
    if current_stage == InterviewStage.FINISHED.value:
        return {}

    # 从后往前找学员最后一条消息（用于检测"结束面试"关键词）
    latest_student_msg = ""
    for msg in reversed(messages):
        if isinstance(msg, HumanMessage):               # 找到第一条 Human 消息
            latest_student_msg = _msg_text(msg)
            break

    explicitly_ending = _is_end_request(latest_student_msg)
    previous_question = ""
    is_scored_stage = current_stage in (InterviewStage.TECH_BASE.value, InterviewStage.PROJECT.value)
    preceding = messages[-2] if len(messages) > 1 else None
    awaiting_answer = (is_scored_stage and state.get("question_prompted", True)
                       and isinstance(preceding, AIMessage))
    if not explicitly_ending and awaiting_answer and isinstance(messages[-1], HumanMessage):
        previous_question = _msg_text(preceding).strip()
    updates = {
        "answer_question": previous_question,
        "answer_stage": current_stage,
        "answer_followup": state.get("followup_count", 0) > 0,
        "pending_at_end": explicitly_ending and awaiting_answer,
    }

    is_forced_end = (
        total_turns >= max_turns - 2 or explicitly_ending
    )

    if is_forced_end:                                   # 触发强制结束
        logger.info("check_stage.forced_to_finished", reason="keyword_or_max_turns")
        return {**updates, "current_stage": InterviewStage.FINISHED.value}

    # CLOSING → FINISHED（反问环节满 2 轮就结束）
    if current_stage == InterviewStage.CLOSING.value:
        if stage_turns >= STAGE_MIN_TURNS[InterviewStage.CLOSING.value]:
            logger.info("check_stage.advance", from_stage="closing", to_stage="finished")
            return {**updates, "current_stage": InterviewStage.FINISHED.value}
        return updates

    # 常规阶段推进：取当前阶段的最小/最大轮数
    stage_min = STAGE_MIN_TURNS.get(current_stage, 2)   # 至少问几轮才允许推进
    stage_max = STAGE_MAX_TURNS.get(current_stage, 10)  # 问满几轮就强制推进

    should_advance = False
    if stage_turns >= stage_max:                        # 到上限 → 强制推进
        should_advance = True
    elif stage_turns >= stage_min:                      # 到下限 → 看是否满足内容条件
        should_advance = _check_advance_condition(current_stage, state, latest_student_msg)

    if should_advance:                                  # 决定推进
        next_stage = _next_stage(current_stage)         # 算出下一阶段
        logger.info("check_stage.advance", from_stage=current_stage, to_stage=next_stage)
        return {
            **updates,
            "current_stage":    next_stage,             # 切到新阶段
            "stage_turn_count": 0,                      # 新阶段轮数从 0 开始
            "followup_count":   0,                      # 追问计数清零
            "current_question": None,                   # 清掉当前题，让新阶段重新选题
        }

    return updates

def _check_advance_condition(stage: str, state: InterviewState, latest_msg: str) -> bool:
    """判断当前阶段「内容上」是否满足推进条件（轮数已达下限后才调用）。"""
    if stage == InterviewStage.WARMUP.value:
        # WARMUP min=1，学员发任意消息即视为完成自我介绍，立即推进
        return True

    if stage == InterviewStage.TECH_BASE.value:
        bank = state.get("question_bank", [])                       # 取题库
        asked_count = sum(1 for q in bank if q.get("asked", False)) # 数已问过的题
        return asked_count >= min(8, len(bank))   # 至少问过 8 道题（或题库全问完）

    if stage == InterviewStage.PROJECT.value:
        projects       = state.get("resume_projects", [])           # 简历项目
        projects_asked = state.get("projects_asked", [])            # 已深挖的项目名
        if not projects:
            return True   # 无简历项目，直接推进
        return len(projects_asked) >= len(projects)  # 所有项目都深挖过

    return False                                                    # 其它阶段不在这里判断


def _next_stage(current: str) -> str:
    """返回下一个阶段的枚举值字符串（按固定顺序往后走一格）。"""
    order = [                                                       # 阶段固定顺序
        InterviewStage.WARMUP.value,
        InterviewStage.TECH_BASE.value,
        InterviewStage.PROJECT.value,
        InterviewStage.CLOSING.value,
        InterviewStage.FINISHED.value,
    ]
    try:
        idx = order.index(current)                                 # 找当前阶段位置
        return order[idx + 1] if idx + 1 < len(order) else InterviewStage.FINISHED.value  # 下一个；到尾就 FINISHED
    except ValueError:                                             # current 不在表里（异常）
        return InterviewStage.CLOSING.value                        # 兜底切到 closing


def _get_last_student_answer(messages: list) -> str:
    """提取消息列表中最后一条学员（Human）消息的文本。"""
    for msg in reversed(messages):                                 # 从后往前找
        if isinstance(msg, HumanMessage):
            return _msg_text(msg)
    return ""                                                      # 没有学员消息就返回空串


def _is_end_request(message: str) -> bool:
    clauses = re.split(r"[，。！？、；,.!?;\n]+", message)
    if any(re.search(r"(?:不想|不要|不愿|暂不|别|没有要)(?:现在|就|马上)?结束", clause)
           or re.fullmatch(r"(?:我(?:想|要|希望)|请)?\s*继续(?:面试|回答|作答)(?:吧)?", clause.strip())
           for clause in clauses):
        return False
    return any(re.fullmatch(
        r"(?:我(?:想|要|希望)?|请(?:帮我)?|确认|我们(?:就)?)?\s*"
        r"(?:结束(?:本次|这次)?面试|不想继续(?:面试)?|面试结束|结束吧|到此为止)(?:吧|了)?",
        clause.strip(),
    ) for clause in clauses)


def _is_no_answer(message: str) -> bool:
    compact = re.sub(r"[\s，。！？、；,.!?;]+", "", message)
    # A complete skip request is a control message and carries no answer evidence.
    if re.fullmatch(
        r"(?:抱歉|不好意思|对不起)?(?:请(?:帮我)?|麻烦(?:你)?|我(?:想|要|希望)|可以)?"
        r"(?:先)?跳过(?:这(?:道)?题|本题|当前(?:这(?:道)?)?题)?"
        r"(?:吧|可以吗|好吗|吗)?(?:谢谢)?",
        compact,
    ):
        return True
    return not compact or bool(re.fullmatch(
        r"(?:抱歉|不好意思|对不起)?(?:我)?(?:真的|确实|不太|也)?"
        r"(?:不知道|不清楚|不了解|不会|没学过|没想出来|不记得|放弃(?:作答)?|跳过(?:这题)?|换(?:一|下)题|下[一]?题)"
        r"(?:这(?:道)?题|怎么答|了|吧|请(?:跳过|问下[一]?题)|跳过(?:这题)?|下一题(?:吧)?)?",
        compact,
    ))
