"""Diagnose saved MADLAD translations or controlled fixtures without retranslation."""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
from dataclasses import asdict
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import sys
import time

from app.nlp.translation_quality import QualityProfile, TranslationQualityChecker
from scripts.evaluate_translation_quality import EvaluationError, installed_version, pair, read_run
from scripts.literary_corpus import DEFAULT_CORPUS, CorpusError, load_corpus

MODEL = "sentence-transformers/LaBSE"
REPORT_SCHEMA_VERSION = 1

# Small, original diagnostic fixtures, not a held-out quality benchmark.
_DEMO = (
    ("correct", "猫が眠っている。電車が駅に到着した。", "Кошка спит. Поезд прибыл на станцию.", ()),
    ("omission", "猫が眠っている。電車が駅に到着した。", "Кошка спит.", ("possible_omission",)),
    ("addition", "猫が眠っている。", "Кошка спит. Завтра состоятся выборы.", ("possible_addition",)),
    ("negation", "彼は来なかった。", "Он пришёл.", ("negation_marker_mismatch",)),
    ("number", "１５冊の本を買った。", "Я купил 50 книг.", ("numeric_mismatch",)),
    ("repeat", "猫が眠っている。", "Кошка спит. Кошка спит.", ("possible_repetition",)),
    ("copy", "猫が眠っている。", "猫が眠っている。", ("possible_source_copy",)),
    ("merge", "雨が降っていた。だから家にいた。", "Я остался дома, потому что шёл дождь.", ()),
)
_SEMANTIC_FLAGS = {"possible_omission", "possible_addition"}


def _paragraph(checker, source, translation, source_lang, target_lang, index, groups=None):
    return {"paragraph_index": index, "source": source, "translation": translation,
            **checker.check(source, translation, source_lang, target_lang, groups=groups)}


def diagnose_saved(run, checker):
    cases = []
    for case in run.cases:
        row = run.rows.get(case.case_id)
        status = row["status"] if row is not None else "not_run"
        paragraphs = []
        if status == "ok":
            paragraphs = [_paragraph(checker, source, target, case.source_lang, case.target_lang, i,
                                     row["paragraph_results"][i].get("groups"))
                          for i, (source, target) in enumerate(zip(case.source_paragraphs, row["translation_paragraphs"]))]
        cases.append({"case_id": case.case_id, "pair": pair(case), "tags": list(case.tags),
                      "translation_status": status, "selected_paragraphs": len(case.source_paragraphs),
                      "paragraphs": paragraphs})
    return cases


def diagnose_demo(checker, semantic_enabled):
    cases = []
    for id_, source, target, expected in _DEMO:
        paragraph = _paragraph(checker, source, target, "ja", "ru", 0)
        applicable = sorted(k for k in expected if semantic_enabled or k not in _SEMANTIC_FLAGS)
        detected = sorted({f["kind"] for f in paragraph["flags"]})
        cases.append({"case_id": f"demo-{id_}", "pair": "ja->ru", "translation_status": "ok",
                      "selected_paragraphs": 1, "paragraphs": [paragraph],
                      "fixture": {"expected": list(expected), "applicable_expected": applicable,
                                  "not_exercised": sorted(set(expected)-set(applicable)),
                                  "detected": detected, "missing_expected": sorted(set(applicable)-set(detected)),
                                  "unexpected": sorted(set(detected)-set(applicable))}})
    return cases


def summarize(cases):
    groups = defaultdict(list)
    for case in cases:
        groups[case["pair"]].append(case)
    pairs = {}
    for name, members in sorted(groups.items()):
        paragraphs = [p for c in members for p in c["paragraphs"]]
        statuses = Counter(p["status"] for p in paragraphs)
        signal_counts = Counter(f["kind"] for p in paragraphs for f in p["flags"])
        checks = defaultdict(Counter)
        for p in paragraphs:
            for check, record in p["checks"].items():
                checks[check][record["status"]] += 1
        pairs[name] = {
            "selected_cases": len(members), "translated_cases": sum(c["translation_status"] == "ok" for c in members),
            "failed_cases": sum(c["translation_status"] == "error" for c in members),
            "not_run_cases": sum(c["translation_status"] == "not_run" for c in members),
            "selected_paragraphs": sum(c["selected_paragraphs"] for c in members),
            "evaluated_paragraphs": len(paragraphs), "incomplete_paragraphs": statuses["incomplete"],
            "flagged_paragraphs": sum(bool(p["flags"]) for p in paragraphs),
            "no_flags_paragraphs": statuses["no_flags"],
            "signals": dict(sorted(signal_counts.items())),
            "checks": {k: dict(sorted(v.items())) for k, v in sorted(checks.items())},
        }
    incomplete = any(p["failed_cases"] or p["not_run_cases"] or p["incomplete_paragraphs"] for p in pairs.values())
    result = {"status": "incomplete" if incomplete else "ok", "by_pair": pairs}
    fixtures = [c["fixture"] for c in cases if "fixture" in c]
    if fixtures:
        result["demo"] = {"fixtures": len(fixtures),
                          "expected_signals_checked": sum(len(f["applicable_expected"]) for f in fixtures),
                          "expected_signals_detected": sum(len(f["applicable_expected"])-len(f["missing_expected"])
                                                           for f in fixtures),
                          "expected_signals_not_exercised": sum(len(f["not_exercised"]) for f in fixtures),
                          "fixtures_with_unexpected_signals": sum(bool(f["unexpected"]) for f in fixtures)}
    return result


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--input", type=Path, help="Existing evaluate_madlad JSONL")
    source.add_argument("--demo", action="store_true", help="Run original controlled diagnostic fixtures")
    parser.add_argument("--corpus", type=Path, default=DEFAULT_CORPUS)
    parser.add_argument("--output", type=Path, required=True, help="New JSON report; never overwrite")
    parser.add_argument("--semantic", action="store_true", help="Enable local LaBSE coverage diagnostics")
    parser.add_argument("--allow-download", action="store_true", help="Permit missing LaBSE model files to download")
    parser.add_argument("--threshold", type=float, default=QualityProfile().similarity_threshold)
    parser.add_argument("--batch-size", type=int, default=8)
    args = parser.parse_args(argv)
    if args.allow_download and not args.semantic:
        parser.error("--allow-download requires --semantic")
    if not 1 <= args.batch_size <= 32:
        parser.error("--batch-size must be 1..32")
    try:
        profile = QualityProfile(similarity_threshold=args.threshold)
        if args.output.exists():
            raise EvaluationError(f"Output already exists: {args.output}")
        corpus = load_corpus(args.corpus) if args.input else None
        run = read_run(args.input, corpus) if args.input else None
    except (CorpusError, EvaluationError, ValueError, OSError) as exc:
        parser.error(str(exc))
    started = time.perf_counter()
    provider = None
    if args.semantic:
        os.environ["HF_HUB_DISABLE_TELEMETRY"] = "1"
        if not args.allow_download:
            os.environ["HF_HUB_OFFLINE"] = "1"
            os.environ["TRANSFORMERS_OFFLINE"] = "1"
        from app.nlp.alignment.labse import LabseEmbeddingProvider
        provider = LabseEmbeddingProvider(MODEL, device="cpu", batch_size=args.batch_size,
                                          local_files_only=not args.allow_download)
    checker = TranslationQualityChecker(provider, profile)
    cases = diagnose_saved(run, checker) if run is not None else diagnose_demo(checker, args.semantic)
    summary = summarize(cases)
    report = {
        "report_schema_version": REPORT_SCHEMA_VERSION,
        "evaluated_at": datetime.now(timezone.utc).isoformat(),
        "mode": "saved_run" if run else "controlled_demo_v1",
        "corpus": corpus.metadata() if corpus else None,
        "input_sha256": run.sha256 if run else None,
        "translation_run_header": run.header if run else None,
        "translation_summary": run.summary if run else None,
        "policy": {"profile": asdict(profile), "unit": "paragraph", "offset_encoding": "unicode_codepoint",
                   "semantics": {"enabled": args.semantic, "model": MODEL if args.semantic else None,
                                 "device": "cpu" if args.semantic else None,
                                 "batch_size": args.batch_size if args.semantic else None,
                                 "local_files_only": not args.allow_download if args.semantic else None,
                                 "sentence_transformers_version": installed_version("sentence-transformers") if args.semantic else None,
                                 "torch_version": installed_version("torch") if args.semantic else None},
                   "signals_are_review_candidates": True, "uses_reference_translation": False},
        "cases": cases, "summary": summary, "elapsed_seconds": time.perf_counter() - started,
    }
    try:
        with args.output.open("x", encoding="utf-8", newline="\n") as file:
            json.dump(report, file, ensure_ascii=False, indent=2, allow_nan=False)
            file.write("\n")
    except OSError as exc:
        parser.error(f"Cannot write report: {exc}")
    print(json.dumps({**summary, "output": str(args.output)}, ensure_ascii=False, indent=2))
    return 0 if summary["status"] == "ok" else 1


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    sys.exit(main())
