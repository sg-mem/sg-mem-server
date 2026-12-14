"""后台空间/成员/密钥/回收站/规则 API。"""

from __future__ import annotations

import tempfile

import unittest
from unittest import mock

from server.repositories import registry
from server.tests.support import (bootstrap_client, create_user_with_member, login,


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

    def test_soul_admin_replace_and_conflict(self) -> None:
        empty = self.client.get(f"/admin/api/spaces/{self.space_id}/soul").json()
        self.assertTrue(empty["ok"], empty)
        self.assertFalse(empty["soul"]["exists"])
        self.assertTrue(empty["canEdit"])

        saved = self.client.put(f"/admin/api/spaces/{self.space_id}/soul",
                                json={"content": "# 人物画像\n\n语气直接。"})
        self.assertEqual(saved.status_code, 200, saved.text)
        body = saved.json()
        self.assertTrue(body["soul"]["exists"], body)
        updated = body["soul"]["updated"]

        conflict = self.client.put(f"/admin/api/spaces/{self.space_id}/soul",
                                   json={"content": "x", "expectedUpdated": "2000-01-01T00:00:00+08:00"})
        self.assertEqual(conflict.status_code, 409, conflict.text)
        self.assertEqual(conflict.json()["error"], "conflict")

        cleared = self.client.put(f"/admin/api/spaces/{self.space_id}/soul",
                                  json={"content": "", "expectedUpdated": updated})
        self.assertEqual(cleared.status_code, 200, cleared.text)
        self.assertFalse(cleared.json()["soul"]["exists"])

    def test_soul_history_and_rollback(self) -> None:
        first = self.client.put(f"/admin/api/spaces/{self.space_id}/soul",
                                json={"content": "# 人物画像\n\n第一版"}).json()
        second = self.client.put(f"/admin/api/spaces/{self.space_id}/soul",
                                 json={"content": "# 人物画像\n\n第二版"}).json()
        history = self.client.get(f"/admin/api/spaces/{self.space_id}/soul/history").json()
        self.assertTrue(history["ok"], history)
        self.assertGreaterEqual(len(history["versions"]), 1)
        name = history["versions"][0]["name"]
        version = self.client.get(f"/admin/api/spaces/{self.space_id}/soul/history/{name}").json()
        self.assertIn("第一版", version["version"]["content"])

        conflict = self.client.post(f"/admin/api/spaces/{self.space_id}/soul/rollback",
                                    json={"name": name, "expectedUpdated": "2000-01-01T00:00:00+08:00"})
        self.assertEqual(conflict.status_code, 409, conflict.text)

        restored = self.client.post(f"/admin/api/spaces/{self.space_id}/soul/rollback",
                                    json={"name": name,
                                          "expectedUpdated": second["soul"]["updated"]})
        self.assertEqual(restored.status_code, 200, restored.text)
        self.assertIn("第一版", restored.json()["soul"]["content"])
        self.assertEqual(first["soul"]["charCount"], restored.json()["soul"]["charCount"])

    def test_soul_admin_merge_requires_agent(self) -> None:
        response = self.client.put(f"/admin/api/spaces/{self.space_id}/soul",
                                   json={"content": "补充", "mode": "merge"})
        self.assertEqual(response.status_code, 400, response.text)
        self.assertIn("未启用", response.json()["message"])

    def test_soul_admin_merge_mocked(self) -> None:
        with mock.patch("server.domain.agent.merge_soul",
                        return_value={"ok": True, "exists": True, "charCount": 3,
                                      "updated": "2026-12-13T00:00:00+08:00",
                                      "merged": True, "model": "stub"}):
            response = self.client.put(f"/admin/api/spaces/{self.space_id}/soul",
                                       json={"content": "补充", "mode": "merge"})
        self.assertEqual(response.status_code, 200, response.text)
        self.assertTrue(response.json()["merged"])
        self.assertEqual(response.json()["mode"], "merge")

    def test_soul_space_editing_requires_manager(self) -> None:
        member = create_user_with_member(self.config, "soul-writer", self.space_id,
                                         role="writer", memory_access="self")
        self.client.post("/admin/api/auth/logout")
        login(self.client, "soul-writer", "user-pass-123")
        read_space = self.client.get(f"/admin/api/spaces/{self.space_id}/soul",
                                     params={"layer": "space"}).json()
        self.assertTrue(read_space["ok"], read_space)
        self.assertFalse(read_space["canEdit"])
        denied = self.client.put(f"/admin/api/spaces/{self.space_id}/soul",
                                 json={"content": "团队画像", "layer": "space"})
        self.assertEqual(denied.status_code, 403, denied.text)
        own = self.client.put(f"/admin/api/spaces/{self.space_id}/soul",
                              json={"content": "# 我的画像"})
        self.assertEqual(own.status_code, 200, own.text)
        self.assertIn("我的画像", own.json()["soul"]["content"])
        self.assertEqual(member["spaceId"], self.space_id)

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
        updated = self.client.patch(f"/admin/api/keys/{created['key']['id']}",
                                    json={"grants": [{"spaceId": self.space_id,
                                                      "permission": "read"}]})
        self.assertEqual(updated.status_code, 200, updated.text)
        self.assertEqual(updated.json()["key"]["grants"][0]["permission"], "read")
        locked = self.client.patch(f"/admin/api/keys/{created['key']['id']}",
                                   json={"expiresAt": "2030-01-01T00:00:00+08:00"})
        self.assertEqual(locked.status_code, 409)
        self.assertEqual(locked.json()["error"], "key_expires_locked")
        revoked = self.client.post(f"/admin/api/keys/{created['key']['id']}/revoke").json()
        self.assertEqual(revoked["status"], "revoked")
        # 撤销后旧 secret 必须立即失效
        self.assertIsNone(registry.verify_key(self.config["data_dir"], rotated["token"]))

    def test_delete_user_removes_agent_sessions(self) -> None:
        from server.repositories import agent_sessions

        member = create_user_with_member(self.config, "tmp-user", self.space_id)
        user_id = member["user"]["id"]
        session = agent_sessions.create_session(self.config["data_dir"], self.space_id, user_id)
        agent_sessions.append_message(self.config["data_dir"], session["id"], self.space_id,
                                      user_id, role="user", content="hi")
        response = self.client.delete(f"/admin/api/users/{user_id}")
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(agent_sessions.list_sessions(self.config["data_dir"], self.space_id,
                                                      user_id), [])

    def test_purge_space_removes_agent_sessions(self) -> None:
        from server.repositories import agent_sessions
        from server.repositories import db

        session = agent_sessions.create_session(self.config["data_dir"], self.space_id,
                                                self.admin["id"])
        agent_sessions.append_message(self.config["data_dir"], session["id"], self.space_id,
                                      self.admin["id"], role="user", content="hi")
        registry.mark_trashed(self.config["data_dir"], self.space_id, from_path="trash/sp_1")
        registry.purge_space(self.config["data_dir"], self.space_id,
                             actor_user_id=self.admin["id"])
        self.assertEqual(agent_sessions.list_sessions(self.config["data_dir"], self.space_id,
                                                      self.admin["id"]), [])
        with db.connection(self.config["data_dir"]) as conn:
            count = conn.execute("SELECT COUNT(*) AS n FROM agent_messages WHERE session_id = ?",
                                 (session["id"],)).fetchone()["n"]
        self.assertEqual(count, 0)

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

    def test_capture_list_api(self) -> None:
        token = make_key(self.config, self.space_id, self.admin["id"], "write")["token"]
        written = self.client.post("/api/v1/capture", json={
            "sessionId": "api-capture", "title": "自测",
            "messages": [{"role": "user", "content": "你好"}],
        }, headers={"authorization": f"Bearer {token}",
                    "x-sg-mem-space": self.space_id})
        self.assertEqual(written.status_code, 200, written.text)

        listed = self.client.post(f"/admin/api/spaces/{self.space_id}/captures",
                                  json={"limit": 10})
        self.assertEqual(listed.status_code, 200, listed.text)
        payload = listed.json()
        self.assertTrue(payload["ok"], payload)
        self.assertEqual(payload["entries"][0]["sessionId"], "api-capture")
        self.assertEqual(payload["entries"][0]["messages"][0]["content"], "你好")

    def test_default_memory_access_applies_to_new_member(self) -> None:
        self.config["spaces"]["defaultMemoryAccess"] = "all"
        user = registry.create_user(self.config["data_dir"], "default-access-2", "user",
                                    password="pass-123456", with_space=False)["user"]
        response = self.client.post(f"/admin/api/spaces/{self.space_id}/members",
                                    json={"userId": user["id"], "role": "writer"})
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["member"]["memoryAccess"], "all")

    def test_space_backup_create_restore_api(self) -> None:
        token = make_key(self.config, self.space_id, self.admin["id"], "write")["token"]
        headers = {"authorization": f"Bearer {token}", "x-sg-mem-space": self.space_id}
        first = self.client.post("/api/v1/memory/write", json={
            "type": "note", "title": "备份前", "content": "before"}, headers=headers)
        self.assertEqual(first.status_code, 200, first.text)

        created = self.client.post(f"/admin/api/spaces/{self.space_id}/backups")
        self.assertEqual(created.status_code, 200, created.text)
        name = created.json()["name"]

        second = self.client.post("/api/v1/memory/write", json={
            "type": "note", "title": "备份后", "content": "after"}, headers=headers)
        self.assertEqual(second.status_code, 200, second.text)

        restored = self.client.post(f"/admin/api/spaces/{self.space_id}/backups/{name}/restore",
                                    json={"confirm": True})
        self.assertEqual(restored.status_code, 200, restored.text)
        listed = self.client.post("/api/v1/memory/list", json={}, headers=headers)
        titles = [item["title"] for item in listed.json()["entries"]]
        self.assertIn("备份前", titles)
        self.assertNotIn("备份后", titles)

        backups = self.client.get(f"/admin/api/spaces/{self.space_id}/backups")
        self.assertEqual(backups.status_code, 200, backups.text)
        self.assertGreaterEqual(len(backups.json()["backups"]), 2)

    def test_distill_uses_space_model_setting(self) -> None:
        patched = self.client.patch(f"/admin/api/spaces/{self.space_id}",
                                    json={"settings": {"distill": {"model": "space-model"}}})
        self.assertEqual(patched.status_code, 200, patched.text)
        with mock.patch("server.services.spaces.distill.distill_space") as distill_run:
            distill_run.return_value = {"ok": True, "drafts": [], "dropped": []}
            response = self.client.post(f"/admin/api/spaces/{self.space_id}/distill", json={})
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(distill_run.call_args[0][1]["model"], "space-model")

    def test_purge_removes_space_backups(self) -> None:
        from server.repositories import storage
        created = self.client.post(f"/admin/api/spaces/{self.space_id}/backups")
        self.assertEqual(created.status_code, 200, created.text)
        self.assertTrue(storage.list_space_backups(self.config["data_dir"], self.space_id))

        deleted = self.client.request("DELETE", f"/admin/api/spaces/{self.space_id}",
                                      json={"confirm": "DELETE"})
        self.assertEqual(deleted.status_code, 200, deleted.text)
        purged = self.client.post(f"/admin/api/trash/{self.space_id}/purge", json={"confirm": True})
        self.assertEqual(purged.status_code, 200, purged.text)
        self.assertEqual(storage.list_space_backups(self.config["data_dir"], self.space_id), [])


if __name__ == "__main__":
    unittest.main()
