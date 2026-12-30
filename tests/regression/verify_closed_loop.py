"""Exercise the three student workflow stages on isolated PostgreSQL."""

import asyncio
import json
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import patch
from uuid import uuid4

import httpx
from sqlalchemy import text

from tests.regression.closed_loop_fixture import COURSE, DOCUMENT, SCALE, TAG, TOPIC, configure, make_app, synthetic_pdf


async def run():
    configure()
    from backend.dependencies import AsyncSessionLocal

    prefix = f"closed-qa-{uuid4().hex[:12]}"
    password = uuid4().hex
    app = make_app(prefix, password)
    transport = httpx.ASGITransport(app=app, raise_app_exceptions=False)
    failures = 0
    groups = 0

    async with app.router.lifespan_context(app), httpx.AsyncClient(
        transport=transport, base_url="http://test/api/v1/",
    ) as client:
        tokens = {}
        for person in app.state.actors:
            response = await client.post("auth/login", json={
                "username": app.state.actors[person]["username"], "password": password,
            })
            assert response.status_code == 200, f"Login {person} returned {response.status_code}"
            tokens[person] = response.json()["access_token"]

        async def request(method, url, expected=200, actor="student", **kwargs):
            result = await client.request(method, url, headers={"Authorization": f"Bearer {tokens[actor]}"}, **kwargs)
            statuses = [expected] if isinstance(expected, int) else expected
            assert result.status_code in statuses, f"{method} {url} [{actor}] expected {statuses}, got {result.status_code}: {result.text[:1000]}"
            return result

        async def query(sql, **params):
            async with AsyncSessionLocal() as db:
                return await db.scalar(text(sql), {**app.state.actors["student"], **params})

        async def check(label, test):
            nonlocal failures, groups
            groups += 1
            try:
                await test()
            except Exception as error:
                failures += 1
                print(f"FAIL {label}: {type(error).__name__}: {error}", flush=True)
            else:
                print(f"PASS {label}", flush=True)

        async def wait_review(review_id):
            for _ in range(50):
                result = (await request("GET", f"resume/reviews/{review_id}")).json()
                if result["status"] != "processing":
                    assert result["status"] == "done", result
                    return result
                await asyncio.sleep(0.2)
            raise AssertionError("Review worker did not finish")

        async def make_task(tag, status=None):
            response = await request("POST", "learning/tasks", 201, json={
                "title": f"复习{tag}", "source_id": app.state.submissions["student"],
                "source_type": "exam", "knowledge_tag": tag,
            })
            task = response.json()
            if status is not None:
                await request("PATCH", f"learning/tasks/{task['id']}", json={"status": status})
            return task

        async def progress():
            response = (await request("GET", "qa/courses")).json()
            course = next(item for item in response["items"] if item["course_id"] == COURSE)
            document = course["documents"][0]
            assert document["document_id"] == DOCUMENT
            assert document["chunks"][0]["chunk_index"] == 0
            chapter = f"{DOCUMENT}:0"
            url = f"learning/courses/{COURSE}/chapters/{chapter}/progress"
            for status in ("not_started", "in_progress", "completed"):
                assert (await request("PUT", url, json={"status": status})).json()["status"] == status
                items = (await request("GET", f"learning/courses/{COURSE}/progress")).json()["items"]
                assert len(items) == 1 and items[0]["status"] == status
            assert items[0]["started_at"] and items[0]["completed_at"]
            assert (await request("GET", f"learning/courses/{COURSE}/progress", actor="peer")).json()["items"] == []
            await request("PUT", url, 404, actor="outside", json={"status": "completed"})
            await request("PUT", url, 403, actor="teacher", json={"status": "completed"})

        async def invalid_chapter():
            await request("PUT", f"learning/courses/{COURSE}/chapters/{DOCUMENT}:99/progress",
                          404, json={"status": "completed"})

        async def invalid_status():
            await request("PUT", f"learning/courses/{COURSE}/chapters/{DOCUMENT}:0/progress",
                          422, json={"status": "fabricated"})

        async def plans():
            plan = (await request("POST", "learning/plans", 201, json={
                "title": "隔离验收计划", "tasks": [{"title": "任务一"}, {"title": "任务二"}],
            })).json()
            assert (plan["ends_on"] > plan["starts_on"]) and len(plan["tasks"]) == 2
            first, second = plan["tasks"]
            await request("PATCH", f"learning/tasks/{second['id']}", json={"position": 0})
            await request("PATCH", f"learning/tasks/{first['id']}", json={
                "title": "更新任务", "due_at": "2026-12-30", "position": 1, "status": "completed",
            })
            saved = (await request("GET", f"learning/plans/{plan['id']}")).json()
            assert saved["tasks"][1]["status"] == "completed" and saved["tasks"][1]["title"] == "更新任务"
            due = datetime.fromisoformat(saved["tasks"][1]["due_at"])
            assert due.astimezone(timezone(timedelta(hours=8))).date().isoformat() == "2026-12-30"
            await request("GET", f"learning/plans/{plan['id']}", 404, actor="peer")
            await request("PATCH", f"learning/tasks/{first['id']}", 404, actor="outside", json={"title": "应被拒绝"})

        async def plan_due():
            saved = (await request("POST", "learning/plans", 201, json={
                "title": "截止日期验收", "tasks": [{"title": "计划内截止", "due_at": "2026-12-30T08:30:00+08:00"}],
            })).json()
            assert saved["tasks"][0]["due_at"]

        async def task_source():
            for suffix in ("peer", "outside", "unpublished"):
                await request("POST", "learning/tasks", 404, json={
                    "title": "不允许的来源", "source_type": "exam", "source_id": app.state.submissions[suffix],
                    "knowledge_tag": TAG,
                })
            first = await make_task(TAG)
            assert (await make_task(TAG))["id"] == first["id"]
            assert (await make_task(TOPIC))["id"] != first["id"]

        async def malformed_source():
            await request("POST", "learning/tasks", (400, 422), json={
                "title": "非法来源验收", "source_type": "exam", "source_id": "not-a-uuid", "knowledge_tag": TAG,
            })

        async def concurrent_task():
            payload = {"title": "并发来源去重", "source_type": "manual", "source_id": uuid4().hex, "knowledge_tag": "并发标签"}
            results = await asyncio.gather(*[request("POST", "learning/tasks", 201, json=payload) for _ in range(6)])
            assert len({item.json()["id"] for item in results}) == 1

        async def retest():
            task = await make_task(TAG, "in_progress")
            path = f"learning/tasks/{task['id']}/retest-draft"
            await request("POST", path, 409)
            await request("PATCH", f"learning/tasks/{task['id']}", json={"status": "completed"})
            before = await query("SELECT count(*) FROM learning_retests WHERE tenant_id=:tenant_id AND student_id=:user_id")
            draft = (await request("POST", path, 201)).json()
            assert draft["status"] == "draft" and len(draft["questions"]) == 1
            assert "correct_answer" not in draft["questions"][0]
            assert await query("SELECT count(*) FROM learning_retests WHERE tenant_id=:tenant_id AND student_id=:user_id") == before
            url = f"learning/retests/drafts/{draft['id']}/confirm"
            await request("POST", url, 404, actor="peer")
            confirmed = [item.json() for item in await asyncio.gather(*[request("POST", url) for _ in range(3)])]
            assert len({item["id"] for item in confirmed}) == 1
            assert sum(not item["idempotent"] for item in confirmed) == 1
            record = confirmed[0]
            question = record["questions"][0]
            assert "correct_answer" not in question
            url = f"learning/retests/{record['id']}"
            await request("GET", url, 404, actor="outside")
            await request("POST", f"{url}/answers", 400, json={
                "answers": [{"question_id": str(uuid4()), "answer": "B"}],
            })
            answer = {"answers": [{"question_id": question["question_id"], "answer": "b"}]}
            scored = (await request("POST", f"{url}/answers", json=answer)).json()
            assert scored["status"] == "completed" and scored["comparison"]["score_delta"] == 10, scored
            assert scored["original"]["score"] == 0 and scored["score"] == 10 and scored["remaining_weak_points"] == []
            assert (await request("GET", url)).json()["result"]["score"] == 10

        async def resume_saved_retest_draft():
            task = await make_task(TOPIC, "completed")
            draft = (await request("POST", f"learning/tasks/{task['id']}/retest-draft", 201)).json()
            summary = (await request("GET", "learning/summary")).json()
            assert any(item["id"] == draft["id"] for item in summary["retests"]), "Draft is lost from summary after refresh"

        career_ids = {}

        async def resume_versions():
            upload = (await request("POST", "resume/upload", 202, files={
                "file": ("synthetic-resume.pdf", synthetic_pdf(), "application/pdf"),
            })).json()
            review = await wait_review(upload["review_id"])
            original_id = upload["version_id"]
            assert review["version_id"] == original_id and len(review["dimension_scores"]) == 6
            original = (await request("GET", f"resume/versions/{original_id}")).json()
            assert SCALE in original["content"]
            draft = (await request("POST", f"resume/reviews/{upload['review_id']}/draft")).json()
            assert draft["parent_version_id"] == original_id and draft["content"]
            assert (await request("GET", "resume/versions")).json()["total"] == 1
            body = {key: draft[key] for key in ("name", "content", "source", "source_review_id", "parent_version_id")}
            body.update(name="隔离验收修改版", content=f"{original['content']}\n复盘事务处理。")
            edit = (await request("POST", "resume/versions", 201, json=body)).json()
            edit_id = edit["id"]
            assert edit_id != original_id and edit["parent_version_id"] == original_id
            await request("GET", f"resume/versions/{edit_id}", 404, actor="peer")
            await request("POST", f"resume/versions/{edit_id}/review", 404, actor="outside")
            await request("POST", "interview/sessions", 409, json={
                "target_position": "测试工程师", "resume_version_id": edit_id,
            })
            review_id = (await request("POST", f"resume/versions/{edit_id}/review", 202)).json()["review_id"]
            proved = await wait_review(review_id)
            assert proved["version_id"] == edit_id
            assert (await request("GET", f"resume/versions/{original_id}")).json()["content"] == original["content"]
            await request("GET", f"resume/reviews/{app.state.legacy_review}")
            career_ids.update(original=original_id, edited=edit_id, original_review=upload["review_id"], edit_review=review_id)

        async def interview_flow():
            assert career_ids, "Resume setup did not pass"
            await request("POST", "interview/sessions", 409, json={
                "target_position": "测试工程师", "resume_version_id": career_ids["edited"],
                "resume_review_id": career_ids["original_review"],
            })
            session = (await request("POST", "interview/sessions", 201, json={
                "target_position": "测试工程师", "resume_version_id": career_ids["edited"],
                "resume_review_id": career_ids["edit_review"],
            })).json()
            sid = session["session_id"]
            assert (await request("GET", f"interview/sessions/{sid}")).json()["resume_version_id"] == career_ids["edited"]
            versions = (await request("GET", "resume/versions")).json()["items"]
            counts = {version["id"]: version["interview_count"] for version in versions}
            assert counts[career_ids["edited"]] == 1 and counts[career_ids["original"]] == 0
            for key, expected in (("edited", 1), ("original", 0)):
                detail = (await request("GET", f"resume/versions/{career_ids[key]}")).json()
                assert detail["interview_count"] == expected
            # A synthetic finished report isolates the report-to-learning write from AI turn generation.
            async with AsyncSessionLocal.begin() as db:
                await db.execute(text("""
                    UPDATE interview_sessions SET status='finished', report=:report, overall_score=72
                    WHERE session_id=:session_id AND tenant_id=:tenant_id AND student_id=:user_id
                """), {**app.state.actors["student"], "session_id": sid, "report": json.dumps({
                    "recommended_topics": [TOPIC], "improvements": ["说明重试边界"], "next_step_advice": "复习事务重试。",
                })})
            report = (await request("GET", f"interview/sessions/{sid}/report")).json()
            assert report["recommended_topics"] == [TOPIC] and report["resume_version_id"] == career_ids["edited"]
            await request("GET", f"interview/sessions/{sid}/report", 404, actor="peer")
            draft = (await request("POST", f"interview/sessions/{sid}/report/resume-draft")).json()
            assert draft["parent_version_id"] == career_ids["edited"] and draft["source_interview_session_id"] == sid
            body = {"title": "面试反馈学习", "source_type": "interview", "source_id": sid, "knowledge_tag": TOPIC}
            await request("POST", "learning/tasks", 404, actor="peer", json=body)
            task = (await request("POST", "learning/tasks", 201, json=body)).json()
            assert task["knowledge_tag"] == TOPIC

        async def workflow():
            request_id = str(uuid4())
            turn = {"session_id": f"{prefix}-wf", "request_id": request_id, "model_id": "local-qwen",
                    "message": "安排学习求职全链路，生成学习计划、练习题、复测和简历修改稿，练习主题：数据库事务"}
            counts_sql = "SELECT count(*) FROM learning_plans WHERE tenant_id=:tenant_id AND student_id=:user_id"
            count = await query(counts_sql)
            response = await request("POST", "chat/stream", json=turn)
            events = [json.loads(line[6:]) for line in response.text.splitlines() if line.startswith("data: ")]
            assert not [event for event in events if event["type"] == "error"], events
            workflow = next(event for event in events if event["type"] == "assistant_workflow")
            workflow_id = workflow["workflow_id"]
            assert await query(counts_sql) == count, "Draft generated a plan without confirmation"
            same_reply = (await request("POST", "chat/stream", json=turn)).text
            assert workflow_id in same_reply
            results = (await request("GET", f"assistant/drafts?workflow_id={workflow_id}")).json()["items"]
            assert [item["action_type"] for item in results] == ["study_plan", "practice", "retest", "resume_version"], results
            plan, practice, retest_draft, resume_draft = results
            assert all(item["status"] == "draft" for item in results)
            assert (await request("GET", f"assistant/drafts?workflow_id={workflow_id}", actor="outside")).json()["items"] == []
            await request("GET", "assistant/drafts", 403, actor="teacher")
            await request("POST", f"assistant/drafts/{plan['id']}/confirm", 404, actor="peer", json={"revision": 0})
            premature = (await request("POST", f"assistant/drafts/{retest_draft['id']}/confirm", json={"revision": 0})).json()
            assert premature["status"] == "failed" and premature["result"]["retryable"]
            assert await query(counts_sql) == count
            edited = (await request("PATCH", f"assistant/drafts/{plan['id']}", json={
                "revision": plan["revision"], "payload": {"title": "确认后的学习计划", "tasks": [{"title": "我的任务"}]},
            })).json()
            await request("PATCH", f"assistant/drafts/{plan['id']}", 409, json={"revision": 0, "payload": plan["payload"]})
            confirm_path = f"assistant/drafts/{plan['id']}/confirm"
            confirmations = [item.json() for item in await asyncio.gather(*[
                request("POST", confirm_path, json={"revision": edited["revision"]}) for _ in range(3)
            ])]
            assert all(item["status"] == "confirmed" for item in confirmations), confirmations
            assert len({item["result"]["plan_id"] for item in confirmations}) == 1
            assert await query(counts_sql) == count + 1
            job = (await request("GET", f"learning/plans/{confirmations[0]['result']['plan_id']}")).json()
            assert job["title"] == "确认后的学习计划"
            next_step = (await request("POST", f"assistant/drafts/{practice['id']}/confirm", json={"revision": 0})).json()
            assert next_step["status"] == "confirmed" and next_step["result"]["task_id"]
            summary = (await request("GET", "learning/summary")).json()
            practice_task = next(task for task in summary["tasks"] if task["id"] == next_step["result"]["task_id"])
            assert practice_task["practice_questions"] == practice["payload"]["questions"]
            retest_result = (await request("POST", f"assistant/drafts/{retest_draft['id']}/confirm", json={
                "revision": premature["revision"],
            })).json()
            assert retest_result["status"] == "confirmed" and retest_result["result"]["retest_id"]
            version = (await request("POST", f"assistant/drafts/{resume_draft['id']}/confirm", json={"revision": 0})).json()
            assert version["status"] == "confirmed" and version["result"]["version_id"]
            history = (await request("GET", "chat/history", params={"session_id": turn["session_id"]})).json()
            assert workflow_id in json.dumps(history)

        async def cancelled_and_write_blocked():
            draft = (await request("POST", "assistant/drafts", 201, json={
                "action_type": "study_plan", "payload": {"title": "取消验收", "tasks": [{"title": "不能写入"}]},
            })).json()
            url = f"assistant/drafts/{draft['id']}"
            cancelled = (await request("POST", f"{url}/cancel", json={"revision": draft["revision"]})).json()
            assert cancelled["status"] == "cancelled"
            await request("POST", f"{url}/confirm", 409, json={"revision": cancelled["revision"]})
            for action in ("publish_score", "start_interview", "submit_exam", "review_resume"):
                await request("POST", "assistant/drafts", (400, 409, 422), json={"action_type": action, "payload": {}})
            assert await query("SELECT count(*) FROM learning_plans WHERE tenant_id=:tenant_id AND title='取消验收'") == 0

        async def role_boundaries():
            await request("GET", "learning/summary")
            await request("GET", "learning/summary", 403, actor="teacher")
            await request("GET", "exam/management", 403)
            await request("GET", "exam/management", actor="teacher")

        async def incomplete_paper():
            async def chunks(_prompt):
                paper = {"title": "事务", "questions": [
                    {"content": "事务失败如何处理？", "correct_answer": "回滚事务", "score": None},
                    {"content": "事务成功如何处理？", "correct_answer": "提交事务", "score": 4},
                ]}
                yield SimpleNamespace(content=json.dumps(paper, ensure_ascii=False))

            session = str(uuid4())
            with patch("backend.services.assistant.teacher.get_llm", return_value=SimpleNamespace(astream=chunks)):
                response = await request("POST", "chat/stream", actor="teacher", json={
                    "session_id": session, "message": "生成试卷草稿：数据库基础", "request_id": str(uuid4()),
                })
            events = [json.loads(line[5:]) for line in response.text.splitlines() if line.startswith("data:")]
            assert events[-1]["type"] == "done" and "paper_draft" not in response.text
            content = "".join(e["content"] for e in events if e["type"] == "token")
            assert "总分 待确认" in content and "分值待确认" in content and "4 分" in content
            turn = next(e["paper_turn_id"] for e in events if e["type"] == "meta")
            history = await request("GET", "chat/history", actor="teacher", params={"session_id": session})
            assert "exam_draft" not in history.text and "paper_turn_id" in history.text

            source = f"exam/management/from-chat/{turn}"
            draft = (await request("POST", source, actor="teacher")).json()
            assert (await request("POST", source, actor="teacher")).json()["id"] == draft["id"]
            editor = f"exam/management/{draft['id']}"
            paper = draft["authoring_draft"]
            assert paper["questions"][0]["score"] is None
            rejected = await request("POST", f"{editor}/publish", 422, actor="teacher",
                                     json={"revision": draft["revision"]})
            assert "分值" in rejected.json()["detail"]
            await request("GET", f"exam/papers/{draft['id']}", 404)
            paper["questions"][0]["score"] = 6
            updated = (await request("PUT", editor, actor="teacher", json={
                **paper, "revision": draft["revision"],
            })).json()
            await request("POST", f"{editor}/publish", actor="teacher", json={"revision": updated["revision"]})
            public = await request("GET", f"exam/papers/{draft['id']}")
            assert [q["score"] for q in public.json()["questions"]] == [6, 4]
            assert "correct_answer" not in public.text and "authoring_draft" not in public.text

        for label, action in (
            ("L01 chapters and tenant guard", progress),
            ("L02 unknown chapter rejected", invalid_chapter),
            ("L03 invalid status rejected", invalid_status),
            ("L04 plan task update and isolation", plans),
            ("L05 embedded task due date", plan_due),
            ("L06 task source and de-duplication", task_source),
            ("L07 malformed source id", malformed_source),
            ("L08 concurrent task de-duplication", concurrent_task),
            ("L09 retest draft, action guards, grading and comparison", retest),
            ("L10 unconfirmed retest preview survives refresh", resume_saved_retest_draft),
            ("R01 PDF, worker text review, old report and version isolation", resume_versions),
            ("R02 selected version and interview report feedback", interview_flow),
            ("A01 assistant full chain, revision, idempotency and retry", workflow),
            ("A02 cancel and high-impact actions blocked", cancelled_and_write_blocked),
            ("A03 teacher and student endpoint boundaries", role_boundaries),
            ("A04 incomplete generated paper, publication guard and student visibility", incomplete_paper),
        ):
            await check(label, action)
    print(f"API totals: {groups - failures} passed, {failures} failed", flush=True)
    return bool(failures)


if __name__ == "__main__":
    raise SystemExit(asyncio.run(run()))
