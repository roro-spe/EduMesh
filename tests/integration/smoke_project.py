"""通过运行中的 API 验收四个 Agent、教师复核及统一入口。"""

import argparse
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import time
from uuid import uuid4

import httpx


def wait_for(read, predicate, timeout=300):
    deadline = time.monotonic() + timeout
    while True:
        result = read()
        if predicate(result):
            return result
        if time.monotonic() >= deadline:
            raise TimeoutError("状态未在限时内到达")
        time.sleep(2)


def checked(response):
    response.raise_for_status()
    return response.json()


def login(client, username, password):
    data = checked(client.post("/api/v1/auth/login", json={"username": username, "password": password}))
    return {"Authorization": "Bearer " + data["access_token"]}


def events(client, url, payload, headers):
    with client.stream("POST", "/api/v1" + url, json=payload, headers=headers) as response:
        response.raise_for_status()
        return [json.loads(line[6:]) for line in response.iter_lines() if line.startswith("data: ")]


def run(args):
    with httpx.Client(base_url=args.base_url, timeout=180, trust_env=False) as client:
        student = login(client, args.student, args.student_password)
        teacher = login(client, args.teacher, args.teacher_password)
        assert checked(client.get("/api/v1/auth/me", headers=student))["role"] == "student"
        assert client.get("/api/v1/knowledge/pending", headers=student).status_code == 403
        checked(client.get("/api/v1/knowledge/pending", headers=teacher))
        print("PASS 登录与教师权限", flush=True)

        if not args.skip_rag:
            session_id = uuid4().hex
            qa = checked(client.post("/api/v1/qa/chat", headers=student,
                json={"session_id": session_id, "message": args.question}))
            assert qa["answer_mode"] == "rag" and qa["sources"] and qa["answer"].strip(), qa["answer_mode"]
            qa_events = events(client, "/qa/chat/stream",
                               {"session_id": session_id, "message": args.question}, student)
            assert qa_events[-1]["type"] == "done" and any(e["type"] == "token" for e in qa_events)
            print("PASS RAG 检索与 SSE", flush=True)

        if args.only_rag:
            return

        with args.pdf.open("rb") as pdf:
            review_id = checked(client.post("/api/v1/resume/upload", headers=student,
                files={"file": ("resume.pdf", pdf, "application/pdf")}))["review_id"]
        resume = wait_for(lambda: checked(client.get(f"/api/v1/resume/reviews/{review_id}", headers=student)),
                          lambda data: data["status"] in ("done", "failed"))
        assert resume["status"] == "done", resume.get("error_msg")
        print("PASS PDF 简历审查", flush=True)

        docx = args.docx.read_bytes()

        def submit():
            return client.post("/api/v1/exam/submit", headers=student,
                               data={"exam_id": args.exam_id}, files={"file": ("answer.docx", docx)})

        with ThreadPoolExecutor(max_workers=3) as executor:
            responses = [executor.submit(submit) for _ in range(3)]
            responses = [future.result() for future in responses]
        assert sorted(response.status_code for response in responses) == [202, 409, 409]
        submission_id = next(response.json()["submission_id"] for response in responses
                             if response.status_code == 202)
        wait_for(lambda: checked(client.get("/api/v1/exam/pending-reviews", headers=teacher)),
                 lambda data: any(row["submission_id"] == submission_id for row in data["items"]))
        review = checked(client.get(f"/api/v1/exam/submissions/{submission_id}/review", headers=teacher))
        questions = review["pre_review_summary"]["by_question"]
        target = next(question for question in questions if question["full_score"] >= 1)
        score = 4.5 if target["full_score"] >= 4.5 else 0.5
        modifications = [
            {"question_id": question["question_id"], "new_score": 0}
            for question in questions
            if question.get("requires_manual_score") and question != target
        ]
        modifications.append({"question_id": target["question_id"], "new_score": score})
        checked(client.post(f"/api/v1/exam/submissions/{submission_id}/confirm", headers=teacher,
                            json={"action": "modify", "modifications": modifications}))
        result = checked(client.get(f"/api/v1/exam/my-submissions/{submission_id}", headers=student))
        assert result["status"] == "published"
        results = result["pre_review_summary"]["by_question"]
        assert next(question["final_score"] for question in results
                    if question["question_id"] == target["question_id"]) == score
        print("PASS 三轨试卷批改、教师复核与发布", flush=True)

        interview = checked(client.post("/api/v1/interview/sessions", headers=student,
            json={"target_position": "Java 后端开发", "resume_review_id": review_id}))
        interview_id = interview["session_id"]
        replies = ["我熟悉 Java 和 Spring，也做过教育问答项目。"] + [
            "我会结合实际条件确定方案，用测试验证关键边界，并记录设计取舍。"
        ] * 25
        for reply in replies:
            stream = events(client, f"/interview/sessions/{interview_id}/chat/stream",
                            {"message": reply}, student)
            assert stream[-1]["type"] == "done"
            if stream[-1]["is_finished"]:
                break
        else:
            raise TimeoutError("模拟面试在 26 轮内没有结束")
        checked(client.get(f"/api/v1/interview/sessions/{interview_id}/report", headers=student))
        print("PASS 简历联动、模拟面试 SSE 与报告", flush=True)

        unified = events(client, "/chat/stream", {"session_id": uuid4().hex, "message": "你好"}, student)
        assert unified[-1]["type"] == "done"
        print("PASS 统一入口", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-url", default="http://127.0.0.1:8000")
    parser.add_argument("--pdf", type=Path)
    parser.add_argument("--docx", type=Path, default=Path("tests/fixtures/exam/student_answer.docx"))
    parser.add_argument("--exam-id", default="e0000001-0000-0000-0000-000000000001")
    parser.add_argument("--question", default="大模型微调的主要方式有哪些？")
    scope = parser.add_mutually_exclusive_group()
    scope.add_argument("--skip-rag", action="store_true", help="仅诊断依赖 PostgreSQL 的流程")
    scope.add_argument("--only-rag", action="store_true", help="仅验证登录、RAG 和问答流")
    parser.add_argument("--student", default="student01")
    parser.add_argument("--student-password", default="Student@123456")
    parser.add_argument("--teacher", default="teacher01")
    parser.add_argument("--teacher-password", default="Teacher@123456")
    args = parser.parse_args()
    if not args.only_rag and args.pdf is None:
        parser.error("请用 --pdf 提供简历样本")
    run(args)
