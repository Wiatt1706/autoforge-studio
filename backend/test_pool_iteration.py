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
        for module in ("runner", "step_executor", "script_sdk"):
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

    @patch("app.core.step_executor.is_remote_desktop_foreground", return_value=False)
    @patch("app.core.step_executor.get_cursor_pos", return_value=(0, 0))
    @patch("app.core.step_executor.activate_window")
    @patch("os.startfile", create=True)
    def test_vm_blueprint_waits_selects_and_only_inserts_positive_results(self, start, activate, *_):
        from app.api import blueprints

        with patch.object(blueprints, "db", self.db):
            installed = blueprints.install_blueprint("bp_vm_list_collection")
        self.assertTrue(installed["pool_created"])
        self.ctx.vars.update(installed["workflow"]["variables"])
        steps = [WorkflowStep(**s) for s in installed["workflow"]["steps"]]
        ok, restored, err, _ = python_to_steps(steps_to_python(steps), [])
        self.assertTrue(ok, err)
        self.assertEqual(restored[2].children[1].params, steps[2].children[1].params)
        self.assertEqual(restored[2].children[0].type, "random_choice")
        self.assertEqual(restored[2].children[0].children[0].params["window_title"], "{{vm_window}}")
        folder = Path(self.enterContext(TemporaryDirectory()))
        file = folder / "模拟管理器.exe"
        file.touch()
        steps[0].params.update(directory=str(folder), pattern=file.name)
        steps[2].params.update(max_items=2)
        activate.return_value = {"title": "管理应用窗口", "rect": dict(left=0, top=0, width=900, height=700)}
        vm = dict(activate.return_value, title="虚拟机窗口", foreground=True)
        self.enterContext(patch("app.core.step_executor.find_window", return_value=vm))
        row = dict(cx=150, cy=175, rect={}, text="甲", fingerprint="甲")
        self.ctx.uia.find_list_items.return_value = [row, dict(row, cy=300, text="乙", fingerprint="乙")]
        self.ctx.vision.scan_ocr.side_effect = [
            [{"text": "正在启动"}], [{"text": "选择入口"}], [{"text": "未处理完成"}], [{"text": "处理完成"}],
            [{"text": "选择入口"}], [{"text": "处理完成"}],
        ]
        positive = '状态：合格\n内容为"有效"'
        self.ctx.vision.read_text.side_effect = [positive, "状态：不合格"]
        self.execute(*steps)
        self.assertEqual(self.ctx.vision.scan_ocr.call_count, 6)
        start.assert_called_once_with(str(file))
        clicks = [c.kwargs["query"] for c in self.ctx.vision.click_text.call_args_list]
        self.assertEqual(set(clicks[::2]), {"入口一", "入口二"})
        self.assertEqual(clicks[1::2], ["返回列表"] * 2)
        records = self.db.get_pool("虚拟机采集结果")["items"]
        self.assertEqual([r["value"] for r in records], [{"来源": "甲", "入口": clicks[0], "结果": positive}])

    def test_choice_group_runs_in_order_skips_disabled_and_roundtrips(self):
        off = record("disabled")
        off.enabled = False
        group = WorkflowStep(type="step_group", name="分支甲", children=[record("a1"), record("a2")])
        choice = WorkflowStep(type="random_choice", name="入口", children=[group, off, record("b")])
        ok, parsed, err, _ = python_to_steps(steps_to_python([choice]), [choice])
        self.assertTrue(ok, err)
        self.assertEqual([s.enabled for s in parsed[0].children], [True, False, True])
        self.assertEqual(parsed[0].children[0].type, "step_group")
        with patch("app.core.script_sdk.random.choice", side_effect=lambda seq: seq[0]):
            self.assertEqual(self.execute(loop(parsed[0], mode="times", times=3)), ["a1", "a2", "b", "a1", "a2"])
        self.assertEqual(self.ctx.vars["entry"], {"index": 1, "name": "分支甲"})
        with self.assertRaisesRegex(ValueError, "已启用"):
            self.ctx.choose_entry([None], "empty")

    @patch("os.startfile", create=True)
    def test_find_file_rejects_ambiguous_open_and_can_list_or_pick_newest(self, start):
        import os

        root = Path(self.enterContext(TemporaryDirectory()))
        (root / "子目录").mkdir()
        a, b = root / "报表1.txt", root / "子目录" / "报表2.txt"
        a.touch()
        b.touch()
        os.utime(a, (1000, 1000))
        args = (str(root), "报表*.txt")
        with self.assertRaisesRegex(ValueError, "多个"):
            self.ctx.find_file(*args, open_result=True)
        with self.assertRaises(ValueError):
            self.ctx.find_file(*args, mode="all", open_result=True)
        start.assert_not_called()
        self.assertEqual(self.ctx.find_file(*args, recursive=False), str(a))
        self.assertEqual(set(self.ctx.find_file(*args, mode="all")), {str(a), str(b)})
        self.assertEqual(self.ctx.find_file(*args, mode="newest", open_result=True), str(b))
        start.assert_called_once_with(str(b))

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
