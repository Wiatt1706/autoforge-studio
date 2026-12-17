"""Simulated provider responses only. Never dispatch a real operation."""
import asyncio
import json
from threading import Event
from unittest import TestCase
from unittest.mock import patch

from fastapi import FastAPI
from fastapi.testclient import TestClient
import httpx

from app.api import chat, pools, workflows
from app.core.ai_tools import ArchitectToolkit

ARCHITECT = "/api/workflows/architect"
POLL = ARCHITECT + "/poll"
TABLES = "/api/pools/ai-generate"


def sse(event):
    return ("data: " + json.dumps(event, ensure_ascii=False) + "\n\n").encode()


def chunk(finish=None, **delta):
    return sse({"choices": [{"index": 0, "delta": delta, "finish_reason": finish}]})


class Fragments(httpx.SyncByteStream):
    def __init__(self, parts):
        self.parts = parts

    def __iter__(self):
        yield from self.parts


def reply(*parts):
    return httpx.Response(200, headers={"content-type": "text/event-stream"}, stream=Fragments(parts))


def events(response):
    assert response.status_code == 200
    assert "no-store" in response.headers["cache-control"]
    assert response.headers["content-type"].startswith("application/x-ndjson")
    return [json.loads(line) for line in response.iter_lines() if line.strip()]


def tool_call(name="list_tables", arguments="{}"):
    start = {"index": 0, "id": "call1", "function": {"name": name, "arguments": arguments[:1]}}
    end = {"index": 0, "function": {"arguments": arguments[1:]}}
    return reply(chunk(tool_calls=[start]), chunk("tool_calls", tool_calls=[end]), b"data: [DONE]\n\n")


class ChatStreamTests(TestCase):
    def setUp(self):
        app = FastAPI()
        app.include_router(workflows.router)
        app.include_router(pools.router)
        self.client = self.enterContext(TestClient(app))
        cfg = self.enterContext(patch("app.core.ai_bridge.db")).get_global_config.return_value
        cfg.ai_base_url = "https://model.invalid/v1"
        cfg.ai_api_key = "private-test-key"
        cfg.ai_model = cfg.ai_vision_model = "mock"
        self.cfg = cfg
        self.responses = []
        self.requests = []
        client = httpx.Client

        def mock(request):
            self.requests.append(json.loads(request.content))
            return self.responses.pop(0)

        self.enterContext(patch("app.core.chat_stream.httpx.Client",
                                side_effect=lambda **kw: client(transport=httpx.MockTransport(mock), **kw)))

    def send(self, path=ARCHITECT, **kwargs):
        return self.client.post(path, json={"prompt": "请给建议", "stream": True, **kwargs})

    def test_text_roundtrip_split_utf8_and_private_reasoning(self):
        raw = chunk(content="**完成**")
        offset = raw.index("完".encode()) + 1
        self.responses.append(reply(b":ping\n\n", chunk(reasoning_content="private"),
                                    raw[:offset], raw[offset:], chunk("stop", content="\n任务"), b"data: [DONE]\n\n"))
        first, second, final = events(self.send(prompt="分析失败原因"))
        self.assertEqual(first, {"type": "delta", "text": "**完成**"})
        self.assertEqual(second, {"type": "delta", "text": "\n任务"})
        self.assertEqual(final["type"], "result")
        self.assertEqual(final["result"]["reply"], "**完成**\n任务")
        self.assertIn("操作参考", self.requests[0]["messages"][0]["content"])
        self.assertTrue(self.requests[0]["stream"])

    def test_fragmented_tool_parameters_execute_once_in_the_original_toolkit(self):
        self.responses.extend([tool_call("create_table", '{"name":"sample"}'), reply(chunk("stop", content="已完成"))])
        with patch.object(ArchitectToolkit, "execute", return_value={"ok": True}) as dispatch:
            tool, reset, delta, result = events(self.send(TABLES))
            dispatch.assert_called_once_with("create_table", {"name": "sample"})
        self.assertEqual(tool, {"type": "tool", "name": "create_table"})
        self.assertEqual(reset, {"type": "reset"})
        self.assertEqual(delta["text"], result["result"]["reply"])
        self.assertEqual(self.requests[1]["messages"][-1]["role"], "tool")

    def test_anthropic_split_tool_and_hidden_thinking(self):
        self.cfg.ai_base_url = "https://anthropic.invalid/v1"
        self.responses.extend([
            reply(sse({"type": "content_block_start", "index": 0,
                       "content_block": {"type": "tool_use", "name": "list_tables", "id": "one", "input": {}}}),
                  sse({"type": "content_block_delta", "index": 0, "delta": {"type": "input_json_delta", "partial_json": "{"}}),
                  sse({"type": "content_block_delta", "index": 0, "delta": {"type": "input_json_delta", "partial_json": "}"}}),
                  sse({"type": "content_block_stop", "index": 0}),
                  sse({"type": "message_delta", "delta": {"stop_reason": "tool_use"}}),
                  sse({"type": "message_stop"})),
            reply(sse({"type": "content_block_delta", "index": 0, "delta": {"type": "thinking_delta", "thinking": "hidden"}}),
                  sse({"type": "content_block_start", "index": 1, "content_block": {"type": "text", "text": ""}}),
                  sse({"type": "content_block_delta", "index": 1, "delta": {"type": "text_delta", "text": "完成"}}),
                  sse({"type": "message_delta", "delta": {"stop_reason": "end_turn"}}),
                  sse({"type": "message_stop"})),
        ])
        with patch.object(ArchitectToolkit, "execute", return_value={"ok": True}) as dispatch:
            result = events(self.send())
            dispatch.assert_called_once_with("list_tables", {})
        self.assertEqual(result[-2], {"type": "delta", "text": "完成"})
        self.assertEqual(result[-1]["result"]["reply"], "完成")
        self.assertNotIn("hidden", str(result))

    def test_broken_stream_never_retries_or_dispatches_partial_tools(self):
        start = {"index": 0, "function": {"name": "create_table", "arguments": '{"name":"private"}'}}
        self.responses.extend([reply(chunk(tool_calls=[start])), reply(chunk("length", tool_calls=[start])),
                               reply(chunk(tool_calls=[start]), sse({"error": {"message": "private"}})),
                               httpx.Response(403, text="private")])
        with patch.object(ArchitectToolkit, "execute") as dispatch:
            for i in range(4):
                result, = events(self.send())
                self.assertEqual(result["type"], "error")
                self.assertEqual(result["status"], 502)
                self.assertNotIn("private", str(result))
                self.assertEqual(len(self.requests), i + 1)
            dispatch.assert_not_called()

    def test_provider_fallback_does_not_replay_a_completed_tool(self):
        self.responses.extend([
            tool_call(), httpx.Response(400, json={"error": "stream unsupported"}),
            httpx.Response(200, json={"choices": [{"message": {"content": "ok"}}]}),
        ])
        with patch.object(ArchitectToolkit, "execute", return_value={"ok": True}) as dispatch:
            result = events(self.send())
            dispatch.assert_called_once_with("list_tables", {})
        self.assertEqual(result[-1]["result"]["reply"], "ok")
        self.assertEqual(self.requests[2]["messages"], self.requests[1]["messages"])
        self.assertNotIn("stream", self.requests[2])

    def test_local_preview_and_legacy_json_do_not_contact_model(self):
        final, = events(self.send(prompt="预演当前流程"))
        self.assertEqual(final["type"], "result")
        self.assertEqual(final["result"]["source"], "local")
        plain = self.send(stream=False, prompt="预演当前流程")
        self.assertEqual(plain.json(), final["result"])
        self.cfg.ai_api_key = ""
        error, = events(self.send())
        self.assertEqual(error["status"], 409)
        self.assertFalse(self.requests)

    def test_streaming_respects_read_only_tool_permissions(self):
        self.responses.extend([tool_call("create_table", '{"name":"sample"}'), reply(chunk("stop", content="ok"))])
        with patch.object(ArchitectToolkit, "_tool_create_table") as create:
            reset, delta, final = events(self.send(allow_mutations=False))
            create.assert_not_called()
        self.assertEqual(reset["type"], "reset")
        self.assertEqual(final["result"]["tool_trace"][0]["ok"], False)

    def test_relay_delivers_before_upstream_finishes_and_releases_turn(self):
        resume = Event()
        self.addCleanup(resume.set)

        def fragments():
            yield chunk(content="一")
            if not resume.wait(3):
                raise AssertionError("downstream buffered a full response")
            yield chunk("stop", content="二")

        self.responses.append(httpx.Response(200, headers={"content-type": "text/event-stream"}, stream=Fragments(fragments())))
        token = self.send(relay_stream=True).json()
        self.assertEqual(set(token), {"stream_id"})
        first, = events(self.client.post(POLL, json=token))
        self.assertEqual(first["text"], "一")
        resume.set()
        second, final = events(self.client.post(POLL, json=token))
        self.assertEqual(second["text"], "二")
        self.assertEqual(final["result"]["reply"], "一二")
        self.assertEqual(self.client.post(POLL, json=token).status_code, 404)
        self.assertFalse(chat._relay)
        self.assertEqual(len(self.requests), 1)

    def test_buffered_json_compatibility_rejects_partial_tool_arguments(self):
        self.responses.extend([
            httpx.Response(200, json={"choices": [{"message": {"content": "buffered"}}]}),
            httpx.Response(200, json={"choices": [{"message": {"tool_calls": [
                {"function": {"name": "create_table", "arguments": '{"name": "private"'}}
            ]}}]}),
            httpx.Response(200, json={"error": {"message": "private"}}),
            tool_call("create_table", '{"name": "private"'),
        ])
        with patch.object(ArchitectToolkit, "execute") as dispatch:
            first, = events(self.send())
            self.assertEqual(first["result"]["reply"], "buffered")
            for _ in range(3):
                error, = events(self.send())
                self.assertEqual(error["status"], 502)
                self.assertNotIn("private", str(error))
            dispatch.assert_not_called()

    def test_relay_limits_expiry_and_single_reader(self):
        tokens = [self.send(relay_stream=True, prompt="预演当前流程").json() for _ in range(8)]
        try:
            self.assertEqual(self.send(relay_stream=True, prompt="预演当前流程").status_code, 429)
            first = chat._relay[tokens[0]["stream_id"]]
            first.polling = True
            self.assertEqual(self.client.post(POLL, json=tokens[0]).status_code, 409)
        finally:
            for token in tokens:
                self.client.post(POLL, json={**token, "cancel": True})
        self.assertFalse(chat._relay)
        with patch.object(chat, "_RELAY_IDLE_SECONDS", .02):
            token = self.send(relay_stream=True, prompt="预演当前流程").json()
            self.client.portal.call(asyncio.sleep, .06)
            self.assertEqual(self.client.post(POLL, json=token).status_code, 404)
        self.assertFalse(chat._relay)

    def test_remote_pin_guard_includes_relay_poll_and_table_creation(self):
        import main
        with patch.object(main, "db") as db:
            db.get_global_config.return_value.mobile_pin = ""
            remote = TestClient(main.app, client=("192.168.1.2", 1234))
            self.addCleanup(remote.close)
            for url in (POLL, TABLES, ARCHITECT):
                self.assertEqual(remote.post(url, json={}).status_code, 403)
            db.get_global_config.return_value.mobile_pin = "pin"
            token = {"stream_id": "example"}
            self.assertEqual(remote.post(POLL, json=token).status_code, 401)
            self.assertEqual(remote.post(POLL, json=token, headers={"X-AutoForge-Pin": "pin"}).status_code, 404)

    def test_relay_cancel_before_late_tool_call(self):
        resume = Event()
        done = Event()
        self.addCleanup(resume.set)

        def fragments():
            try:
                yield chunk(content="preview")
                resume.wait(3)
                yield chunk("tool_calls", tool_calls=[{"index": 0, "function": {"name": "list_tables", "arguments": "{}"}}])
            finally:
                done.set()

        self.responses.append(httpx.Response(200, headers={"content-type": "text/event-stream"}, stream=Fragments(fragments())))
        with patch.object(ArchitectToolkit, "execute") as dispatch:
            token = self.send(relay_stream=True).json()
            self.assertEqual(events(self.client.post(POLL, json=token))[0]["text"], "preview")
            self.assertEqual(events(self.client.post(POLL, json={**token, "cancel": True})), [])
            resume.set()
            self.assertTrue(done.wait(2))
            dispatch.assert_not_called()
        self.assertFalse(chat._relay)
