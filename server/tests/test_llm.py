"""LLM 请求体：temperature / top_p 按配置发送，未配置时保持旧行为。"""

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

    def test_request_body_carries_configured_params(self) -> None:
        body = self._capture({"baseURL": "http://x/v1", "model": "m",
                              "maxTokens": 512, "temperature": 0.7, "topP": 0.9})
        self.assertEqual(body["model"], "m")
        self.assertEqual(body["max_tokens"], 512)
        self.assertEqual(body["temperature"], 0.7)
        self.assertEqual(body["top_p"], 0.9)

    def test_defaults_keep_old_behavior(self) -> None:
        body = self._capture({"baseURL": "http://x/v1", "model": "m"})
        # temperature 未配置时沿用旧默认 0.2；top_p 未配置时不出现在请求体。
        self.assertEqual(body["temperature"], 0.2)
        self.assertNotIn("top_p", body)
        self.assertEqual(body["max_tokens"], 2048)


if __name__ == "__main__":
    unittest.main()
