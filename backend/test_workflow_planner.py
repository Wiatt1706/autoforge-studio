"""Run from backend with python -m unittest test_workflow_planner."""
import re
import unittest
from unittest.mock import Mock

from app.core.code_sync import python_to_steps, steps_to_python
from app.core.workflow_planner import compile_plan, plan_workflow


class PlannerTests(unittest.TestCase):
    def test_local_generation_and_edit(self):
        ask = Mock()
        first = plan_workflow("等待 2 秒，然后输出日志：完成", [], ask)
        second = plan_workflow("把等待改成 3 秒", first["draft"], ask)
        third = plan_workflow("追加等待500毫秒", second["draft"], ask)
        self.assertEqual(third["draft"], [["wait", 3000], ["log", "完成"], ["wait", 500]])
        self.assertEqual(first["steps"][0].params, {"ms": 2000, "smart_wait": False})
        ask.assert_not_called()

    def test_model_round_trip(self):
        rows = [["read", "h1", "title"], ["if", "title", "contains", "示例",
                [["repeat", 2, [["log", "{{title}}"]]]], [["wait", 200]]], ["log", "完成"]]
        ask = Mock(return_value={"name": "检查网页", "steps": rows})
        result = plan_workflow("按网页标题判断", [], ask)
        ask.assert_called_once()
        steps = result["steps"]
        code = steps_to_python(steps)
        self.assertEqual(re.findall(r"# \[(\d+)\]", code), list("123456"))
        ok, parsed, err, _ = python_to_steps(code, steps)
        self.assertTrue(ok, err)
        self.assertEqual([s.id for s in parsed], [s.id for s in steps])
        self.assertEqual(parsed[1].children[0].children[0].type, "log_message")
        self.assertEqual(parsed[1].else_children[0].params["ms"], 200)

    def test_clarification(self):
        ask = Mock(return_value={"question": "要打开哪个网页？"})
        self.assertEqual(plan_workflow("打开网页", [], ask), ask.return_value)
        ask.assert_called_once()

    def test_invalid_plans(self):
        for rows in ([], [["python_script", "pass"]], [["open", "file:///local"]],
                     [["wait", True]], [["wait", 60001]], [["click", ""]],
                     [["log", "{{secret.private}}"]], [["log", "{{env.PATH}}"]],
                     [["set", "x", "value", True]], [["repeat", 2, []]],
                     [["repeat", 20, [["repeat", 20, [["log", "a"]]]]]],
                     [["if", "x", "equals", "a", [["log", "a"]], "invalid"]],
                     [["log", "ok"]] * 41):
            with self.subTest(rows=rows), self.assertRaises(ValueError):
                compile_plan(rows)

    def test_depth(self):
        rows = [["log", "ok"]]
        for _ in range(5):
            rows = [["repeat", 1, rows]]
        with self.assertRaises(ValueError):
            compile_plan(rows)

    def test_disabled_container_keeps_indices(self):
        steps = compile_plan([["repeat", 2, [["wait", 250]]], ["log", "end"]])
        steps[0].enabled = False
        self.assertIn("# [3]", steps_to_python(steps))
