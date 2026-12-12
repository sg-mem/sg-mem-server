"""client API：key 空间解析、读写权限、self/all 可见范围、共享。"""

from __future__ import annotations

import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import registry  # noqa: E402
from support import (bootstrap_client, create_user_with_member, login,  # noqa: E402
                     make_key)


class ClientApiTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.config, self.client, self.admin, self.space_id = bootstrap_client(self.tmp.name)
        self.client.__enter__()
        self.self_user = create_user_with_member(self.config, "self-user", self.space_id,
                                                 role="writer", memory_access="self")
        self.all_user = create_user_with_member(self.config, "all-user", self.space_id,
                                                role="writer", memory_access="all")
        self.other_self_user = create_user_with_member(
            self.config, "other-self", self.space_id, role="writer", memory_access="self")
        self.self_key = make_key(self.config, self.space_id, self.self_user["user"]["id"],
                                 "write", "self-key")["token"]
        self.all_key = make_key(self.config, self.space_id, self.all_user["user"]["id"],
                                "write", "all-key")["token"]
        self.other_key = make_key(self.config, self.space_id,
                                  self.other_self_user["user"]["id"], "write", "other-key")["token"]
        self.read_key = make_key(self.config, self.space_id, self.self_user["user"]["id"],
                                 "read", "read-key")["token"]

    def tearDown(self) -> None:
        self.client.__exit__(None, None, None)
        self.tmp.cleanup()

    def _headers(self, token: str, space: str | None = None) -> dict[str, str]:
        headers = {"authorization": f"Bearer {token}"}
        if space:
            headers["x-sg-mem-space"] = space
        return headers

    def _write(self, token: str, title: str, **extra) -> dict:
        body = {"type": "note", "title": title, "content": "内容 " + title, **extra}
        response = self.client.post("/api/v1/memory/write", json=body,
                                    headers=self._headers(token))
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    def test_single_grant_key_omits_space(self) -> None:
        written = self._write(self.self_key, "唯一空间")
        self.assertTrue(written["ok"], written)
        self.assertEqual(written["spaceId"], self.space_id)
        self.assertTrue(written["uri"].startswith("user/"))

    def test_unauthorized(self) -> None:
        response = self.client.post("/api/v1/memory/list", json={})
        self.assertEqual(response.status_code, 401)
        response = self.client.post("/api/v1/memory/list", json={},
                                    headers={"authorization": "Bearer bad"})
        self.assertEqual(response.status_code, 401)

    def test_multi_grant_requires_space(self) -> None:
        created = registry.create_space(self.config["data_dir"], self.admin["id"], "第二空间")
        key = make_key(self.config, created["id"], self.admin["id"], "write", "multi")
        # make_key 只关联一个空间；直接追加一个 grant 需要走 registry（测试里直接建第二个 key 合并）
        key2 = make_key(self.config, self.space_id, self.admin["id"], "write", "multi-2")
        import db
        with db.write_tx(self.config["data_dir"]) as conn:
            conn.execute("INSERT INTO api_key_grants(key_id, space_id, permission, created_at) "
                         "VALUES(?,?, 'write', '2026-01-01T00:00:00+08:00')",
                         (key2["key"]["id"], created["id"]))
        response = self.client.post("/api/v1/memory/list", json={},
                                    headers=self._headers(key2["token"]))
        self.assertEqual(response.status_code, 400, response.text)
        self.assertEqual(response.json()["error"], "space_required")
        ok = self.client.post("/api/v1/memory/list", json={},
                              headers=self._headers(key2["token"], created["id"]))
        self.assertEqual(ok.status_code, 200, ok.text)
        missing = self.client.post("/api/v1/memory/list", json={},
                                   headers=self._headers(key2["token"], "sp_not_mine"))
        self.assertEqual(missing.status_code, 404)

    def test_read_key_cannot_write(self) -> None:
        response = self.client.post("/api/v1/memory/write",
                                    json={"type": "note", "title": "x", "content": "y"},
                                    headers=self._headers(self.read_key))
        self.assertEqual(response.status_code, 403)
        write = self._write(self.self_key, "可写")
        # 只读 key 仍可读自己可见的条目
        read = self.client.post("/api/v1/memory/read", json={"uri": write["uri"]},
                                headers=self._headers(self.read_key))
        self.assertEqual(read.status_code, 200, read.text)

    def test_self_user_cannot_read_other_self(self) -> None:
        other = self._write(self.other_key, "别人的私有")
        response = self.client.post("/api/v1/memory/read", json={"uri": other["uri"]},
                                    headers=self._headers(self.self_key))
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json()["error"], "entry_not_found")
        listed = self.client.post("/api/v1/memory/list", json={},
                                  headers=self._headers(self.self_key))
        uris = [item["uri"] for item in listed.json()["entries"]]
        self.assertNotIn(other["uri"], uris)

    def test_all_user_can_read_other_self_but_not_write(self) -> None:
        other = self._write(self.other_key, "all 可读")
        read = self.client.post("/api/v1/memory/read", json={"uri": other["uri"]},
                                headers=self._headers(self.all_key))
        self.assertEqual(read.status_code, 200, read.text)
        self.assertTrue(read.json()["readOnly"])
        edit = self.client.post("/api/v1/memory/edit",
                                json={"uri": other["uri"], "old": "内容", "new": "改"},
                                headers=self._headers(self.all_key))
        self.assertEqual(edit.status_code, 403)

    def test_removed_member_self_no_longer_visible(self) -> None:
        other = self._write(self.other_key, "被移除成员")
        read = self.client.post("/api/v1/memory/read", json={"uri": other["uri"]},
                                headers=self._headers(self.all_key))
        self.assertEqual(read.status_code, 200, read.text)
        registry.remove_member(self.config["data_dir"], self.space_id,
                               self.other_self_user["user"]["id"])
        denied = self.client.post("/api/v1/memory/read", json={"uri": other["uri"]},
                                  headers=self._headers(self.all_key))
        self.assertEqual(denied.status_code, 400)
        self.assertEqual(denied.json()["error"], "entry_not_found")

    def test_owner_can_delete_other_self_with_audit(self) -> None:
        other = self._write(self.other_key, "代删目标")
        response = self.client.post("/api/v1/memory/forget",
                                    json={"uri": other["uri"], "confirm": True},
                                    headers=self._headers(self.read_key))
        self.assertEqual(response.status_code, 403)
        # 用 admin 的 session（后台接口）
        response = self.client.post("/admin/api/memory/forget",
                                    json={"uri": other["uri"], "confirm": True,
                                          "reason": "测试代删"},
                                    headers={"x-sg-mem-space": self.space_id})
        self.assertEqual(response.status_code, 200, response.text)
        self.assertTrue(response.json()["ok"], response.json())
        events = registry.list_audit(self.config["data_dir"], space_id=self.space_id)
        self.assertTrue(any(event["action"] == "memory.forget" for event in events))

    def test_share_copies_to_public(self) -> None:
        own = self._write(self.self_key, "可共享经验", type="experience")
        response = self.client.post("/api/v1/memory/share", json={"uri": own["uri"]},
                                    headers=self._headers(self.self_key))
        self.assertEqual(response.status_code, 200, response.text)
        shared = response.json()
        self.assertTrue(shared["ok"], shared)
        self.assertTrue(shared["uri"].startswith("public/"))
        self.assertIsNotNone(registry.get_space(self.config["data_dir"], self.space_id))
        read = self.client.post("/api/v1/memory/read", json={"uri": shared["uri"]},
                                headers=self._headers(self.self_key))
        self.assertEqual(read.json()["layer"], "space")

    def test_spaces_endpoints(self) -> None:
        spaces = self.client.get("/api/v1/spaces", headers=self._headers(self.self_key))
        self.assertTrue(spaces.json()["ok"])
        self.assertEqual(spaces.json()["spaces"][0]["id"], self.space_id)
        current = self.client.get("/api/v1/space", headers=self._headers(self.self_key))
        self.assertEqual(current.json()["space"]["role"], "writer")
        self.assertEqual(current.json()["space"]["memoryAccess"], "self")

    def test_admin_session_cannot_call_client_api(self) -> None:
        login(self.client)
        response = self.client.post("/api/v1/memory/list", json={})
        self.assertEqual(response.status_code, 401)


if __name__ == "__main__":
    unittest.main()
