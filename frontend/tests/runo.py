"""Built UI and real local APIs on a disposable database. No desktop operations."""
import argparse
import os
import socket
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

from fastapi import FastAPI
import uvicorn

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))


def exercise(url, shots):
    from playwright.sync_api import sync_playwright, expect

    with sync_playwright() as pw:
        browser = pw.chromium.launch(channel="chrome", headless=True)
        page = browser.new_page(viewport={"width": 1280, "height": 860}, locale="zh-CN")
        page.set_default_timeout(4500)
        errors, requests, prompts = [], [], []
        page.on("pageerror", lambda err: errors.append(str(err)))
        page.on("request", lambda req: requests.append(req.url))
        page.on("request", lambda req: prompts.append(req.post_data_json)
                if req.url.endswith("/architect") else None)
        page.add_init_script("""window.clips = [];
          window.SpeechRecognition = class {
            start() {}
            stop() {
              this.onresult({results: [[{transcript: '语音草稿'}]]})
              this.onend()
            }
            abort() {}
          };
          window.__TAURI__ = { core: { invoke: async (cmd, {rect}) => {
            if (cmd !== 'clip') throw Error(cmd)
            window.clips.push(rect)
            await new Promise(resolve => setTimeout(resolve, 32))
          } } }""")
        page.goto(url + "/?runo=1")
        dock = page.locator(".rn-dock")
        orb = page.locator(".rn-orb")
        field = page.get_by_label("指令", exact=True)
        panel = page.locator(".rn-panel")

        def click(label):
            container = page
            if label in ("流程", "数据", "定时任务"):
                click("常用工具")
            if label in ("新建对话", "历史对话", "设置"):
                click("对话菜单")
            if label == "编辑" and dock.get_attribute("data-view") == "flows":
                container = panel.locator(".rn-row").filter(has_text="等待测试")
            if label == "查看":
                container = panel.locator(".rn-row").filter(has_text="示例数据")
            container.get_by_role("button", name=label, exact=True).first.click()

        def settle(level="panel"):
            page.wait_for_selector(f'.rn-dock[data-level="{level}"]:not([data-moving])')

        def shot(name):
            if shots:
                dock.screenshot(path=shots / (name + ".png"))

        def inside():
            frame = dock.bounding_box()
            for locator in (field, orb, page.locator(".rn-studio"), panel):
                box = locator.bounding_box() if locator.is_visible() else None
                if box:
                    for pos, size in [("x", "width"), ("y", "height")]:
                        assert frame[pos] - 1 <= box[pos] <= frame[pos]+frame[size]-box[size]+1, (frame, box)

        settle("input")
        assert not [r for r in requests if "/api/" in r or "StepInspector-" in r or "Editor-" in r], requests
        assert dock.bounding_box()["width"] == 484
        field.click()
        settle()
        inside()
        assert dock.bounding_box()["width"] == 452 and dock.bounding_box()["height"] == 402
        assert not page.locator("nav").count()
        page.wait_for_timeout(700)
        shot("empty")
        click("语音输入")
        expect(page.locator(".rn-wave")).to_be_visible()
        orb.click()
        expect(field).to_have_value("语音草稿")
        click("切换模型")
        expect(page.locator(".rn-picker")).to_contain_text("默认模型")
        page.keyboard.press("Escape")
        expect(field).to_have_value("语音草稿")
        field.fill("你好")
        field.dispatch_event("keydown", {"key": "Enter", "isComposing": True})
        field.press("Shift+Enter")
        assert not prompts
        field.evaluate("""el => {
          for(let i=0; i<2; i++) el.dispatchEvent(new KeyboardEvent('keydown', {key: 'Enter', bubbles:true}))
        }""")
        expect(panel).to_contain_text("直接生成")
        field.fill("如何录制流程")
        field.press("Enter")
        expect(panel).to_contain_text("开始录制")
        assert len(prompts) == 2 and prompts[1]["history"][0]["user"] == "你好"
        assert all(p["allow_mutations"] is False for p in prompts)
        field.fill("保留我的草稿")
        settle()
        page.wait_for_timeout(550)
        assert 402 < dock.bounding_box()["height"] <= 746
        shot("chat")
        click("常用工具")
        page.wait_for_timeout(300)
        shot("tools")
        page.keyboard.press("Escape")
        click("新建对话")
        field.fill("临时草稿")
        page.reload()
        settle("input")
        expect(field).to_have_value("临时草稿")
        field.click()
        settle()
        click("历史对话")
        click("打开")
        expect(field).to_have_value("保留我的草稿")
        expect(panel).to_contain_text("开始录制")
        logo = orb.element_handle()
        prompt = field.element_handle()
        click("流程")
        click("编辑")
        settle()
        expect(page.locator(".rn-node")).to_contain_text("等待")
        assert dock.bounding_box()["width"] == 952
        inside()
        shot("editor")
        assert len(page.context.pages) == 1
        assert logo.evaluate("el => el === document.querySelector('.rn-orb')")
        assert prompt.evaluate("el => el === document.querySelector('.rn-controls textarea')")
        page.locator(".rn-node").click()
        page.get_by_label("步骤名称").fill("短暂等待")
        settle()
        assert dock.bounding_box()["width"] == 1180
        page.once("dialog", lambda dialog: dialog.dismiss())
        click("返回流程")
        expect(page.locator(".rn-studio")).to_be_visible()
        click("保存")
        expect(panel).to_contain_text("等待测试")
        settle()
        click("编辑")
        expect(page.locator(".rn-node")).to_contain_text("短暂等待")
        page.keyboard.press("Escape")
        settle()
        click("运行等待测试")
        expect(panel).to_contain_text("静态预演")
        assert not [r for r in requests if r.endswith("/run")]
        click("确认运行")
        settle("task")
        expect(page.locator(".rn-task")).to_contain_text("运行中")
        assert dock.bounding_box()["width"] == 328 and dock.bounding_box()["height"] == 60
        shot("task")
        click("暂停任务")
        expect(page.locator(".rn-task")).to_contain_text("已暂停")
        page.reload()
        settle("task")
        expect(page.locator(".rn-task")).to_contain_text("已暂停")
        click("继续任务")
        expect(page.locator(".rn-task")).to_contain_text("运行中")
        assert len([r for r in requests if r.endswith("/run")]) == 1
        click("展开任务详情")
        settle()
        click("收回悬浮球")
        settle("orb")
        assert not [r for r in requests if r.endswith("/stop")]
        orb.click()
        settle("task")
        page.keyboard.press("Escape")
        expect(page.locator(".rn-task")).to_contain_text("已停止")
        click("查看运行结果")
        expect(page.locator(".rn-run")).to_contain_text("已停止")
        assert len([r for r in requests if r.endswith("/stop")]) == 1
        click("关闭运行结果")
        click("数据")
        click("查看")
        click("编辑")
        page.get_by_label("记录内容").fill("已更新")
        click("保存记录")
        expect(panel.locator("pre")).to_have_text("已更新")
        click("定时任务")
        click("暂停")
        expect(panel).to_contain_text("已暂停")
        page.get_by_label("执行时间").fill("14:37")
        click("保存时间")
        expect(panel).to_contain_text("37 14 * * 1-5")
        click("返回对话")
        expect(field).to_have_value("保留我的草稿")
        # A partial name still needs a choice. A unique name can be confirmed
        # in-place, with no navigation and no run before the user's click.
        click("新建对话")
        field.fill("运行等待")
        field.press("Enter")
        expect(panel.locator(".rn-reply")).to_contain_text("查看流程")
        expect(panel.locator(".rn-preview")).to_have_count(0)
        field.fill("运行短等待")
        field.press("Enter")
        expect(panel.locator(".rn-preview")).to_contain_text("静态预演")
        expect(dock).to_have_attribute("data-view", "chat")
        assert len([r for r in requests if r.endswith("/run")]) == 1
        settle()
        expect(panel.get_by_role("button", name="确认运行")).to_be_in_viewport()
        click("确认运行")
        settle("task")
        expect(page.locator(".rn-task")).to_contain_text("已完成")
        assert len([r for r in requests if r.endswith("/run")]) == 2
        page.wait_for_selector('.rn-dock[data-level="input"]:not([data-moving])', timeout=6500)
        field.click()
        settle()
        expect(panel.locator(".rn-preview")).to_have_count(0)

        def request_run(name, recover=False):
            field.fill("运行" + name)
            field.press("Enter")
            expect(panel.locator(".rn-preview")).to_contain_text("静态预演")
            if recover:
                page.get_by_role("checkbox", name="步骤出错时暂停，等我处理").check()
            click("确认运行")
            settle("task")

        request_run("选择确认")
        expect(page.locator(".rn-task")).to_contain_text("等待你确认")
        expect(page.get_by_role("button", name="继续任务")).to_have_count(0)
        click("展开任务详情")
        settle()
        expect(panel).to_contain_text("选择下一步")
        expect(page.get_by_role("button", name="确认提交")).to_be_disabled()
        click("完成")
        shot("approval")
        click("确认提交")
        expect(page.locator(".rn-run")).to_contain_text("已完成")
        click("关闭运行结果")
        request_run("恢复测试", recover=True)
        expect(page.locator(".rn-task")).to_contain_text("步骤出错")
        click("展开任务详情")
        settle()
        expect(panel).to_contain_text("重试这一步")
        shot("recovery")
        click("修改这一步")
        settle()
        expect(page.get_by_label("步骤名称")).to_have_value("需要调整等待时间")
        click("0.5 秒")
        click("保存")
        expect(panel).to_contain_text("重试这一步")
        assert not [r for r in requests if r.endswith("/retry-step")]
        click("重试这一步")
        expect(page.locator(".rn-run")).to_contain_text("已完成")
        assert len([r for r in requests if r.endswith("/run")]) == 4
        assert len([r for r in requests if r.endswith("/retry-step")]) == 1
        click("关闭运行结果")
        click("收回悬浮球")
        settle("orb")
        for x in (90, 1200):
            box = orb.bounding_box()
            page.mouse.move(box["x"]+24, box["y"]+24)
            page.mouse.down()
            page.mouse.move(x, 560, steps=8)
            page.mouse.up()
            page.wait_for_timeout(80)
            start = orb.bounding_box()["x"]
            assert abs(start + 24 - x) < 1
            orb.click()
            settle("input")
            assert abs(orb.bounding_box()["x"] - start - (424 if x == 90 else 0)) < 1
            click("展开当前对话")
            settle()
            click("流程")
            click("编辑")
            settle()
            inside()
            click("返回流程")
            settle()
            click("收回悬浮球")
            settle("orb")
            assert abs(orb.bounding_box()["x"] - start) < 1
        page.wait_for_timeout(150)
        count = page.evaluate("clips.length")
        assert page.evaluate("clips.at(-1)") == [1176, 536, 1224, 584, 48]
        page.wait_for_timeout(200)
        assert count == page.evaluate("clips.length"), "idle IPC"
        # Interrupt the first expansion mid-frame, preserving the same control.
        orb.click()
        page.wait_for_function("document.querySelector('.rn-dock').clientWidth > 80")
        page.keyboard.press("Escape")
        settle("orb")
        assert abs(orb.bounding_box()["x"] - start) < 1
        page.emulate_media(reduced_motion="reduce")
        orb.click()
        field.click()
        for width, height in ((930, 720), (390, 740), (360, 590)):
            page.set_viewport_size({"width": width, "height": height})
            click("流程")
            click("编辑")
            expect(page.locator(".rn-node")).to_be_visible()
            inside()
            shot(f"editor-{width}")
            click("返回流程")
            assert not dock.get_attribute("data-moving")
        # Restore a long transcript without mounting the whole history.
        page.add_init_script("""(() => {
          const key = 'runfold.runo.chats.v1'
          const history = JSON.parse(localStorage.getItem(key))
          const active = history.chats.find(c => c.id === history.current)
          active.draft = ''
          active.turns = Array.from({length: 150}, (_, i) => ({user: '问题'+i, assistant: '回复'+i}))
          localStorage.setItem(key, JSON.stringify(history))
        })()""")
        page.reload()
        settle("input")
        field.click()
        expect(panel.locator(".rn-bubble")).to_have_count(30)
        expect(panel.get_by_text("回复149", exact=True)).to_be_in_viewport()
        click("显示更早消息")
        expect(panel.locator(".rn-bubble")).to_have_count(60)
        page.clock.install()
        click("收回输入框")
        field.focus()
        page.clock.fast_forward(13000)
        settle("input")
        field.fill("草稿")
        field.blur()
        page.clock.fast_forward(13000)
        settle("input")
        field.fill("")
        field.blur()
        page.clock.fast_forward(12100)
        settle("orb")
        assert not errors, errors
        browser.close()
        print("Runo browser regression passed")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--native", type=Path)
    parser.add_argument("--shots", type=Path)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as tmp, socket.socket() as sock:
        os.environ["AUTOFORGE_DATA_DIR"] = tmp
        from app.frontend import mount_frontend

        app = FastAPI()
        if not args.native:
            from app.api import approvals, pools, runs, schedules, workflows
            from app.database import db
            from app.models import DataPoolCreate, ScheduleCreate, WorkflowCreate, WorkflowSettings, WorkflowStep
            for router in (workflows, pools, runs, schedules, approvals):
                app.include_router(router.router)
            wf = db.create_workflow(WorkflowCreate(
                name="等待测试", steps=[WorkflowStep(name="等待", type="wait", params={"ms": 12000, "smart_wait": False})],
                settings=WorkflowSettings(show_hud=False, screenshot_on_error=False),
            ))
            db.create_workflow(WorkflowCreate(
                name="短等待", steps=[WorkflowStep(name="稍候", type="wait", params={"ms": 240, "smart_wait": False})],
                settings=WorkflowSettings(show_hud=False, screenshot_on_error=False),
            ))
            db.create_workflow(WorkflowCreate(
                name="选择确认", steps=[WorkflowStep(name="确认", type="human_approval", params={
                    "title": "选择下一步", "options": ["继续", "完成"], "approval_type": "choice",
                    "capture_mode": "none", "allow_takeover": False, "timeout_sec": 35,
                })], settings=WorkflowSettings(show_hud=False, screenshot_on_error=False),
            ))
            db.create_workflow(WorkflowCreate(
                name="恢复测试", steps=[WorkflowStep(name="需要调整等待时间", type="wait", params={"ms": "invalid"})],
                settings=WorkflowSettings(show_hud=False, screenshot_on_error=False),
            ))
            db.create_pool(DataPoolCreate(name="示例数据", initial_items=["示例记录"]))
            db.create_schedule(ScheduleCreate(workflow_id=wf.id, name="工作日", cron_expr="0 9 * * 1-5"))
        mount_frontend(app, ROOT / "frontend/dist", frozen=True)
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
        server = uvicorn.Server(uvicorn.Config(app, log_level="error", lifespan="off"))
        thread = threading.Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True)
        thread.start()
        try:
            for _ in range(300):
                if server.started:
                    break
                time.sleep(.05)
            assert server.started
            if args.native:
                subprocess.run([args.native, "--smoke-test"], check=True, timeout=26,
                               env={**os.environ, "AUTOFORGE_PORT": str(port)})
                print("Runo native smoke passed")
            else:
                exercise(f"http://127.0.0.1:{port}", args.shots)
        finally:
            server.should_exit = True
            thread.join(4)
            if not args.native:
                runs.runner.stop_all()
                db.close_pooled_connections()


if __name__ == "__main__":
    main()
