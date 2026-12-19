import unittest
from types import SimpleNamespace
from unittest.mock import patch

from app.core.desktop_draft import desktop_draft
from app.core.rehearsal import preview_workflow
from app.models import WorkflowCreate


class DesktopDraftTests(unittest.TestCase):
    def test_only_explicit_instructions_compile(self):
        for text in ("如何操作电脑", "操作电脑，批量打开文件", "操作电脑，每天定时录入", "操作电脑，建表"):
            self.assertIsNone(desktop_draft(text, "default"))
        for text in ("操作电脑。", "操作电脑 {{secret}}", "操作电脑 " + "x" * 501):
            with self.assertRaises(ValueError):
                desktop_draft(text, "default")

    def test_desktop_scope_and_preview(self):
        result = desktop_draft("请帮我操作电脑，打开记事本", "default")
        workflow = WorkflowCreate(**result["workflow"])
        step, = workflow.steps
        self.assertEqual(step.type, "ai_agent")
        self.assertEqual(step.params["goal"], "打开记事本")
        self.assertEqual(step.params["scope"], "desktop")
        self.assertLessEqual(step.params["max_steps"], 8)
        self.assertFalse(step.params["allow_pool_access"])
        self.assertFalse(step.params["use_skill_cache"])
        self.assertEqual(step.retry_count, 0)
        report = preview_workflow(workflow)
        self.assertFalse(report["executed"])
        self.assertIn("屏幕截图", report["summary"])
        self.assertIn("desktop", report["effects"])
        self.assertIn("allow_pool_access=False", workflow.script_code)

    @patch("app.core.desktop_draft.db.get_global_config")
    def test_model_choice_is_explicit(self, config):
        config.return_value = SimpleNamespace(ai_fast_model="")
        with self.assertRaises(ValueError):
            desktop_draft("操作电脑 打开记事本", "fast")
        config.return_value = SimpleNamespace(ai_fast_model="test-fast")
        draft = desktop_draft("操作电脑 打开记事本", "fast")
        self.assertEqual(draft["workflow"]["steps"][0]["params"]["model"], "test-fast")
