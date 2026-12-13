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
        self.assertEqual((track.limit, track.fps), (1280, 24))
        p.apply(dict(op="up", seq=2, gesture=2, x=.5, y=.5))
        track.adapt({"profile":"economy"})
        self.assertEqual((track.limit, track.fps), (640, 12))
        track.adapt({"low":True})
        self.assertEqual((track.limit, track.fps), (854, 16))
        track.adapt({"profile":[], "low":False})
        self.assertEqual((track.limit, track.fps), (1280, 24))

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


if __name__ == "__main__":
    unittest.main()
