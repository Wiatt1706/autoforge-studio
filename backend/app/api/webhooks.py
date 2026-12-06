from __future__ import annotations
from typing import Any, Optional
from fastapi import APIRouter, Header, HTTPException, Query, Request

from app.core.runner import runner
from app.database import db

router = APIRouter(prefix="/api/webhooks", tags=["webhooks"])


@router.post("/{workflow_id}")
async def trigger_webhook(
    workflow_id: str,
    request: Request,
    token: Optional[str] = Query(default=None),
    x_autoforge_token: Optional[str] = Header(default=None),
):
    """External Digital Employee Webhook trigger: accepts JSON body as runtime variables."""
    wf = db.get_workflow(workflow_id)
    if not wf:
        raise HTTPException(status_code=404, detail="工作流不存在")

    provided = x_autoforge_token or token or ""
    if provided != wf.webhook_token:
        raise HTTPException(status_code=403, detail="无效的 Webhook Token")

    payload: dict[str, Any] = {}
    try:
        raw = await request.json()
        if isinstance(raw, dict):
            payload = raw
    except Exception:
        payload = {}

    run_id = runner.start_workflow_async(wf, override_vars=payload, trigger_type="webhook")
    return {"ok": True, "run_id": run_id, "workflow_id": workflow_id, "workflow_name": wf.name}
