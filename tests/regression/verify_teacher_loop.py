"""Teacher classroom loop. Run only against the dedicated EduAgent QA database."""

import asyncio
from contextlib import asynccontextmanager
from datetime import date, datetime, timedelta
from io import BytesIO
import os
import re
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch
from uuid import uuid4

from docx import Document
from fastapi.responses import Response
import httpx
from sqlalchemy import text

from tests.regression.closed_loop_fixture import COURSE, DOCUMENT, configure, make_app
from tests.regression.verify_stage1 import sse_events

TAG = "事务一致性"
TITLE = "班级事务小测"
QUESTION = {
    "content": "事务失败时如何处理？ A 继续执行 B 回滚",
    "correct_answer": "B", "question_type": "single_choice", "score": 10, "knowledge_tag": TAG,
}


def answer_document():
    document = Document()
    document.add_paragraph("第1题")
    document.add_paragraph("A")
    buffer = BytesIO()
    document.save(buffer)
    return buffer.getvalue()


def teacher_app(prefix, password):
    if re.fullmatch(r"teacher-loop-[a-f0-9]{12}", prefix) is None:
        raise RuntimeError("Expected a dedicated synthetic tenant prefix")
    from backend.agents.exam import nodes
    from backend.agents.exam.state import WeakPointsReport
    from backend.agents.exam.worker import _grade
    from backend.agents.qa import nodes as qa_nodes
    from backend.api.v1.auth import pwd_context
    from backend.core.durable_worker import run_worker
    from backend.dependencies import AsyncSessionLocal

    app = make_app(prefix, password)
    base_lifespan = app.router.lifespan_context

    @asynccontextmanager
    async def lifespan(app):
        async with base_lifespan(app):
            async with AsyncSessionLocal.begin() as db:
                for suffix, role, tenant in (
                    ("colleague", "teacher", prefix), ("late", "student", prefix),
                    ("outside-teacher", "teacher", prefix + "-outside"),
                ):
                    actor = {"user_id": str(uuid4()), "tenant_id": tenant, "role": role, "username": f"{prefix}-{suffix}"}
                    await db.execute(text("""
                        INSERT INTO users(id, tenant_id, username, email, password_hash, role)
                        VALUES (:user_id, :tenant_id, :username, :email, :password, :role)
                    """), {**actor, "email": f"{actor['username']}@example.test", "password": pwd_context.hash(password)})
                    app.state.actors[suffix] = actor
            summary = WeakPointsReport(weak_points=[], overall_summary="合成测试建议")
            from langchain_core.messages import AIMessage

            def rank(_query, candidates, top_k):
                return [SimpleNamespace(**item, score=0.97) for item in candidates[:top_k]], 0.97

            with (
                patch.object(nodes, "get_structured_llm", return_value=SimpleNamespace(ainvoke=AsyncMock(return_value=summary))),
                patch.object(qa_nodes, "get_llm", return_value=SimpleNamespace(
                    ainvoke=AsyncMock(return_value=AIMessage(content="根据合成讲义，操作失败后应回滚。")),
                )),
                patch("backend.core.reranker.BGEReranker.get_instance",
                      return_value=SimpleNamespace(rerank_with_confidence=rank)),
            ):
                worker = asyncio.create_task(run_worker("exam_submission", f"""
                    SELECT id FROM exam_submissions
                    WHERE tenant_id = '{prefix}' AND status = 'ai_processing' AND work_state IS NOT NULL
                    ORDER BY submitted_at, id
                """, _grade))
                try:
                    yield
                finally:
                    worker.cancel()
                    await asyncio.gather(worker, return_exceptions=True)

    app.router.lifespan_context = lifespan

    @app.get("/fixture/answer.docx")
    async def download_answer():
        return Response(answer_document(), media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document")

    return app


async def run():
    prefix = f"teacher-loop-{uuid4().hex[:12]}"
    password = uuid4().hex
    app = teacher_app(prefix, password)
    async with app.router.lifespan_context(app), httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test/api/v1/",
    ) as client:
        headers = {}
        for suffix, actor in app.state.actors.items():
            result = await client.post("auth/login", json={"username": actor["username"], "password": password})
            headers[suffix] = {"Authorization": "Bearer " + result.raise_for_status().json()["access_token"]}

        async def call(method, url, expected=200, actor="teacher", *, stream=False, **kwargs):
            response = await client.request(method, url, headers=headers[actor], **kwargs)
            assert response.status_code == expected, f"{method} {url} [{actor}]: {response.status_code} {response.text}"
            return sse_events(response) if stream else response.json()

        await call("POST", "teaching/classes", 403, "student", json={"name": "合成班级", "course_id": COURSE})
        await call("POST", "teaching/classes", 404, "outside-teacher", json={"name": "外租户", "course_id": COURSE})
        classroom = await call("POST", "teaching/classes", 201, json={"name": "合成班级", "course_id": COURSE})
        invite = f"teaching/invitations/{classroom['id']}"
        detail = f"teaching/classes/{classroom['id']}"
        second_classroom = await call(
            "POST", "teaching/classes", 201,
            json={"name": "第二个合成班级", "course_id": COURSE},
        )
        assert second_classroom["id"] != classroom["id"]
        listed_classes = (await call("GET", "teaching/classes"))["items"]
        assert {item["id"] for item in listed_classes} >= {classroom["id"], second_classroom["id"]}
        print("PASS repeated classroom creation keeps separate records", flush=True)
        from backend.dependencies import AsyncSessionLocal
        second_course = "qa-closed-loop-second-course"
        async with AsyncSessionLocal.begin() as db:
            await db.execute(text("""
                INSERT INTO knowledge_document_versions(tenant_id, course_id, document_id, active_storage_id)
                VALUES (:tenant, :course, :document, :storage)
                ON CONFLICT DO NOTHING
            """), {"tenant": prefix, "course": second_course, "document": second_course, "storage": second_course})
        await call("PUT", f"{detail}/courses", json={"course_ids": [COURSE, second_course]})
        multi = await call("GET", detail)
        assert set(multi["course_ids"]) >= {COURSE, second_course}
        print("PASS one class selects multiple courses", flush=True)
        await call("GET", invite, 404, "outside")
        await call("GET", detail, 404, "colleague")
        assert not (await call("GET", invite, actor="student"))["joined"]
        print("PASS class creation, active course, tenant and teacher ownership", flush=True)

        paper = await call("POST", "exam/management", 201, json={"title": TITLE, "questions": [QUESTION]})
        exam_id = paper["id"]
        publish = f"exam/management/{exam_id}/publish"
        report_url = f"teaching/exams/{exam_id}"
        payload = {"revision": paper["revision"], "class_id": classroom["id"], "course_id": COURSE}
        await call("POST", publish, 409, json=payload)
        assert not (await call("GET", f"exam/management/{exam_id}"))["is_active"]
        for student in ("student", "student", "peer"):
            assert (await call("POST", f"{invite}/join", actor=student))["joined"]
        await call("PUT", f"learning/courses/{COURSE}/chapters/{DOCUMENT}:0/progress", actor="student", json={"status": "completed"})
        members = (await call("GET", detail))["members"]
        assert len(members) == 2 and members[0]["completed_chapters"] == 1
        from tests.regression.course_cases import check_courses
        await check_courses(call, classroom, app.state.actors)
        await call(
            "POST", publish, 422,
            json={"revision": paper["revision"], "class_id": classroom["id"]},
        )
        assert (await call("POST", publish, json=payload))["class_id"] == classroom["id"]
        published_paper = await call("GET", f"exam/management/{exam_id}")
        assert published_paper["course_id"] == COURSE
        async with AsyncSessionLocal.begin() as db:
            await db.execute(text("""
                UPDATE teaching_exam_assignments SET course_id = NULL WHERE exam_id = :exam
            """), {"exam": exam_id})
        assert (await call("GET", f"exam/management/{exam_id}"))["course_id"] is None
        confirmation = f"teaching/exams/{exam_id}/course"
        await call("PUT", confirmation, 404, "colleague", json={"course_id": COURSE})
        await call("PUT", confirmation, 403, "student", json={"course_id": COURSE})
        confirmed = await call(
            "PUT", confirmation, json={"course_id": COURSE},
        )
        assert confirmed["course_id"] == COURSE
        await call(
            "PUT", confirmation, 409,
            json={"course_id": second_course},
        )
        print("PASS legacy exam course can be confirmed only once", flush=True)
        await call("PUT", f"{detail}/courses", json={"course_ids": [second_course, COURSE]})
        assert (await call("GET", f"exam/management/{exam_id}"))["course_id"] == COURSE
        print("PASS published exam keeps its course after classroom default changes", flush=True)
        await call("POST", f"{invite}/join", actor="late")
        report = await call("GET", report_url)
        assert report["course_id"] == COURSE
        assert (report["expected"], report["submitted"], report["published"]) == (2, 0, 0)
        assert report["weak_points"] == []
        await call("GET", report_url, 404, "colleague")
        await call("GET", report_url, 403, "student")
        print("PASS roster snapshot, repeat join, empty-class rollback and chapter readback", flush=True)

        for actor in ("late", "outside", "colleague"):
            assert exam_id not in {item["id"] for item in (await call("GET", "exam/catalog", actor=actor))["items"]}
            for path in (f"exam/papers/{exam_id}", f"exam/papers/{exam_id}/pdf", f"exam/shareable-exams/{exam_id}"):
                await call("GET", path, 404, actor)
        assert exam_id in {item["id"] for item in (await call("GET", "exam/catalog", actor="student"))["items"]}
        questions = (await call("GET", f"exam/papers/{exam_id}", actor="student"))["questions"]
        assert len(questions) == 1 and "correct_answer" not in questions[0]
        upload = {"files": {"file": ("answer.docx", answer_document())}, "data": {"exam_id": exam_id}}
        await call("POST", "exam/submit", 400, "late", **upload)
        submission = await call("POST", "exam/submit", 202, "student", **upload)
        submission_id = submission["submission_id"]
        review_url = f"exam/submissions/{submission_id}"
        for _ in range(45):
            queue = (await call("GET", "exam/pending-reviews"))["items"]
            if any(item["submission_id"] == submission_id for item in queue):
                break
            await asyncio.sleep(0.2)
        else:
            raise AssertionError("Word answer did not reach the review queue")
        assert submission_id not in {item["submission_id"] for item in (await call("GET", "exam/pending-reviews", actor="colleague"))["items"]}
        await call("GET", f"{review_url}/review", 404, "colleague")
        await call("POST", f"{review_url}/confirm", 404, "colleague", json={"action": "approve"})
        assert (await call("GET", report_url))["weak_points"] == []
        assert (await call("POST", f"{review_url}/confirm", json={"action": "approve"}))["final_score"] == 0
        report = await call("GET", report_url)
        assert (report["expected"], report["submitted"], report["published"]) == (2, 1, 1)
        assert report["weak_points"] == [{"tag": TAG, "wrong_count": 1, "affected_students": 1,
                                         "eligible_students": 1, "lost_points": 10}]
        print("PASS assigned exam access, real DOCX worker, teacher review and published-only statistics", flush=True)

        assignment = f"{report_url}/remediation"
        await call("POST", assignment, 404, "colleague", json={"knowledge_tag": TAG})
        await call("POST", assignment, 409, json={"knowledge_tag": "无匹配标签"})
        results = await asyncio.gather(*(call("POST", assignment, json={"knowledge_tag": TAG}) for _ in range(2)))
        assert sorted(result["created"] for result in results) == [0, 1]
        task_data = {"title": "自建复习", "source_type": "exam", "source_id": submission_id, "knowledge_tag": TAG}
        original = await call("POST", "learning/tasks", 201, "student", json=task_data)
        await call("POST", "learning/plans", 422, "student", json={
            "title": "无效来源", "tasks": [{**task_data, "source_type": "assigned_exam"}],
        })
        tasks = (await call("GET", "learning/summary", actor="student"))["tasks"]
        assigned = next(task for task in tasks if task["source_type"] == "assigned_exam")
        assert assigned["id"] != original["id"] and assigned["course_id"] == COURSE
        await call("PATCH", f"learning/tasks/{original['id']}", actor="student", json={"status": "completed"})
        await check_course_workflows(call, second_course, original["id"])
        task_url = f"learning/tasks/{assigned['id']}"
        assert not (await call("GET", "learning/summary", actor="peer"))["tasks"]
        await call("PATCH", task_url, 409, "student", json={"status": "cancelled"})
        await call("POST", f"{task_url}/retest-draft", 409, "student")
        print("PASS confirmed targeted remediation, concurrency, source protection and independent student tasks", flush=True)

        async def retest(task_id):
            await call("PATCH", f"learning/tasks/{task_id}", actor="student", json={"status": "completed"})
            draft = await call("POST", f"learning/tasks/{task_id}/retest-draft", 201, "student")
            assert draft["questions"] and "correct_answer" not in draft["questions"][0]
            confirmed = await call("POST", f"learning/retests/drafts/{draft['id']}/confirm", actor="student")
            answer = {"question_id": confirmed["questions"][0]["question_id"], "answer": "B"}
            return await call("POST", f"learning/retests/{confirmed['id']}/answers", actor="student", json={"answers": [answer]})

        await retest(original["id"])
        assert (await call("GET", report_url))["remediation"][0]["retested"] == 0
        result = await retest(assigned["id"])
        assert result["comparison"]["percentage_delta"] == 100
        assert (await call("GET", report_url))["remediation"] == [
            {"tag": TAG, "assigned": 1, "completed": 1, "retested": 1, "mean_delta": 100}
        ]
        print("PASS scored retest, original score comparison and assigned-only teacher report", flush=True)


async def check_course_workflows(call, other_course, completed_task):
    async def assistant(course, message):
        events = await call("POST", "chat/stream", actor="student", stream=True, json={
            "session_id": str(uuid4()), "model_id": "local-qwen", "course_id": course,
            "message": message, "enable_web_search": False,
        })
        assert events[-1]["type"] == "done" and not any(event["type"] == "error" for event in events), events
        workflow = next((event for event in events if event["type"] == "assistant_workflow"), None)
        if not workflow:
            return [], events
        drafts = (await call("GET", "assistant/drafts", actor="student",
                             params={"workflow_id": workflow["workflow_id"]}))["items"]
        return drafts, events

    plans, _ = await assistant(COURSE, "生成一周复习计划")
    assert len(plans) == 1 and plans[0]["action_type"] == "study_plan", plans
    focused_plan = plans[0]
    payload = focused_plan["payload"]
    start = date.fromisoformat(payload["starts_on"])
    end = date.fromisoformat(payload["ends_on"])
    due_dates = [datetime.fromisoformat(task["due_at"]).date() for task in payload["tasks"]]
    expected_dates = [start + timedelta(days=offset) for offset in range(7)]
    assert end == expected_dates[-1] and due_dates == expected_dates
    assert any(TAG in task["title"] for task in payload["tasks"])
    assert TAG in focused_plan["source"]["basis"]
    confirmed = await call("POST", f"assistant/drafts/{focused_plan['id']}/confirm",
                           actor="student", json={"revision": focused_plan["revision"]})
    assert confirmed["status"] == "confirmed", confirmed
    saved = await call("GET", f"learning/plans/{confirmed['result']['plan_id']}", actor="student")
    assert all(task["course_id"] == COURSE and task["due_at"] for task in saved["tasks"])
    assert [datetime.fromisoformat(task["due_at"]).date() for task in saved["tasks"]] == expected_dates

    other_plans, _ = await assistant(other_course, "生成一周复习计划")
    assert len(other_plans) == 1 and other_plans[0]["source"]["course_id"] == other_course, other_plans
    assert all(TAG not in task["title"] for task in other_plans[0]["payload"]["tasks"])
    basis = other_plans[0]["source"]["basis"]
    assert "讲义" in basis and "自测" in basis and TAG not in basis

    practice, _ = await assistant(COURSE, "围绕本课程生成练习题")
    assert practice[0]["action_type"] == "practice" and practice[0]["source"]["knowledge_tag"] == TAG
    other_practice, _ = await assistant(other_course, "围绕本课程生成练习题")
    assert other_practice[0]["source"]["course_id"] == other_course
    assert not other_practice[0]["source"].get("submission_id")

    focused_retests, _ = await assistant(COURSE, "帮我生成错题复测")
    assert any(draft["action_type"] == "retest" and draft["source"]["task_id"] == completed_task
               for draft in focused_retests)
    other_retests, _ = await assistant(other_course, "帮我生成错题复测")
    assert not any(draft["action_type"] == "retest" for draft in other_retests)
    print("PASS course-scoped plans, practice and retests, with seven dates preserved", flush=True)


if __name__ == "__main__":
    configure()
    if os.environ.get("EDU_TEACHER_LOOP_BROWSER") == "1":
        import uvicorn
        uvicorn.run(teacher_app(os.environ["EDU_CLOSED_LOOP_PREFIX"], os.environ["EDU_CLOSED_LOOP_PASSWORD"]),
                    host="127.0.0.1", port=8119, log_level="warning")
    else:
        asyncio.run(run())
