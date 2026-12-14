"""LLM 请求体：服务商「请求参数」JSON 覆盖默认请求体（messages/stream 除外）。"""

from __future__ import annotations

import json

import unittest
from unittest import mock

from server.integrations import llm


class _FakeResponse:
    def __init__(self, payload: dict) -> None:
        self._data = json.dumps(payload, ensure_ascii=False).encode("utf-8")

    def read(self) -> bytes:
        return self._data

    def __enter__(self):
        return self

    def __exit__(self, *_args) -> bool:
        return False


class _FakeStreamResponse:
    def __init__(self, lines: list[bytes]) -> None:
        self._lines = lines

    def __iter__(self):
        return iter(self._lines)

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

        with mock.patch("server.integrations.llm.urllib.request.urlopen", fake_urlopen):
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


class LlmStreamUsageTests(unittest.TestCase):
    def test_stream_end_includes_usage(self) -> None:
        lines = [
            b'data: {"choices":[{"delta":{"content":"\u4f60\u597d"}}]}\n\n',
            b'data: {"choices":[],"usage":{"prompt_tokens":5,"completion_tokens":2}}\n\n',
            b"data: [DONE]\n\n",
        ]

        def fake_urlopen(request, timeout=None):
            return _FakeStreamResponse(lines)

        with mock.patch("server.integrations.llm.urllib.request.urlopen", fake_urlopen):
            chunks = list(llm.chat_stream({"baseURL": "http://x/v1", "model": "m"},
                                          [{"role": "user", "content": "hi"}]))
        end = [chunk for chunk in chunks if chunk["type"] == "end"][0]
        self.assertEqual(end["message"]["content"], "你好")
        self.assertEqual(end["message"]["usage"]["prompt_tokens"], 5)


if __name__ == "__main__":
    unittest.main()
