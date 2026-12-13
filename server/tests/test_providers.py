"""多模型服务商：注册、默认值、空间可用策略与生效解析。"""

from __future__ import annotations

import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import providers  # noqa: E402
from support import bootstrap_client  # noqa: E402


class ProviderUnitTests(unittest.TestCase):
    def test_normalize_and_defaults(self) -> None:
        emb = providers.normalize_list("embedding", [
            {"name": "本地 BGE", "type": "local", "model": "bge-small-zh-v1.5"},
            {"name": "远程 M3", "type": "remote", "model": "bge-m3",
             "baseURL": "http://x/v1", "apiKey": "sk-1"},
        ])
        self.assertEqual([item["id"] for item in emb], ["emb_bge", "emb_m3"])
        llm = providers.normalize_list("llm", [
            {"name": "DeepSeek", "baseURL": "http://x/v1", "model": "deepseek-chat",
             "apiKey": "sk-2"},
        ])
        defaults = providers.validate_defaults(
            {"embedding": emb[0]["id"], "llm": llm[0]["id"]}, {"embedding": emb, "llm": llm})
        self.assertEqual(defaults["agent"], llm[0]["id"])
        with self.assertRaises(Exception):
            providers.validate_defaults({"embedding": "nope"}, {"embedding": emb, "llm": []})

    def test_duplicate_and_invalid(self) -> None:
        with self.assertRaises(Exception):
            providers.normalize_list("llm", [
                {"id": "a", "name": "A", "baseURL": "http://x", "model": "m"},
                {"id": "a", "name": "B", "baseURL": "http://x", "model": "m"},
            ])
        with self.assertRaises(Exception):
            providers.normalize_list("embedding", [{"name": "远程", "type": "remote", "model": "m"}])
        with self.assertRaises(Exception):
            providers.normalize_list("llm", [{"name": "无模型", "baseURL": "http://x", "model": ""}])

    def test_relative_model_dir_is_dropped(self) -> None:
        provider = providers.normalize_provider(
            "embedding", {"name": "x", "type": "local", "model": "m", "modelDir": "admin"})
        self.assertEqual(provider["modelDir"], "")
        cfg = providers.embedding_config(
            {"id": "e", "type": "local", "model": "m", "modelDir": "admin"},
            {"embedding": {"modelDir": "/data/models"}})
        self.assertEqual(cfg["modelDir"], "/data/models")

    def test_public_view_masks_key(self) -> None:
        provider = {"id": "llm_x", "name": "x", "apiKey": "secret", "apiKeyEnv": "ENV"}
        view = providers.public_view(provider)
        self.assertNotIn("apiKey", view)
        self.assertTrue(view["hasApiKey"])
        self.assertEqual(view["apiKeyEnv"], "ENV")

    def test_llm_request_params(self) -> None:
        params = {"temperature": 0.7, "response_format": {"type": "json_object"}}
        provider = providers.normalize_provider(
            "llm", {"name": "x", "baseURL": "http://x", "model": "m", "params": params})
        self.assertEqual(provider["params"], params)
        empty = providers.normalize_provider(
            "llm", {"name": "y", "baseURL": "http://y", "model": "m"})
        self.assertEqual(empty["params"], {})
        with self.assertRaises(Exception):
            providers.normalize_provider(
                "llm", {"name": "z", "baseURL": "http://z", "model": "m",
                        "params": "temperature=0.7"})
        with self.assertRaises(Exception):
            providers.normalize_provider(
                "llm", {"name": "z", "baseURL": "http://z", "model": "m",
                        "params": {"messages": []}})
        cfg = providers.llm_config({"id": "l", "enabled": True, "baseURL": "http://x",
                                    "model": "m", "params": {"top_p": 0.8}})
        self.assertEqual(cfg["params"], {"top_p": 0.8})
        plain = providers.llm_config({"id": "l2", "enabled": True, "baseURL": "http://x",
                                      "model": "m"})
        self.assertEqual(plain["params"], {})

    def test_config_for_space_forwards_params_to_agent(self) -> None:
        config = {
            "providers": {"embedding": [], "llm": [
                {"id": "l1", "name": "L1", "enabled": True, "baseURL": "http://a",
                 "model": "m1", "params": {"temperature": 0.6}, "maxTokens": 4096},
            ]},
            "providerDefaults": {"embedding": "", "llm": "l1", "agent": "l1"},
            "embedding": {}, "llm": {}, "agent": {"enabled": True, "maxTokens": 1024},
        }
        effective = providers.config_for_space({"providerPolicy": {}, "settings": {}}, config)
        self.assertEqual(effective["agent"]["params"], {"temperature": 0.6})
        # maxTokens 属于 agent 自身语义，不跟随服务商。
        self.assertEqual(effective["agent"]["maxTokens"], 1024)

    def test_active_resolution(self) -> None:
        providers_cfg = {
            "embedding": [
                {"id": "e1", "name": "E1", "enabled": True, "type": "local", "model": "m1"},
                {"id": "e2", "name": "E2", "enabled": True, "type": "local", "model": "m2"},
            ],
            "llm": [],
        }
        defaults = {"embedding": "e1", "llm": ""}
        space = {"providerPolicy": {"embedding": ["e2"]}, "settings": {}}
        chosen, items, active = providers.active_for_space("embedding", providers_cfg, defaults, space)
        self.assertEqual(active, "e2")
        self.assertEqual(len(items), 1)
        space = {"providerPolicy": {}, "settings": {"providers": {"embedding": {"active": "e2"}}}}
        chosen, _items, active = providers.active_for_space("embedding", providers_cfg, defaults, space)
        self.assertEqual(active, "e2")
        self.assertEqual(chosen["model"], "m2")

    def test_config_for_space_overrides_llm_and_agent(self) -> None:
        config = {
            "providers": {"embedding": [], "llm": [
                {"id": "l1", "name": "L1", "enabled": True, "baseURL": "http://a", "model": "m1",
                 "apiKey": "k1"},
                {"id": "l2", "name": "L2", "enabled": True, "baseURL": "http://b", "model": "m2"},
            ]},
            "providerDefaults": {"embedding": "", "llm": "l1", "agent": "l1"},
            "embedding": {"modelDir": "/tmp/models"},
            "llm": {},
            "agent": {"enabled": True},
        }
        space = {"providerPolicy": {}, "settings": {"providers": {"llm": {"active": "l2"}}}}
        effective = providers.config_for_space(space, config)
        self.assertEqual(effective["llm"]["baseURL"], "http://b")
        self.assertEqual(effective["agent"]["model"], "m2")


class ProviderApiTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.config, self.client, self.admin, self.space_id = bootstrap_client(self.tmp.name)
        self.client.__enter__()

    def tearDown(self) -> None:
        self.client.__exit__(None, None, None)
        self.tmp.cleanup()

    def _save_providers(self) -> dict:
        response = self.client.post("/admin/api/config", json={
            "providers": {
                "embedding": [
                    {"name": "本地 BGE", "type": "local", "model": "bge-small-zh-v1.5",
                     "enabled": True},
                    {"name": "远程 M3", "type": "remote", "model": "bge-m3",
                     "baseURL": "http://127.0.0.1:9/v1", "apiKey": "sk-secret", "enabled": True},
                ],
                "llm": [
                    {"name": "DeepSeek", "baseURL": "http://127.0.0.1:9/v1",
                     "model": "deepseek-chat", "apiKey": "sk-llm", "enabled": True,
                     "params": {"temperature": 0.7, "top_p": 0.9}},
                ],
            },
            "providerDefaults": {"embedding": "emb_bge", "llm": "llm_deepseek"},
        })
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    def test_config_roundtrip_masks_keys(self) -> None:
        self.assertTrue(self._save_providers()["ok"])
        status = self.client.get("/admin/api/config")
        self.assertEqual(status.status_code, 200, status.text)
        body = status.json()
        self.assertEqual(len(body["providers"]["embedding"]), 2)
        raw = str(body)
        self.assertNotIn("sk-secret", raw)
        self.assertNotIn("sk-llm", raw)
        self.assertTrue(body["providers"]["embedding"][1]["hasApiKey"])
        self.assertEqual(body["providerDefaults"]["embedding"], "emb_bge")
        # 请求参数 JSON 原样往返，不丢键。
        self.assertEqual(body["providers"]["llm"][0]["params"],
                         {"temperature": 0.7, "top_p": 0.9})

    def test_space_policy_and_active_selection(self) -> None:
        self._save_providers()
        state = self.client.get(f"/admin/api/spaces/{self.space_id}/providers").json()
        self.assertTrue(state["canManagePolicy"])
        self.assertEqual(len(state["available"]["embedding"]), 2)
        policy = self.client.put(f"/admin/api/spaces/{self.space_id}/providers/policy",
                                 json={"embedding": ["emb_m3"], "llm": ["llm_deepseek"]})
        self.assertTrue(policy.json()["ok"], policy.text)
        self.assertEqual([item["id"] for item in policy.json()["available"]["embedding"]],
                         ["emb_m3"])
        active = self.client.patch(f"/admin/api/spaces/{self.space_id}/providers/active",
                                   json={"embedding": "emb_m3", "llm": "llm_deepseek"})
        self.assertTrue(active.json()["ok"], active.text)
        self.assertEqual(active.json()["active"]["embedding"], "emb_m3")

    def test_active_outside_policy_rejected(self) -> None:
        self._save_providers()
        self.client.put(f"/admin/api/spaces/{self.space_id}/providers/policy",
                        json={"embedding": ["emb_bge"], "llm": []})
        response = self.client.patch(f"/admin/api/spaces/{self.space_id}/providers/active",
                                     json={"embedding": "emb_m3"})
        self.assertEqual(response.status_code, 403, response.text)


if __name__ == "__main__":
    unittest.main()
