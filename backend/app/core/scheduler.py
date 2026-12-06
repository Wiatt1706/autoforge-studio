from __future__ import annotations
from datetime import datetime
from typing import Any, Optional
from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.cron import CronTrigger
from apscheduler.triggers.date import DateTrigger
from apscheduler.triggers.interval import IntervalTrigger
from croniter import croniter

from app.core.runner import broadcaster, runner
from app.database import db
from app.models import Schedule


def preview_cron_times(cron_expr: str, count: int = 5) -> list[str]:
    base = datetime.now()
    it = croniter(cron_expr.strip(), base)
    return [it.get_next(datetime).strftime("%Y-%m-%d %H:%M:%S") for _ in range(count)]


class ScheduleManager:
    def __init__(self) -> None:
        self._scheduler = BackgroundScheduler()
        self._started = False

    def start(self) -> None:
        if self._started:
            return
        self._scheduler.start()
        self._started = True
        self.reload_all()

    def shutdown(self) -> None:
        if self._started:
            try:
                self._scheduler.shutdown(wait=False)
            except Exception:
                pass
            self._started = False

    def reload_all(self) -> None:
        if not self._started:
            return
        self._scheduler.remove_all_jobs()
        for sch in db.list_schedules():
            if sch.enabled:
                self._add_job(sch)

    def sync_schedule(self, schedule: Optional[Schedule], schedule_id: str = "") -> None:
        if not self._started:
            return
        jid = schedule.id if schedule else schedule_id
        if jid and self._scheduler.get_job(jid):
            self._scheduler.remove_job(jid)
        if schedule and schedule.enabled:
            self._add_job(schedule)

    def get_next_run_time(self, schedule_id: str) -> Optional[str]:
        if not self._started:
            return None
        job = self._scheduler.get_job(schedule_id)
        if job and job.next_run_time:
            return job.next_run_time.strftime("%Y-%m-%d %H:%M:%S")
        return None

    def _add_job(self, sch: Schedule) -> None:
        trigger: Any = None
        try:
            if sch.trigger_type == "cron" and sch.cron_expr:
                parts = sch.cron_expr.strip().split()
                if len(parts) == 5:
                    minute, hour, day, month, dow = parts
                    trigger = CronTrigger(minute=minute, hour=hour, day=day, month=month, day_of_week=dow)
                elif len(parts) == 6:
                    sec, minute, hour, day, month, dow = parts
                    trigger = CronTrigger(second=sec, minute=minute, hour=hour, day=day, month=month, day_of_week=dow)
            elif sch.trigger_type == "interval" and sch.interval_seconds:
                trigger = IntervalTrigger(seconds=max(5, int(sch.interval_seconds)))
            elif sch.trigger_type == "once" and sch.run_at:
                dt = datetime.fromisoformat(sch.run_at.replace("Z", "+00:00"))
                if dt > datetime.now(dt.tzinfo):
                    trigger = DateTrigger(run_date=dt)
        except Exception as e:
            broadcaster.emit("toast", {"level": "error", "message": f"定时任务「{sch.name}」规则解析失败: {e}"})
            return

        if trigger is None:
            return

        self._scheduler.add_job(
            self._fire_schedule,
            trigger=trigger,
            id=sch.id,
            args=[sch.id],
            replace_existing=True,
            misfire_grace_time=60,
        )

    def _fire_schedule(self, schedule_id: str) -> None:
        sch = db.get_schedule(schedule_id)
        if not sch or not sch.enabled:
            return
        wf = db.get_workflow(sch.workflow_id)
        if not wf:
            return
        if sch.prevent_overlap and runner.is_workflow_running(wf.id):
            broadcaster.emit(
                "toast",
                {"level": "warn", "message": f"定时任务「{sch.name}」跳过：流程「{wf.name}」正在运行中"},
            )
            return
        db.mark_schedule_ran(sch.id)
        runner.start_workflow_async(wf, override_vars=sch.variables, trigger_type=f"schedule:{sch.name}")


schedule_manager = ScheduleManager()
