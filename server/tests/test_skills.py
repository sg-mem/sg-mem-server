"""技能存储与领域规则：版本、状态机、hash、校验、两层路径。"""

from __future__ import annotations

import os
import tempfile
import unittest

from server.core.errors import ApiError
from server.domain import skills as rules
from server.repositories import db, memory_store, skill_store


CONTENT = ("## 何时使用\n需要发布时\n\n## 步骤\n1. 跑测试\n2. 重启服务\n\n"
           "## 验证\n/health 正常\n\n## 注意事项\n先备份\n")


def _skill(space_dir: str, name: str, *, layer: str = "space", owner: str | None = None,
           evidence: list | None = None) -> dict:
    skill_store.ensure_layout(space_dir, layer, owner)
    return skill_store.create_draft(
        space_dir, layer, owner, name=name, title=f"标题{name}", description="何时使用",
        tags=["t"], content=CONTENT,
        evidence=evidence if evidence is not None else [{"uri": "public/memories/experiences/a.md",
                                                          "sessionId": "s1"}],
        confidence=0.8, rules_version="sha256:r", model="m", prompt_version="v1")


class SkillStoreTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.space = os.path.join(self.tmp.name, "space")
        memory_store.ensure_space_layout(self.space)
        memory_store.ensure_member_layout(self.space, "u1")

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_create_update_submit_publish_rollback_archive(self) -> None:
        created = _skill(self.space, "release-check")
        self.assertEqual(created["version"], 1)
        meta = skill_store.read_skill(self.space, "space", None, "release-check")["meta"]
        updated = meta["updatedAt"]
        self.assertEqual(meta["versions"][0]["status"], "draft")

        skill_store.update_draft(self.space, "space", None, name="release-check",
                                 expected_updated=updated, content=CONTENT.replace("先备份", "先备份再迁移"))
        meta = skill_store.read_skill(self.space, "space", None, "release-check")["meta"]
        skill_store.submit_version(self.space, "space", None, name="release-check", version=1,
                                   expected_updated=meta["updatedAt"])
        meta = skill_store.read_skill(self.space, "space", None, "release-check")["meta"]
        self.assertEqual(meta["versions"][0]["status"], "in_review")
        skill_store.publish_version(self.space, "space", None, name="release-check", version=1,
                                    reviewed_by="u1")
        meta = skill_store.read_skill(self.space, "space", None, "release-check")["meta"]
        self.assertEqual(meta["current"], 1)
        self.assertEqual(meta["versions"][0]["status"], "published")
        self.assertIsNotNone(skill_store.published_skill(self.space, "space", None, "release-check"))

        # 新草稿 + 发布 → 旧版本归档
        skill_store.create_draft(self.space, "space", None, name="release-check", title="标题",
                                 description="何时使用", tags=[], content=CONTENT,
                                 evidence=[{"uri": "public/memories/experiences/a.md"}],
                                 confidence=0.9, rules_version="", model="", prompt_version="")
        meta = skill_store.read_skill(self.space, "space", None, "release-check")["meta"]
        skill_store.submit_version(self.space, "space", None, name="release-check", version=2,
                                   expected_updated=meta["updatedAt"])
        skill_store.publish_version(self.space, "space", None, name="release-check", version=2,
                                    reviewed_by="u1")
        meta = skill_store.read_skill(self.space, "space", None, "release-check")["meta"]
        self.assertEqual(meta["current"], 2)
        self.assertEqual(meta["versions"][0]["status"], "archived")

        skill_store.rollback_to(self.space, "space", None, name="release-check", to_version=1,
                                reviewed_by="u1", reason="回滚")
        meta = skill_store.read_skill(self.space, "space", None, "release-check")["meta"]
        self.assertEqual(meta["current"], 3)
        self.assertEqual(meta["versions"][-1]["rollbackOf"], 1)

        skill_store.archive_current(self.space, "space", None, name="release-check",
                                    reviewed_by="u1", reason="下线")
        meta = skill_store.read_skill(self.space, "space", None, "release-check")["meta"]
        self.assertEqual(meta["current"], 0)
        self.assertIsNone(skill_store.published_skill(self.space, "space", None, "release-check"))

    def test_invalid_transitions(self) -> None:
        _skill(self.space, "a")
        with self.assertRaises(ApiError) as ctx:
            skill_store.publish_version(self.space, "space", None, name="a", version=1,
                                        reviewed_by="u1")
        self.assertEqual(ctx.exception.code, "conflict")
        with self.assertRaises(ApiError) as ctx:
            _skill(self.space, "a")
        self.assertEqual(ctx.exception.code, "draft_exists")

    def test_optimistic_lock(self) -> None:
        _skill(self.space, "a")
        with self.assertRaises(ApiError) as ctx:
            skill_store.update_draft(self.space, "space", None, name="a",
                                     expected_updated="old", content=CONTENT)
        self.assertEqual(ctx.exception.code, "conflict")

    def test_hash_corruption(self) -> None:
        _skill(self.space, "a")
        path = os.path.join(self.space, "public", "skills", "a", "versions", "v1.md")
        with open(path, "a", encoding="utf-8") as handle:
            handle.write("\n篡改\n")
        with self.assertRaises(ApiError) as ctx:
            skill_store.read_version(self.space, "space", None, "a", 1)
        self.assertEqual(ctx.exception.code, "skill_corrupted")

    def test_self_layer_is_separate(self) -> None:
        _skill(self.space, "mine", layer="self", owner="u1",
               evidence=[{"uri": "user/u1/memories/experiences/x.md"}])
        self.assertTrue(os.path.isdir(os.path.join(self.space, "user", "u1", "skills", "mine")))
        self.assertFalse(os.path.isdir(os.path.join(self.space, "public", "skills", "mine")))
        self.assertIsNone(skill_store.published_skill(self.space, "space", None, "mine"))

    def test_invalid_name_rejected(self) -> None:
        with self.assertRaises(ValueError):
            skill_store.create_draft(self.space, "space", None, name="../x", title="t",
                                     description="d", tags=[], content=CONTENT,
                                     evidence=[], confidence=0.5, rules_version="",
                                     model="", prompt_version="")


class SkillUsageTests(unittest.TestCase):
    def test_schema_and_usage(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        try:
            info = db.init_db(tmp.name)
            self.assertEqual(info["version"], 12)
            db.init_db(tmp.name)  # 幂等
            with db.connection(tmp.name) as conn:
                version = db.get_meta(conn, "schema_version")
                table = conn.execute(
                    "SELECT name FROM sqlite_master WHERE type='table' AND name='skill_usage'"
                ).fetchone()
            self.assertEqual(version, "12")
            self.assertIsNotNone(table)
            skill_store.record_usage(tmp.name, space_id="sp1", layer="space",
                                     skill_name="a", skill_owner_id="", version=1,
                                     event="recall", user_id="u1", surface="client")
            skill_store.record_usage(tmp.name, space_id="sp1", layer="space",
                                     skill_name="a", skill_owner_id="", version=1,
                                     event="read", user_id="u1", surface="client")
            stats = skill_store.usage_stats(tmp.name, space_id="sp1", layer="space",
                                            skill_name="a")
            self.assertEqual(stats["recalls"], 1)
            self.assertEqual(stats["reads"], 1)
        finally:
            tmp.cleanup()


class SkillRulesTests(unittest.TestCase):
    def test_content_contract(self) -> None:
        self.assertEqual(rules.validate_content(CONTENT), CONTENT.strip())
        for bad in ("", "## 何时使用\nx\n\n## 步骤\n只有一步\n",
                    "## 何时使用\nx\n\n## 步骤\n1. a\n2. b\n\n## 其他\nx\n",
                    "# 一级标题\n## 何时使用\nx\n\n## 步骤\n1. a\n2. b\n"):
            with self.assertRaises(Exception):
                rules.validate_content(bad)

    def test_name_and_fields(self) -> None:
        self.assertEqual(rules.require_name("Release Check"), "release-check")
        with self.assertRaises(Exception):
            rules.require_name("中文名")
        title, description, tags = rules.validate_fields(
            title="t", description="d", tags=["a", "a", "b"])
        self.assertEqual(tags, ["a", "b"])

    def test_quality_gate(self) -> None:
        item = {"evidence": [{"uri": "public/a.md", "sessionId": "s1"}], "confidence": 0.8}
        gate = rules.quality_gate(layer="space", owner_user_id=None, item=item,
                                  content=CONTENT,
                                  cfg={"minEvidence": 2, "minDistinctSessions": 2,
                                       "minConfidence": 0.6})
        self.assertFalse(gate["ok"])
        self.assertTrue(any("证据不足" in item for item in gate["blocked"]))
        item["evidence"].append({"uri": "public/b.md", "sessionId": "s2"})
        gate = rules.quality_gate(layer="space", owner_user_id=None, item=item,
                                  content=CONTENT,
                                  cfg={"minEvidence": 2, "minDistinctSessions": 2,
                                       "minConfidence": 0.6})
        self.assertTrue(gate["ok"], gate)
