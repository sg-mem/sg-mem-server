"""MCP-HTTP（/mcp）与管理台页面（/admin）。"""

from __future__ import annotations

import json
import os
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import memory_server  # noqa: E402


class McpHttpTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = os.path.join(self.tmp.name, "lib")
        config = {"host": "127.0.0.1", "port": 0, "data_dir": self.dir, "token": "tk",
                  "adminToken": "", "multiUser": False, "embedding": {}, "llm": {}, "agent": {},
                  "capture": {"enabled": True}}
        self.server = memory_server.serve(config)
        self.port = self.server.server_address[1]
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def tearDown(self) -> None:
        self.server.shutdown()
        self.server.server_close()
        self.tmp.cleanup()

    def _post(self, path: str, payload: dict, token: str | None = "tk") -> tuple[int, dict]:
        request = urllib.request.Request(f"http://127.0.0.1:{self.port}{path}",
                                         data=json.dumps(payload).encode(), method="POST")
        request.add_header("content-type", "application/json")
        if token:
            request.add_header("authorization", f"Bearer {token}")
        try:
            with urllib.request.urlopen(request, timeout=10) as response:
                return response.status, json.loads(response.read().decode())
        except urllib.error.HTTPError as error:
            raw = error.read().decode()
            return error.code, json.loads(raw) if raw.startswith("{") else {}

    def _get(self, path: str, token: str | None = None) -> tuple[int, str]:
        request = urllib.request.Request(f"http://127.0.0.1:{self.port}{path}", method="GET")
        if token:
            request.add_header("authorization", f"Bearer {token}")
        try:
            with urllib.request.urlopen(request, timeout=10) as response:
                return response.status, response.read().decode()
        except urllib.error.HTTPError as error:
            return error.code, error.read().decode()

    def test_admin_page(self) -> None:
        status, body = self._get("/admin")
        self.assertEqual(status, 200)
        self.assertIn("sg-mem 管理台", body)
        self.assertIn("Agent Bot", body)
        self.assertIn("/api/memory/query", body)

    def test_mcp_requires_auth(self) -> None:
        status, _ = self._post("/mcp", {"jsonrpc": "2.0", "id": 1, "method": "tools/list"}, token=None)
        self.assertEqual(status, 401)

    def test_mcp_initialize_list_call(self) -> None:
        status, init = self._post("/mcp", {"jsonrpc": "2.0", "id": 1, "method": "initialize",
                                           "params": {"protocolVersion": "2024-11-05"}})
        self.assertEqual(status, 200)
        self.assertEqual(init["result"]["serverInfo"]["name"], "sg-mem")
        _, listed = self._post("/mcp", {"jsonrpc": "2.0", "id": 2, "method": "tools/list"})
        names = [tool["name"] for tool in listed["result"]["tools"]]
        self.assertIn("memory_query", names)
        self.assertIn("decision_ask", names)
        self.assertIn("decision_answer", names)
        _, written = self._post("/mcp", {"jsonrpc": "2.0", "id": 3, "method": "tools/call",
                                         "params": {"name": "memory_write",
                                                    "arguments": {"type": "note", "title": "MCP 写入", "content": "来自 /mcp"}}})
        self.assertFalse(written["result"]["isError"], written)
        _, searched = self._post("/mcp", {"jsonrpc": "2.0", "id": 4, "method": "tools/call",
                                          "params": {"name": "memory_search", "arguments": {"query": "MCP"}}})
        self.assertIn("MCP 写入", searched["result"]["content"][0]["text"])

    def test_mcp_notification(self) -> None:
        status, body = self._post("/mcp", {"jsonrpc": "2.0", "method": "notifications/initialized"})
        self.assertEqual(status, 202)
        self.assertEqual(body, {})

    def test_mcp_unknown_method(self) -> None:
        _, payload = self._post("/mcp", {"jsonrpc": "2.0", "id": 9, "method": "resources/list"})
        self.assertEqual(payload["error"]["code"], -32601)

    def test_mcp_memory_query_retrieval(self) -> None:
        _, payload = self._post("/mcp", {"jsonrpc": "2.0", "id": 5, "method": "tools/call",
                                         "params": {"name": "memory_query", "arguments": {"question": "没有任何记忆的问题"}}})
        result = json.loads(payload["result"]["content"][0]["text"])
        self.assertEqual(result["mode"], "retrieval")
        self.assertIn("未启用", result["note"])


if __name__ == "__main__":
    unittest.main()
