from __future__ import annotations
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel
from app.core.scheduler import preview_cron_times, schedule_manager
from app.database import db
from app.models import Schedule, ScheduleCreate, ScheduleUpdate

router = APIRouter(prefix="/api/schedules", tags=["schedules"])


class CronPreviewReq(BaseModel):
    cron_expr: str
    count: int = 5


@router.get("", response_model=list[Schedule])
def list_schedules():
    items = db.list_schedules()
    for s in items:
        s.next_run_at = schedule_manager.get_next_run_time(s.id)
    return items


@router.post("", response_model=Schedule)
def create_schedule(data: ScheduleCreate):
    if not db.get_workflow(data.workflow_id):
        raise HTTPException(status_code=404, detail="关联的工作流不存在")
    sch = db.create_schedule(data)
    schedule_manager.sync_schedule(sch)
    sch.next_run_at = schedule_manager.get_next_run_time(sch.id)
    return sch


@router.put("/{schedule_id}", response_model=Schedule)
def update_schedule(schedule_id: str, data: ScheduleUpdate):
    sch = db.update_schedule(schedule_id, data)
    if not sch:
        raise HTTPException(status_code=404, detail="定时任务不存在")
    schedule_manager.sync_schedule(sch)
    sch.next_run_at = schedule_manager.get_next_run_time(sch.id)
    return sch


@router.delete("/{schedule_id}")
def delete_schedule(schedule_id: str):
    if not db.delete_schedule(schedule_id):
        raise HTTPException(status_code=404, detail="定时任务不存在")
    schedule_manager.sync_schedule(None, schedule_id)
    return {"ok": True}


@router.post("/cron-preview")
def cron_preview(req: CronPreviewReq):
    try:
        times = preview_cron_times(req.cron_expr, count=min(10, max(1, req.count)))
        return {"valid": True, "next_times": times}
    except Exception as e:
        return {"valid": False, "error": str(e), "next_times": []}
