"""Tenant organization administration & AI usage analytics endpoints."""

from __future__ import annotations

import asyncio
import types
from uuid import UUID

import bcrypt as _bcrypt
from fastapi import APIRouter, Depends, HTTPException, Query, status
from passlib.context import CryptContext
from sqlalchemy.ext.asyncio import AsyncSession

from backend.core.access import active_tenant_manager
from backend.dependencies import get_db
from backend.repositories import tenant_admin as repo
from backend.schemas.tenant_admin import TenantMemberCreate, TenantMemberStatusUpdate

if not hasattr(_bcrypt, "__about__"):
    _bcrypt.__about__ = types.SimpleNamespace(__version__=getattr(_bcrypt, "__version__", "4.x"))

pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto")
router = APIRouter()


@router.get("/overview")
async def get_tenant_overview(
    current_user: dict = Depends(active_tenant_manager),
    db: AsyncSession = Depends(get_db),
):
    return await repo.fetch_tenant_overview(db, current_user["tenant_id"])


@router.get("/members")
async def list_tenant_members(
    current_user: dict = Depends(active_tenant_manager),
    db: AsyncSession = Depends(get_db),
):
    members = await repo.list_members(db, current_user["tenant_id"])
    return {"tenant_id": current_user["tenant_id"], "members": members}


@router.post("/members", status_code=status.HTTP_201_CREATED)
async def create_tenant_member(
    req: TenantMemberCreate,
    current_user: dict = Depends(active_tenant_manager),
    db: AsyncSession = Depends(get_db),
):
    if await repo.member_conflict(db, req.username, req.email):
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="用户名或邮箱已存在")
    password_hash = await asyncio.get_running_loop().run_in_executor(None, pwd_context.hash, req.password)
    member = await repo.insert_member(
        db,
        tenant_id=current_user["tenant_id"],
        username=req.username,
        email=req.email,
        password_hash=password_hash,
        role=req.role,
    )
    return member


@router.patch("/members/{member_id}")
async def update_tenant_member_status(
    member_id: UUID,
    req: TenantMemberStatusUpdate,
    current_user: dict = Depends(active_tenant_manager),
    db: AsyncSession = Depends(get_db),
):
    if str(member_id) == str(current_user["user_id"]) and not req.is_active:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="不能停用当前登录账户")
    updated = await repo.set_member_active(db, current_user["tenant_id"], member_id, req.is_active)
    if not updated:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="未找到当前机构内的目标成员")
    return updated


@router.get("/usage")
async def get_tenant_ai_usage(
    days: int = Query(default=30, ge=1, le=365),
    current_user: dict = Depends(active_tenant_manager),
    db: AsyncSession = Depends(get_db),
):
    return await repo.fetch_usage_summary(db, current_user["tenant_id"], days=days)
