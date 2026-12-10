from __future__ import annotations
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field
from app.core.code_sync import python_to_steps, steps_to_python
from app.core.diagnostics import diagnose_workflow
from app.core.hotkey_manager import hotkey_manager
from app.core.runner import runner
from app.database import db
from app.models import (
    RunRequest,
    SingleStepTestRequest,
    Workflow,
    WorkflowCreate,
    WorkflowStep,
    WorkflowUpdate,
)

router = APIRouter(prefix="/api/workflows", tags=["workflows"])


class RenderCodeRequest(BaseModel):
    steps: list[WorkflowStep] = Field(default_factory=list)


class SyncCodeRequest(BaseModel):
    code: str = ""
    existing_steps: list[WorkflowStep] = Field(default_factory=list)


@router.get("", response_model=list[Workflow])
def list_workflows():
    return db.list_workflows()


@router.get("/{workflow_id}", response_model=Workflow)
def get_workflow(workflow_id: str):
    wf = db.get_workflow(workflow_id)
    if not wf:
        raise HTTPException(status_code=404, detail="工作流不存在")
    return wf


@router.post("", response_model=Workflow)
def create_workflow(data: WorkflowCreate):
    # Keep steps and script_code unified as two synchronized views of the same workflow!
    if data.steps and not (data.script_code or "").strip():
        data.script_code = steps_to_python(data.steps)
    elif not data.steps and (data.script_code or "").strip():
        ok, parsed, _, _ = python_to_steps(data.script_code, [])
        if ok and parsed:
            data.steps = parsed
    wf = db.create_workflow(data)
    if wf.hotkey:
        hotkey_manager.reload()
    return wf


@router.put("/{workflow_id}", response_model=Workflow)
def update_workflow(workflow_id: str, data: WorkflowUpdate):
    # Ensure unified steps <-> script_code consistency on save
    if data.steps is not None and (data.script_code is None or not data.script_code.strip()):
        data.script_code = steps_to_python(data.steps)
    wf = db.update_workflow(workflow_id, data)
    if not wf:
        raise HTTPException(status_code=404, detail="工作流不存在")
    if data.hotkey is not None:
        hotkey_manager.reload()
    return wf


@router.post("/render-code")
def render_steps_as_code(req: RenderCodeRequest):
    """Live Steps -> Python translation (same unified workflow entity)."""
    return {"code": steps_to_python(req.steps)}


@router.post("/sync-code")
def sync_code_to_steps(req: SyncCodeRequest):
    """Live Python -> Steps reverse translation (AST-based, zero data loss)."""
    ok, steps, err, lineno = python_to_steps(req.code, req.existing_steps)
    return {
        "ok": ok,
        "steps": [s.model_dump() for s in steps],
        "error": err,
        "line": lineno,
    }


@router.delete("/{workflow_id}")
def delete_workflow(workflow_id: str):
    if not db.delete_workflow(workflow_id):
        raise HTTPException(status_code=404, detail="工作流不存在")
    hotkey_manager.reload()
    return {"ok": True}


@router.post("/{workflow_id}/duplicate", response_model=Workflow)
def duplicate_workflow(workflow_id: str):
    orig = db.get_workflow(workflow_id)
    if not orig:
        raise HTTPException(status_code=404, detail="工作流不存在")
    copy_data = WorkflowCreate(
        name=f"{orig.name} (副本)",
        description=orig.description,
        category=orig.category,
        tags=orig.tags,
        mode=orig.mode,
        steps=orig.steps,
        script_code=orig.script_code,
        variables=orig.variables,
        inputs=orig.inputs,
        outputs=orig.outputs,
        settings=orig.settings,
        hotkey=None,
    )
    return db.create_workflow(copy_data)


@router.post("/{workflow_id}/run")
def run_workflow(workflow_id: str, req: RunRequest = RunRequest()):
    wf = db.get_workflow(workflow_id)
    if not wf:
        raise HTTPException(status_code=404, detail="工作流不存在")
    run_id = runner.start_workflow_async(
        wf,
        override_vars=req.variables,
        step_ids=req.step_ids,
        trigger_type=req.trigger_type,
        debug_mode=req.debug_mode,
        pause_on_error=req.pause_on_error,
        start_from_step_id=req.start_from_step_id,
        stop_after_step_id=req.stop_after_step_id,
        then_record=req.then_record,
        record_options=req.record_options,
        priority=req.priority,
        on_conflict=req.on_conflict,
    )
    run_rec = db.get_run(run_id)
    st = run_rec["status"] if run_rec else "running"
    return {
        "run_id": run_id,
        "workflow_id": workflow_id,
        "status": st,
        "queued": st == "queued",
        "queue": runner.queue_snapshot(),
    }


@router.post("/{workflow_id}/to-python")
def convert_to_python(workflow_id: str):
    wf = db.get_workflow(workflow_id)
    if not wf:
        raise HTTPException(status_code=404, detail="工作流不存在")
    code = steps_to_python(wf.steps)
    return {"code": code}


@router.post("/test-step")
def test_single_step(req: SingleStepTestRequest):
    return runner.test_single_step(req.step, req.variables, req.settings)


@router.post("/diagnose")
def diagnose_draft_workflow(data: WorkflowCreate, workflow_id: str = ""):
    return diagnose_workflow(data, workflow_id=workflow_id)


@router.get("/{workflow_id}/diagnose")
def diagnose_saved_workflow(workflow_id: str):
    wf = db.get_workflow(workflow_id)
    if not wf:
        raise HTTPException(status_code=404, detail="工作流不存在")
    return diagnose_workflow(wf, workflow_id=wf.id)
