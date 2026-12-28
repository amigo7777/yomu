"""Run the MADLAD-only literary baseline, independently of API/database/cache.

By default each paragraph is translated separately with the production
MADLAD policy. The opt-in paragraph-window experiment uses the same provider.
Reports preserve the run mode, translation provenance and per-case outcomes.
"""
from __future__ import annotations

import argparse
from collections import Counter
from dataclasses import asdict
from datetime import datetime, timezone
from importlib.metadata import PackageNotFoundError, version
import json
from pathlib import Path
import sys
import time
from typing import Any, Callable

from scripts.literary_corpus import DEFAULT_CORPUS, LANGUAGES, CorpusError, load_corpus

RUN_SCHEMA_VERSION = 1


def _version(package: str) -> str | None:
    try:
        return version(package)
    except PackageNotFoundError:
        return None


def _error(exc: Exception) -> dict:
    # The corpus is public synthetic data; do not dump tracebacks/environment.
    return {"error_type": type(exc).__name__, "error_message": str(exc)[:500]}


def evaluate(corpus, cases, engine, *, configuration: dict, emit: Callable[[dict], None],
             clock: Callable[[], float] = time.perf_counter, window_translator=None) -> dict:
    """Stream a complete report, retaining failed cases and exact provenance.

    No retry at the document level and no provider substitution. Identical
    in-provider retry policy as production. No model initialization for an
    invalid selection (validated by caller). A failed load halts the run cleanly.
    """
    if engine.name != "madlad" or not cases:
        raise ValueError("A nonempty selection and MADLAD provider are required")
    start = clock()
    run = {"type": "run", "run_schema_version": RUN_SCHEMA_VERSION, **corpus.metadata(),
           "started_at": datetime.now(timezone.utc).isoformat(), "provider": "madlad",
           "configuration": configuration, "selected_cases": len(cases),
           "case_ids": [case.case_id for case in cases],
           "mode": "paragraph_window_v1" if window_translator is not None else "paragraph_independent",
           "warmup": False}
    emit(run)
    load_start = clock()
    try:
        model_info = engine.prepare()
    except Exception as exc:
        summary = {"type": "summary", "status": "load_failed", "selected_cases": len(cases),
                   "succeeded": 0, "failed": 0, "not_run": len(cases),
                   "load_seconds": clock() - load_start, "elapsed_seconds": clock() - start, **_error(exc)}
        emit(summary)
        return summary
    load_seconds = clock() - load_start
    emit({"type": "model", "provider": "madlad", "load_seconds": load_seconds, **model_info})
    # Stage all joint and independent generation before loading LaBSE.
    # This avoids keeping both large models resident in the same process.
    staged = {}
    release_error = None
    if window_translator is not None:
        for case in cases:
            t0 = clock()
            prepared = error = None
            try:
                prepared = window_translator.prepare_document(case.source_paragraphs, case.source_lang,
                                                               target_lang=case.target_lang)
            except Exception as exc:
                error = _error(exc)
            staged[case.case_id] = (prepared, error, clock() - t0)
        try:
            engine.release()
        except Exception as exc:
            release_error = _error(exc)

    counts: dict[str, Counter] = {}
    succeeded = failed = 0
    window_statuses, fallback_reasons = Counter(), Counter()
    for case in cases:
        t0 = clock()
        pair = f"{case.source_lang}->{case.target_lang}"
        counter = counts.setdefault(pair, Counter())
        outputs: list[str] = []
        paragraph_results: list[dict] = []
        windows = []
        # Never pass reference, tags or review notes into the provider.
        try:
            if window_translator is not None:
                prepared, staging_error, generation_seconds = staged[case.case_id]
                if release_error or staging_error:
                    raise RuntimeError(str(release_error or staging_error))
                translated = window_translator.resolve_document(prepared, case.source_lang, target_lang=case.target_lang)
            else:
                generation_seconds = 0.0
                translated = ((engine.translate_detailed(p, case.source_lang, target_lang=case.target_lang), None)
                              for p in case.source_paragraphs)
            for i, (result, window) in enumerate(translated):
                if i >= len(case.source_paragraphs):
                    raise ValueError("Too many translated paragraphs")
                paragraph = case.source_paragraphs[i]
                if (result.provider != "madlad" or result.model != configuration["model"]
                        or result.source_lang != case.source_lang or result.target_lang != case.target_lang
                        or result.source_text != paragraph):
                    raise ValueError("Unexpected provider, model, input or language pair")
                if not isinstance(result.translation, str) or not result.translation.strip():
                    raise ValueError("Empty translation")
                if window is not None and i == window["paragraph_indices"][0]:
                    windows.append(window)
                outputs.append(result.translation)
                paragraph_results.append({"index": i, "translation": result.translation,
                                          "groups": [asdict(g) for g in result.groups]})
            if len(outputs) != len(case.source_paragraphs):
                raise ValueError("Missing translated paragraphs")
            record = {"status": "ok", "translation": "\n\n".join(outputs),
                      "translation_paragraphs": outputs, "paragraph_results": paragraph_results}
            if window_translator is not None:
                record["paragraph_windows"] = windows
                window_statuses.update(w["status"] for w in windows)
                fallback_reasons.update(w["reason"] for w in windows if w["status"] == "fallback")
            succeeded += 1
            counter["succeeded"] += 1
        except Exception as exc:
            record = {"status": "error", "translation": None, "translation_paragraphs": [],
                      "paragraph_results": [], "completed_paragraphs": len(outputs), **_error(exc)}
            failed += 1
            counter["failed"] += 1
        elapsed = clock() - t0 + generation_seconds
        counter["cases"] += 1
        emit({"type": "case", **corpus.row(case), "provider": "madlad", **record,
              "elapsed_seconds": elapsed})
    summary = {"type": "summary", "status": "ok" if not failed else "completed_with_errors",
               "selected_cases": len(cases), "succeeded": succeeded, "failed": failed, "not_run": 0,
               "load_seconds": load_seconds, "elapsed_seconds": clock() - start,
               "by_pair": {pair: {"cases": count["cases"], "succeeded": count["succeeded"], "failed": count["failed"]}
                           for pair, count in sorted(counts.items())}}
    if window_translator is not None:
        summary["paragraph_windows"] = {
            "scope": "successful_cases_only", "statuses": dict(sorted(window_statuses.items())),
            "fallback_reasons": dict(sorted(fallback_reasons.items()))}
    emit(summary)
    return summary


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--corpus", type=Path, default=DEFAULT_CORPUS)
    parser.add_argument("--split", choices=("dev", "test"), default="dev")
    parser.add_argument("--source-lang", choices=LANGUAGES)
    parser.add_argument("--target-lang", choices=LANGUAGES)
    parser.add_argument("--context", choices=("configured", "on", "off"), default="configured",
                        help="Override the existing JA-only context mode for this process")
    parser.add_argument("--paragraph-context", action="store_true",
                        help="Experimental two-paragraph generation (JA->RU/EN) with safe fallback")
    parser.add_argument("--allow-download", action="store_true", help="Allow missing model files to download")
    parser.add_argument("--output", type=Path, required=True, help="New report file, UTF-8 JSONL; never overwrite")
    args = parser.parse_args(argv)
    try:
        corpus = load_corpus(args.corpus)
        cases = corpus.select(split=args.split, source_lang=args.source_lang, target_lang=args.target_lang)
    except CorpusError as exc:
        parser.error(str(exc))
    # Avoid loading settings/heavy modules until the selection has validated.
    from app.config import settings
    from app.providers.madlad import MadladTranslator
    from app.nlp.textcheck import MAX_NEW_TOKENS
    if args.context != "configured":
        settings.translation_context_enabled = args.context == "on"
    configuration: dict[str, Any] = {
        "model": settings.madlad_model, "requested_quantization": settings.madlad_quant,
        "context_enabled": settings.translation_context_enabled, "context_source_languages": ["ja"],
        "context_max_sentences": settings.translation_context_max_sentences,
        "context_max_tokens": settings.translation_context_max_tokens, "max_new_tokens_cap": MAX_NEW_TOKENS,
        "beams": 4, "oom_retry_beams": 1, "strict_retry_no_repeat_ngram_size": 3,
        "strict_retry_repetition_penalty": 1.2, "local_files_only": not args.allow_download,
        "torch_version": _version("torch"), "transformers_version": _version("transformers"),
        "python_version": sys.version.split()[0], "split": args.split,
        "source_lang": args.source_lang, "target_lang": args.target_lang,
    }
    window_translator = None
    if args.paragraph_context:
        from app.providers.paragraph_window import ParagraphWindowTranslator, WINDOW_PAIRS
        from app.nlp.alignment.labse import LabseEmbeddingProvider
        if not settings.translation_context_enabled:
            parser.error("--paragraph-context requires enabled sentence context")
        if any((c.source_lang, c.target_lang) not in WINDOW_PAIRS for c in cases):
            parser.error("--paragraph-context supports only JA->RU/EN; select --source-lang ja")
    engine = MadladTranslator(local_files_only=not args.allow_download)
    if args.paragraph_context:
        encoder = LabseEmbeddingProvider(settings.translation_alignment_model, device="cpu",
                                        batch_size=settings.translation_alignment_batch_size,
                                        local_files_only=not args.allow_download)
        window_translator = ParagraphWindowTranslator(engine, encoder, model=settings.madlad_model)
        configuration["paragraph_window"] = {**window_translator.configuration(),
            "embedding_model": settings.translation_alignment_model, "embedding_device": "cpu",
            "embedding_batch_size": settings.translation_alignment_batch_size,
            "embedding_local_files_only": not args.allow_download,
            "sentence_transformers_version": _version("sentence-transformers")}
    try:
        with args.output.open("x", encoding="utf-8", newline="\n") as file:
            def emit(row):
                file.write(json.dumps(row, ensure_ascii=False) + "\n")
                file.flush()
            summary = evaluate(corpus, cases, engine, configuration=configuration, emit=emit, window_translator=window_translator)
    except OSError as exc:
        parser.error(f"Cannot write report: {exc}")
    print(json.dumps({**summary, "output": str(args.output)}, ensure_ascii=False, indent=2))
    return 0 if summary["status"] == "ok" else 1


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    sys.exit(main())
