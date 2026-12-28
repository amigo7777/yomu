"""Score saved literary MADLAD runs; no translation, API, or database access.

BLEU and chrF use aligned paragraphs as segments. Optional COMET receives
the same paragraph triples. Incomplete pairs never receive aggregate scores.
"""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import datetime, timezone
import hashlib
from importlib.metadata import PackageNotFoundError, version
import json
import math
import os
from pathlib import Path
from statistics import mean
import sys
import time
from typing import Any

from scripts.literary_corpus import DEFAULT_CORPUS, CorpusError, LiteraryCase, LiteraryCorpus, load_corpus

SCORE_SCHEMA_VERSION = 1
RUN_SCHEMA_VERSION = 1
BLEU_TOKENIZERS = {"ja": "char", "ko": "char", "ru": "13a", "en": "13a"}
COMET_MODEL = "Unbabel/wmt22-comet-da"
# Fixed official model revision, not an arbitrary checkpoint from an input report.
COMET_REVISION = "371e9839ca4e213dde891b066cf3080f75ec7e72"


class EvaluationError(ValueError):
    """Invalid or incompatible input, or unavailable evaluation metric."""


def require(condition: bool, message: str) -> None:
    if not condition:
        raise EvaluationError(message)


def unique_object(items):
    result = {}
    for key, value in items:
        require(key not in result, f"Duplicate JSON key: {key}")
        result[key] = value
    return result


def reject_constant(value):
    raise EvaluationError(f"Nonfinite JSON constant: {value}")


def installed_version(package: str) -> str | None:
    try:
        return version(package)
    except PackageNotFoundError:
        return None


def number(value: Any) -> bool:
    try:
        return type(value) in (float, int) and math.isfinite(value)
    except OverflowError:
        return False


def exact_count(value: Any, expected: int) -> bool:
    return type(value) is int and value == expected


def pair(case: LiteraryCase) -> str:
    return f"{case.source_lang}->{case.target_lang}"


@dataclass(frozen=True)
class SavedRun:
    sha256: str
    header: dict
    model: dict | None
    summary: dict
    cases: tuple[LiteraryCase, ...]
    rows: dict[str, dict]


def _validate_windows(row: dict, case: LiteraryCase, config: dict, statuses: Counter, reasons: Counter):
    """Check declared joint provenance before treating slices as paragraph translations."""
    windows = row.get("paragraph_windows")
    require(isinstance(windows, list), "Missing paragraph windows")
    expected = [list(range(i, min(i + 2, len(case.source_paragraphs))))
                for i in range(0, len(case.source_paragraphs), 2)]
    require(len(windows) == len(expected), "Wrong window count")
    for window, indices in zip(windows, expected):
        require(isinstance(window, dict) and window.get("paragraph_indices") == indices
                and all(type(i) is int for i in window["paragraph_indices"]), "Wrong window indices")
        status, reason = window.get("status"), window.get("reason")
        require(status in (("independent",) if len(indices) == 1 else ("accepted", "fallback"))
                and isinstance(reason, str) and bool(reason), "Invalid window status")
        independent = window.get("independent_translations")
        require(isinstance(independent, list) and len(independent) == len(indices)
                and all(v is None or isinstance(v, str) and v.strip() for v in independent),
                "Invalid independent translation evidence")
        if status != "accepted":
            require(independent == [row["translation_paragraphs"][i] for i in indices],
                    "Fallback or independent translation mismatch")
        statuses[status] += 1
        if status == "fallback":
            reasons[reason] += 1
        if status != "accepted":
            continue
        joint = window.get("joint_translation")
        partition = window.get("partition")
        require(isinstance(joint, str) and isinstance(partition, dict)
                and partition.get("status") == "accepted"
                and type(window.get("input_tokens")) is int
                and 0 < window["input_tokens"] <= config["context_max_tokens"], "Invalid accepted window")
        profile = config["paragraph_window"].get("partition_profile")
        require(isinstance(profile, dict) and number(profile.get("min_similarity"))
                and 0 <= profile["min_similarity"] <= 1 and number(profile.get("min_margin"))
                and 0 < profile["min_margin"] <= 1, "Invalid partition thresholds")
        candidates, margin = partition.get("candidate_count"), partition.get("margin")
        require(type(candidates) is int and candidates >= 1
                and (margin is None if candidates == 1 else number(margin) and margin >= profile["min_margin"]),
                "Invalid partition margin")
        parts = partition.get("parts")
        checks = window.get("checks")
        require(isinstance(parts, list) and len(parts) == 2 and isinstance(checks, list) and len(checks) == 2,
                "Invalid partition or quality evidence")
        previous_end = 0
        for index, part, check in zip(indices, parts, checks):
            require(isinstance(part, dict), "Invalid target span")
            similarity, competing = part.get("similarity"), part.get("competing_similarity")
            require(number(similarity) and number(competing)
                    and profile["min_similarity"] <= similarity <= 1 and -1 <= competing <= 1
                    and similarity - competing >= profile["min_margin"], "Invalid accepted span similarity")
            start, end = part.get("start"), part.get("end")
            require(type(start) is int and type(end) is int and previous_end <= start < end <= len(joint)
                    and not joint[previous_end:start].strip()
                    and joint[start:end] == part.get("text") == row["translation_paragraphs"][index]
                    and row["paragraph_results"][index].get("groups") == [],
                    "Joint target slices do not cover the generated text")
            require(isinstance(check, dict) and check.get("status") == "no_flags" and check.get("flags") == []
                    and isinstance(check.get("checks"), dict)
                    and isinstance(check["checks"].get("semantic"), dict)
                    and check["checks"]["semantic"].get("status") == "completed", "Invalid window quality evidence")
            previous_end = end
        require(not joint[previous_end:].strip(), "Uncovered joint translation suffix")


def read_run(path: Path, corpus: LiteraryCorpus) -> SavedRun:
    """Check all rows against the actual versioned corpus before scoring."""
    try:
        raw = path.read_bytes()
        rows = [json.loads(line, object_pairs_hook=unique_object, parse_constant=reject_constant)
                for line in raw.decode("utf-8-sig").split("\n") if line.strip()]
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise EvaluationError(f"Cannot read run {path}: {exc}") from exc
    require(len(rows) >= 2 and all(isinstance(row, dict) for row in rows), "Missing or invalid run rows")
    header, summary = rows[0], rows[-1]
    require(header.get("type") == "run" and exact_count(header.get("run_schema_version"), RUN_SCHEMA_VERSION),
            "Unsupported run header")
    require(summary.get("type") == "summary", "Run is incomplete: missing final summary")
    mode = header.get("mode")
    require(header.get("provider") == "madlad" and mode in ("paragraph_independent", "paragraph_window_v1"),
            "Unsupported provider or run mode")
    require(all(header.get(k) == v for k, v in corpus.metadata().items()), "Corpus metadata or SHA-256 differs")
    config = header.get("configuration")
    require(isinstance(config, dict) and isinstance(config.get("model"), str) and bool(config["model"].strip()),
            "Missing model configuration")
    if mode == "paragraph_window_v1":
        window_config = config.get("paragraph_window")
        require(isinstance(window_config, dict) and exact_count(window_config.get("max_paragraphs"), 2)
                and window_config.get("overlap") is False and window_config.get("separator") == "\n\n"
                and window_config.get("requires_complete_generation") is True
                and window_config.get("execution") == "generate_joint_and_independent_then_release_madlad"
                and config.get("context_enabled") is True and type(config.get("context_max_tokens")) is int
                and 1 <= config["context_max_tokens"] <= 400, "Invalid paragraph-window configuration")

    require(config.get("split") in ("dev", "test") and "source_lang" in config and "target_lang" in config,
            "Missing run selection")
    require(all(config[k] is None or isinstance(config[k], str) for k in ("source_lang", "target_lang")),
            "Invalid language filters")
    cases = corpus.select(split=config["split"], source_lang=config["source_lang"], target_lang=config["target_lang"])
    if mode == "paragraph_window_v1":
        require(all(c.source_lang == "ja" and c.target_lang in ("ru", "en") for c in cases),
                "Unsupported paragraph-window language pair")
    ids = [c.case_id for c in cases]
    require(header.get("case_ids") == ids and exact_count(header.get("selected_cases"), len(cases)),
            "Selected case IDs/count differ from corpus filters")
    require(exact_count(summary.get("selected_cases"), len(cases)), "Summary selected_cases mismatch")
    for field in ("load_seconds", "elapsed_seconds"):
        require(number(summary.get(field)) and summary[field] >= 0, f"Invalid {field}")
    require(summary["load_seconds"] <= summary["elapsed_seconds"], "Invalid summary timing")
    status = summary.get("status")
    if status == "load_failed":
        require(len(rows) == 2 and all(exact_count(summary.get(k), v)
                for k, v in {"succeeded": 0, "failed": 0, "not_run": len(cases)}.items()),
                "Invalid load failure summary")
        return SavedRun(hashlib.sha256(raw).hexdigest(), header, None, summary, cases, {})

    require(status in ("ok", "completed_with_errors"), "Unknown run status")
    require(len(rows) == len(cases) + 3, "Missing or extra case/model rows")
    model = rows[1]
    require(model.get("type") == "model" and model.get("provider") == "madlad"
            and number(model.get("load_seconds")) and model["load_seconds"] == summary["load_seconds"],
            "Invalid model row")
    outcomes = {}
    window_statuses, fallback_reasons = Counter(), Counter()
    counts: dict[str, Counter] = defaultdict(Counter)
    for case, row in zip(cases, rows[2:-1]):
        require(row.get("type") == "case" and row.get("provider") == "madlad", "Invalid case row")
        require(all(row.get(k) == v for k, v in corpus.row(case).items()),
                f"Case metadata/text mismatch: {case.case_id}")
        require(number(row.get("elapsed_seconds")) and row["elapsed_seconds"] >= 0,
                f"Invalid case timing: {case.case_id}")
        counter = counts[pair(case)]
        counter["cases"] += 1
        if row.get("status") == "ok":
            paragraphs = row.get("translation_paragraphs")
            require(isinstance(paragraphs, list) and len(paragraphs) == len(case.source_paragraphs)
                    and all(isinstance(p, str) and p.strip() for p in paragraphs),
                    f"Missing translated paragraphs: {case.case_id}")
            require(row.get("translation") == "\n\n".join(paragraphs), f"Translation text mismatch: {case.case_id}")
            results = row.get("paragraph_results")
            require(isinstance(results, list) and len(results) == len(paragraphs)
                    and all(isinstance(r, dict) and exact_count(r.get("index"), i)
                            and r.get("translation") == p for i, (r, p) in enumerate(zip(results, paragraphs))),
                    f"Paragraph results mismatch: {case.case_id}")
            if mode == "paragraph_window_v1":
                _validate_windows(row, case, config, window_statuses, fallback_reasons)
            counter["succeeded"] += 1
        else:
            require(row.get("status") == "error" and "translation" in row and row["translation"] is None
                    and row.get("translation_paragraphs") == [] and row.get("paragraph_results") == []
                    and type(row.get("completed_paragraphs")) is int
                    and 0 <= row["completed_paragraphs"] < len(case.source_paragraphs),
                    f"Invalid failed case: {case.case_id}")
            counter["failed"] += 1
        outcomes[case.case_id] = row
    expected_counts = {k: {field: count[field] for field in ("cases", "succeeded", "failed")}
                       for k, count in counts.items()}
    succeeded = sum(c["succeeded"] for c in counts.values())
    failed = len(cases) - succeeded
    require(all(exact_count(summary.get(k), v) for k, v in
                {"succeeded": succeeded, "failed": failed, "not_run": 0}.items())
            and summary.get("by_pair") == expected_counts
            and status == ("completed_with_errors" if failed else "ok"), "Summary coverage mismatch")
    if mode == "paragraph_window_v1":
        require(summary.get("paragraph_windows") == {"scope": "successful_cases_only",
                    "statuses": dict(sorted(window_statuses.items())),
                    "fallback_reasons": dict(sorted(fallback_reasons.items()))}, "Window summary mismatch")
    return SavedRun(hashlib.sha256(raw).hexdigest(), header, model, summary, cases, outcomes)


def comparable(run: SavedRun, baseline: SavedRun) -> None:
    # Both were independently checked against the very same corpus. Require
    # identical selected case IDs, not merely an equal number of examples.
    require(run.header["case_ids"] == baseline.header["case_ids"]
            and run.header["configuration"]["split"] == baseline.header["configuration"]["split"],
            "Incompatible baseline: different split/case IDs")


def normalize(text: str) -> str:
    # Physical lines in generated paragraphs are not extra evaluation segments.
    return " ".join(text.split())


class LexicalMetrics:
    def __init__(self):
        try:
            from sacrebleu.metrics import BLEU, CHRF
        except ImportError as exc:
            raise EvaluationError("Install requirements-evaluation.txt for BLEU/chrF") from exc
        self.bleu_class, self.chrf_class = BLEU, CHRF

    def score(self, target: str, translations: list[str], references: list[str]) -> dict:
        bleu = self.bleu_class(tokenize=BLEU_TOKENIZERS[target], lowercase=False,
                               smooth_method="exp", effective_order=False)
        chrf = self.chrf_class(char_order=6, word_order=0, beta=2, whitespace=False, lowercase=False)
        bleu_score = bleu.corpus_score(translations, [references]).score
        chrf_score = chrf.corpus_score(translations, [references]).score
        return {"bleu": float(bleu_score), "chrf": float(chrf_score),
                "bleu_signature": str(bleu.get_signature()), "chrf_signature": str(chrf.get_signature()),
                "bleu_tokenizer": BLEU_TOKENIZERS[target]}


class CometMetric:
    """A fixed, reference-based COMET model running locally on CPU by default."""
    def __init__(self, *, allow_download: bool, batch_size: int, device: str):
        # Set offline policy before any COMET/HF imports. This CLI is an
        # isolated process: these variables are not applied to Reader.
        os.environ["HF_HUB_DISABLE_TELEMETRY"] = "1"
        if not allow_download:
            os.environ["HF_HUB_OFFLINE"] = "1"
            os.environ["TRANSFORMERS_OFFLINE"] = "1"
        from huggingface_hub import snapshot_download
        from comet import load_from_checkpoint
        import torch
        if device == "cuda" and not torch.cuda.is_available():
            raise EvaluationError("COMET CUDA requested, but no GPU is visible")
        folder = Path(snapshot_download(repo_id=COMET_MODEL, revision=COMET_REVISION,
                                        allow_patterns=["checkpoints/model.ckpt", "hparams.yaml"],
                                        local_files_only=not allow_download))
        # Never deserialize a checkpoint path supplied by a report.
        self.model = load_from_checkpoint(str(folder / "checkpoints" / "model.ckpt"),
                                          local_files_only=not allow_download)
        self.model.eval()
        self.batch_size = batch_size
        self.device = device
        self.max_tokens = self.model.encoder.max_positions - 2
        self.metadata = {"model": COMET_MODEL, "revision": COMET_REVISION, "device": device,
                         "batch_size": batch_size, "max_input_tokens": self.max_tokens,
                         "package_version": installed_version("unbabel-comet"),
                         "torch_version": installed_version("torch"),
                         "transformers_version": installed_version("transformers"),
                         "lightning_version": installed_version("pytorch-lightning")}

    def score(self, triples: list[dict[str, str]]) -> list[float]:
        # COMET's encoder truncates by default; refuse instead of scoring only
        # the beginning of a long paragraph. Corpus v0.1.0 uses short texts.
        tokenizer = self.model.encoder.tokenizer
        for triple in triples:
            for field in ("src", "mt", "ref"):
                ids = tokenizer(triple[field], truncation=False, add_special_tokens=True)["input_ids"]
                require(len(ids) <= self.max_tokens, f"COMET {field} exceeds token budget ({self.max_tokens})")
        result = self.model.predict(triples, batch_size=self.batch_size,
                                    gpus=1 if self.device == "cuda" else 0,
                                    accelerator="gpu" if self.device == "cuda" else "cpu",
                                    num_workers=0, progress_bar=False)
        scores = list(result.scores)
        require(len(scores) == len(triples) and all(number(float(v)) for v in scores),
                "COMET returned missing/nonfinite scores")
        return [float(v) for v in scores]


def segments(case: LiteraryCase, row: dict) -> list[dict[str, str]]:
    return [{"src": normalize(src), "mt": normalize(mt), "ref": normalize(ref)}
            for src, mt, ref in zip(case.source_paragraphs, row["translation_paragraphs"], case.reference_paragraphs)]


def score_run(run: SavedRun, lexical: LexicalMetrics, comet: CometMetric | None) -> dict:
    by_pair: dict[str, list[dict]] = defaultdict(list)
    case_reports = []
    successful: list[tuple[dict, list[dict]]] = []
    for case in run.cases:
        row = run.rows.get(case.case_id)
        report = {"case_id": case.case_id, "pair": pair(case), "tags": list(case.tags),
                  "paragraphs": len(case.source_paragraphs),
                  "translation_status": row["status"] if row else "not_run",
                  "metrics": None}
        case_reports.append(report)
        by_pair[pair(case)].append(report)
        if row and row["status"] == "ok":
            triples = segments(case, row)
            report["metrics"] = lexical.score(case.target_lang, [v["mt"] for v in triples], [v["ref"] for v in triples])
            successful.append((report, triples))

    # Score all successful triples in one prediction call, preserving their
    # case and paragraph order. A metric failure is distinct from MT failure.
    comet_error = None
    if comet is not None and successful:
        try:
            all_triples = [triple for _, triples in successful for triple in triples]
            scores = comet.score(all_triples)
            require(len(scores) == len(all_triples) and all(number(v) for v in scores),
                    "COMET returned missing/nonfinite scores")
            offset = 0
            for report, triples in successful:
                per_paragraph = scores[offset:offset + len(triples)]
                report["metrics"]["comet"] = mean(per_paragraph)
                report["comet_paragraph_scores"] = per_paragraph
                offset += len(triples)
        except Exception as exc:
            comet_error = {"type": type(exc).__name__, "message": str(exc)[:500]}

    triples_by_case = {report["case_id"]: triples for report, triples in successful}

    def aggregate(grouped):
        pairs = {}
        for name, reports in sorted(grouped.items()):
            succeeded = [r for r in reports if r["translation_status"] == "ok"]
            metrics = None
            if len(succeeded) == len(reports):
                triples = [t for r in succeeded for t in triples_by_case[r["case_id"]]]
                metrics = lexical.score(name.split("->")[1], [t["mt"] for t in triples], [t["ref"] for t in triples])
                if comet is not None and not comet_error:
                    metrics["comet"] = mean(v for r in succeeded for v in r["comet_paragraph_scores"])
            pairs[name] = {"status": "complete" if metrics is not None else "incomplete",
                           "cases": len(reports), "succeeded": len(succeeded),
                           "failed": sum(r["translation_status"] == "error" for r in reports),
                           "not_run": sum(r["translation_status"] == "not_run" for r in reports),
                           "paragraphs": sum(r["paragraphs"] for r in reports),
                           "scored_paragraphs": sum(r["paragraphs"] for r in succeeded), "metrics": metrics}
        return pairs

    multi = {name: [r for r in reports if r["paragraphs"] > 1] for name, reports in by_pair.items()}
    return {"run_sha256": run.sha256, "run_header": run.header, "model": run.model,
            "translation_summary": run.summary, "case_scores": case_reports, "by_pair": aggregate(by_pair),
            "multi_paragraph_by_pair": aggregate({name: reports for name, reports in multi.items() if reports}),
            "comet_error": comet_error}


def comparison(candidate: dict, baseline: dict, section="by_pair") -> dict:
    result = {}
    for name, item in candidate[section].items():
        earlier = baseline[section][name]
        if item["metrics"] is None or earlier["metrics"] is None:
            result[name] = {"status": "incomplete_translation", "delta": None}
            continue
        a, b = item["metrics"], earlier["metrics"]
        require(a["bleu_signature"] == b["bleu_signature"] and a["chrf_signature"] == b["chrf_signature"],
                "Incompatible metric signatures")
        delta = {key: a[key] - b[key] for key in ("bleu", "chrf", "comet") if key in a and key in b}
        result[name] = {"status": "compared", "delta": delta}
    return result


def comparison_conditions(candidate: SavedRun, baseline: SavedRun) -> dict:
    """Expose changes besides windowing that can confound a quality comparison."""
    keys = ("model", "requested_quantization", "context_enabled", "context_source_languages",
            "context_max_sentences", "context_max_tokens", "max_new_tokens_cap", "beams",
            "oom_retry_beams", "strict_retry_no_repeat_ngram_size", "strict_retry_repetition_penalty",
            "torch_version", "transformers_version", "python_version")
    differences = {}
    unverified = []
    for prefix, fields, a, b in (
        ("configuration", keys, candidate.header["configuration"], baseline.header["configuration"]),
        ("model", ("device", "dtype", "quantization", "model_revision"), candidate.model or {}, baseline.model or {}),
    ):
        for key in fields:
            name = f"{prefix}.{key}"
            if key not in a or key not in b or a[key] is None or b[key] is None:
                unverified.append(name)
            elif a[key] != b[key]:
                differences[name] = {"candidate": a[key], "baseline": b[key]}
    return {"status": "different" if differences else "unverified" if unverified else "matched_recorded_settings",
            "differences": differences, "unverified": unverified}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, required=True, help="Saved evaluate_madlad JSONL")
    parser.add_argument("--baseline", type=Path, help="Optional second JSONL with identical corpus selection")
    parser.add_argument("--output", type=Path, required=True, help="New JSON report; never overwrite")
    parser.add_argument("--corpus", type=Path, default=DEFAULT_CORPUS)
    parser.add_argument("--comet", action="store_true", help="Also compute COMET using the separate optional dependency")
    parser.add_argument("--allow-download", action="store_true", help="Permit COMET model/tokenizer download")
    parser.add_argument("--comet-device", choices=("cpu", "cuda"), default="cpu")
    parser.add_argument("--comet-batch-size", type=int, default=4)
    args = parser.parse_args(argv)
    if not 1 <= args.comet_batch_size <= 32:
        parser.error("COMET batch size must be 1..32")
    if args.allow_download and not args.comet:
        parser.error("--allow-download requires --comet")
    try:
        corpus = load_corpus(args.corpus)
        run = read_run(args.input, corpus)
        baseline = read_run(args.baseline, corpus) if args.baseline else None
        if baseline:
            comparable(run, baseline)
        if args.output.exists():
            raise EvaluationError(f"Output already exists: {args.output}")
        lexical = LexicalMetrics()
    except (CorpusError, EvaluationError, OSError) as exc:
        parser.error(str(exc))
    start = time.perf_counter()
    comet = None
    comet_load_error = None
    comet_config = {"requested": args.comet, "model": COMET_MODEL if args.comet else None,
                    "revision": COMET_REVISION if args.comet else None,
                    "local_files_only": not args.allow_download if args.comet else None}
    if args.comet:
        if run.summary["succeeded"] or (baseline and baseline.summary["succeeded"]):
            t0 = time.perf_counter()
            try:
                comet = CometMetric(allow_download=args.allow_download, batch_size=args.comet_batch_size,
                                    device=args.comet_device)
                comet_config.update(comet.metadata)
            except Exception as exc:
                comet_load_error = {"type": type(exc).__name__, "message": str(exc)[:500]}
            comet_config["load_seconds"] = time.perf_counter() - t0
        else:
            comet_config["not_run_reason"] = "no_successful_translations"
    candidate_report = score_run(run, lexical, comet)
    baseline_report = score_run(baseline, lexical, comet) if baseline else None
    reports = [candidate_report] + ([baseline_report] if baseline_report else [])
    translation_incomplete = any(r["translation_summary"]["status"] != "ok" for r in reports)
    metric_failed = comet_load_error is not None or any(r["comet_error"] is not None for r in reports)
    status = "incomplete" if translation_incomplete or metric_failed else "ok"
    comet_config["status"] = (
        "not_requested" if not args.comet else "load_failed" if comet_load_error else
        "failed" if metric_failed else "not_run" if comet is None else "ok"
    )
    report = {"score_schema_version": SCORE_SCHEMA_VERSION, "status": status,
              **corpus.metadata(), "evaluated_at": datetime.now(timezone.utc).isoformat(),
              "metric_policy": {"unit": "paragraph", "whitespace": "collapse_runs",
                                "aggregation": "per_pair_corpus_bleu_chrf_mean_paragraph_comet",
                                "sacrebleu_version": installed_version("sacrebleu"),
                                "bleu_tokenizers": BLEU_TOKENIZERS, "comet": comet_config,
                                "comet_load_error": comet_load_error},
              "candidate": candidate_report, "baseline": baseline_report,
              "comparison": comparison(candidate_report, baseline_report) if baseline_report else None,
              "multi_paragraph_comparison": comparison(candidate_report, baseline_report, "multi_paragraph_by_pair")
              if baseline_report else None,
              "comparison_conditions": comparison_conditions(run, baseline) if baseline else None,
              "elapsed_seconds": time.perf_counter() - start}
    try:
        with args.output.open("x", encoding="utf-8", newline="\n") as file:
            json.dump(report, file, ensure_ascii=False, indent=2, allow_nan=False)
            file.write("\n")
    except OSError as exc:
        parser.error(f"Cannot write report: {exc}")
    print(json.dumps({"status": status, "output": str(args.output), "by_pair": candidate_report["by_pair"],
                      "multi_paragraph_by_pair": candidate_report["multi_paragraph_by_pair"],
                      "multi_paragraph_comparison": report["multi_paragraph_comparison"],
                      "comparison_conditions": report["comparison_conditions"],
                      "comet_load_error": comet_load_error, "comet_error": candidate_report["comet_error"],
                      "comparison": report["comparison"]}, ensure_ascii=False, indent=2, allow_nan=False))
    return 0 if status == "ok" else 1


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    sys.exit(main())
