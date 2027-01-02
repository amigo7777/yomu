"""Bounded HTTP load experiment for the disposable Yomu test stack (stdlib only)."""
import argparse
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import datetime, timezone
from http.client import HTTPConnection, HTTPException
import json
import math
import os
from pathlib import Path
import secrets
from threading import Barrier, Event
from time import perf_counter, sleep
from urllib.parse import urlsplit

PROFILES = ("reader", "translation-cached", "translation-unique")
PARAGRAPHS = tuple(
    f"図書館で本を読みました。窓の外には静かな庭があります。第{i + 1}章。"
    for i in range(24)
)
WORDS = {"本": "книга", "図書館": "библиотека", "庭": "сад"}
MAX_BODY = 4 * 1024 * 1024


@dataclass(frozen=True)
class Sample:
    operation: str
    seconds: float
    status: int | None
    outcome: str


@dataclass(frozen=True)
class Reader:
    token: str
    book_id: int | None = None


class SetupError(RuntimeError):
    pass


def percentile(values, p):
    """Nearest rank, including small samples. No interpolation."""
    return sorted(values)[math.ceil(p * len(values)) - 1] if values else None


def summarize(samples, elapsed):
    successful = [s for s in samples if s.outcome == "ok"]

    def latency(rows):
        ms = [s.seconds * 1000 for s in rows]
        return {f"p{p}": round(percentile(ms, p / 100), 3) if ms else None
                for p in (50, 95, 99)}

    return {
        "requests": len(samples),
        "succeeded": len(successful),
        "failed": len(samples) - len(successful),
        "error_rate": (len(samples) - len(successful)) / len(samples) if samples else None,
        "requests_per_second": round(len(samples) / elapsed, 3) if elapsed else None,
        "successful_requests_per_second": round(len(successful) / elapsed, 3) if elapsed else None,
        "http_statuses": dict(sorted(Counter(str(s.status) if s.status is not None else "none"
                                              for s in samples).items())),
        "outcomes": dict(sorted(Counter(s.outcome for s in samples).items())),
        "latency_ms_all": latency(samples),
        "latency_ms_success": latency(successful),
    }


class Client:
    """One HTTP connection per virtual reader; no retries, redirects or proxies."""

    def __init__(self, base_url, timeout):
        parts = urlsplit(base_url)
        self.conn = HTTPConnection(parts.hostname, parts.port, timeout=timeout)

    def close(self):
        self.conn.close()

    def request(self, operation, path, *, token=None, method="GET", body=None,
                content_type="application/json", valid=lambda _: True):
        start = perf_counter()
        status = None
        payload = None
        headers = {"Accept": "application/json"}
        if token:
            headers["Authorization"] = "Bearer " + token
        if body is not None:
            headers["Content-Type"] = content_type
            if not isinstance(body, bytes):
                body = json.dumps(body, ensure_ascii=False).encode("utf-8")
        try:
            self.conn.request(method, "/api" + path, body=body, headers=headers)
            response = self.conn.getresponse()
            status = response.status
            data = response.read(MAX_BODY + 1)
            if len(data) > MAX_BODY:
                self.conn.close()
                outcome = "response_too_large"
            else:
                try:
                    payload = json.loads(data)
                except (ValueError, UnicodeError):
                    payload = None
                if status != 200:
                    detail = payload.get("detail") if isinstance(payload, dict) else None
                    if status == 429:
                        outcome = "rate_limited"
                    elif status == 503 and detail in (
                        "Model is busy; please retry", "Model queue wait timed out; please retry",
                        "Too many concurrent translation requests; please retry",
                        "Translation wait timed out; please retry",
                    ):
                        outcome = "inference_busy"
                    else:
                        outcome = f"http_{status}"
                else:
                    try:
                        outcome = "ok" if payload is not None and valid(payload) else "invalid_response"
                    except (KeyError, TypeError, AttributeError, IndexError, ValueError):
                        outcome = "invalid_response"
        except TimeoutError:
            self.conn.close()
            outcome = "timeout"
        except (OSError, HTTPException):
            self.conn.close()
            outcome = "transport_error"
        return Sample(operation, perf_counter() - start, status, outcome), payload

    def setup(self, operation, path, **kwargs):
        sample, payload = self.request(operation, path, **kwargs)
        if sample.outcome != "ok":
            raise SetupError(f"{operation}: {sample.outcome}")
        return payload


def is_book(payload, book_id=None):
    return (isinstance(payload, dict) and type(payload.get("id")) is int
            and (book_id is None or payload["id"] == book_id)
            and payload.get("lang") == "ja" and payload.get("is_owner") is True
            and payload.get("visibility") == "private"
            and payload.get("status") in ("pending", "processing", "ready", "failed")
            and type(payload.get("paragraphs_count")) is int)


def prepare_reader(client, run_id, index, profile):
    credentials = {"email": f"load-{run_id}-{index}@example.test",
                   "password": secrets.token_hex(24)}
    valid_token = lambda p: isinstance(p, dict) and isinstance(p.get("token"), str) and bool(p["token"])
    client.setup("register", "/auth/register", method="POST", body=credentials, valid=valid_token)
    token = client.setup("login", "/auth/login", method="POST", body=credentials, valid=valid_token)["token"]
    client.setup("me", "/auth/me", token=token,
                 valid=lambda p: p["email"] == credentials["email"])
    if profile != "reader":
        return Reader(token)
    boundary = "yomu-" + secrets.token_hex(12)
    parts = [
        f'--{boundary}\r\nContent-Disposition: form-data; name="lang"\r\n\r\nja\r\n',
        f'--{boundary}\r\nContent-Disposition: form-data; name="title"\r\n\r\nLoad fixture {run_id}-{index}\r\n',
        f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="fixture.txt"\r\n'
        'Content-Type: text/plain; charset=utf-8\r\n\r\n',
        "\n".join(PARAGRAPHS), f"\r\n--{boundary}--\r\n",
    ]
    book = client.setup("upload", "/books", token=token, method="POST",
                        body="".join(parts).encode(), content_type=f"multipart/form-data; boundary={boundary}",
                        valid=is_book)
    book_id = book["id"]
    deadline = perf_counter() + 120
    while perf_counter() < deadline:
        book = client.setup("book_ready", f"/books/{book_id}", token=token,
                            valid=lambda p: is_book(p, book_id))
        if book["status"] == "ready":
            if book["paragraphs_count"] != len(PARAGRAPHS):
                raise SetupError("fixture paragraph count mismatch")
            break
        if book["status"] == "failed":
            raise SetupError("worker failed to process fixture")
        sleep(0.5)
    else:
        raise SetupError("worker readiness timeout")
    for word, translation in WORDS.items():
        client.setup("seed_vocab", "/vocab", token=token, method="POST",
                     body={"lang": "ja", "word": word, "surface": word, "translation": translation,
                           "target_lang": "ru", "translation_lang": "ru", "book_id": book_id,
                           "source": "load_fixture", "trust": "curated"},
                     valid=lambda p: p["word"] == word)
    return Reader(token, book_id)


def reader_iteration(client, reader, iteration):
    book = reader.book_id
    offset = iteration % (len(PARAGRAPHS) - 5 + 1)
    token = reader.token
    operations = [
        ("books", "/books", "GET", None,
         lambda p: isinstance(p, list) and any(is_book(x, book) for x in p)),
        ("book", f"/books/{book}", "GET", None,
         lambda p: is_book(p, book) and p["status"] == "ready" and p["paragraphs_count"] == len(PARAGRAPHS)),
        ("paragraphs", f"/books/{book}/paragraphs?offset={offset}&limit=5", "GET", None,
         lambda p: isinstance(p, list) and len(p) == 5 and all(
             row["idx"] == offset + j and row["text"] == PARAGRAPHS[offset + j]
             and isinstance(row["tokens"], list) and bool(row["tokens"]) for j, row in enumerate(p))),
        ("vocab_keys", "/vocab/keys?lang=ja", "GET", None,
         lambda p: isinstance(p, list) and {(x["word"], x["target_lang"]) for x in p}
         == {(w, "ru") for w in WORDS}),
        ("reading_position", f"/statistics/books/{book}", "PUT", {"paragraph": offset + 1},
         lambda p: p["paragraph"] == offset + 1),
        ("statistics", "/statistics?lang=ja&days=7", "GET", None,
         lambda p: p["saved"] == len(WORDS) and len(p["days"]) == 7
         and any(x["id"] == book and x["paragraph"] == offset + 1 for x in p["books"])),
    ]
    return [client.request(name, path, token=token, method=method, body=body, valid=valid)[0]
            for name, path, method, body, valid in operations]


def translation_text(run_id, phase, reader, iteration):
    # Unique canonical input per call/run, not a bypass of the real cache.
    run_number = int(run_id, 16)
    return f"図書館で本を読みました。受付番号は{run_number}-{phase}-{reader}-{iteration}です。"


def translation_request(client, reader, text, expected=None):
    def valid(p):
        return (p["source"] == "madlad" and p["source_lang"] == "ja" and p["target_lang"] == "ru"
                and isinstance(p["translation"], str) and bool(p["translation"].strip())
                and (expected is None or p["translation"] == expected))
    return client.request("translate", "/translate", token=reader.token, method="POST",
                          body={"text": text, "lang": "ja", "target_lang": "ru", "explain": False}, valid=valid)


def run_phase(args, phase_index, users, readers, run_id, warm_text, warm_translation):
    barrier = Barrier(users + 1)
    stopped = Event()

    def worker(i):
        client = Client(args.base_url, args.timeout)
        results = []
        try:
            barrier.wait(timeout=30)
            for iteration in range(args.iterations):
                if stopped.is_set():
                    break
                if args.profile == "reader":
                    results.extend(reader_iteration(client, readers[i], iteration))
                else:
                    text = warm_text if args.profile == "translation-cached" else translation_text(
                        run_id, phase_index, i, iteration)
                    sample, _ = translation_request(client, readers[i], text,
                                                    warm_translation if args.profile == "translation-cached" else None)
                    results.append(sample)
                    # A timed-out inference may still be running server-side.
                    if sample.outcome in ("timeout", "transport_error", "http_504", "http_502"):
                        stopped.set()
            return results
        finally:
            client.close()

    with ThreadPoolExecutor(max_workers=users) as pool:
        futures = [pool.submit(worker, i) for i in range(users)]
        start = perf_counter()
        barrier.wait(timeout=30)
        samples = [s for future in futures for s in future.result()]
        elapsed = perf_counter() - start
    planned = users * args.iterations * (6 if args.profile == "reader" else 1)
    metrics = summarize(samples, elapsed)
    incomplete = len(samples) != planned
    accepted = (False if incomplete or stopped.is_set() else None if args.max_error_rate is None
                else metrics["error_rate"] is not None and metrics["error_rate"] <= args.max_error_rate)
    return {
        "users": users, "iterations_per_user": args.iterations, "planned_requests": planned,
        "elapsed_seconds": round(elapsed, 6), "incomplete": incomplete,
        "stopped_after_transport_failure": stopped.is_set(), "passed": accepted,
        **metrics,
        "operations": {op: summarize([s for s in samples if s.operation == op], elapsed)
                       for op in sorted({s.operation for s in samples})},
    }


def parse_users(value):
    try:
        users = [int(x) for x in value.split(",")]
    except ValueError as exc:
        raise argparse.ArgumentTypeError("Use comma-separated counts of virtual users") from exc
    if not 1 <= len(users) <= 8 or not all(1 <= u <= 50 for u in users) or users != sorted(set(users)):
        raise argparse.ArgumentTypeError("Use 1–8 strictly increasing counts, each 1–50")
    return users


def parse_args(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--base-url", default="http://127.0.0.1:18080")
    p.add_argument("--confirm-isolated", action="store_true", help="Confirm disposable test DB and storage")
    p.add_argument("--profile", choices=PROFILES, default="reader")
    p.add_argument("--users", type=parse_users)
    p.add_argument("--iterations", type=int)
    p.add_argument("--timeout", type=float)
    p.add_argument("--allow-inference", action="store_true")
    p.add_argument("--max-error-rate", type=float, help="Optional failure gate, fraction 0–1")
    p.add_argument("--output", type=Path, required=True, help="New JSON report; existing files are not overwritten")
    a = p.parse_args(argv)
    allowed = {"http://127.0.0.1:18080"}
    if os.environ.get("YOMU_LOAD_CI") == "1":
        allowed.add("http://127.0.0.1:8080")
    if a.base_url not in allowed or not a.confirm_isolated:
        p.error("Use the disposable load stack at 127.0.0.1:18080 and --confirm-isolated")
    inference = a.profile != "reader"
    if inference and not a.allow_inference:
        p.error("Translation profiles may load MADLAD and require --allow-inference")
    a.users = a.users if a.users is not None else ([1, 2, 4] if inference else [1, 5, 10])
    a.iterations = a.iterations if a.iterations is not None else (1 if inference else 20)
    a.timeout = a.timeout if a.timeout is not None else (300 if inference else 15)
    budget = sum(a.users) * a.iterations
    if not (1 <= a.iterations <= 200 and budget <= 5000 and 1 <= a.timeout <= 300):
        p.error("Bounded experiment: 1–200 iterations, <=5000 user-iterations, timeout 1–300s")
    if inference and (max(a.users) > 8 or budget > 32):
        p.error("Translation profiles allow at most 8 users and 32 measured requests in total")
    if a.max_error_rate is not None and not 0 <= a.max_error_rate <= 1:
        p.error("--max-error-rate must be between 0 and 1")
    if a.output.exists():
        p.error("Report already exists; choose a different --output")
    return a


def experiment(args):
    run_id = secrets.token_hex(6)
    report = {
        "schema_version": 1, "run_id": run_id, "started_at": datetime.now(timezone.utc).isoformat(),
        "profile": args.profile, "base_url": args.base_url, "user_counts": args.users,
        "iterations_per_user": args.iterations, "timeout_seconds": args.timeout,
        "max_error_rate": args.max_error_rate, "workload": "closed_loop_fixed_iterations",
        "fixture": {"version": 1, "source_lang": "ja", "target_lang": "ru",
                    "paragraphs_per_reader": len(PARAGRAPHS) if args.profile == "reader" else 0,
                    "saved_words_per_reader": len(WORDS) if args.profile == "reader" else 0},
        "setup_seconds": None, "warmup": None, "phases": [], "status": "setup_failed",
    }
    start = perf_counter()
    client = Client(args.base_url, min(args.timeout, 30))
    try:
        client.setup("health", "/health", valid=lambda p: p["ok"] is True)
        readers = [prepare_reader(client, run_id, i, args.profile) for i in range(max(args.users))]
    except SetupError as exc:
        report["setup_error"] = str(exc)
        return report
    finally:
        client.close()
        report["setup_seconds"] = round(perf_counter() - start, 6)

    warm_text = warm_translation = None
    if args.profile != "reader":
        warm_text = translation_text(run_id, "warmup", 0, 0)
        client = Client(args.base_url, args.timeout)
        try:
            warm_sample, payload = translation_request(client, readers[0], warm_text)
        finally:
            client.close()
        report["warmup"] = summarize([warm_sample], warm_sample.seconds)
        if warm_sample.outcome != "ok":
            report["status"] = "warmup_failed"
            return report
        warm_translation = payload["translation"]

    for i, users in enumerate(args.users):
        phase = run_phase(args, i, users, readers, run_id, warm_text, warm_translation)
        report["phases"].append(phase)
        if phase["stopped_after_transport_failure"]:
            break
    report["status"] = (("completed" if args.max_error_rate is None else "ok")
                        if len(report["phases"]) == len(args.users)
                        and all(p["passed"] is not False and not p["stopped_after_transport_failure"] for p in report["phases"])
                        else "failed")
    return report


def main(argv=None):
    args = parse_args(argv)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    # Reserve the destination before generating any load. Never overwrite another run.
    with args.output.open("x", encoding="utf-8") as file:
        report = experiment(args)
        json.dump(report, file, ensure_ascii=False, indent=2, allow_nan=False)
        file.write("\n")
    print(json.dumps({"status": report["status"], "output": str(args.output),
                      "setup_error": report.get("setup_error"), "warmup": report["warmup"],
                      "phases": [{k: p[k] for k in ("users", "requests", "succeeded", "failed",
                                  "requests_per_second", "latency_ms_success", "outcomes", "passed")}
                                 for p in report["phases"]]}, ensure_ascii=False, indent=2))
    return 0 if report["status"] in ("ok", "completed") else 1


if __name__ == "__main__":
    raise SystemExit(main())
