"""Browser integration smoke test. Routes only test data to an isolated FastAPI instance."""
import os
import sys
import tempfile
from pathlib import Path
from urllib.parse import urlsplit

from fastapi import FastAPI
from fastapi.testclient import TestClient
from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[2]
DIST = ROOT / "frontend" / "dist"
sys.path.insert(0, str(ROOT / "backend"))


def check():
    os.environ["AUTOFORGE_DATA_DIR"] = tempfile.mkdtemp(prefix="runfold-ops-")
    from app.api import approvals, blueprints, pools, schedules
    from app.database import db
    from app.models import WorkflowCreate
    app = FastAPI()
    for module in (approvals, blueprints, pools, schedules):
        app.include_router(module.router)
    wf = db.create_workflow(WorkflowCreate(name="Inventory check"))
    db.create_approval("run1", wf.id, wf.name, "Restock?", approval_type="choice", options=["Yes", "No"])
    errors = []
    run = dict(id="run1", workflow_name=wf.name, workflow_id=wf.id, status="failed", trigger_type="manual",
               duration_ms=2300, started_at="2026-12-14 09:00:00", current_step="Fetch inventory",
               completed_steps=2, total_steps=3, error_message="Request timed out", variables={"stock": 231},
               logs=[dict(timestamp="09:00:00", level="info", message="Checking stock"),
                     dict(timestamp="09:00:02", level="error", message="Timeout reading inventory")])

    def route(r):
        req = r.request
        u = urlsplit(req.url)
        if u.hostname != "studio.invalid":
            return r.abort()
        if u.path == "/media/approvals/mark.png":
            return r.fulfill(path=DIST / "icon-192.png")
        if u.path.startswith(("/api/pools", "/api/approvals", "/api/schedules", "/api/blueprints")):
            res = client.request(req.method, u.path, params=u.query, content=req.post_data,
                                 headers={"content-type": "application/json"})
            if res.status_code >= 400:
                errors.append((u.path, res.text))
            return r.fulfill(status=res.status_code, body=res.content, content_type="application/json")
        if u.path.startswith("/api/"):
            if u.path == "/api/workflows" and req.method == "POST":
                return r.fulfill(json=db.create_workflow(WorkflowCreate(**req.post_data_json)).model_dump(mode="json"))
            return r.fulfill(json={"/api/workflows": [w.model_dump(mode="json") for w in db.list_workflows()],
                                   "/api/runs": [run], "/api/runs/run1": run,
                                   "/api/runs/stats": {}, "/api/vault/config": {}}.get(u.path, []))
        file = (DIST / (u.path.lstrip("/") or "index.html")).resolve()
        return r.fulfill(path=file) if file.is_relative_to(DIST) and file.is_file() else r.abort()

    with TestClient(app) as client, sync_playwright() as pw:
        browser = pw.chromium.launch(channel="chrome")
        page = browser.new_page(locale="en-US", viewport={"width": 1320, "height": 850}, reduced_motion="reduce")
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.set_default_timeout(4500)
        page.route("**/*", route)
        page.route_web_socket("**/*", lambda ws: None)
        page.goto("http://studio.invalid/")

        def click(label):
            page.get_by_role("button", name=label, exact=True).first.click()

        def widths():
            for width in (390, 768, 820, 1152, 1320):
                page.set_viewport_size({"width": width, "height": 800})
                page.evaluate("() => new Promise(requestAnimationFrame)")
                overflow = page.locator(".ops, .ops-dialog, .ops-detail, .ops-list, .ops-ui .scroll").evaluate_all(
                    "els => els.filter(el => el.clientWidth && el.scrollWidth > el.clientWidth+1).map(el => el.className)")
                assert not overflow, (width, overflow)

        def preview(name):
            if folder := os.environ.get("RUNFOLD_OPS_PREVIEWS"):
                page.screenshot(path=str(Path(folder)/(name + ".png")))

        assert page.get_by_role("button", name="Templates", exact=True).count() == 0
        click("New workflow")
        page.locator(".template-steps").first.wait_for()
        preview("templates")
        page.get_by_placeholder("Find templates or features").fill("no-such-template")
        assert not page.get_by_role("button", name="Use template").count()
        click("Clear filters")
        widths()
        page.keyboard.press("Escape")
        assert not page.get_by_role("dialog").count()

        click("Data pools")
        click("New pool")
        page.locator('[name=name]').fill("Orders")
        click("Save")
        click("Import data")
        page.locator(".ops-dialog textarea").fill('order,city\n001,"Paris, FR"')
        page.locator(".ops-dialog input[type=checkbox]").check()
        click("Preview import")
        page.locator(".ops-dialog pre").first.wait_for()
        preview("import")
        assert db.get_pool("Orders")["total_count"] == 0
        click("Confirm import")
        page.locator(".pool-table .record-fields").get_by_text("Paris, FR", exact=True).click()
        assert db.get_pool("Orders")["available_count"] == 1
        click("Edit record")
        preview("record-edit")
        page.get_by_role("textbox", name="city", exact=True).fill("Paris, France")
        click("Save changes")
        page.locator(".pool-table .record-fields").get_by_text("Paris, France", exact=True).wait_for()
        item = db.get_pool("Orders")["items"][0]
        assert item["seq"] == 1 and item["value"] == {"order": "001", "city": "Paris, France"}
        db.push_pool_items("Orders", [f"Order #{i}" for i in range(55)])
        click("Refresh")
        page.get_by_text("1 / 2", exact=True).wait_for()
        click("All 56")
        page.locator(".pool-table").wait_for()
        preview("pool")
        widths()
        click("Next page")
        page.get_by_text("Order #54", exact=True).wait_for()
        page.get_by_placeholder("Search records or run ID").fill("Paris")
        page.locator(".pool-table .cell-value").filter(has_text="Paris").wait_for()
        assert page.locator(".pool-table tbody tr").count() == 1
        page.get_by_label("Select page").check()
        click("Delete")
        page.get_by_role("alertdialog").get_by_role("button", name="Delete records").click()
        page.get_by_text("No matches").wait_for()
        assert db.get_pool("Orders")["total_count"] == 55
        click("Approvals · 1")
        click("Yes")
        preview("approval")
        click("Approve")
        page.get_by_text("Recent history · 1").click()
        page.get_by_text("View response").click()
        page.get_by_text("Yes", exact=True).wait_for()
        widths()
        click("Schedules")
        click("New schedule")
        page.get_by_placeholder("Defaults to workflow name").fill("Weekday stock")
        page.locator(".ops-dialog .note span").first.wait_for()
        preview("schedule-form")
        widths()
        click("Sa")
        page.locator(".time-preview span").first.wait_for()
        click("Save schedule")
        click("Pause")
        assert db.list_schedules()[0].cron_expr == "0 9 * * 1,2,3,4,5,6"
        click("Edit")
        click("Interval")
        click("Save schedule")
        page.get_by_text("Every 300 s", exact=False).wait_for()
        assert not db.list_schedules()[0].enabled
        preview("schedules")
        widths()
        click("Run history")
        page.get_by_text("Timeout reading inventory").wait_for()
        page.get_by_label("Log level").select_option("error")
        assert not page.get_by_text("Checking stock").count()
        preview("runs")
        click("Variable snapshot")
        assert "231" in page.locator(".run-log").inner_text()
        widths()
        page.keyboard.press("Control+k")
        page.get_by_placeholder("Search pages, workflows, settings or commands").fill("OCR")
        page.keyboard.press("Enter")
        page.locator(".inspection-dialog").wait_for()
        page.get_by_text("Pick a point", exact=True).wait_for()
        click("OCR")
        page.get_by_text("Scan with RapidOCR").wait_for()
        page.keyboard.press("Escape")
        page.locator(".inspection-dialog").wait_for(state="hidden")
        click("Home")
        click("New workflow")
        page.get_by_placeholder("Find templates or features").fill("JSON 字段映射")
        click("Guide")
        page.get_by_text("案例_批量工单录入队列", exact=False).first.wait_for()
        click("Use template")
        page.get_by_title("案例02 · 数据池多段输入框批量录入", exact=True).first.wait_for()
        assert db.get_pool("案例_批量工单录入队列")["total_count"] > 0
        click("New workflow")
        click("Create blank workflow")
        page.get_by_text("Add your first step", exact=True).wait_for()
        assert page.get_by_role("button", name="Start recording", exact=True).count() == 1
        assert not page.get_by_role("button", name="Create from template", exact=True).count()
        assert not page.get_by_role("region", name="Workflow toolbar").get_by_role("button", name="Run", exact=True).count()
        preview("editor-blank")
        click("Recording options")
        page.get_by_role("switch", name="Keep pauses").wait_for()
        assert not page.get_by_role("button", name="Run & record").count()
        page.keyboard.press("Escape")
        db.create_approval("run1", wf.id, wf.name, "输入单号", approval_type="text_input", timeout_sec=180)
        mark = db.create_approval("run1", wf.id, wf.name, "标记位置测试", approval_type="click_point",
                                  screenshot_filename="mark.png", image_meta={"orig_width": 192, "orig_height": 192})
        page.goto("http://studio.invalid/?lang=zh-CN")
        click("新建流程")
        page.locator(".template-steps").first.wait_for()
        preview("templates-zh")
        page.set_viewport_size({"width": 390, "height": 720})
        page.locator(".ops-row").first.click()
        page.get_by_role("button", name="使用此模板").click(trial=True)
        preview("template-preview-narrow")
        click("← 返回模板列表")
        page.keyboard.press("Escape")
        page.set_viewport_size({"width": 1320, "height": 800})
        click("人工协助 · 2")
        page.get_by_placeholder("输入回复").fill("T-001")
        page.locator(".ops-row").filter(has_text="标记位置测试").click()
        page.locator(".review-image img").click()
        preview("approval-zh")
        click("放大")
        page.locator(".image-dialog img").click()
        click("返回请求")
        click("确认提交")
        page.get_by_placeholder("输入回复").wait_for()
        assert page.get_by_placeholder("输入回复").input_value() == "T-001"
        point = db.get_approval(mark["id"])["response_data"]["point"]
        assert abs(point["x"]-96) <= 1 and abs(point["y"]-96) <= 1
        click("运行记录")
        page.get_by_text("Timeout reading inventory").wait_for()
        preview("runs-zh")
        click("定时任务")
        click("新建计划")
        page.locator(".time-preview span").first.wait_for()
        preview("schedule-zh")
        page.keyboard.press("Escape")
        click("数据池")
        page.locator(".ops-row").filter(has_text="案例_批量工单录入队列").click()
        page.locator(".pool-table tbody tr").first.wait_for()
        preview("pool-zh")
        page.set_viewport_size({"width": 390, "height": 720})
        preview("pool-narrow")
        click("← 返回数据池")
        page.locator(".ops-row").filter(has_text="Orders").click()
        click("取用与维护")
        click("实际取用一条")
        page.get_by_role("alertdialog").get_by_role("button", name="实际取用一条").click()
        page.get_by_text("取用结果", exact=True).wait_for()
        assert db.get_pool("Orders")["consumed_count"] == 1
        page.keyboard.press("Escape")
        page.get_by_role("button", name="已使用 1").click()
        page.locator(".pool-table .cell-value").click()
        assert not page.get_by_role("button", name="编辑记录").count()
        page.keyboard.press("Escape")
        assert not errors, errors
        browser.close()


if __name__ == "__main__":
    check()
