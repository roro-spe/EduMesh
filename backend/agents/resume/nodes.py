# backend/agents/resume/nodes.py

import asyncio
import json
import os

from langchain_core.messages import HumanMessage, SystemMessage
from sqlalchemy import text

from backend.agents.resume.state import (
    ResumeState, ResumeStructured, DimensionScore,
)
from backend.agents.resume.prompts import (
    SYSTEM_PROMPT, EXTRACT_STRUCTURED_PROMPT, DIMENSION_REVIEW_PROMPTS,
)
from backend.agents.resume.evidence import dimension_feedback, grounded_resume, metric_lines
from backend.core.llm_factory import get_structured_llm
from backend.core.logger import get_logger
from backend.dependencies import AsyncSessionLocal

logger = get_logger(__name__)


# ── 六维度定义（名称 / 权重 / 评分侧重）。权重之和 = 1.0 ──
SIX_DIMENSIONS = [
    {"key": "project_depth",  "name": "项目深度",   "weight": 0.30,
     "focus": "项目描述是否有量化数据、技术选型理由、个人贡献、难点解决"},
    {"key": "tech_match",     "name": "技术匹配度", "weight": 0.25,
     "focus": "技术栈是否与目标岗位匹配，技能描述是否有层次（熟练/了解/掌握）"},
    {"key": "expression",     "name": "表达规范性", "weight": 0.15,
     "focus": "动词开头、STAR 结构、无错别字、无主语省略歧义"},
    {"key": "structure",      "name": "简历结构",   "weight": 0.15,
     "focus": "模块完整性、排版逻辑、信息密度、重要内容是否放前面"},
    {"key": "quantification", "name": "量化程度",   "weight": 0.10,
     "focus": "性能指标、用户量、优化幅度等量化数据的使用情况"},
    {"key": "authenticity",   "name": "真实可信度", "weight": 0.05,
     "focus": "表述是否夸大、技术深度描述是否与经验年限匹配、时间线是否合理"},
]


# ── 节点①②：本地模式空跑（保留以对齐结构 / 预留对象存储扩展点）──
async def upload_to_minio_node(state: ResumeState) -> dict:
    """文件已在本地，无需上传对象存储，直接跳过。"""
    logger.info("upload_to_minio.skip", review_id=state["review_id"], reason="local_mode")
    return {}


async def download_pdf_node(state: ResumeState) -> dict:
    """文件已在 pdf_local_path，无需下载，直接跳过。"""
    logger.info("download_pdf.skip", review_id=state["review_id"], reason="local_file_exists")
    return {}


# ── 节点③：extract_text —— PDF 文本提取（双栏处理 + 线程池）──
def _sync_extract_text(pdf_source: str | bytes) -> dict:
    """同步 PDF 文本提取（线程池中运行），处理双栏布局。"""
    import fitz                                       # PyMuPDF
    doc = fitz.open(stream=pdf_source, filetype="pdf") if isinstance(pdf_source, bytes) else fitz.open(pdf_source)
    page_count = len(doc)
    all_text_parts = []

    for page in doc:
        # Retain spaces encoded in the PDF without splitting font-padded dates or words.
        blocks = page.get_text("blocks", flags=fitz.TEXTFLAGS_BLOCKS | fitz.TEXT_INHIBIT_SPACES)
        text_blocks = [b for b in blocks if b[6] == 0]   # type==0 文字块
        if not text_blocks:
            continue
        page_width = page.rect.width
        midpoint   = page_width / 2
        left_blocks  = [b for b in text_blocks if b[0] < midpoint - 20]
        right_blocks = [b for b in text_blocks if b[0] >= midpoint - 20]
        is_two_column = (
            len(left_blocks) >= 2 and len(right_blocks) >= 2
            and len(right_blocks) / max(len(text_blocks), 1) > 0.3
        )
        if is_two_column:                             # 双栏：左栏读完读右栏
            left_sorted  = sorted(left_blocks,  key=lambda b: b[1])
            right_sorted = sorted(right_blocks, key=lambda b: b[1])
            page_text = (
                "\n".join(b[4].strip() for b in left_sorted  if b[4].strip())
                + "\n"
                + "\n".join(b[4].strip() for b in right_sorted if b[4].strip())
            )
        else:                                         # 单栏：按 y 从上到下
            sorted_blocks = sorted(text_blocks, key=lambda b: b[1])
            page_text = "\n".join(b[4].strip() for b in sorted_blocks if b[4].strip())
        all_text_parts.append(page_text)

    doc.close()
    raw_text = "\n\n---PAGE BREAK---\n\n".join(all_text_parts)
    return {"raw_text": raw_text, "page_count": page_count}


async def extract_text_node(state: ResumeState) -> dict:
    """异步节点：线程池跑同步解析，避免阻塞事件循环。"""
    pdf_source = state.get("pdf_bytes") or state["pdf_local_path"]
    try:
        loop = asyncio.get_running_loop()
        result = await loop.run_in_executor(None, _sync_extract_text, pdf_source)
        raw_text, page_count = result["raw_text"], result["page_count"]
        if len(raw_text.strip()) < 200:               # 疑似扫描件/图片 PDF，仅告警
            logger.warning("extract_text.text_too_short", text_length=len(raw_text.strip()))
        logger.info("extract_text.done", page_count=page_count, text_length=len(raw_text))
        return {"raw_text": raw_text, "page_count": page_count}
    except Exception as e:
        logger.error("extract_text.failed", error=str(e))
        raise


# ── 节点④：extract_structured —— LLM 结构化提取 ──
async def extract_structured_node(state: ResumeState) -> dict:
    """用 LLM Function Calling 把文本提取成结构化简历。"""
    raw_text = state["raw_text"]
    text_for_llm = raw_text[:4000] if len(raw_text) > 4000 else raw_text   # 超长截断
    prompt = EXTRACT_STRUCTURED_PROMPT.format(resume_text=text_for_llm)
    structured_llm = get_structured_llm("resume", ResumeStructured)
    structured_dict = None
    for attempt in range(2):                           # 结构化输出偶发返回 None → 判空+重试
        try:
            result = await structured_llm.ainvoke([
                SystemMessage(content=SYSTEM_PROMPT),
                HumanMessage(content=prompt),
            ])
            if result is None:
                raise ValueError("structured output returned None")
            structured_dict = grounded_resume(result.model_dump(), text_for_llm)
            break
        except Exception as e:
            if attempt == 0:
                logger.warning("extract_structured.retry", error=str(e))
                await asyncio.sleep(1)
            else:
                logger.warning("extract_structured.failed", error=str(e))
    if structured_dict is None:
        structured_dict = ResumeStructured(name="未能提取").model_dump()   # 降级空结构
    logger.info("extract_structured.done",
                projects_count=len(structured_dict.get("projects", [])))
    return {"structured": structured_dict}


# ── 节点⑤：run_six_dimensions —— 六维度并行评审 ──
async def run_six_dimensions_node(state: ResumeState) -> dict:
    """六维度并行评审：asyncio.gather 同时评，算加权综合分。"""
    raw_text   = state["raw_text"]
    structured = grounded_resume(state.get("structured") or {}, raw_text)
    structured_summary = _build_structured_summary(structured)

    async def review_one_dimension(dim: dict) -> dict:
        prompt_template = DIMENSION_REVIEW_PROMPTS.get(dim["key"], "")
        if not prompt_template:
            return _empty_dimension_score(dim)
        prompt = prompt_template.format(
            resume_text=raw_text[:3000], structured_summary=structured_summary, focus=dim["focus"],
        ) + "\n请在 evidence 中逐字摘录评分依据。原文已有规模时，区分规模与其他尚未说明的测量指标。"
        for attempt in range(2):                      # 最多 2 次尝试
            try:
                structured_llm = get_structured_llm("resume", DimensionScore)
                result: DimensionScore = await structured_llm.ainvoke([
                    SystemMessage(content=SYSTEM_PROMPT),
                    HumanMessage(content=prompt),
                ])
                if not 0 <= result.score <= 100:
                    raise ValueError("resume dimension score must be between 0 and 100")
                return _dimension_with_evidence(dim, result.score, result.evidence, raw_text, structured)
            except Exception as e:
                if attempt == 0:
                    logger.warning("six_dimensions.dimension_retry", dimension=dim["name"], error=str(e))
                    await asyncio.sleep(1)
                else:
                    logger.warning("six_dimensions.dimension_failed", dimension=dim["name"], error=str(e))
                    return _empty_dimension_score(dim)

    tasks = [review_one_dimension(dim) for dim in SIX_DIMENSIONS]
    dimension_scores = await asyncio.gather(*tasks)              # 并行
    weighted_score = _weighted_resume_score(dimension_scores)
    logger.info("six_dimensions.done", weighted_score=weighted_score,
                scores={d["key"]: d["score"] for d in dimension_scores})
    return {"dimension_scores": list(dimension_scores), "weighted_score": weighted_score}


def _dimension_with_evidence(dim, score, evidence, raw_text, structured):
    feedback = dimension_feedback(dim["key"], evidence, raw_text, structured)
    quote = feedback["quote"]
    if not quote:
        score = None
    elif dim["key"] == "quantification" and score is not None:
        # The rubric below 30 means no quantification at all.
        score = max(30, score)
    context = f"原文「{quote}」。" if quote else ""
    issues = ["未找到可核对的原文依据，本项未计入综合评分。"] if score is None else []
    return {
        "dimension": dim["name"], "key": dim["key"], "weight": dim["weight"], "score": score,
        "evidence": quote, "issues": issues,
        "suggestions": [context + feedback["advice"]] if score is None or score < 80 else [context],
    }


def _weighted_resume_score(dimensions):
    scored = [dim for dim in dimensions if dim["score"] is not None]
    weight = sum(dim["weight"] for dim in scored)
    return round(sum(dim["score"] * dim["weight"] for dim in scored) / weight, 2) if weight else None


def _build_structured_summary(structured: dict) -> str:
    """把结构化数据浓缩成几行摘要，供评审使用（省 token）。"""
    lines = []
    if structured.get("name"):
        lines.append(f"姓名：{structured['name']}")
    if structured.get("target_position"):
        lines.append(f"求职意向：{structured['target_position']}")
    if structured.get("education"):
        edu = structured["education"][0]
        lines.append(f"最高学历：{edu.get('school','')} {edu.get('major','')} {edu.get('degree','')}")
    if structured.get("skills_list"):
        lines.append(f"技术栈：{', '.join(structured['skills_list'][:10])}")
    if structured.get("projects"):
        proj_names = [p.get("name", "") for p in structured["projects"]]
        lines.append(f"项目数量：{len(structured['projects'])} 个（{', '.join(proj_names[:3])}）")
    if structured.get("work_experience"):
        lines.append(f"工作经历：{len(structured['work_experience'])} 段")
    return "\n".join(lines) if lines else "（结构化提取失败，请基于原文评审）"


def _empty_dimension_score(dim: dict) -> dict:
    """评审失败时终止任务，避免虚构分数进入正式报告。"""
    raise RuntimeError(f"简历维度评审失败: {dim['name']}")


# ── 节点⑥：diagnose_issues —— 逐条问题诊断 ──
async def diagnose_issues_node(state: ResumeState) -> dict:
    """Build revision priorities from the scores and verified excerpts."""
    return {"issues": _revision_priorities(state)}


def _revision_priorities(state: ResumeState) -> list[dict]:
    raw_text = state.get("raw_text") or ""
    structured = state.get("structured") or {}
    issues = []
    scored = [dim for dim in state.get("dimension_scores", []) if dim["score"] is not None and dim["score"] < 80]
    for dim in sorted(scored, key=lambda item: item["score"])[:3]:
        feedback = dimension_feedback(dim["key"], dim.get("evidence", ""), raw_text, structured)
        issues.append({
            "priority": "high" if dim["score"] < 60 else "medium",
            "dimension": dim["dimension"], "description": feedback["title"],
            "location": feedback["quote"] or "简历全文", "suggestion": feedback["advice"],
        })
    return issues


# ── 节点⑦：generate_summary —— 整体评价 ──
async def generate_summary_node(state: ResumeState) -> dict:
    return {"summary": _summarize_evidence(state)}


def _summarize_evidence(state: ResumeState) -> dict:
    structured = state.get("structured") or {}
    highlights = [
        f"简历包含量化信息「{line[:160]}」。" for line in metric_lines(state.get("raw_text") or "")[:2]
    ]
    skills = structured.get("skills_list") or []
    if skills:
        highlights.append(f"简历已列出技能「{'、'.join(skills[:5])}」。")
    projects = [item["name"] for item in structured.get("projects", []) if item.get("name")]
    if projects and len(highlights) < 3:
        highlights.append(f"简历已列出项目「{'、'.join(projects[:3])}」。")
    position = structured.get("target_position")
    match_score = next((dim["score"] for dim in state.get("dimension_scores", [])
                        if dim["key"] == "tech_match"), None)
    if position and match_score is not None:
        match = f"简历中的目标岗位为「{position}」，技术匹配度评审得分 {match_score} 分。"
    elif position:
        match = f"简历中的目标岗位为「{position}」，技术匹配度暂无可核对的评分依据。"
    else:
        match = "建议明确目标岗位，再对照招聘要求完善经历。"
    improvements = [f"{item['description']}。{item['suggestion']}" for item in (state.get("issues") or [])[:3]]
    overall = state.get("weighted_score")
    overall_comment = (f"简历综合评分 {round(overall, 1)} 分。请结合原文摘录核对修改建议。"
                       if overall is not None else "可核对的原文依据不足，暂未生成综合评分。")
    return {
        "highlights": highlights, "core_improvements": improvements,
        "overall_comment": overall_comment,
        "fit_assessment": match,
    }


# ── 节点⑧：save_results —— 持久化结果 ──
def _report_for_publication(state: ResumeState) -> ResumeState:
    """Revalidate older pending checkpoints before publishing them."""
    raw_text = state.get("raw_text")
    scores = state.get("dimension_scores") or []
    definitions = {dim["key"]: dim for dim in SIX_DIMENSIONS}
    if raw_text is None or set(definitions) != {dim.get("key") for dim in scores}:
        return state
    structured = grounded_resume(state.get("structured") or {}, raw_text)
    dimensions = [
        _dimension_with_evidence(definitions[dim["key"]], dim["score"], dim.get("evidence", ""),
                                 raw_text, structured)
        for dim in scores
    ]
    report = {**state, "structured": structured, "dimension_scores": dimensions,
              "weighted_score": _weighted_resume_score(dimensions)}
    report["issues"] = _revision_priorities(report)
    report["summary"] = _summarize_evidence(report)
    return report


async def persist_resume_report(db, state: ResumeState) -> bool:
    """报告和任务状态原子提交，并清除仅供执行的简历数据。"""
    state = _report_for_publication(state)
    result = await db.execute(
        text("""
            UPDATE resume_reviews
            SET structured_data = :structured_data,
                scores = :scores,
                issues = :issues,
                summary = :summary,
                status = 'done',
                work_pdf = NULL,
                work_state = NULL,
                work_stage = NULL,
                updated_at = NOW()
            WHERE id = :review_id AND status = 'processing'
        """),
        {
            "structured_data": json.dumps(state.get("structured"), ensure_ascii=False),
            "scores": json.dumps({
                "dimension_scores": state.get("dimension_scores", []),
                "weighted_score": state.get("weighted_score", 0),
            }, ensure_ascii=False),
            "issues": json.dumps(state.get("issues", []), ensure_ascii=False),
            "summary": json.dumps(state.get("summary"), ensure_ascii=False),
            "review_id": state["review_id"],
        },
    )
    return result.rowcount == 1


async def save_results_node(state: ResumeState) -> dict:
    """供图调用的报告保存节点。"""
    async with AsyncSessionLocal.begin() as db:
        written = await persist_resume_report(db, state)
    if written:
        logger.info("save_results.db_written", review_id=state["review_id"])
    local_path = state.get("pdf_local_path", "")
    if local_path and os.path.exists(local_path):
        os.remove(local_path)
        logger.info("save_results.tmp_cleaned", path=local_path)
    return {"fallback_used": False, "structured_output": {
        "review_id": state["review_id"],
        "student_id": state["student_id"],
        "structured": state.get("structured"),
        "weighted_score": state.get("weighted_score", 0),
        "dimension_scores": state.get("dimension_scores", []),
        "issues": state.get("issues", []),
        "summary": state.get("summary"),
    }}


# ── 模块自测：实测 PDF 文本提取（离线；其余节点测试见各节）──
if __name__ == "__main__":
    import fitz
    _doc = fitz.open(); _page = _doc.new_page()
    _page.insert_text((50, 60),
        "张三  后端开发\n技能\n熟悉 Java、Spring Boot、Redis\n"
        "项目经历\n电商系统  2023.06 - 2023.12\nQPS 提升 30%",
        fontsize=11, fontname="china-s")
    _doc.save("/tmp/sample_resume.pdf"); _doc.close()
    _r = asyncio.run(extract_text_node({"pdf_local_path": "/tmp/sample_resume.pdf"}))
    print("page_count:", _r["page_count"], "| 含 Spring Boot:", "Spring Boot" in _r["raw_text"])

# ── 模块自测：实测 PDF 文本提取（离线；其余节点测试见各节）──
if __name__ == "__main__":
    # import asyncio
    # from types import SimpleNamespace
    # from backend.agents.resume.state import IssueItem, IssueList, ResumeSummary
    #
    # class FakeThink:  # 假 Think 模型
    #     async def ainvoke(self, messages):
    #         return SimpleNamespace(content="宏观分析：项目深度不足是核心短板",
    #                                text="宏观分析：项目深度不足是核心短板")
    #
    # class FakeStructured:  # 假结构化模型（可返回对象或抛错）
    #     def __init__(self, obj=None, fail=False):
    #         self.obj, self.fail = obj, fail
    #
    #     async def ainvoke(self, messages):
    #         if self.fail:
    #             raise RuntimeError("模拟LLM失败")
    #         return self.obj
    #
    #
    # state = {
    #     "raw_text": "简历原文 " * 50,
    #     "structured": {"name": "张三", "target_position": "后端", "projects": [{"name": "电商"}]},
    #     "dimension_scores": [
    #         {"key": "project_depth", "dimension": "项目深度", "score": 60, "weight": 0.3, "issues": ["项目描述空洞"]},
    #         {"key": "tech_match", "dimension": "技术匹配度", "score": 70, "weight": 0.25, "issues": ["技能无层次"]},
    #     ],
    #     "weighted_score": 64.0,
    # }
    #
    # # ① diagnose 成功：故意乱序优先级，验证排序 high→medium→low
    # get_llm = lambda *a, **k: FakeThink()
    # mixed = IssueList(items=[
    #     IssueItem(priority="low", dimension="结构", description="证书未列", location="末尾", suggestion="补充"),
    #     IssueItem(priority="high", dimension="项目深度", description="无量化", location="项目-电商",
    #               suggestion="加QPS"),
    #     IssueItem(priority="medium", dimension="表达", description="非动词开头", location="项目第1句",
    #               suggestion="改写"),
    # ])
    # get_structured_llm = lambda a, schema: FakeStructured(obj=mixed)
    # r = asyncio.run(diagnose_issues_node(state))
    # print(f'r-->{r}')
    # print("① 排序后优先级:", [i["priority"] for i in r["issues"]])
    #
    # # ② diagnose 降级：结构化 LLM 失败 → 用维度问题兜底
    # get_structured_llm = lambda a, schema: FakeStructured(fail=True)
    # r2 = asyncio.run(diagnose_issues_node(state))
    # print(f'r2-->{r2}')
    # print("② 降级后问题数:", len(r2["issues"]), "| 全 medium:", all(i["priority"] == "medium" for i in r2["issues"]))
    #
    # # ③ generate_summary 成功
    # summary_obj = ResumeSummary(highlights=["有项目经历"], core_improvements=["补充量化"],
    #                             overall_comment="中等水平", fit_assessment="较匹配")
    # get_structured_llm = lambda a, schema: FakeStructured(obj=summary_obj)
    # state["issues"] = r["issues"]
    # r3 = asyncio.run(generate_summary_node(state))
    # print(f'r3-->{r3}')
    # print("③ summary 字段:", list(r3["summary"].keys()), "| fit:", r3["summary"]["fit_assessment"])
    import asyncio, uuid
    from sqlalchemy import text
    from backend.dependencies import AsyncSessionLocal
    rid = str(uuid.uuid4())

    async def main():
        async with AsyncSessionLocal() as s:  # 先插一条 processing 记录
            sid = (await s.execute(text("SELECT id FROM users WHERE username='student01'"))).scalar()
            print(sid)
            await s.execute(text("""INSERT INTO resume_reviews (id, tenant_id, student_id, pdf_minio_path, status)
                                    VALUES (:id, 'tenant_default', :sid, 'resumes/x.pdf', 'processing')"""),
                            {"id": rid, "sid": sid})
            await s.commit()
        #
        await save_results_node({  # 运行节点
            "review_id": rid, "student_id": str(sid), "pdf_local_path": "/tmp/none.pdf",
            "structured": {"name": "张三", "skills_list": ["Java"]}, "weighted_score": 78.5,
            "dimension_scores": [{"key": "project_depth", "dimension": "项目深度", "score": 75, "weight": 0.3}],
            "issues": [{"priority": "high", "description": "无量化"}],
            "summary": {"highlights": ["有项目"], "overall_comment": "中等"},
        })

        async with AsyncSessionLocal() as s:  # 查回验证（用 JSONB 操作符）
            row = (await s.execute(text("""
                                        SELECT status,
                                               (scores ->>'weighted_score') AS ws,
                                               (structured_data ->>'name')  AS nm,
                                               jsonb_array_length(issues)   AS cnt
                                        FROM resume_reviews
                                        WHERE id = :id"""), {"id": rid})).mappings().fetchone()
            print("status:", row["status"], "| 加权分:", row["ws"], "| 姓名:", row["nm"], "| 问题数:", row["cnt"])


    asyncio.run(main())
