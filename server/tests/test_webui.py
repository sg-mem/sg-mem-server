"""管理台前端托管：SPA 静态服务、深链接回退、会话探测与 admin 域记忆接口。"""

from __future__ import annotations

import os
import tempfile
from types import SimpleNamespace

import unittest
from fastapi.testclient import TestClient

from server.api.auth import is_loopback
from server.app import create_app
from server.repositories import memory_store
from server.repositories import registry
from server.tests.support import bootstrap, make_config


INDEX_MARKER = "sg-mem 管理台 · index"


def _write_dist(root: str) -> None:
    os.makedirs(os.path.join(root, "assets"), exist_ok=True)
    with open(os.path.join(root, "index.html"), "w", encoding="utf-8") as handle:
        handle.write(f"<!doctype html><html><body><div id=\"app\"></div>"
                     f"<script type=\"module\" src=\"/admin/assets/app.js\"></script>"
                     f"<title>{INDEX_MARKER}</title></body></html>")
    with open(os.path.join(root, "assets", "app.js"), "w", encoding="utf-8") as handle:
        handle.write("console.log('sgm-admin')\n")


class WebHostTests(unittest.TestCase):
    """用临时配置与临时 dist 验证 /admin 托管行为，不依赖仓库里是否构建过前端。"""

    def _client(self, web_dir: str | None) -> TestClient:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        config = make_config(self.tmp.name)
        bootstrap(config)
        self.data = config["data_dir"]
        self.space_id = registry.list_spaces(self.data, user_id=registry.list_users(self.data)[0]["id"],
                                            view="mine")[0]["id"]
        old_env = os.environ.get("SG_MEM_WEB_DIR")
        self.addCleanup(lambda: (os.environ.__setitem__("SG_MEM_WEB_DIR", old_env)
                                 if old_env is not None
                                 else os.environ.pop("SG_MEM_WEB_DIR", None)))
        if web_dir is None:
            os.environ["SG_MEM_WEB_DIR"] = os.path.join(self.tmp.name, "missing-dist")
        else:
            os.environ["SG_MEM_WEB_DIR"] = web_dir
        client = TestClient(create_app(config))
        client.__enter__()
        self.addCleanup(client.__exit__, None, None, None)
        return client

    # ---- 无产物 ----

    def test_missing_build_shows_hint(self) -> None:
        client = self._client(None)
        response = client.get("/admin")
        self.assertEqual(response.status_code, 503)
        self.assertIn("前端尚未构建", response.text)
        self.assertEqual(client.get("/health").status_code, 200)
        self.assertEqual(client.get("/admin/api/users").status_code, 401)

    # ---- 有产物 ----

    def test_spa_index_and_deep_links(self) -> None:
        dist = os.path.join(self.tmp_dir(), "dist")
        _write_dist(dist)
        client = self._client(dist)
        for path in ("/admin", "/admin/", "/admin/users", "/admin/search",
                     "/admin/setup", "/admin/setup/"):
            response = client.get(path)
            self.assertEqual(response.status_code, 200, path)
            self.assertIn(INDEX_MARKER, response.text)
            self.assertEqual(response.headers.get("cache-control"), "no-store")

    def test_assets_are_cached_and_missing_asset_404(self) -> None:
        dist = os.path.join(self.tmp_dir(), "dist")
        _write_dist(dist)
        client = self._client(dist)
        response = client.get("/admin/assets/app.js")
        self.assertEqual(response.status_code, 200)
        self.assertIn("sgm-admin", response.text)
        self.assertIn("immutable", response.headers.get("cache-control", ""))
        self.assertEqual(client.get("/admin/assets/missing.js").status_code, 404)

    def test_unknown_admin_api_is_json_404(self) -> None:
        dist = os.path.join(self.tmp_dir(), "dist")
        _write_dist(dist)
        client = self._client(dist)
        response = client.get("/admin/api/does-not-exist")
        self.assertEqual(response.status_code, 404)
        self.assertEqual(response.json()["error"], "not_found")
        self.assertNotIn(INDEX_MARKER, response.text)

    def test_path_traversal_stays_inside_dist(self) -> None:
        dist = os.path.join(self.tmp_dir(), "dist")
        _write_dist(dist)
        client = self._client(dist)
        response = client.get("/admin/..%2f..%2fserver%2fapp.py")
        self.assertNotIn("def create_app", response.text)
        self.assertIn(INDEX_MARKER, response.text)

    def tmp_dir(self) -> str:
        path = tempfile.mkdtemp()
        self.addCleanup(lambda: __import__("shutil").rmtree(path, ignore_errors=True))
        return path

    # ---- 会话探测 ----

    def test_session_probe_anonymous(self) -> None:
        client = self._client(None)
        body = client.get("/admin/api/auth/session").json()
        self.assertTrue(body["ok"])
        self.assertTrue(body["hasAdmin"])
        self.assertIsNone(body["user"])
        self.assertIsNone(body["expiresAt"])

    def test_loopback_helper_rejects_private_network(self) -> None:
        def request(host: str) -> SimpleNamespace:
            return SimpleNamespace(client=SimpleNamespace(host=host))

        for host in ("127.0.0.1", "127.1.2.3", "::1", "::ffff:127.0.0.1"):
            self.assertTrue(is_loopback(request(host)), host)
        for host in ("192.168.4.107", "10.0.0.5", "172.16.0.2", "testclient", ""):
            self.assertFalse(is_loopback(request(host)), host)

    def test_security_headers(self) -> None:
        client = self._client(None)
        response = client.get("/health")
        self.assertEqual(response.headers.get("x-content-type-options"), "nosniff")
        self.assertEqual(response.headers.get("x-frame-options"), "DENY")
        self.assertEqual(response.headers.get("referrer-policy"), "no-referrer")
        self.assertIn("frame-ancestors 'none'",
                      response.headers.get("content-security-policy", ""))

    def test_cross_origin_admin_write_rejected_with_cookie(self) -> None:
        client = self._client(None)
        self.assertEqual(client.post("/admin/api/auth/login", json={
            "name": "root", "password": "root-pass-123"}).status_code, 200)
        before = len(registry.list_spaces(self.data, user_id=None, view="all"))
        blocked = client.post("/admin/api/spaces", json={"name": "csrf-space"},
                              headers={"origin": "http://evil.example"})
        self.assertEqual(blocked.status_code, 403, blocked.text)
        self.assertEqual(len(registry.list_spaces(self.data, user_id=None, view="all")), before)
        allowed = client.post("/admin/api/spaces", json={"name": "same-origin-space"},
                              headers={"origin": "http://testserver"})
        self.assertEqual(allowed.status_code, 200, allowed.text)

    def test_login_rate_limited_after_repeated_failures(self) -> None:
        client = self._client(None)
        for _ in range(5):
            failed = client.post("/admin/api/auth/login",
                                 json={"name": "root", "password": "wrong-pass"})
            self.assertEqual(failed.status_code, 401)
        blocked = client.post("/admin/api/auth/login",
                              json={"name": "root", "password": "root-pass-123"})
        self.assertEqual(blocked.status_code, 429)
        self.assertEqual(blocked.json()["error"], "too_many_attempts")

    def test_password_change_requires_old_password_and_revokes_other_sessions(self) -> None:
        client = self._client(None)
        first = client.post("/admin/api/auth/login", json={
            "name": "root", "password": "root-pass-123"}).json()["token"]
        client.cookies.clear()
        second = client.post("/admin/api/auth/login", json={
            "name": "root", "password": "root-pass-123"}).json()["token"]
        client.cookies.clear()
        first_headers = {"authorization": f"Bearer {first}"}
        second_headers = {"authorization": f"Bearer {second}"}
        self.assertEqual(client.get("/admin/api/auth/session",
                                    headers=second_headers).json()["user"]["name"], "root")

        missing_old = client.post("/admin/api/me/password", headers=first_headers,
                                  json={"password": "new-root-pass-123"})
        self.assertEqual(missing_old.status_code, 400)
        wrong_old = client.post("/admin/api/me/password", headers=first_headers, json={
            "oldPassword": "not-the-password", "password": "new-root-pass-123"})
        self.assertEqual(wrong_old.status_code, 401)

        changed = client.post("/admin/api/me/password", headers=first_headers, json={
            "oldPassword": "root-pass-123", "password": "new-root-pass-123"})
        self.assertEqual(changed.status_code, 200, changed.text)
        # 当前会话保留；另一会话被立即撤销。
        self.assertEqual(client.get("/admin/api/auth/session",
                                    headers=first_headers).json()["user"]["name"], "root")
        self.assertIsNone(client.get("/admin/api/auth/session",
                                     headers=second_headers).json()["user"])
        self.assertEqual(client.post("/admin/api/auth/login", json={
            "name": "root", "password": "root-pass-123"}).status_code, 401)
        self.assertEqual(client.post("/admin/api/auth/login", json={
            "name": "root", "password": "new-root-pass-123"}).status_code, 200)

    def test_session_probe_after_login_and_logout(self) -> None:
        client = self._client(None)
        login = client.post("/admin/api/auth/login",
                            json={"name": "root", "password": "root-pass-123"})
        self.assertEqual(login.status_code, 200, login.text)
        self.assertIn("sg_mem_admin", login.cookies)
        body = client.get("/admin/api/auth/session").json()
        self.assertEqual(body["user"]["name"], "root")
        self.assertGreater(body["expiresAt"], 0)
        self.assertEqual(client.post("/admin/api/auth/logout").status_code, 200)
        self.assertIsNone(client.get("/admin/api/auth/session").json()["user"])

    # ---- admin 域记忆接口（修复原管理台用 admin session 调 /api/v1 必然 401） ----

    def test_admin_memory_search_and_read(self) -> None:
        client = self._client(None)
        written = memory_store.write_entry(
            os.path.join(self.data, "spaces", self.space_id),
            {"type": "preference", "title": "检索样式", "content": "管理台用 Element Plus。",
             "tags": ["管理台"]}, layer="self", author=registry.list_users(self.data)[0]["id"])
        self.assertTrue(written["ok"], written)
        login = client.post("/admin/api/auth/login",
                            json={"name": "root", "password": "root-pass-123"})
        self.assertEqual(login.status_code, 200, login.text)
        found = client.post("/admin/api/memory/search", json={"query": "管理台", "limit": 5},
                            headers={"x-sg-mem-space": self.space_id})
        self.assertEqual(found.status_code, 200, found.text)
        payload = found.json()
        self.assertTrue(payload["ok"])
        self.assertGreaterEqual(payload["total"], 1)
        uri = payload["results"][0]["uri"]
        entry = client.post("/admin/api/memory/read", json={"uri": uri},
                            headers={"x-sg-mem-space": self.space_id})
        self.assertEqual(entry.status_code, 200)
        self.assertIn("Element Plus", entry.json()["content"])

    def test_admin_memory_requires_login(self) -> None:
        client = self._client(None)
        self.assertEqual(client.post("/admin/api/memory/search",
                                     json={"query": "x"},
                                     headers={"x-sg-mem-space": self.space_id}).status_code, 401)


if __name__ == "__main__":
    unittest.main()
