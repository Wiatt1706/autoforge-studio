from __future__ import annotations
from typing import Optional
from fastapi import APIRouter, HTTPException

from app.core.runner import runner
from app.database import db

router = APIRouter(prefix="/api/runs", tags=["runs"])


@router.get("")
def list_runs(limit: int = 60, workflow_id: Optional[str] = None):
    return db.list_runs(limit=limit, workflow_id=workflow_id)


@router.get("/active")
def get_active_runs():
    return runner.active_runs_info()


@router.get("/queue")
def get_execution_queue():
    return runner.queue_snapshot()


@router.get("/stats")
def get_stats():
    return {
        **db.get_stats(),
        "active_runs": runner.active_runs_info(),
        "queue": runner.queue_snapshot(),
    }


@router.post("/stop-all")
def stop_all_runs():
    from app.core.recorder import recorder
    from app.core.overlay_tools import toolbox_manager
    count = runner.stop_all()
    rec_stopped = False
    if recorder.is_recording:
        recorder.stop()
        toolbox_manager.close_recorder_pill()
        rec_stopped = True
    return {"stopped": count, "recorder_stopped": rec_stopped}


@router.get("/{run_id}")
def get_run_detail(run_id: str):
    r = db.get_run(run_id)
    if not r:
        raise HTTPException(status_code=404, detail="运行记录不存在")
    return r


@router.delete("/{run_id}")
def delete_run(run_id: str):
    if not db.delete_run(run_id):
        raise HTTPException(status_code=404, detail="运行记录不存在")
    return {"ok": True}


@router.post("/{run_id}/stop")
def stop_run(run_id: str):
    return {"ok": runner.stop_run(run_id)}


@router.post("/{run_id}/pause")
def pause_run(run_id: str):
    return {"ok": runner.pause_run(run_id)}


@router.post("/{run_id}/resume")
def resume_run(run_id: str):
    return {"ok": runner.resume_run(run_id)}


@router.post("/{run_id}/step-over")
def step_over_run(run_id: str):
    return {"ok": runner.step_over_run(run_id)}


@router.post("/{run_id}/retry-step")
def retry_step_run(run_id: str):
    return {"ok": runner.retry_step_run(run_id)}


@router.post("/{run_id}/skip-step")
def skip_step_run(run_id: str):
    return {"ok": runner.skip_step_run(run_id)}


@router.post("/{run_id}/takeover-record")
def takeover_record_run(run_id: str):
    return {"ok": runner.takeover_record_run(run_id)}


@router.post("/{run_id}/restore-studio")
def restore_studio_for_run(run_id: str):
    return {"ok": runner.restore_studio_for_run(run_id)}


@router.post("/{run_id}/cancel-queue")
def cancel_queued_run(run_id: str):
    return {"ok": runner.cancel_queued(run_id)}


@router.post("/{run_id}/boost-priority")
def boost_queued_run(run_id: str):
    return {"ok": runner.boost_queued(run_id)}
