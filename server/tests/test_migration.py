"""旧数据迁移：users.json + users/<id>/ → runtime.db + spaces/<id>/。"""

from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "tools"))

import registry  # noqa: E402
import db  # noqa: E402
import migrate_legacy  # noqa: E402

OLD_TOKEN = "sgm_old-token-value"


class MigrationTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = os.path.join(self.tmp.name, "data")
        os.makedirs(os.path.join(self.dir, "users", "old-admin"), exist_ok=True)
        os.makedirs(os.path.join(self.dir, "users", "old-user"), exist_ok=True)
        os.makedirs(os.path.join(self.dir, "memories", "preferences"), exist_ok=True)
        os.makedirs(os.path.join(self.dir, "resources"), exist_ok=True)
        with open(os.path.join(self.dir, "memories", "preferences", "p1.md"), "w",
                  encoding="utf-8") as handle:
            handle.write("---\nid: p1\ntype: preference\ntitle: \"根偏好\"\n---\n\n# 根偏好\n\n内容\n")
        with open(os.path.join(self.dir, "resources", "note1.md"), "w", encoding="utf-8") as handle:
            handle.write("---\nid: note1\ntype: note\ntitle: \"旧笔记\"\n---\n\n# 旧笔记\n")
        old = {"version": 2, "users": [
            {"id": "old-admin", "name": "admin", "role": "admin",
             "passwordHash": registry.hash_secret("old-pass-1"),
             "tokenHash": registry.hash_secret(OLD_TOKEN), "disabled": False},
            {"id": "old-user", "name": "alice", "role": "user",
             "passwordHash": registry.hash_secret("alice-pass-1"),
             "tokenHash": registry.hash_secret("alice-token"), "disabled": False},
        ]}
        with open(os.path.join(self.dir, "users.json"), "w", encoding="utf-8") as handle:
            json.dump(old, handle)
        with open(os.path.join(self.dir, "users", "old-admin", "MEMORY.md"), "w",
                  encoding="utf-8") as handle:
            handle.write("# 旧总览\n")

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_dry_run_does_not_touch_data(self) -> None:
        before = sorted(os.listdir(self.dir))
        report = migrate_legacy.migrate(self.dir, apply=False)
        self.assertEqual(report["users"], 2)
        self.assertEqual(sorted(os.listdir(self.dir)), before)
        self.assertFalse(os.path.exists(os.path.join(self.dir, "runtime.db")))

    def test_apply_migrates_users_spaces_keys_and_content(self) -> None:
        report = migrate_legacy.migrate(self.dir, apply=True)
        self.assertTrue(report["migratedAt"])
        self.assertFalse(os.path.exists(os.path.join(self.dir, "users.json")))
        self.assertTrue(os.path.exists(os.path.join(self.dir, "users.json.migrated")))
        self.assertTrue(os.path.exists(os.path.join(self.dir, "runtime.db")))

        users = {user["name"]: user for user in registry.list_users(self.dir)}
        self.assertEqual(set(users), {"admin", "alice"})
        spaces = registry.list_spaces(self.dir, user_id=users["admin"]["id"], view="mine")
        self.assertEqual(len(spaces), 1)
        space = spaces[0]
        self.assertEqual(space["role"], "owner")

        verified = registry.verify_key(self.dir, OLD_TOKEN)
        self.assertIsNotNone(verified)
        self.assertEqual(verified["user"]["name"], "admin")
        self.assertEqual(list(verified["grants"].values()), ["write"])

        space_dir = os.path.join(self.dir, "spaces", space["id"])
        member = os.path.join(space_dir, "user", users["admin"]["id"])
        self.assertTrue(os.path.isfile(os.path.join(member, "memories", "preferences", "p1.md")))
        self.assertTrue(os.path.isfile(os.path.join(member, "resources", "notes", "note1.md")))
        self.assertTrue(os.path.isdir(os.path.join(space_dir, "public")))
        self.assertTrue(os.path.isfile(os.path.join(space_dir, "rules", "experience.md")))
        self.assertFalse(os.path.exists(os.path.join(self.dir, "memories")))
        self.assertFalse(os.path.exists(os.path.join(self.dir, "users")))

        # 迁移后的条目按空间两层可见
        import memory_store
        entry = memory_store.read_entry(space_dir,
                                        f"user/{users['admin']['id']}/memories/preferences/p1.md")
        self.assertEqual(entry["author"], users["admin"]["id"])
        self.assertEqual(entry["layer"], "self")

    def test_second_apply_fails_without_registry(self) -> None:
        migrate_legacy.migrate(self.dir, apply=True)
        with self.assertRaises(SystemExit):
            migrate_legacy.migrate(self.dir, apply=True)


if __name__ == "__main__":
    unittest.main()
