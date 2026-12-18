import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.frontend import mount_frontend


class FrontendTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        (self.root / "index.html").write_text("studio")
        (self.root / "icon.svg").write_text("icon")

    def client(self, frozen=False, dev=""):
        app = FastAPI()

        @app.get("/api/health")
        def health():
            return {"status": "ok"}

        with patch.dict(os.environ, AUTOFORGE_VITE_PORT=dev):
            mount_frontend(app, self.root, frozen=frozen)
        return TestClient(app, base_url="http://localhost:18766", client=("127.0.0.1", 51000),
                          follow_redirects=False)

    def test_dev_redirect_keeps_query_and_excludes_api_and_remote(self):
        client = self.client(dev="5212")
        for route in ["/?check_update=1", "/mobile?pin=123456", "/index.html"]:
            self.assertEqual(client.get(route).headers["location"], "http://127.0.0.1:5212" + route)
        self.assertEqual(client.get("/api/health").json()["status"], "ok")
        self.assertEqual(client.get("/?runo=1").text, "studio")
        self.assertEqual(client.get("/mobile", headers={"x-forwarded-for": "relay"}).text, "studio")
        self.assertEqual(client.get("http://pc.local/mobile").text, "studio")

    def test_only_versioned_bundles_are_immutable(self):
        assets = self.root / "assets"
        assets.mkdir()
        client = self.client()
        for name in ["MobileApp-aB12_c-3.js", "index-1abcD234.css", "index.js"]:
            (assets / name).write_text("bundle")
            result = client.get("/assets/" + name)
            self.assertEqual(result.status_code, 200)
            self.assertEqual("immutable" in result.headers.get("cache-control", ""), name != "index.js")
        self.assertEqual(client.get("/mobile").headers["cache-control"], "no-cache")
        self.assertNotIn("immutable", client.get("/icon.svg").headers.get("cache-control", ""))

    def test_builtin_frontend_and_missing_files(self):
        for client in [self.client(), self.client(frozen=True, dev="5173")]:
            for route in ["/", "/mobile", "/index.html"]:
                self.assertEqual(client.get(route).text, "studio")
            self.assertEqual(client.get("/mobile/?pin=1").headers["location"], "/mobile?pin=1")
            self.assertEqual(client.get("/icon.svg").text, "icon")
            for route in ["/api/missing", "/assets/missing.js", "/mobile-other", "/unknown"]:
                self.assertEqual(client.get(route).status_code, 404)
