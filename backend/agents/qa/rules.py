"""Local question routing and web-search intent rules."""

import re


_NO_WEB_SEARCH = re.compile(
    r"(?:不要|禁止|不允许|不用|无需|不必|请勿|不|别|勿)[ \t]*(?:进行)?(?:联网|上网|网上搜索|搜索网页)"
)
_SEARCH_VERB = (
    r"联网(?:查询|搜索|查一下)?|(?:上网|网上)(?:查(?:询|一下)?|搜(?:索|一下)?)|"
    r"搜索一下|(?:百度|谷歌)一下"
)
_DIRECT_SEARCH = re.compile(
    rf"^(?:(?:请|可以|帮我|你可以)\s*(?:{_SEARCH_VERB}|搜索)|{_SEARCH_VERB})\s*(?:[:：]\s*)?"
)
_TRAILING_SEARCH = re.compile(
    rf"[，,。.？?！!\s]+(?:(?:如果不知道|不知道的话|不清楚)[，,\s]*)?"
    rf"(?:(?:请|可以|帮我|你可以)\s*)?(?:{_SEARCH_VERB}|搜索)\s*[。！!？?]*$"
)


def web_search_denied(query: str) -> bool:
    return bool(_NO_WEB_SEARCH.search(query))


def _extract_query_and_web_flag(raw: str) -> tuple[str, bool]:
    """Remove an explicit search request while retaining the question."""
    if web_search_denied(raw):
        return raw, False
    direct = _DIRECT_SEARCH.match(raw)
    if direct:
        return raw[direct.end():].strip() or raw, True
    tail = _TRAILING_SEARCH.search(raw)
    return (raw[:tail.start()].strip() or raw, True) if tail else (raw, False)

# ──────────────────────────────────────────────────────────────
# 规则集
# ──────────────────────────────────────────────────────────────

_GENERAL_EXACT = {
    "你好", "hi", "hello", "嗨", "hey",
    "谢谢", "谢谢你", "感谢", "thanks", "thank you",
    "你是谁", "你叫什么", "你叫什么名字", "你是什么",
    "你能做什么", "你有什么功能", "你能帮我做什么",
    "再见", "拜拜", "bye",
}

_GENERAL_KEYWORDS = (
    "你是谁", "你叫什么", "你能做什么", "你有什么功能",
    "介绍一下你自己", "自我介绍",
    "今天天气", "天气怎么样",
    "讲个笑话", "说个故事",
    "今天是", "今天几号", "今天是几号", "今天是星期",
    "现在是", "现在几点", "现在时间", "当前时间", "当前日期",
    "几月几号", "星期几", "是几月", "几号了", "日期是", "今天日期",
)

# 命中即确认为专业问题，跳过 MiniLM，直接进 Layer 2
_SPECIALIZED_KEYWORDS = (
    "课程", "实战", "项目", "案例", "老师", "章节",
    "作业", "课堂", "培训", "我们学的", "课程项目",
    "第几章", "第几节", "训练营",
)
# 将课程术语与完整词匹配，避免普通单词中的缩写触发检索。
_COURSE_TERMS = re.compile(
    r"(?<![a-z0-9_])(?:lora|qlora|peft|rag|langgraph|langchain)(?![a-z0-9_])",
    re.IGNORECASE,
)

_VAGUE_QUERY_HINTS = (
    "没懂", "不懂", "不太懂", "讲讲", "解释一下",
    "啥意思", "什么意思", "看不懂",
)
_BROAD_QUERY_HINTS = (
    "全面", "系统", "总结", "梳理", "路线",
    "对比", "区别", "全景", "有哪些",
)


def _rule_classify_general(query: str) -> bool:
    """规则层：是否为闲聊/时间/打招呼类（→ GENERAL）"""
    q = query.strip().lower()
    if q in _GENERAL_EXACT:
        return True
    return any(kw in q for kw in _GENERAL_KEYWORDS)


def _rule_classify_specialized(query: str) -> bool:
    """规则层：是否含课程/项目信号词（→ 专业，跳过 MiniLM）"""
    q = query.lower()
    return bool(_COURSE_TERMS.search(q)) or any(kw in q for kw in _SPECIALIZED_KEYWORDS)


def _fast_rag_strategy(query: str) -> str:
    """规则快判 RAG 策略（< 1ms）"""
    q = query.strip().lower()
    if len(q) <= 6 and any(kw in q for kw in _VAGUE_QUERY_HINTS):
        return "VAGUE"
    if any(kw in q for kw in _BROAD_QUERY_HINTS):
        return "BROAD"
    return "PRECISE"
