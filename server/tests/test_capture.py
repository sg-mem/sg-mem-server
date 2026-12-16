"""自动捕获 + 蒸馏：捕获落在 user/<uid>/captures/<server>/<Y>/<M>/<D>/<agent>/<session>.jsonl。"""

from __future__ import annotations

import concurrent.futures
import datetime
import hashlib
import json
import os
import tempfile

import unittest
from unittest import mock

from server.domain import capture
from server.domain import distill
from server.repositories import memory_store
from server.tests.support import bootstrap_client


def _read_lines(path: str) -> list[dict]:
    with open(path, encoding="utf-8") as handle:
        return [json.loads(line) for line in handle if line.strip()]


FIXED_TZ = datetime.timezone(datetime.timedelta(hours=8))


class CaptureTestBase(unittest.TestCase):
    """固定测试用的服务端时区，避免 CI（UTC）与本地（+08）的日目录断言漂移。"""

    @classmethod
    def setUpClass(cls) -> None:
        super().setUpClass()
        cls._tz_patch = mock.patch("server.domain.capture._local_tz", return_value=FIXED_TZ)
        cls._tz_patch.start()

    @classmethod
    def tearDownClass(cls) -> None:
        cls._tz_patch.stop()
        super().tearDownClass()


class CaptureTests(CaptureTestBase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.space = os.path.join(self.tmp.name, "space")
        memory_store.ensure_space_layout(self.space)
        memory_store.ensure_member_layout(self.space, "u1")

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def _store(self, payload: dict, capture_config: dict | None = None,
               llm_config: dict | None = None, **kwargs) -> dict:
        return capture.store_capture(self.space, "u1", payload, capture_config, llm_config,
                                     **kwargs)

    def _file(self, result: dict) -> str:
        return os.path.join(self.space, result["path"])

    def _meta(self, result: dict) -> str:
        return os.path.join(self.space, result["metaPath"])

    def test_capture_path_layout_and_metadata(self) -> None:
        result = self._store({
            "sessionId": "session-abc", "turn": 3,
            "title": "捕获改造", "cwd": "/data/ai/sg-mem/x/sub",
            "pwd": "/data/ai/sg-mem/x",
            "project_hint": {"git_remote": "git@github.com:sg-mem/x.git"},
            "server": "linux-dev",
            "occurredAt": "2026-12-15T10:00:00+08:00",
            "agent": {
                "id": "agent-lead", "name": "lead", "preset": "lead",
                "kind": "subagent", "origin": "subagent",
                "parentSessionId": "session-parent", "delegationDepth": 1,
            },
            "client": {"name": "@dongasai/dsh-sg-mem-client", "version": "0.6.5",
                       "host": "dsh", "hostname": "linux-dev", "platform": "linux"},
            "model": {"provider": "deepseek", "model": "deepseek-chat"},
            "turnMeta": {
                "startedAt": "2026-12-15T09:59:45+08:00",
                "endedAt": "2026-12-15T10:00:00+08:00",
                "durationMs": 15000, "steps": 2, "reason": "completed",
                "interrupted": False,
                "usage": {"inputTokens": 1200, "outputTokens": 300, "totalTokens": 1500},
            },
            "messages": [
                {"id": "m-1", "seq": 7, "role": "user", "content": "你好", "time": 1765764000000},
                {"id": "m-2", "seq": 8, "role": "assistant", "content": "在的", "time": 1765764015000},
            ],
            "traceId": "trace-1",
        })
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["stored"], 2)
        self.assertEqual(result["path"],
                         "user/u1/captures/linux-dev/2026/12/15/lead/session-abc.jsonl")
        self.assertEqual(result["metaPath"],
                         "user/u1/captures/linux-dev/2026/12/15/lead/session-abc.meta.json")
        self.assertEqual(result["projectId"], "github.com-sg-mem-x")
        self.assertTrue(os.path.exists(self._file(result)))
        self.assertTrue(os.path.exists(self._meta(result)))

        line = _read_lines(self._file(result))[0]
        self.assertEqual(line["schema"], capture.SCHEMA_RECORD)
        self.assertTrue(line["recordId"].startswith("cap_"))
        self.assertEqual(line["day"], "2026-12-15")
        self.assertEqual(line["server"], {"id": "linux-dev", "hostname": "linux-dev",
                                         "platform": "linux"})
        self.assertEqual(line["agent"]["id"], "agent-lead")
        self.assertEqual(line["agent"]["name"], "lead")
        self.assertEqual(line["agent"]["kind"], "subagent")
        self.assertEqual(line["agent"]["parentSessionId"], "session-parent")
        self.assertEqual(line["agent"]["delegationDepth"], 1)
        self.assertEqual(line["session"]["id"], "session-abc")
        self.assertEqual(line["session"]["turn"], 3)
        self.assertEqual(line["session"]["projectId"], "github.com-sg-mem-x")
        self.assertEqual(line["session"]["pwd"], "/data/ai/sg-mem/x")
        self.assertEqual(line["session"]["cwd"], "/data/ai/sg-mem/x/sub")
        self.assertEqual(line["turn"]["reason"], "completed")
        self.assertEqual(line["turn"]["durationMs"], 15000)
        self.assertEqual(line["turn"]["steps"], 2)
        self.assertEqual(line["turn"]["usage"]["inputTokens"], 1200)
        self.assertEqual(line["client"]["version"], "0.6.5")
        self.assertEqual(line["model"]["model"], "deepseek-chat")
        self.assertEqual(line["metadata"], {"traceId": "trace-1"})
        self.assertEqual(line["capture"]["mode"], "auto")
        self.assertEqual(line["stats"]["messages"], 2)
        self.assertEqual(line["stats"]["redacted"], {})
        self.assertEqual(line["messages"][0]["id"], "m-1")
        self.assertEqual(line["messages"][0]["seq"], 7)
        self.assertEqual(line["messages"][0]["chars"], 2)
        self.assertEqual(len(line["messages"][0]["sha256"]), 64)
        self.assertEqual(len(line["messages"][0]["time"]), 25)  # ISO 本地时间
        self.assertEqual(line["messages"][1]["truncated"], False)

        meta = _read_lines(self._meta(result))[0]  # meta 是单行 JSON 对象
        self.assertEqual(meta["schema"], capture.SCHEMA_FILE)
        self.assertEqual(meta["turns"], 1)
        self.assertEqual(meta["messages"], 2)
        self.assertEqual(meta["agent"]["name"], "lead")
        self.assertEqual(meta["bytes"], os.path.getsize(self._file(result)))

    def test_capture_records_scope(self) -> None:
        result = self._store({
            "sessionId": "s2", "turn": 1, "cwd": "/data/ai/sg-mem/x/sub",
            "pwd": "/data/ai/sg-mem/x",
            "project_hint": {"git_remote": "git@github.com:sg-mem/x.git"},
            "server": "laptop",
            "occurredAt": "2026-12-15T10:00:00+08:00",
            "messages": [{"role": "user", "content": "hi", "time": 1}],
        })
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["projectId"], "github.com-sg-mem-x")
        self.assertEqual(result["path"],
                         "user/u1/captures/laptop/2026/12/15/dsh/s2.jsonl")
        line = _read_lines(self._file(result))[0]
        self.assertEqual(line["session"]["projectId"], "github.com-sg-mem-x")
        self.assertEqual(line["server"]["id"], "laptop")
        self.assertEqual(line["session"]["pwd"], "/data/ai/sg-mem/x")
        self.assertEqual(line["session"]["cwd"], "/data/ai/sg-mem/x/sub")
        # 没有 agent 信息时：id 用 sessionId，name 用 source，kind 用 primary。
        self.assertEqual(line["agent"]["id"], "s2")
        self.assertEqual(line["agent"]["name"], "dsh")
        self.assertEqual(line["agent"]["kind"], "primary")

    def test_list_captures_and_filter_by_day(self) -> None:
        self._store({
            "sessionId": "list-1", "title": "第一轮",
            "occurredAt": "2026-12-15T10:00:00+08:00",
            "messages": [{"role": "user", "content": "第一轮"}],
        })
        self._store({
            "sessionId": "list-2", "title": "第二轮",
            "occurredAt": "2026-12-15T11:00:00+08:00",
            "messages": [{"role": "user", "content": "第二轮"}],
        })
        rows = capture.list_captures(self.space, ["u1"], limit=10)
        self.assertEqual([row["sessionId"] for row in rows], ["list-2", "list-1"])
        self.assertEqual(rows[0]["messages"][0]["content"], "第二轮")
        self.assertEqual(rows[0]["title"], "第二轮")
        self.assertEqual(rows[0]["serverId"], "unknown-server")
        self.assertEqual(rows[0]["agent"]["name"], "dsh")
        self.assertEqual(rows[0]["path"],
                         "user/u1/captures/unknown-server/2026/12/15/dsh/list-2.jsonl")
        self.assertEqual(capture.list_captures(self.space, ["u1"], day="2000-01-01"), [])
        # 看不见的用户不返回
        self.assertEqual(capture.list_captures(self.space, ["u2"]), [])

    def test_list_filters_and_cross_day_order(self) -> None:
        self._store({
            "sessionId": "s-a", "server": "box-a",
            "agent": {"id": "a1", "name": "alpha", "preset": "alpha"},
            "occurredAt": "2026-12-14T23:00:00+08:00",
            "messages": [{"role": "user", "content": "a"}],
        })
        self._store({
            "sessionId": "s-b", "server": "box-b",
            "agent": {"id": "a2", "name": "beta", "preset": "beta"},
            "occurredAt": "2026-12-15T09:00:00+08:00",
            "messages": [{"role": "user", "content": "b"}],
        })
        self._store({
            "sessionId": "s-c", "server": "box-b",
            "agent": {"id": "a2", "name": "beta", "preset": "beta"},
            "occurredAt": "2026-12-15T10:00:00+08:00",
            "messages": [{"role": "user", "content": "c"}],
        })
        all_rows = capture.list_captures(self.space, ["u1"], limit=10)
        self.assertEqual([row["sessionId"] for row in all_rows], ["s-c", "s-b", "s-a"])
        self.assertEqual([row["sessionId"] for row in capture.list_captures(
            self.space, ["u1"], day="2026-12-14")], ["s-a"])
        self.assertEqual([row["sessionId"] for row in capture.list_captures(
            self.space, ["u1"], server="box-b")], ["s-c", "s-b"])
        self.assertEqual([row["sessionId"] for row in capture.list_captures(
            self.space, ["u1"], agent="beta")], ["s-c", "s-b"])
        self.assertEqual([row["sessionId"] for row in capture.list_captures(
            self.space, ["u1"], agent="a1")], ["s-a"])
        self.assertEqual([row["sessionId"] for row in capture.list_captures(
            self.space, ["u1"], session_id="s-b")], ["s-b"])

    def test_session_across_days_splits_files(self) -> None:
        first = self._store({
            "sessionId": "span", "server": "box",
            "agent": {"id": "ag", "name": "lead"},
            "occurredAt": "2026-12-14T23:59:00+08:00",
            "messages": [{"role": "user", "content": "before midnight"}],
        })
        second = self._store({
            "sessionId": "span", "server": "box",
            "agent": {"id": "ag", "name": "lead"},
            "occurredAt": "2026-12-15T00:01:00+08:00",
            "messages": [{"role": "user", "content": "after midnight"}],
        })
        self.assertIn("/2026/12/14/lead/span.jsonl", first["path"])
        self.assertIn("/2026/12/15/lead/span.jsonl", second["path"])
        rows = capture.list_captures(self.space, ["u1"], session_id="span")
        self.assertEqual(len(rows), 2)
        self.assertEqual([row["day"] for row in rows], ["2026-12-15", "2026-12-14"])
        stats = capture.count_captures(self.space)
        self.assertEqual(stats["files"], 2)
        self.assertEqual(stats["lines"], 2)
        self.assertEqual(stats["turns"], 2)
        self.assertEqual(stats["messages"], 2)
        self.assertEqual(stats["servers"], 1)
        self.assertEqual(stats["agents"], 1)

    def test_store_capture_and_redact(self) -> None:
        result = self._store({
            "sessionId": "s1", "turn": 2, "cwd": "/tmp/project",
            "messages": [
                {"role": "user", "content": "我的 key 是 sk-abcdefghijklmnop", "time": 1},
                {"role": "assistant", "content": "好的", "time": 2},
            ],
        })
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["stored"], 2)
        self.assertIn(os.path.join("user", "u1", "captures"), result["path"])
        line = _read_lines(self._file(result))[0]
        self.assertEqual(line["session"]["id"], "s1")
        self.assertEqual(line["author"], "u1")
        self.assertIn("[REDACTED:SK]", line["messages"][0]["content"])
        self.assertNotIn("sk-abcdefghijklmnop", line["messages"][0]["content"])
        self.assertEqual(line["redacted"], ["SK"])
        self.assertEqual(line["stats"]["redacted"], {"SK": 1})
        self.assertEqual(capture.count_captures(self.space)["lines"], 1)

    def test_message_truncation_and_hash(self) -> None:
        long_text = "x" * 50
        result = self._store({
            "sessionId": "long", "occurredAt": "2026-12-15T10:00:00+08:00",
            "messages": [{"role": "user", "content": long_text, "seq": 4, "time": 1765764000000}],
        }, {"maxMessageChars": 10})
        line = _read_lines(self._file(result))[0]
        message = line["messages"][0]
        self.assertEqual(message["content"], "x" * 10)
        self.assertEqual(message["chars"], 10)
        self.assertTrue(message["truncated"])
        self.assertEqual(message["id"], "seq:4")
        self.assertEqual(message["sha256"], hashlib.sha256(b"x" * 10).hexdigest())

    def test_meta_aggregates_and_rebuilds(self) -> None:
        first = self._store({
            "sessionId": "meta-1", "server": "box",
            "agent": {"id": "ag", "name": "lead"},
            "occurredAt": "2026-12-15T10:00:00+08:00",
            "turnMeta": {"reason": "completed"},
            "messages": [{"role": "user", "content": "hello"}],
        })
        second = self._store({
            "sessionId": "meta-1", "server": "box", "turn": 2,
            "agent": {"id": "ag", "name": "lead"},
            "occurredAt": "2026-12-15T10:05:00+08:00",
            "turnMeta": {"reason": "aborted"},
            "messages": [{"role": "user", "content": "again"},
                         {"role": "assistant", "content": "ok"}],
        })
        self.assertEqual(first["path"], second["path"])
        meta_path = self._meta(second)
        meta = _read_lines(meta_path)[0]
        self.assertEqual(meta["turns"], 2)
        self.assertEqual(meta["messages"], 3)
        self.assertEqual(meta["turnsByReason"], {"completed": 1, "aborted": 1})
        self.assertEqual(meta["firstOccurredAt"], "2026-12-15T10:00:00+08:00")
        self.assertEqual(meta["lastOccurredAt"], "2026-12-15T10:05:00+08:00")

        os.remove(meta_path)
        rebuilt = capture.read_capture_meta(self._file(second),
                                            day="2026-12-15")
        self.assertEqual(rebuilt["turns"], 2)
        self.assertEqual(rebuilt["messages"], 3)
        self.assertTrue(os.path.exists(meta_path))
        self.assertEqual(capture.count_captures(self.space)["lines"], 2)

    def test_slug_sanitizes_path_segments(self) -> None:
        result = self._store({
            "sessionId": "../escape", "server": "../../etc",
            "agent": {"id": "agent/../x", "name": "Lead/Agent"},
            "occurredAt": "2026-12-15T10:00:00+08:00",
            "messages": [{"role": "user", "content": "x"}],
        })
        self.assertTrue(result["ok"], result)
        parts = result["path"].split("/")
        self.assertNotIn("..", parts)
        self.assertIn("user/u1/captures", result["path"])
        self.assertNotIn("/etc/", result["path"])
        line = _read_lines(self._file(result))[0]
        self.assertEqual(line["server"]["id"], "../../etc")
        self.assertEqual(line["agent"]["id"], "agent/../x")
        self.assertEqual(line["agent"]["name"], "Lead/Agent")
        self.assertEqual(line["session"]["id"], "../escape")
        # 被改写的段追加 hash 后缀，防撞。
        self.assertTrue(parts[-2].startswith("lead-agent-"))
        self.assertTrue(parts[-1].startswith("escape-"))
        self.assertTrue(capture.slug_segment("lead", "x") == "lead")
        self.assertEqual(capture.slug_segment("Lead", "x").split("-")[0], "lead")

    def test_concurrent_appends_keep_all_lines(self) -> None:
        def push(index: int) -> dict:
            return self._store({
                "sessionId": "concurrent", "server": "box",
                "agent": {"id": "ag", "name": "lead"},
                "occurredAt": f"2026-12-15T10:00:{index:02d}+08:00",
                "turn": index + 1,
                "messages": [{"role": "user", "content": f"message-{index}"}],
            })

        with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
            results = list(pool.map(push, range(20)))
        self.assertTrue(all(item["ok"] for item in results), results)
        paths = {item["path"] for item in results}
        self.assertEqual(len(paths), 1)
        path = os.path.join(self.space, next(iter(paths)))
        records = _read_lines(path)
        self.assertEqual(len(records), 20)
        self.assertEqual({record["messages"][0]["content"] for record in records},
                         {f"message-{index}" for index in range(20)})
        meta = capture.read_capture_meta(path)
        self.assertEqual(meta["turns"], 20)
        self.assertEqual(meta["bytes"], os.path.getsize(path))

    def test_capture_disabled(self) -> None:
        result = capture.store_capture(self.space, "u1",
                                      {"sessionId": "s", "messages": [{"role": "user", "content": "x"}]},
                                      {"enabled": False})
        self.assertFalse(result["ok"])
        self.assertIn("关闭", result["note"])

    def test_capture_requires_session(self) -> None:
        result = capture.store_capture(self.space, "u1",
                                      {"messages": [{"role": "user", "content": "x"}]})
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
            result = capture.store_capture(self.space, "u1", {
                "sessionId": "s2", "turn": 1,
                "messages": [{"role": "user", "content": "以后都用中文回复我"}],
            }, {"enabled": True, "autoDistill": True}, {"enabled": True, "baseURL": "http://x", "model": "fake"})
        finally:
            distill.llm.chat = original
            distill.llm.llm_ready = original_ready
        self.assertTrue(result["ok"], result)
        self.assertTrue(result["distilled"], result)
        self.assertEqual(len(calls), 1)
        entry = memory_store.read_entry(self.space, result["distilled"][0]["uri"])
        self.assertEqual(entry["title"], "回复用中文")
        self.assertEqual(entry["layer"], "self")

    def test_distill_normalize_filters_bad(self) -> None:
        original = distill.llm.chat
        original_ready = distill.llm.llm_ready
        distill.llm.chat = lambda config, messages, timeout=60.0: '[{"type":"decision","title":"x","content":"y"}, {"type":"note","title":"合法","content":"正文"}]'
        distill.llm.llm_ready = lambda config: (True, "")
        try:
            result = distill.distill("原文", {"enabled": True, "baseURL": "http://x", "model": "fake",
                                              "space_dir": self.space, "author": "u1"})
        finally:
            distill.llm.chat = original
            distill.llm.llm_ready = original_ready
        self.assertEqual(len(result["written"]), 1)
        self.assertEqual(result["written"][0]["title"], "合法")
        self.assertEqual(len(result["dropped"]), 1)

    def test_distill_disabled(self) -> None:
        result = distill.distill("原文", {"enabled": False, "space_dir": self.space, "author": "u1"})
        self.assertFalse(result["ok"])
        self.assertIn("未开启", result["note"])


class CaptureHttpTests(CaptureTestBase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.config, self.client, self.admin, self.space_id = bootstrap_client(self.tmp.name)
        self.client.__enter__()
        from server.tests.support import make_key
        self.headers = {"authorization": f"Bearer {make_key(self.config, self.space_id, self.admin['id'])['token']}"}

    def tearDown(self) -> None:
        self.client.__exit__(None, None, None)
        self.tmp.cleanup()

    def test_capture_endpoint(self) -> None:
        result = self.client.post("/api/v1/capture", json={
            "sessionId": "s3", "turn": 1,
            "server": "box-http", "occurredAt": "2026-12-15T12:00:00+08:00",
            "agent": {"id": "agent-1", "name": "lead", "kind": "primary"},
            "messages": [{"role": "user", "content": "token=abcdefgh123"}]}, headers=self.headers)
        self.assertEqual(result.status_code, 200, result.text)
        payload = result.json()
        self.assertTrue(payload["ok"], payload)
        self.assertEqual(payload["stored"], 1)
        self.assertTrue(payload["path"].startswith("user/"))
        self.assertFalse(os.path.isabs(payload["path"]))
        full_path = os.path.join(self.config["data_dir"], "spaces", self.space_id,
                                 payload["path"])
        self.assertTrue(os.path.exists(full_path))
        self.assertEqual(payload["path"],
                         f"user/{self.admin['id']}/captures/box-http/2026/12/15/lead/s3.jsonl")
        self.assertTrue(os.path.exists(os.path.join(self.config["data_dir"], "spaces",
                                                   self.space_id, payload["metaPath"])))


if __name__ == "__main__":
    unittest.main()
