from concurrent.futures import ThreadPoolExecutor
from contextlib import closing, contextmanager
from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from fastapi import HTTPException

from app.api.pools import preview_import
from app.api.schedules import create_schedule, update_schedule
from app.core.approval_engine import ApprovalManager
from app.core.scheduler import cron_trigger
from app.database import Database
from app.models import ApprovalResolveRequest, ScheduleCreate, ScheduleUpdate, WorkflowCreate


class TemporaryDB(Database):
    @contextmanager
    def _connect(self):
        with closing(super()._connect()) as conn, conn:
            yield conn


class OperationsTests(TestCase):
    def test_weekdays(self):
        for expr, day in [('0 9 * * 1-5', 14), ('0 9 * * 0', 13), ('0 9 * * 7', 13), ('0 9 * * mon', 14)]:
            trigger = cron_trigger(expr)
            now = datetime(2026, 12, 12, tzinfo=trigger.timezone)
            self.assertEqual(trigger.get_next_fire_time(None, now).day, day)
        trigger = cron_trigger('*/5 * * * * *')
        now = datetime(2026, 12, 12, second=2, tzinfo=trigger.timezone)
        self.assertEqual(trigger.get_next_fire_time(None, now).second, 5)

    def test_csv(self):
        self.assertEqual(preview_import('\ufeffid,city\n001,"Paris, FR"\n002,"A\nB"', True),
                         [{'id': '001', 'city': 'Paris, FR'}, {'id': '002', 'city': 'A\nB'}])
        for text in ('a,a\nx,y', 'a,b\nx', 'a,\nx,y', 'a\n"x'):
            with self.assertRaises(HTTPException):
                preview_import(text, True)

    def test_schedule_validation(self):
        with TemporaryDirectory() as tmp, patch('app.database.DB_PATH', Path(tmp)/'test.db'):
            db = TemporaryDB()
            with patch('app.api.schedules.db', db):
                wf = db.create_workflow(WorkflowCreate(name='test'))
                s = create_schedule(ScheduleCreate(name='test', workflow_id=wf.id))
                for change in (dict(cron_expr='wrong'), dict(trigger_type='interval', interval_seconds=1),
                               dict(trigger_type='once', run_at='2001-01-01T01:00')):
                    with self.assertRaises(HTTPException):
                        update_schedule(s.id, ScheduleUpdate(**change))
                self.assertEqual(db.get_schedule(s.id).trigger_type, 'cron')
                self.assertFalse(update_schedule(s.id, ScheduleUpdate(enabled=False)).enabled)

    def test_simultaneous_approval(self):
        with TemporaryDirectory() as tmp, patch('app.database.DB_PATH', Path(tmp)/'test.db'):
            db = TemporaryDB()
            manager = ApprovalManager()
            key = db.create_approval('test', 'wf', 'test', 'test')['id']
            with patch('app.core.approval_engine.db', db), ThreadPoolExecutor(2) as executor:
                def answer(ok):
                    return manager.resolve_approval(key, ApprovalResolveRequest(approved=ok))['status']
                self.assertEqual(set(executor.map(answer, [True, False])), {db.get_approval(key)['status']})
