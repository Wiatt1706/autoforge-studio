"""Offline integration check with real Chrome, synthetic HTML and a scripted planner."""
from __future__ import annotations

import os
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import Mock

from playwright.sync_api import sync_playwright


def check() -> None:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
    from app.core.ai_agent import run_bounded_agent
    from app.core.web_engine import WebSession
    from app.database import db

    html = """<meta charset="utf-8"><title>本地测试</title>
    <input id="q" type="search" placeholder="搜索">
    <button id="filter" aria-pressed="false" onclick="this.setAttribute('aria-pressed','true')">筛选</button>
    <input type="password" value="dummy-password">
    """
    url = "https://fixture.invalid/search"
    with sync_playwright() as pw:
        browser = pw.chromium.launch(headless=True, channel="chrome")
        page = browser.new_page()
        page.route("**/*", lambda route: route.fulfill(content_type="text/html; charset=utf-8", body=html))
        page.goto(url)
        web = WebSession(human_level="off", stealth_level="off", default_headless=True)
        web._page = page
        web._context = page.context
        ai = Mock()
        ctx = SimpleNamespace(web=web, ai=ai, vars={"row": {"query": "orange"}}, _stop_checker=lambda: None)
        goal = "搜索 {{row.query}} 并点筛选"

        def run():
            return run_bounded_agent(
                ctx, goal="搜索 " + ctx.vars["row"]["query"] + " 并点筛选", raw_goal=goal,
                scope="web", reserve_web_action=lambda: web.wait_for_action_slot(0, lambda _: None),
            )

        def call(name, **args):
            return {"tool_calls": [{"name": name, "arguments": args}]}

        ai.chat_with_tools.side_effect = [
            call("web_input", element_id=1, text="orange"),
            call("web_click", element_id=2),
            call("finish", success=True, summary="筛选已选中"),
        ]
        result = run()
        assert result["success"] and not result["cache_hit"], result
        assert page.locator("#filter").get_attribute("aria-pressed") == "true"
        assert ai.chat_with_tools.call_count == 3
        assert "dummy-password" not in str(ai.chat_with_tools.call_args_list)
        assert "orange" not in str(db.list_skill_cache())

        page.reload()
        ctx.vars["row"]["query"] = "apple"
        result = run()
        assert result["cache_hit"] and result["data"] == {} and result["tokens_used"] == 0, result
        assert ai.chat_with_tools.call_count == 3
        assert page.locator("#q").input_value() == "apple"
        assert page.locator("#filter").get_attribute("aria-pressed") == "true"
        assert web._action_count == 4

        page.reload()
        page.locator("#filter").evaluate("el => el.onclick = () => {}")
        result = run()
        assert not result["success"] and result["needs_review"], result
        assert ai.chat_with_tools.call_count == 3 and web._action_count == 6

        page.reload()
        def change_target(*args, **kwargs):
            page.locator("#filter").evaluate("el => el.textContent = '新操作'")
            return call("web_click", element_id=2)

        ai.chat_with_tools.side_effect = change_target
        run_bounded_agent(ctx, goal="点击筛选", scope="web", max_steps=1, use_skill_cache=False)
        assert page.locator("#filter").get_attribute("aria-pressed") == "false"
        browser.close()
        print("PASS: Chrome search and filter, 3 -> 0 model calls, unverified result stopped, stale target rejected")


if __name__ == "__main__":
    with TemporaryDirectory(prefix="runfold-replay-") as tmp:
        os.environ["AUTOFORGE_DATA_DIR"] = tmp
        try:
            check()
        finally:
            if "app.database" in sys.modules:
                sys.modules["app.database"].db.close_pooled_connections()
