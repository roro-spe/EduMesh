"""Classroom-only publishing cases run in the isolated teacher fixture."""
from unittest.mock import AsyncMock, patch
from types import SimpleNamespace
from uuid import uuid4

from tests.regression.closed_loop_fixture import COURSE, synthetic_pdf


async def check_courses(call, classroom, actors):
    base = "teaching/courses"
    await call("GET", base, 403, "student")
    await call("POST", f"{base}/import", 422, files={"file": ("bad.pdf", b"broken")})
    await call("POST", f"{base}/import", 422, files={"file": ("bad.md", b"\xff")})
    pdf = await call("POST", f"{base}/import", files={"file": ("guide.pdf", synthetic_pdf())})
    assert pdf["chapters"][0]["content"].strip()
    md = "# 事务提交\n完成全部写入后提交。\n## 事务回滚\n遇到失败时回滚。"
    imported = await call("POST", f"{base}/import", files={"file": ("demo.md", md.encode())})
    chapters = imported["chapters"]
    assert [c["title"] for c in chapters] == ["事务提交", "事务回滚"]
    print("PASS C01 PDF, Markdown and invalid handouts")
    draft = await call("POST", base, 201, json={"title": "数据库原理", "chapters": chapters})
    key = draft["id"]
    url = f"{base}/{key}"
    target = {"class_ids": [classroom["id"]], "revision": 0}
    directory_path = f"qa/courses/{key}/chapters"
    content_path = f"{directory_path}/content"
    chapter_id = f"{chapters[0]['id']}:0"
    class_path = f"teaching/classes/{classroom['id']}"

    async def catalog(actor, *, summary=False):
        rows = (await call("GET", "qa/courses", actor=actor,
                           params={"view": "summary"} if summary else {}))["items"]
        return {r["course_id"]: r for r in rows}

    assert key not in await catalog("student")
    selected = (await call("GET", class_path))["course_ids"]
    await call("PUT", f"{class_path}/courses", json={"course_ids": [*selected, key]})
    unpublished_detail = await call("GET", class_path)
    assert key in unpublished_detail["course_ids"]
    assert key not in {course["id"] for course in unpublished_detail["progress_courses"]}
    await call("GET", directory_path, 404, "student")
    for actor in ("colleague", "outside-teacher"):
        await call("GET", url, 404, actor)
        await call("POST", url + "/publish", 404, actor, json=target)
    await call("POST", url + "/publish", 422, json={"revision": 0, "class_ids": []})
    other = await call("POST", "teaching/classes", 201, actor="colleague", json={"course_id": COURSE, "name": "其他班级"})
    await call("POST", url + "/publish", 404, json={"class_ids": [classroom["id"], other["id"]], "revision": 0})
    assert not (await call("GET", url))["is_published"]
    published = await call("POST", url + "/publish", json=target)
    assert published["is_published"] and not published["has_changes"]
    await call("POST", url + "/publish", 409, json=target)
    print("PASS C02 owner, atomic audience validation, revision conflict")
    for actor in ("student", "peer", "teacher"):
        items = await catalog(actor)
        assert COURSE in items and items[key]["title"] == "数据库原理"
        summary = await catalog(actor, summary=True)
        assert all(not course.get("documents") for course in summary.values())
        assert chapters[0]["content"] not in str(summary[key])
        directory = (await call("GET", directory_path, actor=actor))["items"]
        assert [(item["chapter_id"], item["title"]) for item in directory] == [
            (f"{chapter['id']}:0", chapter["title"]) for chapter in chapters
        ]
        content = await call("GET", content_path, actor=actor, params={"chapter_id": chapter_id})
        assert content["content"] == chapters[0]["content"] and content["chapter_id"] == chapter_id
    question = {"message": "怎样提交？", "session_id": "scope-check", "course_id": key}
    payload = {"course_id": key, "chapter_id": chapters[0]["id"] + ":0", "status": "completed"}
    for actor in ("late", "outside", "colleague"):
        assert key not in await catalog(actor)
        await call("GET", directory_path, 404, actor)
        await call("GET", content_path, 404, actor, params={"chapter_id": chapter_id})
        for endpoint in ("qa/chat", "qa/chat/stream", "chat/stream"):
            await call("POST", endpoint, 404, actor, json=question)
        await call("GET", "chat/history", 404, actor, params={"session_id": "scope-check", "course_id": key})
    await call("POST", "learning/progress", 404, "late", json=payload)
    await call("POST", "learning/progress", 404, "student", json={**payload, "chapter_id": "wrong:0"})
    await call("POST", "learning/progress", actor="student", json=payload)
    report = await call("GET", f"teaching/classes/{classroom['id']}", params={"course_id": key})
    assert sum(m["completed_chapters"] for m in report["members"]) == 1
    assert any(c["id"] == key and c["total"] == 2 for c in report["progress_courses"])
    await check_citations(call, key, chapters)
    print("PASS C03 authorized catalog, progress, class report, QA and history isolation")
    changes = {**draft["draft"], "title": "数据库进阶"}
    updated = await call("PUT", url, json={"revision": published["revision"], "draft": changes})
    assert updated["has_changes"] and (await catalog("student"))[key]["title"] == "数据库原理"
    from backend.agents.qa.retrieval import retrieve_node
    from backend.agents.qa.persistence import enqueue_pending_node
    from backend.core.assistant_tasks import read_task, AssistantTask
    def rank(query, candidates, top_k):
        assert candidates and all(c["metadata"]["course_id"] == key for c in candidates)
        return [SimpleNamespace(**candidates[0], score=0.97)], 0.97
    actor = actors["student"]
    with patch("backend.core.reranker.BGEReranker.get_instance", return_value=SimpleNamespace(rerank_with_confidence=rank)):
        result = await retrieve_node({"tenant_id": actor["tenant_id"], "student_id": actor["user_id"],
                                      "course_id": key, "original_query": "事务回滚"})
    assert "遇到失败时回滚" in result["ranked_chunks"][0]["content"]
    marker = "班级内部问题" + key
    await enqueue_pending_node({"tenant_id": actor["tenant_id"], "student_id": actor["user_id"],
                                "course_id": key, "original_query": marker})
    assert marker not in str(await call("GET", "knowledge/pending", actor="colleague"))
    assert (await call("GET", f"qa/courses/{key}/title", actor="student"))["title"] == "数据库原理"
    await call("GET", f"qa/courses/{key}/title", 404, "late")
    task = AssistantTask("student", "courses")
    assert "数据库原理" in await read_task(task, actor)
    assert "数据库原理" not in await read_task(task, actors["late"])
    print("PASS C04 immutable published snapshot and scoped retrieval")
    second = await call("POST", "teaching/classes", 201, json={"course_id": key, "name": "新班级"})
    republished = await call("POST", url + "/publish", json={"class_ids": [second["id"]], "revision": updated["revision"]})
    assert key not in await catalog("student")
    await call("GET", content_path, 404, "student", params={"chapter_id": chapter_id})
    await call("POST", f"teaching/invitations/{second['id']}/join", actor="student")
    assert (await catalog("student"))[key]["title"] == "数据库进阶"
    assert key not in await catalog("peer")
    withdrawn = await call("POST", url + "/withdraw", json={"revision": republished["revision"]})
    assert not withdrawn["is_published"] and withdrawn["draft"]["title"] == "数据库进阶"
    assert key not in await catalog("student")
    await call("GET", directory_path, 404, "student")
    await call("GET", content_path, 404, "student", params={"chapter_id": chapter_id})
    await call("GET", f"learning/courses/{key}/progress", 404, "student")
    await call("POST", "qa/chat/stream", 404, "student", json=question)
    await call("GET", f"teaching/classes/{second['id']}", 404, params={"course_id": key})
    print("PASS C05 republish, audience replacement, later join and withdrawal")


async def check_citations(call, course_id, chapters):
    from langchain_core.messages import AIMessage
    from backend.agents.qa import nodes
    from backend.api.v1 import unified_chat
    from backend.core.orchestrator import AgentType, ExecutionMode
    from backend.services.assistant.routing import _RouteResult

    message = "这门课程如何处理事务回滚？"
    route = _RouteResult("qa", AgentType.QA, ExecutionMode.SINGLE, 1.0, "隔离测试", message)
    reply = SimpleNamespace(ainvoke=AsyncMock(return_value=AIMessage(content="依据讲义，失败后回滚。")))

    def rank(_query, candidates, _top_k=None, **_kwargs):
        top = [item for item in candidates if item["metadata"]["document_id"] == chapters[1]["id"]][0]
        return [SimpleNamespace(**top, score=0.97)], 0.97

    reranker = SimpleNamespace(rerank_with_confidence=rank)
    with (
        patch("backend.core.reranker.BGEReranker.get_instance", return_value=reranker),
        patch.object(nodes, "get_llm", return_value=reply),
        patch.object(unified_chat, "_llm_route", new=AsyncMock(return_value=route)),
    ):
        for endpoint in ("qa/chat/stream", "chat/stream"):
            turn = {"session_id": str(uuid4()), "message": message, "course_id": course_id,
                    "model_id": "local-qwen", "enable_web_search": False}
            events = await call("POST", endpoint, actor="student", stream=True, json=turn)
            assert events[-1]["type"] == "done" and not any(item["type"] == "error" for item in events), events
            citations = next(item["citations"] for item in events if item.get("citations"))
            quote = next(item for item in citations if item["chapter_id"] == f"{chapters[1]['id']}:0")
            assert quote["course_id"] == course_id and quote["title"] == chapters[1]["title"]
            content = await call("GET", f"qa/courses/{course_id}/chapters/content", actor="student",
                                 params={"chapter_id": quote["chapter_id"]})
            assert quote["quote"] and quote["quote"] in content["content"]
            history_path = f"qa/sessions/{turn['session_id']}/history" if endpoint.startswith("qa/") else "chat/history"
            history = await call("GET", history_path, actor="student",
                                 params={"session_id": turn["session_id"], "course_id": course_id})
            assert history["messages"][-1]["meta"]["citations"] == citations
    print("PASS citations locate authorized chapter text and survive history reload")
