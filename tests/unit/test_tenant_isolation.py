from contextlib import asynccontextmanager

import pytest
from pydantic import ValidationError

from backend.agents.teaching import nodes
from backend.agents.teaching.graph import build_teaching_copilot_graph
from backend.api.v1 import auth


def test_tenant_registration_email_is_validated_and_normalized():
    fields = {"org_name": "Example Academy", "org_slug": "example", "admin_username": "example-teacher",
              "password": "Example123"}
    with pytest.raises(ValidationError):
        auth.TenantRegistrationRequest(**fields, admin_email="not-an-email")
    request = auth.TenantRegistrationRequest(**fields, admin_email=" Teacher@Example.ORG ")
    assert request.admin_email == "teacher@example.org"


@pytest.mark.asyncio
async def test_teaching_graph_scopes_evidence_to_current_tenant_and_class(monkeypatch):
    tenants = {
        "tenant_qihang": ("teacher-a", "course-a", "检索证据"),
        "tenant_starlight": ("teacher-b", "course-b", "微服务熔断"),
    }
    seen = []

    class Rows:
        def __init__(self, rows):
            self.rows = rows

        def mappings(self):
            return self

        def one(self):
            assert len(self.rows) == 1
            return self.rows[0]

        def all(self):
            return self.rows

    class Session:
        async def execute(self, statement, params):
            sql = str(statement)
            teacher, course, topic = tenants[params["tenant"]]
            assert (params["teacher"], params["course"]) == (teacher, course)
            seen.append(params["tenant"])
            if "knowledge_pending_queue" in sql:
                assert "k.tenant_id = :tenant" in sql
                assert "c.tenant_id = k.tenant_id" in sql
                assert "c.teacher_id = CAST(:teacher AS UUID)" in sql
                assert "cc.course_id = :course" in sql
                return Rows([{"question": topic, "confidence": 0.4}])
            assert "s.tenant_id = :tenant" in sql
            assert "c.teacher_id = CAST(:teacher AS UUID)" in sql
            assert "a.course_id = :course" in sql
            assert "m.student_id = s.student_id" in sql
            if "AVG(score)" in sql:
                assert "r.final_score IS NOT NULL" in sql
                return Rows([{"student_count": 1, "average_score": 8.0}])
            if "GROUP BY topic" in sql:
                return Rows([{"topic": topic, "misses": 1}])
            return Rows([{"title": f"{topic}复核"}])

    @asynccontextmanager
    async def session():
        yield Session()

    monkeypatch.setattr(nodes, "AsyncSessionLocal", session)
    graph = build_teaching_copilot_graph()
    for tenant, (teacher, course, topic) in tenants.items():
        result = await graph.ainvoke({
            "tenant_id": tenant, "teacher_id": teacher, "course_id": course,
            "query": "请分析班级学情并给出补学建议",
        })
        assert topic in result["answer"]
        assert all(other[2] not in result["answer"] for other in tenants.values() if other[2] != topic)
        assert len(result["trace"][1]["tools"]) == 4
    assert seen == ["tenant_qihang"] * 4 + ["tenant_starlight"] * 4


@pytest.mark.asyncio
async def test_legacy_login_rolls_back_before_retrying(monkeypatch):
    from types import SimpleNamespace

    calls = []

    class Session:
        async def execute(self, statement, params):
            if "LEFT JOIN tenants" in str(statement):
                calls.append("failed join")
                raise RuntimeError("table absent")
            assert calls == ["failed join", "rollback"]
            calls.append("fallback")
            return SimpleNamespace(fetchone=lambda: SimpleNamespace(
                id="user", tenant_id="tenant_qihang", tenant_name="tenant_qihang",
                role="teacher", is_active=True, password_hash="fixture",
            ))

        async def rollback(self):
            calls.append("rollback")

    monkeypatch.setattr(auth.pwd_context, "verify", lambda *args: True)
    monkeypatch.setattr(auth, "_create_access_token", lambda **kwargs: "synthetic-test-token")
    result = await auth.login(auth.LoginRequest(username="teacher", password="synthetic"), db=Session())
    assert result.tenant_id == result.tenant_name == "tenant_qihang"
    assert calls == ["failed join", "rollback", "fallback"]
