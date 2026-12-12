"""命令行兜底：``--reset-admin-password`` 重置管理员密码（忘记后台密码时用）。"""

from __future__ import annotations

import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import db  # noqa: E402
import registry  # noqa: E402
from memory_server import main, reset_admin_password  # noqa: E402


class ResetAdminPasswordTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.data = os.path.join(self.tmp.name, "data")
        os.makedirs(self.data, exist_ok=True)
        db.init_db(self.data)
        old = os.environ.get("SG_MEM_CONFIG_DIR")
        os.environ["SG_MEM_CONFIG_DIR"] = os.path.join(self.tmp.name, "cfg")
        self.addCleanup(lambda: os.environ.__setitem__("SG_MEM_CONFIG_DIR", old)
                        if old is not None else os.environ.pop("SG_MEM_CONFIG_DIR", None))

    def _config(self) -> dict:
        return {"data_dir": self.data, "config_path": os.path.join(self.tmp.name, "cfg", "service.json")}

    def test_creates_admin_when_missing(self) -> None:
        self.assertEqual(reset_admin_password(self._config(), "admin", "first-pass-1"), 0)
        self.assertIsNotNone(registry.verify_password(self.data, "admin", "first-pass-1"))
        user = registry.get_user_by_name(self.data, "admin")
        self.assertEqual(len(registry.list_spaces(self.data, user_id=user["id"], view="mine")), 1)

    def test_updates_password_and_keeps_api_key(self) -> None:
        created = registry.create_user(self.data, "admin", "admin", "old-pass-1")
        user = created["user"]
        key = registry.create_key(self.data, user["id"], "cli",
                                  [{"spaceId": created["space"]["id"], "permission": "write"}])

        self.assertEqual(reset_admin_password(self._config(), "admin", "new-pass-2"), 0)

        self.assertIsNone(registry.verify_password(self.data, "admin", "old-pass-1"))
        self.assertIsNotNone(registry.verify_password(self.data, "admin", "new-pass-2"))
        self.assertIsNotNone(registry.verify_key(self.data, key["token"]))

    def test_rejects_short_password(self) -> None:
        self.assertEqual(reset_admin_password(self._config(), "admin", "123"), 1)
        self.assertEqual(registry.list_users(self.data), [])

    def test_cli_flag_resets_and_exits(self) -> None:
        code = main(["--data-dir", self.data, "--reset-admin-password", "admin",
                     "--password", "cli-pass-9"])
        self.assertEqual(code, 0)
        self.assertIsNotNone(registry.verify_password(self.data, "admin", "cli-pass-9"))

    def test_cli_flag_without_password_reads_env(self) -> None:
        os.environ["SG_MEM_ADMIN_PASSWORD"] = "env-pass-7"
        self.addCleanup(os.environ.pop, "SG_MEM_ADMIN_PASSWORD", None)
        code = main(["--data-dir", self.data, "--reset-admin-password", "admin"])
        self.assertEqual(code, 0)
        self.assertIsNotNone(registry.verify_password(self.data, "admin", "env-pass-7"))


if __name__ == "__main__":
    unittest.main()
