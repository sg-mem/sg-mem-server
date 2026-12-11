"""安装向导：状态、检测、应用、自检、路由与令牌。"""

from __future__ import annotations

import json
import os
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import memory_server  # noqa: E402
import setup  # noqa: E402


class Stub(BaseHTTPRequestHandler):
    kind = "embedding"

    def log_message(self, *_args):  # noqa: A003
        pass

    def do_POST(self):  # noqa: N802
        length = int(self.headers.get("content-length") or 0)
        self.rfile.read(length)
        if self.kind == "embedding":
            payload = {"data": [{"embedding": [0.1, 0.2, 0.3]}]}
        else:
            payload = {"choices": [{"message": {"content": "OK"}}]}
        body = json.dumps(payload).encode()
        self.send_response(200)
        self.send_header("content-type", "application/json")
        self.send_header("content-length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


def start_stub(kind: str) -> tuple[ThreadingHTTPServer, str]:
    Stub.kind = kind
    server = ThreadingHTTPServer(("127.0.0.1", 0), Stub)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server, f"http://127.0.0.1:{server.server_address[1]}/v1"


class SetupFunctionTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = os.path.join(self.tmp.name, "data")
        self.config = {"data_dir": self.dir, "multiUser": False, "embedding": {}, "llm": {}, "agent": {}, "capture": {"enabled": True}}

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_storage_probe(self) -> None:
        result = setup.probe("storage", {"dataDir": os.path.join(self.tmp.name, "newdir")}, self.config)
        self.assertTrue(result["ok"], result)
        self.assertTrue(os.path.isdir(result["dataDir"]))

    def test_embedding_and_llm_probe(self) -> None:
        server, base = start_stub("embedding")
        try:
            result = setup.probe("embedding", {"embedding": {"baseURL": base, "model": "bge-m3"}}, self.config)
            self.assertTrue(result["ok"], result)
            self.assertEqual(result["dimensions"], 3)
        finally:
            server.shutdown()
        server, base = start_stub("llm")
        try:
            result = setup.probe("llm", {"llm": {"baseURL": base, "model": "stub"}}, self.config)
            self.assertTrue(result["ok"], result)
        finally:
            server.shutdown()

    def test_apply_preserves_unknown_and_marks_complete(self) -> None:
        os.makedirs(self.dir, exist_ok=True)
        path = setup.service_config_path(self.dir)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as handle:
            json.dump({"adminToken": "keep-me", "custom": {"x": 1}, "multiUser": False}, handle)
        result = setup.apply_setup(self.config, {
            "dataDir": self.dir, "multiUser": True,
            "adminName": "admin",
            "adminPassword": "test-pass-123",
            "embedding": {"enabled": True, "baseURL": "http://127.0.0.1:11434/v1", "model": "bge-m3"},
            "agent": {"enabled": True, "baseURL": "http://x/v1", "model": "m"},
            "capture": {"enabled": True, "autoDistill": False},
        })
        self.assertTrue(result["ok"], result)
        self.assertTrue(result["restartRequired"])
        written = json.load(open(path, encoding="utf-8"))
        self.assertEqual(written["adminToken"], "keep-me")
        self.assertEqual(written["custom"], {"x": 1})
        self.assertTrue(written["multiUser"])
        self.assertIn("completedAt", written["setup"])
        self.assertTrue(setup.completed(written))

    def test_selfcheck(self) -> None:
        result = setup.selfcheck(self.dir, self.config)
        self.assertTrue(result["checks"][0]["ok"], result)
        self.assertTrue(os.path.isfile(os.path.join(self.dir, "MEMORY.md")))


class SetupHttpTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        config = {"host": "127.0.0.1", "port": 0, "data_dir": os.path.join(self.tmp.name, "data"),
                  "token": "", "adminToken": "", "multiUser": False, "embedding": {}, "llm": {}, "agent": {},
                  "capture": {"enabled": True}}
        self.server = memory_server.serve(config)
        self.port = self.server.server_address[1]
        self.token = memory_server.MemoryHandler.config["setupToken"]
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def tearDown(self) -> None:
        self.server.shutdown()
        self.server.server_close()
        self.tmp.cleanup()

    def _request(self, path: str, payload: dict | None = None, token: str | None = None) -> tuple[int, str]:
        data = None if payload is None else json.dumps(payload).encode()
        request = urllib.request.Request(f"http://127.0.0.1:{self.port}{path}", data=data, method="GET" if payload is None else "POST")
        request.add_header("content-type", "application/json")
        if token:
            request.add_header("x-setup-token", token)
        try:
            with urllib.request.urlopen(request, timeout=10) as response:
                return response.status, response.read().decode()
        except urllib.error.HTTPError as error:
            return error.code, error.read().decode()

    def test_page_and_token(self) -> None:
        # /setup 已并入 /admin（首次初始化走 /api/bootstrap/init-admin）
        status, body = self._request("/setup")
        # _request 跟随了重定向到 /admin（urllib 默认跟随），应返回管理台
        self.assertEqual(status, 200, body[:200])
        self.assertIn("sg-mem 管理台", body)

    def test_requires_setup_token(self) -> None:
        status, _ = self._request("/api/setup/status")
        self.assertEqual(status, 403)
        status, body = self._request("/api/setup/status", token=self.token)
        self.assertEqual(status, 200, body[:200])
        parsed = json.loads(body)
        self.assertFalse(parsed["completed"])

    def test_apply_then_redirect(self) -> None:
        payload = {"dataDir": os.path.join(self.tmp.name, "data"), "multiUser": False,
                   "embedding": {"enabled": False}, "capture": {"enabled": True}}
        status, body = self._request("/api/setup/apply", payload, self.token)
        self.assertEqual(status, 200, body[:300])
        parsed = json.loads(body)
        self.assertTrue(parsed["restartRequired"])
        class NoRedirect(urllib.request.HTTPRedirectHandler):
            def redirect_request(self, *_args, **_kwargs):
                return None
        opener = urllib.request.build_opener(NoRedirect)
        try:
            opener.open(f"http://127.0.0.1:{self.port}/setup", timeout=10)
        except urllib.error.HTTPError as error:
            self.assertEqual(error.code, 302)
            self.assertEqual(error.headers.get("location"), "/admin")


if __name__ == "__main__":
    unittest.main()
