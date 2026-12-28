"""Audit terminology in saved translations or a book, without translating again."""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
from dataclasses import asdict
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import sys
import time

from app.nlp.terminology import Book, Glossary, Paragraph, audit
from app.nlp.terminology_discovery import discover_names
from scripts.evaluate_translation_quality import read_run, unique_object, reject_constant
from scripts.literary_corpus import DEFAULT_CORPUS, load_corpus


def _read(path):
    data = path.read_bytes()
    return (json.loads(data.decode("utf-8-sig"), object_pairs_hook=unique_object,
                       parse_constant=reject_constant), hashlib.sha256(data).hexdigest())


def scope(value):
    return value.book_id, value.source_lang, value.target_lang


def saved_books(run):
    """Each literary case is its own document+pair, never one combined book."""
    for case in run.cases:
        row = run.rows.get(case.case_id)
        status = row["status"] if row is not None else "not_run"
        targets = row["translation_paragraphs"] if status == "ok" else [None] * len(case.source_paragraphs)
        yield Book(case.document_id, case.source_lang, case.target_lang,
                   tuple(Paragraph(str(i), s, t) for i, (s, t) in
                         enumerate(zip(case.source_paragraphs, targets)))), status


def _demo():
    """Controlled original examples, not measurements of MADLAD quality."""
    bk = Book.from_dict({"schema_version": 1, "book_id": "demo-a", "source_lang": "ja",
                         "target_lang": "ru", "paragraphs": [
        {"id": "p1", "source": "美咲は装置を見つけた。", "translation": "Мисаки нашла устройство."},
        {"id": "p2", "source": "美咲は装置のそばに座った。", "translation": "Мисакы села рядом с устройством."},
        {"id": "p3", "source": "東京のことを思い出した。", "translation": "Она вспомнила родной город."},
    ]})
    g = Glossary.from_dict({"schema_version": 1, "book_id": "demo-a", "source_lang": "ja",
                            "target_lang": "ru", "entries": [
        {"id": "misaki", "kind": "name", "source_forms": ["美咲"], "preferred_target": "Мисаки",
         "review_forms": ["Мисакы"]},
        {"id": "device", "kind": "term", "source_forms": ["装置"], "preferred_target": "устройство",
         "accepted_forms": ["устройством"], "review_forms": ["агрегат"]},
        {"id": "tokyo", "kind": "name", "source_forms": ["東京"], "preferred_target": "Токио"},
    ]})
    # Explicitly separate two documents even when they use identical source forms.
    other = Book.from_dict({"schema_version": 1, "book_id": "demo-b", "source_lang": "ja",
                            "target_lang": "ru", "paragraphs": [
        {"id": "p1", "source": "美咲が来た。", "translation": "Мисакы пришла."},
    ]})
    other_g = Glossary.from_dict({"schema_version": 1, "book_id": "demo-b", "source_lang": "ja",
                                  "target_lang": "ru", "entries": [
        {"id": "misaki", "kind": "name", "source_forms": ["美咲"], "preferred_target": "Мисакы"},
    ]})
    return [(bk, "ok"), (other, "ok")], [g, other_g]


_DEMO_EXPECTED = {("demo-a", "misaki", "review_variant"),
                  ("demo-a", "misaki", "cross_paragraph_variation"),
                  ("demo-a", "tokyo", "no_listed_target_form")}


def diagnose(book, translation_status, glossary, discover):
    terminology = {"status": "not_configured", "entries": []}
    if glossary is not None:
        terminology = {"status": "completed", **audit(book, glossary)}
    names = {"status": "disabled", "candidates": []}
    if discover:
        try:
            names = {"status": "completed", "candidates": discover_names(book)}
        except Exception as exc:
            # Preserve the separately computed glossary evidence; don't
            # disguise a missing or failed analyzer as zero detected names.
            names = {"status": "error", "error_type": type(exc).__name__,
                     "error": str(exc)[:500], "candidates": []}
    return {"book_id": book.book_id, "source_lang": book.source_lang, "target_lang": book.target_lang,
            "translation_status": translation_status, "paragraphs": [asdict(p) for p in book.paragraphs],
            "terminology": terminology, "source_names": names}


def summarize(documents, *, demo=False):
    by_pair = defaultdict(list)
    for doc in documents:
        by_pair[f'{doc["source_lang"]}->{doc["target_lang"]}'].append(doc)
    pairs = {}
    incomplete = False
    for pair, docs in sorted(by_pair.items()):
        entries = [e for d in docs for e in d["terminology"]["entries"]]
        names = [c for d in docs for c in d["source_names"]["candidates"]]
        paragraphs = [p for d in docs for p in d["paragraphs"]]
        signals = Counter(s["kind"] for e in entries for s in e["signals"])
        statuses = Counter(d["source_names"]["status"] for d in docs)
        missing = sum(p["translation"] is None for p in paragraphs)
        incomplete |= missing > 0 or statuses["error"] > 0
        pairs[pair] = {
            "documents": len(docs),
            "translation_statuses": dict(sorted(Counter(d["translation_status"] for d in docs).items())),
            "paragraphs": len(paragraphs), "translated_paragraphs": len(paragraphs) - missing,
            "untranslated_paragraphs": missing,
            "glossary_documents": sum(d["terminology"]["status"] == "completed" for d in docs),
            "glossary_entries": len(entries),
            "entries_with_source_evidence": sum(bool(e["paragraphs"]) for e in entries),
            "entries_with_review_signals": sum(bool(e["signals"]) for e in entries),
            "signals": dict(sorted(signals.items())),
            "source_name_candidates": len(names),
            "recurring_name_candidates": sum(c["paragraph_count"] > 1 for c in names),
            "name_discovery_statuses": dict(sorted(statuses.items())),
        }
    summary = {"status": "incomplete" if incomplete else "ok", "by_pair": pairs}
    if demo:
        actual = Counter((d["book_id"], e["id"], s["kind"]) for d in documents
                         for e in d["terminology"]["entries"] for s in e["signals"])
        expected = Counter(_DEMO_EXPECTED)
        missing, unexpected = expected - actual, actual - expected
        summary["demo"] = {"expected_signals": len(_DEMO_EXPECTED),
                           "expected_signals_detected": len(_DEMO_EXPECTED) - sum(missing.values()),
                           "missing_signals": [list(k) for k in sorted(missing.elements())],
                           "unexpected_signals": [list(k) for k in sorted(unexpected.elements())]}
        if missing or unexpected:
            summary["status"] = "incomplete"
    return summary


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--input", type=Path, help="Existing evaluate_madlad JSONL")
    source.add_argument("--book", type=Path, help="Bilingual book JSON, with explicit paragraph pairs")
    source.add_argument("--demo", action="store_true", help="Run controlled examples")
    parser.add_argument("--glossary", type=Path, help="Book-scoped JSON with approved and review forms")
    parser.add_argument("--discover-names", action="store_true", help="Use existing local source analyzers")
    parser.add_argument("--corpus", type=Path, default=DEFAULT_CORPUS)
    parser.add_argument("--output", type=Path, required=True, help="New report; never overwrite")
    args = parser.parse_args(argv)
    if args.demo and args.glossary:
        parser.error("--demo uses its own glossaries")
    if not (args.demo or args.glossary or args.discover_names):
        parser.error("Provide --glossary and/or --discover-names")
    started = time.perf_counter()
    corpus = run = input_hash = glossary_hash = None
    try:
        if args.output.exists():
            raise ValueError(f"Output already exists: {args.output}")
        if args.demo:
            books, glossaries = _demo()
        else:
            if args.input:
                corpus = load_corpus(args.corpus)
                run = read_run(args.input, corpus)
                input_hash = run.sha256
                books = list(saved_books(run))
            else:
                value, input_hash = _read(args.book)
                book = Book.from_dict(value)
                books = [(book, "incomplete" if any(p.translation is None for p in book.paragraphs) else "ok")]
            glossaries = []
            if args.glossary:
                value, glossary_hash = _read(args.glossary)
                glossary = Glossary.from_dict(value)
                if scope(glossary) not in {scope(b) for b, _ in books}:
                    raise ValueError("Glossary document or language pair is not present in the input")
                glossaries.append(glossary)
        by_scope = {scope(g): g for g in glossaries}
        # In a saved run a glossary applies only to its matching document/pair.
        # Other selected documents can still participate in source discovery.
        documents = [diagnose(b, status, by_scope.get(scope(b)), args.discover_names) for b, status in books]
        summary = summarize(documents, demo=args.demo)
        report = {"report_schema_version": 1, "evaluated_at": datetime.now(timezone.utc).isoformat(),
                  "mode": "controlled_demo_v1" if args.demo else "saved_run" if run else "book",
                  "input_sha256": input_hash, "glossary_sha256": glossary_hash,
                  "corpus": corpus.metadata() if corpus else None,
                  "glossaries": [asdict(g) for g in glossaries],
                  "policy": {"unit": "document_and_language_pair", "offset_encoding": "unicode_codepoint",
                             "uses_reference_translation": False, "signals_are_review_candidates": True,
                             "automatic_correction": False, "discover_names": args.discover_names},
                  "documents": documents, "summary": summary, "elapsed_seconds": time.perf_counter() - started}
        with args.output.open("x", encoding="utf-8", newline="\n") as file:
            json.dump(report, file, ensure_ascii=False, indent=2, allow_nan=False)
            file.write("\n")
    except (ValueError, OSError, UnicodeError) as exc:
        parser.error(str(exc))
    print(json.dumps({**summary, "output": str(args.output)}, ensure_ascii=False, indent=2))
    return 0 if summary["status"] == "ok" else 1


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    sys.exit(main())
