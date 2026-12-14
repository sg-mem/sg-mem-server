"""工具循环 agent：脚本化 LLM 验证多步工具调用、写开关、步数上限与降级。"""

from __future__ import annotations

import json
import os
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from server.domain import access
from server.domain import agent_loop
from server.integrations import llm
from server.repositories import memory_store


def tool_call(name: str, args: dict, call_id: str = "call_1") -> dict:
    return {"content": "", "tool_calls": [
        {"id": call_id, "type": "function",
         "function": {"name": name, "arguments": json.dumps(args, ensure_ascii=False)}}]}


class ScriptedLLM(BaseHTTPRequestHandler):
    script: list[dict] = []
    stream_script: list[list[dict]] = []
    requests: list[dict] = []
    status = 200

    def log_message(self, *_args):  # noqa: A003
        pass

    def _send_stream(self) -> None:
        self.send_response(ScriptedLLM.status)
        self.send_header("content-type", "text/event-stream")
        self.end_headers()
        if ScriptedLLM.status != 200:
            return
        chunks = (ScriptedLLM.stream_script.pop(0) if ScriptedLLM.stream_script
                  else [{"content": "（流脚本已用尽）"}])
        for delta in chunks:
            data = json.dumps({"choices": [{"delta": delta}]}, ensure_ascii=False)
            self.wfile.write(f"data: {data}\n\n".encode("utf-8"))
        self.wfile.write(b"data: [DONE]\n\n")

    def do_POST(self):  # noqa: N802
        length = int(self.headers.get("content-length") or 0)
        body = json.loads(self.rfile.read(length).decode("utf-8"))
        ScriptedLLM.requests.append(body)
        if body.get("stream"):
            self._send_stream()
            return
        message = (ScriptedLLM.script.pop(0) if ScriptedLLM.script
                   else {"content": "（脚本已用尽）"})
        data = json.dumps({"choices": [{"message": message}]},
                          ensure_ascii=False).encode("utf-8")
        self.send_response(ScriptedLLM.status)
        self.send_header("content-type", "application/json")
        self.send_header("content-length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


class AgentLoopTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.space = os.path.join(self.tmp.name, "space")
        memory_store.ensure_space_layout(self.space)
        memory_store.ensure_member_layout(self.space, "u1")
        memory_store.ensure_member_layout(self.space, "u2")
        self.libs = [
            {"prefix": "user/u1", "base": memory_store.member_dir(self.space, "u1"),
             "layer": "self", "author": "u1", "authorName": "用户一", "writable": True},
            {"prefix": "public", "base": memory_store.public_dir(self.space),
             "layer": "space", "author": None, "authorName": None, "writable": True},
        ]
        self.identity = access.build_identity(
            user_id="u1", user_name="用户一", space={"id": "sp", "status": "active"},
            space_dir=self.space, role="owner", memory_access="self", permission="write",
            member_ids=["u1", "u2"])
        self.llm_server, self.base = self._start_llm()
        ScriptedLLM.script = []
        ScriptedLLM.stream_script = []
        ScriptedLLM.requests = []
        ScriptedLLM.status = 200
        self.config = {
            "data_dir": self.space, "embedding": {},
            "agent": {"enabled": True, "baseURL": self.base, "model": "stub",
                      "timeout": 5, "maxSteps": 6},
        }

    def tearDown(self) -> None:
        self.llm_server.shutdown()
        self.tmp.cleanup()

    def _start_llm(self) -> tuple[ThreadingHTTPServer, str]:
        server = ThreadingHTTPServer(("127.0.0.1", 0), ScriptedLLM)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        return server, f"http://127.0.0.1:{server.server_address[1]}/v1"

    def _write(self, title: str, content: str, *, author: str = "u1") -> dict:
        return memory_store.write_entry(self.space, {"type": "preference", "title": title,
                                                     "content": content},
                                        layer="self", author=author, author_name="用户一")

    def _chat(self, message: str = "部署端口是多少？", **payload) -> dict:
        return agent_loop.chat(self.space, {"message": message, **payload}, self.config,
                               self.libs, None, self.identity)

    def test_two_step_tool_loop_returns_answer_citations_and_steps(self) -> None:
        entry = self._write("部署偏好", "端口用 31799")
        ScriptedLLM.script = [
            tool_call("memory_search", {"query": "部署端口"}, "c1"),
            tool_call("memory_read", {"uri": entry["uri"]}, "c2"),
            {"content": "端口用 31799。"},
        ]
        result = self._chat()
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["mode"], "agent")
        self.assertEqual(result["answer"], "端口用 31799。")
        self.assertEqual([step["tool"] for step in result["steps"]],
                         ["memory_search", "memory_read"])
        self.assertTrue(all(step["ok"] for step in result["steps"]))
        self.assertEqual(result["citations"][0]["uri"], entry["uri"])
        self.assertEqual(result["usage"]["steps"], 2)
        # 第二轮请求里应带上工具结果与 assistant 的 tool_calls
        roles = [message["role"] for message in ScriptedLLM.requests[1]["messages"]]
        self.assertIn("assistant", roles)
        self.assertIn("tool", roles)

    def test_request_carries_read_tools_but_not_write_tools(self) -> None:
        self._write("部署偏好", "端口用 31799")
        ScriptedLLM.script = [{"content": "好的"}]
        self._chat()
        body = ScriptedLLM.requests[0]
        names = [tool["function"]["name"] for tool in body["tools"]]
        self.assertIn("memory_search", names)
        self.assertIn("memory_overview", names)
        self.assertNotIn("memory_write", names)

    def test_write_tool_executes_when_enabled(self) -> None:
        self.config["agent"]["writeEnabled"] = True
        self.config["agent"]["tools"] = ["memory_search", "memory_write"]
        ScriptedLLM.script = [
            tool_call("memory_write", {"type": "preference", "title": "新偏好",
                                       "content": "答案用中文", "tags": ["偏好"]}, "c1"),
            {"content": "已记住。"},
        ]
        result = self._chat("记住：答案用中文")
        self.assertEqual(result["mode"], "agent")
        self.assertTrue(result["steps"][0]["ok"], result["steps"])
        self.assertTrue(result["citations"][0]["uri"].startswith("user/u1/"))
        stored = memory_store.read_entry(self.space, result["citations"][0]["uri"])
        self.assertIsNotNone(stored)
        self.assertIn("答案用中文", stored["body"])

    def test_write_tool_refused_when_disabled(self) -> None:
        ScriptedLLM.script = [
            tool_call("memory_write", {"type": "note", "title": "x", "content": "y"}, "c1"),
            {"content": "无法写入。"},
        ]
        result = self._chat("写一条")
        self.assertEqual([step["tool"] for step in result["steps"]], ["memory_write"])
        self.assertFalse(result["steps"][0]["ok"])
        self.assertIn("未开放", result["steps"][0]["error"])

    def test_write_tool_not_exposed_by_default(self) -> None:
        self.config["agent"]["writeEnabled"] = True
        ScriptedLLM.script = [
            tool_call("memory_write", {"type": "note", "title": "x", "content": "y"}, "c1"),
            {"content": "无法写入。"},
        ]
        result = self._chat("写一条")
        self.assertIn("未开放", result["steps"][0]["error"])

    def test_max_steps_forces_final_answer(self) -> None:
        self._write("部署偏好", "端口用 31799")
        self.config["agent"]["maxSteps"] = 1
        ScriptedLLM.script = [
            tool_call("memory_search", {"query": "部署"}, "c1"),
            {"content": "基于已有信息：端口 31799。"},
        ]
        result = self._chat()
        self.assertEqual(result["mode"], "agent")
        self.assertEqual(len(result["steps"]), 1)
        self.assertIn("上限", result["note"])
        self.assertIn("31799", result["answer"])
        self.assertNotIn("tools", ScriptedLLM.requests[1])

    def test_tool_error_is_reported_and_loop_continues(self) -> None:
        ScriptedLLM.script = [
            tool_call("memory_read", {"uri": "user/u1/memories/preferences/missing.md"}, "c1"),
            {"content": "没找到。"},
        ]
        result = self._chat("读一条不存在的记忆")
        self.assertEqual(result["mode"], "agent")
        self.assertFalse(result["steps"][0]["ok"])
        self.assertIn("不存在", result["steps"][0]["error"])

    def test_other_user_private_entry_is_not_readable(self) -> None:
        # u2 写一条 self 记忆；u1 的 memoryAccess=self，不应该能读。
        theirs = memory_store.write_entry(
            self.space, {"type": "note", "title": "u2 的秘密", "content": "机密"},
            layer="self", author="u2", author_name="用户二")
        member = access.build_identity(
            user_id="u1", user_name="用户一", space={"id": "sp", "status": "active"},
            space_dir=self.space, role="writer", memory_access="self", permission="write",
            member_ids=["u1", "u2"])
        ScriptedLLM.script = [
            tool_call("memory_read", {"uri": theirs["uri"]}, "c1"),
            {"content": "无权读取。"},
        ]
        result = agent_loop.chat(self.space, {"message": "读 u2 的秘密"}, self.config,
                                 self.libs, None, member)
        self.assertFalse(result["steps"][0]["ok"])
        self.assertNotIn("机密", json.dumps(result, ensure_ascii=False))

    def test_agent_disabled_degrades_to_retrieval(self) -> None:
        self._write("部署偏好", "端口用 31799")
        result = agent_loop.chat(self.space, {"message": "部署端口"},
                                 {**self.config, "agent": {}}, self.libs, None, self.identity)
        self.assertEqual(result["mode"], "retrieval")
        self.assertIsNone(result["answer"])
        self.assertIn("未启用", result["note"])
        self.assertTrue(result["evidence"])

    def test_llm_failure_degrades_to_retrieval_with_steps(self) -> None:
        ScriptedLLM.status = 500
        result = self._chat()
        self.assertEqual(result["mode"], "retrieval")
        self.assertIn("降级", result["note"])

    def test_invalid_tool_arguments_do_not_crash(self) -> None:
        broken = {"content": "", "tool_calls": [
            {"id": "c1", "type": "function",
             "function": {"name": "memory_search", "arguments": "{not json"}}]}
        ScriptedLLM.script = [broken, {"content": "参数坏了，直接回答。"}]
        result = self._chat("检索")
        self.assertEqual(result["mode"], "agent")
        self.assertFalse(result["steps"][0]["ok"])
        self.assertIn("JSON", result["steps"][0]["error"])

    def test_unknown_tool_is_rejected(self) -> None:
        ScriptedLLM.script = [
            tool_call("shell_exec", {"cmd": "ls"}, "c1"),
            {"content": "没有这个工具。"},
        ]
        result = self._chat("执行命令")
        self.assertFalse(result["steps"][0]["ok"])
        self.assertIn("未开放", result["steps"][0]["error"])

    def test_history_is_sent_before_current_question(self) -> None:
        ScriptedLLM.script = [{"content": "还记得。"}]
        self._chat("刚才说了什么", history=[{"role": "user", "content": "暗号是紫色鲸鱼"},
                                            {"role": "assistant", "content": "收到"}])
        messages = ScriptedLLM.requests[0]["messages"]
        self.assertEqual([message["role"] for message in messages],
                         ["system", "user", "assistant", "user"])
        self.assertEqual(messages[3]["content"], "刚才说了什么")

    def test_stream_chat_emits_reasoning_steps_and_done(self) -> None:
        self._write("部署偏好", "端口用 31799")
        ScriptedLLM.stream_script = [
            [
                {"reasoning_content": "先想一下"},
                {"content": "我查一下。"},
                {"tool_calls": [{"index": 0, "id": "c1",
                                 "function": {"name": "memory_search",
                                              "arguments": "{\"query\": \"部署\"}"}}]},
            ],
            [{"reasoning_content": "证据有了"}, {"content": "端口用 31799。"}],
        ]
        events = list(agent_loop.stream_chat(self.space, {"message": "部署端口"},
                                             self.config, self.libs, None, self.identity))
        kinds = [event["event"] for event in events]
        self.assertEqual(kinds[0], "meta")
        self.assertIn("reasoning", kinds)
        self.assertIn("step_start", kinds)
        self.assertIn("step", kinds)
        self.assertEqual(kinds[-1], "done")
        done = events[-1]["data"]
        self.assertEqual(done["mode"], "agent")
        self.assertEqual(done["answer"], "端口用 31799。")
        self.assertEqual([step["tool"] for step in done["steps"]], ["memory_search"])
        reasoning = "".join(event["data"]["delta"] for event in events
                            if event["event"] == "reasoning")
        self.assertIn("先想一下", reasoning)

    def test_stream_chat_final_answer_streams_token_by_token(self) -> None:
        ScriptedLLM.stream_script = [[{"content": "你"}, {"content": "好"}, {"content": "呀"}]]
        events = list(agent_loop.stream_chat(self.space, {"message": "打招呼"},
                                             self.config, self.libs, None, self.identity))
        content = "".join(event["data"]["delta"] for event in events
                          if event["event"] == "content")
        self.assertEqual(content, "你好呀")
        self.assertEqual(events[-1]["data"]["answer"], "你好呀")

    def test_llm_chat_stream_assembles_split_tool_arguments(self) -> None:
        ScriptedLLM.stream_script = [[
            {"reasoning_content": "想"},
            {"tool_calls": [{"index": 0, "id": "c1",
                             "function": {"name": "memory_search",
                                          "arguments": "{\"query\":"}}]},
            {"tool_calls": [{"index": 0,
                             "function": {"arguments": "\"部署\"}"}}]},
        ]]
        chunks = list(llm.chat_stream(self.config["agent"], [{"role": "user", "content": "x"}],
                                      timeout=5))
        end = [chunk for chunk in chunks if chunk["type"] == "end"][0]
        self.assertEqual(end["message"]["tool_calls"][0]["name"], "memory_search")
        self.assertEqual(end["message"]["tool_calls"][0]["arguments"], '{"query":"部署"}')
        self.assertEqual(end["message"]["reasoning"], "想")

    def test_stream_chat_degrades_on_llm_error(self) -> None:
        self._write("部署偏好", "端口用 31799")
        ScriptedLLM.status = 500
        events = list(agent_loop.stream_chat(self.space, {"message": "部署端口"},
                                             self.config, self.libs, None, self.identity))
        done = events[-1]["data"]
        self.assertEqual(events[-1]["event"], "done")
        self.assertEqual(done["mode"], "retrieval")
        self.assertIn("降级", done["note"])

    def test_model_without_tools_returns_plain_text(self) -> None:
        ScriptedLLM.script = [{"content": "直接回答。"}]
        result = self._chat()
        self.assertEqual(result["answer"], "直接回答。")
        self.assertEqual(result["steps"], [])


if __name__ == "__main__":
    unittest.main()
