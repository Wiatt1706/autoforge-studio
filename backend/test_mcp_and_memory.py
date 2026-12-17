"""Tests for Runfold's built-in MCP Server, memory governance APIs, LAN security guards, and native loader."""
from __future__ import annotations

import json
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import MagicMock, patch

from fastapi.testclient import TestClient

from app.core.mcp_server import MCP_PROTOCOL_VERSION, RunfoldMCPServer
from app.core.sensory_motor import (
    PythonSensoryMotor,
    get_sensory_motor,
    sensory_backend_info,
    set_sensory_motor,
    try_load_native_sensory_motor,
)
from app.database import db
from app.models import DataFieldCreate, DataPoolCreate, WorkflowCreate, WorkflowStep
import main as server_main


class MCPAndMemoryTests(unittest.TestCase):
    def test_mcp_jsonrpc_lifecycle_and_read_only_enforcement(self):
        srv = RunfoldMCPServer(read_only=False)
        init = srv.handle_message({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}})
        self.assertEqual(init["result"]["protocolVersion"], MCP_PROTOCOL_VERSION)
        self.assertEqual(init["result"]["serverInfo"]["name"], "runfold")

        # JSON-RPC notifications must return None
        self.assertIsNone(srv.handle_message({"jsonrpc": "2.0", "method": "notifications/initialized"}))

        tools = srv.handle_message({"jsonrpc": "2.0", "id": 2, "method": "tools/list"})["result"]["tools"]
        names = {t["name"] for t in tools}
        self.assertIn("runfold_execute_now", names)
        self.assertIn("runfold_preview_workflow", names)

        ro = RunfoldMCPServer(read_only=True)
        ro_names = {t["name"] for t in ro.list_tools()}
        self.assertNotIn("runfold_execute_now", ro_names)
        self.assertNotIn("runfold_push_pool_rows", ro_names)
        denied = ro.handle_message({
            "jsonrpc": "2.0",
            "id": 3,
            "method": "tools/call",
            "params": {"name": "runfold_save_memory", "arguments": {"key": "k", "content": "v"}},
        })
        self.assertTrue(denied["result"]["isError"])

    def test_mcp_http_tools_execution_and_lan_pin_guard(self):
        db.create_pool(DataPoolCreate(
            name="mcp_测试台账",
            mode="consume_once",
            fields=[DataFieldCreate(name="订单号", field_key="order_id", field_type="text")],
        ))
        wf = db.create_workflow(WorkflowCreate(
            name="mcp_预演测试流程",
            steps=[WorkflowStep(type="log_message", name="日志", params={"message": "ok"})],
        ))
        client = TestClient(server_main.app)

        # Push & find via HTTP MCP
        push_resp = client.post("/api/mcp", json={
            "jsonrpc": "2.0", "id": 10, "method": "tools/call",
            "params": {"name": "runfold_push_pool_rows", "arguments": {
                "table_name": "mcp_测试台账",
                "rows": [{"order_id": "ORD-9001"}],
            }},
        })
        self.assertEqual(push_resp.status_code, 200)
        push_payload = json.loads(push_resp.json()["result"]["content"][0]["text"])
        self.assertTrue(push_payload["ok"])
        self.assertEqual(push_payload["added"], 1)

        find_resp = client.post("/api/mcp", json={
            "jsonrpc": "2.0", "id": 11, "method": "tools/call",
            "params": {"name": "runfold_find_pool_rows", "arguments": {
                "table_name": "mcp_测试台账", "field_key": "order_id", "value": "ORD-9001",
            }},
        })
        find_payload = json.loads(find_resp.json()["result"]["content"][0]["text"])
        self.assertTrue(find_payload["found"])

        preview_resp = client.post("/api/mcp", json={
            "jsonrpc": "2.0", "id": 12, "method": "tools/call",
            "params": {"name": "runfold_preview_workflow", "arguments": {"workflow_id": wf.id}},
        })
        preview_payload = json.loads(preview_resp.json()["result"]["content"][0]["text"])
        self.assertTrue(preview_payload["ok"])
        self.assertEqual(preview_payload["mode"], "static_preview")

        with patch("app.core.mcp_server.runner.run_ephemeral_agent", return_value={
            "success": True, "summary": "done", "steps_used": 1, "tokens_used": 20,
            "structure_only_steps": 1, "vision_frames_used": 0, "needs_review": False, "data": {},
        }) as mock_ephem:
            exec_resp = client.post("/api/mcp", json={
                "jsonrpc": "2.0", "id": 13, "method": "tools/call",
                "params": {"name": "runfold_execute_now", "arguments": {
                    "goal": "打开页面", "url": "https://example.com",
                }},
            })
        exec_payload = json.loads(exec_resp.json()["result"]["content"][0]["text"])
        self.assertTrue(exec_payload["ok"])
        mock_ephem.assert_called_once()

        # Remote proxied access without PIN must be blocked by lan_pin_guard
        cfg = db.get_global_config()
        orig_pin = cfg.mobile_pin
        try:
            db.save_global_config(cfg.model_copy(update={"mobile_pin": ""}))
            blocked = client.post(
                "/api/mcp",
                headers={"x-forwarded-for": "203.0.113.10"},
                json={"jsonrpc": "2.0", "id": 14, "method": "tools/list"},
            )
            self.assertEqual(blocked.status_code, 403)

            db.save_global_config(cfg.model_copy(update={"mobile_pin": "654321"}))
            unauth = client.post(
                "/api/mcp",
                headers={"x-forwarded-for": "203.0.113.10"},
                json={"jsonrpc": "2.0", "id": 15, "method": "tools/list"},
            )
            self.assertEqual(unauth.status_code, 401)
            authed = client.post(
                "/api/mcp",
                headers={"x-forwarded-for": "203.0.113.10", "X-AutoForge-Pin": "654321"},
                json={"jsonrpc": "2.0", "id": 16, "method": "tools/list"},
            )
            self.assertEqual(authed.status_code, 200)
        finally:
            db.save_global_config(cfg.model_copy(update={"mobile_pin": orig_pin}))

    def test_memory_governance_endpoints_and_secret_rejection(self):
        client = TestClient(server_main.app)
        bad = client.post("/api/vault/memories", json={"key": "leak", "content": "my api_key is sk-123"})
        self.assertEqual(bad.status_code, 400)

        created = client.post("/api/vault/memories", json={
            "key": "cdp_port_rule", "content": "浏览器统一连接 9222 CDP 端口", "kind": "env",
        })
        self.assertEqual(created.status_code, 200)
        mem = created.json()
        self.assertEqual(mem["key"], "cdp_port_rule")

        listed = client.get("/api/vault/memories").json()
        self.assertTrue(any(item["id"] == mem["id"] for item in listed))

        deleted = client.delete(f"/api/vault/memories/{mem['id']}")
        self.assertEqual(deleted.status_code, 200)
        self.assertFalse(any(item["id"] == mem["id"] for item in client.get("/api/vault/memories").json()))

    def test_native_sensory_loader_seam_fallback_and_hook(self):
        orig = get_sensory_motor()
        orig_info = sensory_backend_info()
        self.addCleanup(lambda: set_sensory_motor(orig, backend_name=orig_info["backend"]))

        set_sensory_motor(PythonSensoryMotor(), backend_name="python")
        self.assertFalse(try_load_native_sensory_motor("_nonexistent_runfold_native_mod"))
        self.assertFalse(sensory_backend_info()["native"])

        fake_provider = MagicMock(spec=PythonSensoryMotor)
        fake_mod = SimpleNamespace(create_sensory_motor=lambda: fake_provider)
        with patch.dict(sys.modules, {"_fake_runfold_native": fake_mod}):
            loaded = try_load_native_sensory_motor("_fake_runfold_native")
        self.assertTrue(loaded)
        self.assertTrue(sensory_backend_info()["native"])
        self.assertEqual(sensory_backend_info()["backend"], "_fake_runfold_native")


if __name__ == "__main__":
    unittest.main()
