"""MCP-HTTP（/mcp）：空间解析、工具调用、只读 key。"""

from __future__ import annotations

import os
import tempfile

import unittest

from server.repositories import registry
from server.tests.support import bootstrap_client, make_key


MCP_HEADERS = {"Content-Type": "application/json",
               "Accept": "application/json, text/event-stream"}


class McpHttpTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.config, self.admin_client, self.admin, self.space_id = bootstrap_client(self.tmp.name)
        self._old_web_dir = os.environ.get("SG_MEM_WEB_DIR")
        os.environ["SG_MEM_WEB_DIR"] = os.path.join(self.tmp.name, "no-web-build")
        self.token = make_key(self.config, self.space_id, self.admin["id"], "write")["token"]
        self.read_token = make_key(self.config, self.space_id, self.admin["id"], "read")["token"]
        from server.tests.support import make_app
        self.client = make_app(self.config)
        self.client.__enter__()

    def tearDown(self) -> None:
        self.client.__exit__(None, None, None)
        if self._old_web_dir is None:
            os.environ.pop("SG_MEM_WEB_DIR", None)
        else:
            os.environ["SG_MEM_WEB_DIR"] = self._old_web_dir
        self.tmp.cleanup()

    def _post(self, payload: dict, token: str | None = "__default__",
              path: str = "/mcp") -> tuple[int, dict]:
        if token == "__default__":
            token = self.token
        headers = dict(MCP_HEADERS)
        if token:
            headers["authorization"] = f"Bearer {token}"
        response = self.client.post(path, json=payload, headers=headers)
        try:
            return response.status_code, response.json()
        except Exception:
            return response.status_code, {}

    def test_admin_page_without_build(self) -> None:
        response = self.client.get("/admin")
        self.assertEqual(response.status_code, 503)
        self.assertIn("前端尚未构建", response.text)

    def test_mcp_requires_client_auth(self) -> None:
        status, _ = self._post({"jsonrpc": "2.0", "id": 1, "method": "tools/list"}, token=None)
        self.assertEqual(status, 401)

    def test_admin_session_cannot_call_mcp(self) -> None:
        status, _ = self._post({"jsonrpc": "2.0", "id": 1, "method": "tools/list"}, token="adm-token")
        self.assertEqual(status, 401)

    def test_initialize_list_and_write(self) -> None:
        status, init = self._post({"jsonrpc": "2.0", "id": 1, "method": "initialize",
                                   "params": {"protocolVersion": "2025-06-18",
                                              "capabilities": {},
                                              "clientInfo": {"name": "test", "version": "1"}}})
        self.assertEqual(status, 200)
        self.assertIn("serverInfo", init.get("result", {}))
        _, listed = self._post({"jsonrpc": "2.0", "id": 2, "method": "tools/list"})
        names = [tool["name"] for tool in listed["result"]["tools"]]
        self.assertEqual(len(names), 11)
        for expected in ("memory_agent", "memory_reflect", "memory_write", "memory_search",
                         "skill_search", "skill_read", "skill_list"):
            self.assertIn(expected, names)
        _, written = self._post({"jsonrpc": "2.0", "id": 3, "method": "tools/call",
                                 "params": {"name": "memory_write",
                                            "arguments": {"type": "note", "title": "MCP 写入",
                                                          "content": "来自 /mcp"}}})
        self.assertFalse(written["result"].get("isError"), written)
        _, searched = self._post({"jsonrpc": "2.0", "id": 4, "method": "tools/call",
                                  "params": {"name": "memory_search",
                                             "arguments": {"query": "MCP"}}})
        self.assertIn("MCP 写入", searched["result"]["content"][0]["text"])

    def test_memory_agent_tool(self) -> None:
        from unittest import mock
        canned = {"ok": True, "mode": "agent", "answer": "端口 31799。",
                  "steps": [{"tool": "memory_search", "ok": True}],
                  "citations": [{"uri": "user/u/x.md", "title": "x", "type": "note"}]}
        with mock.patch("server.mcp.http.agent_service.chat", return_value=canned):
            _, payload = self._post({"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                                     "params": {"name": "memory_agent",
                                                "arguments": {"message": "端口？"}}})
        self.assertFalse(payload["result"].get("isError"), payload)
        text = payload["result"]["content"][0]["text"]
        self.assertIn("端口 31799", text)
        self.assertIn("memory_search", text)

    def test_space_query_param(self) -> None:
        status, _ = self._post({"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                                "params": {"name": "memory_write",
                                           "arguments": {"type": "note", "title": "带空间",
                                                         "content": "x"}}},
                               path=f"/mcp?space={self.space_id}")
        self.assertEqual(status, 200)

    def test_read_key_cannot_write(self) -> None:
        _, written = self._post({"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                                 "params": {"name": "memory_write",
                                            "arguments": {"type": "note", "title": "x",
                                                          "content": "y"}}},
                                token=self.read_token)
        self.assertTrue(written["result"].get("isError"), written)

    def test_multi_space_key_requires_explicit_space(self) -> None:
        second = registry.create_space(self.config["data_dir"], self.admin["id"], "二号")
        key = make_key(self.config, self.space_id, self.admin["id"], "write", "multi")
        from server.repositories import db
        with db.write_tx(self.config["data_dir"]) as conn:
            conn.execute("INSERT INTO api_key_grants(key_id, space_id, permission, created_at) "
                         "VALUES(?,?, 'write', '2026-01-01T00:00:00+08:00')",
                         (key["key"]["id"], second["id"]))
        status, payload = self._post({"jsonrpc": "2.0", "id": 1, "method": "tools/list"},
                                     token=key["token"])
        self.assertEqual(status, 400)
        self.assertEqual(payload.get("error"), "space_required")
        status, _ = self._post({"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
                               token=key["token"], path=f"/mcp?space={second['id']}")
        self.assertEqual(status, 200)

    def test_mcp_unknown_method(self) -> None:
        _, payload = self._post({"jsonrpc": "2.0", "id": 9, "method": "unknown/test"})
        self.assertIn(payload["error"]["code"], (-32601, -32602))


if __name__ == "__main__":
    unittest.main()
