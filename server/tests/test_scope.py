"""作用域解析：显式 ``project_id`` 优先，留空按 ``project_hint`` 在服务端推导（D6 修订）。

客户端的职责只有"给料"（git 身份原文 / 工作区根），归一化与优先级全在 ``scope.py``。
"""

from __future__ import annotations

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import scope  # noqa: E402


class ProjectIdentityTests(unittest.TestCase):
    def test_remote_identity(self) -> None:
        self.assertEqual(
            scope.project_identity("git@github.com:sg-mem/dsh-sg-mem-client.git", remote=True),
            "github.com-sg-mem-dsh-sg-mem-client",
        )
        self.assertEqual(
            scope.project_identity("https://github.com/SG-Mem/DSH.git", remote=True),
            "github.com-sg-mem-dsh",
        )
        self.assertEqual(scope.project_identity("ssh://git@host:2222/a/b.git", remote=True),
                         "host-a-b")

    def test_dir_identity(self) -> None:
        self.assertEqual(scope.project_identity("My Repo"), "my-repo")
        self.assertEqual(scope.project_identity("  "), "")

    def test_explicit_wins(self) -> None:
        info = scope.from_payload({
            "project_id": "proj-a",
            "project_hint": {"git_remote": "git@github.com:sg-mem/x.git"},
        })
        self.assertEqual(info["projectId"], "proj-a")
        self.assertEqual(info["projectVia"], "project_id")
        self.assertEqual(info["source"], "project_id")

    def test_derives_from_remote(self) -> None:
        info = scope.from_payload({
            "project_hint": {"git_remote": "git@github.com:sg-mem/x.git", "git_dir": "x"},
            "pwd": "/data/ai/sg-mem/x",
        })
        self.assertEqual(info["projectId"], "github.com-sg-mem-x")
        self.assertEqual(info["projectVia"], "hint:git_remote")
        self.assertEqual(info["source"], "project_id")
        self.assertEqual(info["pwd"], "/data/ai/sg-mem/x")

    def test_falls_back_to_dir_then_pwd(self) -> None:
        info = scope.from_payload({"project_hint": {"git_dir": "My Repo"}})
        self.assertEqual(info["projectId"], "my-repo")
        self.assertEqual(info["projectVia"], "hint:git_dir")
        # 推导不出来就退回 pwd，不发明 id。
        fallback = scope.from_payload({"pwd": "/data/ai/sg-mem"})
        self.assertEqual(fallback["projectId"], "")
        self.assertEqual(fallback["source"], "pwd")
        self.assertIsNone(fallback["projectVia"])


if __name__ == "__main__":
    unittest.main()
