"""运行观测：LLM/嵌入日志、在途计数、汇总、队列快照与 admin API。"""

from __future__ import annotations

import json
import os
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import unittest

from server.integrations import embeddings
from server.integrations import llm
from server.repositories import db
from server.repositories import observability
from server.tests.support import bootstrap_client


class _StubLLM(BaseHTTPRequestHandler):
    status = 200

    def log_message(self, *_args):  # noqa: A003
        pass

    def do_POST(self):  # noqa: N802
        length = int(self.headers.get("content-length") or 0)
        self.rfile.read(length)
        if self.status != 200:
            data = json.dumps({"error": "boom"}).encode("utf-8")
            self.send_response(self.status)
            self.send_header("content-type", "application/json")
            self.send_header("content-length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
            return
        payload = {"choices": [{"message": {"content": "ok"}}],
                   "usage": {"prompt_tokens": 10, "completion_tokens": 3}}
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(200)
        self.send_header("content-type", "application/json")
        self.send_header("content-length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


class ObservabilityUnitTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.data = os.path.join(self.tmp.name, "data")
        os.makedirs(self.data, exist_ok=True)
        db.init_db(self.data)
        observability.configure(self.data)
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), _StubLLM)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.base = f"http://127.0.0.1:{self.server.server_address[1]}/v1"

    def tearDown(self) -> None:
        self.server.shutdown()
        observability.configure("")
        self.tmp.cleanup()

    def test_llm_call_stores_token_usage(self) -> None:
        llm.chat({"baseURL": self.base, "model": "m"}, [{"role": "user", "content": "hi"}],
                 timeout=5)
        rows = observability.list_llm_calls(self.data)
        self.assertEqual(rows[0]["promptTokens"], 10)
        self.assertEqual(rows[0]["completionTokens"], 3)

    def test_record_and_list_llm_calls(self) -> None:
        config = {"model": "m1", "baseURL": "http://x/v1",
                  "params": {"temperature": 0.7}}
        observability.record_llm_call(config=config, scope="distill", status="ok",
                                      duration_ms=12, prompt_chars=10,
                                      output_chars=3, space_dir="/data/spaces/s1")
        observability.record_llm_call(config=config, scope="agent", status="error",
                                      http_status=500, duration_ms=30,
                                      error="LLM 接口 500：boom")
        rows = observability.list_llm_calls(self.data)
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[0]["scope"], "agent")
        self.assertEqual(rows[0]["httpStatus"], 500)
        self.assertEqual(rows[0]["status"], "error")
        self.assertEqual(rows[1]["spaceId"], "s1")
        self.assertEqual(rows[1]["params"], {"temperature": 0.7})
        errors = observability.list_llm_calls(self.data, status="error")
        self.assertEqual(len(errors), 1)
        self.assertEqual(observability.list_llm_calls(self.data, space_id="s1")[0]["scope"],
                         "distill")

    def test_record_and_list_embed_calls(self) -> None:
        observability.record_embed_call(config={"model": "bge-m3"}, scope="search",
                                        kind="local", status="ok", duration_ms=8,
                                        inputs=2, chars=12, dims=1024,
                                        space_dir="/data/spaces/s2",
                                        texts=["hello", "记忆文本"])
        rows = observability.list_embed_calls(self.data)
        self.assertEqual(rows[0]["kind"], "local")
        self.assertEqual(rows[0]["dims"], 1024)
        self.assertEqual(rows[0]["spaceId"], "s2")
        self.assertTrue(rows[0]["hasPayload"])
        detail = observability.get_embed_call(self.data, rows[0]["id"])
        self.assertEqual(detail["request"]["texts"], ["hello", "记忆文本"])
        self.assertEqual(detail["request"]["model"], "bge-m3")
        self.assertEqual(detail["response"]["dims"], 1024)

    def test_summary_counts(self) -> None:
        for status in ("ok", "ok", "error"):
            observability.record_llm_call(config={"model": "m"}, scope="llm",
                                          status=status, duration_ms=10)
        observability.record_embed_call(config={"model": "e"}, scope="search",
                                        kind="remote", status="ok", duration_ms=5,
                                        inputs=1, chars=3, dims=8)
        result = observability.summary(self.data)
        self.assertEqual(result["llm"]["total"], 3)
        self.assertEqual(result["llm"]["errors"], 1)
        self.assertEqual(result["llm"]["avgMs"], 10)
        self.assertEqual(result["embed"]["total"], 1)

    def test_inflight_tracking(self) -> None:
        self.assertEqual(observability.inflight().get("llm", 0), 0)
        with observability.track("llm"):
            self.assertEqual(observability.inflight()["llm"], 1)
        self.assertEqual(observability.inflight()["llm"], 0)

    def test_next_cron_run(self) -> None:
        self.assertIsNone(observability.next_cron_run(""))
        value = observability.next_cron_run("*/5 * * * *")
        self.assertIsNotNone(value)
        self.assertTrue(value.endswith(("0", "5")))

    def test_llm_call_stores_request_and_response_payloads(self) -> None:
        config = {"baseURL": self.base, "model": "m", "maxTokens": 16}
        llm.chat(config, [{"role": "system", "content": "sys"},
                          {"role": "user", "content": "你好"}], timeout=5)
        rows = observability.list_llm_calls(self.data)
        self.assertEqual(len(rows), 1)
        self.assertTrue(rows[0]["hasPayload"])
        detail = observability.get_llm_call(self.data, rows[0]["id"])
        self.assertIsNotNone(detail)
        self.assertEqual(detail["request"]["messages"][1]["content"], "你好")
        self.assertEqual(detail["response"]["content"], "ok")
        self.assertIsNone(observability.get_llm_call(self.data, 999999))

    def test_llm_chat_logs_success_and_failure(self) -> None:
        config = {"baseURL": self.base, "model": "m", "maxTokens": 16,
                  "params": {"top_p": 0.9}}
        llm.chat(config, [{"role": "user", "content": "hi"}], scope="agent",
                 space_dir="/data/spaces/s3")
        rows = observability.list_llm_calls(self.data)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["status"], "ok")
        self.assertEqual(rows[0]["scope"], "agent")
        self.assertEqual(rows[0]["spaceId"], "s3")
        self.assertEqual(rows[0]["outputChars"], 2)

        _StubLLM.status = 500
        try:
            with self.assertRaises(RuntimeError):
                llm.chat(config, [{"role": "user", "content": "hi"}], scope="decision")
        finally:
            _StubLLM.status = 200
        rows = observability.list_llm_calls(self.data, status="error")
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["httpStatus"], 500)
        self.assertIn("500", rows[0]["error"] or "")

    def test_embed_logs_failure(self) -> None:
        with self.assertRaises(RuntimeError):
            embeddings.embed_texts({"provider": "local", "model": "no-such-model"},
                                   ["hello"], self.data)
        rows = observability.list_embed_calls(self.data, status="error")
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["kind"], "local")
        self.assertIn("no-such-model", rows[0]["error"] or "")

    def test_queue_snapshot_shape(self) -> None:
        snapshot = observability.queue_snapshot({"data_dir": self.data})
        self.assertIn("scheduler", snapshot)
        self.assertIn("inflight", snapshot)
        self.assertIsInstance(snapshot["spaces"], list)


class ObservabilityApiTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.config, self.client, self.admin, self.space_id = bootstrap_client(self.tmp.name)
        self.client.__enter__()

    def tearDown(self) -> None:
        self.client.__exit__(None, None, None)
        observability.configure("")
        self.tmp.cleanup()

    def test_endpoints(self) -> None:
        data_root = self.config["data_dir"]
        observability.record_llm_call(config={"model": "m"}, scope="distill",
                                      status="ok", duration_ms=9,
                                      space_id=self.space_id)
        observability.record_embed_call(config={"model": "e"}, scope="search",
                                        kind="local", status="ok", duration_ms=4,
                                        inputs=2, chars=20, dims=512)

        summary = self.client.get("/admin/api/observability/summary").json()
        self.assertTrue(summary["ok"])
        self.assertEqual(summary["llm"]["total"], 1)
        self.assertEqual(summary["embed"]["total"], 1)

        calls = self.client.get("/admin/api/observability/llm",
                                params={"scope": "distill"}).json()
        self.assertEqual(len(calls["calls"]), 1)
        self.assertEqual(calls["calls"][0]["spaceId"], self.space_id)

        embeds = self.client.get("/admin/api/observability/embed").json()
        self.assertEqual(embeds["calls"][0]["dims"], 512)
        embed_detail = self.client.get(
            f"/admin/api/observability/embed/{embeds['calls'][0]['id']}").json()
        self.assertTrue(embed_detail["ok"])
        self.assertIn("response", embed_detail["call"])

        queues = self.client.get("/admin/api/observability/queues").json()
        self.assertTrue(queues["ok"])
        self.assertIn("scheduler", queues)
        self.assertIn("downloads", queues)


if __name__ == "__main__":
    unittest.main()
