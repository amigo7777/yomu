import argparse
from collections import Counter
import json
from pathlib import Path
import tempfile
from threading import Lock, Thread
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import unittest
from unittest.mock import patch

from scripts import load_test as load


class LoadMetricsTests(unittest.TestCase):
    def test_nearest_rank_and_error_accounting(self):
        rows = [load.Sample("books", .01, 200, "ok"), load.Sample("books", .025, 200, "ok"),
                load.Sample("books", .12, 503, "inference_busy"), load.Sample("books", .4, None, "timeout")]
        metrics = load.summarize(rows, 2)
        self.assertEqual(metrics["succeeded"], 2)
        self.assertEqual(metrics["error_rate"], .5)
        self.assertEqual(metrics["requests_per_second"], 2)
        self.assertEqual(metrics["successful_requests_per_second"], 1)
        self.assertEqual(metrics["latency_ms_all"], {"p50": 25, "p95": 400, "p99": 400})
        self.assertEqual(metrics["latency_ms_success"], {"p50": 10, "p95": 25, "p99": 25})
        self.assertEqual(metrics["http_statuses"], {"200": 2, "503": 1, "none": 1})
        self.assertIsNone(load.summarize([], 1)["latency_ms_success"]["p95"])

    def test_bounded_and_isolated_args(self):
        with tempfile.TemporaryDirectory() as d:
            output = str(Path(d) / "report.json")
            base = ["--output", output, "--confirm-isolated"]
            self.assertEqual(load.parse_args(base).users, [1, 5, 10])
            with patch.dict("os.environ", {"YOMU_LOAD_CI": "0"}):
                for args in [
                    ["--base-url", "http://127.0.0.1:8080"],
                    ["--base-url", "https://example.test"], ["--users", "1,1"],
                    ["--users", "51"], ["--iterations", "0"], ["--timeout", "nan"],
                    ["--profile", "translation-cached"], ["--max-error-rate", "nan"],
                    ["--profile", "translation-unique", "--allow-inference", "--users", "9"],
                    ["--profile", "translation-unique", "--allow-inference", "--users", "8", "--iterations", "5"],
                ]:
                    with self.subTest(args=args), self.assertRaises(SystemExit):
                        load.parse_args(base + args)
            with self.assertRaises(SystemExit):
                load.parse_args(["--output", output])
            Path(output).touch()
            with self.assertRaises(SystemExit):
                load.parse_args(base)

    def test_unique_translation_inputs_across_phases_and_runs(self):
        texts = {load.translation_text(run, p, r, i)
                 for run in ("123", "124") for p in range(3) for r in range(3) for i in range(2)}
        self.assertEqual(len(texts), 36)
        self.assertNotIn(load.translation_text("123", "warmup", 0, 0), texts)


class FixtureServer(BaseHTTPRequestHandler):
    """Real loopback HTTP client exercise; no database, no model."""
    protocol_version = "HTTP/1.1"

    def log_message(self, *_):
        pass

    def do_GET(self):
        self.respond()

    def do_POST(self):
        self.respond()

    def do_PUT(self):
        self.respond()

    def respond(self):
        raw = self.rfile.read(int(self.headers.get("Content-Length", 0)))
        self.server.calls.append(self.path)
        auth = self.headers.get("Authorization", "").removeprefix("Bearer ")
        body = json.loads(raw) if raw and self.headers.get("Content-Type") == "application/json" else {}
        status = 200
        path = self.path.removeprefix("/api")
        if path == "/health":
            value = {"ok": True}
        elif path in ("/auth/register", "/auth/login"):
            token = body["email"]
            value = {"token": token}
        elif path == "/auth/me":
            value = {"email": auth}
        elif path == "/books" and self.command == "POST":
            self.assert_fixture(raw)
            with self.server.lock:
                book_id = len(self.server.books) + 1
                self.server.books[auth] = {"id": book_id, "lang": "ja", "visibility": "private",
                                           "status": "ready", "paragraphs_count": 24, "is_owner": True}
            value = self.server.books[auth]
        elif path == "/books":
            value = [self.server.books[auth]]
        elif path == f"/books/{self.server.books.get(auth, {}).get('id')}":
            value = self.server.books[auth]
        elif "/paragraphs?" in path:
            offset = int(path.split("offset=")[1].split("&")[0])
            value = [{"idx": i, "text": load.PARAGRAPHS[i], "tokens": [{"s": "本"}]}
                     for i in range(offset, offset + 5)]
        elif path == "/vocab":
            value = {"word": body["word"]}
        elif path == "/vocab/keys?lang=ja":
            value = [{"word": word, "target_lang": "ru"} for word in load.WORDS]
        elif path.startswith("/statistics/books/"):
            self.server.positions[auth] = body["paragraph"]
            value = body
        elif path == "/statistics?lang=ja&days=7":
            value = {"saved": 3, "days": [{}] * 7,
                     "books": [{"id": self.server.books[auth]["id"],
                                "paragraph": self.server.positions[auth]}]}
        elif path == "/translate":
            self.server.translations.append(body["text"])
            value = {"source": "madlad", "source_lang": "ja", "target_lang": "ru", "translation": "Книга."}
        elif path == "/busy":
            status, value = 503, {"detail": "Model is busy; please retry"}
        elif path == "/unavailable":
            status, value = 503, {"detail": "not a queue rejection"}
        elif path == "/wrong":
            value = {"wrong": True}
        else:
            status, value = 404, {}
        data = json.dumps(value, ensure_ascii=False).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def assert_fixture(self, raw):
        assert load.PARAGRAPHS[0].encode() in raw


class LoadHTTPTests(unittest.TestCase):
    def setUp(self):
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), FixtureServer)
        self.server.books, self.server.positions = {}, {}
        self.server.calls, self.server.translations = [], []
        self.server.lock = Lock()
        self.thread = Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.base = f"http://127.0.0.1:{self.server.server_port}"

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join()

    def args(self, profile):
        return argparse.Namespace(base_url=self.base, profile=profile, users=[1, 2], iterations=2,
                                  timeout=3, max_error_rate=0)

    def test_reader_real_http_separate_accounts_and_phase_totals(self):
        report = load.experiment(self.args("reader"))
        self.assertEqual(report["status"], "ok", report)
        self.assertEqual(len(self.server.books), 2)
        self.assertEqual([p["requests"] for p in report["phases"]], [12, 24])
        self.assertTrue(all(p["failed"] == 0 for p in report["phases"]))
        self.assertEqual(Counter(self.server.calls)["/api/vocab"], 6)
        self.assertEqual(self.server.translations, [])
        serialized = json.dumps(report)
        self.assertNotIn("@example.test", serialized)
        self.assertNotIn("token", serialized)

    def test_cached_and_unique_profiles(self):
        for profile in ("translation-cached", "translation-unique"):
            with self.subTest(profile=profile):
                self.server.translations.clear()
                report = load.experiment(self.args(profile))
                self.assertEqual(report["status"], "ok", report)
                self.assertEqual(report["warmup"]["succeeded"], 1)
                self.assertEqual(len(self.server.translations), 7)
                self.assertEqual(len(set(self.server.translations)), 1 if profile.endswith("cached") else 7)

    def test_client_distinguishes_busy_unavailable_and_invalid_success(self):
        client = load.Client(self.base, 3)
        try:
            self.assertEqual(client.request("t", "/busy")[0].outcome, "inference_busy")
            self.assertEqual(client.request("t", "/unavailable")[0].outcome, "http_503")
            self.assertEqual(client.request("t", "/wrong", valid=lambda p: p["ok"])[0].outcome, "invalid_response")
        finally:
            client.close()

    def test_error_gate_vs_diagnostic_report(self):
        args = self.args("translation-unique")
        good = load.Sample("translate", .01, 200, "ok")
        failure = load.Sample("translate", .01, 503, "inference_busy")
        for threshold, status, passed in ((0, "failed", False), (None, "completed", None)):
            args.max_error_rate = threshold
            with patch.object(load, "translation_request", side_effect=[
                (good, {"translation": "ok"}), *[(failure, None)] * 6
            ]):
                report = load.experiment(args)
            self.assertEqual(report["status"], status)
            self.assertEqual([p["passed"] for p in report["phases"]], [passed, passed])
            self.assertEqual([p["failed"] for p in report["phases"]], [2, 4])

    def test_setup_failure_yields_no_load(self):
        with patch.object(load, "prepare_reader", side_effect=load.SetupError("fixture failed")):
            report = load.experiment(self.args("reader"))
        self.assertEqual(report["status"], "setup_failed")
        self.assertFalse(report["phases"])

    def test_transport_stop_does_not_schedule_more_phases(self):
        args = self.args("translation-unique")
        good = load.Sample("translate", .01, 200, "ok")
        failure = load.Sample("translate", .01, None, "timeout")
        with patch.object(load, "translation_request", side_effect=[(good, {"translation": "ok"}), (failure, None)]):
            report = load.experiment(args)
        self.assertEqual(report["status"], "failed")
        self.assertEqual(len(report["phases"]), 1)
        self.assertTrue(report["phases"][0]["incomplete"])


if __name__ == "__main__":
    unittest.main()
