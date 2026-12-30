"""Access predicates for class-scoped exams. Unassigned papers use their existing visibility rules."""

from fastapi import HTTPException
from sqlalchemy import text

from backend.core.course_scope import is_managed


def student_exam_scope(exam_id: str, *, owner_column: str | None = None) -> str:
    # Expressions come from server-side SQL, never from the request.
    owner_access = f""" OR (:allow_owner AND {owner_column} = :viewer AND EXISTS (
        SELECT 1 FROM users teacher WHERE teacher.id = :viewer AND teacher.role = 'teacher' AND teacher.is_active
    ))""" if owner_column else ""
    return f"""(
        NOT EXISTS (SELECT 1 FROM teaching_exam_assignments assignment WHERE assignment.exam_id = {exam_id})
        OR EXISTS (
            SELECT 1 FROM teaching_exam_members member
            JOIN users student ON student.id = member.student_id AND student.role = 'student' AND student.is_active
            WHERE member.exam_id = {exam_id} AND member.student_id = :viewer
        ){owner_access}
    )"""


def teacher_exam_scope(exam_id: str) -> str:
    return f"""NOT EXISTS (
        SELECT 1 FROM teaching_exam_assignments assignment
        JOIN teaching_classes classroom ON classroom.id = assignment.class_id
        WHERE assignment.exam_id = {exam_id} AND NOT EXISTS (
            SELECT 1 FROM users teacher WHERE teacher.id = :viewer AND teacher.id = classroom.teacher_id
              AND teacher.tenant_id = classroom.tenant_id AND teacher.role = 'teacher' AND teacher.is_active
        )
    )"""


async def owned_class(db, class_id, teacher, *, lock=False):
    query = """
        SELECT id, name, course_id, created_at FROM teaching_classes
        WHERE id = :id AND tenant_id = :tenant AND teacher_id = :teacher
    """
    result = await db.execute(text(query + (" FOR UPDATE" if lock else "")), {
        "id": class_id, "tenant": teacher["tenant_id"], "teacher": teacher["user_id"],
    })
    row = result.mappings().one_or_none()
    if row is None:
        raise HTTPException(404, "班级不存在")
    return row


async def class_course_ids(db, classroom):
    selected = (await db.execute(text("""
        SELECT course_id FROM teaching_class_courses WHERE class_id = :id ORDER BY course_id
    """), {"id": classroom["id"]})).scalars().all()
    return list(selected) or [classroom["course_id"]]


async def available_class_courses(db, classroom, teacher, selected):
    public = [course for course in selected if not is_managed(course)]
    assigned = (await db.execute(text("""
        SELECT c.id, c.published->>'title' AS title,
               ARRAY(SELECT (chapter->>'id') || :suffix FROM jsonb_array_elements(c.published->'chapters') chapter) AS chapters
        FROM teaching_courses c JOIN teaching_course_classes a ON a.course_id = c.id
        WHERE a.class_id = :id AND c.tenant_id = :tenant AND c.teacher_id = :teacher
          AND c.published IS NOT NULL ORDER BY c.published_at DESC, c.id
    """), {"id": classroom["id"], "tenant": teacher["tenant_id"],
            "teacher": teacher["user_id"], "suffix": ":0"})).mappings().all()
    return {**{row["id"]: row for row in assigned},
            **{course: {"title": None, "chapters": None} for course in public}}


async def assign_exam(db, exam_id, class_id, teacher, *, course_id=None):
    classroom = await owned_class(db, class_id, teacher, lock=True)
    selected_ids = await class_course_ids(db, classroom)
    available = await available_class_courses(db, classroom, teacher, selected_ids)
    if not available:
        raise HTTPException(422, "班级暂无已发布的课程")
    if course_id is None and len(available) > 1:
        raise HTTPException(422, "多课程班级发布试卷时必须选择课程")
    selected = course_id or next(iter(available))
    if selected not in available:
        raise HTTPException(404, "所选课程不属于当前班级")
    params = {"exam": exam_id, "classroom": class_id, "tenant": teacher["tenant_id"], "course": selected}
    await db.execute(text("""
        INSERT INTO teaching_exam_assignments(exam_id, class_id, course_id) VALUES (:exam, :classroom, :course)
    """), params)
    roster = await db.execute(text("""
        INSERT INTO teaching_exam_members(exam_id, student_id)
        SELECT :exam, member.student_id FROM teaching_class_members member
        JOIN users student ON student.id = member.student_id
        WHERE member.class_id = :classroom AND student.tenant_id = :tenant
          AND student.role = 'student' AND student.is_active
    """), params)
    if roster.rowcount == 0:
        raise HTTPException(409, "至少有一名学生加入班级后才能发布班级试卷")
