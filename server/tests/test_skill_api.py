"""技能客户端与管理端 API：published 可见性、两层、审核、合并/拆分。"""

from __future__ import annotations

import os
import unittest

from server.repositories import memory_store, registry, skill_store, storage
from server.tests.support import (
    bootstrap_client,
    create_user_with_member,
    login,
    make_key,
)


CONTENT = ("## 何时使用\n需要发布时\n\n## 步骤\n1. 跑测试\n2. 重启服务\n\n"
           "## 注意事项\n先备份\n")


class SkillApiTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp_name = __import__("tempfile").TemporaryDirectory()
        self.config, self.client, self.admin, self.space_id = bootstrap_client(self.tmp_name.name)
        self.client.__enter__()
        self.admin_headers = {"authorization": f"Bearer {login(self.client)['token']}"}
        self.space = registry.get_space(self.config["data_dir"], self.space_id)
        self.space_dir = storage.ensure_space_dir(self.space, self.config["data_dir"],
                                                  registry.all_spaces(self.config["data_dir"]))
        self.key = make_key(self.config, self.space_id, self.admin["id"], "write")["token"]
        self.client_headers = {"authorization": f"Bearer {self.key}",
                               "x-sg-mem-space": self.space_id}
        self.uris = []
        for index, session in ((1, "s1"), (2, "s2")):
            result = memory_store.write_entry(
                self.space_dir, {"type": "experience", "title": f"经验{index}",
                                 "content": "发布前跑测试", "source": f"capture:{session}"},
                layer="space", author=self.admin["id"])
            self.uris.append(result["uri"])

    def tearDown(self) -> None:
        self.client.__exit__(None, None, None)
        self.tmp_name.cleanup()

    def _evidence(self) -> list[dict]:
        return [{"uri": uri, "sessionId": f"s{index + 1}", "summary": "发布经验"}
                for index, uri in enumerate(self.uris)]

    def _published(self, name: str = "release-check") -> None:
        result = skill_store.create_draft(
            self.space_dir, "space", None, name=name, title="发布前检查",
            description="发布时使用", tags=["release"], content=CONTENT,
            evidence=self._evidence(), confidence=0.8, rules_version="", model="",
            prompt_version="")
        version = result["version"]
        skill_store.submit_version(self.space_dir, "space", None, name=name, version=version)
        skill_store.publish_version(self.space_dir, "space", None, name=name, version=version,
                                    reviewed_by=self.admin["id"])

    # --- client ---------------------------------------------------------
    def test_client_search_read_list_only_published(self) -> None:
        skill_store.create_draft(self.space_dir, "space", None, name="draft-only",
                                 title="仅草稿", description="x", tags=[], content=CONTENT,
                                 evidence=self._evidence(), confidence=0.8, rules_version="",
                                 model="", prompt_version="")
        self._published()
        listed = self.client.post("/api/v1/skills/list", headers=self.client_headers,
                                  json={}).json()
        self.assertEqual([row["name"] for row in listed["skills"]], ["release-check"])
        read = self.client.post("/api/v1/skills/read", headers=self.client_headers,
                                json={"name": "release-check"}).json()
        self.assertEqual(read["skill"]["version"], 1)
        self.assertTrue(read["skill"]["content"].startswith("## 何时使用"))
        hidden = self.client.post("/api/v1/skills/read", headers=self.client_headers,
                                  json={"name": "draft-only"})
        self.assertEqual(hidden.status_code, 404)
        self.assertEqual(hidden.json()["error"], "skill_not_found")
        found = self.client.post("/api/v1/skills/search", headers=self.client_headers,
                                 json={"query": "发布"}).json()
        self.assertEqual(found["results"][0]["name"], "release-check")

    def test_client_self_skill_only_owner(self) -> None:
        member = create_user_with_member(self.config, "self-user", self.space_id,
                                         role="writer", memory_access="self")
        uid = member["user"]["id"]
        skill_store.create_draft(
            self.space_dir, "self", uid, name="mine", title="我的", description="个人使用",
            tags=[], content=CONTENT,
            evidence=[{"uri": f"user/{uid}/memories/experiences/x.md"}], confidence=0.8,
            rules_version="", model="", prompt_version="")
        skill_store.submit_version(self.space_dir, "self", uid, name="mine", version=1)
        skill_store.publish_version(self.space_dir, "self", uid, name="mine", version=1,
                                    reviewed_by=uid)
        member_key = make_key(self.config, self.space_id, uid, "write")["token"]
        member_headers = {"authorization": f"Bearer {member_key}",
                          "x-sg-mem-space": self.space_id}
        own = self.client.post("/api/v1/skills/list", headers=member_headers,
                               json={"layer": "self"}).json()
        self.assertEqual([row["name"] for row in own["skills"]], ["mine"])
        other = self.client.post("/api/v1/skills/list", headers=self.client_headers,
                                 json={"layer": "self"}).json()
        self.assertEqual(other["skills"], [])
        self.assertEqual(self.client.post("/api/v1/skills/read", headers=self.client_headers,
                                          json={"name": "mine"}).status_code, 404)

    def test_recall_include_skills(self) -> None:
        self._published()
        off = self.client.post("/api/v1/memory/recall", headers=self.client_headers,
                               json={"query": "发布"}).json()
        self.assertNotIn("skills", off)
        on = self.client.post("/api/v1/memory/recall", headers=self.client_headers,
                              json={"query": "发布", "includeSkills": True}).json()
        self.assertEqual(len(on["skills"]), 1)
        self.assertIn("release-check", on["skillText"])

    # --- admin ----------------------------------------------------------
    def test_admin_review_flow_and_permissions(self) -> None:
        result = skill_store.create_draft(
            self.space_dir, "space", None, name="review", title="审核", description="审核用",
            tags=[], content=CONTENT, evidence=self._evidence(), confidence=0.8,
            rules_version="", model="", prompt_version="")
        version = result["version"]
        detail = self.client.get(f"/admin/api/spaces/{self.space_id}/skills/space/review",
                                 headers=self.admin_headers).json()
        self.assertEqual(detail["skill"]["status"], "draft")
        submit = self.client.post(
            f"/admin/api/spaces/{self.space_id}/skills/space/review/versions/{version}/submit",
            headers=self.admin_headers, json={}).json()
        self.assertTrue(submit["ok"], submit)
        publish = self.client.post(
            f"/admin/api/spaces/{self.space_id}/skills/space/review/versions/{version}/publish",
            headers=self.admin_headers, json={}).json()
        self.assertTrue(publish["ok"], publish)

        member = create_user_with_member(self.config, "writer-1", self.space_id,
                                         role="writer", memory_access="all")
        writer_headers = {"authorization": f"Bearer {login(self.client, 'writer-1', 'user-pass-123')['token']}"}
        forbidden = self.client.post(
            f"/admin/api/spaces/{self.space_id}/skills/space/review/rollback",
            headers=writer_headers, json={"toVersion": version})
        self.assertEqual(forbidden.status_code, 403)

    def test_admin_cannot_publish_member_self_skill(self) -> None:
        member = create_user_with_member(self.config, "self-2", self.space_id,
                                         role="writer", memory_access="self")
        uid = member["user"]["id"]
        skill_store.create_draft(
            self.space_dir, "self", uid, name="personal", title="个人", description="个人使用",
            tags=[], content=CONTENT,
            evidence=[{"uri": f"user/{uid}/memories/experiences/x.md"}], confidence=0.8,
            rules_version="", model="", prompt_version="")
        # 草稿对管理者也不可见
        detail = self.client.get(
            f"/admin/api/spaces/{self.space_id}/skills/self/personal?userId={uid}",
            headers=self.admin_headers).json()
        self.assertFalse(any(item["status"] == "draft" for item in detail["versions"]))
        submit = self.client.post(
            f"/admin/api/spaces/{self.space_id}/skills/self/personal/versions/1/submit"
            f"?userId={uid}", headers=self.admin_headers, json={})
        self.assertEqual(submit.status_code, 403)

    def test_merge_and_split_create_drafts_only(self) -> None:
        for name in ("a1", "a2"):
            result = skill_store.create_draft(
                self.space_dir, "space", None, name=name, title=name, description="合并用",
                tags=[], content=CONTENT, evidence=self._evidence(), confidence=0.8,
                rules_version="", model="", prompt_version="")
            skill_store.submit_version(self.space_dir, "space", None, name=name,
                                       version=result["version"])
            skill_store.publish_version(self.space_dir, "space", None, name=name,
                                        version=result["version"], reviewed_by=self.admin["id"])
        merge = self.client.post(
            f"/admin/api/spaces/{self.space_id}/skills/merge", headers=self.admin_headers,
            json={"source": [{"layer": "space", "name": "a1"},
                             {"layer": "space", "name": "a2"}],
                  "target": {"layer": "space", "name": "merged", "title": "合并",
                             "description": "合并使用", "tags": []},
                  "content": CONTENT, "reason": "合并"})
        self.assertEqual(merge.status_code, 200, merge.text)
        self.assertEqual(merge.json()["version"], 1)
        # 源技能不变
        sources = self.client.get(f"/admin/api/spaces/{self.space_id}/skills?layer=space",
                                  headers=self.admin_headers).json()["skills"]
        self.assertEqual({row["name"] for row in sources}, {"a1", "a2", "merged"})
        # 合并结果仍是 draft
        detail = self.client.get(f"/admin/api/spaces/{self.space_id}/skills/space/merged",
                                 headers=self.admin_headers).json()
        self.assertEqual(detail["skill"]["status"], "draft")
        split = self.client.post(
            f"/admin/api/spaces/{self.space_id}/skills/split", headers=self.admin_headers,
            json={"source": {"layer": "space", "name": "merged"},
                  "parts": [{"name": "p1", "title": "P1", "description": "p1",
                             "tags": [], "content": CONTENT},
                            {"name": "p2", "title": "P2", "description": "p2",
                             "tags": [], "content": CONTENT}]})
        self.assertEqual(split.status_code, 200, split.text)
        self.assertEqual([item["name"] for item in split.json()["created"]], ["p1", "p2"])

    def test_member_cannot_export_unpublished_skill_draft(self) -> None:
        create_user_with_member(self.config, "writer-export", self.space_id,
                                role="writer", memory_access="self")
        result = skill_store.create_draft(
            self.space_dir, "space", None, name="secret-draft", title="未发布草稿",
            description="秘密", tags=[], content=CONTENT, evidence=self._evidence(),
            confidence=0.8, rules_version="", model="", prompt_version="")
        self.assertEqual(result["version"], 1)
        writer_login = login(self.client, "writer-export", "user-pass-123")
        self.client.cookies.clear()
        writer_headers = {"authorization": f"Bearer {writer_login['token']}"}
        denied = self.client.get(
            f"/admin/api/spaces/{self.space_id}/skills/space/secret-draft/export",
            headers=writer_headers)
        self.assertEqual(denied.status_code, 404, denied.text)
        denied_version = self.client.get(
            f"/admin/api/spaces/{self.space_id}/skills/space/secret-draft/export?version=1",
            headers=writer_headers)
        self.assertEqual(denied_version.status_code, 404, denied_version.text)
        # 管理者仍可导出未发布内容用于审核。
        manager = self.client.get(
            f"/admin/api/spaces/{self.space_id}/skills/space/secret-draft/export",
            headers=self.admin_headers)
        self.assertTrue(manager.json().get("ok"), manager.text)

    def test_settings_and_export(self) -> None:
        self._published()
        settings = self.client.get(
            f"/admin/api/spaces/{self.space_id}/skills/settings",
            headers=self.admin_headers).json()
        self.assertTrue(settings["settings"]["enabled"])
        patched = self.client.patch(
            f"/admin/api/spaces/{self.space_id}/skills/settings",
            headers=self.admin_headers,
            json={"settings": {"minEvidence": 3, "selfEnabled": False}}).json()
        self.assertEqual(patched["settings"]["minEvidence"], 3)
        self.assertFalse(patched["settings"]["selfEnabled"])
        exported = self.client.get(
            f"/admin/api/spaces/{self.space_id}/skills/space/release-check/export",
            headers=self.admin_headers).json()
        self.assertTrue(exported["ok"], exported)
        self.assertTrue(exported["content"].startswith("---\nname: release-check"))
        self.assertIn('title: "发布前检查"', exported["content"])

    def test_manager_cannot_see_member_self_draft(self) -> None:
        member = create_user_with_member(self.config, "self-3", self.space_id,
                                         role="writer", memory_access="self")
        uid = member["user"]["id"]
        result = skill_store.create_draft(
            self.space_dir, "self", uid, name="personal", title="个人", description="个人使用",
            tags=[], content=CONTENT,
            evidence=[{"uri": f"user/{uid}/memories/experiences/x.md"}],
            confidence=0.8, rules_version="", model="", prompt_version="")
        version = result["version"]
        skill_store.submit_version(self.space_dir, "self", uid, name="personal", version=version)
        skill_store.publish_version(self.space_dir, "self", uid, name="personal",
                                    version=version, reviewed_by=uid)
        skill_store.create_draft(
            self.space_dir, "self", uid, name="personal", title="个人", description="个人使用",
            tags=[], content=CONTENT,
            evidence=[{"uri": f"user/{uid}/memories/experiences/x.md"}],
            confidence=0.8, rules_version="", model="", prompt_version="")
        detail = self.client.get(
            f"/admin/api/spaces/{self.space_id}/skills/self/personal?userId={uid}",
            headers=self.admin_headers).json()
        self.assertTrue(all(item["status"] == "published" for item in detail["versions"]))
        self.assertIsNone(detail["draftContent"])
        version_response = self.client.get(
            f"/admin/api/spaces/{self.space_id}/skills/self/personal/versions/2?userId={uid}",
            headers=self.admin_headers)
        self.assertEqual(version_response.status_code, 404)

    def test_client_cannot_manage(self) -> None:
        self._published()
        self.client.cookies.clear()
        response = self.client.post(
            f"/admin/api/spaces/{self.space_id}/skills/space/release-check/archive",
            headers={"authorization": f"Bearer {self.key}"}, json={"reason": "x"})
        self.assertEqual(response.status_code, 401)
