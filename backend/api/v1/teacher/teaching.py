import csv
import io
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import Response
from urllib.parse import quote
from sqlalchemy import text

from backend.core.access import active_teacher
from backend.core.teaching_scope import available_class_courses, class_course_ids, owned_class
from backend.dependencies import AsyncSessionLocal
from backend.repositories.classes import owned_exam
from backend.schemas.teaching import ClassCourses, ClassRequest, ExamCourse, RemediationRequest


router = APIRouter()


@router.get("/classes")
async def list_classes(teacher: dict = Depends(active_teacher)):
    async with AsyncSessionLocal() as db:
        classes = (await db.execute(text("""
            SELECT c.id, c.name, c.course_id, count(student.id) AS member_count,
                   ARRAY(SELECT course_id FROM teaching_class_courses WHERE class_id = c.id ORDER BY course_id) AS course_ids
            FROM teaching_classes c
            LEFT JOIN teaching_class_members member ON member.class_id = c.id
            LEFT JOIN users student ON student.id = member.student_id AND student.tenant_id = c.tenant_id
              AND student.role = 'student' AND student.is_active
            WHERE c.tenant_id = :tenant AND c.teacher_id = :teacher
            GROUP BY c.id ORDER BY c.created_at DESC, c.id
        """), {"tenant": teacher["tenant_id"], "teacher": teacher["user_id"]})).mappings()
        items = [dict(row) for row in classes]
        for item in items:
            item["course_ids"] = item["course_ids"] or ([item["course_id"]] if item["course_id"] else [])
        courses = (await db.execute(text("""
            SELECT course_id FROM knowledge_document_versions
            WHERE tenant_id = :tenant AND btrim(course_id) <> '' GROUP BY course_id ORDER BY course_id
        """), {"tenant": teacher["tenant_id"]})).scalars().all()
        managed = (await db.execute(text("""
            SELECT id, draft->>'title' AS title FROM teaching_courses
            WHERE tenant_id=:tenant AND teacher_id=:teacher ORDER BY updated_at DESC
        """), {"tenant": teacher["tenant_id"], "teacher": teacher["user_id"]})).all()
    return {"items": items, "courses": [*courses, *(r.id for r in managed)],
            "course_titles": {r.id: r.title for r in managed}}


@router.post("/classes", status_code=201)
async def create_class(req: ClassRequest, teacher: dict = Depends(active_teacher)):
    selected = req.selected_courses
    if not selected:
        raise HTTPException(422, "至少选择一门课程")
    params = {"id": uuid4(), "tenant": teacher["tenant_id"], "teacher": teacher["user_id"], **req.model_dump(),
              "course_ids": selected}
    async with AsyncSessionLocal.begin() as db:
        valid = (await db.execute(text("""
            SELECT course_id FROM knowledge_document_versions
            WHERE tenant_id = :tenant AND course_id = ANY(CAST(:course_ids AS TEXT[]))
            UNION
            SELECT id FROM teaching_courses
            WHERE tenant_id = :tenant AND teacher_id = :teacher AND id = ANY(CAST(:course_ids AS TEXT[]))
        """), params)).scalars().all()
        if set(valid) != set(selected):
            raise HTTPException(404, "课程不存在或未导入讲义")
        await db.execute(text("""
            INSERT INTO teaching_classes(id, tenant_id, teacher_id, course_id, name)
            VALUES (:id, :tenant, :teacher, :course_id, :name)
        """), {**params, "course_id": selected[0]})
        await db.execute(text("""
            INSERT INTO teaching_class_courses(class_id, course_id, is_managed)
            SELECT :id, item, item LIKE 'tc-%' FROM unnest(CAST(:course_ids AS TEXT[])) item
            ON CONFLICT DO NOTHING
        """), params)
        await db.execute(text("""
            INSERT INTO teaching_course_classes(course_id, class_id)
            SELECT id, :id FROM teaching_courses
            WHERE tenant_id = :tenant AND teacher_id = :teacher
              AND published IS NOT NULL AND id = ANY(CAST(:course_ids AS TEXT[]))
            ON CONFLICT DO NOTHING
        """), params)
    return {"id": params["id"], **req.model_dump(), "course_id": selected[0],
            "course_ids": selected, "member_count": 0}


@router.get("/classes/{class_id}")
async def class_detail(class_id: UUID, teacher: dict = Depends(active_teacher), course_id: str | None = None):
    async with AsyncSessionLocal() as db:
        classroom = await owned_class(db, class_id, teacher)
        params = {"id": class_id, "course": classroom["course_id"], "tenant": teacher["tenant_id"]}
        selected_ids = await class_course_ids(db, classroom)
        options = await available_class_courses(db, classroom, teacher, selected_ids)
        selected = course_id or (classroom["course_id"] if classroom["course_id"] in options else next(iter(options), None))
        if selected and selected not in options:
            raise HTTPException(404, "该课程未发布到此班级")
        params.update(course=selected, chapters=options[selected]["chapters"] if selected else None)
        members = (await db.execute(text("""
            SELECT student.id, student.username, member.joined_at,
                   count(progress.chapter_id) FILTER (WHERE progress.status = 'completed') AS completed_chapters,
                   count(progress.chapter_id) FILTER (WHERE progress.status = 'in_progress') AS ongoing_chapters
            FROM teaching_class_members member
            JOIN users student ON student.id = member.student_id AND student.tenant_id = :tenant
              AND student.role = 'student' AND student.is_active
            LEFT JOIN learning_progress progress ON progress.student_id = student.id
              AND progress.tenant_id = student.tenant_id AND progress.course_id = :course
              AND (CAST(:chapters AS TEXT[]) IS NULL OR progress.chapter_id = ANY(CAST(:chapters AS TEXT[])))
            WHERE member.class_id = :id
            GROUP BY student.id, member.joined_at ORDER BY member.joined_at, student.id
        """), params)).mappings().all()
        exams = (await db.execute(text("""
            SELECT e.id, e.title, allocation.course_id, allocation.published_at
            FROM teaching_exam_assignments allocation JOIN exams e ON e.id = allocation.exam_id
            WHERE allocation.class_id = :id AND e.tenant_id = :tenant
            ORDER BY allocation.published_at DESC, e.id
        """), params)).mappings().all()
    return {**dict(classroom), "course_ids": selected_ids, "members": [dict(row) for row in members], "exams": [dict(row) for row in exams],
            "progress_course_id": selected, "progress_courses": [
                {"id": key, "total": len(course["chapters"]) if course["chapters"] is not None else None,
                 "title": course["title"]}
                for key, course in options.items()
            ]}


@router.put("/exams/{exam_id}/course")
async def confirm_exam_course(exam_id: UUID, req: ExamCourse, teacher: dict = Depends(active_teacher)):
    async with AsyncSessionLocal.begin() as db:
        exam = await owned_exam(db, exam_id, teacher)
        if exam["course_id"]:
            raise HTTPException(409, "该试卷已经确认课程")
        classroom = await owned_class(db, exam["class_id"], teacher, lock=True)
        available = await available_class_courses(db, classroom, teacher, await class_course_ids(db, classroom))
        if req.course_id not in available:
            raise HTTPException(404, "课程不属于该班级")
        updated = await db.execute(text("""
            UPDATE teaching_exam_assignments SET course_id=:course WHERE exam_id=:exam AND course_id IS NULL
        """), {"course": req.course_id, "exam": exam_id})
        if not updated.rowcount:
            raise HTTPException(409, "该试卷已经确认课程")
    return {"exam_id": str(exam_id), "course_id": req.course_id}


@router.put("/classes/{class_id}/courses")
async def update_class_courses(class_id: UUID, req: ClassCourses, teacher: dict = Depends(active_teacher)):
    selected = list(dict.fromkeys(req.course_ids))
    if not selected:
        raise HTTPException(422, "至少选择一门课程")
    async with AsyncSessionLocal.begin() as db:
        await owned_class(db, class_id, teacher, lock=True)
        valid = (await db.execute(text("""
            SELECT course_id FROM knowledge_document_versions
            WHERE tenant_id=:tenant AND course_id = ANY(CAST(:ids AS TEXT[]))
            UNION
            SELECT id FROM teaching_courses
            WHERE tenant_id=:tenant AND teacher_id=:teacher AND id = ANY(CAST(:ids AS TEXT[]))
        """), {"tenant": teacher["tenant_id"], "teacher": teacher["user_id"], "ids": selected})).scalars().all()
        if set(valid) != set(selected):
            raise HTTPException(404, "所选课程不存在或不属于当前教师")
        await db.execute(text("DELETE FROM teaching_class_courses WHERE class_id=:id"), {"id": class_id})
        await db.execute(text("""
            INSERT INTO teaching_class_courses(class_id, course_id, is_managed)
            SELECT :id, item, item LIKE 'tc-%' FROM unnest(CAST(:ids AS TEXT[])) item
        """), {"id": class_id, "ids": selected})
        await db.execute(text("""
            DELETE FROM teaching_course_classes
            WHERE class_id = :id AND NOT (course_id = ANY(CAST(:ids AS TEXT[])))
        """), {"id": class_id, "ids": selected})
        await db.execute(text("""
            INSERT INTO teaching_course_classes(course_id, class_id)
            SELECT id, :id FROM teaching_courses
            WHERE tenant_id = :tenant AND teacher_id = :teacher
              AND published IS NOT NULL AND id = ANY(CAST(:ids AS TEXT[]))
            ON CONFLICT DO NOTHING
        """), {"id": class_id, "tenant": teacher["tenant_id"], "teacher": teacher["user_id"], "ids": selected})
        await db.execute(text("UPDATE teaching_classes SET course_id=:course WHERE id=:id"),
                         {"id": class_id, "course": selected[0]})
    return {"class_id": class_id, "course_ids": selected}


_PUBLISHED_LOSSES = """
    SELECT s.id AS submission_id, s.student_id,
           coalesce(nullif(r.knowledge_tag, ''), nullif(q.knowledge_tag, '')) AS tag,
           q.score - coalesce(r.final_score, r.ai_score) AS lost_points,
           q.question_type IN ('single_choice', 'multi_choice', 'judge')
              AND nullif(btrim(q.correct_answer), '') IS NOT NULL AS can_retest
    FROM teaching_exam_members member
    JOIN exam_submissions s ON s.exam_id = member.exam_id AND s.student_id = member.student_id
      AND s.tenant_id = :tenant AND s.status = 'published'
    JOIN exam_reviews r ON r.submission_id = s.id
    JOIN questions q ON q.id = r.question_id AND q.exam_id = s.exam_id AND q.tenant_id = s.tenant_id
    WHERE member.exam_id = :exam AND coalesce(r.final_score, r.ai_score) < q.score
"""


async def _load_exam_roster(db, params: dict):
    rows = (await db.execute(text("""
        SELECT u.id AS student_id, u.username, s.id AS submission_id, s.status,
               s.submitted_at, s.published_at,
               scores.score, scores.full_score
        FROM teaching_exam_members member
        JOIN users u ON u.id = member.student_id AND u.tenant_id = :tenant
        LEFT JOIN exam_submissions s ON s.exam_id = member.exam_id AND s.student_id = member.student_id
          AND s.tenant_id = u.tenant_id
        LEFT JOIN LATERAL (
            SELECT sum(coalesce(er.final_score, er.ai_score))::float AS score,
                   sum(q.score)::float AS full_score
            FROM exam_reviews er
            JOIN questions q ON q.id = er.question_id AND q.exam_id = s.exam_id AND q.tenant_id = s.tenant_id
            WHERE er.submission_id = s.id AND s.status = 'published'
        ) scores ON TRUE
        WHERE member.exam_id = :exam ORDER BY u.username, u.id
    """), params)).mappings().all()
    roster = []
    graded = []
    for row in rows:
        item = dict(row)
        score = item.get("score")
        full = item.get("full_score")
        if item["status"] == "published" and full and full > 0 and score is not None:
            rate = round(score / full, 4)
            item["score_rate"] = rate
            graded.append((score, full, rate))
        else:
            item["score_rate"] = None
        roster.append(item)
    if graded:
        avg_score = round(sum(s for s, _, _ in graded) / len(graded), 2)
        max_score = max(s for s, _, _ in graded)
        min_score = min(s for s, _, _ in graded)
        full_score = graded[0][1]
        pass_rate = round(sum(1 for _, _, r in graded if r >= 0.6) / len(graded), 4)
        stats = {
            "graded_count": len(graded), "avg_score": avg_score, "max_score": max_score,
            "min_score": min_score, "full_score": full_score, "pass_rate": pass_rate,
        }
    else:
        stats = {
            "graded_count": 0, "avg_score": None, "max_score": None,
            "min_score": None, "full_score": None, "pass_rate": None,
        }
    return roster, stats


@router.get("/exams/{exam_id}")
async def exam_report(exam_id: UUID, teacher: dict = Depends(active_teacher)):
    params = {"exam": exam_id, "tenant": teacher["tenant_id"]}
    async with AsyncSessionLocal() as db:
        exam = await owned_exam(db, exam_id, teacher)
        roster, stats = await _load_exam_roster(db, params)
        weak = (await db.execute(text(f"""
            WITH losses AS ({_PUBLISHED_LOSSES})
            SELECT tag, count(*) AS wrong_count, count(DISTINCT student_id) AS affected_students,
                   count(DISTINCT student_id) FILTER (WHERE can_retest) AS eligible_students,
                   sum(lost_points) AS lost_points
            FROM losses WHERE tag IS NOT NULL AND btrim(tag) <> ''
            GROUP BY tag ORDER BY affected_students DESC, lost_points DESC, tag
        """), params)).mappings().all()
        remediation = (await db.execute(text("""
            SELECT task.knowledge_tag AS tag, count(*) AS assigned,
                   count(*) FILTER (WHERE task.status = 'completed') AS completed,
                   count(first_retest.id) AS retested,
                   avg((first_retest.result->'comparison'->>'percentage_delta')::numeric) AS mean_delta
            FROM teaching_exam_members member
            JOIN exam_submissions s ON s.exam_id = member.exam_id AND s.student_id = member.student_id
              AND s.tenant_id = :tenant
            JOIN learning_tasks task ON task.tenant_id = s.tenant_id AND task.student_id = s.student_id
              AND task.source_type = 'assigned_exam' AND task.source_id = CAST(s.id AS text)
            LEFT JOIN LATERAL (
                SELECT r.id, r.result FROM learning_retests r
                WHERE r.task_id = task.id AND r.tenant_id = task.tenant_id
                  AND r.student_id = task.student_id AND r.status = 'completed'
                ORDER BY r.completed_at, r.id LIMIT 1
            ) first_retest ON TRUE
            WHERE member.exam_id = :exam
            GROUP BY task.knowledge_tag ORDER BY task.knowledge_tag
        """), params)).mappings().all()
    return {
        **exam, "expected": len(roster), "submitted": sum(row["submission_id"] is not None for row in roster),
        "published": sum(row["status"] == "published" for row in roster), "stats": stats,
        "roster": roster, "weak_points": [dict(row) for row in weak],
        "remediation": [dict(row) for row in remediation],
    }


_STATUS_LABELS = {
    "ai_processing": "批改中", "pending_review": "待复核",
    "submitted": "可重交", "reviewed": "已复核", "published": "已发布成绩",
}


@router.get("/exams/{exam_id}/export")
async def export_exam_report(exam_id: UUID, teacher: dict = Depends(active_teacher)):
    params = {"exam": exam_id, "tenant": teacher["tenant_id"]}
    async with AsyncSessionLocal() as db:
        exam = await owned_exam(db, exam_id, teacher)
        roster, _ = await _load_exam_roster(db, params)
    buffer = io.StringIO()
    buffer.write("\ufeff")
    writer = csv.writer(buffer)
    writer.writerow(["学生", "提交状态", "最终得分", "满分", "得分率", "提交时间", "发布时间"])
    for row in roster:
        writer.writerow([
            row["username"],
            _STATUS_LABELS.get(row["status"] or "", "未交"),
            "" if row["score"] is None else round(row["score"], 2),
            "" if row["full_score"] is None else round(row["full_score"], 2),
            "" if row["score_rate"] is None else f"{row['score_rate'] * 100:.1f}%",
            row["submitted_at"].isoformat() if row["submitted_at"] else "",
            row["published_at"].isoformat() if row["published_at"] else "",
        ])
    filename = f"{exam['title']}-成绩.csv".replace("/", "_").replace("\\", "_")
    return Response(
        content=buffer.getvalue().encode("utf-8"),
        media_type="text/csv; charset=utf-8",
        headers={
            "Content-Disposition": f"attachment; filename*=UTF-8''{quote(filename, safe='')}",
            "Cache-Control": "private, no-store",
        },
    )


@router.post("/exams/{exam_id}/remediation")
async def assign_remediation(exam_id: UUID, req: RemediationRequest, teacher: dict = Depends(active_teacher)):
    params = {"exam": exam_id, "tenant": teacher["tenant_id"], "tag": req.knowledge_tag}
    async with AsyncSessionLocal.begin() as db:
        exam = await owned_exam(db, exam_id, teacher)
        if exam["course_id"] is None:
            raise HTTPException(409, "请先确认试卷所属课程，再布置补学")
        result = (await db.execute(text(f"""
            WITH targets AS (
                SELECT DISTINCT submission_id, student_id FROM ({_PUBLISHED_LOSSES}) losses
                WHERE tag = :tag AND btrim(tag) <> '' AND can_retest
            ), inserted AS (
                INSERT INTO learning_tasks(id, tenant_id, student_id, course_id, title, source_type, source_id, knowledge_tag)
                SELECT uuid_generate_v4(), :tenant, student_id, :course, :title, 'assigned_exam',
                       CAST(submission_id AS text), :tag
                FROM targets ORDER BY student_id
                ON CONFLICT (tenant_id,student_id,source_type,source_id,(coalesce(knowledge_tag,'')))
                    WHERE source_id IS NOT NULL DO NOTHING
                RETURNING id
            )
            SELECT (SELECT count(*) FROM targets) AS eligible, (SELECT count(*) FROM inserted) AS created
        """), {**params, "course": exam["course_id"], "title": f"教师补学 · {req.knowledge_tag}"})).mappings().one()
        if not result["eligible"]:
            raise HTTPException(409, "该知识点没有可布置复测的已发布客观错题")
    return dict(result)
