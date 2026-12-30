import uuid
from datetime import datetime, timezone
from uuid import UUID

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from sqlalchemy import text

from backend.core.resume_versions import (
    ResumeVersionDraft,
    build_resume_draft,
    create_resume_version,
    get_owned_version,
    insert_resume_version,
    owner_params,
)
from backend.core.access import active_student
from backend.dependencies import AsyncSessionLocal
from backend.repositories.resume_versions import interview_counts
from backend.services.resume_reports import review_history, review_summary, safe_scores, version_response


router = APIRouter()
_LEGACY_REVIEW_TIMEOUT = 15 * 60


@router.post("/upload", status_code=202)         # 202 Accepted：已接受、正在处理
async def upload_resume(
    file: UploadFile = File(...),                # 上传的文件
    current_user: dict = Depends(active_student),   # 鉴权：拿到当前学生
):
    """上传 PDF 简历，触发异步审查，立即返回 review_id。"""
    if not (file.filename or "").lower().endswith(".pdf"):       # 只收 PDF
        raise HTTPException(status_code=400, detail="仅支持 PDF 格式")

    review_id  = str(uuid.uuid4())
    student_id = current_user["user_id"]
    tenant_id  = current_user["tenant_id"]

    # 1. 读取并校验文件（用 await 读，避免阻塞事件循环）
    MAX_PDF_SIZE = 10 * 1024 * 1024
    file_bytes = await file.read(MAX_PDF_SIZE + 1)
    if len(file_bytes) > MAX_PDF_SIZE:
        raise HTTPException(status_code=413, detail="文件过大，最大支持 10 MiB")
    if not file_bytes:
        raise HTTPException(status_code=400, detail="上传文件为空")
    if not file_bytes.startswith(b"%PDF-"):
        raise HTTPException(status_code=400, detail="文件内容不是有效的 PDF 文档")

    # 文件和工单在同一事务提交，工作进程可以在重启后继续领取。
    async with AsyncSessionLocal.begin() as session:
        version = await insert_resume_version(
            session, owner_params(current_user), name=file.filename[:200], content="", source="upload",
        )
        await session.execute(text("""
            INSERT INTO resume_reviews (
                id, tenant_id, student_id, pdf_minio_path, status, work_pdf, work_state, version_id
            ) VALUES (:id, :tenant_id, :student_id, :path, 'processing', :pdf, '{}', :version_id)
        """), {"id": review_id, "tenant_id": tenant_id, "student_id": student_id,
               "path": f"resumes/{student_id}/{review_id}.pdf", "pdf": file_bytes, "version_id": version["id"]})

    return {                                          # 立即返回（不等审查完成）
        "review_id": review_id, "version_id": version["id"], "status": "processing",
        "message": "简历已上传，正在审查中，预计 30-60 秒完成。",
    }


@router.get("/reviews/{review_id}")
async def get_review(review_id: UUID, current_user: dict = Depends(active_student)):
    """查询审查状态/结果。processing / done / failed / 404。"""
    async with AsyncSessionLocal() as session:
        result = await session.execute(
            text("""
                SELECT id, version_id, status, scores, issues, summary, error_msg, updated_at,
                       work_state IS NOT NULL AS recoverable
                FROM resume_reviews
                WHERE id = :review_id AND student_id = :student_id AND tenant_id = :tenant_id
            """),
            {"review_id": review_id, **owner_params(current_user)},
        )
        row = result.mappings().fetchone()

    if not row:                                       # 不存在或不属于自己
        raise HTTPException(status_code=404, detail="审查记录不存在")
    identity = {"review_id": review_id, "version_id": row["version_id"]}

    if row["status"] == "processing":
        # 升级前的任务没有独立保存 PDF，沿用旧记录的超时提示。
        if not row["recoverable"]:
            elapsed = (datetime.now(timezone.utc) - row["updated_at"]).total_seconds()
            if elapsed >= _LEGACY_REVIEW_TIMEOUT:
                message = "此审查任务在升级前中断，请重新上传。"
                async with AsyncSessionLocal.begin() as session:
                    updated = await session.execute(text("""
                        UPDATE resume_reviews SET status = 'failed', error_msg = :message, updated_at = NOW()
                        WHERE id = :id AND student_id = :student_id
                          AND tenant_id = :tenant_id
                          AND status = 'processing' AND work_state IS NULL
                    """), {"id": review_id, **owner_params(current_user), "message": message})
                if updated.rowcount:
                    return {**identity, "status": "failed", "error_msg": message}
        return {**identity, "status": "processing"}

    if row["status"] == "failed":
        return {**identity, "status": "failed",
                "error_msg": row.get("error_msg") or "审查任务失败，请重新上传。"}

    # status == done：JSONB 列已被 asyncpg 自动反序列化为 dict/list，无需 json.loads
    def _to_dict(v):
        if v is None:
            return {}
        if isinstance(v, (dict, list)):
            return v
        import json as _json
        return _json.loads(v)

    scores_data, legacy_failure = safe_scores(row["scores"])
    return {
        **identity, "status": "done",
        "weighted_score": scores_data.get("weighted_score"),
        "dimension_scores": scores_data.get("dimension_scores", []),
        "issues": _to_dict(row["issues"]) if not isinstance(row["issues"], list) else row["issues"],
        "summary": {} if legacy_failure else _to_dict(row["summary"]),
    }


@router.delete("/reviews/{review_id}", status_code=204)
async def delete_review(review_id: UUID, current_user: dict = Depends(active_student)):
    """删除本人的简历记录，同时解除面试关联并保留面试历史。"""
    params = {
        "review_id": review_id, "student_id": current_user["user_id"],
        "tenant_id": current_user["tenant_id"],
    }
    async with AsyncSessionLocal.begin() as session:
        existing = (await session.execute(text("""
            SELECT version_id FROM resume_reviews
            WHERE id = :review_id AND student_id = :student_id AND tenant_id = :tenant_id
            FOR UPDATE
        """), params)).mappings().one_or_none()
        if existing is None:
            raise HTTPException(status_code=404, detail="记录不存在")
        if existing["version_id"] is not None:
            raise HTTPException(status_code=409, detail="版本关联的审查报告需要保留")
        await session.execute(text("""
            UPDATE interview_sessions
            SET resume_review_id = NULL, turn_state = turn_state - 'resume_review_id'
            WHERE resume_review_id = :review_id AND student_id = :student_id AND tenant_id = :tenant_id
        """), params)
        await session.execute(text("""
            DELETE FROM resume_reviews
            WHERE id = :review_id AND student_id = :student_id AND tenant_id = :tenant_id
        """), params)


@router.get("/reviews")
async def list_reviews(current_user: dict = Depends(active_student)):
    """列出本人历史审查记录（摘要，按时间倒序）。"""
    async with AsyncSessionLocal() as session:
        result = await session.execute(
            text("""
                SELECT id, version_id, status, created_at, scores
                FROM resume_reviews
                WHERE student_id = :student_id AND tenant_id = :tenant_id
                ORDER BY created_at DESC, id DESC
                LIMIT 50
            """),
            owner_params(current_user),
        )
        rows = result.mappings().all()

    items = [review_summary(row) for row in rows]
    return {"items": items, "total": len(items)}


@router.get("/versions")
async def list_versions(current_user: dict = Depends(active_student)):
    owner = owner_params(current_user)
    async with AsyncSessionLocal() as session:
        rows = (await session.execute(text("""
            SELECT v.id, v.version_no, v.name, v.source, v.source_review_id, v.parent_version_id,
                   i.session_id AS source_interview_session_id, v.created_at
            FROM resume_versions v
            LEFT JOIN interview_sessions i ON i.id = v.source_interview_session_id
                AND i.tenant_id = v.tenant_id AND i.student_id = v.student_id
            WHERE v.tenant_id = :tenant_id AND v.student_id = :student_id
            ORDER BY v.version_no DESC
        """), owner)).mappings().all()
        history = await review_history(session, owner)
        counts = await interview_counts(session, owner)
    return {"items": [version_response(row, history, counts) for row in rows], "total": len(rows)}


@router.post("/versions", status_code=201)
async def create_version(req: ResumeVersionDraft, current_user: dict = Depends(active_student)):
    async with AsyncSessionLocal.begin() as session:
        version = await create_resume_version(session, owner_params(current_user), req)
    return version_response(version, {})


@router.get("/versions/{version_id}")
async def get_version(version_id: uuid.UUID, current_user: dict = Depends(active_student)):
    owner = owner_params(current_user)
    async with AsyncSessionLocal() as session:
        row = await get_owned_version(session, owner, version_id)
        history = await review_history(session, owner, version_id)
        counts = await interview_counts(session, owner, version_id)
    return version_response(row, history, counts)


@router.post("/versions/{version_id}/review", status_code=202)
async def review_version(version_id: uuid.UUID, current_user: dict = Depends(active_student)):
    owner = owner_params(current_user)
    async with AsyncSessionLocal.begin() as session:
        row = await get_owned_version(session, owner, version_id, lock=True)
        if not row["content"].strip():
            raise HTTPException(409, "简历版本尚未提取出可审查的正文")
        in_flight = await session.scalar(text("""
            SELECT id FROM resume_reviews
            WHERE version_id = :version_id AND student_id = :student_id AND tenant_id = :tenant_id
              AND status = 'processing'
            LIMIT 1
        """), {**owner, "version_id": version_id})
        if in_flight is not None:
            raise HTTPException(409, "该简历版本正在审查中，请稍候查看结果")
        review_id = str(uuid.uuid4())
        await session.execute(text("""
            INSERT INTO resume_reviews (id, tenant_id, student_id, pdf_minio_path, status, version_id, work_state)
            VALUES (:review_id, :tenant_id, :student_id, :path, 'processing', :version_id, '{}')
        """), {**owner, "review_id": review_id, "version_id": version_id, "path": f"resume-versions/{version_id}"})
    return {"review_id": review_id, "version_id": str(version_id), "status": "processing"}


@router.post("/reviews/{review_id}/draft")
async def draft_from_review(review_id: UUID, current_user: dict = Depends(active_student)):
    review = await get_review(review_id, current_user)
    if review["status"] != "done" or not review["version_id"]:
        raise HTTPException(409, "需要关联到简历版本的已完成审查")
    async with AsyncSessionLocal() as session:
        version = await get_owned_version(session, owner_params(current_user), review["version_id"])
    return build_resume_draft(
        version, source="resume_review", source_review_id=review_id,
        suggestions=review["summary"].get("core_improvements", []),
    )

if __name__ == '__main__':
    # uvicorn main:app --host 0.0.0.0 --port 8000 --reload
    ...
