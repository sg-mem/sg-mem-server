"""skill_crystallizer：工具循环、证据门槛、两层隔离、dry-run。"""

from __future__ import annotations

import json
import os
import tempfile
import unittest
from unittest import mock

from server.domain import skill_agent
from server.repositories import memory_store, skill_store


CONTENT = ("## 何时使用\n需要发布时\n\n## 步骤\n1. 跑测试\n2. 重启服务\n\n"
           "## 注意事项\n先备份\n")
CFG = {"enabled": True, "auto": True, "minEvidence": 2, "minDistinctSessions": 2,
       "minConfidence": 0.6, "maxDraftsPerRun": 5, "maxEvidencePerRun": 30, "model": ""}
APP = {"agent": {"enabled": True, "baseURL": "http://stub", "model": "stub"}, "llm": {}}


def _call(name: str, args: dict, index: int = 0) -> dict:
    return {"id": f"call_{index}", "name": name, "arguments": json.dumps(args)}


def _reply(calls: list[dict] | None = None) -> dict:
    return {"content": "", "tool_calls": calls or [], "model": "stub"}


class CrystallizerTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.space = os.path.join(self.tmp.name, "space")
        memory_store.ensure_space_layout(self.space)
        memory_store.ensure_member_layout(self.space, "u1")
        self.public_uris = []
        for index in (1, 2):
            entry = memory_store.write_entry(
                self.space, {"type": "experience", "title": f"发布经验{index}",
                             "content": "发布前跑测试", "source": f"capture:s{index}"},
                layer="space", author="u1")
            self.public_uris.append(entry["uri"])
        self.self_uri = memory_store.write_entry(
            self.space, {"type": "experience", "title": "我的经验", "content": "先提交再部署",
                         "source": "capture:self1"},
            layer="self", author="u1")["uri"]

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def _run(self, replies: list[dict], *, layer: str = "space", owner: str | None = None,
             cfg: dict | None = None, dry_run: bool = False) -> dict:
        with mock.patch.object(skill_agent.llm, "chat_message", side_effect=replies):
            return skill_agent.crystallize(
                space_dir=self.space, layer=layer, owner_user_id=owner,
                app_config=APP, skills_cfg={**CFG, **(cfg or {})}, dry_run=dry_run)

    def _create_args(self, uris: list[str], name: str = "release-check") -> dict:
        return {"name": name, "title": "发布前检查", "description": "发布时使用",
                "tags": ["release"], "content": CONTENT,
                "evidence": [{"uri": uri, "sessionId": f"s{index + 1}", "summary": "发布"}
                             for index, uri in enumerate(uris)],
                "confidence": 0.8}

    def test_create_and_submit(self) -> None:
        replies = [
            _reply([_call("skill_list", {})]),
            _reply([_call("skill_create_draft", self._create_args(self.public_uris))]),
            _reply([_call("skill_submit_for_review", {"name": "release-check"})]),
            _reply([]),
        ]
        result = self._run(replies)
        self.assertTrue(result["ok"], result)
        self.assertEqual(len(result["created"]), 1)
        meta = skill_store.read_skill(self.space, "space", None, "release-check")["meta"]
        self.assertEqual(meta["versions"][0]["status"], "in_review")
        self.assertEqual(meta["versions"][0]["evidence"][0]["uri"], self.public_uris[0])

    def test_insufficient_evidence_stays_draft(self) -> None:
        replies = [
            _reply([_call("skill_create_draft", self._create_args(self.public_uris[:1]))]),
            _reply([_call("skill_submit_for_review", {"name": "release-check"})]),
            _reply([]),
        ]
        result = self._run(replies)
        self.assertTrue(result["ok"], result)
        meta = skill_store.read_skill(self.space, "space", None, "release-check")["meta"]
        self.assertEqual(meta["versions"][0]["status"], "draft")

    def test_self_channel_only_reads_own_layer(self) -> None:
        toolbox = skill_agent._Toolbox(space_dir=self.space, layer="self", owner_user_id="u1",
                                       skills_cfg=CFG, rules_version="", model="stub",
                                       dry_run=True)
        allowed = toolbox.memory_read({"uri": self.self_uri})
        denied = toolbox.memory_read({"uri": self.public_uris[0]})
        self.assertTrue(allowed["ok"])
        self.assertFalse(denied["ok"])

    def test_self_create(self) -> None:
        replies = [
            _reply([_call("skill_create_draft", {
                "name": "my-flow", "title": "我的流程", "description": "个人使用",
                "tags": [], "content": CONTENT,
                "evidence": [{"uri": f"user/u1/memories/experiences/x.md",
                              "sessionId": "self1"}],
                "confidence": 0.7})]),
            _reply([]),
        ]
        # 证据 URI 不存在：工具应拒绝，不落盘
        result = self._run(replies, layer="self", owner="u1")
        self.assertTrue(result["ok"])
        self.assertEqual(result["created"], [])
        self.assertFalse(os.path.isdir(os.path.join(self.space, "user", "u1", "skills",
                                                     "my-flow")))

    def test_dry_run_does_not_write(self) -> None:
        replies = [_reply([_call("skill_create_draft", self._create_args(self.public_uris))]),
                   _reply([])]
        result = self._run(replies, dry_run=True)
        self.assertTrue(result["ok"])
        self.assertTrue(result["proposed"])
        self.assertFalse(os.path.isdir(os.path.join(self.space, "public", "skills",
                                                     "release-check")))

    def test_agent_disabled_skips(self) -> None:
        result = skill_agent.crystallize(
            space_dir=self.space, layer="space", owner_user_id=None,
            app_config={"agent": {"enabled": False}}, skills_cfg=CFG)
        self.assertFalse(result["ok"])
        self.assertTrue(result.get("skipped"))
