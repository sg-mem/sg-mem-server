"""本地嵌入：目录完整性、下载校验、真实推理与 admin 接口。"""

from __future__ import annotations

import hashlib
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from fastapi.testclient import TestClient  # noqa: E402

import local_embed  # noqa: E402
import memory_store  # noqa: E402
from support import bootstrap, make_config  # noqa: E402
import search_store  # noqa: E402
from app import create_app  # noqa: E402

REAL_MODELS = "/home/dongasai/sg-mem/.models"


class CatalogTests(unittest.TestCase):
    def test_entries_are_locked_and_unique(self) -> None:
        ids = [entry["id"] for entry in local_embed.catalog()]
        self.assertEqual(len(ids), len(set(ids)))
        for entry in local_embed.catalog():
            self.assertTrue(entry["name"])
            self.assertGreater(entry["dims"], 0)
            self.assertGreater(entry["contextTokens"], 0)
            self.assertIn(entry["pooling"], {"cls", "mean"})
            self.assertGreater(len(entry["files"]), 0)
            for item in entry["files"]:
                self.assertGreater(item["size"], 0, item["path"])
                self.assertRegex(item["sha256"], r"^[0-9a-f]{64}$")
            # 至少有一个 ONNX 权重文件
            self.assertTrue(any(item["path"].endswith(".onnx") for item in entry["files"]))

    def test_installed_detects_missing_and_wrong_size(self) -> None:
        entry = local_embed.catalog()[0]
        with tempfile.TemporaryDirectory() as tmp:
            self.assertFalse(local_embed.installed(entry, tmp))
            base = local_embed.model_path(entry, tmp)
            for item in entry["files"]:
                path = os.path.join(base, item["path"])
                os.makedirs(os.path.dirname(path), exist_ok=True)
                with open(path, "wb") as handle:
                    handle.write(b"x" * item["size"])
            self.assertTrue(local_embed.installed(entry, tmp))
            os.truncate(os.path.join(base, entry["files"][0]["path"]), 1)
            self.assertEqual(local_embed.missing_files(entry, tmp), [entry["files"][0]["path"]])

    def test_model_root_prefers_config_then_data_dir(self) -> None:
        self.assertEqual(local_embed.model_root({"modelDir": "/x/models"}, "/data"), "/x/models")
        self.assertEqual(local_embed.model_root({}, "/data"), "/data/.models")
        # 相对路径是历史脏值，必须回退到数据目录默认目录
        self.assertEqual(local_embed.model_root({"modelDir": "admin"}, "/data"),
                         "/data/.models")
        self.assertEqual(local_embed.model_root({}, None), "")


class DownloadFileTests(unittest.TestCase):
    def test_sha256_ok_and_mismatch(self) -> None:
        payload = b"sg-mem local embedding"
        with tempfile.TemporaryDirectory() as tmp:
            src = os.path.join(tmp, "src.bin")
            with open(src, "wb") as handle:
                handle.write(payload)
            digest = hashlib.sha256(payload).hexdigest()
            target = os.path.join(tmp, "out", "dst.bin")
            local_embed._download_file(f"file://{src}", target, digest, None)
            with open(target, "rb") as handle:
                self.assertEqual(handle.read(), payload)

            bad = os.path.join(tmp, "out", "bad.bin")
            with self.assertRaises(RuntimeError):
                local_embed._download_file(f"file://{src}", bad, "0" * 64, None)
            self.assertFalse(os.path.exists(bad))
            self.assertFalse(os.path.exists(f"{bad}.part"))


class ApiTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.config = config = make_config(self.tmp.name)
        self.data = config["data_dir"]
        bootstrap(config)
        config.update({"host": "127.0.0.1", "port": 0,
                  "embedding": {"enabled": False, "provider": "local",
                                "model": "bge-small-zh-v1.5",
                                "modelDir": os.path.join(self.tmp.name, "models")},
                  "config_path": os.path.join(self.tmp.name, "service.json")})
        self.client = TestClient(create_app(config))
        self.client.__enter__()
        self.addCleanup(self.client.__exit__, None, None, None)
        response = self.client.post("/admin/api/auth/login",
                                    json={"name": "root", "password": "root-pass-123"})
        self.assertEqual(response.status_code, 200)

    def test_embedding_status_lists_catalog(self) -> None:
        response = self.client.get("/admin/api/embedding")
        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertTrue(body["ok"])
        self.assertEqual(body["provider"], "local")
        self.assertFalse(body["ready"])
        self.assertEqual(len(body["models"]), len(local_embed.catalog()))
        first = body["models"][0]
        self.assertIn("installed", first)
        self.assertIn("dims", first)

    def test_embedding_requires_admin(self) -> None:
        fresh = TestClient(create_app(self.config))
        with fresh:
            self.assertEqual(fresh.get("/admin/api/embedding").status_code, 401)

    def test_download_rejects_unknown_model(self) -> None:
        response = self.client.post("/admin/api/embedding/download", json={"id": "nope"})
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json()["error"], "invalid_argument")

    def test_remove_unknown_model_rejected(self) -> None:
        response = self.client.post("/admin/api/embedding/remove", json={"id": "nope"})
        self.assertEqual(response.status_code, 400)

    def test_probe_storage_and_reject_unknown_kind(self) -> None:
        ok = self.client.post("/admin/api/config/probe",
                              json={"kind": "storage", "dataDir": os.path.join(self.tmp.name, "probe")})
        self.assertEqual(ok.status_code, 200)
        self.assertTrue(ok.json()["ok"])
        bad = self.client.post("/admin/api/config/probe", json={"kind": "nope"})
        self.assertEqual(bad.status_code, 400)

    def test_probe_local_embedding_reports_missing_model(self) -> None:
        response = self.client.post("/admin/api/config/probe",
                                    json={"kind": "embedding",
                                          "embedding": {"provider": "local", "model": "bge-small-zh-v1.5"}})
        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertFalse(body["ok"])
        self.assertIn("未下载", body["message"])


@unittest.skipUnless(os.path.isdir(REAL_MODELS), "本机没有已下载的本地模型")
class RealInferenceTests(unittest.TestCase):
    def _cfg(self, model_id: str) -> dict:
        return {"enabled": True, "provider": "local", "model": model_id, "modelDir": REAL_MODELS}

    def test_qwen_and_related_similarity(self) -> None:
        model = local_embed.get_model("bge-small-zh-v1.5")
        if not local_embed.installed(model, REAL_MODELS):
            self.skipTest("bge-small-zh-v1.5 未下载")
        vectors = local_embed.embed_texts(self._cfg("bge-small-zh-v1.5"),
                                          ["sg-mem 服务端口是 31799", "今天中午吃了牛肉面"],
                                          "/home/dongasai/sg-mem")
        self.assertEqual(len(vectors[0]), 512)
        self.assertAlmostEqual(sum(v * v for v in vectors[0]), 1.0, places=5)
        related = local_embed.embed_texts(self._cfg("bge-small-zh-v1.5"),
                                          ["31799 端口是 sg-mem 的记忆服务"], "/home/dongasai/sg-mem")[0]
        cos_related = sum(a * b for a, b in zip(vectors[0], related))
        cos_unrelated = sum(a * b for a, b in zip(vectors[0], vectors[1]))
        self.assertGreater(cos_related, cos_unrelated)

    def test_search_hybrid_with_local_vectors(self) -> None:
        model = local_embed.get_model("bge-small-zh-v1.5")
        if not local_embed.installed(model, REAL_MODELS):
            self.skipTest("bge-small-zh-v1.5 未下载")
        with tempfile.TemporaryDirectory() as tmp:
            data = os.path.join(tmp, "data")
            memory_store.ensure_space_layout(data)
            memory_store.ensure_member_layout(data, "u1")
            libraries = [{"prefix": "user/u1", "base": memory_store.member_dir(data, "u1"),
                          "layer": "self", "author": "u1"},
                         {"prefix": "public", "base": memory_store.public_dir(data),
                          "layer": "space", "author": None}]
            memory_store.write_entry(data, {
                "type": "note", "title": "sg-mem 服务端口",
                "content": "sg-mem 监听 31799 端口，绑定 192.168.4.107，供客户端与后台访问。",
                "tags": ["部署", "端口"]}, layer="self", author="u1")
            memory_store.write_entry(data, {
                "type": "note", "title": "午餐记录",
                "content": "今天中午吃了牛肉面，味道一般，下次换一家。",
                "tags": ["生活"]}, layer="self", author="u1")
            cfg = self._cfg("bge-small-zh-v1.5")
            vectors = os.path.join(tmp, "vectors.json")
            result = search_store.search(data, {"query": "记忆服务用哪个端口"}, cfg,
                                         libraries, vectors_path=vectors)
            self.assertTrue(result["ok"])
            self.assertEqual(result["mode"], "hybrid")
            self.assertIn("31799", result["results"][0]["uri"] + str(result["results"][0].get("snippet")))
            self.assertTrue(os.path.isfile(vectors))
            again = search_store.search(data, {"query": "记忆服务用哪个端口"}, cfg,
                                        libraries, vectors_path=vectors)
            self.assertEqual(again["mode"], "hybrid")

    def test_jina_zh_dims(self) -> None:
        model = local_embed.get_model("jina-embeddings-v2-base-zh")
        if not local_embed.installed(model, REAL_MODELS):
            self.skipTest("jina 模型未下载")
        vectors = local_embed.embed_texts(self._cfg(model["id"]), ["中文长上下文模型"], "/home/dongasai/sg-mem")
        self.assertEqual(len(vectors[0]), 768)


if __name__ == "__main__":
    unittest.main()
