"""记忆存储（空间两层）：写入/读取/列表/检索/决策/共享/规则。"""

from __future__ import annotations

import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import embeddings  # noqa: E402
import memory_store  # noqa: E402
import search_store  # noqa: E402


class SpaceStoreTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = os.path.join(self.tmp.name, "space")
        memory_store.ensure_space_layout(self.root)
        memory_store.ensure_member_layout(self.root, "u1")
        self.self_lib = {"prefix": "user/u1", "base": memory_store.member_dir(self.root, "u1"),
                         "layer": "self", "author": "u1", "authorName": "用户一"}
        self.public_lib = {"prefix": "public", "base": memory_store.public_dir(self.root),
                           "layer": "space", "author": None}
        self.libraries = [self.self_lib, self.public_lib]

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_space_layout_and_member(self) -> None:
        for name in ("README.md", "AGENTS.md", "RESOURCE_POLICY.md",
                     "rules/experience.md", "rules/wiki.md", "rules/distill.md",
                     "public/MEMORY.md"):
            self.assertTrue(os.path.exists(os.path.join(self.root, *name.split("/"))), name)
        self.assertTrue(os.path.exists(os.path.join(self.self_lib["base"], "MEMORY.md")))

    def test_write_self_and_public(self) -> None:
        written = memory_store.write_entry(self.root, {
            "type": "preference", "title": "中文回复", "content": "用中文交流", "tags": ["沟通"],
        }, layer="self", author="u1", author_name="用户一")
        self.assertTrue(written["ok"], written)
        self.assertEqual(written["uri"].split("/")[0], "user")
        entry = memory_store.read_entry(self.root, written["uri"])
        self.assertEqual(entry["layer"], "self")
        self.assertEqual(entry["author"], "u1")
        self.assertIn("中文回复", open(os.path.join(self.self_lib["base"], "MEMORY.md"),
                                    encoding="utf-8").read())

        public = memory_store.write_entry(self.root, {
            "type": "experience", "title": "端口约定", "content": "统一 31799",
        }, layer="space", author="u1", author_name="用户一")
        self.assertTrue(public["uri"].startswith("public/"))
        self.assertEqual(memory_store.read_entry(self.root, public["uri"])["layer"], "space")

    def test_note_goes_to_notes(self) -> None:
        written = memory_store.write_entry(self.root, {
            "type": "note", "title": "笔记", "content": "x",
        }, layer="self", author="u1")
        self.assertIn("/resources/notes/", written["uri"])

    def test_overwrite_guard(self) -> None:
        first = memory_store.write_entry(self.root, {"type": "note", "id": "n1",
                                                     "title": "标题", "content": "v1"},
                                         layer="self", author="u1")
        again = memory_store.write_entry(self.root, {"type": "note", "id": "n1",
                                                     "title": "标题", "content": "v2"},
                                         layer="self", author="u1")
        self.assertFalse(again["ok"])
        forced = memory_store.write_entry(self.root, {"type": "note", "id": "n1",
                                                      "title": "标题", "content": "v3",
                                                      "overwrite": True},
                                          layer="self", author="u1")
        self.assertTrue(forced["ok"])
        self.assertEqual(first["uri"], forced["uri"])

    def test_invalid_uri_rejected(self) -> None:
        for uri in ("../outside.md", "/etc/passwd", "user/u1/../x.md",
                    "user/u1/memories/x.txt", "other/x.md"):
            self.assertIsNone(memory_store.parse_uri(self.root, uri), uri)

    def test_edit_and_forget(self) -> None:
        written = memory_store.write_entry(self.root, {"type": "note", "id": "e1",
                                                       "title": "e", "content": "alpha beta"},
                                           layer="self", author="u1")
        result = memory_store.edit_entry(self.root, {"uri": written["uri"],
                                                     "old": "beta", "new": "gamma"})
        self.assertTrue(result["ok"], result)
        self.assertIn("gamma", memory_store.read_entry(self.root, written["uri"])["body"])
        missing = memory_store.edit_entry(self.root, {"uri": written["uri"],
                                                      "old": "nope", "new": "x"})
        self.assertFalse(missing["ok"])
        forget = memory_store.forget_entry(self.root, {"uri": written["uri"], "confirm": True})
        self.assertTrue(forget["ok"])
        self.assertIsNone(memory_store.read_entry(self.root, written["uri"]))

    def test_decision_record(self) -> None:
        result = memory_store.write_decision(self.root, {
            "id": "2026-12-10-decision-x", "question": "要不要合并？",
            "options": ["合并", "不合并"], "selected": ["合并"],
            "rationale": "范围小", "confidence": 0.8,
        }, layer="self", author="u1", author_name="用户一")
        self.assertTrue(result["ok"], result)
        entry = memory_store.read_entry(self.root, result["uri"])
        self.assertEqual(entry["type"], "decision")
        self.assertEqual(entry["selected"], ["合并"])
        self.assertIn("要不要合并", open(os.path.join(self.self_lib["base"], "MEMORY.md"),
                                       encoding="utf-8").read())
        self.assertFalse(memory_store.forget_entry(self.root, {"uri": result["uri"],
                                                               "confirm": True})["ok"])

    def test_scan_only_visible_libraries(self) -> None:
        memory_store.write_entry(self.root, {"type": "note", "id": "a", "title": "自己的",
                                             "content": "x"}, layer="self", author="u1")
        memory_store.ensure_member_layout(self.root, "u2")
        memory_store.write_entry(self.root, {"type": "note", "id": "b", "title": "别人的",
                                             "content": "y"}, layer="self", author="u2")
        memory_store.write_entry(self.root, {"type": "note", "id": "c", "title": "公共",
                                             "content": "z"}, layer="space", author="u1")
        entries = memory_store.scan_entries(self.root, self.libraries)
        uris = {entry["uri"] for entry in entries}
        self.assertEqual(len(entries), 2, uris)
        self.assertTrue(any(uri.startswith("user/u1/") for uri in uris))
        self.assertTrue(any(uri.startswith("public/") for uri in uris))

    def test_list_filters_and_counts(self) -> None:
        memory_store.write_entry(self.root, {"type": "preference", "title": "p", "content": "x"},
                                 layer="self", author="u1")
        memory_store.write_entry(self.root, {"type": "note", "title": "n", "content": "x"},
                                 layer="space", author="u1")
        result = memory_store.list_entries(self.root, {"limit": 10}, self.libraries)
        self.assertEqual(result["total"], 2)
        self.assertEqual(result["counts"].get("preference"), 1)
        self.assertEqual(result["counts"].get("note"), 1)
        layer_filtered = memory_store.list_entries(self.root, {"layer": "space", "limit": 10},
                                                   self.libraries)
        self.assertEqual(layer_filtered["total"], 1)

    def test_share_copies_not_moves(self) -> None:
        written = memory_store.write_entry(self.root, {"type": "experience", "id": "s1",
                                                       "title": "经验", "content": "做法"},
                                           layer="self", author="u1", author_name="用户一")
        shared = memory_store.share_entry(self.root, written["uri"], shared_by="u1")
        self.assertTrue(shared["ok"], shared)
        self.assertTrue(shared["uri"].startswith("public/"))
        self.assertIsNotNone(memory_store.read_entry(self.root, written["uri"]))
        copy = memory_store.read_entry(self.root, shared["uri"])
        self.assertEqual(copy["copiedFrom"], written["uri"])
        self.assertEqual(copy["author"], "u1")
        self.assertEqual(copy["layer"], "space")

    def test_rules_read_write_and_hash(self) -> None:
        rules = memory_store.list_rules(self.root)
        names = {rule["name"] for rule in rules}
        self.assertTrue({"experience", "wiki", "distill"} <= names)
        before = memory_store.read_rule(self.root, "experience")
        updated = memory_store.write_rule(self.root, "experience",
                                          before["content"] + "\n## 附加\n- 一条\n")
        self.assertNotEqual(updated["sha256"], before["sha256"])
        with self.assertRaises(ValueError):
            memory_store.write_rule(self.root, "README", "x")

    def test_search_ranks_and_filters(self) -> None:
        memory_store.write_entry(self.root, {"type": "preference", "title": "偏好：中文回复",
                                             "content": "用中文交流", "tags": ["沟通"]},
                                 layer="self", author="u1")
        memory_store.write_entry(self.root, {"type": "note", "title": "其它笔记",
                                             "content": "无关内容"},
                                 layer="space", author="u1")
        result = search_store.search(self.root, {"query": "中文回复"}, {}, self.libraries)
        self.assertEqual(result["results"][0]["title"], "偏好：中文回复")
        self.assertEqual(result["mode"], "keyword")
        filtered = search_store.search(self.root, {"query": "内容", "type": "note"},
                                       {}, self.libraries)
        self.assertEqual([row["type"] for row in filtered["results"]], ["note"])

    def test_search_hybrid_with_fake_embedding(self) -> None:
        memory_store.write_entry(self.root, {"type": "note", "title": "向量甲", "content": "alpha"},
                                 layer="self", author="u1")
        memory_store.write_entry(self.root, {"type": "note", "title": "向量乙", "content": "beta"},
                                 layer="space", author="u1")
        calls = []

        def fake_embed(config, texts, timeout=20.0):
            calls.append(list(texts))
            return [[1.0, 0.0] if "alpha" in text else [0.0, 1.0] for text in texts]

        original = embeddings.embed_texts
        embeddings.embed_texts = fake_embed
        try:
            config = {"enabled": True, "provider": "remote",
                      "baseURL": "http://127.0.0.1:1/v1", "model": "fake"}
            result = search_store.search(self.root, {"query": "alpha"}, config, self.libraries,
                                         vectors_path=os.path.join(self.tmp.name, "vectors.json"))
            self.assertEqual(result["mode"], "hybrid", result)
            self.assertEqual(result["results"][0]["title"], "向量甲")
            self.assertIn("vectorScore", result["results"][0])
        finally:
            embeddings.embed_texts = original


if __name__ == "__main__":
    unittest.main()
