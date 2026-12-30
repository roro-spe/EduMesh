"""Private, self-entered student profile."""

from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.exception_handlers import http_exception_handler
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.routing import APIRoute
from pydantic import BaseModel, ConfigDict, Field, StringConstraints, field_validator
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from starlette.exceptions import HTTPException as StarletteHTTPException

from backend.core.access import active_student
from backend.core.logger import get_logger
from backend.dependencies import AsyncSessionLocal


Education = Literal["初中", "高中", "中专", "专科", "本科", "硕士", "博士", "其他"]
Year = Annotated[int, Field(ge=1900, le=2100)]
Text100 = Annotated[str, StringConstraints(max_length=100)]


class StudentProfile(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    nickname: Annotated[str, StringConstraints(max_length=30)] | None = None
    school: Text100 | None = None
    education: Education | None = None
    major: Text100 | None = None
    enrollment_year: Year | None = None
    graduation_year: Year | None = None
    interests: Annotated[str, StringConstraints(max_length=200)] | None = None
    learning_goals: Annotated[str, StringConstraints(max_length=500)] | None = None
    target_position: Text100 | None = None

    @field_validator("*", mode="before")
    @classmethod
    def normalize_text(cls, value):
        if not isinstance(value, str):
            return value
        value = value.strip()
        if "\0" in value or any("\ud800" <= char <= "\udfff" for char in value):
            raise ValueError("文字包含无法保存的字符")
        return value or None


_PROFILE_FIELDS = tuple(StudentProfile.model_fields)
_COLUMNS = ", ".join(_PROFILE_FIELDS)
_VALUES = ", ".join(f":{field}" for field in _PROFILE_FIELDS)
_UPDATES = ", ".join(f"{field} = EXCLUDED.{field}" for field in _PROFILE_FIELDS)
_MESSAGES = {
    "extra_forbidden": "包含不支持的资料字段",
    "greater_than_equal": "年份须介于 1900 和 2100 之间",
    "less_than_equal": "年份须介于 1900 和 2100 之间",
    "int_type": "年份须为整数",
    "json_invalid": "资料须为有效 JSON 对象",
    "literal_error": "请选择有效学历",
    "string_too_long": "文字超出长度限制",
    "string_type": "请输入文字",
    "value_error": "文字包含无法保存的字符",
}
_logger = get_logger(__name__)


class PrivateProfileRoute(APIRoute):
    def get_route_handler(self):
        handler = super().get_route_handler()

        async def handle(request: Request):
            try:
                response = await handler(request)
            except RequestValidationError as exc:
                # FastAPI's default errors can include raw input and unknown keys.
                errors = []
                for error in exc.errors():
                    field = error["loc"][1:2]
                    location = ["body", *field] if field and field[0] in _PROFILE_FIELDS else ["body"]
                    errors.append({"loc": location, "msg": _MESSAGES.get(error["type"], "资料格式错误")})
                response = JSONResponse({"detail": errors}, status_code=422)
            except StarletteHTTPException as exc:
                response = await http_exception_handler(request, exc)
            except SQLAlchemyError as exc:
                _logger.error("student_profile.database_failed", error_type=type(exc).__name__)
                response = JSONResponse({"detail": "暂时无法读取或保存个人资料，请重试"}, status_code=500)
            response.headers["Cache-Control"] = "no-store"
            return response

        return handle


router = APIRouter(route_class=PrivateProfileRoute)


@router.get("/profile", response_model=StudentProfile)
async def get_profile(student: dict = Depends(active_student)):
    async with AsyncSessionLocal() as db:
        row = (await db.execute(text(f"""
            SELECT {_COLUMNS}
            FROM users u LEFT JOIN student_profiles p
              ON p.student_id = u.id AND p.tenant_id = u.tenant_id
            WHERE u.id = :user_id AND u.tenant_id = :tenant_id AND u.role = 'student' AND u.is_active
        """), student)).mappings().one_or_none()
        if row is None:
            raise HTTPException(403, "学生权限不可用")
        return dict(row)


@router.patch("/profile", response_model=StudentProfile)
async def update_profile(patch: StudentProfile, student: dict = Depends(active_student)):
    async with AsyncSessionLocal.begin() as db:
        # Lock the owner before reading, including when a profile does not exist yet.
        owner = await db.scalar(text("""
            SELECT id FROM users
            WHERE id = :user_id AND tenant_id = :tenant_id AND role = 'student' AND is_active
            FOR NO KEY UPDATE
        """), student)
        if owner is None:
            raise HTTPException(403, "学生权限不可用")

        row = (await db.execute(text(f"""
            SELECT {_COLUMNS} FROM student_profiles
            WHERE student_id = :user_id AND tenant_id = :tenant_id
        """), student)).mappings().one_or_none()
        changes = patch.model_dump(exclude_unset=True)
        profile = StudentProfile().model_dump() if row is None else dict(row)
        profile.update(changes)
        enrollment = profile["enrollment_year"]
        graduation = profile["graduation_year"]
        if enrollment is not None and graduation is not None and enrollment > graduation:
            field = "graduation_year" if "graduation_year" in changes else "enrollment_year"
            raise HTTPException(422, [{"loc": ["body", field], "msg": "入学年份不得晚于毕业届别"}])

        if changes:
            await db.execute(text(f"""
                INSERT INTO student_profiles(tenant_id, student_id, {_COLUMNS})
                VALUES (:tenant_id, :user_id, {_VALUES})
                ON CONFLICT (tenant_id, student_id) DO UPDATE SET {_UPDATES}
            """), {**student, **profile})
    return profile
