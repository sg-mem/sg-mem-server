"""调度：cron 解析、定时蒸馏触发、自动发布。"""

from __future__ import annotations

import datetime
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import distill  # noqa: E402
import memory_store  # noqa: E402
import registry  # noqa: E402
import scheduler  # noqa: E402
from support import bootstrap  # noqa: E402
from support import make_config  # noqa: E402


class CronTests(unittest.TestCase):
    def test_basic_fields(self) -> None:
        moment = datetime.datetime(2026, 12, 12, 3, 0, tzinfo=datetime.timezone.utc)
        self.assertTrue(scheduler.cron_matches("0 3 * * *", moment))
        self.assertTrue(scheduler.cron_matches("*/5 * * * *", moment))
        self.assertTrue(scheduler.cron_matches("0 3 12 12 *", moment))
        self.assertFalse(scheduler.cron_matches("1 3 * * *", moment))
        self.assertFalse(scheduler.cron_matches("bad cron", moment))
        self.assertFalse(scheduler.cron_matches("", moment))


class SchedulerRunTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.config = make_config(self.tmp.name)
        admin = bootstrap(self.config)
        self.user_id = admin["user"]["id"]
        self.space_id = admin["space"]["id"]
        self.data_root = self.config["data_dir"]
        self.space_dir = os.path.join(self.data_root, "spaces", self.space_id)
        memory_store.write_entry(self.space_dir, {"type": "preference", "id": "p1",
                                                  "title": "端口", "content": "31799"},
                                 layer="self", author=self.user_id)
        registry.update_space(self.data_root, self.space_id,
                              settings={"distill": {"enabled": True,
                                                    "schedule": "0 3 * * *",
                                                    "autoPublishHours": 24}})
        self._chat = distill.llm.chat
        self._ready = distill.llm.llm_ready
        distill.llm.llm_ready = lambda config: (True, "")
        distill.llm.chat = lambda config, messages, timeout=60.0: (
            '[{"kind":"experience","title":"定时经验","content":'
            '"## Situation\\ns\\n## Approach\\na\\n## Reflect\\nr\\n",'
            '"sources":["user/%s/memories/preferences/p1.md"]}]' % self.user_id)

    def tearDown(self) -> None:
        distill.llm.chat = self._chat
        distill.llm.llm_ready = self._ready
        self.tmp.cleanup()

    def test_due_space_runs_once_per_minute(self) -> None:
        moment = datetime.datetime(2026, 12, 12, 3, 0, tzinfo=datetime.timezone.utc)
        first = scheduler.run_once(self.config, moment)
        self.assertEqual(first["triggered"], [self.space_id])
        drafts = memory_store.list_unpublished(self.space_dir)
        self.assertEqual(len(drafts), 1)
        second = scheduler.run_once(self.config, moment)
        self.assertEqual(second["triggered"], [])

    def test_non_matching_schedule_skips(self) -> None:
        moment = datetime.datetime(2026, 12, 12, 4, 0, tzinfo=datetime.timezone.utc)
        result = scheduler.run_once(self.config, moment)
        self.assertEqual(result["triggered"], [])
        self.assertEqual(memory_store.list_unpublished(self.space_dir), [])

    def test_auto_publish_on_tick(self) -> None:
        moment = datetime.datetime(2026, 12, 12, 3, 0, tzinfo=datetime.timezone.utc)
        scheduler.run_once(self.config, moment)
        draft = memory_store.list_unpublished(self.space_dir)[0]
        path = memory_store.parse_uri(self.space_dir, draft["uri"])["path"]
        with open(path, "r", encoding="utf-8") as handle:
            raw = handle.read()
        meta, body = memory_store.parse_frontmatter(raw)
        meta["distilledAt"] = "2020-01-01T00:00:00+08:00"
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(memory_store.render_frontmatter(meta, body))
        later = datetime.datetime(2026, 12, 12, 4, 0, tzinfo=datetime.timezone.utc)
        result = scheduler.run_once(self.config, later)
        self.assertTrue(result["autoPublished"])
        published = memory_store.public_entries(self.space_dir)
        self.assertTrue(any(entry["uri"] == draft["uri"] for entry in published))


if __name__ == "__main__":
    unittest.main()
