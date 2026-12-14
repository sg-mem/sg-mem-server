"""自动捕获 + 蒸馏：捕获落在 user/<uid>/captures，蒸馏写 self 层。"""

from __future__ import annotations

import json
import os
import tempfile

import unittest

from server.domain import capture
from server.domain import distill
from server.repositories import memory_store
from server.tests.support import bootstrap_client


class CaptureTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.space = os.path.join(self.tmp.name, "space")
        memory_store.ensure_space_layout(self.space)
        memory_store.ensure_member_layout(self.space, "u1")

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_capture_records_scope(self) -> None:
        result = capture.store_capture(self.space, "u1", {
            "sessionId": "s2", "turn": 1, "cwd": "/data/ai/sg-mem/x/sub",
            "pwd": "/data/ai/sg-mem/x",
            "project_hint": {"git_remote": "git@github.com:sg-mem/x.git"},
            "server": "laptop",
            "messages": [{"role": "user", "content": "hi", "time": 1}],
        })
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["projectId"], "github.com-sg-mem-x")
        with open(result["path"], encoding="utf-8") as handle:
            line = json.loads(handle.read().strip().splitlines()[-1])
        self.assertEqual(line["projectId"], "github.com-sg-mem-x")
        self.assertEqual(line["server"], "laptop")
        # pwd 存工作区根（会话 cwd 另存 cwd），捕获原文能按项目回溯。
        self.assertEqual(line["pwd"], "/data/ai/sg-mem/x")
        self.assertEqual(line["cwd"], "/data/ai/sg-mem/x/sub")

    def test_list_captures_and_filter_by_day(self) -> None:
        capture.store_capture(self.space, "u1", {
            "sessionId": "list-1", "messages": [{"role": "user", "content": "第一轮"}],
        })
        capture.store_capture(self.space, "u1", {
            "sessionId": "list-2", "messages": [{"role": "user", "content": "第二轮"}],
        })
        rows = capture.list_captures(self.space, ["u1"], limit=10)
        self.assertEqual([row["sessionId"] for row in rows], ["list-2", "list-1"])
        self.assertEqual(rows[0]["messages"][0]["content"], "第二轮")
        self.assertEqual(capture.list_captures(self.space, ["u1"], day="2000-01-01"), [])
        # 看不见的用户不返回
        self.assertEqual(capture.list_captures(self.space, ["u2"]), [])

    def test_store_capture_and_redact(self) -> None:
        result = capture.store_capture(self.space, "u1", {
            "sessionId": "s1", "turn": 2, "cwd": "/tmp/project",
            "messages": [
                {"role": "user", "content": "我的 key 是 sk-abcdefghijklmnop", "time": 1},
                {"role": "assistant", "content": "好的", "time": 2},
            ],
        })
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["stored"], 2)
        path = capture.capture_path(self.space, "u1")
        self.assertIn(os.path.join("user", "u1", "captures"), path)
        line = json.loads(open(path, encoding="utf-8").read().strip())
        self.assertEqual(line["sessionId"], "s1")
        self.assertEqual(line["author"], "u1")
        self.assertIn("[REDACTED:SK]", line["messages"][0]["content"])
        self.assertNotIn("sk-abcdefghijklmnop", line["messages"][0]["content"])
        self.assertEqual(capture.count_captures(self.space)["lines"], 1)

    def test_capture_disabled(self) -> None:
        result = capture.store_capture(self.space, "u1",
                                      {"sessionId": "s", "messages": [{"role": "user", "content": "x"}]},
                                      {"enabled": False})
        self.assertFalse(result["ok"])
        self.assertIn("关闭", result["note"])

    def test_capture_requires_session(self) -> None:
        result = capture.store_capture(self.space, "u1",
                                      {"messages": [{"role": "user", "content": "x"}]})
        self.assertFalse(result["ok"])

    def test_auto_distill_writes_memories(self) -> None:
        calls = []

        def fake_chat(config, messages, timeout=60.0):
            calls.append(messages)
            return '[{"type":"preference","title":"回复用中文","content":"用户要求用中文交流","tags":["沟通"],"confidence":0.9}]'

        original = distill.llm.chat
        original_ready = distill.llm.llm_ready
        distill.llm.chat = fake_chat
        distill.llm.llm_ready = lambda config: (True, "")
        try:
            result = capture.store_capture(self.space, "u1", {
                "sessionId": "s2", "turn": 1,
                "messages": [{"role": "user", "content": "以后都用中文回复我"}],
            }, {"enabled": True, "autoDistill": True}, {"enabled": True, "baseURL": "http://x", "model": "fake"})
        finally:
            distill.llm.chat = original
            distill.llm.llm_ready = original_ready
        self.assertTrue(result["ok"], result)
        self.assertTrue(result["distilled"], result)
        self.assertEqual(len(calls), 1)
        entry = memory_store.read_entry(self.space, result["distilled"][0]["uri"])
        self.assertEqual(entry["title"], "回复用中文")
        self.assertEqual(entry["layer"], "self")

    def test_distill_normalize_filters_bad(self) -> None:
        original = distill.llm.chat
        original_ready = distill.llm.llm_ready
        distill.llm.chat = lambda config, messages, timeout=60.0: '[{"type":"decision","title":"x","content":"y"}, {"type":"note","title":"合法","content":"正文"}]'
        distill.llm.llm_ready = lambda config: (True, "")
        try:
            result = distill.distill("原文", {"enabled": True, "baseURL": "http://x", "model": "fake",
                                              "space_dir": self.space, "author": "u1"})
        finally:
            distill.llm.chat = original
            distill.llm.llm_ready = original_ready
        self.assertEqual(len(result["written"]), 1)
        self.assertEqual(result["written"][0]["title"], "合法")
        self.assertEqual(len(result["dropped"]), 1)

    def test_distill_disabled(self) -> None:
        result = distill.distill("原文", {"enabled": False, "space_dir": self.space, "author": "u1"})
        self.assertFalse(result["ok"])
        self.assertIn("未开启", result["note"])


class CaptureHttpTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.config, self.client, self.admin, self.space_id = bootstrap_client(self.tmp.name)
        self.client.__enter__()
        from server.tests.support import make_key
        self.headers = {"authorization": f"Bearer {make_key(self.config, self.space_id, self.admin['id'])['token']}"}

    def tearDown(self) -> None:
        self.client.__exit__(None, None, None)
        self.tmp.cleanup()

    def test_capture_endpoint(self) -> None:
        result = self.client.post("/api/v1/capture", json={
            "sessionId": "s3", "turn": 1,
            "messages": [{"role": "user", "content": "token=abcdefgh123"}]}, headers=self.headers)
        self.assertEqual(result.status_code, 200)
        self.assertTrue(result.json()["ok"], result.json())
        self.assertEqual(result.json()["stored"], 1)
        self.assertTrue(os.path.exists(result.json()["path"]))
        self.assertIn(os.path.join("user", self.admin["id"], "captures"), result.json()["path"])


if __name__ == "__main__":
    unittest.main()
