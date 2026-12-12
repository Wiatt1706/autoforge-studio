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
    from app.api import approvals, pools, schedules
    from app.database import db
    from app.models import WorkflowCreate
    app = FastAPI()
    for module in (approvals, pools, schedules):
        app.include_router(module.router)
    wf = db.create_workflow(WorkflowCreate(name="Inventory check"))
    db.create_approval("run1", wf.id, wf.name, "Restock?", approval_type="choice", options=["Yes", "No"])
    errors = []

    def route(r):
        req = r.request
        u = urlsplit(req.url)
        if u.hostname != "studio.invalid":
            return r.abort()
        if u.path.startswith(("/api/pools", "/api/approvals", "/api/schedules")):
            res = client.request(req.method, u.path, content=req.post_data, headers={"content-type": "application/json"})
            if res.status_code >= 400:
                errors.append((u.path, res.text))
            return r.fulfill(status=res.status_code, body=res.content, content_type="application/json")
        if u.path.startswith("/api/"):
            return r.fulfill(json={"/api/workflows": [wf.model_dump(mode="json")],
                                   "/api/runs/stats": {}, "/api/vault/config": {}}.get(u.path, []))
        file = (DIST / (u.path.lstrip("/") or "index.html")).resolve()
        return r.fulfill(path=file) if file.is_relative_to(DIST) and file.is_file() else r.abort()

    with TestClient(app) as client, sync_playwright() as pw:
        browser = pw.chromium.launch(channel="chrome")
        page = browser.new_page(locale="en-US", viewport={"width": 1320, "height": 850})
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.set_default_timeout(4500)
        page.route("**/*", route)
        page.route_web_socket("**/*", lambda ws: None)
        page.goto("http://studio.invalid/")

        def click(label):
            page.get_by_role("button", name=label, exact=True).first.click()

        def widths():
            for width in (390, 820, 1320):
                page.set_viewport_size({"width": width, "height": 800})
                assert page.locator(".ops").evaluate("el => el.scrollWidth <= el.clientWidth+1"), width

        click("Data pools")
        click("New pool")
        page.locator('[name=name]').fill("Orders")
        click("Save")
        click("Import data")
        page.locator(".ops textarea").fill('order,city\n001,"Paris, FR"')
        page.locator(".ops input[type=checkbox]").check()
        click("Preview import")
        page.locator(".ops pre").first.wait_for()
        assert db.get_pool("Orders")["total_count"] == 0
        click("Confirm import")
        page.locator(".ops .scroll pre").wait_for()
        assert db.get_pool("Orders")["available_count"] == 1
        widths()
        click("Approvals · 1")
        click("Yes")
        click("Approve")
        page.get_by_text("Recent history · 1").click()
        page.get_by_text("View response").click()
        page.get_by_text("Yes", exact=True).wait_for()
        widths()
        click("Schedules")
        click("New schedule")
        page.get_by_placeholder("Defaults to workflow name").fill("Weekday stock")
        page.locator(".ops .note span").first.wait_for()
        widths()
        click("Save schedule")
        click("Pause")
        click("Edit")
        click("Interval")
        click("Save schedule")
        page.get_by_text("Every 300 s", exact=False).wait_for()
        assert not db.list_schedules()[0].enabled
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
        assert not errors, errors
        browser.close()


if __name__ == "__main__":
    check()
