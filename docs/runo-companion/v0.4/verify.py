"""Offline regression and handoff stills. Run with the backend Playwright environment."""
from pathlib import Path
from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parent
with sync_playwright() as pw:
    browser = pw.chromium.launch(channel="chrome", headless=True)
    page = browser.new_page(viewport={"width": 1280, "height": 800})
    errors = []
    page.on("pageerror", lambda exc: errors.append(str(exc)))
    page.on("request", lambda req: errors.append(req.url) if req.url.startswith("http") else None)
    page.set_default_timeout(3000)
    page.goto((ROOT / "index.html").as_uri())
    wait = page.wait_for_timeout

    def shot(name):
        page.screenshot(path=ROOT / "preview" / (name + ".png"))

    def click(target):
        page.locator(target + ":visible").first.click()

    def action(name):
        click(f'[data-action="{name}"]')
        wait(500)

    def scene(name):
        click(f'[data-scene="{name}"]')

    def rect(selector):
        return page.locator(selector).bounding_box()

    def check_bounds():
        stage = rect("#stage")
        for element in ("#orb", "#panel", "#studio", "#dock"):
            r = rect(element)
            if r:
                for coord, dim in (("x", "width"), ("y", "height")):
                    assert stage[coord]-1 <= r[coord] <= stage[coord]+stage[dim]-r[dim]+1, (element, r)
        assert page.evaluate("document.body.scrollWidth <= innerWidth")

    wait(2300)
    shot("01-hub")
    assert page.locator(".tiles button").count() == 3
    action("settings")
    page.fill("#name", "小诺")
    page.check("#wake")
    action("apply")
    page.wait_for_selector("#status", state="hidden")
    action("flow")
    action("editFlow")
    check_bounds()
    shot("02-studio")
    action("leave")
    action("hub")
    action("data")
    action("editData")
    page.fill("#tracking", "SF123")
    action("save")
    assert "SF123" in page.inner_text("#panel")
    action("hub")
    action("clock")
    action("toggle")
    assert "已暂停" in page.inner_text("#panel")
    action("hide")
    click("#model")
    action("model2")
    assert page.inner_text("#model") == "DeepSeek"
    for side in ["left", "right"]:
        scene(side)
        wait(120)
        orig = rect("#orb")["x"]
        wait(700)
        mid = rect("#orb")["x"]
        wait(600)
        end = rect("#orb")["x"]
        print(side, orig, mid, end, flush=True)
        if side == "left":
            assert orig < mid < end
            shot("03-left")
        else:
            assert abs(orig-mid) < 1 and abs(mid-end) < 1
        click("#orb")
        wait(600)
        assert abs(rect("#orb")["x"]-orig)<1
    scene("voice")
    wait(1950)
    shot("05-voice")
    wait(1200)
    assert "定时" in page.input_value("#prompt")
    click("#orb")
    wait(550)
    assert "已暂停" in page.inner_text("#panel")
    page.fill("#prompt","<测试>")
    page.press("#prompt","Enter")
    assert "<测试>" in page.inner_text("#panel")
    scene("operate")
    wait(1760)
    shot("04-pointer")
    wait(3900)
    assert page.inner_text("#save") == "已保存"
    assert page.is_hidden("#pointer")
    scene("operate")
    wait(1600)
    page.keyboard.press("Escape")
    assert page.is_hidden("#sheet") and page.is_hidden("#pointer")
    scene("boot")
    wait(1800)
    assert page.is_hidden("#panel")
    assert rect("#dock")["width"] > 400
    page.wait_for_function("document.querySelector('#dock').offsetWidth === 60", timeout=14000)
    wait(550)
    assert page.locator("#dock.wake").count() == 1
    for w,h in [(1280,720),(920,680),(390,740),(360,590)]:
        page.set_viewport_size({"width":w,"height":h})
        scene("left")
        wait(1350)
        click("#more")
        wait(600)
        grip = rect("#grip")
        page.mouse.move(grip["x"]+5, grip["y"]+10)
        page.mouse.down()
        page.mouse.move(w-15, 40, steps=15)
        page.mouse.up()
        check_bounds()
        assert rect("#dock")["x"] + rect("#dock")["width"] >= w-15
        action("flow")
        action("editFlow")
        check_bounds()
    assert not errors,errors
    print("PASS",flush=True)
    browser.close()
