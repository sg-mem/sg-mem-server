"""多用户：注册表、令牌、HTTP 鉴权、库隔离、admin 管理 API。"""

from __future__ import annotations

import json
import os
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import memory_server  # noqa: E402
import memory_store  # noqa: E402
import users  # noqa: E402


class RegistryTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = os.path.join(self.tmp.name, "data")
        os.makedirs(self.dir, exist_ok=True)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_create_verify_rotate(self) -> None:
        created = users.create_user(self.dir, "alice")
        self.assertTrue(created["ok"])
        token = created["token"]
        self.assertTrue(os.path.isdir(created["dataDir"]))
        self.assertEqual(users.verify_token(self.dir, token)["id"], created["user"]["id"])
        self.assertIsNone(users.verify_token(self.dir, "bad"))
        rotated = users.rotate_token(self.dir, created["user"]["id"])
        self.assertNotEqual(rotated["token"], token)
        self.assertIsNone(users.verify_token(self.dir, token))
        self.assertIsNotNone(users.verify_token(self.dir, rotated["token"]))

    def test_duplicate_name_and_last_admin(self) -> None:
        admin = users.create_user(self.dir, "root", "admin")
        self.assertFalse(users.create_user(self.dir, "root", "user")["ok"])
        self.assertFalse(users.delete_user(self.dir, admin["user"]["id"])["ok"])
        user = users.create_user(self.dir, "bob")
        self.assertTrue(users.delete_user(self.dir, user["user"]["id"])["ok"])

    def test_token_not_stored_plain(self) -> None:
        created = users.create_user(self.dir, "carol")
        raw = open(users.registry_path(self.dir), encoding="utf-8").read()
        self.assertNotIn(created["token"], raw)
        self.assertIn(users.hash_token(created["token"]), raw)


class MultiUserHttpTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = os.path.join(self.tmp.name, "data")
        os.makedirs(self.dir, exist_ok=True)
        self.server = None
        self.admin_token = "static-admin"

    def tearDown(self) -> None:
        if self.server is not None:
            self.server.shutdown()
            self.server.server_close()
        self.tmp.cleanup()

    def _start(self) -> int:
        config = {"host": "127.0.0.1", "port": 0, "data_dir": self.dir, "token": "",
                  "adminToken": self.admin_token, "multiUser": True,
                  "embedding": {}, "llm": {}, "capture": {"enabled": True}}
        self.server = memory_server.serve(config)
        port = self.server.server_address[1]
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        return port

    def _call(self, port: int, path: str, payload: dict, token: str | None = None, user_id: str | None = None) -> tuple[int, dict]:
        data = json.dumps(payload).encode("utf-8")
        request = urllib.request.Request(f"http://127.0.0.1:{port}{path}", data=data, method="POST")
        request.add_header("content-type", "application/json")
        if token:
            request.add_header("authorization", f"Bearer {token}")
        if user_id:
            request.add_header("x-sg-mem-user-id", user_id)
        try:
            with urllib.request.urlopen(request, timeout=10) as response:
                return response.status, json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as error:
            return error.code, json.loads(error.read().decode("utf-8"))

    def _get(self, port: int, path: str, token: str | None = None) -> tuple[int, dict]:
        request = urllib.request.Request(f"http://127.0.0.1:{port}{path}", method="GET")
        if token:
            request.add_header("authorization", f"Bearer {token}")
        try:
            with urllib.request.urlopen(request, timeout=10) as response:
                return response.status, json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as error:
            return error.code, json.loads(error.read().decode("utf-8"))

    def test_auth_required_and_health(self) -> None:
        port = self._start()
        status, body = self._get(port, "/health")
        self.assertEqual(status, 200)
        self.assertEqual(body["auth"], "required")
        status, body = self._call(port, "/api/memory/list", {})
        self.assertEqual(status, 401)

    def test_admin_creates_user_and_isolation(self) -> None:
        port = self._start()
        status, created = self._call(port, "/api/users", {"action": "create", "name": "alice"}, self.admin_token)
        self.assertEqual(status, 200, created)
        alice = created["token"]
        status, created_bob = self._call(port, "/api/users", {"action": "create", "name": "bob"}, self.admin_token)
        bob = created_bob["token"]

        status, written = self._call(port, "/api/memory/write", {"type": "note", "title": "Alice 的秘密", "content": "只属于 alice"}, alice)
        self.assertEqual(status, 200, written)
        user_dir = os.path.join(self.dir, "users", created["user"]["id"])
        self.assertTrue(os.path.isdir(os.path.join(user_dir, "resources")))
        self.assertTrue(any(name.endswith(".md") for name in os.listdir(os.path.join(user_dir, "resources"))))

        _, listed = self._call(port, "/api/memory/list", {}, alice)
        self.assertEqual(listed["total"], 1)
        _, listed_bob = self._call(port, "/api/memory/list", {}, bob)
        self.assertEqual(listed_bob["total"], 0)

        _, health = self._get(port, "/health", alice)
        self.assertEqual(health["user"]["name"], "alice")
        self.assertEqual(health["counts"].get("note"), 1)

    def test_user_cannot_admin(self) -> None:
        port = self._start()
        status, created = self._call(port, "/api/users", {"action": "create", "name": "eve"}, self.admin_token)
        status, listed = self._get(port, "/api/users", created["token"])
        self.assertEqual(status, 403)
        self.assertFalse(listed["ok"])

    def test_user_id_must_match_token(self) -> None:
        port = self._start()
        status, created = self._call(port, "/api/users", {"action": "create", "name": "pair"}, self.admin_token)
        token, user_id = created["token"], created["user"]["id"]
        status, ok = self._call(port, "/api/memory/list", {}, token, user_id=user_id)
        self.assertEqual(status, 200, ok)
        status, denied = self._call(port, "/api/memory/list", {}, token, user_id="someone-else")
        self.assertEqual(status, 403)
        self.assertIn("user_id", denied.get("message", ""))

    def test_capture_scoped_per_user(self) -> None:
        port = self._start()
        status, created = self._call(port, "/api/users", {"action": "create", "name": "cap"}, self.admin_token)
        token = created["token"]
        status, result = self._call(port, "/api/capture", {"sessionId": "s", "turn": 1,
                                                           "messages": [{"role": "user", "content": "hi"}]}, token)
        self.assertEqual(status, 200)
        self.assertTrue(result["ok"], result)
        user_dir = os.path.join(self.dir, "users", created["user"]["id"])
        self.assertTrue(os.path.isfile(result["path"]))
        self.assertIn(user_dir, result["path"])


if __name__ == "__main__":
    unittest.main()
