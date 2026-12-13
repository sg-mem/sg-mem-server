"""LLM 请求体：服务商「请求参数」JSON 覆盖默认请求体（messages/stream 除外）。"""

from __future__ import annotations

import json
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import llm  # noqa: E402


class _FakeResponse:
    def __init__(self, payload: dict) -> None:
        self._data = json.dumps(payload, ensure_ascii=False).encode("utf-8")

    def read(self) -> bytes:
        return self._data

    def __enter__(self):
        return self

    def __exit__(self, *_args) -> bool:
        return False


class LlmChatRequestTests(unittest.TestCase):
    def _capture(self, config: dict) -> dict:
        captured: dict = {}

        def fake_urlopen(request, timeout=None):
            captured["body"] = json.loads(request.data.decode("utf-8"))
            captured["timeout"] = timeout
            return _FakeResponse({"choices": [{"message": {"content": "ok"}}]})

        with mock.patch("llm.urllib.request.urlopen", fake_urlopen):
            reply = llm.chat(config, [{"role": "user", "content": "hi"}])
        self.assertEqual(reply, "ok")
        return captured["body"]

    def test_default_body_keeps_old_behavior(self) -> None:
        body = self._capture({"baseURL": "http://x/v1", "model": "m"})
        self.assertEqual(body["model"], "m")
        self.assertEqual(body["messages"], [{"role": "user", "content": "hi"}])
        self.assertEqual(body["max_tokens"], 2048)
        self.assertEqual(body["temperature"], 0.2)
        self.assertNotIn("top_p", body)

    def test_params_override_same_keys(self) -> None:
        body = self._capture({
            "baseURL": "http://x/v1", "model": "m", "maxTokens": 512,
            "params": {"temperature": 0.7, "top_p": 0.9, "max_tokens": 256,
                       "response_format": {"type": "json_object"}},
        })
        self.assertEqual(body["temperature"], 0.7)
        self.assertEqual(body["top_p"], 0.9)
        self.assertEqual(body["max_tokens"], 256)
        self.assertEqual(body["response_format"], {"type": "json_object"})
        # 模型与消息不受请求参数覆盖（保存时已禁止 messages/stream）。
        self.assertEqual(body["model"], "m")
        self.assertEqual(body["messages"], [{"role": "user", "content": "hi"}])

    def test_non_dict_params_ignored(self) -> None:
        body = self._capture({"baseURL": "http://x/v1", "model": "m", "params": ["x"]})
        self.assertEqual(body["temperature"], 0.2)
        self.assertNotIn("top_p", body)


if __name__ == "__main__":
    unittest.main()
