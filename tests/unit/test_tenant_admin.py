"""Unit tests for Tenant Admin APIs, AI usage isolation, and benchmark suite."""

from uuid import UUID

import pytest
from fastapi import HTTPException
from pydantic import ValidationError

from backend.api.v1.teacher import tenant_admin as api
from backend.schemas.tenant_admin import TenantMemberCreate, TenantMemberStatusUpdate
from scripts.evaluation.run_benchmark_suite import run_all


def test_member_create_schema_validates_and_normalizes():
    with pytest.raises(ValidationError):
        TenantMemberCreate(username="ab", email="bad", password="short", role="student")
    req = TenantMemberCreate(
        username="student_demo02",
        email=" Student02@EduMesh.LOCAL ",
        password="Password123",
        role="student",
    )
    assert req.email == "student02@edumesh.local"


@pytest.mark.asyncio
async def test_cannot_disable_self_and_cross_tenant_returns_404(monkeypatch):
    caller = {"user_id": "11111111-1111-1111-1111-111111111111", "role": "teacher", "tenant_id": "tenant_qihang"}
    with pytest.raises(HTTPException) as self_err:
        await api.update_tenant_member_status(
            UUID(caller["user_id"]),
            TenantMemberStatusUpdate(is_active=False),
            current_user=caller,
            db=None,
        )
    assert self_err.value.status_code == 400

    async def missing_member(db, tenant_id, member_id, is_active):
        assert tenant_id == "tenant_qihang"
        return None

    monkeypatch.setattr(api.repo, "set_member_active", missing_member)
    with pytest.raises(HTTPException) as other_err:
        await api.update_tenant_member_status(
            UUID("22222222-2222-2222-2222-222222222222"),
            TenantMemberStatusUpdate(is_active=False),
            current_user=caller,
            db=None,
        )
    assert other_err.value.status_code == 404


def test_offline_benchmark_suite_runs_cleanly():
    metrics = run_all()
    assert metrics["exam_baseline"]["samples"] == 12
    assert metrics["exam_baseline"]["quadratic_weighted_kappa"] > 0.9
    assert metrics["resume_consistency"]["tiers_in_order"] is True
    assert metrics["interview_quality"]["complete_rate"] == 1.0
    assert metrics["system_health"]["error_rate"] == 0.0
