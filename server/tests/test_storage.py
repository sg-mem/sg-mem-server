"""存储路径与回收站：相对路径校验、保留目录、嵌套、移动/恢复。"""

from __future__ import annotations

import os
import tempfile

import unittest

from server.core.errors import ApiError
from server.repositories import db
from server.repositories import registry
from server.repositories import storage
from server.tests.support import make_config


class StorageTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.config = make_config(self.tmp.name)
        self.dir = self.config["data_dir"]
        db.init_db(self.dir)
        owner = registry.create_user(self.dir, "owner", "user", "owner-pass-123")["user"]
        self.space = registry.create_space(self.dir, owner["id"], "空间 A")

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_managed_path(self) -> None:
        path = storage.resolve_space_dir(self.space, self.dir)
        self.assertEqual(path, os.path.join(self.dir, "spaces", self.space["id"]))

    def test_rejects_absolute_and_dotdot(self) -> None:
        for rel in ("/tmp/x", "../x", "spaces/../../x", "~/x"):
            with self.assertRaises(ApiError):
                storage.validate_storage_path(self.dir, rel, space_id=self.space["id"])

    def test_rejects_reserved_and_spaces(self) -> None:
        for rel in ("trash/x", "backups/x", ".state/x", "spaces/x"):
            with self.assertRaises(ApiError):
                storage.validate_storage_path(self.dir, rel)

    def test_rejects_nested_with_other_space(self) -> None:
        other = registry.create_space(self.dir, self.space["ownerUserId"], "空间 B")
        rel = f"volumes/{self.space['id']}"
        self.assertEqual(storage.validate_storage_path(self.dir, rel), rel)
        with self.assertRaises(ApiError):
            storage.validate_storage_path(self.dir, f"volumes/{self.space['id']}/nested",
                                          others=[{"id": self.space["id"],
                                                   "storagePath": rel, "name": "空间 A"}],
                                          space_id=other["id"])

    def test_space_backup_create_list_restore(self) -> None:
        space_dir = storage.ensure_space_dir(self.space, self.dir)
        with open(os.path.join(space_dir, "a.md"), "w", encoding="utf-8") as handle:
            handle.write("v1")
        created = storage.create_space_backup(space_dir, self.dir, self.space["id"], keep=5)
        self.assertTrue(created["name"])
        listed = storage.list_space_backups(self.dir, self.space["id"])
        self.assertEqual([item["name"] for item in listed], [created["name"]])

        with open(os.path.join(space_dir, "a.md"), "w", encoding="utf-8") as handle:
            handle.write("v2")
        with open(os.path.join(space_dir, "b.md"), "w", encoding="utf-8") as handle:
            handle.write("new")
        restored = storage.restore_space_backup(space_dir, self.dir, self.space["id"],
                                                created["name"])
        self.assertTrue(restored["ok"])
        self.assertTrue(restored["safetyBackup"])
        with open(os.path.join(space_dir, "a.md"), encoding="utf-8") as handle:
            self.assertEqual(handle.read(), "v1")
        self.assertFalse(os.path.exists(os.path.join(space_dir, "b.md")))
        self.assertEqual(len(storage.list_space_backups(self.dir, self.space["id"])), 2)

    def test_backup_rejects_bad_name(self) -> None:
        space_dir = storage.ensure_space_dir(self.space, self.dir)
        with self.assertRaises(ApiError):
            storage.restore_space_backup(space_dir, self.dir, self.space["id"], "../x")

    def test_ensure_layout_and_member(self) -> None:
        space_dir = storage.ensure_space_dir(self.space, self.dir)
        for name in ("README.md", "AGENTS.md", "RESOURCE_POLICY.md",
                     "rules/experience.md", "rules/wiki.md", "rules/distill.md",
                     "public/MEMORY.md"):
            self.assertTrue(os.path.exists(os.path.join(space_dir, *name.split("/"))), name)
        member = storage.ensure_member_dir(space_dir, self.space["ownerUserId"])
        self.assertTrue(os.path.isdir(os.path.join(member, "memories", "experiences")))
        self.assertTrue(os.path.isdir(os.path.join(member, "resources", "notes")))

    def test_trash_move_and_restore(self) -> None:
        space_dir = storage.ensure_space_dir(self.space, self.dir)
        with open(os.path.join(space_dir, "README.md"), "a", encoding="utf-8") as handle:
            handle.write("\n变更\n")
        moved = storage.move_to_trash(self.space, self.dir, self.config)
        self.assertFalse(os.path.exists(space_dir))
        self.assertTrue(os.path.isdir(moved["path"]))
        view = dict(self.space, trashedFrom=moved["from"], trashedTo=moved["to"])
        storage.restore_from_trash(view, self.dir, self.config)
        self.assertTrue(os.path.exists(os.path.join(space_dir, "README.md")))

    def test_trash_path_validation(self) -> None:
        self.assertEqual(storage.validate_trash_path(self.dir, "trash"), "trash")
        with self.assertRaises(ApiError):
            storage.validate_trash_path(self.dir, "../outside")
        with self.assertRaises(ApiError):
            storage.validate_trash_path(self.dir, "spaces/x")


if __name__ == "__main__":
    unittest.main()
