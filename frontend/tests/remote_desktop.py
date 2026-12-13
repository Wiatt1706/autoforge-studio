"""Real browser, HTTP signaling and WebRTC loopback. No desktop capture or OS input."""
from contextlib import ExitStack
import os
from pathlib import Path
import socket
import sys
import tempfile
import threading
import time
from types import SimpleNamespace
from unittest.mock import Mock, patch

import numpy as np
from av import VideoFrame
from fastapi import FastAPI
from playwright.sync_api import sync_playwright
import uvicorn

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))


def check():
    with ExitStack() as stack:
        data = stack.enter_context(tempfile.TemporaryDirectory())
        os.environ["AUTOFORGE_DATA_DIR"] = data
        for name in ("RUNFOLD_STUN_URL", "RUNFOLD_TURN_URLS", "RUNFOLD_TURN_SECRET"):
            os.environ.pop(name, None)
        from app.api import remote
        from app.core import remote_media as media
        from app.core.runner import ActiveRunHandle, runner
        from app.frontend import mount_frontend
        fake = Mock()
        stack.enter_context(patch.object(media, "HumanInterventionGuard"))
        indicator = stack.enter_context(patch.object(media, "RuntimeHUDProcess"))
        indicator.return_value.proc.poll.return_value = None
        def capture(_size, _limit):
            frame = np.zeros((360, 640, 3), dtype=np.uint8)
            frame[:, :, 0] = 130
            frame[:, int(time.monotonic()*30) % 640, :] = 245
            return VideoFrame.from_ndarray(frame, format="bgr24")
        stack.enter_context(patch.object(media.Screen, "read", side_effect=capture))
        stack.enter_context(patch.object(media, "desktop_size", return_value=(640,360)))
        stack.enter_context(patch.object(media, "get_cursor_pos", return_value=(320,180)))
        stack.enter_context(patch("app.core.remote.InputEngine", return_value=fake))
        stack.enter_context(patch.object(remote.db, "get_global_config", return_value=SimpleNamespace(mobile_pin="123456")))
        stack.enter_context(patch.object(runner,"_dispatch_next_locked"))
        app = FastAPI()
        app.include_router(remote.router)
        from app.api import runs
        pool = {"id":"sample", "name":"测试池", "mode":"cycle",
                "total_count":42, "available_count":42, "consumed_count":0}
        def preview_pool(pid, *, mobile_page):
            assert pid=="sample"
            return {**pool,"pages":2,"page":mobile_page,"items":[
                {"id":"item","status":"available","raw_text":"批次 "+str(mobile_page)}]}
        stack.enter_context(patch.object(runs.db,"list_pools",return_value=[pool]))
        stack.enter_context(patch.object(runs.db,"get_pool",side_effect=preview_pool))
        stack.enter_context(patch.object(runs.db,"mobile_workflows",return_value=[
            {"id":"sample","name":"日常任务","description":"","step_count":2}]))
        app.include_router(runs.router)
        app.get("/api/{path:path}")(lambda path: [])
        mount_frontend(app,ROOT/"frontend/dist",frozen=True)
        sock = stack.enter_context(socket.socket())
        sock.bind(("127.0.0.1",0))
        base = "http://127.0.0.1:" + str(sock.getsockname()[1])
        server = uvicorn.Server(uvicorn.Config(app, log_level="error", lifespan="off"))
        thread = threading.Thread(target=server.run, kwargs={"sockets":[sock]}, daemon=True)
        thread.start()
        stack.callback(thread.join, 5)
        stack.callback(setattr,server,"should_exit",True)
        for _ in range(100):
            if server.started:
                break
            time.sleep(.05)
        assert server.started
        pw = stack.enter_context(sync_playwright())
        browser = pw.chromium.launch(channel="msedge", headless=True, chromium_sandbox=True)
        stack.callback(browser.close)
        page = browser.new_page(viewport={"width":390,"height":844},locale="zh-CN")
        page.route("https://**",lambda route:route.abort())
        phones, snapshots, heavy = [], [], []
        def watch_phone(ws):
            phones.append(ws)
            ws.on_message(lambda msg: ws.send('{"type":"pong"}') if msg=="ping" else None)
            ws.send('{"type":"hello","heartbeat":true}')
        page.route_web_socket("**/ws/events*",watch_phone)
        def record_request(req):
            if "/api/runs/mobile?" in req.url:
                snapshots.append(req.url)
            if "/api/workflows" in req.url:
                heavy.append(req.url)
        page.on("request",record_request)
        page.add_init_script("localStorage.setItem('autoforge_mobile_pin','123456')")
        page.set_default_timeout(8500)
        errors=[]
        page.on("pageerror",lambda err:errors.append(str(err)))
        def click(label):
            page.get_by_role("button",name=label,exact=True).first.click()
        def connect(label="连接电脑"):
            click(label)
            try:
                page.get_by_role("button",name="精细拖动",exact=True).wait_for(timeout=18000)
            except Exception:
                print(page.locator("body").inner_text()[:650],errors)
                raise
            page.wait_for_timeout(350)
            assert remote.access.busy
        def wait_closed():
            for _ in range(60):
                if not remote.access.busy:
                    break
                page.wait_for_timeout(100)
            assert not remote.access.busy and not runner._remote_end
        page.route("**/runs/mobile?view=approvals",lambda route:route.abort(),times=1)
        page.goto(base+"/mobile")
        def grant(action):
            response=page.request.post(base+"/api/remote/local",data={"action":action,"keyboard":True},
                                       headers={"X-Runfold-Local":"studio","Origin":base})
            assert response.ok, response.text()
            return response.json()
        code=grant("pair")["code"]
        def preview(name):
            if os.getenv("RUNFOLD_TEST_PREVIEW"):
                page.screenshot(path=str(Path(os.environ["RUNFOLD_TEST_PREVIEW"])/(name+".png")))
        page.get_by_text("远程桌面",exact=True).wait_for()
        page.locator(".rf-link-warning").get_by_text("暂未连上电脑",exact=False).wait_for()
        click("重试")
        page.get_by_text("电脑在线",exact=False).first.wait_for()
        page.wait_for_timeout(250)
        before=len(snapshots)
        assert before and phones and not heavy
        for _ in range(30):
            phones[-1].send('{"type":"queue_updated","data":{}}')
        page.wait_for_timeout(800)
        requests=len(snapshots)-before
        assert 1<=requests<=2, snapshots
        print("Syncs after 30 events:", requests)
        # Simulate a late HTTP result despite cancellation. It must never
        # replace the snapshot of the tab we switched to.
        page.evaluate("""() => {
          const fetch0=window.fetch
          window.restoreFetch=()=>{window.fetch=fetch0}
          window.fetch=(url,init)=>String(url).includes('/runs/mobile?view=workers')
            ? new Promise(resolve=>{window.releaseOld=()=>resolve(Response.json({
                stats:{active_runs:[{run_id:'late',workflow_name:'expired',lane:'exclusive_desktop'}]},
                workflows:[]
              }))}) : fetch0(url,init)
        }""")
        click("工作站")
        page.wait_for_function("!!window.releaseOld")
        with page.expect_response("**/runs/mobile?view=approvals"):
            click("协助")
        page.evaluate("window.releaseOld(); window.restoreFetch()")
        page.wait_for_timeout(250)
        assert page.get_by_text("申请接管",exact=True).count()==0
        assert not heavy
        page.locator("nav").get_by_text("数据池",exact=True).click()
        page.get_by_text("测试池",exact=True).click()
        page.get_by_text("批次 1",exact=True).wait_for()
        click("下一页")
        page.get_by_text("批次 2",exact=True).wait_for()
        assert "pool_page=2" in snapshots[-1]
        click("工作站")
        # Delay only the write acknowledgment. The desktop must receive
        # one run request even if the user taps again before confirmation.
        page.evaluate("""() => {
          const fetch0=window.fetch
          window.posts=0
          window.fetch=(url,init)=>String(url).endsWith('/workflows/sample/run')
            ? new Promise(resolve=>{window.posts++;window.ack=()=>resolve(Response.json({run_id:'one'}))})
            : fetch0(url,init)
        }""")
        start=page.get_by_role("button",name="启动",exact=True).first
        start.wait_for()
        start.evaluate("el=>{el.click();el.click()}")
        page.get_by_text("提交中…",exact=True).wait_for()
        assert page.evaluate("window.posts")==1
        page.evaluate("window.ack();window.restoreFetch()")
        start.wait_for()
        click("协助")
        page.get_by_text("主动控制",exact=True).first.wait_for()
        # Background events are reconciled on foreground entry without
        # continuously downloading snapshots in a hidden WebView.
        page.evaluate("""() => {
          Object.defineProperty(document,'hidden',{configurable:true,value:true})
          document.dispatchEvent(new Event('visibilitychange'))
        }""")
        before=len(snapshots)
        phones[-1].send('{"type":"queue_updated","data":{}}')
        page.wait_for_timeout(350)
        assert len(snapshots)==before
        with page.expect_response("**/runs/mobile?view=approvals"):
            page.evaluate("delete document.hidden;document.dispatchEvent(new Event('visibilitychange'))")
        print("Pagination, late response, background resume and duplicate tap checks passed")
        page.context.set_offline(True)
        page.locator(".rf-link-warning").get_by_text("网络已断开",exact=False).wait_for()
        before=len(snapshots)
        pending=ActiveRunHandle("lost","wf","离线期间收到的任务")
        runner._active_runs["lost"]=pending
        runner._desktop_run_id="lost"
        page.wait_for_timeout(300)
        assert len(snapshots)==before
        page.context.set_offline(False)
        page.get_by_text("申请接管",exact=True).first.wait_for()
        runner._active_runs.pop("lost")
        runner._desktop_run_id=""
        phones[-1].send('{"type":"sync_required"}')
        page.get_by_text("主动控制",exact=True).first.wait_for()
        preview('inbox')
        for width,height in [(320,640),(844,390),(390,844)]:
            page.set_viewport_size({"width":width,"height":height})
            assert page.locator(".companion > main").evaluate("el=>el.scrollWidth<=el.clientWidth+1")
        page.route("**/api/remote/device",lambda route:route.abort(),times=1)
        page.get_by_text("远程桌面",exact=True).first.click()
        page.get_by_text("暂时无法获取电脑状态",exact=True).wait_for()
        with page.expect_response("**/api/remote/device"):
            click("重新检测")
        page.get_by_text("暂时无法获取电脑状态",exact=True).wait_for(state="hidden")
        preview('connect')
        page.set_viewport_size({"width":844,"height":390})
        preview('connect-wide')
        page.set_viewport_size({"width":390,"height":844})
        import cv2
        qr = cv2.QRCodeEncoder_create().encode("RFD1:"+code)
        pixels = cv2.resize(qr,None,fx=8,fy=8,interpolation=cv2.INTER_NEAREST)
        page.evaluate("Object.defineProperty(navigator,'mediaDevices',{value:undefined})")
        click("扫码填入")
        page.locator('input[type=file]').last.set_input_files({"name":"desktop.png","mimeType":"image/png",
            "buffer":cv2.imencode(".png",pixels)[1].tobytes()})
        page.get_by_text("已识别授权码",exact=False).wait_for()
        assert page.get_by_label("一次性配对码").input_value()==code
        click("仅配对，暂不连接")
        page.get_by_text("本机已绑定",exact=False).wait_for()
        assert not remote.access.busy
        preview('bound')
        connect()
        assert remote.access.status()["paired"]
        grant("disconnect")
        wait_closed()
        job=ActiveRunHandle("pause", "wf", "运行中的流程")
        runner._active_runs["pause"]=job
        runner._desktop_run_id="pause"
        page.reload()
        page.get_by_text("申请接管",exact=True).first.click()
        click("申请暂停流程")
        page.get_by_text("已申请接管，等待当前动作结束",exact=False).wait_for()
        assert job.manual_assist and not remote.access.busy
        runner._active_runs.pop("pause")
        runner._desktop_run_id=""
        page.reload()
        page.get_by_text("远程桌面",exact=True).first.click()
        page.get_by_text("本机已绑定",exact=False).wait_for()
        connect()
        for width,height in [(320,660),(844,390),(390,844)]:
            page.set_viewport_size({"width":width,"height":height})
            page.wait_for_timeout(150)
            assert page.locator(".rf-remote").evaluate("el=>el.scrollWidth <= el.clientWidth+1 && el.scrollHeight<=el.clientHeight+1")
            if width==844:
                preview("connected-wide")
        box=page.locator(".rf-remote-picture").bounding_box()
        preview('connected')
        click("键盘")
        page.get_by_placeholder("在电脑当前焦点输入").fill("文A")
        click("输入")
        page.wait_for_timeout(200)
        assert fake._send_unicode_char.call_count==2
        click("键盘")
        x,y=box["x"],box["y"]+box["height"]/2
        page.mouse.move(x+box["width"]*.25,y)
        page.mouse.down()
        page.mouse.move(x+box["width"]*.75,y,steps=10)
        page.mouse.up()
        page.wait_for_timeout(400)
        assert fake.mouse_down.call_count==fake.mouse_up.call_count==1, fake.mock_calls
        assert abs(fake.move_to.call_args.args[0]-479)<3, fake.mock_calls
        # Keep real WebRTC data channels, replacing only the measurements.
        page.evaluate("""() => {
          window.rtt=.24
          window.sample=0
          window.lost=0
          RTCPeerConnection.prototype.getStats=async()=>new Map([
            ['pair',{id:'pair',type:'candidate-pair',state:'succeeded',nominated:true,
                currentRoundTripTime:window.rtt,localCandidateId:'a',remoteCandidateId:'b'}],
            ['a',{candidateType:'relay'}],['b',{candidateType:'host'}],
            ['v',{id:'v',type:'inbound-rtp',kind:'video',framesPerSecond:16,
               packetsReceived:100*++window.sample,packetsLost:window.lost,jitter:.01}]
          ])
        }""")
        def profile(name):
            for _ in range(95):
                if remote.access.session and remote.access.session.track.profile==name:
                    return
                page.wait_for_timeout(100)
            raise AssertionError((name,page.locator(".rf-remote-head").inner_text()))
        profile("balanced")
        click("精细拖动")
        page.locator(".rf-remote-pad").hover()
        page.mouse.down()
        page.wait_for_timeout(300)
        assert fake.mouse_down.call_count==2
        page.evaluate("window.rtt=.06;window.lost=25")
        page.wait_for_timeout(1900)
        assert remote.access.session.track.profile=="balanced" and fake.mouse_up.call_count==1
        page.mouse.up()
        profile("economy")
        assert fake.mouse_up.call_count==2
        profile("balanced")
        profile("clear")
        print("Real RTC profile changes passed with simulated RTT, packet loss and recovery")
        page.locator(".rf-remote-pad").hover()
        page.mouse.down()
        page.wait_for_timeout(250)
        page.locator(".rf-remote-picture video").evaluate("el=>el.pause()")
        page.get_by_text("画面已过期，暂停输入").wait_for()
        assert page.get_by_role("button",name="左键",exact=True).is_disabled()
        page.locator(".rf-remote-picture video").evaluate("el=>el.play()")
        page.get_by_text("画面已过期，暂停输入").wait_for(state="hidden")
        page.mouse.up()
        page.wait_for_timeout(250)
        assert fake.mouse_down.call_count==fake.mouse_up.call_count==3, fake.mock_calls
        page.locator(".rf-remote-pad").hover()
        page.mouse.down()
        page.wait_for_timeout(300)
        assert fake.mouse_down.call_count==4
        page.context.set_offline(True)
        wait_closed()
        page.mouse.up()
        assert fake.mouse_up.call_count==4
        page.context.set_offline(False)
        page.get_by_role("button",name="重新连接",exact=True).wait_for()
        page.wait_for_timeout(500)
        assert not remote.access.busy and fake.mouse_down.call_count==4
        connect("重新连接")
        click("精细拖动")
        page.locator(".rf-remote-pad").hover()
        page.mouse.down()
        page.wait_for_timeout(300)
        assert fake.mouse_down.call_count==5
        grant("revoke")
        wait_closed()
        page.mouse.up()
        assert fake.mouse_up.call_count==5
        page.reload()
        click("扫一扫")
        page.locator('input[type=file]').last.set_input_files({"name":"desktop.png","mimeType":"image/png",
            "buffer":cv2.imencode(".png",pixels)[1].tobytes()})
        page.get_by_text("已识别授权码",exact=False).wait_for()
        assert page.get_by_label("一次性配对码").input_value()==code and not remote.access.busy
        click("断开并关闭")
        handle=ActiveRunHandle("run","wf","测试")
        handle.assistance={"id":"ticket","message":"需要协助","retry":False,"expires_at":time.time()+180}
        runner._active_runs["run"]=handle
        runner._desktop_run_id="run"
        page.reload()
        page.get_by_role("button",name="远程接管",exact=True).wait_for()
        preview("assistance")
        page.get_by_role("button",name="远程接管",exact=True).click()
        page.get_by_label("一次性配对码").fill(grant("pair")["code"])
        connect()
        assert not runner.request_recheck("run","ticket",False)
        click("交还并复查")
        wait_closed()
        page.wait_for_timeout(400)
        assert handle.assist_check.is_set()
        assert not errors, errors
        print("Remote desktop, drag, revoke, assist and recheck passed")


if __name__ == "__main__":
    check()
