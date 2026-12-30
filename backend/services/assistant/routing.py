import re
from dataclasses import dataclass

from sqlalchemy import text
from langchain_core.messages import BaseMessage, HumanMessage, SystemMessage
from langchain_core.utils.json import parse_json_markdown

from backend.core.orchestrator import AgentType, ExecutionMode
from backend.core.llm_factory import ChatModelUnavailable, get_llm
from backend.core.logger import get_logger


logger = get_logger(__name__)


# ── Agent 中文名映射（路由卡片展示用）──────────────────────────
_AGENT_DISPLAY = {
    AgentType.QA:        "智能问答",
    AgentType.EXAM:      "试卷批改",
    AgentType.RESUME:    "简历审查",
    AgentType.INTERVIEW: "模拟面试",
}

# ── 非 QA 意图的引导消息和跳转路径 ─────────────────────────────
# exam/resume/interview 需要专门的页面（上传文件/选岗位），统一入口不直接执行，
# 而是返回引导卡片，让前端把用户导到对应功能页。
_GUIDANCE = {
    AgentType.EXAM: {
        "message": "检测到您需要进行试卷批改。请前往「试卷批改」页面上传 Word 格式答卷，AI 将自动完成三轨批改并分析知识薄弱点。",
        "action_label": "前往试卷批改",
        "action_url": "/exam",
    },
    AgentType.RESUME: {
        "message": "检测到您需要进行简历审查。请前往「简历审查」页面上传 PDF 格式简历，AI 将从六个维度进行评分并给出改进建议。",
        "action_label": "前往简历审查",
        "action_url": "/resume",
    },
    AgentType.INTERVIEW: {
        "message": "检测到您需要进行模拟面试。请前往「模拟面试」页面选择目标岗位和技术方向，AI 将进行技术原理与项目深挖双轨考察。",
        "action_label": "前往模拟面试",
        "action_url": "/interview",
    },
}


# ── 去除末尾标点空白，用于关键词精确比对 ──────────────────────────
_STRIP_TAIL_RE = re.compile(r"[\s!！?？。~～,.，。]+$")

# ── 类别一：问候（你好 / 在吗）────────────────────────────────────
_HELLO_KEYWORDS = frozenset([
    "你好", "您好", "hi", "hello", "hey", "哈喽", "嗨",
    "在吗", "在不在", "在线吗", "有人吗",
])

# ── 类别二：感谢（谢谢 / 辛苦了 / 太棒了）────────────────────────
_THANKS_KEYWORDS = frozenset([
    "谢谢", "感谢", "多谢", "谢了", "非常感谢", "万分感谢",
    "辛苦了", "辛苦", "麻烦了", "不好意思",
    "太棒了", "太好了", "厉害", "厉害了", "牛", "牛啊", "牛逼",
    "好的好的", "明白了", "懂了", "知道了", "收到",
])

# ── 类别三：道别（再见 / bye）──────────────────────────────────────
_BYE_KEYWORDS = frozenset([
    "再见", "拜拜", "拜", "88", "886", "bye", "goodbye", "byebye",
    "下次见", "下次再聊", "先走了", "先撤了", "溜了", "闪了",
])

# ── 类别四：身份询问（你是谁 / 介绍你自己）── 正则匹配 ──────────────
_IDENTITY_RE = re.compile(
    r"(你|您)(是谁|叫什么|的名字|是什么|是.*AI|是.*机器人|是.*助手)"
    r"|介绍.{0,4}(你自己|自己|一下)"
    r"|你是谁"
    r"|你叫(啥|什么名)",
    re.IGNORECASE,
)

# ── 类别五：功能询问（你能做什么 / 怎么用）── 正则匹配 ──────────────
_CAPABILITY_RE = re.compile(
    r"(你|您)(能|可以|会).{0,6}(做|帮|干)"
    r"|(你|您).{0,4}(功能|用途|能力|特点)"
    r"|怎么(用|使用)(你|您|这个)?"
    r"|(使用说明|帮助菜单|help|usage)"
    r"|你能帮(我|忙)吗",
    re.IGNORECASE,
)


# ── 多 Agent 能力说明（HELLO / IDENTITY / CAPABILITY 共享结尾）────
_MULTI_AGENT_TIP = (
    "- **多 Agent 协同**：描述综合需求（如「帮我准备求职」），"
    "AI 将自动串联简历审查 + 模拟面试两个 Agent 协同为您服务\n"
)

# ── 五类回复模板（节选问候，其余结构相同）──────────────────────────
_REPLY_HELLO = (
    "您好！我是 EduMesh AI 助手。\n\n"
    "我可以帮您：\n"
    "- **技术问答**：直接输入问题，我会从知识库中检索并解答\n"
    "- **试卷批改**：告诉我「我要提交试卷」，AI 完成三轨批改和知识薄弱点分析\n"
    "- **简历审查**：告诉我「帮我看看简历」，AI 给出六维度评分与改进建议\n"
    "- **模拟面试**：告诉我「我要模拟面试」，开启技术双轨考察\n"
    + _MULTI_AGENT_TIP
    + "\n请问有什么可以帮到您？"
)

_REPLY_THANKS = (
    "不客气，很高兴能帮到您！\n\n"
    "如果还有其他问题，随时告诉我，我随时在线。"
)

_REPLY_BYE = (
    "再见！希望今天的学习对您有所帮助，期待下次与您交流。\n\n"
    "祝您学习顺利！"
)

_REPLY_IDENTITY = (
    "我是 **EduMesh AI 助手**，面向教育培训机构的多 Agent 教学与就业赋能 SaaS 平台。\n\n"
    "我由多个专业 Agent 协同构成：\n"
    "- **智能问答 Agent**：基于 Hybrid RAG 知识库，7x24 即时解答技术问题\n"
    "- **试卷批改 Agent**：AI 三轨并行批改 + 知识薄弱点分析 + 教师复核\n"
    "- **简历审查 Agent**：六维度质量评审，提供原文定位的修改建议\n"
    "- **模拟面试 Agent**：技术原理 + 项目深挖双轨考察，生成结构化报告\n"
    "- **教研助手 Agent**：班级学情分析、薄弱点诊断与补学草稿生成\n"
    + _MULTI_AGENT_TIP
    + "\n有什么可以帮到您吗？"
)

_REPLY_CAPABILITY = (
    "我能为您提供以下功能：\n\n"
    "**单 Agent 直达**\n"
    "- 直接输入技术问题 → 智能问答（RAG 知识库检索）\n"
    "- 「提交试卷批改」 → 上传 Word 答卷，AI 完成批改并分析薄弱点\n"
    "- 「审查我的简历」 → 上传 PDF 简历，六维度评分 + 改进建议\n"
    "- 「开始模拟面试」 → 选择岗位方向，进入双轨面试考察\n\n"
    "**多 Agent 协同**\n"
    + _MULTI_AGENT_TIP
    + "\n直接告诉我您的需求，我会自动路由到最合适的 Agent。"
)

def _pre_filter(text: str) -> str | None:
    """
    规则前置拦截，返回模板回复字符串；无命中返回 None（继续正常路由）。
    五类社交/元场景均为零 Token 消耗（不调 LLM）。
    """
    t = text.strip()                                 # 去首尾空白
    t_lower = _STRIP_TAIL_RE.sub("", t.lower())      # 转小写 + 去末尾标点，得到比对用文本

    # 类别一：问候（精确匹配整句）
    if t_lower in _HELLO_KEYWORDS:
        return _REPLY_HELLO

    # 类别二：感谢（精确匹配整句）
    if t_lower in _THANKS_KEYWORDS:
        return _REPLY_THANKS

    # 类别三：道别（精确匹配整句）
    if t_lower in _BYE_KEYWORDS:
        return _REPLY_BYE

    # 类别四：身份询问（正则，用原文 t 而非去标点的 t_lower）
    if _IDENTITY_RE.search(t):
        return _REPLY_IDENTITY

    # 类别五：功能询问（正则）
    if _CAPABILITY_RE.search(t):
        return _REPLY_CAPABILITY

    return None                                      # 五类都没命中 → 交给 LLM 路由

# ── LLM 路由 Prompt：让模型把用户输入归到 6 类之一，返回 JSON ──
_ROUTE_PROMPT = """判断用户需求应路由到哪个功能。

可选功能：
- qa          : 技术知识问答（用户直接提问，不涉及文件上传）
- exam        : 试卷/作业批改（需上传 Word 答卷，用户提到"批改""作业""提交试卷"等）
- resume      : 简历审查（需上传 PDF 简历，用户提到"简历""帮我看看简历"等）
- interview   : 模拟面试（用户提到"面试""练习面试""模拟面试"等）
- multi_agent : 综合求职准备（用户同时提到简历 + 面试，或"全套""一条龙""求职准备"等）
- clarify     : 意图不明确，无法判断，需要追问

根据最后一条用户消息判断路由，结合前面的对话理解代词、省略和追问。
如果明确换了主题，以当前消息为准。
选择 qa 时，把有指代的追问补全成可以独立检索的问题，保留用户要做的事。
如果当前问题已完整，或上下文不足以消除歧义，保留原问题。

只返回一个 JSON 对象，不要使用 Markdown 代码围栏：
{"label": "功能名", "reason": "一句话说明判断依据", "query": "补全后的问答问题"}"""

# label → AgentType 映射（multi_agent / clarify 用 QA 占位）
_LABEL_TO_AGENT: dict[str, AgentType] = {
    "qa":          AgentType.QA,
    "exam":        AgentType.EXAM,
    "resume":      AgentType.RESUME,
    "interview":   AgentType.INTERVIEW,
    "multi_agent": AgentType.QA,   # pipeline 入口，以 QA 作占位
    "clarify":     AgentType.QA,
}

# label → ExecutionMode 映射
_LABEL_TO_MODE: dict[str, ExecutionMode] = {
    "qa":          ExecutionMode.SINGLE,
    "exam":        ExecutionMode.SINGLE,
    "resume":      ExecutionMode.SINGLE,
    "interview":   ExecutionMode.SINGLE,
    "multi_agent": ExecutionMode.PIPELINE,
    "clarify":     ExecutionMode.CLARIFY,
}

_VALID_LABELS = frozenset(_LABEL_TO_AGENT.keys())    # 合法 label 集合（校验 LLM 输出用）


@dataclass
class _RouteResult:
    """LLM 路由结果，对齐前端展示需要的字段。"""
    label:          str            # "qa"|"exam"|"resume"|"interview"|"multi_agent"|"clarify"
    agent_type:     AgentType      # 由 label 映射
    execution_mode: ExecutionMode  # 由 label 映射
    confidence:     float          # LLM 路由固定返回 0.85（无置信度概念，仅供前端展示）
    reason:         str            # 一句话判断依据
    query:          str = ""

async def _llm_route(message: str, history: list[BaseMessage], *, teacher: bool = False) -> _RouteResult:
    """
    调用 LLM 对用户输入做跨 Agent 路由判断。

    替代原 IntentRouter（MiniLM 7 分类 + LLM 兜底）——跨 Agent 路由直接用 LLM 判断，
    无需本地分类模型（这个路径调用频率低，LLM 开销可接受）。
    异常时降级返回 qa 路由，不阻断 SSE 流。

    参数：当前输入与最近已完成的消息。
    """
    try:
        llm = get_llm("intent", temperature=0)       # 取"intent"专用模型（3.4 配置），温度0求稳定
        role_rule = (
            "\n当前用户是教师。教学内容、备课和课堂案例优先进入 qa。"
            "复核、发布及试卷分享去 exam，知识补充由教师在业务页面办理。"
        ) if teacher else "\n当前用户是学生。优先理解为学习、课业或个人求职需求。"
        resp = await llm.ainvoke(
            [SystemMessage(content=_ROUTE_PROMPT + role_rule), *history, HumanMessage(content=message)],
            response_format={"type": "json_object"},
        )
        parsed = parse_json_markdown(resp.text)
        label = parsed.get("label", "qa").strip().lower()    # 取 label（缺省 qa）
        reason = parsed.get("reason", "LLM 路由判断")        # 取判断依据
        query = parsed.get("query")

        if label not in _VALID_LABELS:               # LLM 返回了非法 label → 降级 qa
            logger.warning("unified_chat.llm_route_unknown_label", label=label, fallback="qa")
            label = "qa"

        logger.info("unified_chat.llm_route_result", label=label)

    except ChatModelUnavailable:
        raise
    except Exception as e:                            # 解析失败 → 降级 qa，不阻断流
        logger.warning("unified_chat.llm_route_failed", error_type=type(e).__name__, fallback="qa")
        label  = "qa"
        reason = "路由判断异常，默认转入智能问答"
        query = None

    return _RouteResult(                              # 组装路由结果
        label=label,
        agent_type=_LABEL_TO_AGENT[label],           # label → AgentType
        execution_mode=_LABEL_TO_MODE[label],        # label → ExecutionMode
        confidence=0.85,                             # 固定值，仅供前端展示
        reason=reason,
        query=query.strip()[:2000] if history and isinstance(query, str) else "",
    )
