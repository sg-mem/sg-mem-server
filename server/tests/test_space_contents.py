"""后台空间内容浏览：真实文件 / 个人视角虚拟文件 / 数据库快照。"""

from __future__ import annotations

import os
import tempfile
import unittest

from server.repositories import registry, storage
from server.tests.support import (bootstrap_client, create_user_with_member, login,
                                  make_key)


class SpaceContentsApiTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.config, self.client, self.admin, self.space_id = bootstrap_client(self.tmp.name)
        self.client.__enter__()
        self.member = create_user_with_member(self.config, "viewer", self.space_id,
                                              role="writer", memory_access="self")
        registry.set_user_nickname(self.config["data_dir"], self.member["user"]["id"], "成员昵称")
        self.space = registry.get_space(self.config["data_dir"], self.space_id)
        self.space_dir = storage.resolve_space_dir(
            self.space, self.config["data_dir"], registry.all_spaces(self.config["data_dir"]))
        self._write(self.admin["id"], "memories/notes/admin.md", "admin secret")
        self._write(self.member["user"]["id"], "memories/notes/member.md", "member secret")
        self._write_public("resources/notes/shared.md", "public shared")
        self._write(self.admin["id"], "skills/demo/SKILL.md", "skill body")
        make_key(self.config, self.space_id, self.admin["id"], "write", "db-key")

    def tearDown(self) -> None:
        self.client.__exit__(None, None, None)
        self.tmp.cleanup()

    def _write(self, user_id: str, rel: str, content: str) -> str:
        base = os.path.join(self.space_dir, "user", user_id)
        path = os.path.join(base, *rel.split("/"))
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(content)
        return f"user/{user_id}/{rel}"

    def _write_public(self, rel: str, content: str) -> str:
        path = os.path.join(self.space_dir, "public", *rel.split("/"))
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(content)
        return f"public/{rel}"

    def test_real_files_and_content(self) -> None:
        listed = self.client.get(f"/admin/api/spaces/{self.space_id}/contents/real/files")
        self.assertEqual(listed.status_code, 200, listed.text)
        body = listed.json()
        paths = {item["path"] for item in body["files"]}
        self.assertIn(f"user/{self.admin['id']}/memories/notes/admin.md", paths)
        self.assertIn("public/resources/notes/shared.md", paths)
        self.assertIn("README.md", paths)

        read = self.client.get(f"/admin/api/spaces/{self.space_id}/contents/real/file",
                               params={"path": f"user/{self.admin['id']}/memories/notes/admin.md"})
        self.assertEqual(read.status_code, 200, read.text)
        self.assertEqual(read.json()["content"], "admin secret")
        self.assertFalse(read.json()["binary"])

        traversal = self.client.get(f"/admin/api/spaces/{self.space_id}/contents/real/file",
                                    params={"path": "../runtime.db"})
        self.assertEqual(traversal.status_code, 400, traversal.text)
        absolute = self.client.get(f"/admin/api/spaces/{self.space_id}/contents/real/file",
                                   params={"path": "/etc/passwd"})
        self.assertEqual(absolute.status_code, 400, absolute.text)

    def test_virtual_files_are_scoped_to_target_user(self) -> None:
        member_id = self.member["user"]["id"]
        tree = self.client.post(f"/admin/api/spaces/{self.space_id}/contents/virtual/tree",
                                json={"userId": member_id})
        self.assertEqual(tree.status_code, 200, tree.text)
        body = tree.json()
        self.assertEqual(body["targetUser"]["userId"], member_id)
        self.assertEqual(body["targetUser"]["name"], "viewer")
        self.assertEqual(body["targetUser"]["nickname"], "成员昵称")
        paths = {item["path"] for item in body["files"]}
        self.assertIn(f"user/{member_id}/memories/notes/member.md", paths)
        self.assertIn("public/resources/notes/shared.md", paths)
        self.assertNotIn(f"user/{self.admin['id']}/memories/notes/admin.md", paths)
        self.assertNotIn(f"user/{self.admin['id']}/skills/demo/SKILL.md", paths)
        skills = [item for item in body["files"] if item["path"].endswith("SKILL.md")]
        self.assertEqual(skills, [])

        ok = self.client.post(f"/admin/api/spaces/{self.space_id}/contents/virtual/file",
                              json={"userId": member_id,
                                    "path": f"user/{member_id}/memories/notes/member.md"})
        self.assertEqual(ok.status_code, 200, ok.text)
        self.assertEqual(ok.json()["content"], "member secret")

        denied = self.client.post(f"/admin/api/spaces/{self.space_id}/contents/virtual/file",
                                  json={"userId": member_id,
                                        "path": f"user/{self.admin['id']}/memories/notes/admin.md"})
        self.assertEqual(denied.status_code, 404, denied.text)

        # owner 自己的视角可以看到成员的 self + public。
        own = self.client.post(f"/admin/api/spaces/{self.space_id}/contents/virtual/tree", json={})
        self.assertEqual(own.status_code, 200, own.text)
        own_paths = {item["path"] for item in own.json()["files"]}
        self.assertIn(f"user/{self.admin['id']}/memories/notes/admin.md", own_paths)
        self.assertIn(f"user/{member_id}/memories/notes/member.md", own_paths)
        self.assertIn(f"user/{self.admin['id']}/skills/demo/SKILL.md", own_paths)

    def test_database_snapshot_hides_credentials(self) -> None:
        response = self.client.get(f"/admin/api/spaces/{self.space_id}/contents/database")
        self.assertEqual(response.status_code, 200, response.text)
        body = response.json()
        tables = {table["name"]: table for table in body["tables"]}
        self.assertIn("spaces", tables)
        self.assertIn("space_members", tables)
        self.assertIn("api_keys", tables)
        self.assertIn("api_key_grants", tables)
        self.assertIn("audit_events", tables)
        self.assertEqual(len(tables["space_members"]["rows"]), 2)
        self.assertEqual(tables["spaces"]["rows"][0]["id"], self.space_id)
        self.assertTrue(tables["api_keys"]["rows"])
        self.assertNotIn("key_hash", tables["api_keys"]["columns"])
        self.assertNotIn("key_secret", tables["api_keys"]["columns"])
        self.assertNotIn("password_hash", tables["users"]["columns"])
        text = str(body)
        self.assertNotIn("password_hash", text)
        self.assertNotIn("key_hash", text)
        self.assertNotIn("key_secret", text)

    def test_non_manager_cannot_read_real_files_or_database(self) -> None:
        member_id = self.member["user"]["id"]
        self.client.post("/admin/api/auth/logout")
        login(self.client, "viewer", "user-pass-123")
        real = self.client.get(f"/admin/api/spaces/{self.space_id}/contents/real/files")
        self.assertEqual(real.status_code, 403, real.text)
        database = self.client.get(f"/admin/api/spaces/{self.space_id}/contents/database")
        self.assertEqual(database.status_code, 403, database.text)

        # 普通成员可以看自己的虚拟文件视角，但不能切到别人。
        own = self.client.post(f"/admin/api/spaces/{self.space_id}/contents/virtual/tree", json={})
        self.assertEqual(own.status_code, 200, own.text)
        self.assertEqual(own.json()["targetUser"]["userId"], member_id)
        other = self.client.post(f"/admin/api/spaces/{self.space_id}/contents/virtual/tree",
                                 json={"userId": self.admin["id"]})
        self.assertEqual(other.status_code, 403, other.text)


if __name__ == "__main__":
    unittest.main()
