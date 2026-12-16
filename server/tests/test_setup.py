"""配置读写：状态、检测、应用、自检、admin 路由与登录。"""

from __future__ import annotations

import json
import os
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import unittest
from fastapi.testclient import TestClient

from server.app import create_app
from server.repositories import db
from server.repositories import observability
from server.repositories import registry
from server.services import setup
from server.tests.support import bootstrap, make_config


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
        self.config = make_config(self.tmp.name)
        self.dir = self.config["data_dir"]
        self._old_config_home = os.environ.get("SG_MEM_CONFIG_DIR")
        os.environ["SG_MEM_CONFIG_DIR"] = os.path.join(self.tmp.name, "config")

    def tearDown(self) -> None:
        if self._old_config_home is None:
            os.environ.pop("SG_MEM_CONFIG_DIR", None)
        else:
            os.environ["SG_MEM_CONFIG_DIR"] = self._old_config_home
        self.tmp.cleanup()

    def test_storage_probe(self) -> None:
        result = setup.probe("storage", {"dataDir": os.path.join(self.tmp.name, "newdir")},
                             self.config)
        self.assertTrue(result["ok"], result)
        self.assertTrue(os.path.isdir(result["dataDir"]))

    def test_embedding_and_llm_probe(self) -> None:
        os.makedirs(self.dir, exist_ok=True)
        db.init_db(self.dir)
        observability.configure(self.dir)
        try:
            server, base = start_stub("embedding")
            try:
                result = setup.probe("embedding",
                                     {"embedding": {"provider": "remote", "baseURL": base,
                                                    "model": "bge-m3"}}, self.config)
                self.assertTrue(result["ok"], result)
                self.assertEqual(result["dimensions"], 3)
            finally:
                server.shutdown()
            embed_rows = observability.list_embed_calls(self.dir, scope="probe")
            self.assertEqual(len(embed_rows), 1)
            self.assertEqual(embed_rows[0]["status"], "ok")
            self.assertEqual(embed_rows[0]["model"], "bge-m3")

            server, base = start_stub("llm")
            try:
                result = setup.probe("llm", {"llm": {"baseURL": base, "model": "stub"}}, self.config)
                self.assertTrue(result["ok"], result)
            finally:
                server.shutdown()
            llm_rows = observability.list_llm_calls(self.dir, scope="probe")
            self.assertEqual(len(llm_rows), 1)
            self.assertEqual(llm_rows[0]["status"], "ok")
            self.assertEqual(llm_rows[0]["model"], "stub")
            self.assertEqual(llm_rows[0]["scope"], "probe")
        finally:
            observability.configure("")

    def test_apply_preserves_unknown_and_marks_complete(self) -> None:
        os.makedirs(self.dir, exist_ok=True)
        path = setup.service_config_path(self.dir)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as handle:
            json.dump({"custom": {"x": 1}}, handle)
        result = setup.apply_setup(self.config, {
            "dataDir": self.dir,
            "adminName": "admin",
            "adminPassword": "test-pass-123",
            "embedding": {"enabled": True, "baseURL": "http://127.0.0.1:11434/v1",
                          "model": "bge-m3"},
            "agent": {"enabled": True, "baseURL": "http://x/v1", "model": "m"},
            "capture": {"enabled": True, "autoDistill": False},
        })
        self.assertTrue(result["ok"], result)
        self.assertFalse(result["restartRequired"])
        written = json.load(open(path, encoding="utf-8"))
        self.assertEqual(os.stat(path).st_mode & 0o777, 0o600)
        self.assertEqual(written["custom"], {"x": 1})
        self.assertIn("completedAt", written["setup"])
        self.assertTrue(setup.completed(written))
        self.assertEqual(len(registry.list_users(self.dir)), 1)

    def test_selfcheck(self) -> None:
        bootstrap(self.config)
        result = setup.selfcheck(self.config)
        self.assertTrue(result["ok"], result)
        self.assertTrue(any(check["name"] == "运行数据库" for check in result["checks"]))


class SetupHttpTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.config = make_config(self.tmp.name)
        bootstrap(self.config)
        self._old_web_dir = os.environ.get("SG_MEM_WEB_DIR")
        os.environ["SG_MEM_WEB_DIR"] = os.path.join(self.tmp.name, "no-web-build")
        self.client = TestClient(create_app(self.config))

    def tearDown(self) -> None:
        self.client.close()
        if self._old_web_dir is None:
            os.environ.pop("SG_MEM_WEB_DIR", None)
        else:
            os.environ["SG_MEM_WEB_DIR"] = self._old_web_dir
        self.tmp.cleanup()

    def test_admin_page_and_login(self) -> None:
        status = self.client.get("/admin").status_code
        self.assertEqual(status, 503)
        self.assertIn("前端尚未构建", self.client.get("/admin").text)
        self.assertEqual(self.client.get("/admin/api/users").status_code, 401)
        response = self.client.post("/admin/api/auth/login",
                                    json={"name": "root", "password": "root-pass-123"})
        self.assertEqual(response.status_code, 200, response.text)
        self.assertTrue(response.json()["ok"])
        self.assertEqual(self.client.get("/admin/api/users").status_code, 200)

    def test_bootstrap_status_requires_no_token(self) -> None:
        response = self.client.get("/admin/api/bootstrap/status")
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.json()["hasAdmin"])

    def test_normal_user_cannot_access_system_api(self) -> None:
        registry.create_user(self.config["data_dir"], "plain", "user", "plain-pass-123",
                             with_space=False)
        self.client.post("/admin/api/auth/logout")
        login = self.client.post("/admin/api/auth/login",
                                 json={"name": "plain", "password": "plain-pass-123"})
        self.assertEqual(login.status_code, 200, login.text)
        self.assertEqual(self.client.get("/admin/api/users").status_code, 403)

    def test_old_setup_paths_are_gone(self) -> None:
        self.assertEqual(self.client.get("/api/setup/status").status_code, 404)
        self.assertEqual(self.client.post("/api/setup/apply", json={}).status_code, 404)
        self.assertEqual(self.client.get("/admin/setup").status_code, 404)


if __name__ == "__main__":
    unittest.main()
