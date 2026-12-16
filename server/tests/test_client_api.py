"""client API：key 空间解析、读写权限、self/all 可见范围、共享。"""

from __future__ import annotations

import tempfile

import unittest
from unittest import mock

from server.domain import soul
from server.repositories import registry
from server.tests.support import (bootstrap_client, create_user_with_member, login,


                     make_key)


class ClientApiTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.config, self.client, self.admin, self.space_id = bootstrap_client(self.tmp.name)
        self.client.__enter__()
        self.self_user = create_user_with_member(self.config, "self-user", self.space_id,
                                                 role="writer", memory_access="self")
        self.all_user = create_user_with_member(self.config, "all-user", self.space_id,
                                                role="writer", memory_access="all")
        self.other_self_user = create_user_with_member(
            self.config, "other-self", self.space_id, role="writer", memory_access="self")
        self.self_key = make_key(self.config, self.space_id, self.self_user["user"]["id"],
                                 "write", "self-key")["token"]
        self.all_key = make_key(self.config, self.space_id, self.all_user["user"]["id"],
                                "write", "all-key")["token"]
        self.other_key = make_key(self.config, self.space_id,
                                  self.other_self_user["user"]["id"], "write", "other-key")["token"]
        self.read_key = make_key(self.config, self.space_id, self.self_user["user"]["id"],
                                 "read", "read-key")["token"]

    def tearDown(self) -> None:
        self.client.__exit__(None, None, None)
        self.tmp.cleanup()

    def _headers(self, token: str, space: str | None = None) -> dict[str, str]:
        headers = {"authorization": f"Bearer {token}"}
        if space:
            headers["x-sg-mem-space"] = space
        return headers

    def _write(self, token: str, title: str, **extra) -> dict:
        body = {"type": "note", "title": title, "content": "内容 " + title, **extra}
        response = self.client.post("/api/v1/memory/write", json=body,
                                    headers=self._headers(token))
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    def test_space_retrieval_settings_apply(self) -> None:
        patched = self.client.patch(f"/admin/api/spaces/{self.space_id}",
                                    json={"settings": {"retrieval": {"topK": 2,
                                                                     "minScore": 0}}})
        self.assertEqual(patched.status_code, 200, patched.text)
        for index in range(3):
            self._write(self.self_key, f"共同主题 {index}")
        response = self.client.post("/api/v1/memory/search",
                                    json={"query": "共同主题"},
                                    headers=self._headers(self.self_key))
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(len(response.json()["results"]), 2)

    def test_memory_settings_redact_and_max_bytes(self) -> None:
        patched = self.client.patch(f"/admin/api/spaces/{self.space_id}",
                                    json={"settings": {"memory": {"maxEntryBytes": 1024,
                                                                  "redactSecrets": True}}})
        self.assertEqual(patched.status_code, 200, patched.text)
        written = self._write(self.self_key, "机密", content="我的 key 是 sk-abcdefghijklmnopqrst")
        read = self.client.post("/api/v1/memory/read", json={"uri": written["uri"]},
                                headers=self._headers(self.self_key))
        self.assertIn("[REDACTED:SK]", read.json()["content"])

        response = self.client.post("/api/v1/memory/write",
                                    json={"type": "note", "title": "太大",
                                          "content": "x" * 2000},
                                    headers=self._headers(self.self_key))
        self.assertEqual(response.status_code, 400, response.text)
        self.assertEqual(response.json()["error"], "entry_too_large")

    def test_space_quota_blocks_write(self) -> None:
        patched = self.client.patch(f"/admin/api/spaces/{self.space_id}",
                                    json={"settings": {"quota": {"maxEntries": 1}}})
        self.assertEqual(patched.status_code, 200, patched.text)
        self._write(self.self_key, "第一条")
        response = self.client.post("/api/v1/memory/write",
                                    json={"type": "note", "title": "第二条", "content": "x"},
                                    headers=self._headers(self.self_key))
        self.assertEqual(response.status_code, 409, response.text)
        self.assertEqual(response.json()["error"], "quota_exceeded")

    def test_agent_session_crud(self) -> None:
        headers = self._headers(self.self_key)
        created = self.client.post("/api/v1/agent/sessions", json={"title": "API 会话"},
                                   headers=headers)
        self.assertEqual(created.status_code, 200, created.text)
        session_id = created.json()["session"]["id"]

        listed = self.client.get("/api/v1/agent/sessions", headers=headers).json()
        self.assertEqual([item["id"] for item in listed["sessions"]], [session_id])

        messages = self.client.get(f"/api/v1/agent/sessions/{session_id}/messages",
                                   headers=headers).json()
        self.assertEqual(messages["messages"], [])

        renamed = self.client.patch(f"/api/v1/agent/sessions/{session_id}",
                                    json={"title": "改名"}, headers=headers).json()
        self.assertEqual(renamed["session"]["title"], "改名")

        truncated = self.client.post(f"/api/v1/agent/sessions/{session_id}/truncate",
                                     json={"keep": 0}, headers=headers).json()
        self.assertTrue(truncated["ok"], truncated)

        # 别人（另一个 key）看不到这个会话
        other_list = self.client.get("/api/v1/agent/sessions",
                                     headers=self._headers(self.other_key)).json()
        self.assertEqual(other_list["sessions"], [])

        deleted = self.client.delete(f"/api/v1/agent/sessions/{session_id}", headers=headers)
        self.assertEqual(deleted.status_code, 200, deleted.text)

    def test_single_grant_key_omits_space(self) -> None:
        written = self._write(self.self_key, "唯一空间")
        self.assertTrue(written["ok"], written)
        self.assertEqual(written["spaceId"], self.space_id)
        self.assertTrue(written["uri"].startswith("user/"))

    def test_unauthorized(self) -> None:
        response = self.client.post("/api/v1/memory/list", json={})
        self.assertEqual(response.status_code, 401)
        response = self.client.post("/api/v1/memory/list", json={},
                                    headers={"authorization": "Bearer bad"})
        self.assertEqual(response.status_code, 401)

    def test_multi_grant_requires_space(self) -> None:
        created = registry.create_space(self.config["data_dir"], self.admin["id"], "第二空间")
        key = make_key(self.config, created["id"], self.admin["id"], "write", "multi")
        # make_key 只关联一个空间；直接追加一个 grant 需要走 registry（测试里直接建第二个 key 合并）
        key2 = make_key(self.config, self.space_id, self.admin["id"], "write", "multi-2")
        from server.repositories import db
        with db.write_tx(self.config["data_dir"]) as conn:
            conn.execute("INSERT INTO api_key_grants(key_id, space_id, permission, created_at) "
                         "VALUES(?,?, 'write', '2026-01-01T00:00:00+08:00')",
                         (key2["key"]["id"], created["id"]))
        response = self.client.post("/api/v1/memory/list", json={},
                                    headers=self._headers(key2["token"]))
        self.assertEqual(response.status_code, 400, response.text)
        self.assertEqual(response.json()["error"], "space_required")
        ok = self.client.post("/api/v1/memory/list", json={},
                              headers=self._headers(key2["token"], created["id"]))
        self.assertEqual(ok.status_code, 200, ok.text)
        missing = self.client.post("/api/v1/memory/list", json={},
                                   headers=self._headers(key2["token"], "sp_not_mine"))
        self.assertEqual(missing.status_code, 404)

    def test_read_key_cannot_write(self) -> None:
        response = self.client.post("/api/v1/memory/write",
                                    json={"type": "note", "title": "x", "content": "y"},
                                    headers=self._headers(self.read_key))
        self.assertEqual(response.status_code, 403)
        write = self._write(self.self_key, "可写")
        # 只读 key 仍可读自己可见的条目
        read = self.client.post("/api/v1/memory/read", json={"uri": write["uri"]},
                                headers=self._headers(self.read_key))
        self.assertEqual(read.status_code, 200, read.text)

    def test_self_user_cannot_read_other_self(self) -> None:
        other = self._write(self.other_key, "别人的私有")
        response = self.client.post("/api/v1/memory/read", json={"uri": other["uri"]},
                                    headers=self._headers(self.self_key))
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json()["error"], "entry_not_found")
        listed = self.client.post("/api/v1/memory/list", json={},
                                  headers=self._headers(self.self_key))
        uris = [item["uri"] for item in listed.json()["entries"]]
        self.assertNotIn(other["uri"], uris)

    def test_all_user_can_read_other_self_but_not_write(self) -> None:
        other = self._write(self.other_key, "all 可读")
        read = self.client.post("/api/v1/memory/read", json={"uri": other["uri"]},
                                headers=self._headers(self.all_key))
        self.assertEqual(read.status_code, 200, read.text)
        self.assertTrue(read.json()["readOnly"])
        edit = self.client.post("/api/v1/memory/edit",
                                json={"uri": other["uri"], "old": "内容", "new": "改"},
                                headers=self._headers(self.all_key))
        self.assertEqual(edit.status_code, 403)

    def test_removed_member_self_no_longer_visible(self) -> None:
        other = self._write(self.other_key, "被移除成员")
        read = self.client.post("/api/v1/memory/read", json={"uri": other["uri"]},
                                headers=self._headers(self.all_key))
        self.assertEqual(read.status_code, 200, read.text)
        registry.remove_member(self.config["data_dir"], self.space_id,
                               self.other_self_user["user"]["id"])
        denied = self.client.post("/api/v1/memory/read", json={"uri": other["uri"]},
                                  headers=self._headers(self.all_key))
        self.assertEqual(denied.status_code, 400)
        self.assertEqual(denied.json()["error"], "entry_not_found")

    def test_owner_can_delete_other_self_with_audit(self) -> None:
        other = self._write(self.other_key, "代删目标")
        response = self.client.post("/api/v1/memory/forget",
                                    json={"uri": other["uri"], "confirm": True},
                                    headers=self._headers(self.read_key))
        self.assertEqual(response.status_code, 403)
        # 用 admin 的 session（后台接口）
        response = self.client.post("/admin/api/memory/forget",
                                    json={"uri": other["uri"], "confirm": True,
                                          "reason": "测试代删"},
                                    headers={"x-sg-mem-space": self.space_id})
        self.assertEqual(response.status_code, 200, response.text)
        self.assertTrue(response.json()["ok"], response.json())
        events = registry.list_audit(self.config["data_dir"], space_id=self.space_id)
        self.assertTrue(any(event["action"] == "memory.forget" for event in events))

    def test_share_copies_to_public(self) -> None:
        own = self._write(self.self_key, "可共享经验", type="experience")
        response = self.client.post("/api/v1/memory/share", json={"uri": own["uri"]},
                                    headers=self._headers(self.self_key))
        self.assertEqual(response.status_code, 200, response.text)
        shared = response.json()
        self.assertTrue(shared["ok"], shared)
        self.assertTrue(shared["uri"].startswith("public/"))
        self.assertIsNotNone(registry.get_space(self.config["data_dir"], self.space_id))
        read = self.client.post("/api/v1/memory/read", json={"uri": shared["uri"]},
                                headers=self._headers(self.self_key))
        self.assertEqual(read.json()["layer"], "space")

    def test_spaces_endpoints(self) -> None:
        spaces = self.client.get("/api/v1/spaces", headers=self._headers(self.self_key))
        self.assertTrue(spaces.json()["ok"])
        self.assertEqual(spaces.json()["spaces"][0]["id"], self.space_id)
        current = self.client.get("/api/v1/space", headers=self._headers(self.self_key))
        self.assertEqual(current.json()["space"]["role"], "writer")
        self.assertEqual(current.json()["space"]["memoryAccess"], "self")

    def test_decision_solve_returns_without_recording(self) -> None:
        payload = {"question": "用哪个方案？", "options": ["A", "B"]}
        with mock.patch("server.domain.agent.decide", return_value={"ok": True, "selected": "A"}) as solve:
            response = self.client.post("/api/v1/decision/solve", json=payload,
                                        headers=self._headers(self.self_key))
        self.assertEqual(response.status_code, 200, response.text)
        body = response.json()
        self.assertTrue(body["ok"], body)
        self.assertEqual(body["spaceId"], self.space_id)
        self.assertEqual(body["selected"], "A")
        self.assertTrue(solve.called)
        kwargs = solve.call_args.kwargs
        self.assertFalse(kwargs["record"])
        self.assertNotIn("layer", kwargs)
        self.assertEqual(kwargs["author"], self.self_user["user"]["id"])

    def test_decision_solve_allows_read_key(self) -> None:
        with mock.patch("server.domain.agent.decide", return_value={"ok": True, "selected": "A"}) as solve:
            response = self.client.post("/api/v1/decision/solve",
                                        json={"question": "x", "options": ["A"]},
                                        headers=self._headers(self.read_key))
        self.assertEqual(response.status_code, 200, response.text)
        self.assertTrue(response.json()["ok"])
        self.assertTrue(solve.called)
        self.assertFalse(solve.call_args.kwargs["record"])

    def test_decision_solve_without_agent_is_400(self) -> None:
        response = self.client.post("/api/v1/decision/solve",
                                    json={"question": "x", "options": ["A"]},
                                    headers=self._headers(self.self_key))
        self.assertEqual(response.status_code, 400)
        body = response.json()
        self.assertFalse(body["ok"])
        self.assertIn("message", body)

    def test_recall_without_query_uses_recent_pack(self) -> None:
        self._write(self.self_key, "回复用中文", type="preference")
        self._write(self.self_key, "部署端口 31799")
        response = self.client.post("/api/v1/memory/recall", json={},
                                    headers=self._headers(self.read_key))
        self.assertEqual(response.status_code, 200, response.text)
        body = response.json()
        self.assertTrue(body["ok"], body)
        self.assertEqual(body["mode"], "recent")
        self.assertEqual(body["spaceId"], self.space_id)
        self.assertTrue(body["entries"], body)
        self.assertEqual(body["entries"][0]["type"], "preference")
        self.assertIn("记忆召回", body["text"])
        self.assertIn("回复用中文", body["text"])

    def test_recall_with_query_and_budget(self) -> None:
        for index in range(5):
            self._write(self.self_key, f"沟通偏好 {index}", content="x" * 100)
        response = self.client.post("/api/v1/memory/recall",
                                    json={"query": "沟通", "limit": 5, "maxChars": 200},
                                    headers=self._headers(self.read_key))
        self.assertEqual(response.status_code, 200, response.text)
        body = response.json()
        self.assertTrue(body["ok"], body)
        self.assertIn(body["mode"], ("keyword", "hybrid"))
        self.assertTrue(body["truncated"], body)
        self.assertLessEqual(len(body["entries"]), 2)
        self.assertIn("记忆召回", body["text"])

    def test_recall_scope_project(self) -> None:
        self._write(self.self_key, "项目 A 记忆", project_id="proj-a")
        self._write(self.self_key, "项目 B 记忆", project_id="proj-b")
        self._write(self.self_key, "全局记忆")
        strict = self.client.post("/api/v1/memory/recall",
                                  json={"project_id": "proj-a", "scopeMode": "workspace"},
                                  headers=self._headers(self.read_key))
        self.assertEqual(strict.status_code, 200, strict.text)
        body = strict.json()
        self.assertEqual(body["scope"]["source"], "project_id")
        self.assertFalse(body["fallback"])
        self.assertEqual([entry["title"] for entry in body["entries"]], ["项目 A 记忆"])
        loose = self.client.post("/api/v1/memory/recall",
                                 json={"project_id": "proj-a"},
                                 headers=self._headers(self.read_key))
        loose_body = loose.json()
        self.assertTrue(loose_body["fallback"], loose_body)
        self.assertEqual({entry["title"] for entry in loose_body["entries"]},
                         {"项目 A 记忆", "全局记忆"})

    def test_recall_scope_mode_three_levels(self) -> None:
        """三档找回组织策略：只本工作区 / 本工作区+少量本机与用户级 / 三层取满。"""
        self._write(self.self_key, "项目 A 记忆", project_id="proj-a", server="box-a")
        self._write(self.self_key, "项目 B 记忆", project_id="proj-b", server="box-a")
        self._write(self.self_key, "本机记忆", server="box-a")
        self._write(self.self_key, "别机记忆", server="other-box")
        self._write(self.self_key, "用户级记忆")
        headers = self._headers(self.read_key)
        scope = {"project_id": "proj-a", "server": "box-a", "limit": 8}

        only = self.client.post("/api/v1/memory/recall",
                                json={**scope, "scopeMode": "workspace"},
                                headers=headers).json()
        self.assertFalse(only["fallback"], only)
        self.assertEqual(only["scopeMode"], "workspace")
        self.assertEqual([row["title"] for row in only["entries"]], ["项目 A 记忆"])

        mixed = self.client.post("/api/v1/memory/recall",
                                 json={**scope, "scopeMode": "mixed"},
                                 headers=headers).json()
        self.assertTrue(mixed["fallback"], mixed)
        titles = [row["title"] for row in mixed["entries"]]
        self.assertEqual(titles[0], "项目 A 记忆")  # 本工作区永远排第一
        self.assertIn("本机记忆", titles)  # 少量本机兜底
        self.assertIn("用户级记忆", titles)  # 少量用户级兜底
        self.assertNotIn("项目 B 记忆", titles)  # 别的工作区永不混入
        self.assertNotIn("别机记忆", titles)  # 别的机器也不混入

        full = self.client.post("/api/v1/memory/recall",
                                json={**scope, "scopeMode": "full"},
                                headers=headers).json()
        self.assertFalse(full["fallback"], full)
        full_titles = [row["title"] for row in full["entries"]]
        self.assertEqual(full_titles[0], "项目 A 记忆")
        self.assertIn("本机记忆", full_titles)
        self.assertIn("用户级记忆", full_titles)

        # 没有任何作用域 + workspace 档：返回空并说明原因，不偷偷给别的层。
        naked = self.client.post("/api/v1/memory/recall",
                                 json={"scopeMode": "workspace"},
                                 headers=headers).json()
        self.assertEqual(naked["entries"], [])
        self.assertIn("没有可用作用域", naked["note"])

        bad = self.client.post("/api/v1/memory/recall",
                               json={"scopeMode": "nope"},
                               headers=headers)
        self.assertEqual(bad.status_code, 400)
        self.assertFalse(bad.json()["ok"])

    def test_scope_endpoint_derives_from_hint(self) -> None:
        """`/api/v1/scope` 回显解析结果：显式优先，留空按 project_hint 推导。"""
        explicit = self.client.post("/api/v1/scope",
                                    json={"project_id": "proj-a",
                                          "project_hint": {"git_remote": "git@github.com:sg-mem/x.git"}},
                                    headers=self._headers(self.read_key))
        self.assertEqual(explicit.status_code, 200, explicit.text)
        body = explicit.json()
        self.assertEqual(body["scope"]["projectId"], "proj-a")
        self.assertEqual(body["scope"]["projectVia"], "project_id")

        derived = self.client.post("/api/v1/scope",
                                   json={"project_hint": {"git_remote": "git@github.com:sg-mem/x.git"},
                                         "pwd": "/data/ai/sg-mem/x", "server": "box-a"},
                                   headers=self._headers(self.read_key))
        info = derived.json()
        self.assertEqual(info["scope"]["projectId"], "github.com-sg-mem-x")
        self.assertEqual(info["scope"]["projectVia"], "hint:git_remote")
        self.assertEqual(info["scope"]["source"], "project_id")
        self.assertEqual(info["scope"]["pwd"], "/data/ai/sg-mem/x")
        self.assertEqual(info["scope"]["server"], "box-a")

        # 未鉴权不能读（客户端只用自己的 API key）
        self.assertEqual(self.client.post("/api/v1/scope", json={}).status_code, 401)

    def test_recall_scope_pwd_and_server(self) -> None:
        self._write(self.self_key, "Windows 项目", project_id="proj-win",
                    pwd="D:\\Work\\Repo", server="win-box")
        self._write(self.self_key, "Linux 项目", project_id="proj-linux",
                    pwd="/data/repo", server="linux-box")
        by_pwd = self.client.post("/api/v1/memory/recall",
                                  json={"pwd": "D:/Work/Repo/"},
                                  headers=self._headers(self.read_key)).json()
        self.assertEqual(by_pwd["scope"]["source"], "pwd")
        self.assertEqual(by_pwd["scope"]["pwd"], "d:/work/repo")
        self.assertEqual([entry["title"] for entry in by_pwd["entries"]], ["Windows 项目"])
        by_server = self.client.post("/api/v1/memory/recall",
                                     json={"server": "linux-box"},
                                     headers=self._headers(self.read_key)).json()
        self.assertEqual(by_server["scope"]["source"], "server")
        self.assertEqual([entry["title"] for entry in by_server["entries"]], ["Linux 项目"])

    def test_soul_write_merges_via_server_agent(self) -> None:
        def fake_merge(space_dir, layer, user_id, content, config, **kwargs):
            return soul.write_soul(space_dir, layer, user_id, content)

        empty = self.client.post("/api/v1/memory/soul", json={},
                                 headers=self._headers(self.self_key)).json()
        self.assertTrue(empty["ok"], empty)
        self.assertFalse(empty["soul"]["exists"])

        with mock.patch("server.domain.agent.merge_soul", side_effect=fake_merge) as merge:
            written = self.client.post("/api/v1/memory/soul/write",
                                       json={"content": "# 人物画像\n\n语气直接，先给结论。"},
                                       headers=self._headers(self.self_key))
        self.assertEqual(written.status_code, 200, written.text)
        self.assertTrue(written.json()["exists"])
        self.assertTrue(merge.called)
        self.assertEqual(merge.call_args.args[3], "# 人物画像\n\n语气直接，先给结论。")

        read = self.client.post("/api/v1/memory/soul", json={},
                                headers=self._headers(self.read_key)).json()
        self.assertTrue(read["soul"]["exists"])
        self.assertIn("语气直接", read["soul"]["content"])

        recalled = self.client.post("/api/v1/memory/recall", json={},
                                    headers=self._headers(self.read_key)).json()
        self.assertTrue(recalled["soul"]["exists"])
        self.assertIn("人物画像", recalled["soul"]["content"])

        skipped = self.client.post("/api/v1/memory/recall", json={"includeSoul": False},
                                   headers=self._headers(self.read_key)).json()
        self.assertIsNone(skipped["soul"])

    def test_soul_write_requires_write(self) -> None:
        response = self.client.post("/api/v1/memory/soul/write",
                                    json={"content": "x"},
                                    headers=self._headers(self.read_key))
        self.assertEqual(response.status_code, 403)

    def test_soul_write_agent_unavailable_is_400(self) -> None:
        response = self.client.post("/api/v1/memory/soul/write",
                                    json={"content": "语气直接"},
                                    headers=self._headers(self.self_key))
        self.assertEqual(response.status_code, 400, response.text)
        self.assertIn("未启用", response.json()["message"])

    def test_soul_space_layer_is_shared(self) -> None:
        def fake_merge(space_dir, layer, user_id, content, config, **kwargs):
            return soul.write_soul(space_dir, layer, user_id, content)

        with mock.patch("server.domain.agent.merge_soul", side_effect=fake_merge):
            response = self.client.post("/api/v1/memory/soul/write",
                                        json={"content": "团队画像：先对齐目标。", "layer": "space"},
                                        headers=self._headers(self.self_key))
        self.assertEqual(response.status_code, 200, response.text)
        read = self.client.post("/api/v1/memory/soul", json={"layer": "space"},
                                headers=self._headers(self.other_key)).json()
        self.assertTrue(read["soul"]["exists"], read)
        self.assertIn("团队画像", read["soul"]["content"])
        recalled = self.client.post("/api/v1/memory/recall",
                                    json={"soulLayer": "space"},
                                    headers=self._headers(self.other_key)).json()
        self.assertEqual(recalled["soul"]["layer"], "space")
        self.assertIn("团队画像", recalled["soul"]["content"])

    def test_soul_too_long(self) -> None:
        for content in ("x" * 20_001, "  "):
            response = self.client.post("/api/v1/memory/soul/write",
                                        json={"content": content},
                                        headers=self._headers(self.self_key))
            self.assertEqual(response.status_code, 400, (len(content), response.text))
            self.assertFalse(response.json()["ok"])

    def test_recall_empty_space(self) -> None:
        response = self.client.post("/api/v1/memory/recall", json={},
                                    headers=self._headers(self.read_key))
        self.assertEqual(response.status_code, 200, response.text)
        body = response.json()
        self.assertTrue(body["ok"], body)
        self.assertEqual(body["entries"], [])
        self.assertEqual(body["text"], "")
        self.assertIn("可召回", body["note"])

    def test_internal_endpoints_not_exposed(self) -> None:
        for path, payload in (("/api/v1/decisions", {"question": "x"}),
                              ("/api/v1/decision/answer", {"question": "x"}),
                              ("/api/v1/distill", {"text": "x"})):
            response = self.client.post(path, json=payload,
                                        headers=self._headers(self.self_key))
            self.assertEqual(response.status_code, 404, (path, response.text))
            self.assertEqual(response.json().get("error"), "not_found")

    def test_admin_session_cannot_call_client_api(self) -> None:
        login(self.client)
        response = self.client.post("/api/v1/memory/list", json={})
        self.assertEqual(response.status_code, 401)


if __name__ == "__main__":
    unittest.main()
