"""Integration tests for the compiled Stage 2 Rust `runfold_native` extension."""
from __future__ import annotations

import importlib.util
import math
import os
import struct
import time
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from app.core.live_session import (
    PragmaticLiveSession,
    PythonVadSegmenter,
    match_voice_control_command,
)
from app.core.sensory_motor import (
    PythonSensoryMotor,
    get_sensory_motor,
    sensory_backend_info,
    set_sensory_motor,
    try_load_native_sensory_motor,
)
from app.database import db
import main as server_main

HAS_NATIVE = (
    importlib.util.find_spec("runfold_native") is not None
    and os.environ.get("RUNFOLD_DISABLE_NATIVE") != "1"
)


@unittest.skipUnless(HAS_NATIVE, "runfold_native Rust extension is not compiled in this environment")
class NativeCoreIntegrationTests(unittest.TestCase):
    def setUp(self):
        self._orig = get_sensory_motor()
        self._orig_info = sensory_backend_info()
        self.addCleanup(lambda: set_sensory_motor(self._orig, backend_name=self._orig_info["backend"]))

    def test_native_module_loads_and_reports_via_health_endpoint(self):
        self.assertTrue(try_load_native_sensory_motor("runfold_native"))
        info = sensory_backend_info()
        self.assertTrue(info["native"])
        self.assertEqual(info["backend"], "runfold_native")

        client = TestClient(server_main.app)
        resp = client.get("/api/health")
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.json()["sensory_motor"], {"backend": "runfold_native", "native": True})

    def test_native_dhash_audio_and_hook_guard(self):
        import runfold_native

        w, h = 32, 16
        a = bytes([i % 255 for i in range(w * h * 4)])
        b = bytes([(255 - (i % 255)) for i in range(w * h * 4)])
        ha = runfold_native.frame_dhash(a, w, h)
        hb = runfold_native.frame_dhash(b, w, h)
        self.assertEqual(runfold_native.frame_dhash_distance(ha, ha), 0)
        self.assertGreater(runfold_native.frame_dhash_distance(ha, hb), 0)

        probe = runfold_native.audio_probe()
        self.assertIn("input_devices", probe)
        self.assertTrue(probe["vad_ready"])

        guard = runfold_native.NativeStopGuard()
        self.assertFalse(guard.is_stop_requested())
        guard.reset_stop()
        guard.reset_human_intervened()

    def test_native_context_snapshot_and_desktop_capture(self):
        self.assertTrue(try_load_native_sensory_motor("runfold_native"))
        provider = get_sensory_motor()

        snap = provider.capture_context_snapshot("测试流程")
        self.assertIsNotNone(snap)

        t0 = time.perf_counter()
        obs_struct = provider.observe_desktop(include_screenshot=False)
        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        self.assertIn("elements", obs_struct)
        self.assertIn("signature", obs_struct)
        self.assertGreaterEqual(elapsed_ms, 0.0)

        obs_vision = provider.observe_desktop(include_screenshot=True, max_width=800, quality=70)
        self.assertTrue(obs_vision["vision_attached"])
        self.assertTrue(obs_vision["data_url"].startswith("data:image/jpeg;base64,"))
        self.assertGreater(obs_vision["orig_width"], 0)
        self.assertGreater(obs_vision["orig_height"], 0)

        # Ensure set_sensory_motor still overrides cleanly
        set_sensory_motor(PythonSensoryMotor(), backend_name="python")
        self.assertFalse(sensory_backend_info()["native"])

    def test_native_luma_sampler_wav_encoder_and_vad_segmenter(self):
        import runfold_native

        luma_a, std_a, hash_a = runfold_native.sample_screen_luma(240, 144)
        luma_b, _std_b, _hash_b = runfold_native.sample_screen_luma(240, 144)
        stats = runfold_native.capture_stats()
        self.assertGreaterEqual(
            stats["dxgi_frames"] + stats["cache_hits"] + stats["gdi_fallbacks"],
            2,
        )
        self.assertEqual(len(luma_a), 240 * 144)
        self.assertEqual(len(luma_b), 240 * 144)
        self.assertGreaterEqual(std_a, 0.0)
        mean_diff, max_tile_diff = runfold_native.diff_luma_tiles(luma_a, luma_a, 240, 144, 8, 6)
        self.assertEqual(mean_diff, 0.0)
        self.assertEqual(max_tile_diff, 0.0)
        self.assertGreaterEqual(runfold_native.frame_dhash_distance(hash_a, hash_a), 0)

        silence = struct.pack("<480h", *([0] * 480))
        tone_samples = [int(math.sin(2.0 * math.pi * 500.0 * i / 16000.0) * 5000) for i in range(480)]
        tone = struct.pack("<480h", *tone_samples)

        wav = runfold_native.encode_pcm16_wav_bytes(tone, 16000)
        self.assertEqual(wav[:4], b"RIFF")
        self.assertEqual(wav[8:12], b"WAVE")
        self.assertEqual(len(wav), 44 + 480 * 2)

        seg = runfold_native.NativeVadSegmenter(16000, 0.015, 240)
        self.assertFalse(seg.is_speaking())
        self.assertEqual(seg.push_pcm16(silence), [])
        self.assertEqual(seg.push_pcm16(tone), [])
        started = seg.push_pcm16(tone)
        self.assertEqual(len(started), 1)
        self.assertEqual(started[0]["type"], "speech_start")
        self.assertTrue(seg.is_speaking())
        for _ in range(5):
            seg.push_pcm16(tone)
        events = []
        for _ in range(10):
            events.extend(seg.push_pcm16(silence))
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0]["type"], "utterance")
        self.assertTrue(events[0]["wav_bytes"].startswith(b"RIFF"))
        self.assertGreaterEqual(events[0]["duration_ms"], 150)

        listener = runfold_native.NativeVoiceListener()
        self.assertFalse(listener.is_running())

    def test_readiness_wait_for_screen_uses_native_luma_sampler(self):
        from types import SimpleNamespace
        from app.core.readiness import _load_native_luma_sampler, wait_for_screen

        self.assertTrue(try_load_native_sensory_motor("runfold_native"))
        sampler = _load_native_luma_sampler()
        self.assertIsNotNone(sampler)

        now = 0.0
        fake_luma = bytes([180 if (i % 240) < 120 else 30 for i in range(240 * 144)])

        def fake_perf() -> float:
            return now

        def fake_sleep(sec: float) -> None:
            nonlocal now
            now += sec

        ctx = SimpleNamespace(
            _stop_checker=lambda: None,
            check_stop=lambda: None,
            sleep=fake_sleep,
        )
        with (
            patch("app.core.readiness.time.perf_counter", fake_perf),
            patch.object(sampler, "sample_screen_luma", return_value=(fake_luma, 75.0, 123)) as mock_sample,
        ):
            wait_for_screen(ctx, 2.0, 0.4, False)
        self.assertGreaterEqual(mock_sample.call_count, 4)
        self.assertGreaterEqual(now, 0.4)

    def test_vision_capture_screen_and_hotkey_manager_native_bridges(self):
        import runfold_native
        from app.core.hotkey_manager import HotkeyManager
        from app.core.vision_engine import _load_native_capturer, capture_screen

        self.assertTrue(try_load_native_sensory_motor("runfold_native"))
        self.assertIsNotNone(_load_native_capturer())
        raw_bytes, w, h, ox, oy = runfold_native.capture_raw_bgr(0, 0, 16, 16)
        self.assertEqual((w, h, ox, oy), (16, 16, 0, 0))
        self.assertEqual(len(raw_bytes), 16 * 16 * 3)

        bgra_bytes, bw, bh, box, boy = runfold_native.capture_raw_bgra(0, 0, 16, 16)
        self.assertEqual((bw, bh, box, boy), (16, 16, 0, 0))
        self.assertEqual(len(bgra_bytes), 16 * 16 * 4)

        changed1, dh1, jpg1 = runfold_native.capture_dirty_jpeg(None, 2, 640, 60)
        self.assertTrue(changed1)
        self.assertTrue(str(jpg1 or "").startswith("data:image/jpeg;base64,"))
        changed2, dh2, jpg2 = runfold_native.capture_dirty_jpeg(dh1, 64, 640, 60)
        self.assertFalse(changed2)
        self.assertIsNone(jpg2)
        self.assertLessEqual((int(dh1) ^ int(dh2)).bit_count(), 64)

        bgr, vx, vy = capture_screen(region={"left": 0, "top": 0, "width": 20, "height": 12})
        self.assertEqual((vx, vy), (0, 0))
        self.assertEqual(bgr.shape, (12, 20, 3))

        hm = HotkeyManager()
        hm.reload()
        try:
            self.assertFalse(hm.is_native_stop_requested())
        finally:
            hm.stop()

        from app.core.input_engine import HumanInterventionGuard

        events = []
        ig = HumanInterventionGuard(lambda k, d: events.append((k, d)), lambda: False)
        ig.start()
        try:
            self.assertIsNotNone(ig._native_guard)
            ig.arm_grace(0.2)
        finally:
            ig.stop()

    def test_mcp_observe_desktop_and_streaming_asr_barge_in(self):
        import asyncio
        from app.core.live_session import PragmaticLiveSession
        from app.core.mcp_server import RunfoldMCPServer

        srv = RunfoldMCPServer(read_only=True)
        out, is_err = srv.call_tool("runfold_observe_desktop", {"include_screenshot": False})
        self.assertFalse(is_err)
        self.assertTrue(out["ok"])
        self.assertIn("elements", out)

        class FakeStreamingASR:
            def reset(self):
                pass

            async def feed_pcm16(self, _pcm):
                return "停下"

            async def finish(self):
                return "停下"

        sess = PragmaticLiveSession(force_python_vad=True, streaming_asr=FakeStreamingASR())
        sess.configure_vad(silence_ms=420)
        self.assertEqual(sess.snapshot()["silence_ms"], 420)
        tone = struct.pack("<480h", *[int(math.sin(2.0 * math.pi * 500.0 * i / 16000.0) * 5000) for i in range(480)])
        asyncio.run(sess.push_pcm16_streaming(tone))
        with patch("app.core.live_session.runner.stop_all", return_value=1):
            evs = asyncio.run(sess.push_pcm16_streaming(tone))
        self.assertTrue(any(e.get("type") == "partial_transcript" and e.get("text") == "停下" for e in evs))
        self.assertTrue(any(e.get("type") == "control" and e.get("action") == "stop" for e in evs))


class LiveVoiceAndWebSocketTests(unittest.TestCase):
    def test_voice_control_matcher_and_python_vad_parity(self):
        self.assertEqual(match_voice_control_command("停下！"), "stop")
        self.assertEqual(match_voice_control_command("stop"), "stop")
        self.assertEqual(match_voice_control_command("先暂停"), "pause")
        self.assertEqual(match_voice_control_command("继续执行"), "resume")
        self.assertIsNone(match_voice_control_command("帮我在停止服务的网页上点击保存"))

        seg = PythonVadSegmenter(sample_rate=16000, rms_threshold=0.015, silence_ms=240)
        silence = struct.pack("<480h", *([0] * 480))
        tone = struct.pack("<480h", *[int(math.sin(2.0 * math.pi * 500.0 * i / 16000.0) * 5000) for i in range(480)])

        self.assertEqual(seg.push_pcm16(silence), [])
        self.assertEqual(seg.push_pcm16(tone), [])
        started = seg.push_pcm16(tone)
        self.assertEqual(started[0]["type"], "speech_start")
        for _ in range(5):
            seg.push_pcm16(tone)
        flushed = seg.flush()
        self.assertEqual(len(flushed), 1)
        self.assertEqual(flushed[0]["type"], "utterance")
        self.assertTrue(flushed[0]["wav_bytes"].startswith(b"RIFF"))

    def test_live_session_l0_stop_and_architect_dispatch(self):
        import asyncio

        called = []

        def fake_architect(prompt: str, **kwargs):
            called.append((prompt, kwargs.get("history")))
            return {"reply": f"收到：{prompt}", "source": "ai", "workflow": None, "artifacts": {"created": [], "updated": []}}

        sess = PragmaticLiveSession(force_python_vad=True, architect_fn=fake_architect)
        with patch("app.core.live_session.runner.stop_all", return_value=2) as stop_mock:
            ctrl = asyncio.run(sess.process_text("停下"))
        stop_mock.assert_called_once()
        self.assertEqual(ctrl[0]["type"], "control")
        self.assertEqual(ctrl[0]["action"], "stop")
        self.assertEqual(ctrl[0]["stopped"], 2)

        res = asyncio.run(sess.process_text("帮我看看桌面窗口"))
        self.assertEqual(res[0]["type"], "result")
        self.assertEqual(res[0]["reply"], "收到：帮我看看桌面窗口")
        self.assertEqual(len(called), 1)

    def test_ws_voice_local_stream_and_remote_pin_guard(self):
        client = TestClient(server_main.app)
        with client.websocket_connect("/ws/voice") as ws:
            ready = ws.receive_json()
            self.assertEqual(ready["type"], "ready")
            ws.send_text("ping")
            self.assertEqual(ws.receive_json(), {"type": "pong"})
            with patch("app.api.voice.runner.stop_all", return_value=1):
                ws.send_json({"type": "text", "text": "停止"})
                ctrl = ws.receive_json()
                self.assertEqual(ctrl["type"], "control")
                self.assertEqual(ctrl["action"], "stop")
                self.assertEqual(ctrl["stopped"], 1)

        cfg = db.get_global_config()
        orig_pin = cfg.mobile_pin
        try:
            db.save_global_config(cfg.model_copy(update={"mobile_pin": "654321"}))
            remote_client = TestClient(server_main.app, client=("192.168.1.50", 9000))
            with self.assertRaises(WebSocketDisconnect) as exc_info:
                with remote_client.websocket_connect("/ws/voice?pin=000000") as ws:
                    ws.receive_json()
            self.assertEqual(exc_info.exception.code, 4401)
            with remote_client.websocket_connect("/ws/voice?pin=654321") as ws:
                ready = ws.receive_json()
                self.assertEqual(ready["type"], "ready")
        finally:
            db.save_global_config(cfg.model_copy(update={"mobile_pin": orig_pin}))

    def test_realtime_adapters_and_graceful_downgrade(self):
        import asyncio
        import json
        from app.core.live_session import RealtimeBridgeConfig, create_live_session
        from app.core.realtime_adapter import (
            BidirectionalRealtimeSession,
            build_gemini_audio_chunk,
            build_gemini_setup,
            build_gemini_video_chunk,
            build_openai_audio_chunk,
            build_openai_session_update,
        )

        # Verify wire payload schemas (current Gemini v1beta Live + OpenAI Realtime)
        setup = build_gemini_setup("gemini-2.5-flash-native-audio-preview-12-2025")
        self.assertIn("setup", setup)
        self.assertEqual(setup["setup"]["model"], "models/gemini-2.5-flash-native-audio-preview-12-2025")
        self.assertIn("functionDeclarations", setup["setup"]["tools"][0])

        audio_chunk = build_gemini_audio_chunk(b"\x01\x02\x03\x04")
        self.assertEqual(audio_chunk["realtimeInput"]["audio"]["mimeType"], "audio/pcm;rate=16000")
        video_chunk = build_gemini_video_chunk("data:image/jpeg;base64,AQI=")
        self.assertEqual(video_chunk["realtimeInput"]["video"]["data"], "AQI=")

        oa_sess = build_openai_session_update()
        self.assertEqual(oa_sess["type"], "session.update")
        self.assertEqual(oa_sess["session"]["input_audio_format"], "pcm16")
        self.assertEqual(build_openai_audio_chunk(b"\x01\x02")["type"], "input_audio_buffer.append")

        # Verify missing-key live mode falls back gracefully to pragmatic without crashing /ws/voice
        from app.models import GlobalConfig
        with patch("app.core.realtime_adapter.db") as mock_rt_db:
            mock_rt_db.get_global_config.return_value = GlobalConfig(ai_api_key="")
            client = TestClient(server_main.app)
            with client.websocket_connect("/ws/voice?mode=gemini_live") as ws:
                ready = ws.receive_json()
                self.assertEqual(ready["type"], "ready")
                notice = ws.receive_json()
                self.assertEqual(notice["type"], "notice")
                self.assertTrue(notice["downgraded"])
                self.assertEqual(notice["mode"], "pragmatic")

        # Verify BidirectionalRealtimeSession handles Gemini toolCall -> MCP -> toolResponse roundtrip
        sent_frames = []
        emitted_events = []

        class FakeWS:
            def __init__(self, msgs):
                self._msgs = list(msgs)

            async def send(self, payload):
                sent_frames.append(json.loads(payload))

            async def close(self):
                pass

            def __aiter__(self):
                return self

            async def __anext__(self):
                if not self._msgs:
                    raise StopAsyncIteration
                return json.dumps(self._msgs.pop(0))

        fake_msgs = [
            {"toolCall": {"functionCalls": [{"id": "fc1", "name": "runfold_list_workflows", "args": {}}]}},
            {"serverContent": {"modelTurn": {"parts": [{"text": "已查"}]}, "turnComplete": False}},
            {"serverContent": {"modelTurn": {"parts": [{"text": "到流程"}]}, "turnComplete": True}},
        ]

        async def _fake_connect(_url, _headers):
            return FakeWS(fake_msgs)

        async def _emit(ev):
            emitted_events.append(ev)

        rt = BidirectionalRealtimeSession(
            RealtimeBridgeConfig(provider="gemini_live", send_screen_fps=0),
            fallback=create_live_session(RealtimeBridgeConfig(provider="pragmatic"), force_python_vad=True),
            ws_connector=_fake_connect,
        )

        async def _exercise():
            await rt.start(_emit)
            await asyncio.sleep(0.05)
            await rt.close()

        asyncio.run(_exercise())
        self.assertTrue(any("setup" in f for f in sent_frames))
        self.assertTrue(any("toolResponse" in f for f in sent_frames))
        final = [e for e in emitted_events if e.get("type") == "result"]
        self.assertEqual(len(final), 1)
        self.assertEqual(final[0]["reply"], "已查到流程")
        self.assertEqual(final[0]["tool_trace"], [{"tool": "runfold_list_workflows", "ok": True}])

    def test_gemini_schema_sanitizer_and_realtime_audio_events(self):
        import asyncio
        import json
        from app.core.live_session import PragmaticLiveSession, RealtimeBridgeConfig
        from app.core.realtime_adapter import (
            BidirectionalRealtimeSession,
            mcp_tools_to_gemini_live,
            sanitize_gemini_schema,
        )

        dirty_schema = {
            "$schema": "https://json-schema.org/draft/2020-12/schema",
            "type": "object",
            "additionalProperties": False,
            "properties": {
                "target": {
                    "type": ["string", "null"],
                    "description": "control target",
                    "exclusiveMinimum": 0,
                },
                "items_list": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "additionalProperties": True,
                        "oneOf": [{"type": "string"}, {"type": "number"}],
                    },
                },
            },
            "required": ["target"],
        }
        cleaned = sanitize_gemini_schema(dirty_schema)
        self.assertNotIn("$schema", cleaned)
        self.assertNotIn("additionalProperties", cleaned)
        self.assertEqual(cleaned["properties"]["target"]["type"], "string")
        self.assertTrue(cleaned["properties"]["target"]["nullable"])
        self.assertNotIn("exclusiveMinimum", cleaned["properties"]["target"])
        item_schema = cleaned["properties"]["items_list"]["items"]
        self.assertNotIn("additionalProperties", item_schema)
        self.assertNotIn("oneOf", item_schema)
        self.assertEqual(item_schema["anyOf"], [{"type": "string"}, {"type": "number"}])

        # Every built-in MCP tool declaration must also be clean of rejected keys.
        serialized_decls = json.dumps(mcp_tools_to_gemini_live())
        self.assertNotIn("additionalProperties", serialized_decls)
        self.assertNotIn('"$schema"', serialized_decls)

        emitted: list[dict] = []

        async def _emit(evt: dict) -> None:
            emitted.append(evt)

        async def _test_messages():
            gemini_sess = BidirectionalRealtimeSession(
                RealtimeBridgeConfig(provider="gemini_live", model="gemini-live"),
                fallback=PragmaticLiveSession(),
            )
            gemini_sess._emit_fn = _emit
            await gemini_sess._handle_gemini_message({
                "error": {"message": "temporary quota hint"},
                "serverContent": {
                    "modelTurn": {
                        "parts": [
                            {"text": "hidden thought", "thought": True},
                            {"inlineData": {"mimeType": "audio/pcm;rate=24000", "data": "AQID"}},
                        ]
                    },
                    "outputTranscription": {"text": "语音播报正文"},
                    "turnComplete": True,
                },
            })

            openai_sess = BidirectionalRealtimeSession(
                RealtimeBridgeConfig(provider="openai_realtime", model="gpt-realtime"),
                fallback=PragmaticLiveSession(),
            )
            openai_sess._emit_fn = _emit
            await openai_sess._handle_openai_message({"type": "response.audio.delta", "delta": "BAUG"})
            await openai_sess._handle_openai_message({"type": "response.text.delta", "delta": "完成"})
            await openai_sess._handle_openai_message({"type": "response.done"})

        asyncio.run(_test_messages())
        self.assertTrue(any(e.get("type") == "notice" and "quota" in e.get("message", "") for e in emitted))
        audio_evts = [e for e in emitted if e.get("type") == "audio_delta"]
        self.assertEqual(len(audio_evts), 2)
        self.assertEqual(audio_evts[0]["data"], "AQID")
        self.assertEqual(audio_evts[1]["data"], "BAUG")
        results = [e for e in emitted if e.get("type") == "result"]
        self.assertEqual([r["reply"] for r in results], ["语音播报正文", "完成"])

    def test_text_architect_shares_l0_control_fastpath_without_ai_key(self):
        from fastapi import FastAPI
        from fastapi.testclient import TestClient
        from app.api.workflows import router as wf_router

        app = FastAPI()
        app.include_router(wf_router)
        with TestClient(app) as client:
            for prompt, expected_substr in (
                ("紧急停止全部任务", "正在运行的任务"),
                ("暂停运行", "可暂停的运行任务"),
                ("继续执行", "已暂停的任务"),
            ):
                res = client.post("/api/workflows/architect", json={"prompt": prompt, "stream": False, "home": True})
                self.assertEqual(res.status_code, 200, res.text)
                body = res.json()
                self.assertEqual(body.get("source"), "local")
                self.assertIn(expected_substr, body.get("reply", ""))

    def test_python_fallback_respects_disable_native_flag(self):
        from app.core.readiness import _load_native_luma_sampler
        from app.core.sensory_motor import try_load_native_sensory_motor
        from app.core.vision_engine import _load_native_capturer

        with patch.dict(os.environ, {"RUNFOLD_DISABLE_NATIVE": "1"}):
            self.assertFalse(try_load_native_sensory_motor())
            self.assertIsNone(_load_native_capturer())
            self.assertIsNone(_load_native_luma_sampler())

    def test_remote_challenge_bundles_signed_ice_and_screen_fastpath(self):
        from types import SimpleNamespace
        from app.api import remote as remote_api
        from app.core.remote import DesktopAccess, signature
        from app.core.remote_media import Screen

        acc = DesktopAccess()
        code = acc.enable()
        p_nonce = acc.challenge()
        client_id = "d" * 64
        binding, _ = acc.pair(p_nonce, client_id, signature(code, p_nonce, "pair", client_id))
        key = signature(code, p_nonce, "device", client_id)

        with (
            patch.object(remote_api, "access", acc),
            patch.object(remote_api, "ice_servers", return_value=[{"urls": "stun:stun.example:3478"}]),
        ):
            res = remote_api.challenge(remote_api.ChallengeReq(binding=binding))
        self.assertIn("servers", res)
        self.assertIn("servers_proof", res)
        self.assertEqual(res["servers_proof"], signature(key, res["nonce"], "servers", res["servers"]))

        scr = Screen()
        with (
            patch("app.core.remote_media.interactive_desktop", return_value=True),
            patch("app.core.remote_media.ctypes.windll", SimpleNamespace(user32=SimpleNamespace(GetForegroundWindow=lambda: 1))),
            patch("app.core.remote_media.desktop_size", return_value=(640, 360)),
            patch.object(scr, "_grab_dxgi_if_changed", return_value=(False, 42, None)),
        ):
            changed, seq, arr = scr.read_bgr_if_changed((640, 360), 640, 42)
        self.assertFalse(changed)
        self.assertEqual(seq, 42)
        self.assertIsNone(arr)


if __name__ == "__main__":
    unittest.main()
