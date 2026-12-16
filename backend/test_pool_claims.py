"""Exercise row ownership with real, independently connected SQLite repositories."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Barrier
import unittest
from unittest.mock import patch

from app import database
from app.models import (
    DataFieldCreate,
    DataPoolCreate,
    DataPoolUpdate,
    DataViewCreate,
    ViewFilterRule,
    ViewSortRule,
)
from app.storage.pool_claims import ClaimConflict


class PoolClaimTests(unittest.TestCase):
    def setUp(self):
        tmp = Path(self.enterContext(TemporaryDirectory()))
        self.enterContext(patch.object(database, "DB_PATH", tmp / "claims.db"))
        self.enterContext(patch.object(database, "SECRET_KEY_PATH", tmp / "key"))
        self.db = self.open_db()
        table = self.db.create_pool(DataPoolCreate(
            name="jobs", initial_items=[{"name": "first"}, {"name": "second"}],
        ))
        self.pid = table["id"]
        self.first, self.second = [r["id"] for r in table["items"]]

    def open_db(self):
        db = database.Database()
        self.addCleanup(db.close_pooled_connections)
        return db

    def row(self, row_id):
        return next(r for r in self.db.get_pool(self.pid)["items"] if r["id"] == row_id)

    def test_worker_can_update_cells_and_confirm_once(self):
        item = self.db.claim_pool_item("jobs", "run", step_id="loop")
        token = item["claim_token"]
        self.assertEqual((item["id"], item["remaining"]), (self.first, 1))
        self.assertIsNone(self.db.pop_pool_item(self.pid, row_id=self.first))
        self.assertIsNone(self.db.claim_pool_item("jobs", "other", row_id=self.first))
        self.assertEqual(self.db.pop_pool_item(self.pid)["id"], self.second)
        self.assertIsNone(self.db.pop_pool_item(self.pid))
        with self.assertRaises(ClaimConflict):
            self.db.finish_pool_claim(token, "consumed")
        self.db.start_pool_claim(token)
        with self.assertRaises(ClaimConflict):
            self.db.start_pool_claim(token)
        with self.assertRaises(ClaimConflict):
            self.db.finish_pool_claim(token, "available")
        with self.assertRaises(ClaimConflict):
            self.db.patch_pool_row(self.pid, self.first, status="consumed", claim_token=token)
        with self.assertRaises(ClaimConflict):
            self.db.patch_pool_row(self.pid, self.first, cells={"name": "bad"}, claim_token="stale")
        self.db.patch_pool_row("jobs", self.first, cells={"result": 3}, claim_token=token)
        self.db.finish_pool_claim(token, "consumed")
        row = self.row(self.first)
        self.assertEqual(row["value"]["result"], 3)
        self.assertEqual((row["status"], row["consumed_by_run_id"]), ("consumed", "run"))
        self.assertTrue(row["consumed_at"])
        self.assertNotIn("review_id", row)
        with self.assertRaises(ClaimConflict):
            self.db.finish_pool_claim(token, "review")
        with self.assertRaises(ClaimConflict):
            self.db.patch_pool_row("jobs", self.first, cells={"result": 4}, claim_token=token)
        self.assertIsNone(self.db.claim_pool_item("jobs", "other", row_id=self.first))

    def test_restart_recovers_only_unfinished_claims_and_respects_run_scope(self):
        idle = self.db.claim_pool_item("jobs", "idle")["claim_token"]
        running = self.db.claim_pool_item("jobs", "started", step_id="s")["claim_token"]
        self.db.start_pool_claim(running)
        self.db.close_pooled_connections()
        self.db = self.open_db()
        self.assertEqual(self.db.recover_pool_claims(run_id="idle"), {"released": 1, "review": 0})
        self.assertEqual(self.row(self.first)["status"], "available")
        self.assertEqual(self.row(self.second)["status"], "claimed")
        self.assertEqual(self.db.recover_pool_claims(), {"released": 0, "review": 1})
        self.assertEqual(self.db.recover_pool_claims(), {"released": 0, "review": 0})
        review = self.row(self.second)
        self.assertEqual(review["status"], "review")
        self.assertIsNone(review["consumed_at"])
        self.assertEqual(review["claim_step_id"], "s")
        for token in (idle, running):
            with self.assertRaises(ClaimConflict):
                self.db.finish_pool_claim(token, "consumed")
        row = self.db.resolve_pool_claim("jobs", self.second, review["review_id"], "complete")
        self.assertEqual((row["status"], row["consumed_by_run_id"]), ("consumed", "started"))
        with self.assertRaises(ClaimConflict):
            self.db.resolve_pool_claim("jobs", self.second, review["review_id"], "release")

    def test_stale_worker_and_reviewer_cannot_act_on_a_later_attempt(self):
        first = self.db.claim_pool_item("jobs", "run")["claim_token"]
        self.db.finish_pool_claim(first, "available")
        token = self.db.claim_pool_item("jobs", "run")["claim_token"]
        with self.assertRaises(ClaimConflict):
            self.db.start_pool_claim(first)
        self.db.start_pool_claim(token)
        self.db.finish_pool_claim(token, "review")
        review_id = self.row(self.first)["review_id"]
        self.assertNotEqual(review_id, token)
        with self.assertRaises(ClaimConflict):
            self.db.resolve_pool_claim(self.pid, self.second, review_id, "release")
        with self.assertRaises(ValueError):
            self.db.resolve_pool_claim(self.pid, self.first, review_id, "retry")
        self.db.resolve_pool_claim(self.pid, self.first, review_id, "release")
        new_token = self.db.claim_pool_item("jobs", "run")["claim_token"]
        self.db.start_pool_claim(new_token)
        with self.assertRaises(ClaimConflict):
            self.db.finish_pool_claim(token, "consumed")
        self.db.finish_pool_claim(new_token, "review")
        with self.assertRaises(ClaimConflict):
            self.db.resolve_pool_claim(self.pid, self.first, review_id, "complete")
        self.assertNotEqual(self.row(self.first)["review_id"], review_id)

    def test_counts_and_pages_expose_origin_without_worker_credentials(self):
        one = self.db.claim_pool_item("jobs", "r", step_id="s")["claim_token"]
        two = self.db.claim_pool_item("jobs", "t", step_id="w")["claim_token"]
        self.db.start_pool_claim(two)
        self.db.finish_pool_claim(two, "review")
        summary = next(p for p in self.db.list_pools() if p["id"] == self.pid)
        for pool in (summary, self.db.get_pool(self.pid, include_items=False)):
            self.assertEqual([pool[k + "_count"] for k in ("total", "available", "consumed", "claimed", "review")],
                             [2, 0, 0, 1, 1])
        for args in ({}, {"page": 1}, {"mobile_page": 1}):
            page = self.db.get_pool(self.pid, **args)
            for private in (one, two, "claim_token"):
                self.assertNotIn(private, str(page))
            by_status = {item["status"]: item for item in page["items"]}
            claimed, review = by_status["claimed"], by_status["review"]
            self.assertNotIn("review_id", claimed)
            self.assertEqual((claimed["claim_run_id"], claimed["claim_step_id"]), ("r", "s"))
            self.assertEqual((review["claim_run_id"], review["claim_step_id"]), ("t", "w"))
            self.assertTrue(review["review_id"])
        page = self.db.get_pool(self.pid, page=1, status="review")
        self.assertEqual(page["matches"], 1)
        self.assertEqual(page["items"][0]["id"], self.second)
        self.assertEqual([r["id"] for r in self.db.find_pool_rows("jobs", status="claimed")], [self.first])
        with self.db._tx() as conn:
            ledger = [dict(r) for r in conn.execute("SELECT * FROM data_pool_claims")]
        self.assertTrue(all("value_json" not in claim and "raw_text" not in claim for claim in ledger))
        self.assertNotIn(two, str(ledger))

    def test_mobile_prioritizes_review_and_desktop_searches_claim_run_ids(self):
        self.db.push_pool_items("jobs", [{"name": f"job-{index}"} for index in range(50)])
        one = self.db.claim_pool_item("jobs", "Dispatch-A")["claim_token"]
        two = self.db.claim_pool_item("jobs", "Dispatch-B")["claim_token"]
        self.db.start_pool_claim(two)
        self.db.finish_pool_claim(two, "review")
        mobile = self.db.get_pool(self.pid, mobile_page=1)
        self.assertEqual((mobile["pages"], len(mobile["items"])), (2, 40))
        self.assertEqual(mobile["items"][0]["id"], self.second)
        self.assertTrue(mobile["items"][0]["review_id"])
        for suffix, row_id in (("a", self.first), ("b", self.second)):
            page = self.db.get_pool(self.pid, page=1, query=f"dispatch-{suffix}")
            self.assertEqual(page["matches"], 1)
            self.assertEqual(page["items"][0]["id"], row_id)
        view = self.db.create_pool_view(self.pid, DataViewCreate(
            name="ordered", sorts=[ViewSortRule(field="name", direction="desc")],
        ))
        filtered = self.db.get_pool(self.pid, page=1, query="dispatch", status="review", view_id=view["id"])
        self.assertEqual(filtered["matches"], 1)
        self.assertEqual(filtered["items"][0]["review_id"], mobile["items"][0]["review_id"])
        self.assertEqual(self.db.get_pool(self.pid, page=1, query=one)["matches"], 0)

    def test_protected_records_survive_destructive_operations(self):
        token = self.db.claim_pool_item("jobs", "run")["claim_token"]
        self.db.start_pool_claim(token)
        for status in ("claimed", "review"):
            if status == "review":
                self.db.finish_pool_claim(token, "review")
            for fn, args, kwargs in (
                (self.db.delete_pool_item, (self.first,), {}),
                (self.db.delete_pool_items, (self.pid, [self.first, self.second]), {}),
                (self.db.delete_pool, ("jobs",), {}),
                (self.db.update_pool, (self.pid, DataPoolUpdate(mode="cycle")), {}),
                (self.db.edit_pool_item, (self.pid, self.first, self.row(self.first)["raw_text"], "bad"), {}),
                (self.db.patch_pool_row, (self.pid, self.first), {"cells": {"name": "bad"}}),
                (self.db.patch_pool_row, (self.pid, self.first), {"status": "available"}),
                (self.db.reset_pool_items, (self.pid,), {}),
            ):
                with self.subTest(status=status, method=fn.__name__), self.assertRaises(ClaimConflict):
                    fn(*args, **kwargs)
            self.assertIsNone(self.db.pop_pool_item(self.pid, row_id=self.first))
            self.assertEqual(self.row(self.first)["status"], status)
            self.assertEqual(self.row(self.second)["status"], "available")
        self.db.pop_pool_item("jobs")
        pool = self.db.clear_consumed_items(self.pid)
        self.assertEqual([(r["id"], r["status"]) for r in pool["items"]], [(self.first, "review")])

    def test_reverse_link_change_rolls_back_for_protected_target(self):
        src = self.db.create_pool(DataPoolCreate(
            name="links",
            fields=[DataFieldCreate(name="target", field_type="link", config={"target_pool_id": self.pid})],
        ))
        link = self.db.create_pool_row(src["id"], {"target": [self.first]})
        token = self.db.claim_pool_item("jobs", "run")["claim_token"]
        self.db.start_pool_claim(token)
        with self.assertRaises(ClaimConflict):
            self.db.patch_pool_row(src["id"], link["id"], cells={"target": []})
        self.db.finish_pool_claim(token, "review")
        with self.assertRaises(ClaimConflict):
            self.db.create_pool_row(src["id"], {"target": [self.first]})
        pool = self.db.get_pool(src["id"])
        self.assertEqual(pool["total_count"], 1)
        self.assertEqual(pool["items"][0]["value"]["target"], [self.first])

    def test_legacy_modes_and_reliable_view_selection(self):
        for mode in ("cycle", "random"):
            other = self.db.create_pool(DataPoolCreate(name=mode, mode=mode, initial_items=[1]))
            with self.assertRaises(ValueError):
                self.db.claim_pool_item(other["id"], "r")
            self.assertEqual([self.db.pop_pool_item(mode)["value"] for _ in range(2)], [1, 1])
        self.db.push_pool_items(self.pid, [{"name": "third"}])
        view = self.db.create_pool_view(self.pid, DataViewCreate(
            name="z", filters=[ViewFilterRule(field="name", op="contains", value="i")],
            sorts=[ViewSortRule(field="name", direction="desc")],
        ))
        with self.assertRaises(ValueError):
            self.db.claim_pool_item("jobs", "r", view_id="missing")
        self.assertIsNone(self.db.claim_pool_item("jobs", "r", view_id="z", row_id=self.second))
        claimed = self.db.claim_pool_item("jobs", "r", view_id=view["id"])
        self.assertEqual(claimed["value"]["name"], "third")
        self.assertEqual(self.db.pop_pool_item("jobs", view_id="z")["id"], self.first)
        self.assertIsNone(self.db.claim_pool_item("jobs", "r", view_id="z"))

    def test_competing_connections_cannot_duplicate_delivery(self):
        clients = [self.db, self.open_db(), self.open_db(), self.open_db()]
        barrier = Barrier(len(clients))

        def take(index):
            client = clients[index]
            barrier.wait(timeout=10)
            action = client.pop_pool_item if index == 0 else client.claim_pool_item
            item = action("jobs", str(index))
            return item and item["id"]

        with ThreadPoolExecutor(max_workers=len(clients)) as executor:
            ids = [result for result in executor.map(take, range(len(clients))) if result]
        self.assertCountEqual(ids, [self.first, self.second])

    def test_simultaneous_reviewers_can_resolve_only_once(self):
        token = self.db.claim_pool_item("jobs", "run")["claim_token"]
        self.db.start_pool_claim(token)
        self.db.finish_pool_claim(token, "review")
        review_id = self.row(self.first)["review_id"]
        clients = [self.db, self.open_db()]
        barrier = Barrier(2)

        def resolve(index):
            barrier.wait(timeout=10)
            try:
                return clients[index].resolve_pool_claim(
                    self.pid, self.first, review_id, ("complete", "release")[index]
                )["status"]
            except ClaimConflict:
                return "conflict"

        with ThreadPoolExecutor(max_workers=2) as executor:
            results = list(executor.map(resolve, range(2)))
        self.assertCountEqual(results, ["conflict", self.row(self.first)["status"]])

    def test_failure_between_row_and_ledger_writes_rolls_back_both(self):
        with patch("app.storage.pool_claims.secrets.token_urlsafe", side_effect=RuntimeError("injected")):
            with self.assertRaises(RuntimeError):
                self.db.claim_pool_item("jobs", "r")
        self.assertEqual(self.row(self.first)["status"], "available")
        token = self.db.claim_pool_item("jobs", "r")["claim_token"]
        self.db.start_pool_claim(token)
        with patch("app.storage.pool_claims.secrets.token_urlsafe", side_effect=RuntimeError("injected")):
            with self.assertRaises(RuntimeError):
                self.db.finish_pool_claim(token, "review")
        self.assertEqual(self.row(self.first)["status"], "claimed")
        self.assertEqual(self.db.recover_pool_claims(), {"released": 0, "review": 1})
        self.assertTrue(self.row(self.first)["review_id"])
