"""Write the local EduAgent demo dataset with optional document attachments.

Run from the project root with python -m scripts.seed_personal_demo.
"""

from __future__ import annotations

import argparse
import asyncio
from datetime import datetime, timezone
import json
from pathlib import Path
import re
import unicodedata
import uuid

import asyncpg

from backend.config import get_settings


TENANT = "tenant_default"
COURSE_ID = "tc-00000000000000000000000000000001"
CLASS_ID = uuid.UUID("30000000-0000-0000-0000-000000000001")
EXAM_ID = uuid.UUID("30000000-0000-0000-0000-000000000002")
SUBMISSION_ID = uuid.UUID("30000000-0000-0000-0000-000000000020")
RESUME_REVIEW_ID = uuid.UUID("30000000-0000-0000-0000-000000000040")
RESUME_VERSION_ID = uuid.UUID("30000000-0000-0000-0000-000000000041")
NAMESPACE = uuid.UUID("30000000-0000-0000-0000-000000000099")
PAPER_FILENAME = "paper.pdf"
RESUME_FILENAME = "resume.pdf"
MAX_PDF_BYTES = 10 * 1024 * 1024

CHAPTERS = [
    {
        "id": "30000000-0000-0000-0000-000000000101",
        "title": "Python 工程基础",
        "content": "本章介绍类型、函数、异常和虚拟环境。示例项目统一使用小模块、明确的输入输出和可复现依赖。\n\n练习：为一个文本清洗函数补充类型标注和边界测试。",
    },
    {
        "id": "30000000-0000-0000-0000-000000000102",
        "title": "数据处理与 SQL",
        "content": "数据处理流程包括读取、校验、转换和持久化。SQL 查询应使用参数绑定，批量操作应放在事务中。\n\n练习：统计每门课程的完成章节数，并处理没有学习记录的学生。",
    },
    {
        "id": "30000000-0000-0000-0000-000000000103",
        "title": "检索增强生成",
        "content": "RAG 流程通常包含文档切分、向量检索、重排和带引用生成。课程、章节和文档版本必须在检索元数据中保持一致，避免跨课程串文。\n\n练习：设计一个包含 course_id、chapter_id 和 quote 的引用对象。",
    },
    {
        "id": "30000000-0000-0000-0000-000000000104",
        "title": "测试与交付",
        "content": "个人项目也应保留静态检查、接口回归和浏览器验收。失败时优先记录复现步骤，修复后再做同一条回归。\n\n练习：为课程阅读、试卷发布和简历版本隔离分别写一个验收用例。",
    },
]

QUESTIONS = [
    (1, "single_choice", "RAG 系统中最适合作为引用定位键的是哪一组？\nA. course_id、chapter_id、quote\nB. 用户密码、文件名、时间\nC. 随机颜色、页面宽度、按钮文案\nD. 仅模型名称", "A", 5, "RAG引用"),
    (2, "multi_choice", "下列哪些做法有助于课程数据隔离？（多选）\nA. 查询带 course_id\nB. 检查当前用户的课程权限\nC. 将所有课程混在同一个会话中\nD. 保存章节标识", "ABD", 6, "课程隔离"),
    (3, "judge", "判断：数据库写入脚本应支持重复执行而不重复创建同一份演示数据。", "正确", 4, "数据工程"),
    (4, "short_answer", "请说明为什么试卷发布前需要确认课程归属。", "课程归属决定学生可见范围、学习任务和成绩统计的边界。确认归属可以避免历史试卷被错误分配到其他课程。", 10, "试卷发布"),
    (5, "short_answer", "请列出一个简历版本应保留的来源信息。", "可记录来源审查 ID、父版本 ID 或面试会话 ID，用于追溯版本关系。", 10, "简历版本"),
]


resume_content = (
    "示例候选人\n后端与 AI 应用工程师\n\n"
    "技能：Python、FastAPI、PostgreSQL、Docker、RAG\n"
    "项目：课程学习助手，负责课程隔离、检索引用和回归测试。\n"
    "成果：建立 53 项本地回归检查，覆盖教师与学生闭环。\n"
    "教育经历：计算机相关专业，示例信息仅用于本地演示。"
)


RESUME_NAME = "示例后端工程师简历"
STRUCTURED_RESUME = {
    "name": "示例候选人", "target_position": "后端与 AI 应用工程师",
    "skills_list": ["Python", "FastAPI", "PostgreSQL", "RAG"],
    "projects": [{"name": "课程学习助手", "description": "课程隔离与引用链路演示"}],
}
ORIGINAL_RESUME_REPORT = {
    "pdf_minio_path": f"demo://resumes/{RESUME_REVIEW_ID}.pdf",
    "scores": {"weighted_score": 86, "dimension_scores": [
        {"dimension": "技能匹配", "score": 88, "issues": []},
        {"dimension": "项目证据", "score": 84, "issues": []},
    ]},
    "issues": ["项目成果可以补充更多量化指标"],
    "summary": {
        "overall_comment": "基础能力与项目方向匹配，建议继续补充可核验的结果数据。",
        "core_improvements": ["补充项目性能指标", "说明个人负责范围"],
    },
}
RESUME_REPORT = {
    "pdf_minio_path": "",
    "scores": {
        "weighted_score": 86,
        "dimension_scores": [
            {"key": key, "dimension": label, "score": score, "weight": weight,
             "issues": [], "suggestions": []}
            for key, label, score, weight in (
                ("project_depth", "项目深度", 84, 0.30),
                ("tech_match", "技术匹配度", 88, 0.25),
                ("expression", "表达规范性", 88, 0.15),
                ("structure", "简历结构", 88, 0.15),
                ("quantification", "量化程度", 82, 0.10),
                ("authenticity", "真实可信度", 84, 0.05),
            )
        ],
    },
    "issues": [{
        "priority": "medium", "dimension": "量化程度",
        "description": "演示建议：除检查项数量外，可补充流程耗时或通过率。",
        "location": "成果", "suggestion": "使用实测结果说明测试覆盖和改进效果。",
    }],
    "summary": {
        "highlights": ["列出了课程隔离、检索引用和回归测试的职责。"],
        "core_improvements": ["补充实测指标", "说明关键技术决策"],
        "overall_comment": "合成演示报告，评分为预设样例。",
        "fit_assessment": "演示评价：技能方向与目标岗位匹配。",
    },
}
ORIGINAL_WEAK_POINTS = [{"knowledge_tag": "RAG引用", "reason": "引用结构还需要继续练习"}]
ORIGINAL_WEAK_SUMMARY = "建议复习 RAG 引用结构"
WEAK_POINTS = [
    {"tag": "试卷发布", "wrong_count": 1, "total_count": 1, "question_nos": [4],
     "suggestion": "补充课程归属对学习任务的影响和避免串课的作用。"},
    {"tag": "简历版本", "wrong_count": 1, "total_count": 1, "question_nos": [5],
     "suggestion": "补充来源标识如何用于追溯简历版本关系。"},
]
WEAK_SUMMARY = "合成演示成绩：第 4、5 题有失分。"


def course_snapshot() -> dict:
    return {
        "title": "Python 与 AI 应用工程（演示课程）",
        "description": "用于个人版流程验收的合成课程，覆盖 Python、SQL、RAG 和测试交付。",
        "chapters": CHAPTERS,
    }


def normalize_text(text: str) -> str:
    return re.sub(r"\s+", "", unicodedata.normalize("NFKC", text))


def read_pdf(path: Path) -> tuple[bytes, str]:
    import fitz

    with path.open("rb") as file:
        payload = file.read(MAX_PDF_BYTES + 1)
    if len(payload) > MAX_PDF_BYTES or not payload.startswith(b"%PDF-"):
        raise ValueError(f"{path.name} 不是 10 MiB 以内的 PDF")
    with fitz.open(stream=payload, filetype="pdf") as pdf:
        if pdf.needs_pass or not pdf.page_count:
            raise ValueError(f"{path.name} 为空或需要口令")
        extracted = "\n".join(page.get_text() for page in pdf)
    return payload, normalize_text(extracted)


def read_documents(directory: Path) -> tuple[bytes, bytes]:
    paper, paper_text = read_pdf(directory / PAPER_FILENAME)
    resume, resume_text = read_pdf(directory / RESUME_FILENAME)
    position = 0
    if "Python与AI应用工程阶段测验" not in paper_text or "演示" not in paper_text:
        raise ValueError("paper.pdf 缺少演示试卷标题")
    total_mark = re.search(r"总分:?(\d+)分", paper_text)
    if total_mark and int(total_mark[1]) != sum(item[4] for item in QUESTIONS):
        raise ValueError("paper.pdf 的试卷总分与演示数据不同")
    if any(word in paper_text for word in ("参考答案", "答案解析", "评分标准", "评分要点")):
        raise ValueError("paper.pdf 应为学生卷，不能包含答案或评分说明")
    for number, _, content, _, score, _ in QUESTIONS:
        stem = normalize_text(content)
        point_mark = rf"\(?{score}分\)?"
        number_mark = rf"{number}[.、:)]?"
        question = re.search(
            rf"{number_mark}(?:{point_mark}{re.escape(stem)}|{re.escape(stem)}{point_mark})",
            paper_text[position:],
        )
        if question is None:
            raise ValueError(f"paper.pdf 第 {number} 题的题号、内容或分值与演示数据不同")
        position += question.end()
    if normalize_text(resume_content) not in resume_text:
        raise ValueError("resume.pdf 的简历正文与演示数据不同")
    return paper, resume


async def insert(conn, table: str, row: dict) -> None:
    # Table and column names are supplied only by this script.
    params = ", ".join(f"${index}" for index in range(1, len(row) + 1))
    await conn.execute(
        f"INSERT INTO {table} ({', '.join(row)}) VALUES ({params})",
        *row.values(),
    )


async def lock_rows(conn, table: str, **keys) -> list[dict]:
    filters = " AND ".join(f"t.{name}=${index}" for index, name in enumerate(keys, 1))
    rows = await conn.fetch(f"SELECT to_jsonb(t) AS data FROM {table} t WHERE {filters} FOR UPDATE", *keys.values())
    return [row["data"] for row in rows]


def matches(row: dict, expected: dict) -> bool:
    return all(row.get(key) == (str(value) if isinstance(value, uuid.UUID) else value)
               for key, value in expected.items())


def rows_match(rows: list[dict], expected: list[dict]) -> bool:
    return len(rows) == len(expected) and all(
        any(matches(row, wanted) for row in rows) for wanted in expected
    )


def rubric(number: int) -> list[dict]:
    if number == 4:
        lines = [
            ("说明课程归属决定学生可见范围", 4),
            ("说明课程归属影响学习任务和成绩统计", 3),
            ("说明确认归属可以避免历史数据串课", 3),
        ]
        first_id = 51
    else:
        lines = [
            ("准确举出任意一项可追溯来源，如来源审查 ID、父版本 ID 或面试会话 ID", 8),
            ("说明所举来源可以用于追溯简历版本关系（演示评分项）", 2),
        ]
        first_id = 54
    return [
        {"id": uuid.UUID(f"30000000-0000-0000-0000-0000000000{index:02d}"),
         "question_id": question_id(number), "point_desc": description,
         "point_score": points, "is_active": True}
        for index, (description, points) in enumerate(lines, first_id)
    ]


def question_id(number: int) -> uuid.UUID:
    return uuid.UUID(f"30000000-0000-0000-0000-0000000000{10 + number:02d}")


async def seed(conn, pdfs: tuple[bytes, bytes] | None) -> list[str]:
    await conn.execute("SELECT pg_advisory_xact_lock(hashtextextended($1, 0))", "eduagent:seed-personal-demo")
    teacher_id = await conn.fetchval(
        "SELECT id FROM users WHERE tenant_id=$1 AND email=$2 AND role='teacher'",
        TENANT, "teacher01@eduagent.local",
    )
    student_ids = await conn.fetch(
        """SELECT id FROM users WHERE tenant_id=$1 AND role='student'
           AND email = ANY($2::text[]) ORDER BY email""",
        TENANT, ["student01@eduagent.local", "student02@eduagent.local"],
    )
    if teacher_id is None or len(student_ids) != 2:
        raise RuntimeError("缺少演示教师或学生账号，请先准备本地演示账号。")
    student01, student02 = (row["id"] for row in student_ids)
    now = datetime.now(timezone.utc)
    snapshot = course_snapshot()
    course = dict(id=COURSE_ID, tenant_id=TENANT, teacher_id=teacher_id,
                  draft=snapshot, published=snapshot, revision=1)
    classroom = dict(id=CLASS_ID, tenant_id=TENANT, teacher_id=teacher_id,
                     course_id=COURSE_ID, name="AI 工程实践班（演示）")
    sql_questions = [
        dict(id=question_id(number), tenant_id=TENANT, exam_id=EXAM_ID, question_no=number,
             question_type=kind, content=content, correct_answer=answer, score=score, knowledge_tag=tag)
        for number, kind, content, answer, score, tag in QUESTIONS
    ]
    exam_draft = {
        "title": "Python 与 AI 应用工程阶段测验（演示）",
        "description": "覆盖课程四章内容的合成试卷。",
        "questions": [
            {key: row[key] for key in ("question_type", "content", "correct_answer", "score", "knowledge_tag")}
            for row in sql_questions
        ],
    }
    exam = dict(id=EXAM_ID, tenant_id=TENANT, title=exam_draft["title"], description=exam_draft["description"],
                created_by=teacher_id, is_active=True, catalog_visible=True, authoring_draft=exam_draft,
                revision=1, assistant_turn_id=None)
    assignment = dict(exam_id=EXAM_ID, class_id=CLASS_ID, course_id=COURSE_ID)
    submission = dict(id=SUBMISSION_ID, tenant_id=TENANT, exam_id=EXAM_ID, student_id=student01,
                      source="online", status="published")
    reviews = [
        dict(id=uuid.UUID(f"30000000-0000-0000-0000-0000000000{30 + index:02d}"),
             submission_id=SUBMISSION_ID, question_id=row["id"], question_type=row["question_type"],
             knowledge_tag=row["knowledge_tag"], student_answer=answer, ai_score=score, final_score=score,
             ai_feedback="合成演示批语", needs_review=False, reviewed_by=teacher_id)
        for index, (row, answer, score) in enumerate(zip(
            sql_questions, ("A", "ABD", "正确", "课程归属决定可见范围和统计边界。", "保留父版本和来源审查 ID。"),
            (5, 6, 4, 8, 8), strict=True,
        ))
    ]
    version = dict(id=RESUME_VERSION_ID, tenant_id=TENANT, student_id=student01, name=RESUME_NAME,
                   content=resume_content, source="upload", parent_version_id=None,
                   source_review_id=None, source_interview_session_id=None)
    resume = dict(id=RESUME_REVIEW_ID, tenant_id=TENANT, student_id=student01, structured_data=STRUCTURED_RESUME,
                  status="done", work_state={}, work_stage="done", version_id=RESUME_VERSION_ID, error_msg=None)
    # Match the application writer's version-number lock before locking resume rows.
    await conn.execute("SELECT pg_advisory_xact_lock(hashtextextended($1, 0))", f"resume-version:{TENANT}:{student01}")
    root_data = {
        "teaching_courses": course,
        "teaching_classes": classroom,
        "exams": exam,
        "exam_submissions": submission,
        "resume_versions": version,
        "resume_reviews": resume,
    }
    roots = {table: await lock_rows(conn, table, id=row["id"]) for table, row in root_data.items()}
    messages = []
    if not any(roots.values()):
        await insert(conn, "teaching_courses", dict(course, published_at=now))
        await insert(conn, "teaching_classes", classroom)
        await insert(conn, "teaching_class_courses", dict(class_id=CLASS_ID, course_id=COURSE_ID, is_managed=True))
        await insert(conn, "teaching_course_classes", dict(class_id=CLASS_ID, course_id=COURSE_ID))
        await insert(conn, "exams", exam)
        for row in sql_questions:
            await insert(conn, "questions", row)
        for row in rubric(4) + rubric(5):
            await insert(conn, "scoring_points", row)
        await insert(conn, "teaching_exam_assignments", dict(assignment, published_at=now))
        for student_id in (student01, student02):
            await insert(conn, "teaching_class_members", dict(class_id=CLASS_ID, student_id=student_id))
            await insert(conn, "teaching_exam_members", dict(exam_id=EXAM_ID, student_id=student_id))
        for index, chapter in enumerate(CHAPTERS):
            status = ("completed", "in_progress", "not_started", "not_started")[index]
            await insert(conn, "learning_progress", dict(
                id=uuid.uuid5(NAMESPACE, f"progress:{COURSE_ID}:{student01}:{chapter['id']}"),
                tenant_id=TENANT, student_id=student01, course_id=COURSE_ID, chapter_id=f"{chapter['id']}:0",
                status=status, started_at=now if index < 2 else None, completed_at=now if index == 0 else None,
            ))
        await insert(conn, "exam_submissions", dict(
            submission, submitted_at=now, published_at=now, weak_points=WEAK_POINTS, weak_points_summary=WEAK_SUMMARY,
        ))
        for row in reviews:
            await insert(conn, "exam_reviews", dict(row, reviewed_at=now))
        number = await conn.fetchval(
            "SELECT COALESCE(MAX(version_no),0)+1 FROM resume_versions WHERE tenant_id=$1 AND student_id=$2",
            TENANT, student01,
        )
        await insert(conn, "resume_versions", dict(version, version_no=number))
        await insert(conn, "resume_reviews", dict(resume, **RESUME_REPORT))
        messages.append("新建本批演示数据：1 门课程（4 章）、1 份试卷（5 题）、1 份简历。")
        roots = {table: await lock_rows(conn, table, id=row["id"]) for table, row in root_data.items()}

    # IDs alone do not establish ownership or identify original synthetic content.
    exam_matches = all(rows_match(roots[table], [root_data[table]]) for table in
                       ("teaching_courses", "teaching_classes", "exams"))
    if exam_matches:
        exam_matches = (
            rows_match(await lock_rows(conn, "teaching_exam_assignments", exam_id=EXAM_ID), [assignment])
            and rows_match(await lock_rows(conn, "questions", exam_id=EXAM_ID), sql_questions)
        )
    if exam_matches:
        fourth = await lock_rows(conn, "scoring_points", question_id=question_id(4))
        fifth = await lock_rows(conn, "scoring_points", question_id=question_id(5))
        if rows_match(fourth, rubric(4)) and not fifth:
            for row in rubric(5):
                await insert(conn, "scoring_points", row)
            messages.append("已补齐第 5 题评分点。")
        original_submission = dict(
            submission, weak_points=ORIGINAL_WEAK_POINTS, weak_points_summary=ORIGINAL_WEAK_SUMMARY,
        )
        if rows_match(roots["exam_submissions"], [original_submission]):
            scored = await lock_rows(conn, "exam_reviews", submission_id=SUBMISSION_ID)
            untouched = [dict(row, teacher_score=None, teacher_comment=None, ai_raw_result=None) for row in reviews]
            if rows_match(scored, untouched):
                await conn.execute(
                    "UPDATE exam_submissions SET weak_points=$2, weak_points_summary=$3 WHERE id=$1",
                    SUBMISSION_ID, WEAK_POINTS, WEAK_SUMMARY,
                )
                messages.append("已将原演示成绩的薄弱点修正为第 4、5 题。")
        if pdfs and matches(roots["exams"][0], dict(paper_pdf=None, paper_filename=None)):
            await conn.execute(
                "UPDATE exams SET paper_pdf=$2, paper_filename=$3 WHERE id=$1 AND paper_pdf IS NULL AND paper_filename IS NULL",
                EXAM_ID, pdfs[0], PAPER_FILENAME,
            )
            messages.append("已绑定演示试卷 PDF。")
    else:
        messages.append("课程、班级或试卷与原演示数据不匹配，已跳过试卷增补。")

    resume_matches = rows_match(roots["resume_versions"], [version])
    if resume_matches and rows_match(roots["resume_reviews"], [dict(resume, work_pdf=None, **ORIGINAL_RESUME_REPORT)]):
        await conn.execute(
            "UPDATE resume_reviews SET pdf_minio_path=$2, scores=$3, issues=$4, summary=$5 WHERE id=$1",
            RESUME_REVIEW_ID, RESUME_REPORT["pdf_minio_path"], RESUME_REPORT["scores"],
            RESUME_REPORT["issues"], RESUME_REPORT["summary"],
        )
        roots["resume_reviews"] = await lock_rows(conn, "resume_reviews", id=RESUME_REVIEW_ID)
        messages.append("已更新原合成简历的演示报告。")
    if resume_matches and rows_match(roots["resume_reviews"], [dict(resume, work_pdf=None, **RESUME_REPORT)]):
        if pdfs:
            await conn.execute(
                "UPDATE resume_reviews SET work_pdf=$2 WHERE id=$1 AND status='done' AND work_pdf IS NULL",
                RESUME_REVIEW_ID, pdfs[1],
            )
            messages.append("已绑定演示简历 PDF。")
    elif not (resume_matches and rows_match(roots["resume_reviews"], [dict(resume, **RESUME_REPORT)])):
        messages.append("简历或报告与原演示数据不匹配，已跳过简历增补。")
    return messages


async def main(pdf_dir: Path | None) -> None:
    pdfs = read_documents(pdf_dir) if pdf_dir is not None else None
    settings = get_settings()
    conn = await asyncpg.connect(
        host=settings.db_host, port=settings.db_port, database=settings.db_name,
        user=settings.db_user, password=settings.db_password,
    )
    try:
        await conn.set_type_codec("jsonb", schema="pg_catalog", encoder=json.dumps, decoder=json.loads)
        async with conn.transaction():
            messages = await seed(conn, pdfs)
        for message in messages or ["演示记录已存在，本次没有写入。"]:
            print(message)
        print(f"course_id={COURSE_ID} exam_id={EXAM_ID} resume_review_id={RESUME_REVIEW_ID}")
    finally:
        await conn.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="写入 EduAgent 本地合成演示数据。")
    parser.add_argument("--pdf-dir", type=Path, help="包含 paper.pdf 和 resume.pdf 的目录")
    args = parser.parse_args()
    asyncio.run(main(args.pdf_dir))
