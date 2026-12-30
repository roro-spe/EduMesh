"""Register one versioned API for both applications and shared workflows."""

from fastapi import APIRouter

from backend.api.v1 import auth, exam, exam_management, qa, teaching, unified_chat
from backend.api.v1.student import assistant_tasks, interview, learning, profile, resume
from backend.api.v1.teacher import knowledge, tenant_admin

api_router = APIRouter()
api_router.include_router(auth.router, prefix="/auth", tags=["认证"])
api_router.include_router(unified_chat.router, prefix="/chat", tags=["AI助手"])
api_router.include_router(qa.router, prefix="/qa", tags=["智能问答"])
api_router.include_router(exam.router, prefix="/exam", tags=["试卷批改"])
api_router.include_router(exam_management.router, prefix="/exam", tags=["试卷管理"])
api_router.include_router(resume.router, prefix="/resume", tags=["简历审查"])
api_router.include_router(interview.router, prefix="/interview", tags=["模拟面试"])
api_router.include_router(knowledge.router, prefix="/knowledge", tags=["知识库审核"])
api_router.include_router(learning.router, prefix="/learning", tags=["学习闭环"])
api_router.include_router(assistant_tasks.router, prefix="/assistant", tags=["助手任务"])
api_router.include_router(teaching.router, prefix="/teaching", tags=["班级教学"])
api_router.include_router(profile.router, prefix="/student", tags=["学生个人资料"])
api_router.include_router(tenant_admin.router, prefix="/tenant-admin", tags=["机构管理"])
