"""服务器端 agent：memory_query 降级/LLM 回答、服务器决策落库。"""

from __future__ import annotations

import json
import os
import sys
import tempfile
import threading
import unittest
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import agent  # noqa: E402
import memory_server  # noqa: E402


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
            content = json.dumps({"selected": "方案 B", "answer": "选 B", "rationale": "证据支持 B", "confidence": 0.8}, ensure_ascii=False)
        status = self.status
        payload = {"choices": [{"message": {"content": content}}]}
        self.send_response(status)
        self.send_header("content-type", "application/json")
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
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
        self.dir = os.path.join(self.tmp.name, "lib")
        memory_server.memory_store.ensure_layout(self.dir)
        self.llm_server, self.base = start_llm()
        StubLLM.reply = "基于记忆的证据回答"
        StubLLM.status = 200
        self.config = {"data_dir": self.dir, "embedding": {}, "llm": {},
                       "agent": {"enabled": True, "baseURL": self.base, "model": "stub", "apiKey": ""}}

    def tearDown(self) -> None:
        self.llm_server.shutdown()
        self.tmp.cleanup()

    def test_memory_query_agent(self) -> None:
        memory_server.memory_store.write_entry(self.dir, {"type": "preference", "title": "部署偏好", "content": "端口用 31799"})
        result = agent.memory_query(self.dir, {"question": "部署端口"}, self.config)
        self.assertEqual(result["mode"], "agent")
        self.assertIn("证据", result["answer"])
        self.assertTrue(result["evidence"][0]["uri"].endswith(".md"))

    def test_memory_query_disabled_degrades(self) -> None:
        memory_server.memory_store.write_entry(self.dir, {"type": "preference", "title": "部署偏好", "content": "端口用 31799"})
        result = agent.memory_query(self.dir, {"question": "端口"}, {**self.config, "agent": {}})
        self.assertEqual(result["mode"], "retrieval")
        self.assertIsNone(result["answer"])
        self.assertIn("未启用", result["note"])
        self.assertTrue(result["evidence"])

    def test_memory_query_llm_failure_degrades(self) -> None:
        StubLLM.status = 500
        result = agent.memory_query(self.dir, {"question": "端口"}, self.config)
        self.assertEqual(result["mode"], "retrieval")
        self.assertIn("降级", result["note"])

    def test_server_decision_records(self) -> None:
        memory_server.memory_store.write_entry(self.dir, {"type": "preference", "title": "部署偏好", "content": "优先方案 B"})
        result = agent.decide(self.dir, {"question": "选哪个方案", "options": ["方案 A", "方案 B"]}, self.config)
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["selected"], "方案 B")
        decisions = memory_server.memory_store.list_entries(self.dir, {"type": "decision"})
        self.assertEqual(decisions["total"], 1)
        self.assertEqual(decisions["entries"][0]["uri"], result["uri"])

    def test_server_decision_requires_agent(self) -> None:
        result = agent.decide(self.dir, {"question": "q", "options": ["a", "b"]}, {**self.config, "agent": {}})
        self.assertFalse(result["ok"])
        self.assertIn("未启用", result["message"])

    def test_agent_config_falls_back_to_llm(self) -> None:
        config = {"agent": {"enabled": True}, "llm": {"baseURL": self.base, "model": "stub"}}
        ok, reason = agent.ready(config)
        self.assertTrue(ok, reason)
        self.assertEqual(agent.resolve_agent_config(config)["model"], "stub")


if __name__ == "__main__":
    unittest.main()
