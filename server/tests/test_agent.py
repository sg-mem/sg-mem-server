"""服务器端 agent：memory_reflect 降级/LLM 回答、服务器决策落库（空间层）。"""

from __future__ import annotations

import json
import os
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import agent  # noqa: E402
import memory_store  # noqa: E402
import soul  # noqa: E402

LIBRARIES = None


class StubLLM(BaseHTTPRequestHandler):
    reply = "基于记忆的证据回答"
    status = 200

    def log_message(self, *_args):  # noqa: A003
        pass

    def do_POST(self):  # noqa: N802
        length = int(self.headers.get("content-length") or 0)
        body = json.loads(self.rfile.read(length).decode("utf-8"))
        prompt = "\n".join(str(item.get("content")) for item in body.get("messages") or [])
        content = self.reply
        if "JSON 对象" in prompt or '"options"' in prompt:
            content = json.dumps({"selected": "方案 B", "answer": "选 B",
                                  "rationale": "证据支持 B", "confidence": 0.8},
                                 ensure_ascii=False)
        payload = {"choices": [{"message": {"content": content}}]}
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(self.status)
        self.send_header("content-type", "application/json")
        self.send_header("content-length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


def start_llm() -> tuple[ThreadingHTTPServer, str]:
    server = ThreadingHTTPServer(("127.0.0.1", 0), StubLLM)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server, f"http://127.0.0.1:{server.server_address[1]}/v1"


class AgentTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.space = os.path.join(self.tmp.name, "space")
        memory_store.ensure_space_layout(self.space)
        memory_store.ensure_member_layout(self.space, "u1")
        self.libs = [{"prefix": "user/u1", "base": memory_store.member_dir(self.space, "u1"),
                      "layer": "self", "author": "u1", "authorName": "用户一"},
                     {"prefix": "public", "base": memory_store.public_dir(self.space),
                      "layer": "space", "author": None}]
        self.llm_server, self.base = start_llm()
        StubLLM.reply = "基于记忆的证据回答"
        StubLLM.status = 200
        self.config = {"data_dir": self.space, "embedding": {}, "llm": {},
                       "agent": {"enabled": True, "baseURL": self.base, "model": "stub",
                                 "apiKey": ""}}

    def tearDown(self) -> None:
        self.llm_server.shutdown()
        self.tmp.cleanup()

    def _write(self, title: str, content: str) -> dict:
        return memory_store.write_entry(self.space, {"type": "preference", "title": title,
                                                     "content": content},
                                        layer="self", author="u1", author_name="用户一")

    def test_memory_reflect_agent(self) -> None:
        self._write("部署偏好", "端口用 31799")
        result = agent.memory_reflect(self.space, {"question": "部署端口"}, self.config, self.libs)
        self.assertEqual(result["mode"], "agent")
        self.assertIn("证据", result["answer"])
        self.assertTrue(result["evidence"][0]["uri"].startswith("user/u1/"))

    def test_memory_reflect_disabled_degrades(self) -> None:
        self._write("部署偏好", "端口用 31799")
        result = agent.memory_reflect(self.space, {"question": "端口"},
                                    {**self.config, "agent": {}}, self.libs)
        self.assertEqual(result["mode"], "retrieval")
        self.assertIsNone(result["answer"])
        self.assertIn("未启用", result["note"])
        self.assertTrue(result["evidence"])

    def test_memory_reflect_llm_failure_degrades(self) -> None:
        StubLLM.status = 500
        result = agent.memory_reflect(self.space, {"question": "端口"}, self.config, self.libs)
        self.assertEqual(result["mode"], "retrieval")
        self.assertIn("降级", result["note"])

    def test_server_decision_records(self) -> None:
        self._write("部署偏好", "优先方案 B")
        result = agent.decide(self.space, {"question": "选哪个方案",
                                           "options": ["方案 A", "方案 B"]},
                              self.config, self.libs, author="u1", author_name="用户一")
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["selected"], "方案 B")
        self.assertTrue(result["uri"].startswith("user/u1/decisions/"))
        decisions = memory_store.list_entries(self.space, {"type": "decision"}, self.libs)
        self.assertEqual(decisions["total"], 1)
        self.assertEqual(decisions["entries"][0]["uri"], result["uri"])

    def test_server_decision_without_record(self) -> None:
        self._write("部署偏好", "优先方案 B")
        result = agent.decide(self.space, {"question": "选哪个方案",
                                           "options": ["方案 A", "方案 B"]},
                              self.config, self.libs, author="u1", record=False)
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["selected"], "方案 B")
        self.assertNotIn("uri", result)
        self.assertNotIn("id", result)
        decisions = memory_store.list_entries(self.space, {"type": "decision"}, self.libs)
        self.assertEqual(decisions["total"], 0)

    def test_server_decision_requires_agent(self) -> None:
        result = agent.decide(self.space, {"question": "q", "options": ["a", "b"]},
                              {**self.config, "agent": {}}, self.libs, author="u1")
        self.assertFalse(result["ok"])
        self.assertIn("未启用", result["message"])

    def test_merge_soul_uses_agent_and_writes_final(self) -> None:
        soul.write_soul(self.space, "self", "u1", "# 人物画像\n\n旧：简洁")
        with mock.patch("agent.llm.chat",
                        return_value="```markdown\n# 人物画像\n\n语气直接，先给结论。\n```"):
            result = agent.merge_soul(self.space, "self", "u1", "补充：语气直接", self.config)
        self.assertTrue(result["ok"], result)
        self.assertTrue(result["merged"])
        self.assertEqual(result["model"], "stub")
        stored = soul.read_soul(self.space, "self", "u1")
        self.assertTrue(stored["exists"])
        self.assertIn("语气直接", stored["content"])
        self.assertNotIn("```", stored["content"])

    def test_resolve_agent_config_params_fallback(self) -> None:
        merged = agent.resolve_agent_config({"agent": {}, "llm": {"params": {"top_p": 0.5}}})
        self.assertEqual(merged["params"], {"top_p": 0.5})
        explicit = agent.resolve_agent_config({
            "agent": {"params": {"temperature": 0.9}},
            "llm": {"params": {"top_p": 0.5}},
        })
        self.assertEqual(explicit["params"], {"temperature": 0.9})

    def test_merge_soul_requires_agent(self) -> None:
        result = agent.merge_soul(self.space, "self", "u1", "补充", {**self.config, "agent": {}})
        self.assertFalse(result["ok"])
        self.assertIn("未启用", result["message"])

    def test_agent_config_falls_back_to_llm(self) -> None:
        config = {"agent": {"enabled": True}, "llm": {"baseURL": self.base, "model": "stub"}}
        ok, reason = agent.ready(config)
        self.assertTrue(ok, reason)
        self.assertEqual(agent.resolve_agent_config(config)["model"], "stub")


if __name__ == "__main__":
    unittest.main()
