from __future__ import annotations
from datetime import datetime, timedelta, timezone
import threading
from typing import Any, Optional
from apscheduler.events import (
    EVENT_JOB_ERROR,
    EVENT_JOB_EXECUTED,
    EVENT_JOB_MAX_INSTANCES,
    EVENT_JOB_MISSED,
    JobExecutionEvent,
    JobSubmissionEvent,
)
from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.cron import CronTrigger
from apscheduler.triggers.date import DateTrigger
from apscheduler.triggers.interval import IntervalTrigger
from croniter import croniter

from app.core.runner import broadcaster, runner
from app.database import db
from app.models import Schedule
from app.storage.schedule_schema import (
    MISFIRE_GRACE_SECONDS,
    OCCURRENCE_RETENTION_DAYS,
    schedule_revision,
    scheduled_instant,
    workflow_revision,
)

_OCCURRENCE_CLEANUP_JOB = "_runfold_prune_schedule_occurrences"


def _schedule_tick(revision: str, version_id: str, version_number: int | None) -> tuple[str, str, int | None]:
    # APScheduler 3 only exposes the actual scheduled_run_time on its event.
    # Keep this callback side-effect free until that time is available.
    return revision, version_id, version_number


def cron_trigger(expr: str) -> CronTrigger:
    """Use standard Sunday=0/7 numbering, with optional leading seconds."""
    parts = expr.strip().split()
    if len(parts) not in (5, 6):
        raise ValueError("Expected five cron fields or six with seconds first")
    minute, hour, day, month, weekday = parts[-5:]
    days, nth = croniter.expand("0 0 * * " + weekday)
    if nth:
        raise ValueError("Unsupported weekday qualifier")
    labels = ("sun", "mon", "tue", "wed", "thu", "fri", "sat")
    dow = ",".join("*" if n == "*" else labels[n] for n in days[4])
    return CronTrigger(second=parts[0] if len(parts) == 6 else 0, minute=minute,
                       hour=hour, day=day, month=month, day_of_week=dow)


def preview_cron_times(cron_expr: str, count: int = 5) -> list[str]:
    trigger = cron_trigger(cron_expr)
    now = datetime.now(trigger.timezone)
    previous = None
    times = []
    for _ in range(count):
        previous = trigger.get_next_fire_time(previous, previous or now)
        if previous is None:
            break
        times.append(previous.strftime("%Y-%m-%d %H:%M:%S"))
    if not times:
        raise ValueError("No future occurrence")
    return times


def validate_schedule(sch):
    if sch.trigger_type == "cron":
        preview_cron_times(sch.cron_expr or "", 1)
    elif sch.trigger_type == "interval":
        if not sch.interval_seconds or sch.interval_seconds < 5:
            raise ValueError("Minimum interval is 5 seconds")
    else:
        dt = datetime.fromisoformat((sch.run_at or "").replace("Z", "+00:00"))
        if sch.enabled and dt <= datetime.now(dt.tzinfo):
            raise ValueError("Select a future time on the host PC")


class ScheduleManager:
    def __init__(self) -> None:
        self._scheduler = self._new_scheduler()
        self._started = False

    def _new_scheduler(self) -> BackgroundScheduler:
        scheduler = BackgroundScheduler()
        scheduler.add_listener(
            self._on_schedule_event,
            EVENT_JOB_EXECUTED | EVENT_JOB_MISSED | EVENT_JOB_MAX_INSTANCES | EVENT_JOB_ERROR,
        )
        return scheduler

    def start(self) -> None:
        if self._started:
            return
        self._scheduler.start()
        self._started = True
        self.reload_all()
        self._launch_retention_hygiene()

    def _launch_retention_hygiene(self) -> None:
        """Prune aged run logs & step metrics asynchronously so long-lived DBs stay compact."""
        def _worker() -> None:
            try:
                db.prune_old_runs(max_runs=500)
                db.prune_old_metrics(max_rows=20000)
                db.prune_old_schedule_occurrences()
            except Exception:
                pass

        t = threading.Thread(target=_worker, name="runfold-db-hygiene", daemon=True)
        t.start()

    def shutdown(self) -> None:
        if self._started:
            self._started = False
            try:
                self._scheduler.remove_listener(self._on_schedule_event)
                self._scheduler.shutdown(wait=False)
            except Exception:
                pass
            self._scheduler = self._new_scheduler()

    def reload_all(self) -> None:
        if not self._started:
            return
        self._scheduler.remove_all_jobs()
        self._scheduler.add_job(db.prune_old_schedule_occurrences, "interval", days=1, id=_OCCURRENCE_CLEANUP_JOB)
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
                trigger = cron_trigger(sch.cron_expr)
            elif sch.trigger_type == "interval" and sch.interval_seconds:
                seconds = max(5, int(sch.interval_seconds))
                anchor = datetime.fromisoformat(sch.updated_at).astimezone(timezone.utc)
                trigger = IntervalTrigger(
                    seconds=seconds, start_date=anchor + timedelta(seconds=seconds),
                    timezone=self._scheduler.timezone,
                )
            elif sch.trigger_type == "once" and sch.run_at:
                dt = datetime.fromisoformat(sch.run_at.replace("Z", "+00:00")).astimezone(timezone.utc)
                now = datetime.now(timezone.utc)
                if dt > now:
                    trigger = DateTrigger(run_date=dt.astimezone(self._scheduler.timezone))
                elif now - dt <= timedelta(days=OCCURRENCE_RETENTION_DAYS) and (
                    not sch.last_run_at or sch.last_run_at < dt.astimezone().strftime("%Y-%m-%d %H:%M:%S")
                ):
                    # Older installations may already have run this once without a ledger.
                    db.record_schedule_outcome(
                        sch.id, scheduled_instant(dt), "missed",
                        "启动时已错过单次计划，未自动补发",
                    )
        except Exception as e:
            broadcaster.emit("toast", {"level": "error", "message": f"定时任务「{sch.name}」规则解析失败: {e}"})
            return

        if trigger is None:
            return

        self._scheduler.add_job(
            _schedule_tick,
            trigger=trigger,
            id=sch.id,
            args=[schedule_revision(sch), sch.version_id, sch.version_number],
            replace_existing=True,
            coalesce=True,
            misfire_grace_time=MISFIRE_GRACE_SECONDS,
        )

    def _on_schedule_event(self, event: JobExecutionEvent | JobSubmissionEvent) -> None:
        if not self._started or event.job_id == _OCCURRENCE_CLEANUP_JOB:
            return
        if isinstance(event, JobSubmissionEvent):
            for tick in event.scheduled_run_times:
                db.record_schedule_outcome(event.job_id, scheduled_instant(tick), "skipped", "上次计划仍在派发")
            return
        instant = scheduled_instant(event.scheduled_run_time)
        if event.code == EVENT_JOB_MISSED:
            db.record_schedule_outcome(event.job_id, instant, "missed", "已超出计划触发时间窗口")
            return
        if event.code == EVENT_JOB_ERROR:
            db.record_schedule_outcome(event.job_id, instant, "failed", "计划触发失败")
            return
        self._fire_schedule(event.job_id, instant, *event.retval)

    def _fire_schedule(self, schedule_id: str, instant: str, revision: str,
                       version_id: str | None = None, version_number: int | None = None) -> None:
        def record(status, reason):
            db.record_schedule_outcome(schedule_id, instant, status, reason,
                                       expected_version_id=version_id, expected_version_number=version_number)

        try:
            sch = db.get_schedule(schedule_id)
            if not sch:
                return
            if not sch.enabled or schedule_revision(sch) != revision:
                record("skipped", "计划已停用或变更")
                return
            bundle = None
            if sch.version_id:
                try:
                    bundle = db.get_workflow_bundle(sch.workflow_id, sch.version_id)
                except ValueError:
                    record("failed", "计划绑定的工作流版本无法加载")
                    return
                wf = bundle[sch.workflow_id]
            else:
                wf = db.get_workflow(sch.workflow_id)
            if not wf:
                record("failed", "关联工作流不存在")
                return
            run_id = runner.start_workflow_async(
                wf, override_vars=sch.variables, trigger_type=f"schedule:{sch.name}",
                schedule_occurrence=(sch.id, instant, revision, workflow_revision(wf)),
                version_id=sch.version_id, frozen_workflows=bundle,
            )
            if not run_id:
                latest = db.list_schedule_occurrences(sch.id, 1)
                if latest and latest[0]["scheduled_for"] == instant and latest[0]["status"] == "skipped":
                    broadcaster.emit("toast", {"level": "warn", "message": f"定时任务「{sch.name}」跳过：{latest[0]['reason']}"})
        except Exception:
            # Never overwrite a committed admission or expose an exception payload.
            record("failed", "计划派发失败，请核对运行记录")
            broadcaster.emit("toast", {"level": "error", "message": "定时任务派发异常，请核对运行记录"})


schedule_manager = ScheduleManager()
