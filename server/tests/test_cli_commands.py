"""运维 CLI：命令注册、离线读命令、JSON 信封与退出码。"""

from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import cli  # noqa: E402
import memory_store  # noqa: E402
import registry  # noqa: E402
import storage  # noqa: E402
from typer.testing import CliRunner  # noqa: E402


class CliTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = self.tmp.name
        self.runner = CliRunner()
        result = self.runner.invoke(
            cli.app, ["--data-dir", self.root, "init", "--name", "admin", "--password", "admin123"])
        self.assertEqual(result.exit_code, 0, result.output)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def invoke(self, *args: str):
        return self.runner.invoke(cli.app, ["--data-dir", self.root, *args])

    def invoke_json(self, *args: str):
        result = self.invoke("--json", *args)
        self.assertEqual(result.exit_code, 0, result.output)
        return json.loads(result.stdout), result

    def _space(self) -> tuple[dict, str, dict]:
        space = registry.list_spaces(self.root, view="all")[0]
        space_dir = storage.resolve_space_dir(space, self.root, registry.all_spaces(self.root))
        owner = registry.get_user(self.root, space["ownerUserId"])
        return space, space_dir, owner

    def _seed(self, title: str = "部署约定", tags: list[str] | None = None) -> str:
        _space, space_dir, owner = self._space()
        result = memory_store.write_entry(
            space_dir,
            {"type": "note", "title": title, "content": f"{title} 的正文", "tags": tags or ["部署"]},
            layer="self", author=owner["id"], author_name=owner["name"])
        self.assertTrue(result.get("ok"), result)
        return result["uri"]

    # ------------------------------------------------------------------
    # 基础
    # ------------------------------------------------------------------

    def test_help_lists_groups(self) -> None:
        result = self.runner.invoke(cli.app, ["--help"])
        self.assertEqual(result.exit_code, 0)
        for name in ("serve", "restart", "stop", "status", "user", "space", "memory",
                     "observability", "migrate-legacy"):
            self.assertIn(name, result.stdout)

    def test_version_json(self) -> None:
        payload, _ = self.invoke_json("version")
        self.assertTrue(payload["ok"])
        self.assertEqual(payload["data"]["schemaVersion"], 3)
        self.assertIn("cliVersion", payload["data"])

    def test_stats_json(self) -> None:
        payload, _ = self.invoke_json("stats")
        self.assertEqual(payload["data"]["counts"]["users"], 1)
        self.assertEqual(payload["data"]["counts"]["spaces"], 1)

    def test_status_offline(self) -> None:
        payload, _ = self.invoke_json("status")
        self.assertFalse(payload["data"]["running"])
        self.assertIsNone(payload["data"]["health"])
        self.assertEqual(payload["data"]["counts"]["users"], 1)

    def test_restart_when_stopped_fails(self) -> None:
        result = self.invoke("restart")
        self.assertEqual(result.exit_code, 1)
        self.assertIn("服务未运行", result.output)

    def test_config_show_redacts_secrets(self) -> None:
        config_path = os.path.join(self.root, "service.json")
        with open(config_path, "w", encoding="utf-8") as handle:
            json.dump({"providers": [{"id": "emb_x", "apiKey": "sk-super-secret"}]}, handle)
        payload, result = self.invoke_json("--config", config_path, "config", "show")
        self.assertTrue(payload["ok"])
        self.assertNotIn("sk-super-secret", result.stdout)

    # ------------------------------------------------------------------
    # 用户
    # ------------------------------------------------------------------

    def test_user_list_and_get(self) -> None:
        payload, _ = self.invoke_json("user", "list")
        names = [user["name"] for user in payload["data"]]
        self.assertEqual(names, ["admin"])
        payload, _ = self.invoke_json("user", "get", "admin")
        self.assertEqual(payload["data"]["user"]["name"], "admin")
        self.assertEqual(len(payload["data"]["spaces"]), 1)

    def test_user_password(self) -> None:
        result = self.invoke("user", "password", "admin", "--password", "newpass123")
        self.assertEqual(result.exit_code, 0, result.output)
        self.assertIsNotNone(registry.verify_password(self.root, "admin", "newpass123"))

    # ------------------------------------------------------------------
    # 记忆读取
    # ------------------------------------------------------------------

    def test_memory_list_search_read(self) -> None:
        uri = self._seed()
        payload, _ = self.invoke_json("memory", "list")
        self.assertEqual(payload["data"]["total"], 1)
        payload, _ = self.invoke_json("memory", "search", "部署")
        self.assertGreaterEqual(len(payload["data"]["results"]), 1)
        payload, _ = self.invoke_json("memory", "read", uri)
        self.assertEqual(payload["data"]["title"], "部署约定")
        self.assertIn("正文", payload["data"]["body"])

    def test_memory_read_missing_fails(self) -> None:
        result = self.invoke("memory", "read", "user/nobody/notes/x.md")
        self.assertEqual(result.exit_code, 1)

    def test_memory_tree_and_overview(self) -> None:
        self._seed()
        payload, _ = self.invoke_json("memory", "tree")
        self.assertEqual(len(payload["data"]), 1)
        payload, _ = self.invoke_json("memory", "overview")
        self.assertIn("count", payload["data"])

    # ------------------------------------------------------------------
    # 空间 / 观测
    # ------------------------------------------------------------------

    def test_space_commands(self) -> None:
        payload, _ = self.invoke_json("space", "list")
        self.assertEqual(len(payload["data"]), 1)
        payload, _ = self.invoke_json("space", "stats")
        self.assertEqual(payload["data"]["stats"]["entries"], 0)
        payload, _ = self.invoke_json("space", "member", "list")
        self.assertEqual(payload["data"][0]["role"], "owner")

    def test_observability_offline(self) -> None:
        payload, _ = self.invoke_json("observability", "summary")
        self.assertEqual(payload["data"]["llm"]["total"], 0)

    # ------------------------------------------------------------------
    # 迁移脚本
    # ------------------------------------------------------------------

    def test_migrate_legacy_without_legacy_data(self) -> None:
        result = self.invoke("migrate-legacy", "--dry-run")
        self.assertNotEqual(result.exit_code, 0)


if __name__ == "__main__":
    unittest.main()
