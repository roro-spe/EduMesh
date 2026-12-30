from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import text

from backend.core.assistant_workflows import (
    ACTIONS,
    execute_draft,
    json_data,
    owner_params,
    public_draft,
    save_workflow,
    validate_payload,
)
from backend.core.logger import get_logger
from backend.dependencies import AsyncSessionLocal
from backend.core.access import assistant_student
from backend.schemas.assistant import DraftRequest, EditRequest, RevisionRequest, ConfirmRequest


router = APIRouter()
logger = get_logger(__name__)
_COLUMNS = "id, action_type, payload, source, status, result, created_at, confirmed_at"


async def _locked_draft(db, current_user, draft_id):
    params = {**owner_params(current_user), "id": str(draft_id)}
    row = (await db.execute(text(f"""
        SELECT {_COLUMNS} FROM assistant_action_drafts
        WHERE id=:id AND tenant_id=:tenant_id AND student_id=:student_id FOR UPDATE
    """), params)).mappings().one_or_none()
    if row is None:
        raise HTTPException(404, "草稿不存在")
    return public_draft(row), params


def _check_editable(draft, revision):
    if draft["status"] not in {"draft", "failed"}:
        raise HTTPException(409, "草稿已确认或放弃。")
    if draft["revision"] != revision:
        raise HTTPException(409, "草稿已更新，请刷新后重试。")


async def _update(db, draft, params, status, payload, result=None):
    source = {**draft["source"], "revision": draft["revision"] + 1}
    row = (await db.execute(text(f"""
        UPDATE assistant_action_drafts
        SET status=:status, payload=:payload, source=:source, result=:result,
            confirmed_at=CASE WHEN CAST(:status AS VARCHAR)='confirmed' THEN NOW() ELSE NULL END
        WHERE id=:id AND tenant_id=:tenant_id AND student_id=:student_id
        RETURNING {_COLUMNS}
    """), {**params, "status": status, "payload": json_data(payload), "source": json_data(source),
           "result": json_data(result) if result else None})).mappings().one()
    return public_draft(row)


@router.get("/drafts")
async def list_drafts(workflow_id: UUID | None = None, current_user: dict = Depends(assistant_student)):
    params = {**owner_params(current_user), "workflow_id": str(workflow_id) if workflow_id else None}
    async with AsyncSessionLocal() as db:
        rows = (await db.execute(text(f"""
            SELECT {_COLUMNS} FROM assistant_action_drafts
            WHERE tenant_id=:tenant_id AND student_id=:student_id
              AND (CAST(:workflow_id AS TEXT) IS NULL OR source->>'workflow_id'=CAST(:workflow_id AS TEXT))
            ORDER BY CASE WHEN CAST(:workflow_id AS TEXT) IS NOT NULL THEN source->>'step' END,
                     created_at DESC, id DESC LIMIT 50
        """), params)).mappings().all()
    return {"items": [public_draft(row) for row in rows], "total": len(rows)}


@router.post("/drafts", status_code=201)
async def create_draft(req: DraftRequest, current_user: dict = Depends(assistant_student)):
    if req.action_type not in {"study_plan", "practice"}:
        raise HTTPException(409, "请从助手会话和本人的业务记录生成此草稿。")
    draft = {"id": str(uuid4()), "action_type": req.action_type,
             "payload": validate_payload(req.action_type, req.payload), "source": {"revision": 0}}
    async with AsyncSessionLocal.begin() as db:
        await save_workflow(db, [draft], current_user)
        row, _ = await _locked_draft(db, current_user, draft["id"])
    return row


@router.patch("/drafts/{draft_id}")
async def edit_draft(draft_id: UUID, req: EditRequest, current_user: dict = Depends(assistant_student)):
    async with AsyncSessionLocal.begin() as db:
        draft, params = await _locked_draft(db, current_user, draft_id)
        _check_editable(draft, req.revision)
        if draft["action_type"] not in ACTIONS:
            raise HTTPException(409, "请重新生成符合当前流程的草稿。")
        payload = validate_payload(draft["action_type"], req.payload)
        return await _update(db, draft, params, "draft", payload)


@router.post("/drafts/{draft_id}/cancel")
async def cancel_draft(draft_id: UUID, req: RevisionRequest, current_user: dict = Depends(assistant_student)):
    async with AsyncSessionLocal.begin() as db:
        draft, params = await _locked_draft(db, current_user, draft_id)
        if draft["status"] == "cancelled":
            return {**draft, "idempotent": True}
        _check_editable(draft, req.revision)
        return await _update(db, draft, params, "cancelled", draft["payload"])


@router.post("/drafts/{draft_id}/confirm")
async def confirm_draft(draft_id: UUID, req: ConfirmRequest, current_user: dict = Depends(assistant_student)):
    async with AsyncSessionLocal.begin() as db:
        draft, params = await _locked_draft(db, current_user, draft_id)
        action = draft["action_type"]
        if action not in ACTIONS or (draft["result"] or {}).get("status") == "accepted":
            raise HTTPException(409, "此草稿没有可确认的业务动作，请使用对应业务页面或重新生成草稿。")
        if draft["status"] == "confirmed":
            return {**draft, "idempotent": True}
        _check_editable(draft, req.revision)
        payload = draft["payload"] if req.payload is None else req.payload
        payload = validate_payload(action, payload)
        try:
            async with db.begin_nested():
                result = await execute_draft(db, draft, payload, current_user)
        except HTTPException as exc:
            result = {"status": "failed", "code": exc.status_code, "message": exc.detail, "retryable": True}
        except Exception as exc:
            logger.error("assistant.confirm_failed", action=action, error_type=type(exc).__name__)
            result = {"status": "failed", "code": 503, "message": "暂时无法执行此步骤，请重试。", "retryable": True}
        status = "failed" if result.get("status") == "failed" else "confirmed"
        updated = await _update(db, draft, params, status, payload, result)
    return {**updated, "idempotent": False}
