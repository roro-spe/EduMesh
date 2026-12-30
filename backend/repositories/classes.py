from fastapi import HTTPException
from sqlalchemy import text

from backend.core.course_scope import is_managed


async def invited_class(db, class_id, student, *, lock=False):
    query = """
        SELECT c.id, c.name, c.course_id, c.teacher_id, member.student_id IS NOT NULL AS joined,
               ARRAY(SELECT course_id FROM teaching_class_courses WHERE class_id = c.id ORDER BY course_id) AS course_ids
        FROM teaching_classes c JOIN users teacher ON teacher.id = c.teacher_id
          AND teacher.tenant_id = c.tenant_id AND teacher.role = 'teacher' AND teacher.is_active
        LEFT JOIN teaching_class_members member ON member.class_id = c.id AND member.student_id = :student
        WHERE c.id = :id AND c.tenant_id = :tenant
    """
    result = await db.execute(text(query + (" FOR UPDATE OF c" if lock else "")), {
        "id": class_id, "tenant": student["tenant_id"], "student": student["user_id"],
    })
    row = result.mappings().one_or_none()
    if row is None:
        raise HTTPException(404, "班级邀请不可用")
    data = dict(row)
    teacher_id = data.pop("teacher_id")
    raw_ids = data["course_ids"] or ([data["course_id"]] if data["course_id"] else [])
    published_rows = (await db.execute(text("""
        SELECT c.id, c.published->>'title' AS title
        FROM teaching_courses c
        JOIN teaching_course_classes a ON a.course_id = c.id
        WHERE a.class_id = :id AND c.tenant_id = :tenant AND c.teacher_id = :teacher
          AND c.published IS NOT NULL
        ORDER BY c.published_at DESC, c.id
    """), {"id": class_id, "tenant": student["tenant_id"], "teacher": teacher_id})).all()
    course_titles = {r.id: r.title for r in published_rows if r.title}
    public_ids = [cid for cid in raw_ids if not is_managed(cid)]
    visible_ids = list(dict.fromkeys([*public_ids, *(r.id for r in published_rows)]))
    data["course_ids"] = visible_ids
    data["course_titles"] = course_titles
    if is_managed(data["course_id"]) and data["course_id"] not in course_titles:
        data["course_id"] = visible_ids[0] if visible_ids else ""
    return data


async def owned_exam(db, exam_id, teacher):
    row = (await db.execute(text("""
        SELECT e.id, e.title, c.id AS class_id, c.name AS class_name,
               allocation.course_id, allocation.published_at
        FROM teaching_exam_assignments allocation
        JOIN teaching_classes c ON c.id = allocation.class_id
        JOIN exams e ON e.id = allocation.exam_id AND e.tenant_id = c.tenant_id AND e.created_by = c.teacher_id
        WHERE e.id = :exam AND c.tenant_id = :tenant AND c.teacher_id = :teacher
    """), {"exam": exam_id, "tenant": teacher["tenant_id"], "teacher": teacher["user_id"]})).mappings().one_or_none()
    if row is None:
        raise HTTPException(404, "班级试卷不存在")
    return dict(row)
