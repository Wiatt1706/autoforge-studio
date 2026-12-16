"""Run-level reliable consumption counts, independent of editable pool contents."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from threading import Barrier
from unittest import TestCase
from unittest.mock import patch

from app import database
from app.models import DataPoolCreate
from app.storage.pool_claims import ClaimConflict, init_claim_schema


class RowOutcomeTests(TestCase):
    def setUp(self):
        root = Path(self.enterContext(TemporaryDirectory()))
        self.enterContext(patch.object(database, "DB_PATH", root / "outcomes.db"))
        self.enterContext(patch.object(database, "SECRET_KEY_PATH", root / "key"))
        self.db = self.open_db()
        self.run_id = self.db.create_run("workflow", "test", "manual", 1, {})
        self.pool = self.db.create_pool(DataPoolCreate(
            name="jobs", initial_items=[{"private": index} for index in range(5)],
        ))["id"]

    def open_db(self):
        db = database.Database()
        self.addCleanup(db.close_pooled_connections)
        return db

    def counts(self, run_id=None):
        with self.db._tx() as conn:
            row = conn.execute(
                "SELECT auto_confirmed, pending, manual_confirmed, reopened FROM run_row_outcomes WHERE run_id = ?",
                (run_id or self.run_id,),
            ).fetchone()
        return tuple(row) if row else None

    def take(self, *, started=True, run_id=None):
        token = self.db.claim_pool_item(self.pool, run_id or self.run_id)["claim_token"]
        if started:
            self.db.start_pool_claim(token)
        return token

    def reviews(self):
        return [(self.pool, row["id"], row["review_id"])
                for row in self.db.get_pool(self.pool)["items"] if row["status"] == "review"]

    def test_only_started_claims_count_and_decisions_replace_pending(self):
        self.db.pop_pool_item(self.pool, run_id=self.run_id)
        self.db.finish_pool_claim(self.take(started=False), "available")
        self.assertIsNone(self.counts())
        for outcome in ("consumed", "review", "consumed", "review"):
            self.db.finish_pool_claim(self.take(), outcome)
        self.assertEqual(self.counts(), (2, 2, 0, 0))
        first, second = self.reviews()
        self.db.resolve_pool_claim(*first, "complete")
        self.assertEqual(self.counts(), (2, 1, 1, 0))
        self.db.resolve_pool_claim(*second, "release")
        with self.assertRaises(ClaimConflict):
            self.db.resolve_pool_claim(*second, "complete")
        self.assertEqual(self.counts(), (2, 0, 1, 1))

        # A new attempt on the reopened row belongs to its own run.
        other = self.db.create_run("workflow", "test", "manual", 1, {})
        self.db.finish_pool_claim(self.take(run_id=other), "consumed")
        self.db.clear_consumed_items(self.pool)
        self.assertEqual(self.counts(other), (1, 0, 0, 0))
        self.assertEqual(self.counts(), (2, 0, 1, 1))

    def test_migration_and_restart_count_pending_once_without_guessing_old_results(self):
        self.db.finish_pool_claim(self.take(), "review")
        self.db.finish_pool_claim(self.take(), "consumed")
        self.db.finish_pool_claim(self.take(run_id="pruned"), "review")
        self.take()
        self.take(started=False)
        with self.db._tx() as conn:
            # Simulate an older database with live reviews but no counters.
            conn.execute("DROP TABLE run_row_outcomes")
            init_claim_schema(conn)
            init_claim_schema(conn)
        self.assertEqual(self.counts(), (0, 1, 0, 0))
        self.assertIsNone(self.counts("pruned"))
        self.db.close_pooled_connections()
        self.db = self.open_db()
        self.assertEqual(self.db.recover_pool_claims(), {"review": 1, "released": 1})
        self.assertEqual(self.db.recover_pool_claims(), {"review": 0, "released": 0})
        self.assertEqual(self.counts(), (0, 2, 0, 0))
        for review in self.reviews():
            self.db.resolve_pool_claim(*review, "complete")
        self.assertEqual(self.counts(), (0, 0, 2, 0))
        self.assertIsNone(self.counts("pruned"))

    def test_pruning_run_drops_metrics_and_does_not_block_review(self):
        self.db.finish_pool_claim(self.take(), "review")
        self.db.update_run(self.run_id, status="failed")
        self.db.delete_run(self.run_id)
        self.assertIsNone(self.counts())
        review, = self.reviews()
        self.db.resolve_pool_claim(*review, "release")
        self.assertIsNone(self.counts())
        self.assertFalse(self.reviews())

    def test_counter_and_claim_roll_back_together(self):
        token = self.take()
        with self.db._tx() as conn:
            conn.execute("""
                CREATE TEMP TRIGGER abort_settle BEFORE UPDATE ON data_pools
                BEGIN SELECT RAISE(ABORT, 'force rollback'); END
            """)
        with self.assertRaises(sqlite3.IntegrityError):
            self.db.finish_pool_claim(token, "review")
        self.assertIsNone(self.counts())
        self.assertFalse(self.reviews())
        with self.db._tx() as conn:
            conn.execute("DROP TRIGGER abort_settle")
        self.db.finish_pool_claim(token, "consumed")
        self.assertEqual(self.counts(), (1, 0, 0, 0))

    def test_two_reviewers_cannot_count_the_same_decision_twice(self):
        self.db.finish_pool_claim(self.take(), "review")
        review, = self.reviews()
        start = Barrier(2)

        def decide(db, decision):
            start.wait(timeout=5)
            try:
                db.resolve_pool_claim(*review, decision)
                return True
            except ClaimConflict:
                return False

        with ThreadPoolExecutor(max_workers=2) as workers:
            decisions = list(workers.map(decide, [self.db, self.open_db()], ["complete", "release"]))
        self.assertEqual(sum(decisions), 1)
        self.assertEqual(self.counts(), (0, 0, int(decisions[0]), int(decisions[1])))
