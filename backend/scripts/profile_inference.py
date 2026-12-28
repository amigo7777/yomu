"""Profile isolated MADLAD generation and LaBSE encoding on the literary corpus.

Use the same script and corpus in both images for an A/B comparison. This
does NOT measure API latency, aggregate GPU memory, or translation quality.
No DB, Redis, cache, external provider, or model download by default.
"""
from __future__ import annotations

import argparse
import gc
import hashlib
from importlib.metadata import PackageNotFoundError, version
import json
import os
from pathlib import Path
import platform
from statistics import median
import sys
from threading import Event, Thread
from time import perf_counter
from datetime import datetime, timezone

from scripts.literary_corpus import DEFAULT_CORPUS, LANGUAGES, CorpusError, load_corpus


def _version(name):
    try:
        return version(name)
    except PackageNotFoundError:
        return None


def _digest(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, allow_nan=False,
                                     separators=(",", ":")).encode("utf-8")).hexdigest()


def _rss():
    """Linux process memory (Docker); null on unsupported platforms."""
    try:
        values = {}
        for line in Path("/proc/self/status").read_text().splitlines():
            if line.startswith(("VmRSS:", "VmHWM:")):
                key, value, unit = line.split()
                if unit == "kB":
                    values[key[:-1]] = int(value) * 1024
        return values.get("VmRSS"), values.get("VmHWM")
    except (OSError, ValueError):
        return None, None


def _cuda_memory(cuda):
    return {"allocated_bytes": cuda.memory_allocated(), "reserved_bytes": cuda.memory_reserved()}


def measure(phases, name, fn, *, cuda=None, interval=0.05):
    """Sample RSS and use PyTorch allocator peak counters for each phase.

    The RSS peak is sampled, not an exact maximum. VmHWM is process-lifetime.
    CUDA counters are allocator-local, not total GPU/device usage.
    """
    if cuda is not None:
        cuda.synchronize()
        cuda.reset_peak_memory_stats()
    initial, _ = _rss()
    peak = initial
    stop = Event()

    def sample():
        nonlocal peak
        while not stop.wait(interval):
            value, _ = _rss()
            if value is not None:
                peak = value if peak is None else max(peak, value)

    phase = {"name": name, "status": "error",
             "rss_start_bytes": initial, "cuda_start": _cuda_memory(cuda) if cuda is not None else None}
    thread = Thread(target=sample, daemon=True)
    thread.start()
    start = perf_counter()
    try:
        result = fn()
        if cuda is not None:
            cuda.synchronize()
        phase["status"] = "ok"
        return result
    finally:
        phase["elapsed_seconds"] = perf_counter() - start
        stop.set()
        thread.join()
        final, hwm = _rss()
        if final is not None:
            peak = final if peak is None else max(peak, final)
        phase.update(rss_end_bytes=final, rss_sampled_peak_bytes=peak,
                     rss_process_hwm_bytes=hwm)
        phase.update(cuda_end=None, cuda_peak=None)
        if cuda is not None:
            try:
                phase.update(cuda_end=_cuda_memory(cuda), cuda_peak={
                    "allocated_bytes": cuda.max_memory_allocated(),
                    "reserved_bytes": cuda.max_memory_reserved(),
                })
            except Exception as exc:
                # A failed CUDA query (e.g. after device failure) must not
                # erase the phase record or mask an inference error.
                phase["cuda_metrics_error"] = type(exc).__name__
        phases.append(phase)


def profile(report, cases, *, component, warm_repeats, madlad_factory, labse_factory, cuda=None):
    """Factories are injected so the profiler is testable without weights."""
    phases = report["phases"]
    paragraphs = [(text, c.source_lang, c.target_lang) for c in cases for text in c.source_paragraphs]
    if component in ("madlad", "both"):
        engine = madlad_factory()
        report["madlad_model"] = measure(phases, "madlad_load", engine.prepare, cuda=cuda)

        def translate():
            result = []
            for text, source, target in paragraphs:
                value = engine.translate_detailed(text, source, target_lang=target)
                if (value.source_text, value.source_lang, value.target_lang) != (text, source, target):
                    raise ValueError("Unexpected translation provenance")
                if not value.translation.strip():
                    raise ValueError("Empty translation")
                result.append(value.translation)
            return result

        for i in range(warm_repeats + 1):
            values = measure(phases, "madlad_first" if not i else f"madlad_warm_{i}", translate, cuda=cuda)
            phases[-1].update(items=len(values), output_sha256=_digest(values))
        # Capture inference counters before release (old images lack them).
        stats = getattr(engine, "inference_stats", None)
        report["madlad_inference_stats"] = stats() if stats is not None else None
        measure(phases, "madlad_release", engine.release, cuda=cuda)
        del engine

    if component in ("labse", "both"):
        # Representative fixed text, not model output, keeps the encoder
        # workload identical even if the generator changes across runs.
        texts = list(dict.fromkeys(t for c in cases for t in (*c.source_paragraphs, *c.reference_paragraphs)))
        report["labse_text_count"] = len(texts)
        encoder = labse_factory()
        for i in range(warm_repeats + 1):
            vectors = measure(phases, "labse_first_encode_including_load" if not i else f"labse_warm_{i}",
                              lambda: encoder.encode(texts), cuda=cuda)
            if len(vectors) != len(texts) or not vectors or not vectors[0]:
                raise ValueError("Unexpected embedding shape")
            phases[-1].update(items=len(vectors), dimension=len(vectors[0]), output_sha256=_digest(vectors))
        del vectors
        # The offline provider has no release API. Drop its last reference;
        # report the measured RSS, not a promise that the allocator returns it.
        def release_encoder():
            nonlocal encoder
            encoder = None
            gc.collect()
        measure(phases, "labse_release", release_encoder, cuda=cuda)
    report["warm_median_seconds"] = {
        name: median(samples) for name in ("madlad", "labse")
        if (samples := [p["elapsed_seconds"] for p in phases if p["name"].startswith(f"{name}_warm_")])
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--corpus", type=Path, default=DEFAULT_CORPUS)
    parser.add_argument("--split", choices=("dev", "test"), default="dev")
    parser.add_argument("--source-lang", choices=LANGUAGES, default="ja")
    parser.add_argument("--target-lang", choices=LANGUAGES, default="ru")
    parser.add_argument("--component", choices=("madlad", "labse", "both"), default="both")
    parser.add_argument("--warm-repeats", type=int, default=1, help="1–5 warm repetitions after the first")
    parser.add_argument("--allow-download", action="store_true")
    parser.add_argument("--output", type=Path, required=True, help="New UTF-8 JSON report; never overwrite")
    args = parser.parse_args(argv)
    if not 1 <= args.warm_repeats <= 5:
        parser.error("--warm-repeats must be 1..5")
    try:
        corpus = load_corpus(args.corpus)
        cases = corpus.select(split=args.split, source_lang=args.source_lang, target_lang=args.target_lang)
        file = args.output.open("x", encoding="utf-8", newline="\n")
    except (OSError, CorpusError) as exc:
        parser.error(str(exc))
    if not args.allow_download:
        os.environ["HF_HUB_OFFLINE"] = "1"
        os.environ["TRANSFORMERS_OFFLINE"] = "1"

    report = {
        "schema_version": 1, "status": "error", "started_at": datetime.now(timezone.utc).isoformat(),
        **corpus.metadata(), "case_ids": [c.case_id for c in cases],
        "pair": f"{args.source_lang}->{args.target_lang}", "split": args.split,
        "component": args.component, "warm_repeats": args.warm_repeats,
        "rss_sample_interval_seconds": 0.05,
        "environment": {"python": platform.python_version(), "system": platform.system(),
                        "machine": platform.machine(), "logical_cpu_count": os.cpu_count(),
                        **{name: _version(name) for name in ("torch", "transformers", "sentence-transformers", "bitsandbytes")}},
        "phases": [],
    }
    with file:
        try:
            from app.config import settings
            from app.providers.madlad import MadladTranslator
            from app.nlp.alignment.labse import LabseEmbeddingProvider
            import torch
            cuda = torch.cuda if args.component in ("madlad", "both") and torch.cuda.is_available() else None
            report["environment"]["gpu"] = ({"name": cuda.get_device_name(), "pytorch_cuda": torch.version.cuda}
                                             if cuda is not None else None)
            report["configuration"] = {
                "madlad_model": settings.madlad_model, "requested_quantization": settings.madlad_quant,
                "context_enabled": settings.translation_context_enabled,
                "context_max_sentences": settings.translation_context_max_sentences,
                "context_max_tokens": settings.translation_context_max_tokens,
                "labse_model": settings.translation_alignment_model,
                "labse_device": "cpu", "labse_batch_size": settings.translation_alignment_batch_size,
                "local_files_only": not args.allow_download,
            }
            profile(report, cases, component=args.component, warm_repeats=args.warm_repeats,
                    madlad_factory=lambda: MadladTranslator(local_files_only=not args.allow_download),
                    labse_factory=lambda: LabseEmbeddingProvider(settings.translation_alignment_model, device="cpu",
                        batch_size=settings.translation_alignment_batch_size, local_files_only=not args.allow_download),
                    cuda=cuda)
            report["status"] = "ok"
        except Exception as exc:
            report["error"] = {"type": type(exc).__name__, "message": str(exc)[:300]}
        json.dump(report, file, ensure_ascii=False, indent=2, allow_nan=False)
        file.write("\n")
    print(json.dumps({"status": report["status"], "output": str(args.output),
                      "warm_median_seconds": report.get("warm_median_seconds"),
                      "phases": [{k: p.get(k) for k in ("name", "status", "elapsed_seconds",
                                  "rss_start_bytes", "rss_end_bytes", "rss_sampled_peak_bytes",
                                  "cuda_end", "cuda_peak", "output_sha256", "cuda_metrics_error")}
                                 for p in report["phases"]],
                      "madlad_model": report.get("madlad_model"), "error": report.get("error")},
                     ensure_ascii=False, indent=2))
    return 0 if report["status"] == "ok" else 1


if __name__ == "__main__":
    sys.exit(main())
