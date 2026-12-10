"""记忆服务 Tests：存储 / 检索 / 决策记录 / HTTP 路由。

运行：cd server && python3 -m unittest discover -s tests -v
"""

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

import embeddings  # noqa: E402
import memory_store  # noqa: E402
import memory_server  # noqa: E402
import search_store  # noqa: E402


class StoreTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = os.path.join(self.tmp.name, "library")
        os.makedirs(self.dir, exist_ok=True)
        memory_store.ensure_layout(self.dir)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_layout_creates_agents_and_overview(self) -> None:
        self.assertTrue(os.path.exists(os.path.join(self.dir, "MEMORY.md")))
        self.assertTrue(os.path.exists(os.path.join(self.dir, "AGENTS.md")))
        self.assertIn("记忆库", open(os.path.join(self.dir, "MEMORY.md"), encoding="utf-8").read())

    def test_legacy_index_is_archived(self) -> None:
        with open(os.path.join(self.dir, "INDEX.md"), "w", encoding="utf-8") as handle:
            handle.write("# 旧索引\n")
        memory_store.ensure_layout(self.dir)
        self.assertFalse(os.path.exists(os.path.join(self.dir, "INDEX.md")))
        self.assertTrue(os.path.exists(os.path.join(self.dir, ".state", "legacy-INDEX.md")))

    def test_write_read_roundtrip(self) -> None:
        result = memory_store.write_entry(self.dir, {
            "type": "preference", "title": "偏好 中文标题", "content": "喜欢简洁。", "tags": ["沟通"],
        })
        self.assertTrue(result["ok"], result)
        self.assertTrue(os.path.exists(result["path"]))
        entry = memory_store.read_entry(self.dir, result["uri"])
        self.assertEqual(entry["type"], "preference")
        self.assertEqual(entry["title"], "偏好 中文标题")
        self.assertEqual(entry["tags"], ["沟通"])
        self.assertIn("喜欢简洁。", entry["body"])
        self.assertIn(result["uri"], open(os.path.join(self.dir, "MEMORY.md"), encoding="utf-8").read())

    def test_overwrite_guard_and_overwrite(self) -> None:
        first = memory_store.write_entry(self.dir, {"type": "note", "title": "标题", "content": "v1"})
        again = memory_store.write_entry(self.dir, {"type": "note", "title": "标题", "content": "v2"})
        self.assertFalse(again["ok"])
        self.assertIn("overwrite", again["message"])
        forced = memory_store.write_entry(self.dir, {"type": "note", "title": "标题", "content": "v3", "overwrite": True})
        self.assertTrue(forced["ok"])
        self.assertEqual(memory_store.read_entry(self.dir, forced["uri"])["body"].strip().splitlines()[-1], "v3")
        self.assertEqual(first["uri"], forced["uri"])

    def test_unknown_type_rejected(self) -> None:
        result = memory_store.write_entry(self.dir, {"type": "decision", "title": "x", "content": "y"})
        self.assertFalse(result["ok"])

    def test_edit_exact_replace(self) -> None:
        written = memory_store.write_entry(self.dir, {"type": "note", "title": "e", "content": "alpha beta"})
        result = memory_store.edit_entry(self.dir, {"uri": written["uri"], "old": "beta", "new": "gamma"})
        self.assertTrue(result["ok"], result)
        self.assertIn("gamma", memory_store.read_entry(self.dir, written["uri"])["body"])

    def test_edit_missing_old(self) -> None:
        written = memory_store.write_entry(self.dir, {"type": "note", "title": "e", "content": "alpha"})
        result = memory_store.edit_entry(self.dir, {"uri": written["uri"], "old": "nope", "new": "x"})
        self.assertFalse(result["ok"])
        self.assertIn("没有出现", result["message"])

    def test_forget_requires_confirm(self) -> None:
        written = memory_store.write_entry(self.dir, {"type": "note", "title": "f", "content": "x"})
        result = memory_store.forget_entry(self.dir, {"uri": written["uri"], "confirm": True})
        self.assertTrue(result["ok"])
        self.assertFalse(os.path.exists(written["path"]))

    def test_uri_escape_rejected(self) -> None:
        self.assertIsNone(memory_store.resolve_uri(self.dir, "../outside.md"))
        self.assertIsNone(memory_store.resolve_uri(self.dir, "/etc/passwd"))
        self.assertIsNone(memory_store.resolve_uri(self.dir, "memories/x.txt"))

    def test_search_ranks_title_hit(self) -> None:
        memory_store.write_entry(self.dir, {"type": "preference", "title": "偏好：中文回复", "content": "用中文交流", "tags": ["沟通"]})
        memory_store.write_entry(self.dir, {"type": "note", "title": "其它笔记", "content": "无关内容"})
        result = search_store.search(self.dir, {"query": "中文回复"}, {})
        self.assertEqual(result["results"][0]["title"], "偏好：中文回复")
        self.assertEqual(result["mode"], "keyword")
        self.assertTrue(result["note"])

    def test_search_type_filter(self) -> None:
        memory_store.write_entry(self.dir, {"type": "preference", "title": "偏好 A", "content": "x"})
        memory_store.write_entry(self.dir, {"type": "note", "title": "笔记 A", "content": "x"})
        result = search_store.search(self.dir, {"query": "A", "type": "preference"}, {})
        self.assertEqual([row["type"] for row in result["results"]], ["preference"])

    def test_search_hybrid_with_fake_embedding(self) -> None:
        memory_store.write_entry(self.dir, {"type": "note", "title": "向量甲", "content": "alpha"})
        memory_store.write_entry(self.dir, {"type": "note", "title": "向量乙", "content": "beta"})
        calls = []

        def fake_embed(config, texts, timeout=20.0):
            calls.append(list(texts))
            return [[1.0, 0.0] if "alpha" in text else [0.0, 1.0] for text in texts]

        original = embeddings.embed_texts
        embeddings.embed_texts = fake_embed
        try:
            config = {"enabled": True, "baseURL": "http://127.0.0.1:1/v1", "model": "fake"}
            result = search_store.search(self.dir, {"query": "alpha"}, config)
            self.assertEqual(result["mode"], "hybrid", result)
            self.assertEqual(result["results"][0]["title"], "向量甲")
            self.assertIn("vectorScore", result["results"][0])
            self.assertEqual(len(calls), 2)  # 批量补向量 + query
        finally:
            embeddings.embed_texts = original

    def test_decision_record_and_overview(self) -> None:
        result = memory_store.write_decision(self.dir, {
            "id": "2026-12-10-decision-x",
            "question": "要不要合并？",
            "options": ["合并", "不合并"],
            "selected": ["合并"],
            "rationale": "范围小，收益明确。",
            "rejected": [{"label": "不合并", "reason": "重复维护"}],
            "confidence": 0.8,
            "session": "sess-1",
            "timestamp": "2026-12-10T21:00:00+08:00",
        })
        self.assertTrue(result["ok"], result)
        self.assertTrue(os.path.exists(result["path"]))
        overview = open(os.path.join(self.dir, "MEMORY.md"), encoding="utf-8").read()
        self.assertIn("要不要合并？", overview)
        self.assertIn("合并", overview)
        entry = memory_store.read_entry(self.dir, result["uri"])
        self.assertEqual(entry["type"], "decision")
        self.assertEqual(entry["selected"], ["合并"])

    def test_decision_not_forgettable(self) -> None:
        result = memory_store.write_decision(self.dir, {"id": "d-1", "question": "q", "selected": ["x"], "rationale": "r"})
        forget = memory_store.forget_entry(self.dir, {"uri": result["uri"], "confirm": True})
        self.assertFalse(forget["ok"])
        self.assertIn("审计", forget["message"])

    def test_list_counts(self) -> None:
        memory_store.write_entry(self.dir, {"type": "preference", "title": "p", "content": "x"})
        memory_store.write_entry(self.dir, {"type": "note", "title": "n", "content": "x"})
        result = memory_store.list_entries(self.dir, {"limit": 10})
        self.assertEqual(result["counts"].get("preference"), 1)
        self.assertEqual(result["counts"].get("note"), 1)
        self.assertEqual(result["total"], 2)


class LegacyDecisionTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = os.path.join(self.tmp.name, "library")
        os.makedirs(os.path.join(self.dir, "decisions"), exist_ok=True)
        memory_store.ensure_layout(self.dir)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_legacy_single_type_decision_is_listed(self) -> None:
        # v0.1 的决策记录 front-matter 是 type: single（不是 decision）：
        # 扫描要按目录归成 decision，否则旧记录在记忆库里「消失」。
        with open(os.path.join(self.dir, "decisions", "old.md"), "w", encoding="utf-8") as handle:
            handle.write("---\nid: old\ntype: single\nquestion: \"旧问题\"\ncreated: 2026-12-01T10:00:00+08:00\n---\n\n# 旧问题\n")
        entries = memory_store.scan_entries(self.dir)
        self.assertEqual(len(entries), 1)
        self.assertEqual(entries[0]["type"], "decision")


class HttpTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = os.path.join(self.tmp.name, "library")
        os.makedirs(self.dir, exist_ok=True)
        self.server = None

    def tearDown(self) -> None:
        if self.server is not None:
            self.server.shutdown()
            self.server.server_close()
        self.tmp.cleanup()

    def _start(self, token: str = "") -> int:
        config = {"host": "127.0.0.1", "port": 0, "data_dir": self.dir, "token": token, "embedding": {}}
        self.server = memory_server.serve(config)
        port = self.server.server_address[1]
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        return port

    def _call(self, port: int, path: str, payload: dict | None = None, token: str = "", method: str = "POST"):
        data = None if payload is None else json.dumps(payload).encode("utf-8")
        request = urllib.request.Request(f"http://127.0.0.1:{port}{path}", data=data, method=method)
        if payload is not None:
            request.add_header("content-type", "application/json")
        if token:
            request.add_header("authorization", f"Bearer {token}")
        with urllib.request.urlopen(request, timeout=10) as response:
            return response.status, json.loads(response.read().decode("utf-8"))

    def test_health_open_and_write_roundtrip(self) -> None:
        port = self._start()
        status, health = self._call(port, "/health", method="GET")
        self.assertEqual(status, 200)
        self.assertTrue(health["ok"])
        self.assertIn("dataDir", health)
        _, written = self._call(port, "/api/memory/write", {"type": "preference", "title": "中文", "content": "内容", "tags": ["t"]})
        self.assertTrue(written["ok"], written)
        _, read = self._call(port, "/api/memory/read", {"uri": written["uri"]})
        self.assertEqual(read["title"], "中文")
        _, searched = self._call(port, "/api/memory/search", {"query": "内容"})
        self.assertTrue(searched["results"])

    def test_token_required(self) -> None:
        port = self._start(token="secret")
        with self.assertRaises(urllib.error.HTTPError) as ctx:
            self._call(port, "/api/memory/list", {})
        self.assertEqual(ctx.exception.code, 401)
        _, listed = self._call(port, "/api/memory/list", {}, token="secret")
        self.assertTrue(listed["ok"])

    def test_decisions_endpoint(self) -> None:
        port = self._start()
        _, result = self._call(port, "/api/decisions", {
            "id": "d-2", "question": "选哪个", "options": ["甲", "乙"], "selected": ["甲"],
            "rationale": "甲更稳", "confidence": 0.7,
        })
        self.assertTrue(result["ok"], result)
        self.assertTrue(os.path.exists(os.path.join(self.dir, "decisions", "d-2.md")))


if __name__ == "__main__":
    unittest.main()
