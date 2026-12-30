"""Role checks. Active roles also verify the tenant and account in the database."""

from fastapi import Depends, HTTPException
from sqlalchemy import text

from backend.dependencies import AsyncSessionLocal, get_current_user


def require_teacher(user: dict = Depends(get_current_user)) -> dict:
    if user["role"] != "teacher":
        raise HTTPException(403, "仅教师可执行此操作")
    return user


def get_current_student(current_user: dict = Depends(get_current_user)) -> dict:
    if current_user.get("role") != "student":
        raise HTTPException(403, "仅学生可使用学习闭环")
    return current_user


async def has_role(user: dict, role: str) -> bool:
    if user["role"] != role:
        return False
    async with AsyncSessionLocal() as db:
        return bool(await db.scalar(text("""
            SELECT EXISTS (SELECT 1 FROM users
            WHERE id = :user_id AND tenant_id = :tenant_id AND role = :role AND is_active)
        """), {**user, "role": role}))


async def active_teacher(user: dict = Depends(require_teacher)):
    if not await has_role(user, "teacher"):
        raise HTTPException(403, "教师权限不可用")
    return user


async def active_tenant_manager(user: dict = Depends(get_current_user)) -> dict:
    role = user.get("role")
    if role not in {"teacher", "admin"} or not await has_role(user, role):
        raise HTTPException(403, "仅机构教师或管理员可执行此操作")
    return user


async def active_student(user: dict = Depends(get_current_student)):
    if not await has_role(user, "student"):
        raise HTTPException(403, "学生权限不可用")
    return user


async def assistant_student(user: dict = Depends(get_current_student)) -> dict:
    if not await has_role(user, "student"):
        raise HTTPException(403, "当前身份不能使用学生助手。")
    return user
