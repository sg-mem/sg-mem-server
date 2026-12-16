"""共享复制与空间蒸馏：草稿、规则校验、审批、自动发布。"""

from __future__ import annotations

import os
import tempfile

import unittest

from server.domain import distill
from server.repositories import memory_store
from server.tests.support import bootstrap_client, create_user_with_member, make_key


class DistillUnitTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.space = os.path.join(self.tmp.name, "space")
        memory_store.ensure_space_layout(self.space)
        memory_store.ensure_member_layout(self.space, "u1")
        memory_store.ensure_member_layout(self.space, "u2")
        memory_store.write_entry(self.space, {"type": "preference", "id": "p1",
                                              "title": "端口约定", "content": "统一 31799"},
                                 layer="self", author="u1", author_name="用户一")
        memory_store.write_entry(self.space, {"type": "experience", "id": "e1",
                                              "title": "排查经验", "content": "先看日志"},
                                 layer="self", author="u2", author_name="用户二")
        self.llm = {"enabled": True, "baseURL": "http://x", "model": "stub"}
        self._chat = distill.llm.chat
        self._ready = distill.llm.llm_ready
        distill.llm.llm_ready = lambda config: (True, "")

    def tearDown(self) -> None:
        distill.llm.chat = self._chat
        distill.llm.llm_ready = self._ready
        self.tmp.cleanup()

    def _run(self, output: str, max_entries: int = 6,
             user_ids: list[str] | None = None) -> dict:
        distill.llm.chat = lambda config, messages, timeout=60.0: output
        return distill.distill_space(self.space, self.llm, actor="u1",
                                     actor_name="用户一", max_entries=max_entries,
                                     user_ids=user_ids or ["u1", "u2"])

    def test_valid_experience_draft_is_pending_and_hidden(self) -> None:
        output = ('[{"kind":"experience","title":"端口统一","content":'
                  '"## Situation\\n需要部署服务时\\n## Approach\\n- 使用 31799\\n'
                  '## Reflect\\n- 不要改端口\\n","tags":["部署"],'
                  '"sources":["user/u1/memories/preferences/p1.md"],"confidence":0.8}]')
        result = self._run(output)
        self.assertTrue(result["ok"], result)
        self.assertEqual(len(result["drafts"]), 1)
        uri = result["drafts"][0]["uri"]
        entry = memory_store.read_entry(self.space, uri)
        self.assertEqual(entry["reviewStatus"], "pending")
        self.assertTrue(entry["derived"])
        self.assertEqual(entry["sources"], ["user/u1/memories/preferences/p1.md"])
        # 默认检索/列表看不到未发布产物
        self.assertFalse(any(item["uri"] == uri for item in memory_store.public_entries(self.space)))
        self.assertIn(uri, [item["uri"] for item in memory_store.list_unpublished(self.space)])

    def test_distill_input_only_uses_visible_user_ids(self) -> None:
        output = ('[{"kind":"experience","title":"别人的经验","content":'
                  '"## Situation\\ns\\n## Approach\\na\\n## Reflect\\nr\\n",'
                  '"sources":["user/u2/memories/experiences/e1.md"]}]')
        result = self._run(output, user_ids=["u1"])
        self.assertEqual(result["drafts"], [])
        self.assertIn("不在输入范围", result["dropped"][0]["reason"])

    def test_missing_required_section_rejected(self) -> None:
        output = ('[{"kind":"experience","title":"不完整","content":"## Situation\\n只有一段",'
                  '"sources":["user/u1/memories/preferences/p1.md"]}]')
        result = self._run(output)
        self.assertEqual(result["drafts"], [])
        self.assertIn("缺少规则要求的章节", result["dropped"][0]["reason"])

    def test_missing_or_unknown_sources_rejected(self) -> None:
        base = ('{"kind":"experience","title":"x","content":"## Situation\\ns\\n'
                '## Approach\\na\\n## Reflect\\nr\\n",%s}')
        result = self._run("[" + base % '"tags":[]' + "]")
        self.assertIn("缺少 sources", result["dropped"][0]["reason"])
        result = self._run("[" + base % '"sources":["user/nope/memories/preferences/x.md"]' + "]")
        self.assertIn("不在输入范围", result["dropped"][0]["reason"])

    def test_approve_and_reject(self) -> None:
        output = ('[{"kind":"wiki","title":"部署文档","content":"## 目的\\n说明\\n'
                  '## 范围与前提\\n服务端\\n## 正文\\n正文\\n## 来源\\n记忆\\n'
                  '## 变更记录\\n- 2026-12-12 新建\\n",'
                  '"sources":["user/u2/memories/experiences/e1.md"]}]')
        result = self._run(output)
        uri = result["drafts"][0]["uri"]
        published = memory_store.set_review_status(self.space, uri, "published", actor="u1")
        self.assertEqual(published["reviewStatus"], "published")
        self.assertTrue(any(item["uri"] == uri for item in memory_store.public_entries(self.space)))

        second = self._run(output)["drafts"][0]["uri"]
        rejected = memory_store.set_review_status(self.space, second, "rejected",
                                                  actor="u1", reason="依据不足")
        self.assertEqual(rejected["reviewStatus"], "rejected")
        with self.assertRaises(ValueError):
            memory_store.set_review_status(self.space, second, "published", actor="u1")

    def test_auto_publish_due(self) -> None:
        output = ('[{"kind":"experience","title":"自动发布","content":"## Situation\\ns\\n'
                  '## Approach\\na\\n## Reflect\\nr\\n",'
                  '"sources":["user/u1/memories/preferences/p1.md"]}]')
        uri = self._run(output)["drafts"][0]["uri"]
        path = memory_store.parse_uri(self.space, uri)["path"]
        with open(path, "r", encoding="utf-8") as handle:
            raw = handle.read()
        meta, body = memory_store.parse_frontmatter(raw)
        meta["distilledAt"] = "2020-01-01T00:00:00+08:00"
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(memory_store.render_frontmatter(meta, body))
        published = memory_store.auto_publish_due(self.space, 24)
        self.assertEqual(published, [uri])


class DistillApiTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.config, self.client, self.admin, self.space_id = bootstrap_client(self.tmp.name)
        self.client.__enter__()
        member = create_user_with_member(self.config, "all-member", self.space_id,
                                         role="writer", memory_access="all")
        self.all_token = make_key(self.config, self.space_id,
                                  member["user"]["id"], "write")["token"]
        self.pending_output = ('[{"kind":"experience","title":"草稿","content":'
                               '"## Situation\\ns\\n## Approach\\na\\n## Reflect\\nr\\n",'
                               '"sources":["user/%s/memories/preferences/x.md"]}]'
                               % self.admin["id"])
        # 源条目由 admin 写入
        memory_store.write_entry(
            os.path.join(self.config["data_dir"], "spaces", self.space_id),
            {"type": "preference", "id": "x", "title": "源", "content": "内容"},
            layer="self", author=self.admin["id"])

    def tearDown(self) -> None:
        self.client.__exit__(None, None, None)
        self.tmp.cleanup()

    def test_manual_distill_and_approval_flow(self) -> None:
        original = distill.llm.chat
        distill.llm.chat = lambda config, messages, timeout=60.0: self.pending_output
        distill.llm.llm_ready = lambda config: (True, "")
        try:
            ran = self.client.post(f"/admin/api/spaces/{self.space_id}/distill", json={})
            self.assertTrue(ran.json()["ok"], ran.text)
            drafts = self.client.get(f"/admin/api/spaces/{self.space_id}/distill/drafts").json()
            self.assertEqual(len(drafts["drafts"]), 1)
            uri = drafts["drafts"][0]["uri"]
            approved = self.client.post(
                f"/admin/api/spaces/{self.space_id}/distill/drafts/approve",
                json={"uri": uri})
            self.assertTrue(approved.json()["ok"], approved.text)
            after = self.client.post("/admin/api/memory/search",
                                     json={"query": "草稿"},
                                     headers={"x-sg-mem-space": self.space_id}).json()
            self.assertTrue(any(row["uri"] == uri for row in after["results"]), after)
        finally:
            distill.llm.chat = original
            distill.llm.llm_ready = lambda config: (False, "测试结束")

    def test_all_member_can_trigger_but_not_approve(self) -> None:
        original = distill.llm.chat
        distill.llm.chat = lambda config, messages, timeout=60.0: self.pending_output
        distill.llm.llm_ready = lambda config: (True, "")
        try:
            self.client.post("/admin/api/auth/logout")
            login = self.client.post("/admin/api/auth/login",
                                     json={"name": "all-member", "password": "user-pass-123"})
            self.assertEqual(login.status_code, 200, login.text)
            ran = self.client.post(f"/admin/api/spaces/{self.space_id}/distill", json={})
            self.assertEqual(ran.status_code, 200, ran.text)
            self.assertTrue(ran.json()["ok"], ran.text)
            uri = ran.json()["drafts"][0]["uri"]
            approve = self.client.post(
                f"/admin/api/spaces/{self.space_id}/distill/drafts/approve",
                json={"uri": uri})
            self.assertEqual(approve.status_code, 403, approve.text)
        finally:
            distill.llm.chat = original
            distill.llm.llm_ready = lambda config: (False, "测试结束")


if __name__ == "__main__":
    unittest.main()
