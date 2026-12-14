import time
import unittest
import tempfile
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api import remote
from app.core.assistance import matches, observe
from app.core.remote import DesktopAccess, Pointer, signature
from app.core.runner import ActiveRunHandle, StopRequestedError, WorkflowRunner
from app.core.web_engine import WebAccessRestricted
from app.models import ScreenCondition, WorkflowSettings, WorkflowStep


class WorkflowAssistance(unittest.TestCase):
    def setUp(self):
        self.runner = WorkflowRunner()
        self.h = ActiveRunHandle("run", "workflow", "示例")
        self.runner._active_runs["run"] = self.h
        self.runner._desktop_run_id = "run"
        self.ctx = Mock(vars={}, _loop_frames=[])
        self.events = self.enterContext(patch("app.core.runner.broadcaster.emit"))
        self.notify = self.enterContext(patch("app.core.runner.approval_manager.notify_assistance"))
        self.execute = self.enterContext(patch.object(self.runner, "_execute_step_core"))
        self.detect = self.enterContext(patch("app.core.runner.observe"))
        self.step = WorkflowStep(type="mouse_click", retry_count=5, params={
            "completion_check": {"kind":"window", "value":"工作区", "timeout_sec":0}})
        self.next = WorkflowStep(type="log_message")

    def run_steps(self, **kw):
        return self.runner._run_steps_list([self.step, self.next], self.ctx,
            WorkflowSettings(**kw), self.h, Mock(), depth=1)

    def recheck(self, _timeout):
        ticket = self.h.assistance
        self.assertTrue(self.h.step_progress()["paused"])
        self.assertFalse(self.runner.resume_run("run"))
        self.assertFalse(self.runner.step_over_run("run"))
        self.assertFalse(self.runner.takeover_record_run("run"))
        self.assertFalse(self.runner.request_recheck("run", "wrong", False))
        self.assertFalse(self.runner.request_recheck("run", ticket["id"], not ticket["retry"]))
        self.assertTrue(self.runner.request_recheck("run", ticket["id"], ticket["retry"]))
        self.assertFalse(self.runner.request_recheck("run", ticket["id"], ticket["retry"]))
        return True

    def test_direct_completion_is_stable_and_silent(self):
        self.detect.return_value = "ready"
        self.assertEqual(self.run_steps(), 2)
        self.assertEqual(self.detect.call_count, 2)
        self.assertNotIn("assist_created", [e.args[0] for e in self.events.call_args_list])

    def test_late_popup_and_premature_handback_do_not_repeat_submit(self):
        self.detect.side_effect = ["ready","blocked","blocked","ready","ready","ready","ready"]
        tickets = []
        def answer(timeout):
            if tickets:
                self.assertFalse(self.runner.request_recheck("run", tickets[-1], False))
            tickets.append(self.h.assistance["id"])
            return self.recheck(timeout)
        with patch.object(self.h.assist_check, "wait", side_effect=answer) as wait:
            self.assertEqual(self.run_steps(interruption_rules=[{"kind":"window","value":"提示"}]),2)
        self.assertEqual(wait.call_count,2)
        self.assertEqual(len(set(tickets)), 2)
        self.assertEqual([c.args[0] for c in self.execute.call_args_list],[self.step,self.next])
        self.assertIsNone(self.h.assistance)
        self.assertEqual([e.args[0] for e in self.events.call_args_list].count("assist_created"),1)
        self.notify.assert_called_once()

    def test_popup_interrupting_a_step_preempts_retry(self):
        self.step.params.clear()
        self.execute.side_effect = [TimeoutError(),None,None]
        self.detect.side_effect = ["ready","blocked","blocked"]+["ready"]*6
        def verify(timeout):
            self.assertTrue(self.h.assistance["retry"])
            self.execute.assert_called_once()
            return self.recheck(timeout)
        with patch.object(self.h.assist_check,"wait",side_effect=verify):
            self.run_steps(interruption_rules=[{"kind":"window","value":"提示"}])
        self.notify.assert_called_once()

    def test_uncertain_submit_requires_check_even_on_error(self):
        self.execute.side_effect = [TimeoutError(), None]
        self.detect.return_value = "ready"
        with patch.object(self.h.assist_check, "wait", side_effect=self.recheck) as wait:
            self.assertEqual(self.run_steps(),2)
        wait.assert_called_once()
        self.assertEqual(self.execute.call_count, 2)

    def test_unknown_error_requires_explicit_retry(self):
        self.step.params.clear()
        self.execute.side_effect = [TimeoutError(), None, None]
        self.detect.return_value = "ready"
        with patch.object(self.h.assist_check, "wait", side_effect=self.recheck) as wait:
            self.assertEqual(self.run_steps(assist_on_error=True),2)
        wait.assert_called_once()
        self.assertEqual(self.execute.call_count, 3)

    def test_manual_handover_before_input(self):
        self.assertTrue(self.runner.request_assist("run"))
        self.detect.return_value = "ready"
        def recheck(timeout):
            self.execute.assert_not_called()
            return self.recheck(timeout)
        with patch.object(self.h.assist_check, "wait", side_effect=recheck) as wait:
            self.run_steps()
        wait.assert_called_once()

    def test_invalid_condition_cannot_execute(self):
        self.step.params["completion_check"]["value"]=" "
        with self.assertRaises(StopRequestedError):
            self.run_steps()
        self.execute.assert_not_called()

    def test_lease_and_cancellation(self):
        self.detect.return_value = "blocked"
        done = Mock()
        def interrupt(_timeout):
            ticket=self.h.assistance["id"]
            self.runner.claim_remote("run", ticket, done)
            with self.assertRaises(RuntimeError):
                self.runner.claim_remote("run", ticket, Mock())
            self.assertFalse(self.runner.request_recheck("run", ticket, False))
            self.runner.stop_run("run")
            return False
        with patch.object(self.h.assist_check, "wait", side_effect=interrupt):
            with self.assertRaises(StopRequestedError):
                self.run_steps(interruption_rules=[{"kind":"window","value":"提示"}])
        self.assertTrue(done.called)
        self.execute.assert_not_called()
        self.assertIsNone(self.h.assistance)

    def test_timeout_ignores_continue_policy(self):
        self.step.on_error = "continue"
        self.detect.return_value = "pending"
        with patch("app.core.runner.time.monotonic",side_effect=[1,1,12]), patch.object(self.h.assist_check,"wait",return_value=False):
            with self.assertRaisesRegex(StopRequestedError,"超时"):
                self.run_steps(assist_timeout_sec=10)
        self.execute.assert_called_once()

    def test_answered_workflow_never_times_out_under_control(self):
        self.detect.side_effect = ["pending","ready","ready"]
        done = Mock()
        clock = self.enterContext(patch("app.core.runner.time.monotonic",return_value=1))
        def wait(_timeout):
            ticket = self.h.assistance
            if clock.return_value == 1:
                self.runner.claim_remote("run", ticket["id"], done, direct=False)
                clock.return_value = 86401
                self.assertIsNone(ticket["expires_at"])
                return False
            self.runner.release_remote(done)
            return self.recheck(_timeout)
        with patch.object(self.h.assist_check,"wait",side_effect=wait):
            self.assertEqual(self.run_steps(assist_timeout_sec=10),2)
        self.assertEqual(self.execute.call_count,2)
        done.assert_not_called()

    def test_unlimited_response_and_manual_permission(self):
        self.assertTrue(self.runner.request_assist("run"))
        self.detect.return_value="ready"
        def wait(_timeout):
            ticket = self.h.assistance
            self.assertIsNone(ticket["expires_at"])
            with self.assertRaisesRegex(RuntimeError,"主动控制"):
                self.runner.claim_remote("run",ticket["id"],Mock(),direct=False)
            return self.recheck(_timeout)
        with patch.object(self.h.assist_check,"wait",side_effect=wait) as waiting:
            self.assertEqual(self.run_steps(assist_timeout_sec=0),2)
        waiting.assert_called_once()

    def test_access_restriction_still_terminates(self):
        self.execute.side_effect = WebAccessRestricted(429)
        with self.assertRaises(WebAccessRestricted):
            self.run_steps(assist_on_error=True)
        self.execute.assert_called_once()
        self.detect.assert_not_called()

    def test_hidden_nodes_and_minimized_windows(self):
        page = self.ctx.web._page
        page.is_closed.return_value=False
        locator=page.get_by_text.return_value
        locator.count.return_value=1
        locator.nth.return_value.is_visible.return_value=False
        rule=ScreenCondition(kind="web_text",value="提示")
        self.assertFalse(matches(self.ctx,rule))
        locator.nth.return_value.is_visible.return_value=True
        self.assertEqual(observe(self.ctx,[rule],rule),"blocked")
        with patch("app.core.assistance.list_windows",return_value=[{"minimized":True,"title":"工作区"}]):
            self.assertFalse(matches(self.ctx,ScreenCondition(kind="window",value="工作区")))


class RemoteTests(unittest.TestCase):
    def test_share_indicator_provides_local_exit(self):
        import gc
        import tkinter as tk
        from app.core import overlay_ui
        # Tcl objects must be collected on this thread before the next
        # TestClient starts a worker that can trigger cyclic GC.
        self.addCleanup(gc.collect)
        root = tk.Tk()
        root.withdraw()
        self.enterContext(patch.object(tk, "Tk", return_value=root))
        self.enterContext(patch.object(overlay_ui, "ensure_dpi_aware"))
        self.enterContext(patch.object(overlay_ui, "_apply_google_light_glass"))
        self.enterContext(patch.object(overlay_ui, "_hud_stream", return_value=[]))
        def inspect():
            controls = [c.cget("text") for c in root.winfo_children()]
            self.assertIn("断开并撤销",controls)
            self.assertTrue(any("主屏幕" in text for text in controls))
        self.enterContext(patch.object(root,"mainloop",side_effect=inspect))
        self.enterContext(patch.object(root,"after"))
        overlay_ui.main_hud_light("远程桌面","http://127.0.0.1","remote-desktop")

    def test_signed_session_single_use_and_revocation(self):
        access=DesktopAccess()
        code=access.enable()
        pairing=access.challenge()
        client="a"*64
        key=signature(code,pairing,"device",client)
        access.pair(pairing,client,signature(code,pairing,"pair",client))
        self.assertFalse(access.valid(code))
        with self.assertRaises(PermissionError):
            access.pair(pairing,client,signature(code,pairing,"pair",client))
        access._expires = 0
        self.assertTrue(access.valid(key))
        nonce=access.challenge()
        proof=signature(key,nonce,"offer","original")
        self.assertEqual(access.verify(nonce,proof,"offer","original"),key)
        with self.assertRaises(PermissionError):
            access.verify(nonce,proof,"offer","original")
        nonce=access.challenge()
        with self.assertRaises(PermissionError):
            access.verify(nonce,signature(key,nonce,"offer","original"),"offer","modified")
        access.revoke()
        self.assertFalse(access.valid(key))
        with self.assertRaises(PermissionError):
            access.challenge()

    def test_pairing_survives_restart_and_revocation_is_durable(self):
        path = Path(self.enterContext(tempfile.TemporaryDirectory())) / "device"
        access = DesktopAccess(path)
        code = access.enable(keyboard=True,direct=False)
        nonce, client = access.challenge(), "a"*64
        with self.assertRaises(PermissionError):
            access.verify(nonce,signature(code,nonce,"ice"),"ice")
        nonce = access.challenge()
        binding,_ = access.pair(nonce,client,signature(code,nonce,"pair",client))
        key = signature(code,nonce,"device",client)
        self.assertNotIn(key,path.read_text())
        restarted = DesktopAccess(path)
        self.assertTrue(restarted.valid(key))
        self.assertEqual(restarted.binding,binding)
        self.assertFalse(restarted.direct)
        self.assertTrue(restarted.keyboard)
        self.assertFalse(restarted.shortcuts)
        restarted.revoke()
        self.assertFalse(DesktopAccess(path).valid(key))

    def test_keyboard_extension_requires_a_new_local_grant(self):
        path = Path(self.enterContext(tempfile.TemporaryDirectory())) / "device"
        access = DesktopAccess(path)
        access.enable(shortcuts=True)
        self.assertFalse(access.status()["shortcuts"])
        code = access.enable(keyboard=True, shortcuts=True)
        nonce, client = access.challenge(), "a"*64
        access.pair(nonce,client,signature(code,nonce,"pair",client))
        self.assertTrue(DesktopAccess(path).shortcuts)
        access.revoke()
        self.assertFalse(access.shortcuts)

    def test_invite_defaults_and_local_permission_changes_preserve_identity(self):
        path = Path(self.enterContext(tempfile.TemporaryDirectory())) / "device"
        access = DesktopAccess(path)
        config = SimpleNamespace(mobile_pin="")
        self.enterContext(patch.object(remote, "access", access))
        self.enterContext(patch.object(remote.db, "get_global_config", return_value=config))
        save = self.enterContext(patch.object(remote.db, "save_global_config"))
        invite = remote.grant(remote.Grant(action="invite"))
        self.assertFalse(invite["clipboard"])
        save.assert_called_once_with(config)
        self.assertTrue(config.mobile_pin and invite["keyboard"] and invite["shortcuts"] and invite["direct"])
        nonce, client = access.challenge(), "b"*64
        code = invite["code"]
        binding, _ = access.pair(nonce,client,signature(code,nonce,"pair",client))
        self.assertEqual(binding, signature(code,nonce,"binding",client)[:32])
        key = signature(code, nonce, "device", client)
        with self.assertRaises(RuntimeError):
            access.permissions("other",False,False,False)
        access.session = Mock()
        with self.assertRaises(RuntimeError):
            access.permissions(binding,False,False,False)
        access.session = None
        remote.grant(remote.Grant(action="permissions", binding=binding, direct=False, keyboard=False,
                                  shortcuts=True, clipboard=True))
        restored = DesktopAccess(path)
        self.assertTrue(restored.valid(key))
        self.assertEqual(restored.binding, binding)
        self.assertFalse(restored.keyboard or restored.shortcuts or restored.direct)
        self.assertTrue(restored.clipboard)
        access.revoke()
        self.assertFalse(access.clipboard)
        legacy = remote.grant(remote.Grant(action="pair"))
        self.assertFalse(legacy["keyboard"] or legacy["shortcuts"])

    def test_resume_binds_the_previous_session_and_cannot_undo_local_disconnect(self):
        access = DesktopAccess()
        self.enterContext(patch.object(remote, "access", access))
        code = access.enable()
        nonce, client = access.challenge(), "b"*64
        access.pair(nonce, client, signature(code, nonce, "pair", client))
        key = signature(code, nonce, "device", client)
        previous = access.resume_id = nonce
        nonce = access.challenge()
        req = remote.StreamRequest(nonce=nonce, resume=previous,
                                   proof=signature(key, nonce, "stream", "", "", "resume", previous))
        with self.assertRaises(remote.HTTPException):
            req.model_copy(update={"resume": ""}).verify_claim("stream")
        nonce = access.challenge()
        req = req.model_copy(update={"nonce": nonce,
            "proof": signature(key, nonce, "stream", "", "", "resume", previous)})
        self.assertEqual(req.verify_claim("stream"), key)
        access.session = Mock()
        with self.assertRaises(remote.HTTPException) as busy:
            remote.claim(req, key, "", [])
        self.assertEqual(busy.exception.status_code, 423)
        access.disconnect()
        access.session = None
        with self.assertRaises(remote.HTTPException) as ended:
            remote.claim(req, key, "", [])
        self.assertEqual(ended.exception.status_code, 409)

    def test_stream_requires_signed_session_and_rejects_damaged_or_repeated_input(self):
        from app.core import remote_stream
        import json
        from cryptography.hazmat.primitives.ciphers.aead import AESGCM
        session = Mock(key="a"*64,nonce="b"*32)
        session.closed.is_set.return_value=False
        valid = self.enterContext(patch.object(remote_stream.access,"valid",return_value=True))
        stream = remote_stream.DesktopStream(session)
        iv = (1).to_bytes(12, "big")
        message = {"op":"chord","modifiers":["ctrl"],"key":"c"}
        key = bytes.fromhex(signature(session.key, session.nonce, "inputs"))
        packet = iv + AESGCM(key).encrypt(iv,json.dumps([message]).encode(),None)
        with self.assertRaises(PermissionError):
            stream.receive(packet[:-1]+bytes([packet[-1]^1]))
        self.assertFalse(session.receive.called)
        stream.receive(packet)
        with self.assertRaises(PermissionError):
            stream.receive(packet)
        with self.assertRaises(PermissionError):
            stream.receive(b"bad")
        valid.return_value=False
        with self.assertRaises(PermissionError):
            stream.receive(packet)
        session.receive.assert_called_once_with(message,False)

    def test_drag_timeout_releases_without_reviving_a_stale_gesture(self):
        engine = Mock()
        p = Pointer(100,100,engine)
        def send(op,seq,gesture):
            p.apply(dict(op=op,seq=seq,gesture=gesture,x=.5,y=.25),moves=op=="move")
        send("down",1,1)
        self.assertTrue(p.expire(time.monotonic()+1))
        send("move",2,1)
        send("up",3,1)
        send("down",4,1)
        engine.mouse_down.assert_called_once_with("left")
        engine.mouse_up.assert_called_once_with("left")
        send("down",5,2)
        send("up",6,2)
        self.assertEqual(engine.mouse_down.call_count,2)
        self.assertEqual(engine.mouse_up.call_count,2)

    def test_text_is_scoped_bounded_and_applied_once(self):
        engine = Mock()
        msg = dict(op="text", text="文A😀", seq=1, gesture=0)
        self.assertFalse(Pointer(100,100,engine).reserve_text(msg))
        p = Pointer(100,100,engine,keyboard=True)
        self.assertTrue(p.reserve_text(msg))
        self.assertFalse(p.reserve_text(msg))
        self.assertFalse(p.reserve_text(dict(msg,seq=2,text="a"*129)))
        self.assertFalse(p.reserve_text(dict(msg,seq=3,text="a\n")))
        self.assertFalse(p.reserve_text(dict(msg,seq=4,mode="paste")))
        self.assertFalse(p.reserve_text(dict(msg,seq=5,mode="other")))

    def test_chords_are_atomic_scoped_and_validated(self):
        engine = Mock()
        msg = dict(op="chord", modifiers=["ctrl","shift"], key="a", seq=1, gesture=0)
        Pointer(640,360,engine,keyboard=True).apply(msg)
        Pointer(640,360,engine,shortcuts=True).apply(msg)
        self.assertFalse(engine.mock_calls)
        p = Pointer(640,360,engine,keyboard=True,shortcuts=True)
        p.apply(msg)
        p.apply(msg)
        self.assertEqual([(c[0],c.args[0]) for c in engine.mock_calls],
                         [("key_down",k) for k in ("ctrl","shift","a")] +
                         [("key_up",k) for k in ("a","shift","ctrl")])
        engine.reset_mock()
        for seq,(mods,key) in enumerate([(["alt","alt"],"tab"), (["bad"],"a"), ("win","x"),
                                          ([{}],"a"), (["ctrl"],"Enter"), ([],"ctrl"), ([],None)],2):
            p.apply(dict(msg,seq=seq,modifiers=mods,key=key))
        self.assertFalse(engine.mock_calls)
        engine.key_down.side_effect = [None, None, RuntimeError("lost input")]
        with self.assertRaises(RuntimeError):
            p.apply(dict(msg,seq=10))
        self.assertEqual([c.args for c in engine.key_up.call_args_list],[("shift",),("ctrl",)])

    def test_middle_click_not_replayed_or_sent_during_drag(self):
        engine = Mock()
        p = Pointer(640,360,engine)
        sample = dict(op="middle",seq=1,gesture=1,x=.5,y=.5)
        p.apply(sample)
        p.apply(sample)
        engine.mouse_down.assert_called_once_with("middle")
        engine.mouse_up.assert_called_once_with("middle")
        self.assertFalse(p.held)
        p.apply(dict(sample,op="down",seq=2,gesture=2))
        p.apply(dict(sample,seq=3,gesture=3))
        self.assertEqual(p.held,"left")
        p.close()
        self.assertEqual(engine.mouse_down.call_count,2)

    def test_expired_pairing_cannot_bind(self):
        access = DesktopAccess()
        code = access.enable()
        nonce, client = access.challenge(), "b"*64
        access._expires = 0
        with self.assertRaises(PermissionError):
            access.pair(nonce,client,signature(code,nonce,"pair",client))
        self.assertFalse(access.status()["paired"])

    def test_local_management_denies_proxies_and_cross_origin(self):
        app=FastAPI()
        app.include_router(remote.router)
        headers={"x-runfold-local":"studio"}
        with TestClient(app,base_url="http://127.0.0.1",client=("127.0.0.1",9876)) as client:
            self.assertEqual(client.get("/api/remote/local",headers=headers).status_code,200)
            for extra in ({"origin":"https://example.org"},{"x-forwarded-for":"localhost"},{"x-runfold-relayed":"1"}):
                self.assertEqual(client.post("/api/remote/local",headers={**headers,**extra},json={"action":"pair"}).status_code,403)
            with patch.object(remote.db,"get_global_config",return_value=SimpleNamespace(mobile_pin="")):
                self.assertEqual(client.post("/api/remote/challenge").status_code,403)

    def test_input_order_and_endpoint(self):
        engine=Mock()
        p=Pointer(640,360,engine)
        def event(op,seq,x=1):
            p.apply(dict(op=op,gesture=1,seq=seq,x=x,y=0),moves=op=="move")
        event("move",2)
        engine.move_to.assert_not_called()
        event("down",1,0)
        event("move",5,.4)
        event("move",4)
        event("up",6)
        event("move",7)
        event("down",8)
        self.assertEqual(engine.move_to.call_count,3)
        self.assertEqual(engine.move_to.call_args.args,(639,0))
        engine.mouse_up.assert_called_once()
        engine.mouse_down.assert_called_once()

    def test_touchpad_hover_cannot_cancel_click_or_move_held_pointer(self):
        p = Pointer(101,101,Mock())
        def event(op, seq, x):
            p.apply(dict(op=op,seq=seq,gesture=1,x=x,y=.5),moves=op=="hover")
        event("hover",4,.4)
        event("hover",3,.3)
        p.engine.move_to.assert_called_once_with(40,50)
        event("down",1,.1)
        event("hover",5,.5)
        event("position",6,.6)
        self.assertEqual(p.engine.move_to.call_args.args,(10,50))
        event("up",2,.1)
        event("position",7,.7)
        event("hover",5,.5)
        self.assertEqual(p.engine.move_to.call_args.args,(70,50))
        p.engine.mouse_down.assert_called_once_with("left")
        p.engine.mouse_up.assert_called_once_with("left")

    def test_hold_may_arrive_after_motion_but_cannot_be_replayed(self):
        p = Pointer(100, 100, Mock())
        with patch("app.core.remote.time.monotonic", return_value=10):
            p.apply(dict(op="down", seq=1, gesture=2, x=.5, y=.5))
        p.apply(dict(op="move", seq=5, gesture=2, x=.7, y=.5), moves=True)
        hold = dict(op="hold", seq=4, gesture=2)
        with patch("app.core.remote.time.monotonic", return_value=10.6):
            p.apply(hold)
        self.assertFalse(p.expire(11))
        p.apply(hold)
        self.assertTrue(p.expire(11.5))
        p.engine.mouse_up.assert_called_once_with("left")

    def test_late_release_does_not_move_or_release_new_drag(self):
        p = Pointer(100, 100, Mock())
        p.apply(dict(op="down", seq=5, gesture=2, x=.5, y=.5))
        p.release_late(dict(op="up", gesture=1))
        p.release_late(dict(op="move", gesture=2))
        p.engine.mouse_up.assert_not_called()
        p.release_late(dict(op="up", gesture=2, x=1, y=1))
        p.apply(dict(op="move", seq=6, gesture=2, x=1, y=1), moves=True)
        p.close()
        p.engine.move_to.assert_called_once_with(50, 50)
        p.engine.mouse_up.assert_called_once_with("left")

    def test_stream_profile_waits_for_mouse_up_and_supports_old_clients(self):
        from app.core.remote_media import DesktopVideo
        p = Pointer(100, 100, Mock())
        track = DesktopVideo(Mock(pointer=p))
        p.apply(dict(op="down", seq=1, gesture=2, x=.5, y=.5))
        track.adapt({"profile":"economy"})
        self.assertEqual((track.limit, track.fps), (1920, 24))
        p.apply(dict(op="up", seq=2, gesture=2, x=.5, y=.5))
        track.adapt({"profile":"economy"})
        self.assertEqual((track.limit, track.fps), (960, 12))
        track.adapt({"low":True})
        self.assertEqual((track.limit, track.fps), (1440, 16))
        track.adapt({"profile":[], "low":False})
        self.assertEqual((track.limit, track.fps), (1920, 24))

    def test_expired_drag_and_default_keyboard_deny(self):
        engine=Mock()
        p=Pointer(100,100,engine)
        p.apply(dict(op="key",key="enter",gesture=0,seq=1))
        engine.key_down.assert_not_called()
        p.apply(dict(op="down",seq=2,gesture=1,x=.5,y=.5))
        self.assertTrue(p.expire(time.monotonic()+1))
        p.close()
        p.apply(dict(op="down",seq=3,gesture=2,x=.5,y=.5))
        engine.mouse_down.assert_called_once()
        engine.mouse_up.assert_called_once()


class DesktopStreamTests(unittest.IsolatedAsyncioTestCase):
    async def test_slow_socket_waits_for_ack_then_pipelines_only_two_ordered_updates(self):
        import asyncio
        import json
        from app.core import remote_stream

        session = Mock(key="a"*64, nonce="b"*32, idle=False, pool=None, loop=asyncio.get_running_loop())
        session.closed.is_set.return_value = False
        session.track.profile = "balanced"
        session.sample.return_value = {"tick": 100}
        self.enterContext(patch.object(remote_stream.access, "valid", return_value=True))
        stream = remote_stream.DesktopStream(session)
        packets = asyncio.Queue()
        ws = Mock(send_bytes=packets.put, receive_bytes=asyncio.Queue().get)
        bases = []

        def capture(limit, quality, confirmed, partial, atlas):
            bases.append(confirmed)
            return len(bases), b"x" if confirmed else b"x"*40000, (0, 0, 128, 128) if confirmed else None

        stream._capture = capture
        task = asyncio.create_task(stream.serve(ws))
        try:
            await asyncio.wait_for(packets.get(), 1)
            await asyncio.sleep(.55)
            self.assertEqual(bases, [None], "no second full frame while the first is in flight")
            stream.heartbeat(dict(op="alive", frame=1, reuse=True, partial=True, pipeline=True))
            for expected in (1, 2):
                packet = await asyncio.wait_for(packets.get(), 1)
                raw = stream.video.decrypt(packet[:12], packet[12:], None)
                self.assertEqual(json.loads(raw.split(b"\n", 1)[0])["base"], expected)
            await asyncio.sleep(.2)
            self.assertEqual(bases, [None, 1, 2])
            stream.poll = 1
            # The HTTP client only saw frame 1. It must get a full repair.
            await stream.frame()
            self.assertEqual(bases[-1], None)
        finally:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)

    def make_session(self):
        from app.core import remote_media
        self.enterContext(patch.object(remote_media, "desktop_size", return_value=(100, 100)))
        self.enterContext(patch("app.core.remote.InputEngine", return_value=Mock()))
        session = remote_media.Session("a"*64, "123456", [])
        self.addCleanup(session.pool.shutdown)
        self.addAsyncCleanup(session.pc.close)
        session.nonce = "b"*32
        session.local_pointer = True
        return session

    async def test_confirmed_text_dispatch_once_without_blocking_media(self):
        import asyncio
        import threading
        from app.core import remote_media, remote_text
        self.enterContext(patch.object(remote_media.access, "valid", return_value=True))
        self.enterContext(patch.object(remote_media, "target_window", return_value=(1, 2)))
        self.enterContext(patch.object(remote_text, "target_window", return_value=(1, 2)))
        self.enterContext(patch.object(remote_text, "is_remote_desktop_foreground", return_value=False))
        session = self.make_session()
        session.pointer.keyboard = True
        engine = session.pointer.engine
        release = threading.Event()
        engine._send_unicode_char.side_effect = lambda ch: release.wait(.5)
        session.heartbeat = time.monotonic()
        msg = dict(op="text", text="文A😀", seq=1, gesture=0, tick=session.sample()["tick"])
        session.receive(msg, False)
        session.receive(msg, False)
        await asyncio.sleep(.03)
        self.assertEqual(session.sample()["text_ack"], {"seq": 1, "status": "pending"})
        release.set()
        await session.text_task
        self.assertEqual(session.sample()["text_ack"], {"seq": 1, "status": "ok"})
        session.receive(msg, False)
        self.assertIsNone(session.text_task)
        self.assertEqual([c.args[0] for c in engine._send_unicode_char.call_args_list], list("文A😀"))
        session.receive(dict(msg, seq=2, tick=msg["tick"]-1500), False)
        self.assertEqual(session.sample()["text_ack"], {"seq": 2, "status": "expired"})
        self.assertIsNone(session.text_task)
        self.assertNotIn("文A", str(session.sample()))

    async def test_local_priority_ends_drag_without_ending_session(self):
        import asyncio
        from app.core import remote_media
        self.enterContext(patch.object(remote_media.access, "valid", return_value=True))
        session = self.make_session()
        session.heartbeat = time.monotonic()
        down = dict(op="down", seq=1, gesture=1, tick=session.sample()["tick"], x=1, y=1)
        session.receive(down, False)
        session._local_input()
        await asyncio.sleep(0)
        session.pointer.engine.mouse_up.assert_called_once_with("left")
        self.assertTrue(session.sample()["local_busy"])
        self.assertFalse(session.closed.is_set())
        session.receive(dict(down, seq=2, gesture=2), False)
        session.pointer.engine.mouse_down.assert_called_once()
        session.local_until = time.monotonic()-.01
        session.receive(dict(down, seq=3, gesture=3, tick=session.sample()["tick"]), False)
        self.assertEqual(session.pointer.engine.mouse_down.call_count, 2)
        session.end()

    async def test_remote_viewer_uses_keys_and_only_explicit_paste(self):
        from app.core import remote_text
        engine = Mock()
        self.enterContext(patch.object(remote_text, "target_window", return_value=(1, 2)))
        self.enterContext(patch.object(remote_text, "is_remote_desktop_foreground", return_value=True))
        clipboard = self.enterContext(patch.object(remote_text, "set_clipboard_text", return_value=True))
        user = self.enterContext(patch.object(remote_text, "user32"))
        user.VkKeyScanW.side_effect = [0x141, 0x31]
        user.GetKeyState.return_value = 0
        user.GetClipboardSequenceNumber.return_value = 9
        self.enterContext(patch.object(remote_text.time, "sleep"))
        def write(value, mode="auto"):
            return remote_text.write_text(engine, value, mode, (1, 2), lambda: True)
        self.assertEqual(write("A1"), "ok")
        self.assertEqual([c.args[0] for c in engine._send_vk_scancode.call_args_list],
                         [0xA0, 65, 65, 0xA0, 49, 49])
        engine._send_unicode_char.assert_not_called()
        self.assertEqual(write("A中文"), "paste_required")
        clipboard.assert_not_called()
        engine.reset_mock()
        self.assertEqual(write("A中文", "paste"), "ok")
        clipboard.assert_called_once_with("A中文")
        self.assertEqual([c.args[0] for c in engine._send_vk_scancode.call_args_list], [0xA2, 86, 86, 0xA2])
        engine.reset_mock()
        user.GetClipboardSequenceNumber.side_effect = [9, 10]
        self.assertEqual(write("中文", "paste"), "clipboard")
        engine._send_vk_scancode.assert_not_called()

    async def test_lost_channel_releases_drag_and_ignores_late_rtc_input(self):
        import json
        session = self.make_session()
        session.pointer.apply(dict(op="down", seq=1, gesture=1, x=.5, y=.4))
        session.receive = Mock()
        channel = session.pc.createDataChannel("control")
        session._channel(channel)
        channel.emit("close")
        channel.emit("message", json.dumps({"op":"down"}))
        self.assertTrue(session.rtc_lost)
        session.pointer.engine.mouse_up.assert_called_once_with("left")
        session.receive.assert_not_called()
        self.assertFalse(session.closed.is_set())

    async def test_slow_frame_can_reduce_quality_but_not_authorize_late_input(self):
        from app.core import remote_stream
        session = self.make_session()
        stream = remote_stream.DesktopStream(session)
        stream.sent = 1
        late = int(time.monotonic()*1000)-900
        stream.heartbeat(dict(op="alive", tick=late, frame=1, profile="economy"))
        session.receive(dict(op="down", tick=late, gesture=1, seq=1, x=.1, y=.2), False)
        self.assertEqual(session.track.profile, "economy")
        self.assertEqual(session.heartbeat, 0)
        session.pointer.engine.mouse_down.assert_not_called()

    async def test_focus_change_waits_for_foreground_before_capturing(self):
        import numpy as np
        from app.core import remote_media
        screen = remote_media.Screen()
        screen.handle = Mock()
        handle = screen.handle
        self.enterContext(patch.object(remote_media, "interactive_desktop", return_value=True))
        screen.handle.grab.return_value = np.zeros((8, 8, 4), np.uint8)
        self.enterContext(patch.object(remote_media, "desktop_size", return_value=(8, 8)))
        self.enterContext(patch.object(remote_media.time, "sleep"))
        user = self.enterContext(patch.object(remote_media.ctypes.windll, "user32"))
        user.GetForegroundWindow.side_effect = [0, 0, 1]
        self.assertEqual(screen.read((8, 8), 8).width, 8)
        user.GetForegroundWindow.side_effect = None
        user.GetForegroundWindow.return_value = 0
        with self.assertRaises(RuntimeError):
            screen.read((8, 8), 8)
        handle.grab.assert_called_once()
        handle.close.assert_called_once()
        self.assertIsNone(screen.handle)

    async def test_unavailable_desktop_releases_drag_and_requires_new_frame(self):
        import asyncio
        import json
        import numpy as np
        from av import VideoFrame
        from app.core import remote_media, remote_stream
        self.enterContext(patch.object(remote_media.access, "valid", return_value=True))
        session = self.make_session()
        session.heartbeat = time.monotonic()
        stream = session.stream = remote_stream.DesktopStream(session)
        image = VideoFrame.from_ndarray(np.zeros((100, 100, 3), dtype=np.uint8), format="bgr24")
        session.screen.read = Mock(side_effect=[image, remote_media.DesktopUnavailable(), image])
        async def packet():
            encrypted = await stream.frame()
            meta, payload = stream.video.decrypt(encrypted[:12], encrypted[12:], None).split(b"\n", 1)
            return json.loads(meta), payload
        first, _ = await packet()
        stream.heartbeat(dict(op="alive", tick=first["tick"], frame=1, reuse=True, partial=True))
        down = dict(op="down", seq=1, gesture=1, x=.2, y=.5, tick=first["tick"])
        session.receive(down, False)
        blocked, empty = await packet()
        self.assertTrue(blocked["unavailable"])
        self.assertFalse(empty or session.closed.is_set() or session.pointer.held)
        self.assertTrue(session.text_stop.is_set())
        stream.heartbeat(dict(op="alive", tick=blocked["tick"], frame=2, reuse=True, partial=True))
        click = dict(down, seq=2, gesture=2, tick=blocked["tick"])
        session.receive(click, False)
        stream._pacing = 0
        restored, jpeg = await packet()
        self.assertTrue(jpeg)
        self.assertNotIn("patch", restored)
        self.assertNotIn("unavailable", restored)
        session.receive(click, False)
        session.pointer.engine.mouse_down.assert_called_once()
        await asyncio.sleep(.005)
        tick = session.sample()["tick"]
        session.receive(dict(op="alive", tick=tick), False)
        session.receive(dict(click, tick=tick), False)
        self.assertEqual(session.pointer.engine.mouse_down.call_count, 2)
        session.end()

    async def test_clipboard_is_opt_in_bounded_and_delivered_once(self):
        from app.core import remote_media
        self.enterContext(patch.object(remote_media.access, "valid", return_value=True))
        self.enterContext(patch.object(remote_media, "interactive_desktop", return_value=True))
        user = self.enterContext(patch.object(remote_media, "user32"))
        user.GetClipboardSequenceNumber.return_value = 7
        read = self.enterContext(patch.object(remote_media, "get_clipboard_text", return_value="示例"))
        session = self.make_session()
        session.heartbeat = time.monotonic()
        request = dict(op="clipboard", seq=1, version=7, tick=session.sample()["tick"])
        session.receive(request, False)
        read.assert_not_called()
        self.assertNotIn("clipboard_version", session.sample())
        session.clipboard = True
        self.assertEqual(session.sample()["clipboard_version"], 7)
        session.receive(request, False)
        await session.clipboard_task
        self.assertEqual(session.sample()["clipboard_result"]["text"], "示例")
        self.assertNotIn("clipboard_result", session.sample())
        session.receive(request, False)
        read.assert_called_once()
        read.return_value = "字"*4096
        session.receive(dict(request, seq=2), False)
        await session.clipboard_task
        self.assertEqual(session.sample()["clipboard_result"], {"seq": 2, "status": "large"})
        session.receive(dict(request, seq=3), False)
        session.set_unavailable(True)
        await session.clipboard_task
        self.assertNotIn("clipboard_result", session.sample())
        session.receive(dict(request, seq=4), False)
        self.assertIsNone(session.clipboard_task)
        session.end()

    async def test_close_while_pacing_never_starts_another_capture(self):
        import asyncio
        from app.core import remote_stream
        session = Mock(key="a"*64, nonce="b"*32, idle=True)
        session.closed = asyncio.Event()
        self.enterContext(patch.object(remote_stream.access, "valid", return_value=True))
        stream = remote_stream.DesktopStream(session)
        stream.last_frame = time.monotonic()
        asyncio.get_running_loop().call_soon(session.closed.set)
        with self.assertRaises(PermissionError):
            await stream.frame()
        session.loop.run_in_executor.assert_not_called()

    async def test_inline_ack_is_signed_and_cannot_replay_or_supply_input(self):
        from unittest.mock import AsyncMock
        stream = Mock(session=Mock(key="a"*64), poll=0, frame=AsyncMock(return_value=b"frame"))
        self.enterContext(patch.object(remote, "active_stream", return_value=stream))
        nonce = "b"*32
        proof = signature(stream.session.key, nonce, "poll", "1", "2", "300", "economy", "1")
        req = remote.FrameRequest(nonce=nonce, proof=proof, index=1, frame=2,
                                  tick=300, profile="economy", idle=True, op="down")
        with self.assertRaises(remote.HTTPException):
            await remote.stream_frame(req.model_copy(update={"idle": False}))
        with self.assertRaises(remote.HTTPException):
            await remote.stream_frame(req.model_copy(update={"partial": True}))
        with self.assertRaises(remote.HTTPException):
            await remote.stream_frame(req.model_copy(update={"local_pointer": True}))
        with self.assertRaises(remote.HTTPException):
            await remote.stream_frame(req.model_copy(update={"atlas": True}))
        stream.heartbeat.assert_not_called()
        self.assertEqual((await remote.stream_frame(req)).body, b"frame")
        with self.assertRaises(remote.HTTPException):
            await remote.stream_frame(req)
        stream.heartbeat.assert_called_once_with({"op":"alive", "tick":300, "frame":2,
                                                  "profile":"economy", "idle":True, "reuse":True})
        stream.receive.assert_not_called()

    async def test_partial_desktop_requires_confirmed_base_and_matching_profile(self):
        import asyncio
        import json
        import cv2
        import numpy as np
        from app.core import remote_stream

        pixels = np.zeros((720, 1280, 3), dtype=np.uint8)
        for y in range(40, 700, 32):
            cv2.putText(pixels, "Runfold workspace   0123456789", (40, y),
                        cv2.FONT_HERSHEY_SIMPLEX, .8, (230, 230, 230), 1)
        session = Mock(key="a"*64, nonce="b"*32, idle=False, pool=None, loop=asyncio.get_running_loop())
        session.closed.is_set.return_value = False
        session.track.profile = "clear"
        session.sample.return_value = {"tick": 100}
        session.screen.read.return_value.to_ndarray.return_value = pixels
        self.enterContext(patch.object(remote_stream.access, "valid", return_value=True))
        stream = remote_stream.DesktopStream(session)

        async def read():
            packet = await stream.frame()
            raw = stream.video.decrypt(packet[:12], packet[12:], None)
            meta, payload = raw.split(b"\n", 1)
            decoded = cv2.imdecode(np.frombuffer(payload, np.uint8), cv2.IMREAD_COLOR)
            return json.loads(meta), decoded, len(packet)

        first, full, cost = await read()
        self.assertTrue(first["partial"])
        stream.heartbeat({"frame": 1, "reuse": True, "partial": True})
        pixels[145:160, 280:350] = 255
        info, part, delta = await read()
        self.assertEqual((info["base"], info["image"], info["patch"]), (1, 2, [256, 128]))
        self.assertEqual(part.shape, (128, 128, 3))
        self.assertLess(delta, cost // 5)
        full[128:256, 256:384] = part
        # The lost acknowledgement forces a complete, independently decodable repair.
        repair, decoded, _ = await read()
        self.assertNotIn("patch", repair)
        self.assertTrue(np.array_equal(full, decoded))
        stream.heartbeat({"frame": 3, "reuse": True, "partial": True})
        session.track.profile = "balanced"
        self.assertNotIn("patch", (await read())[0])
        # A legacy client supports reuse but cannot draw a rectangle.
        stream.heartbeat({"frame": 4, "reuse": True})
        pixels[200:210, 120:140] = 255
        legacy, decoded, _ = await read()
        self.assertNotIn("patch", legacy)
        self.assertEqual(decoded.shape, pixels.shape)
        # Two distant edits use a single small JPEG, including a partial
        # bottom-edge tile. Older clients never opt in to this format.
        stream.heartbeat({"frame": 5, "reuse": True, "partial": True, "atlas": True})
        pixels[:40, :40] = 255
        pixels[-40:, -40:] = 255
        sparse, packed, delta = await read()
        self.assertEqual((sparse["base"], sparse["tiles"]), (5, [0, 59]))
        self.assertEqual(packed.shape, (128, 256, 3))
        self.assertGreater(packed[20, 20].min(), 240)
        self.assertGreater(packed[60, 236].min(), 240)
        self.assertLess(delta, cost // 5)
        stream.heartbeat({"frame": 6, "reuse": True, "partial": True})
        pixels[:40, :40] = 0
        pixels[-40:, -40:] = 0
        legacy, decoded, _ = await read()
        self.assertNotIn("tiles", legacy)
        self.assertEqual(decoded.shape, pixels.shape)

    async def test_only_confirmed_unchanged_captures_may_reuse_an_image(self):
        import asyncio
        import json
        import numpy as np
        from app.core import remote_stream

        pixels = np.zeros((60, 80, 3), dtype=np.uint8)
        session = Mock(key="a"*64, nonce="b"*32, idle=False, pool=None, loop=asyncio.get_running_loop())
        session.track.profile = "balanced"
        session.closed.is_set.return_value = False
        session.sample.return_value = {"tick": 100}
        session.screen.read.return_value.to_ndarray.return_value = pixels
        self.enterContext(patch.object(remote_stream.access, "valid", return_value=True))
        stream = remote_stream.DesktopStream(session)

        async def read():
            packet = await stream.frame()
            raw = stream.video.decrypt(packet[:12], packet[12:], None)
            meta, payload = raw.split(b"\n", 1)
            return json.loads(meta)["image"], bool(payload)

        self.assertEqual(await read(), (1, True))
        self.assertEqual(await read(), (1, True))
        iv = (1).to_bytes(12, "big")
        ack = json.dumps([{"op":"alive", "frame":1, "reuse":True}]).encode()
        stream.receive(iv + stream.control.encrypt(iv, ack, None))
        self.assertEqual(await read(), (1, False))
        pixels[0, 0] = 255
        self.assertEqual(await read(), (4, True))
        self.assertEqual(await read(), (4, True))
        stream.ack = 5
        self.assertEqual(await read(), (4, False))
        stream._refresh = 0
        self.assertEqual(await read(), (7, True))
        self.assertEqual(session.screen.read.call_count, 7)


if __name__ == "__main__":
    unittest.main()
