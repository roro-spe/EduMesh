"""Role-scoped assistant tasks. Business records stay outside model inputs."""

import re
from collections import defaultdict
from dataclasses import dataclass
from decimal import Decimal
from typing import Literal

from sqlalchemy import text

from backend.core.teaching_scope import teacher_exam_scope
from backend.core.course_scope import VISIBLE_COURSES
from backend.dependencies import AsyncSessionLocal


@dataclass(frozen=True)
class AssistantTask:
    role: Literal["student", "teacher"]
    name: str
    subject: str = ""


def match_task(message: str) -> AssistantTask | None:
    prompt = message.strip().rstrip("？?。！!").strip()
    draft = re.fullmatch(r"(?:帮我)?(?:生成|拟定|设计)(?:一份|一套)?(教案|试卷|组卷)(?:草稿)?(?:\s*[:：]\s*(.*))?", prompt, re.S)
    if draft:
        return AssistantTask("teacher", "lesson" if draft[1] == "教案" else "paper", (draft[2] or "").strip())
    if re.fullmatch(r"(?:帮我)?(?:生成|制定)(?:一份|一周的?|七天的?)?(?:学习|复习)计划", prompt):
        return AssistantTask("student", "study_plan")
    if re.fullmatch(r"(?:帮我)?(?:查询|查看|列出)\s*(?:我的|我能学习的|可学习的|可用的)?\s*(?:课程|课程列表|课程目录)", prompt):
        return AssistantTask("student", "courses")
    if re.fullmatch(r"(?:帮我)?(?:查询|查看|列出)\s*(?:我的)?\s*(?:简历版本|简历版本列表|简历历史版本|历史简历版本)", prompt):
        return AssistantTask("student", "resume_versions")
    if re.fullmatch(r"(?:帮我)?(?:找出|查看|分析)?(?:我的|我最近的|最近的)?(?:错题|薄弱知识点)(?:分析)?", prompt):
        return AssistantTask("student", "weak_points")
    if re.fullmatch(r"(?:帮我)?(?:查询|查看)?(?:我的|我)(?:最近|上次|最近一次|上一次)?(?:考试)?成绩(?:是多少|考了多少分)?", prompt):
        return AssistantTask("student", "score")
    score = re.fullmatch(r"(?:查询|查看)?(?:我的|我)(?:最近一次|最近|上一次|上次)?\s*(.{1,128}?)\s*(?:考试)?(?:成绩(?:是多少)?|考了多少分)", prompt)
    if score:
        return AssistantTask("student", "score", score[1].strip())
    if re.fullmatch(r"(?:帮我)?(?:查看|总结|分析|复盘)(?:我的|我上次的|最近的)?(简历(?:审查)?报告|模拟面试(?:报告|结果)?|面试(?:报告|结果)?)", prompt):
        return AssistantTask("student", "resume" if "简历" in prompt else "interview")
    if re.fullmatch(r"(?:帮我)?(?:查看|列出|查询|找出)?(?:教师)?(?:待复核答卷|待复核试卷|需要人工复核的答卷)", prompt):
        return AssistantTask("teacher", "pending_reviews")
    if re.fullmatch(r"(?:帮我)?(?:查看|列出|查询)?(?:知识库)?(?:待补充问题|未收录问题)", prompt):
        return AssistantTask("teacher", "knowledge")
    analytics = re.fullmatch(r"(?:帮我)?(?:查看|生成|分析)?(?:最近(?:一次)?|本次)?(?:考试)?(学情分析|学情|成绩分布|教学改进建议)(?:\s*[:：]\s*(.+))?", prompt)
    if analytics:
        return AssistantTask("teacher", "analytics", (analytics[2] or "").strip())
    if re.fullmatch(r"分析(?:本次|最近一次)?考试的(?:平均分|平均得分率|及格率|成绩分布)(?:[、和及](?:平均分|平均得分率|及格率|成绩分布))*", prompt):
        return AssistantTask("teacher", "analytics")
    return None




def plain(value, limit: int = 120) -> str:
    """Show database content as literal text rather than Markdown syntax."""
    line = " ".join(str(value or "").split())[:limit]
    return re.sub(r"([\\`*_{}\[\]()#+.!|<>~&-])", r"\\\1", line)


def stats(rows) -> tuple[Decimal, int]:
    return sum((row["earned"] for row in rows), Decimal(0)), sum(row["maximum"] for row in rows)


def weaknesses(rows) -> list[tuple[str, Decimal, int]]:
    by_topic = defaultdict(list)
    for row in rows:
        by_topic[row["topic"] or "未标注知识点"].append(row)
    result = []
    for topic, items in by_topic.items():
        earned, maximum = stats(items)
        if maximum > 0 and earned < maximum:
            result.append((topic, earned, maximum))
    return sorted(result, key=lambda item: (item[1] / item[2], item[0]))[:3]


def amount(value: Decimal | int) -> str:
    return f"{value:.2f}".rstrip("0").rstrip(".")


def report_items(items) -> str:
    points = [plain(item, 240) for item in items[:3] if isinstance(item, str) and item.strip()] if isinstance(items, list) else []
    return "\n".join(f"- {point}" for point in points) or "报告没有记录具体改进项。"


async def student_exam(db, task: AssistantTask, params: dict) -> str:
    submission = (await db.execute(text("""
        SELECT s.id, s.exam_id, e.title FROM exam_submissions s
        JOIN exams e ON e.id = s.exam_id AND e.tenant_id = s.tenant_id
        WHERE s.tenant_id = :tenant_id AND s.student_id = :user_id AND s.status = 'published'
          AND (CAST(:course_id AS TEXT) IS NULL OR EXISTS (
              SELECT 1 FROM teaching_exam_assignments ta
              WHERE ta.exam_id = s.exam_id AND ta.course_id = :course_id
          ))
          AND (CAST(:subject AS TEXT) IN ('', e.title, CAST(e.id AS TEXT)))
        ORDER BY s.published_at DESC NULLS LAST, s.submitted_at DESC, s.id DESC LIMIT 1
    """), {**params, "subject": task.subject})).mappings().first()
    if not submission:
        if task.name == "study_plan":
            return (
                "### 7 天复习计划草稿\n\n目前没有已发布成绩，先用一次自测确定重点。\n"
                "1. 第 1 天：用课后题自测并标记错题。\n"
                "2. 第 2–3 天：复习两个失分最多的知识点，各做两道变式。\n"
                "3. 第 4–5 天：完成混合练习，记录错因。\n"
                "4. 第 6 天：限时重测。\n5. 第 7 天：复盘错题并更新计划。"
            )
        return "没有找到符合条件的本人已发布成绩。可在[试卷批改](/exam)核对试卷名称和提交进度。"
    rows = (await db.execute(text("""
        SELECT q.question_no, COALESCE(NULLIF(q.knowledge_tag, ''), r.knowledge_tag) AS topic,
               COALESCE(r.final_score, r.ai_score) AS earned, q.score AS maximum
        FROM exam_reviews r JOIN questions q ON q.id = r.question_id AND q.tenant_id = :tenant_id
        WHERE r.submission_id = :submission_id AND q.exam_id = :exam_id
          AND COALESCE(r.final_score, r.ai_score) IS NOT NULL
        ORDER BY q.question_no
    """), {**params, "submission_id": submission["id"], "exam_id": submission["exam_id"]})).mappings().all()
    title = plain(submission["title"])
    link = f"[查看已发布答卷](/exam/{submission['id']})"
    if not rows:
        return f"**{title}**已发布，暂无可计算的逐题成绩。\n\n{link}"
    earned, maximum = stats(rows)
    scope = "考试 **" if task.subject else "最近已发布的考试是 **"
    score = f"{scope}{title}**，得分 **{amount(earned)} / {maximum}**（{len(rows)} 道已评分题）。"
    if task.name == "score":
        return f"{score}\n\n{link}"
    topics = weaknesses(rows)
    if task.name == "weak_points":
        breakdown = "\n".join(f"- {plain(topic)}：{amount(mark)} / {total}" for topic, mark, total in topics)
        missed = "、".join(f"第 {row['question_no']} 题" for row in rows if row["earned"] < row["maximum"])
        return f"{score}\n\n### 失分知识点\n\n{breakdown or '这份答卷没有已评分的失分题。'}\n\n{('失分题目：' + missed + '。') if missed else ''}\n\n{link}"
    focus = "、".join(plain(topic) for topic, _, _ in topics) or "本卷涉及的知识点"
    return (
        f"### 7 天复习计划草稿\n\n{score}\n\n重点复习 **{focus}**。\n\n"
        f"1. 第 1 天：打开已发布答卷，按知识点整理失分。\n"
        f"2. 第 2–3 天：回顾 {focus}，每个知识点用自己的话解释一次并做两道变式。\n"
        "3. 第 4–5 天：闭卷完成混合练习，并说明每一步的理由。\n"
        "4. 第 6 天：限时重做失分题。\n5. 第 7 天：比较两次结果，保留仍需巩固的题。\n\n"
        f"{link}"
    )


async def student_career(db, task: AssistantTask, params: dict) -> str:
    if task.name == "resume":
        row = (await db.execute(text("""
            SELECT id, summary FROM resume_reviews
            WHERE tenant_id = :tenant_id AND student_id = :user_id AND status = 'done'
            ORDER BY updated_at DESC, id DESC LIMIT 1
        """), params)).mappings().first()
        if not row:
            return "你暂时没有已完成的简历报告。可前往[简历审查](/resume)上传或查看进度。"
        summary = row["summary"] if isinstance(row["summary"], dict) else {}
        return f"### 最近一次简历审查的改进建议\n\n{report_items(summary.get('core_improvements'))}\n\n[查看简历报告](/resume/{row['id']})"
    row = (await db.execute(text("""
        SELECT target_position, overall_score, report FROM interview_sessions
        WHERE tenant_id = :tenant_id AND student_id = :user_id AND status = 'finished'
        ORDER BY updated_at DESC, id DESC LIMIT 1
    """), params)).mappings().first()
    if not row:
        return "你暂时没有已完成的模拟面试。可前往[模拟面试](/interview)开始练习。"
    report = row["report"] if isinstance(row["report"], dict) else {}
    score = "暂无评分" if row["overall_score"] is None else f"总评 {row['overall_score']} 分"
    return f"### 最近一次模拟面试复盘\n\n岗位 **{plain(row['target_position'])}**，{score}。\n\n{report_items(report.get('improvements'))}\n\n[查看面试记录](/interview)"


async def teacher_analytics(db, task: AssistantTask, params: dict) -> str:
    data = {**params, "subject": task.subject, "viewer": params["user_id"]}
    exams = (await db.execute(text(f"""
        SELECT e.id, e.title, count(*) AS submissions
        FROM exams e JOIN exam_submissions s ON s.exam_id = e.id AND s.tenant_id = e.tenant_id
        WHERE e.tenant_id = :tenant_id AND s.status = 'published'
          AND {teacher_exam_scope("e.id")}
          AND (CAST(:subject AS TEXT) IN ('', e.title, CAST(e.id AS TEXT)))
        GROUP BY e.id, e.title
        ORDER BY max(s.published_at) DESC NULLS LAST, max(s.submitted_at) DESC, e.id DESC LIMIT 2
    """), data)).mappings().all()
    if not exams:
        return "当前教学空间中没有符合条件的已发布成绩。可在[成绩复核](/teacher/exam-review)查看教学任务。"
    if task.subject and len(exams) > 1:
        ids = "、".join(f"`{item['id']}`" for item in exams)
        return f"有多张试卷与该标题相同。请使用「考试学情分析：试卷 ID」。匹配的 ID 包括 {ids}。"
    exam = exams[0]
    rows = (await db.execute(text("""
        SELECT s.id, COALESCE(NULLIF(q.knowledge_tag, ''), r.knowledge_tag) AS topic,
               COALESCE(r.final_score, r.ai_score) AS earned, q.score AS maximum
        FROM exam_submissions s
        JOIN exam_reviews r ON r.submission_id = s.id
        JOIN questions q ON q.id = r.question_id AND q.exam_id = s.exam_id AND q.tenant_id = s.tenant_id
        WHERE s.tenant_id = :tenant_id AND s.exam_id = :exam_id AND s.status = 'published'
          AND COALESCE(r.final_score, r.ai_score) IS NOT NULL
    """), {**data, "exam_id": exam["id"]})).mappings().all()
    if not rows:
        return f"**{plain(exam['title'])}** 已有发布记录，目前没有可统计的逐题分数。"
    by_submission = defaultdict(list)
    for row in rows:
        by_submission[row["id"]].append(row)
    rates = []
    for items in by_submission.values():
        earned, maximum = stats(items)
        if maximum > 0:
            rates.append(earned / maximum * 100)
    if not rates:
        return f"**{plain(exam['title'])}** 的已评分题没有有效满分，暂时无法计算得分率。"
    callouts = weaknesses(rows)
    topics = "、".join(plain(topic) for topic, _, _ in callouts)
    breakdown = "\n".join(f"- {plain(topic)}：{amount(mark)} / {total}" for topic, mark, total in callouts)
    return (
        f"### {plain(exam['title'])} · 学情分析\n\n"
        f"- 已发布答卷 **{exam['submissions']}** 份，纳入统计 **{len(rates)}** 份（有有效满分的已评分题）。\n"
        f"- 平均得分率 **{sum(rates) / len(rates):.1f}%**，按 60% 阈值的及格率 **{sum(rate >= 60 for rate in rates) / len(rates):.1%}**。\n"
        f"- 得分分布：低于 60% 共 {sum(rate < 60 for rate in rates)} 份，60% 至低于 80% 共 "
        f"{sum(60 <= rate < 80 for rate in rates)} 份，80% 及以上共 {sum(rate >= 80 for rate in rates)} 份。\n\n"
        f"### 优先讲评的知识点\n\n{breakdown or '统计范围内暂未发现失分。'}\n\n"
        + (f"可先讲评 **{topics}**，用一道经过改编的例题验证学生是否理解，再安排同类短测。" if topics else "可以安排一道综合应用题检验迁移能力。")
    )


async def read_task(task: AssistantTask, user: dict, course_id: str | None = None) -> str:
    params = {"user_id": user["user_id"], "tenant_id": user["tenant_id"], "course_id": course_id}
    async with AsyncSessionLocal() as db:
        if task.name == "courses":
            rows = (await db.execute(text(f"""
                WITH courses AS (
                    SELECT DISTINCT course_id, course_id AS title FROM knowledge_document_versions
                    WHERE tenant_id=:tenant_id AND btrim(course_id)<>''
                    UNION ALL
                    SELECT id, published->>'title' FROM ({VISIBLE_COURSES}) AS managed
                ), progress AS (
                    SELECT course_id, count(*) FILTER (WHERE status='completed') AS completed,
                           count(*) FILTER (WHERE status='in_progress') AS ongoing
                    FROM learning_progress WHERE tenant_id=:tenant_id AND student_id=:user_id
                    GROUP BY course_id
                )
                SELECT c.title AS course_id, count(*) OVER () AS total,
                       COALESCE(p.completed,0) AS completed, COALESCE(p.ongoing,0) AS ongoing
                FROM courses c LEFT JOIN progress p ON p.course_id=c.course_id
                ORDER BY c.course_id LIMIT 10
            """), {**params, "tenant": user["tenant_id"], "viewer": user["user_id"]})).mappings().all()
            if not rows:
                return "当前租户暂时没有可学习的课程。\n\n[打开课程目录](/courses)"
            total = rows[0]["total"]
            items = "\n".join(f"- {plain(row['course_id'])}：已记录完成 {row['completed']} 节，进行中 {row['ongoing']} 节"
                              for row in rows)
            return f"### 可学习课程\n\n当前租户有 {total} 门课程，显示 {len(rows)} 门。\n\n{items}\n\n[打开课程目录](/courses)"
        if task.name == "resume_versions":
            rows = (await db.execute(text("""
                SELECT version_no, name FROM resume_versions
                WHERE tenant_id=:tenant_id AND student_id=:user_id
                ORDER BY version_no DESC LIMIT 5
            """), params)).mappings().all()
            items = "\n".join(f"- 版本 {row['version_no']}：{plain(row['name'])}" for row in rows)
            return f"### 最近的简历版本\n\n{items or '目前还没有保存简历版本。'}\n\n[打开简历版本页](/resume)"
        if task.name in {"score", "weak_points", "study_plan"}:
            return await student_exam(db, task, params)
        if task.name in {"resume", "interview"}:
            return await student_career(db, task, params)
        if task.name == "analytics":
            return await teacher_analytics(db, task, params)
        if task.name == "pending_reviews":
            rows = (await db.execute(text(f"""
                SELECT e.title, count(*) AS total FROM exam_submissions s
                JOIN exams e ON e.id = s.exam_id AND e.tenant_id = s.tenant_id
                WHERE s.tenant_id = :tenant_id AND s.status = 'pending_review'
                  AND {teacher_exam_scope("e.id")}
                GROUP BY e.id, e.title ORDER BY count(*) DESC, e.id LIMIT 8
            """), {**params, "viewer": params["user_id"]})).mappings().all()
            summary = "\n".join(f"- {plain(row['title'])}：{row['total']} 份" for row in rows)
            return f"### 待复核答卷\n\n{summary or '当前没有待复核答卷。'}\n\n[打开复核与发布成绩](/teacher/exam-review)"
        rows = (await db.execute(text("""
            SELECT question FROM knowledge_pending_queue WHERE tenant_id = :tenant_id AND status = 'pending'
            ORDER BY created_at DESC, id DESC LIMIT 5
        """), params)).scalars().all()
        summary = "\n".join(f"- {plain(question, 160)}" for question in rows)
        return f"### 最近的待补充问题\n\n{summary or '当前没有待补充问题。'}\n\n[打开知识补充](/teacher/knowledge-pending)"
