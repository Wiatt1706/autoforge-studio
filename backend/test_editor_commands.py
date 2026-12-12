import json
import unittest
from unittest.mock import Mock

from app.core.editor_commands import EditorContext, plan_edits


class EditorCommandTests(unittest.TestCase):
    def setUp(self):
        self.ctx = EditorContext(types=["loop", "wait", "text_input", "log_message"], selected=2)
        self.ask = Mock()

    def test_local_conversation(self):
        for prompt, expected in [
            ("请帮我把第 2 行的等待改为 3 秒", ["wait", 2, 3000]),
            ("把它改成1.001秒", ["wait", 2, 1001]),
            ("下一步设置断点", ["break", 3]),
            ("取消第3行的断点", ["unbreak", 3]),
            ("当前步骤后插入等待2秒", ["insertWait", 2, 2000]),
            ("选中最后一步", ["select", 4]),
            ("重命名第2步为提交", ["rename", 2, "提交"]),
            ("折叠第1步", ["collapse", 1]),
            ("把第4行移到第2行之前", ["before", 4, 2]),
            ("列出所有断点", ["listBreaks"]),
            ("撤销", ["undo"]),
        ]:
            with self.subTest(prompt=prompt):
                result = plan_edits(prompt, self.ctx, self.ask)
                self.assertEqual(result["commands"], [expected])
        self.ask.assert_not_called()

    def test_batch(self):
        result = plan_edits("禁用第2到3行；第1行循环改为3次，然后给第4行加断点", self.ctx, self.ask)
        self.assertEqual(result["commands"], [["disable", 2], ["disable", 3], ["times", 1, 3], ["break", 4]])
        self.ask.assert_not_called()

    def test_invalid_commands(self):
        for text in ("禁用第0行", "第2行等待改成61秒", "第1行重试21次", "撤销；重做", "删除第1到41行", "运行流程"):
            with self.subTest(prompt=text), self.assertRaises(ValueError):
                plan_edits(text, self.ctx, self.ask)
        self.ask.assert_not_called()

    def test_model_restricted_to_typed_commands(self):
        for row in (["run"], ["python_script", 1, "pass"], ["break", True], ["delete", 99],
                    ["before", 2, 2], ["text", 3, "{{secret.key}}"], ["times", 1, -1]):
            self.ask.return_value = {"commands": [row]}
            with self.subTest(row=row), self.assertRaises(ValueError):
                plan_edits("调整流程", self.ctx, self.ask)

    def test_single_call_with_minimal_context(self):
        self.ask.return_value = {"commands": [["wait", 2, 3000]]}
        result = plan_edits("停顿久一点，三秒左右", self.ctx, self.ask)
        self.assertEqual(result["source"], "ai")
        self.ask.assert_called_once()
        self.assertEqual(set(json.loads(self.ask.call_args.args[0])), {"types", "request", "selected"})

    def test_needs_target(self):
        with self.assertRaises(ValueError):
            plan_edits("禁用当前步骤", EditorContext(types=["wait"]), self.ask)
        self.ask.assert_not_called()
