"""自动捕获 + 蒸馏测试（假 LLM，不联网）。"""

from __future__ import annotations

import json
import os
import sys
import tempfile
import threading
import unittest
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import capture  # noqa: E402
import distill  # noqa: E402
import memory_server  # noqa: E402
import memory_store  # noqa: E402


class CaptureTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = os.path.join(self.tmp.name, "library")
        os.makedirs(self.dir, exist_ok=True)
        memory_store.ensure_layout(self.dir)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_store_capture_and_redact(self) -> None:
        result = capture.store_capture(self.dir, {
            "sessionId": "s1", "turn": 2, "cwd": "/tmp/project",
            "messages": [
                {"role": "user", "content": "我的 key 是 sk-abcdefghijklmnop", "time": 1},
                {"role": "assistant", "content": "好的", "time": 2},
            ],
        })
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["stored"], 2)
        path = capture.capture_path(self.dir)
        line = json.loads(open(path, encoding="utf-8").read().strip())
        self.assertEqual(line["sessionId"], "s1")
        self.assertIn("[REDACTED:SK]", line["messages"][0]["content"])
        self.assertNotIn("sk-abcdefghijklmnop", line["messages"][0]["content"])
        self.assertEqual(capture.count_captures(self.dir)["lines"], 1)

    def test_capture_disabled(self) -> None:
        result = capture.store_capture(self.dir, {"sessionId": "s", "messages": [{"role": "user", "content": "x"}]},
                                      {"enabled": False})
        self.assertFalse(result["ok"])
        self.assertIn("关闭", result["note"])

    def test_capture_requires_session(self) -> None:
        result = capture.store_capture(self.dir, {"messages": [{"role": "user", "content": "x"}]})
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
            result = capture.store_capture(self.dir, {
                "sessionId": "s2", "turn": 1,
                "messages": [{"role": "user", "content": "以后都用中文回复我"}],
            }, {"enabled": True, "autoDistill": True}, {"enabled": True, "baseURL": "http://x", "model": "fake"})
        finally:
            distill.llm.chat = original
            distill.llm.llm_ready = original_ready
        self.assertTrue(result["ok"], result)
        self.assertTrue(result["distilled"], result)
        self.assertEqual(len(calls), 1)
        entry = memory_store.read_entry(self.dir, result["distilled"][0]["uri"])
        self.assertEqual(entry["title"], "回复用中文")

    def test_distill_normalize_filters_bad(self) -> None:
        original = distill.llm.chat
        original_ready = distill.llm.llm_ready
        distill.llm.chat = lambda config, messages, timeout=60.0: '[{"type":"decision","title":"x","content":"y"}, {"type":"note","title":"合法","content":"正文"}]'
        distill.llm.llm_ready = lambda config: (True, "")
        try:
            result = distill.distill("原文", {"enabled": True, "baseURL": "http://x", "model": "fake", "data_dir": self.dir})
        finally:
            distill.llm.chat = original
            distill.llm.llm_ready = original_ready
        self.assertEqual(len(result["written"]), 1)
        self.assertEqual(result["written"][0]["title"], "合法")
        self.assertEqual(len(result["dropped"]), 1)

    def test_distill_disabled(self) -> None:
        result = distill.distill("原文", {"enabled": False, "data_dir": self.dir})
        self.assertFalse(result["ok"])
        self.assertIn("未开启", result["note"])


class CaptureHttpTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = os.path.join(self.tmp.name, "library")
        os.makedirs(self.dir, exist_ok=True)
        self.server = None

    def tearDown(self) -> None:
        if self.server is not None:
            self.server.shutdown()
            self.server.server_close()
        self.tmp.cleanup()

    def _start(self) -> int:
        config = {"host": "127.0.0.1", "port": 0, "data_dir": self.dir, "token": "",
                  "embedding": {}, "llm": {"enabled": True, "baseURL": "http://x", "model": "fake"}, "capture": {"enabled": True}}
        self.server = memory_server.serve(config)
        port = self.server.server_address[1]
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        return port

    def _post(self, port: int, path: str, payload: dict):
        data = json.dumps(payload).encode("utf-8")
        request = urllib.request.Request(f"http://127.0.0.1:{port}{path}", data=data, method="POST")
        request.add_header("content-type", "application/json")
        with urllib.request.urlopen(request, timeout=10) as response:
            return response.status, json.loads(response.read().decode("utf-8"))

    def test_capture_endpoint(self) -> None:
        port = self._start()
        status, result = self._post(port, "/api/capture", {
            "sessionId": "s3", "turn": 1,
            "messages": [{"role": "user", "content": "token=abcdefgh123"}],
        })
        self.assertEqual(status, 200)
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["stored"], 1)
        self.assertTrue(os.path.exists(result["path"]))

    def test_distill_endpoint_with_fake_llm(self) -> None:
        port = self._start()
        original = distill.llm.chat
        distill.llm.chat = lambda config, messages, timeout=60.0: '[{"type":"event","title":"上线","content":"服务已上线","tags":["运维"]}]'
        try:
            status, result = self._post(port, "/api/distill", {"text": "今天服务上线了", "source": "test"})
        finally:
            distill.llm.chat = original
        self.assertEqual(status, 200)
        self.assertTrue(result["written"], result)
        self.assertEqual(result["written"][0]["title"], "上线")


if __name__ == "__main__":
    unittest.main()
