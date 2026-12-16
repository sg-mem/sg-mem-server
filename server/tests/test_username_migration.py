"""已有数据迁移：用户 ID 统一为用户名（目录、数据库引用、内容元数据）。"""

from __future__ import annotations

import json
import os
import tempfile
import unittest

from server.repositories import db, registry
from server.tests.support import make_config
from server.tools import migrate_usernames


class UsernameMigrationTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.config = make_config(self.tmp.name)
        self.dir = self.config["data_dir"]
        db.init_db(self.dir)
        now = "2026-01-01T00:00:00+08:00"
        with db.write_tx(self.dir) as conn:
            for user_id, name in (("alice-abc123", "alice"), ("bob-def456", "bob")):
                conn.execute(
                    "INSERT INTO users(id, name, nickname, role, password_hash, status, "
                    "created_at, updated_at) VALUES(?,?,?, 'user', ?, 'active', ?, ?)",
                    (user_id, name, name, registry.hash_secret("pass-123"), now, now))
            conn.execute(
                "INSERT INTO spaces(id, name, owner_user_id, storage_path, created_at, updated_at) "
                "VALUES('sp_test', '测试空间', 'alice-abc123', 'spaces/sp_test', ?, ?)",
                (now, now))
            conn.execute(
                "INSERT INTO space_members(space_id, user_id, role, memory_access, joined_at) "
                "VALUES('sp_test', 'alice-abc123', 'owner', 'all', ?)", (now,))
            conn.execute(
                "INSERT INTO space_members(space_id, user_id, role, memory_access, joined_at) "
                "VALUES('sp_test', 'bob-def456', 'writer', 'self', ?)", (now,))
            conn.execute(
                "INSERT INTO api_keys(id, name, owner_user_id, key_hash, status, created_at) "
                "VALUES('key_test', 'k', 'alice-abc123', 'hash-test', 'active', ?)", (now,))
            conn.execute(
                "INSERT INTO audit_events(ts, actor_kind, actor_user_id, action, target) "
                "VALUES(?, 'admin_session', 'alice-abc123', 'user.create', 'alice-abc123')", (now,))
            conn.execute(
                "INSERT INTO agent_sessions(id, space_id, user_id, created_at, updated_at) "
                "VALUES('sess_test', 'sp_test', 'alice-abc123', ?, ?)", (now, now))
            conn.execute(
                "INSERT INTO skill_usage(ts, space_id, layer, skill_name, skill_owner_id, "
                "version, event, user_id) VALUES(?, 'sp_test', 'self', 'demo', "
                "'alice-abc123', 1, 'read', 'alice-abc123')", (now,))

        self.space_dir = os.path.join(self.dir, "spaces", "sp_test")
        self._write(
            "user/alice-abc123/memories/preferences/p1.md",
            "---\nid: p1\ntype: preference\ntitle: \"偏好\"\nauthor: \"alice-abc123\"\n"
            "sharedBy: alice-abc123\ncopiedFrom: user/alice-abc123/memories/preferences/p1.md\n"
            "sources: [\"user/alice-abc123/memories/preferences/p1.md\"]\n---\n\n# 偏好\n",
        )
        self._write(
            "public/resources/notes/shared.md",
            "---\nid: shared\ntype: note\ntitle: \"共享\"\nauthor: \"alice-abc123\"\n---\n\n# 共享\n",
        )
        self._write(
            "user/alice-abc123/captures/2026/01/01/session.jsonl",
            json.dumps({"author": "alice-abc123", "messages": []}, ensure_ascii=False) + "\n",
        )
        self._write(
            "user/alice-abc123/skills/demo/meta.json",
            json.dumps({"ownerUserId": "alice-abc123",
                        "evidence": ["user/alice-abc123/memories/preferences/p1.md"]}),
        )
        os.makedirs(os.path.join(self.space_dir, "user", "bob-def456"), exist_ok=True)
        backup_dir = os.path.join(self.dir, "backups", "sp_test", "20260101-000000")
        os.makedirs(os.path.join(backup_dir, "user", "alice-abc123"), exist_ok=True)
        with open(os.path.join(backup_dir, "user", "alice-abc123", "MEMORY.md"), "w",
                  encoding="utf-8") as handle:
            handle.write("# old backup\n")

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def _write(self, rel: str, content: str) -> None:
        path = os.path.join(self.space_dir, *rel.split("/"))
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(content)

    def test_dry_run_reports_without_changes(self) -> None:
        report = migrate_usernames.migrate(self.dir, apply=False)
        self.assertEqual(report["mapping"],
                         {"alice-abc123": "alice", "bob-def456": "bob"})
        self.assertGreater(report["files"], 0)
        self.assertEqual(
            {user["name"]: user["id"] for user in registry.list_users(self.dir)},
            {"alice": "alice-abc123", "bob": "bob-def456"},
        )
        self.assertTrue(os.path.isdir(os.path.join(self.space_dir, "user", "alice-abc123")))

    def test_apply_migrates_ids_dirs_and_content_references(self) -> None:
        report = migrate_usernames.migrate(self.dir, apply=True)
        self.assertIn("dbBackup", report)
        self.assertTrue(os.path.isfile(report["dbBackup"]))
        self.assertEqual(
            {user["name"]: user["id"] for user in registry.list_users(self.dir)},
            {"alice": "alice", "bob": "bob"},
        )
        with db.connection(self.dir) as conn:
            self.assertEqual(conn.execute("SELECT owner_user_id FROM spaces").fetchone()[0], "alice")
            self.assertEqual(
                sorted(row[0] for row in conn.execute("SELECT user_id FROM space_members")),
                ["alice", "bob"],
            )
            self.assertEqual(conn.execute("SELECT owner_user_id FROM api_keys").fetchone()[0], "alice")
            audit = conn.execute(
                "SELECT actor_user_id, target FROM audit_events").fetchone()
            self.assertEqual((audit[0], audit[1]), ("alice", "alice"))
            self.assertEqual(conn.execute("SELECT user_id FROM agent_sessions").fetchone()[0], "alice")
            usage = conn.execute("SELECT user_id, skill_owner_id FROM skill_usage").fetchone()
            self.assertEqual((usage[0], usage[1]), ("alice", "alice"))

        self.assertTrue(os.path.isdir(os.path.join(self.space_dir, "user", "alice")))
        self.assertTrue(os.path.isdir(os.path.join(self.space_dir, "user", "bob")))
        self.assertFalse(os.path.exists(os.path.join(self.space_dir, "user", "alice-abc123")))
        backup_dir = os.path.join(self.dir, "backups", "sp_test", "20260101-000000")
        self.assertTrue(os.path.isdir(os.path.join(backup_dir, "user", "alice")))
        self.assertFalse(os.path.exists(os.path.join(backup_dir, "user", "alice-abc123")))

        with open(os.path.join(self.space_dir, "user", "alice", "memories", "preferences",
                               "p1.md"), encoding="utf-8") as handle:
            text = handle.read()
        self.assertIn('author: "alice"', text)
        self.assertIn("sharedBy: \"alice\"", text)
        self.assertIn("copiedFrom: user/alice/memories/preferences/p1.md", text)
        self.assertIn("user/alice/memories/preferences/p1.md", text)
        self.assertNotIn("alice-abc123", text)
        with open(os.path.join(self.space_dir, "public", "resources", "notes", "shared.md"),
                  encoding="utf-8") as handle:
            self.assertIn('author: "alice"', handle.read())
        with open(os.path.join(self.space_dir, "user", "alice", "captures", "2026", "01", "01",
                               "session.jsonl"), encoding="utf-8") as handle:
            self.assertEqual(json.loads(handle.readline())["author"], "alice")
        with open(os.path.join(self.space_dir, "user", "alice", "skills", "demo", "meta.json"),
                  encoding="utf-8") as handle:
            meta = json.load(handle)
        self.assertEqual(meta["ownerUserId"], "alice")
        self.assertEqual(meta["evidence"], ["user/alice/memories/preferences/p1.md"])

        # 再跑一次是幂等的。
        again = migrate_usernames.migrate(self.dir, apply=True)
        self.assertEqual(again["mapping"], {})
        self.assertIn("note", again)


if __name__ == "__main__":
    unittest.main()
