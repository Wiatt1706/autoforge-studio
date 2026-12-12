"""Run after building frontend with the backend Python environment and Chrome installed."""
from pathlib import Path
from urllib.parse import urlsplit

from playwright.sync_api import sync_playwright


DIST = Path(__file__).resolve().parents[1] / "dist"


def check():
    assert (DIST / "index.html").is_file(), "Build frontend before running this test"
    errors = []
    config = dict(emergency_stop_hotkey="F12", default_cdp_url="http://127.0.0.1:9222",
                  ai_base_url="", ai_model="", ai_vision_model="", ai_api_key="")
    run = dict(id="test", workflow_name="示例运行", status="completed", logs=[], variables={})

    def route(request_route):
        request = request_route.request
        url = urlsplit(request.url)
        if url.hostname != "studio.invalid":
            return request_route.abort()
        if url.path.startswith("/api/"):
            if url.path == "/api/vault/config" and request.method == "PUT":
                config.update(request.post_data_json)
            fixtures = {
                "/api/tools/mobile-info": {"mobile_url": "http://pc.invalid/mobile", "access_mode": "lan"},
                "/api/workflows/plan": {"reply": "Welcome to Runfold"},
                "/api/vault/config": config,
                "/api/tools/env-check": {"checks": []},
                "/api/runs": [run], "/api/runs/test": run,
                "/api/runs/stats": {}, "/api/health": {},
            }
            return request_route.fulfill(json=fixtures.get(url.path, []))
        file = (DIST / (url.path.lstrip("/") or "index.html")).resolve()
        if file.is_relative_to(DIST) and file.is_file():
            return request_route.fulfill(path=file)
        return request_route.abort()

    with sync_playwright() as pw:
        browser = pw.chromium.launch(channel="chrome", headless=True)
        page = browser.new_page(locale="zh-CN", viewport={"width": 1280, "height": 800}, reduced_motion="reduce")
        page.set_default_timeout(4000)
        page.route("**/*", route)
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.goto("http://studio.invalid/")

        def click(label):
            page.get_by_role("button", name=label, exact=True).first.click()

        click("收起导航")
        page.reload()
        click("展开导航")
        click("系统设置")
        hotkey = page.locator(".settings-pane input").first
        hotkey.fill("F11")
        click("AI 模型")
        click("关闭设置")
        click("继续编辑")
        click("常规与执行")
        assert hotkey.input_value() == "F11"
        click("保存更改")
        click("关闭设置")
        assert config["emergency_stop_hotkey"] == "F11"

        page.set_viewport_size({"width": 830, "height": 640})
        click("展开导航")
        click("人工协助")
        page.locator("header h1").get_by_text("人工协助").wait_for()
        page.keyboard.press("Control+k")
        page.get_by_placeholder("搜索页面、流程、设置或指令").fill("数据池")
        page.keyboard.press("Enter")
        page.get_by_text("新建数据池", exact=True).wait_for()

        page.set_viewport_size({"width": 390, "height": 780})
        click("展开导航")
        click("运行记录")
        page.get_by_text("示例运行", exact=True).first.click()
        page.get_by_text("运行时变量快照", exact=True).wait_for()
        click("← 返回运行记录")
        page.keyboard.press("Control+,")
        picker = page.get_by_role("combobox", name="设置分区")
        for section in ("general", "ai", "network", "vault", "updates"):
            picker.select_option(section)
            assert page.locator(".settings-pane").evaluate("el => el.scrollWidth <= el.clientWidth + 1"), section
        page.keyboard.press("Escape")
        page.get_by_role("dialog").wait_for(state="hidden")
        page.set_viewport_size({"width": 1280, "height": 800})
        page.goto("http://studio.invalid/?lang=en")
        page.get_by_placeholder("Describe a task or find an existing workflow…").fill("Hello")
        click("Send")
        page.get_by_text("Welcome to Runfold").wait_for()
        click("Schedules")
        click("Home")
        page.get_by_text("Welcome to Runfold").wait_for()
        click("Pair phone")
        page.get_by_text("Pair your phone").wait_for()
        assert "pc.invalid" in page.locator("input[readonly]").last.input_value()
        assert not errors, errors
        browser.close()


if __name__ == "__main__":
    check()
