"""Run real workflow steps against an isolated SQLite pool, without desktop input."""
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

from app import database
from app.core.code_sync import python_to_steps, steps_to_python
from app.core.runner import WorkflowRunner
from app.core.script_sdk import ExecutionContext
from app.models import DataPoolCreate, WorkflowSettings, WorkflowStep


def take(name="orders", var="first", fresh=False):
    return WorkflowStep(type="pool_pop", params={"pool_name": name, "save_to": var, "fresh": fresh})


def record(message):
    return WorkflowStep(type="log_message", params={"message": "TEST " + message})


def loop(*children, mode="data_pool", **params):
    return WorkflowStep(type="loop", params={"loop_mode": mode, "pool_name": "orders",
                        "on_item_error": "fail", **params}, children=list(children))


class PoolIterationTests(unittest.TestCase):
    def setUp(self):
        tmp = Path(self.enterContext(TemporaryDirectory()))
        self.enterContext(patch.object(database, "DB_PATH", tmp / "pool.db"))
        self.enterContext(patch.object(database, "SECRET_KEY_PATH", tmp / "key"))
        connect = database.Database._connect
        def tracked_connect(db):
            conn = connect(db)
            self.addCleanup(conn.close)
            return conn
        self.enterContext(patch.object(database.Database, "_connect", tracked_connect))
        self.db = database.Database()
        for module in ("runner", "script_sdk"):
            self.enterContext(patch("app.core." + module + ".db", self.db))
        self.pid = self.db.create_pool(DataPoolCreate(name="orders", initial_items=[
            {"id": i, "name": "row" + str(i)} for i in range(1, 6)]))["id"]
        self.ctx = ExecutionContext("run", {}, {}, Mock(), Mock(), Mock(), Mock(), Mock(), Mock(), Mock())
        self.ctx.sleep = Mock()

    def execute(self, *steps):
        results = []
        def log(message, *_):
            if message.startswith("TEST "):
                results.append(message[5:])
        WorkflowRunner()._run_steps_list(list(steps), self.ctx, WorkflowSettings(default_delay_ms=0), None, log)
        return results

    def test_data_pool_parent_and_nested_children_share_row_by_id_or_name(self):
        nested = loop(take(self.pid), take(var="other"),
                      record("{{order.id}}/{{first.name}}/{{other.id}}"), mode="times", times=2)
        self.assertEqual(self.execute(loop(nested, item_var="order", max_items=2)),
                         ["1/row1/1", "1/row1/1", "2/row2/2", "2/row2/2"])
        self.assertEqual(self.ctx.pool.remaining("orders"), 3)
        self.assertEqual(self.ctx.pool.pop("orders")["id"], 3)

    def test_element_list_consumes_only_one_per_element(self):
        self.ctx.web.query_list_items.return_value = [
            {"index": i, "text": str(i), "fingerprint": str(i)} for i in range(2)]
        cards = WorkflowStep(type="loop_list", params={"selector": ".row", "auto_scroll": False,
            "on_item_error": "fail", "max_items": 2}, children=[
                take(), take(var="second"), record("{{first.id}}/{{second.id}}")])
        self.assertEqual(self.execute(cards), ["1/1", "2/2"])
        self.assertEqual(self.ctx.pool.remaining("orders"), 3)

    def test_last_available_row_can_be_reused_through_a_condition(self):
        self.db.create_pool(DataPoolCreate(name="last", initial_items=["only"]))
        branch = WorkflowStep(type="condition_if", params={"cond_type": "var_check",
            "var_name": "row", "op": "equals", "target": "only"},
            children=[take("last"), record("{{first}}")])
        self.assertEqual(self.execute(loop(branch, pool_name="last")), ["only"])
        self.assertEqual(self.ctx.pool.remaining("last"), 0)

    def test_explicit_extra_does_not_replace_parent_and_roundtrips(self):
        step = take(var="second", fresh=True)
        ok, parsed, err, _ = python_to_steps(steps_to_python([step]), [])
        self.assertTrue(ok, err)
        self.assertTrue(parsed[0].params["fresh"])
        self.assertEqual(self.execute(loop(step, take(), record("{{row.id}}/{{second.id}}/{{first.id}}"),
                                           max_items=1)), ["1/2/1"])
        self.assertEqual(self.ctx.pool.remaining("orders"), 3)

    def test_script_iteration_and_cleanup_on_exception(self):
        with self.assertRaises(RuntimeError):
            for row in self.ctx.iter_pool("orders"):
                self.assertEqual(self.ctx.pool.pop("orders"), row)
                raise RuntimeError()
        self.assertEqual(self.ctx.pool.pop("orders")["id"], 2)
        self.assertEqual(self.ctx.pool.pop("orders")["id"], 3)

    def test_distinct_pool_and_cycle_are_independent(self):
        self.db.create_pool(DataPoolCreate(name="other", initial_items=["a","b"]))
        self.db.create_pool(DataPoolCreate(name="cycle", mode="cycle", initial_items=["x","y"]))
        result = self.execute(loop(take("other"), take("other", "second"), take("cycle", "a"),
                              take("cycle", "b"), record("{{row.id}}{{first}}{{second}}{{a}}{{b}}"), max_items=2))
        self.assertEqual(result, ["1aaxy", "2bbxy"])
        self.assertEqual(self.ctx.pool.remaining("orders"), 3)
        self.assertEqual(self.ctx.pool.remaining("other"), 0)
