"""后台空间/成员/密钥/回收站/规则 API。"""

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


class SpacesApiTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.config, self.client, self.admin, self.space_id = bootstrap_client(self.tmp.name)
        self.client.__enter__()

    def tearDown(self) -> None:
        self.client.__exit__(None, None, None)
        self.tmp.cleanup()

    def test_create_list_and_detail(self) -> None:
        created = self.client.post("/admin/api/spaces", json={"name": "红警复刻"})
        self.assertEqual(created.status_code, 200, created.text)
        space = created.json()["space"]
        self.assertEqual(space["role"], "owner")
        self.assertEqual(space["memoryAccess"], "all")
        self.assertEqual(space["storageMode"], "managed")
        self.assertTrue(space["storagePath"].startswith("spaces/sp_"))
        listed = self.client.get("/admin/api/spaces").json()["spaces"]
        self.assertEqual(len(listed), 2)
        detail = self.client.get(f"/admin/api/spaces/{space['id']}").json()["space"]
        self.assertEqual(detail["stats"]["entries"], 0)
        self.assertIn("settings", detail)

    def test_settings_reject_system_fields(self) -> None:
        response = self.client.patch(f"/admin/api/spaces/{self.space_id}",
                                     json={"settings": {"llm": {"model": "x"}}})
        self.assertEqual(response.status_code, 400, response.text)
        ok = self.client.patch(f"/admin/api/spaces/{self.space_id}",
                               json={"settings": {"retrieval": {"topK": 12}}})
        self.assertEqual(ok.status_code, 200, ok.text)
        self.assertEqual(ok.json()["space"]["settings"]["retrieval"]["topK"], 12)
        bad_cron = self.client.patch(
            f"/admin/api/spaces/{self.space_id}",
            json={"settings": {"distill": {"schedule": "0 3 * *"}}})
        self.assertEqual(bad_cron.status_code, 400, bad_cron.text)
        good_cron = self.client.patch(
            f"/admin/api/spaces/{self.space_id}",
            json={"settings": {"distill": {"schedule": "0 3 * * *"}}})
        self.assertEqual(good_cron.status_code, 200, good_cron.text)

    def test_members_lifecycle(self) -> None:
        member = create_user_with_member(self.config, "member", self.space_id,
                                         role="writer", memory_access="self")
        listed = self.client.get(f"/admin/api/spaces/{self.space_id}/members").json()["members"]
        self.assertEqual(len(listed), 2)
        patched = self.client.patch(
            f"/admin/api/spaces/{self.space_id}/members/{member['user']['id']}",
            json={"role": "admin"})
        self.assertTrue(patched.json()["ok"], patched.text)
        self.assertEqual(patched.json()["member"]["memoryAccess"], "all")
        removed = self.client.delete(
            f"/admin/api/spaces/{self.space_id}/members/{member['user']['id']}")
        self.assertTrue(removed.json()["ok"], removed.text)
        self.assertEqual(len(registry.list_members(self.config["data_dir"], self.space_id)), 1)

    def test_normal_user_only_sees_own_spaces(self) -> None:
        other = registry.create_space(self.config["data_dir"], self.admin["id"], "管理员的另一个空间")
        member = create_user_with_member(self.config, "normal", self.space_id,
                                         role="writer", memory_access="self")
        self.client.post("/admin/api/auth/logout")
        login(self.client, "normal", "user-pass-123")
        mine = self.client.get("/admin/api/spaces").json()["spaces"]
        ids = {space["id"] for space in mine}
        self.assertIn(self.space_id, ids)
        self.assertNotIn(other["id"], ids)
        all_view = self.client.get("/admin/api/spaces?view=all").json()
        self.assertEqual(all_view["view"], "mine")
        forbidden = self.client.get(f"/admin/api/spaces/{other['id']}")
        self.assertEqual(forbidden.status_code, 404)

    def test_delete_requires_confirm_and_goes_to_trash(self) -> None:
        created = self.client.post("/admin/api/spaces", json={"name": "待删"}).json()["space"]
        wrong = self.client.request("DELETE", f"/admin/api/spaces/{created['id']}",
                                    json={"confirm": "nope"})
        self.assertEqual(wrong.status_code, 400)
        deleted = self.client.request("DELETE", f"/admin/api/spaces/{created['id']}",
                                      json={"confirm": "待删"})
        self.assertEqual(deleted.status_code, 200, deleted.text)
        space = registry.get_space(self.config["data_dir"], created["id"])
        self.assertEqual(space["status"], "trashed")
        trash = self.client.get("/admin/api/trash").json()["spaces"]
        self.assertIn(created["id"], [item["id"] for item in trash])
        restored = self.client.post(f"/admin/api/trash/{created['id']}/restore")
        self.assertTrue(restored.json()["ok"], restored.text)
        self.assertEqual(registry.get_space(self.config["data_dir"], created["id"])["status"],
                         "active")

    def test_rules_edit(self) -> None:
        rules = self.client.get(f"/admin/api/spaces/{self.space_id}/rules").json()["rules"]
        self.assertTrue(any(rule["name"] == "experience" for rule in rules))
        current = self.client.get(f"/admin/api/spaces/{self.space_id}/rules/experience").json()["rule"]
        updated = self.client.put(f"/admin/api/spaces/{self.space_id}/rules/experience",
                                  json={"content": current["content"] + "\n## 附加\n- 一条\n"})
        self.assertTrue(updated.json()["ok"], updated.text)
        self.assertNotEqual(updated.json()["rule"]["sha256"], current["sha256"])
        history = self.client.get(
            f"/admin/api/spaces/{self.space_id}/rules/experience/history").json()
        self.assertTrue(history["versions"])

    def test_normal_member_cannot_edit_rules(self) -> None:
        create_user_with_member(self.config, "writer", self.space_id, role="writer",
                                memory_access="self")
        self.client.post("/admin/api/auth/logout")
        login(self.client, "writer", "user-pass-123")
        response = self.client.put(f"/admin/api/spaces/{self.space_id}/rules/experience",
                                   json={"content": "x"})
        self.assertEqual(response.status_code, 403, response.text)


class KeysApiTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.config, self.client, self.admin, self.space_id = bootstrap_client(self.tmp.name)
        self.client.__enter__()

    def tearDown(self) -> None:
        self.client.__exit__(None, None, None)
        self.tmp.cleanup()

    def test_create_requires_grants(self) -> None:
        response = self.client.post("/admin/api/keys", json={"name": "x", "grants": []})
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json()["error"], "grants_required")

    def test_create_rotate_rename_revoke(self) -> None:
        created = self.client.post("/admin/api/keys", json={
            "name": "DSH", "grants": [{"spaceId": self.space_id, "permission": "write"}]},
        ).json()
        self.assertTrue(created["ok"], created)
        token = created["token"]
        self.assertTrue(token.startswith("sgm_"))
        listed = self.client.get("/admin/api/keys").json()["keys"]
        self.assertEqual(len(listed), 1)
        self.assertNotIn(token, str(listed))
        rotated = self.client.post(f"/admin/api/keys/{created['key']['id']}/rotate").json()
        self.assertNotEqual(rotated["token"], token)
        self.assertEqual(rotated["key"]["grants"], created["key"]["grants"])
        renamed = self.client.patch(f"/admin/api/keys/{created['key']['id']}",
                                    json={"name": "改名"}).json()
        self.assertEqual(renamed["key"]["name"], "改名")
        locked = self.client.patch(f"/admin/api/keys/{created['key']['id']}",
                                   json={"grants": [{"spaceId": self.space_id,
                                                     "permission": "read"}]})
        self.assertEqual(locked.status_code, 409)
        self.assertEqual(locked.json()["error"], "key_grants_locked")
        revoked = self.client.post(f"/admin/api/keys/{created['key']['id']}/revoke").json()
        self.assertEqual(revoked["status"], "revoked")
        # 撤销后旧 secret 必须立即失效
        self.assertIsNone(registry.verify_key(self.config["data_dir"], rotated["token"]))

    def test_reader_cannot_create_write_key(self) -> None:
        member = create_user_with_member(self.config, "reader", self.space_id,
                                         role="reader", memory_access="self")
        self.client.post("/admin/api/auth/logout")
        login(self.client, "reader", "user-pass-123")
        response = self.client.post("/admin/api/keys", json={
            "name": "w", "grants": [{"spaceId": self.space_id, "permission": "write"}]})
        self.assertEqual(response.status_code, 403, response.text)
        read_key = self.client.post("/admin/api/keys", json={
            "name": "r", "grants": [{"spaceId": self.space_id, "permission": "read"}]})
        self.assertEqual(read_key.status_code, 200, read_key.text)

    def test_user_only_sees_own_keys(self) -> None:
        member = create_user_with_member(self.config, "limited", self.space_id,
                                         role="writer", memory_access="self")
        make_key(self.config, self.space_id, member["user"]["id"], "read", "member-key")
        self.client.post("/admin/api/auth/logout")
        login(self.client, "limited", "user-pass-123")
        keys = self.client.get("/admin/api/keys").json()["keys"]
        self.assertEqual(len(keys), 1)
        self.assertEqual(keys[0]["ownerUserId"], member["user"]["id"])


if __name__ == "__main__":
    unittest.main()
