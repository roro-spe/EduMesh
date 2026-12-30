"""Run EduAgent readiness and exam recovery checks against local services."""
import asyncio
import json
from dataclasses import replace
from unittest.mock import patch
import os
import socket
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from pathlib import Path
from uuid import UUID, uuid4

import asyncpg
import httpx
from passlib.context import CryptContext
from websockets.sync.client import connect

RUNTIME = Path(os.environ.get("EDU_TEST_RUNTIME", ".local-run/failure-regression")).resolve()
PROJECT = Path.cwd()
sys.path.insert(0, str(PROJECT))


def serve(mode, port, target=None):
    import uvicorn
    from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
    from backend import dependencies

    if os.environ.get("REGRESSION_SCHEMA"):
        dependencies.engine = create_async_engine(
            dependencies.settings.database_url,
            connect_args={"server_settings": {"search_path": os.environ["REGRESSION_SCHEMA"] + ",public"}},
        )
        dependencies.AsyncSessionLocal = async_sessionmaker(dependencies.engine, expire_on_commit=False)

    if mode == "migration_error":
        from backend.db import migrations
        migrations._MIGRATIONS.insert(0, ("regression_division_by_zero", "SELECT 1 / 0"))
    if mode in ("hold", "missing"):
        from backend.agents.exam import nodes
        original = nodes._run_subjective_track

        async def controlled_track(questions):
            if not any(item["question_id"] == target for item in questions):
                return await original(questions)
            print(f"fixture: {mode} inside subjective grading", flush=True)
            if mode == "hold":
                await asyncio.Event().wait()
            raise RuntimeError("regression fixture: subjective grading unavailable")

        nodes._run_subjective_track = controlled_track
    if mode.startswith("resume_"):
        from backend.agents.resume import worker

        async def summary(state):
            if state["student_id"] != target:
                raise AssertionError("unexpected fixture")
            print("fixture: reached resume summary", flush=True)
            if mode == "resume_hold":
                await asyncio.Event().wait()
            return {"summary": {"highlights": ["fixture"], "overall_comment": "回归测试简历报告"}}

        async def six_dimensions(state):
            assert "Regression Student" in state["raw_text"]
            return {"dimension_scores": [{"key": str(i), "score": 70} for i in range(6)], "weighted_score": 70}

        async def structured(state):
            return {"structured": {"name": "Regression Student"}}

        async def issues(state):
            return {"issues": []}

        replacements = {"generate_summary": summary, "run_six_dimensions": six_dimensions,
                        "extract_structured": structured, "diagnose_issues": issues}
        worker.REVIEW_STAGES = tuple((name, replacements.get(name, fn)) for name, fn in worker.REVIEW_STAGES)
    uvicorn.run("backend.main:app", host="127.0.0.1", port=int(port), access_log=False)


def until(probe, description, timeout=45):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            result = probe()
            if result:
                return result
        except httpx.TransportError:
            pass
        time.sleep(.25)
    raise TimeoutError(description)


def stop_server(proc):
    if proc.poll() is None:
        if os.name == "nt":
            subprocess.run(["taskkill.exe", "/PID", str(proc.pid), "/T", "/F"],
                           check=True, capture_output=True)
        else:
            proc.kill()
    proc.wait(timeout=10)


@contextmanager
def api(mode, env, log_dir, target=None):
    with socket.socket() as reserved:
        reserved.bind(("127.0.0.1", 0))
        port = reserved.getsockname()[1]
    with socket.socket() as refused, (log_dir / f"{mode}.log").open("wb") as output:
        instance_env = env.copy()
        if mode in ("postgresql_down", "milvus_down"):
            refused.bind(("127.0.0.1", 0))
            service = "DB" if mode == "postgresql_down" else "MILVUS"
            instance_env.update({f"{service}_HOST": "127.0.0.1", f"{service}_PORT": str(refused.getsockname()[1])})
        command = [sys.executable, "-B", str(Path(__file__).resolve()), "--serve", mode, str(port)]
        if target:
            command.append(str(target))
        proc = subprocess.Popen(command, env=instance_env, stdin=subprocess.DEVNULL,
                                stdout=output, stderr=subprocess.STDOUT,
                                creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0)
        try:
            with httpx.Client(base_url=f"http://127.0.0.1:{port}", trust_env=False, timeout=8) as client:
                def live():
                    if proc.poll() is not None:
                        raise RuntimeError(f"{mode} exited; inspect {output.name}")
                    response = client.get("/health", timeout=1)
                    return response.status_code == 200 and response.json()["status"] == "ok"
                until(live, f"{mode} failed to start", timeout=75)
                yield client
        finally:
            stop_server(proc)


def verify_readiness(env, logs):
    def check(case):
        mode, code, status, checks = case
        with api(mode, env, logs) as client:
            response = client.get("/ready")
            expected = dict(zip(("postgresql", "migrations", "milvus"), checks))
            assert response.status_code == code, (mode, response.status_code, response.text)
            assert response.json() == {"status": status, "checks": expected}, (mode, response.text)
        if mode == "migration_error":
            assert "DivisionByZeroError" in (logs / f"{mode}.log").read_text(encoding="utf-8")
        print(f"PASS readiness {mode}: {code} {status} {expected}", flush=True)

    cases = (
        ("healthy", 200, "ready", ("ok", "ok", "ok")),
        ("postgresql_down", 503, "not_ready", ("unavailable", "failed", "ok")),
        ("migration_error", 503, "not_ready", ("ok", "failed", "ok")),
        ("milvus_down", 200, "degraded", ("ok", "ok", "unavailable")),
    )
    with ThreadPoolExecutor(max_workers=len(cases)) as executor:
        list(executor.map(check, cases))


async def database(env, operation):
    conn = await asyncpg.connect(host=env["DB_HOST"], port=int(env["DB_PORT"]), database=env["DB_NAME"],
                                user=env["DB_USER"], password=env.get("DB_PASSWORD"))
    try:
        async with conn.transaction():
            schema = env.get("REGRESSION_SCHEMA")
            if schema:
                await conn.execute(f'SET LOCAL search_path TO "{schema}", public')
            await operation(conn)
    finally:
        await conn.close()


@contextmanager
def browser(env, runtime, frontend):
    profile = runtime / ("chrome-exam-" + uuid4().hex[:8])
    proc = subprocess.Popen([r"C:\Program Files\Google\Chrome\Application\chrome.exe",
                             "--headless=new","--disable-gpu","--disable-breakpad","--disable-background-networking",
                             "--no-first-run","--no-default-browser-check",f"--user-data-dir={profile}",
                             "--remote-debugging-port=0","--window-size=1320,1000","about:blank"],
                            env=env,stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,
                            creationflags=subprocess.CREATE_NO_WINDOW)
    try:
        port_file = profile / "DevToolsActivePort"
        for _ in range(120):
            if port_file.is_file(): break
            time.sleep(.1)
        port = port_file.read_text().splitlines()[0]
        targets = httpx.get(f"http://127.0.0.1:{port}/json/list",trust_env=False).json()
        target = next(t for t in targets if t["type"] == "page")["webSocketDebuggerUrl"]
        with connect(target,proxy=None) as socket:
            serial = 0
            def cdp(method,**params):
                nonlocal serial
                serial += 1
                socket.send(json.dumps({"id":serial,"method":method,"params":params}))
                while True:
                    resp=json.loads(socket.recv(timeout=25))
                    if resp.get("id") == serial:
                        if "error" in resp: raise RuntimeError(resp["error"])
                        return resp["result"]
            def evaluate(js):
                value=cdp("Runtime.evaluate",expression=js,returnByValue=True)
                if "exceptionDetails" in value: raise RuntimeError(value["exceptionDetails"].get("text","JS exception"))
                return value["result"].get("value")
            def wait(js):
                for _ in range(110):
                    if evaluate(js): return
                    time.sleep(.2)
                raise AssertionError(evaluate("document.body?.innerText.slice(-1500)"))
            def navigate(route):
                cdp("Page.navigate",url=frontend+route)
                wait(f"location.pathname === {json.dumps(route)} && document.readyState !== 'loading'")
            yield evaluate, wait, navigate, cdp
    finally:
        if proc.poll() is None:
            subprocess.run(["taskkill.exe","/PID",str(proc.pid),"/T","/F"],capture_output=True)

@contextmanager
def regression_frontend(env, log_dir, backend_url):
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    runner = """
import { join } from 'node:path';
import { pathToFileURL } from 'node:url';
const [root, port, backend, cacheDir] = process.argv.slice(1);
const { createServer } = await import(pathToFileURL(join(root,'node_modules/vite/dist/node/index.js')).href);
const { default: vue } = await import(pathToFileURL(join(root,'node_modules/@vitejs/plugin-vue/dist/index.mjs')).href);
const server = await createServer({root, configFile:false, cacheDir, plugins:[vue()],
  resolve:{alias:{'@':join(root,'src')}},
  server:{host:'127.0.0.1',port:Number(port),strictPort:true,proxy:{'/api':{target:backend,changeOrigin:true}}}});
await server.listen();
"""
    url = f"http://127.0.0.1:{port}"
    with (log_dir / "share-frontend.log").open("wb") as log:
        proc = subprocess.Popen(["node", "--input-type=module", "-e", runner, str(PROJECT / "frontend"),
                                 str(port), backend_url, str(log_dir / "vite-cache")], env={**env, "VITE_API_BASE_URL": ""},
                                stdout=log, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                                creationflags=subprocess.CREATE_NO_WINDOW)
        try:
            with httpx.Client(trust_env=False, timeout=3) as client:
                until(lambda: client.get(url + "/login").is_success, "frontend did not start")
            yield url
        finally:
            stop_server(proc)


def verify_share(client, env, logs, teacher, student, password, exam, learner_auth):
    expected = str(exam)
    assert client.get("/api/v1/exam/shareable-exams", headers=learner_auth).status_code == 403

    def sign_in(evaluate, wait, email):
        wait("!!document.querySelector('input[autocomplete=username]')")
        evaluate(f"""(() => {{
            for (const [key, value] of [['username', {json.dumps(email)}], ['current-password', {json.dumps(password)}]]) {{
                const field = document.querySelector('input[autocomplete="' + key + '"]');
                field.value = value;
                field.dispatchEvent(new Event('input', {{bubbles:true}}));
            }}
            document.querySelector('form').requestSubmit();
        }})()""")

    with regression_frontend(env, logs, str(client.base_url)) as url:
        with browser(env, logs, url) as (evaluate, wait, navigate, cdp):
            navigate("/login")
            sign_in(evaluate, wait, teacher)
            wait("location.pathname === '/dashboard'")
            navigate("/teacher/exam-review")
            cdp("Browser.grantPermissions", origin=url, permissions=["clipboardReadWrite", "clipboardSanitizedWrite"])
            wait(f"Array.from(document.querySelectorAll('#share-exam option')).some(o => o.value === {json.dumps(expected)})")
            evaluate(f"""(() => {{
                const el = document.querySelector('#share-exam');
                el.value = {json.dumps(expected)};
                el.dispatchEvent(new Event('change', {{bubbles:true}}));
            }})()""")
            wait("!!document.querySelector('.share-controls input')?.value")
            cdp("Page.bringToFront")
            x, y = evaluate("""(() => { const r=document.querySelector('.share-controls button').getBoundingClientRect();
                return [r.x+r.width/2,r.y+r.height/2] })()""")
            cdp("Input.dispatchMouseEvent",type="mousePressed",x=x,y=y,button="left",clickCount=1)
            cdp("Input.dispatchMouseEvent",type="mouseReleased",x=x,y=y,button="left",clickCount=1)
            wait("document.body.innerText.includes('答卷提交链接已复制')")
            link=cdp("Runtime.evaluate",expression="navigator.clipboard.readText()",awaitPromise=True,returnByValue=True)["result"]["value"]
            assert link == url + "/exam?exam_id=" + expected, link
        with browser(env, logs, url) as (evaluate, wait, navigate, cdp):
            cdp("Page.navigate",url=link)
            wait(f"location.pathname === '/login' && new URLSearchParams(location.search).get('exam_id') === {json.dumps(expected)}")
            sign_in(evaluate, wait, student)
            wait("location.pathname === '/exam' && document.querySelector('.shared-title strong')?.innerText === '回归测试答卷'")
            assert evaluate("!!document.querySelector('#exam-file') && !document.querySelector('#exam-id')")
    print("PASS share: teacher copied link; logged-out student returned to the correct exam after sign-in", flush=True)


def verify_exam(env, logs):
    exam, question, student_id, teacher_id = (uuid4() for _ in range(4))
    password = uuid4().hex
    identities = {student_id: "student", teacher_id: "teacher"}
    answer = (PROJECT / "tests/fixtures/exam/student_answer.docx").read_bytes()

    def email(user_id):
        return f"regression-{user_id.hex}@eduagent.local"

    async def seed(conn):
        hashed = CryptContext(schemes=["bcrypt"]).hash(password)
        for user_id, role in identities.items():
            await conn.execute("INSERT INTO users(id,username,email,password_hash,role) VALUES($1,$2,$3,$4,$5)",
                               user_id, f"regression-{user_id.hex}", email(user_id), hashed, role)
        await conn.execute("INSERT INTO exams(id,title) VALUES($1,'回归测试答卷')", exam)
        await conn.execute("""INSERT INTO questions(id,exam_id,question_no,question_type,content,score)
                              VALUES($1,$2,4,'short_answer','回归测试简答题',10)""", question, exam)

    async def cleanup(conn):
        await conn.execute("DELETE FROM exam_submissions WHERE exam_id=$1 AND student_id=$2", exam, student_id)
        await conn.execute("DELETE FROM exams WHERE id=$1", exam)
        await conn.execute("DELETE FROM users WHERE id IN ($1,$2)", student_id, teacher_id)

    async def checkpoint(conn):
        row = await conn.fetchrow("""SELECT status, work_stage, work_docx IS NOT NULL AS has_docx
                                     FROM exam_submissions WHERE id=$1""", UUID(submission))
        assert row["status"] == "ai_processing" and row["work_stage"] == "load_questions_meta", row
        assert not row["has_docx"], row

    def auth(client, user_id):
        response = client.post("/api/v1/auth/login", json={"username": email(user_id), "password": password})
        return {"Authorization": f"Bearer {response.raise_for_status().json()['access_token']}"}

    def submit(client):
        return client.post("/api/v1/exam/submit", headers=student, data={"exam_id": str(exam)},
                           files={"file": ("answer.docx", answer)})

    def state(client):
        return client.get(student_path, headers=student).raise_for_status().json()

    asyncio.run(database(env, seed))
    try:
        with api("hold", env, logs, question) as client:
            student = auth(client, student_id)
            verify_share(client, env, logs, email(teacher_id), email(student_id), password, exam, student)
            with ThreadPoolExecutor(max_workers=3) as executor:
                responses = list(executor.map(lambda _: submit(client), range(3)))
            assert sorted(response.status_code for response in responses) == [202, 409, 409]
            submission = next(response.json()["submission_id"] for response in responses if response.status_code == 202)
            student_path = f"/api/v1/exam/my-submissions/{submission}"
            until(lambda: "fixture: hold inside subjective grading" in (logs / "hold.log").read_text(encoding="utf-8"),
                  "expected grading to reach the hold")
            asyncio.run(database(env, checkpoint))
            assert state(client)["status"] == "ai_processing"
            with api("exam_competitor", env, logs):
                time.sleep(3)
                assert "exam.job_claimed" not in (logs / "exam_competitor.log").read_text(encoding="utf-8")
        print("PASS exam: one of three uploads accepted; competing worker blocked; API terminated mid-grading", flush=True)

        with api("missing", env, logs, question) as client:
            student, teacher = auth(client, student_id), auth(client, teacher_id)
            until(lambda: state(client) == {"submission_id": submission, "status": "pending_review"},
                  "expected automatic recovery without resubmission")
            assert submit(client).status_code == 409
        recovered = (logs / "missing.log").read_text(encoding="utf-8")
        assert "after_stage='load_questions_meta'" in recovered and "parse_word.done" not in recovered
        print("PASS exam: reloaded saved questions and advanced to teacher review without uploading again", flush=True)

        with api("exam_publish", env, logs) as client:
            student, teacher = auth(client, student_id), auth(client, teacher_id)
            prefix = f"/api/v1/exam/submissions/{submission}"
            review = client.get(prefix + "/review", headers=teacher).raise_for_status().json()["pre_review_summary"]
            assert review["full_score"] == 10 and len(review["by_question"]) == 1, review
            item = review["by_question"][0]
            assert item["question_id"] == str(question) and item["requires_manual_score"], item
            confirm = prefix + "/confirm"
            assert client.post(confirm, headers=teacher, json={"action": "approve"}).status_code == 422
            assert state(client) == {"submission_id": submission, "status": "pending_review"}
            decision = {"action": "modify", "modifications": [
                {"question_id": str(question), "new_score": 4.5, "comment": "回归测试批注"},
            ]}
            client.post(confirm, headers=teacher, json=decision).raise_for_status()
            assert client.post(confirm, headers=teacher, json=decision).status_code == 409
            result = state(client)
            assert result["status"] == "published"
            summary = result["pre_review_summary"]
            item = summary["by_question"][0]
            assert summary["total_score"] == item["final_score"] == 4.5 and summary["full_score"] == 10, summary
            assert item["teacher_comment"] == "回归测试批注"
        print("PASS exam: blocked missing grade; published 4.5; student API returned 4.5 and teacher comment", flush=True)
    finally:
        asyncio.run(database(env, cleanup))


def verify_resume(env, logs):
    import fitz

    student = uuid4()
    email, password = f"regression-{student.hex}@eduagent.local", uuid4().hex

    async def seed(conn):
        hashed = CryptContext(schemes=["bcrypt"]).hash(password)
        await conn.execute("INSERT INTO users(id, username, email, password_hash, role) VALUES($1,$2,$3,$4,'student')",
                           student, email, email, hashed)

    def auth(client):
        data = client.post("/api/v1/auth/login", json={"username": email, "password": password}).raise_for_status().json()
        return {"Authorization": "Bearer " + data["access_token"]}

    asyncio.run(database(env, seed))
    with fitz.open() as pdf:
        pdf.new_page().insert_text((72,72), "Regression Student | Backend Engineer | PostgreSQL")
        content = pdf.tobytes()
    with api("resume_hold", env, logs, student) as client:
        headers = auth(client)
        review = client.post("/api/v1/resume/upload", headers=headers,
                             files={"file": ("fixture.pdf", content, "application/pdf")}).raise_for_status().json()
        route = f"/api/v1/resume/reviews/{review['review_id']}"
        until(lambda: "fixture: reached resume summary" in (logs / "resume_hold.log").read_text(encoding="utf-8"),
              "expected resume checkpoint")
    with api("resume_complete", env, logs, student) as client:
        headers = auth(client)

        def completed():
            report = client.get(route, headers=headers).raise_for_status().json()
            return report if report["status"] == "done" else None

        report = until(completed, "expected resumed resume report")
        assert len(report["dimension_scores"]) == 6 and report["weighted_score"] == 70
        saved = (logs / "resume_complete.log").read_text(encoding="utf-8")
        assert "after_stage='diagnose_issues'" in saved and "extract_text.done" not in saved
    print("PASS resume: restored the same report after restart without rerunning completed stages", flush=True)


async def verify_knowledge(env):
    from backend.config import get_settings
    os.environ.update({name: env[name] for name in ("DB_HOST","DB_PORT","DB_NAME","DB_USER","MILVUS_HOST","MILVUS_PORT")})
    os.environ["DB_PASSWORD"] = env.get("DB_PASSWORD", "")
    from sqlalchemy import text
    from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
    from backend import dependencies
    dependencies.engine = create_async_engine(
        get_settings().database_url,
        connect_args={"server_settings": {"search_path": env["REGRESSION_SCHEMA"] + ",public"}},
    )
    dependencies.AsyncSessionLocal = async_sessionmaker(dependencies.engine, expire_on_commit=False)
    from backend.core.knowledge_base import active_revisions, COLLECTION_NAME, DocumentChunk, KnowledgeBaseClient
    from scripts.build_knowledge_base import write_to_milvus

    tenant, document = "kb-regression-" + uuid4().hex, str(uuid4())
    dense, sparse = [1.0] + [0.0] * 1023, {1: 1.0}
    kb = KnowledgeBaseClient()
    old = DocumentChunk(uuid4().hex, "legacy regression lecture", dense, sparse,
                        "test", document, "fixture", "text", 0, "1.0", tenant)
    new = replace(old, id=uuid4().hex, content="new regression lecture", version="2.0")

    async def hits():
        revisions = await active_revisions(tenant, "test")
        rows = kb._hybrid_search(dense, sparse, 5, kb._build_filter(tenant, "test", revisions), revisions)
        return [row["content"] for row in rows]

    try:
        kb.upsert_chunks([old])
        assert await hits() == [old.content]
        with patch.object(kb._client, "get", return_value=[]):
            try:
                await write_to_milvus([new])
            except RuntimeError as exc:
                assert "Milvus" in str(exc)
            else:
                raise AssertionError("Expected read-back verification failure")
        assert await hits() == [old.content]
        await write_to_milvus([new])
        assert await hits() == [new.content]
    finally:
        kb._client.delete(COLLECTION_NAME, filter=f'tenant_id == "{tenant}"')
        async with dependencies.AsyncSessionLocal.begin() as db:
            await db.execute(text("DELETE FROM knowledge_document_versions WHERE tenant_id=:tenant"), {"tenant":tenant})
        await dependencies.engine.dispose()
    print("PASS knowledge: failed verification kept old lecture; successful update exposed the new version", flush=True)


def main():
    if not (PROJECT / "backend/main.py").is_file():
        raise SystemExit("Run from the EduAgent source directory.")
    milvus_host = RUNTIME / "milvus/host.txt"
    from dotenv import load_dotenv
    load_dotenv(PROJECT / ".env.local")
    env = dict(os.environ)
    env.setdefault("DB_HOST", "127.0.0.1")
    env.setdefault("DB_PORT", "5433")
    env.setdefault("DB_NAME", "eduagent")
    env.setdefault("DB_USER", "eduagent_local")
    env.setdefault("MILVUS_HOST", milvus_host.read_text().strip() if milvus_host.is_file() else "127.0.0.1")
    env.setdefault("MILVUS_PORT", "19531")
    logs = RUNTIME / ("failure-regression-" + uuid4().hex[:8])
    logs.mkdir()
    env.update(PYTHONPATH=str(PROJECT), WARMUP_MODELS="false", PYTHONDONTWRITEBYTECODE="1",
               PYTHONIOENCODING="utf-8", LANGFUSE_PUBLIC_KEY="", LANGFUSE_SECRET_KEY="",
               TEMP=str(logs), TMP=str(logs))
    print(f"API logs: {logs}", flush=True)
    schema = "regression_" + uuid4().hex
    isolated = {**env, "REGRESSION_SCHEMA": schema}

    async def create_schema(conn):
        await conn.execute(f'CREATE SCHEMA "{schema}"')
        await conn.execute(f'SET LOCAL search_path TO "{schema}", public')
        await conn.execute((PROJECT / "scripts/init_db.sql").read_text(encoding="utf-8"))

    async def drop_schema(conn):
        await conn.execute(f'DROP SCHEMA IF EXISTS "{schema}" CASCADE')

    asyncio.run(database(env, create_schema))
    try:
        verify_readiness(isolated, logs)
        verify_exam(isolated, logs)
        verify_resume(isolated, logs)
        asyncio.run(verify_knowledge(isolated))
    finally:
        asyncio.run(database(env, drop_schema))
    print("PASS all failure regressions", flush=True)


if __name__ == "__main__":
    if sys.argv[1:2] == ["--serve"]:
        serve(*sys.argv[2:])
    else:
        main()
