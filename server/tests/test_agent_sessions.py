"""Agent 会话持久化：CRUD、消息、流式落库与中断落库。"""

from __future__ import annotations

import os
import tempfile
import unittest
from types import SimpleNamespace

from server.repositories import agent_sessions
from server.repositories import db
from server.services import agent as agent_service


class AgentSessionsTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.data = os.path.join(self.tmp.name, "data")
        os.makedirs(self.data, exist_ok=True)
        db.init_db(self.data)
        self.ctx = SimpleNamespace(space_id="sp1", user_id="u1", space={},
                                   space_dir=os.path.join(self.data, "spaces", "sp1"))

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_session_crud_and_messages(self) -> None:
        session = agent_sessions.create_session(self.data, "sp1", "u1")
        self.assertEqual(session["title"], "新对话")
        self.assertEqual(len(agent_sessions.list_sessions(self.data, "sp1", "u1")), 1)

        message = agent_sessions.append_message(
            self.data, session["id"], "sp1", "u1", role="user",
            content="部署端口是多少？")
        self.assertIsNotNone(message)
        # 首条用户消息自动变成会话标题
        listed = agent_sessions.list_sessions(self.data, "sp1", "u1")[0]
        self.assertEqual(listed["title"], "部署端口是多少？")

        agent_sessions.append_message(
            self.data, session["id"], "sp1", "u1", role="assistant",
            content="端口 31799。", reasoning="想一下",
            steps=[{"tool": "memory_search", "ok": True}],
            citations=[{"uri": "user/u1/x.md", "title": "x", "type": "note"}])
        messages = agent_sessions.list_messages(self.data, session["id"], "sp1", "u1")
        self.assertEqual([item["role"] for item in messages], ["user", "assistant"])
        self.assertEqual(messages[1]["steps"][0]["tool"], "memory_search")
        self.assertEqual(messages[1]["citations"][0]["uri"], "user/u1/x.md")
        self.assertFalse(messages[1]["interrupted"])

        renamed = agent_sessions.rename_session(self.data, session["id"], "sp1", "u1", "改名")
        self.assertEqual(renamed["title"], "改名")

        # 其他用户看不到这个会话
        self.assertEqual(agent_sessions.list_messages(self.data, session["id"], "sp1", "u2"), [])
        self.assertIsNone(agent_sessions.rename_session(self.data, session["id"], "sp1", "u2", "x"))

        self.assertTrue(agent_sessions.delete_session(self.data, session["id"], "sp1", "u1"))
        self.assertEqual(agent_sessions.list_sessions(self.data, "sp1", "u1"), [])

    def test_list_sessions_search_and_pagination(self) -> None:
        first = agent_sessions.create_session(self.data, "sp1", "u1", "部署讨论")
        agent_sessions.create_session(self.data, "sp1", "u1", "前端问题")
        listed = agent_sessions.list_sessions(self.data, "sp1", "u1", limit=1, offset=0)
        self.assertEqual(len(listed), 1)
        self.assertEqual(agent_sessions.count_sessions(self.data, "sp1", "u1"), 2)
        matched = agent_sessions.list_sessions(self.data, "sp1", "u1", query="部署")
        self.assertEqual([item["id"] for item in matched], [first["id"]])
        self.assertEqual(agent_sessions.count_sessions(self.data, "sp1", "u1", "部署"), 1)
        # LIKE 通配符按字面量处理
        self.assertEqual(agent_sessions.list_sessions(self.data, "sp1", "u1", query="%"), [])

    def test_session_lock_ttl_and_release(self) -> None:
        from server.repositories import db

        session = agent_sessions.create_session(self.data, "sp1", "u1")
        self.assertTrue(agent_sessions.try_lock_session(self.data, session["id"], "sp1", "u1", 60))
        self.assertFalse(agent_sessions.try_lock_session(self.data, session["id"], "sp1", "u1", 60))
        agent_sessions.unlock_session(self.data, session["id"])
        self.assertTrue(agent_sessions.try_lock_session(self.data, session["id"], "sp1", "u1", 60))
        # 过期的锁允许被抢占
        with db.write_tx(self.data) as conn:
            conn.execute("UPDATE agent_sessions SET lock_until = 1 WHERE id = ?",
                         (session["id"],))
        self.assertTrue(agent_sessions.try_lock_session(self.data, session["id"], "sp1", "u1", 60))

    def test_stream_persists_user_and_assistant(self) -> None:
        session = agent_sessions.create_session(self.data, "sp1", "u1")

        def events():
            yield {"event": "meta", "data": {"mode": "agent"}}
            yield {"event": "content", "data": {"delta": "端口 "}}
            yield {"event": "content", "data": {"delta": "31799。"}}
            yield {"event": "reasoning", "data": {"delta": "想一下"}}
            yield {"event": "step", "data": {"tool": "memory_search", "ok": True, "ms": 3}}
            yield {"event": "done", "data": {"ok": True, "mode": "agent",
                                             "answer": "端口 31799。",
                                             "steps": [{"tool": "memory_search", "ok": True}],
                                             "citations": []}}

        list(agent_service._persist_stream(events(), self.data, session["id"],
                                           self.ctx, "部署端口是多少？"))
        messages = agent_sessions.list_messages(self.data, session["id"], "sp1", "u1")
        self.assertEqual([item["role"] for item in messages], ["user", "assistant"])
        self.assertEqual(messages[1]["content"], "端口 31799。")
        self.assertEqual(messages[1]["reasoning"], "想一下")
        self.assertFalse(messages[1]["interrupted"])

    def test_stream_abort_persists_interrupted_assistant(self) -> None:
        session = agent_sessions.create_session(self.data, "sp1", "u1")

        def events():
            yield {"event": "content", "data": {"delta": "半句话"}}
            yield {"event": "content", "data": {"delta": "……"}}

        stream = agent_service._persist_stream(events(), self.data, session["id"],
                                               self.ctx, "说到一半刷新了")
        next(stream)
        stream.close()  # 模拟客户端断开

        messages = agent_sessions.list_messages(self.data, session["id"], "sp1", "u1")
        self.assertEqual([item["role"] for item in messages], ["user", "assistant"])
        self.assertTrue(messages[1]["interrupted"])
        self.assertEqual(messages[1]["content"], "半句话")

    def test_truncate_and_retry_reuses_pending_user_message(self) -> None:
        session = agent_sessions.create_session(self.data, "sp1", "u1")
        agent_sessions.append_message(self.data, session["id"], "sp1", "u1",
                                      role="user", content="q1")
        agent_sessions.append_message(self.data, session["id"], "sp1", "u1",
                                      role="assistant", content="a1")
        self.assertEqual(agent_sessions.truncate_messages(self.data, session["id"], "sp1", "u1", 1), 1)
        messages = agent_sessions.list_messages(self.data, session["id"], "sp1", "u1")
        self.assertEqual([item["content"] for item in messages], ["q1"])
        # 重试时最后一条仍是 user：不再追加第二条 user
        agent_service._persist_stream(
            iter([{"event": "done", "data": {"ok": True, "mode": "agent", "answer": "a2"}}]),
            self.data, session["id"], self.ctx, "q1").__next__()
        messages = agent_sessions.list_messages(self.data, session["id"], "sp1", "u1")
        self.assertEqual([item["role"] for item in messages], ["user", "assistant"])
        self.assertEqual(messages[1]["content"], "a2")

    def test_concurrent_generation_is_rejected(self) -> None:
        from unittest import mock

        from server.core.errors import ApiError

        session = agent_sessions.create_session(self.data, "sp1", "u1")

        def events(*_args, **_kwargs):
            return iter([{"event": "done", "data": {"ok": True, "mode": "agent",
                                                    "answer": "a"}}])

        with mock.patch("server.services.agent.effective_config", return_value={}), \
                mock.patch("server.services.agent.access.libraries", return_value=[]), \
                mock.patch("server.services.agent.agent_loop.stream_chat", side_effect=events):
            first = agent_service.stream_chat(data_root=self.data, app_config={}, ctx=self.ctx,
                                              body={"message": "q", "sessionId": session["id"]})
            with self.assertRaises(ApiError) as raised:
                agent_service.stream_chat(data_root=self.data, app_config={}, ctx=self.ctx,
                                          body={"message": "q2", "sessionId": session["id"]})
            self.assertEqual(raised.exception.code, "conflict")
            list(first)  # 结束并释放会话锁
            second = agent_service.stream_chat(data_root=self.data, app_config={}, ctx=self.ctx,
                                               body={"message": "q3", "sessionId": session["id"]})
            self.assertTrue(list(second))

    def test_append_to_missing_session_returns_none(self) -> None:
        self.assertIsNone(agent_sessions.append_message(
            self.data, "missing", "sp1", "u1", role="user", content="x"))


if __name__ == "__main__":
    unittest.main()
