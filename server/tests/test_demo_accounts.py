"""自测账号脚本：创建/刷新 demo 与 demo-client，凭据落盘 0600。"""

from __future__ import annotations

import importlib.util
import json
import os
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))

import registry  # noqa: E402

SCRIPT = os.path.join(os.path.dirname(os.path.dirname(HERE)), "deploy", "demo_accounts.py")
spec = importlib.util.spec_from_file_location("demo_accounts", SCRIPT)
demo = importlib.util.module_from_spec(spec)
assert spec and spec.loader
spec.loader.exec_module(demo)


class DemoAccountTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.data = os.path.join(self.tmp.name, "data")
        os.makedirs(self.data, exist_ok=True)

    def test_creates_admin_and_client_with_working_credentials(self) -> None:
        payload = demo.ensure_accounts(self.data, "http://example.test")
        self.assertEqual(payload["admin"]["name"], "demo")
        self.assertIsNotNone(registry.verify_password(self.data, "demo",
                                                      payload["admin"]["password"]))

        client = payload["client"]
        self.assertTrue(client["token"].startswith("sgm_"))
        verified = registry.verify_key(self.data, client["token"])
        self.assertEqual(verified["user"]["id"], client["id"])
        self.assertEqual(verified["user"]["role"], "user")
        self.assertEqual(verified["grants"], {client["spaceId"]: "write"})

    def test_rerun_rotates_client_key_and_resets_passwords(self) -> None:
        first = demo.ensure_accounts(self.data)
        second = demo.ensure_accounts(self.data)
        self.assertNotEqual(first["client"]["token"], second["client"]["token"])
        self.assertIsNone(registry.verify_key(self.data, first["client"]["token"]))
        self.assertEqual(registry.verify_key(self.data, second["client"]["token"])["user"]["id"],
                         first["client"]["id"])
        self.assertIsNotNone(registry.verify_password(self.data, "demo",
                                                      second["admin"]["password"]))
        self.assertIsNone(registry.verify_password(self.data, "demo",
                                                   first["admin"]["password"]))

    def test_credentials_file_is_private(self) -> None:
        payload = demo.ensure_accounts(self.data, "http://example.test")
        path = os.path.join(self.tmp.name, "creds", "demo-accounts.json")
        demo.write_credentials(payload, path)
        self.assertTrue(os.path.isfile(path))
        self.assertEqual(os.stat(path).st_mode & 0o777, 0o600)
        with open(path, encoding="utf-8") as handle:
            stored = json.load(handle)
        self.assertEqual(stored, payload)

    def test_show_mode_reports_paths_without_secrets(self) -> None:
        payload = demo.ensure_accounts(self.data)
        path = os.path.join(self.tmp.name, "demo-accounts.json")
        demo.write_credentials(payload, path)
        import contextlib
        import io

        buffer = io.StringIO()
        with contextlib.redirect_stdout(buffer):
            code = demo.main(["--show", "--out", path])
        output = buffer.getvalue()
        self.assertEqual(code, 0)
        self.assertIn(path, output)
        self.assertNotIn(payload["admin"]["password"], output)
        self.assertNotIn(payload["client"]["token"], output)


if __name__ == "__main__":
    unittest.main()
