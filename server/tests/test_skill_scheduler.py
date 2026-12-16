"""技能调度：公共/个人通道、水位、冷却、开关。"""

from __future__ import annotations

import unittest
from unittest import mock

from server.core import settings as space_settings
from server.repositories import memory_store, registry, storage
from server.services import skills as skills_service
from server.tests.support import bootstrap_client, create_user_with_member


class SchedulerTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp_name = __import__("tempfile").TemporaryDirectory()
        self.config, self.client, self.admin, self.space_id = bootstrap_client(self.tmp_name.name)
        self.config["agent"] = {"enabled": True, "baseURL": "http://stub", "model": "stub"}
        self.space = registry.get_space(self.config["data_dir"], self.space_id)
        self.space_dir = storage.ensure_space_dir(self.space, self.config["data_dir"],
                                                  registry.all_spaces(self.config["data_dir"]))
        memory_store.write_entry(
            self.space_dir, {"type": "experience", "title": "公共经验",
                             "content": "发布前跑测试", "source": "capture:s1"},
            layer="space", author=self.admin["id"])

    def tearDown(self) -> None:
        self.tmp_name.cleanup()

    def _resolved(self, patch: dict | None = None) -> dict:
        resolved = space_settings.resolve_space_settings(self.space, self.config)
        if patch:
            resolved = {**resolved, "skills": {**resolved["skills"], **patch}}
        return resolved

    def test_public_runs_once_then_watermark(self) -> None:
        calls = []

        def fake(**_kwargs):
            calls.append(1)
            return {"ok": True, "created": [{"name": "x"}], "updated": [], "submitted": []}

        with mock.patch.object(skills_service.skill_agent, "crystallize", side_effect=fake):
            first = skills_service.run_scheduled(
                data_root=self.config["data_dir"], config=self.config, space=self.space,
                space_dir=self.space_dir, resolved=self._resolved())
            second = skills_service.run_scheduled(
                data_root=self.config["data_dir"], config=self.config, space=self.space,
                space_dir=self.space_dir, resolved=self._resolved())
        self.assertEqual(len(calls), 1)
        self.assertIsNotNone(first["public"])
        self.assertIsNone(second["public"])

    def test_disabled_skips(self) -> None:
        with mock.patch.object(skills_service.skill_agent, "crystallize") as fake:
            result = skills_service.run_scheduled(
                data_root=self.config["data_dir"], config=self.config, space=self.space,
                space_dir=self.space_dir, resolved=self._resolved({"enabled": False}))
        self.assertEqual(result, {})
        fake.assert_not_called()

    def test_self_channel_targets_member_data(self) -> None:
        member = create_user_with_member(self.config, "self-sched", self.space_id,
                                         role="writer", memory_access="self")
        uid = member["user"]["id"]
        memory_store.write_entry(
            self.space_dir, {"type": "experience", "title": "个人经验",
                             "content": "先提交再部署", "source": "capture:self1"},
            layer="self", author=uid)
        seen = []

        def fake(**kwargs):
            seen.append((kwargs.get("layer"), kwargs.get("owner_user_id")))
            return {"ok": True, "created": [], "updated": [], "submitted": []}

        with mock.patch.object(skills_service.skill_agent, "crystallize", side_effect=fake):
            skills_service.run_scheduled(
                data_root=self.config["data_dir"], config=self.config, space=self.space,
                space_dir=self.space_dir, resolved=self._resolved())
        self.assertIn(("self", uid), seen)
