"""Validate and export the versioned literary translation diagnostic corpus.

This offline utility deliberately uses only the standard library. It does not
load models, configuration, a database, or a translation provider.
"""
from __future__ import annotations

import argparse
from collections import Counter
from dataclasses import dataclass
import hashlib
import json
from pathlib import Path
import re
import sys
import unicodedata
from typing import Any

DEFAULT_CORPUS = Path(__file__).resolve().parent / "data" / "literary_corpus.json"
# Frozen scope of schema v1; expanding product support must not invalidate an
# existing benchmark. An integration test checks these against the app registry.
PAIRS_V1 = frozenset({("ja", "ru"), ("ja", "en"), ("ko", "ru"), ("ko", "en"),
                      ("en", "ru"), ("en", "ja"), ("ru", "en"), ("ru", "ja"), ("ru", "ko")})
LANGUAGES = tuple(sorted({lang for pair in PAIRS_V1 for lang in pair}))
SPLITS = ("dev", "test")
TAGS = frozenset({"description", "dialogue", "ellipsis", "figurative", "idiom",
                  "named_entities", "negation", "numerical_detail", "paragraph_context",
                  "polysemy", "punctuation", "reference", "register", "temporal", "tense_aspect"})
ROOT_FIELDS = {"schema_version", "corpus_id", "corpus_version", "source_origin",
               "reference_status", "documents"}
DOCUMENT_FIELDS = {"id", "split", "source_lang", "tags", "review_note",
                   "source_paragraphs", "references"}


class CorpusError(ValueError):
    """Invalid corpus or selection."""


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise CorpusError(message)


def _unique_object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        _require(key not in result, f"Duplicate JSON key: {key}")
        result[key] = value
    return result


def _object_fields(value: Any, fields: set[str], where: str) -> None:
    _require(isinstance(value, dict), f"{where}: expected object")
    _require(set(value) == fields, f"{where}: unexpected or missing fields: {sorted(set(value) ^ fields)}")


def _text(value: Any, where: str) -> str:
    _require(isinstance(value, str) and bool(value.strip()), f"{where}: expected nonempty string")
    _require(value == value.strip(), f"{where}: leading/trailing whitespace")
    _require(unicodedata.normalize("NFC", value) == value, f"{where}: expected NFC Unicode")
    _require(not any(unicodedata.category(char).startswith("C") or char in "\u2028\u2029"
                     for char in value), f"{where}: unexpected control character or line break")
    return value


def _paragraphs(value: Any, where: str) -> tuple[str, ...]:
    _require(isinstance(value, list) and bool(value), f"{where}: expected nonempty paragraph list")
    return tuple(_text(paragraph, f"{where}[{i}]") for i, paragraph in enumerate(value))


def _normalized_duplicate_key(paragraphs: tuple[str, ...]) -> str:
    return " ".join(" ".join(paragraphs).casefold().split())


@dataclass(frozen=True, slots=True)
class LiteraryCase:
    document_id: str
    split: str
    source_lang: str
    target_lang: str
    source_paragraphs: tuple[str, ...]
    reference_paragraphs: tuple[str, ...]
    tags: tuple[str, ...]
    review_note: str

    @property
    def case_id(self) -> str:
        return f"{self.document_id}:{self.target_lang}"

    @property
    def source(self) -> str:
        return "\n\n".join(self.source_paragraphs)

    @property
    def reference(self) -> str:
        return "\n\n".join(self.reference_paragraphs)


@dataclass(frozen=True, slots=True)
class LiteraryCorpus:
    corpus_id: str
    corpus_version: str
    schema_version: int
    source_origin: str
    reference_status: str
    sha256: str
    cases: tuple[LiteraryCase, ...]

    def metadata(self) -> dict[str, Any]:
        return {"corpus_id": self.corpus_id, "corpus_version": self.corpus_version,
                "schema_version": self.schema_version, "source_origin": self.source_origin,
                "reference_status": self.reference_status, "corpus_sha256": self.sha256}

    def select(self, *, split: str = "all", source_lang: str | None = None,
               target_lang: str | None = None) -> tuple[LiteraryCase, ...]:
        _require(split in (*SPLITS, "all"), f"Unsupported split: {split}")
        _require(source_lang is None or source_lang in LANGUAGES, f"Unsupported source: {source_lang}")
        _require(target_lang is None or target_lang in LANGUAGES, f"Unsupported target: {target_lang}")
        if source_lang is not None and target_lang is not None:
            _require((source_lang, target_lang) in PAIRS_V1,
                     f"Unsupported corpus pair: {source_lang} -> {target_lang}")
        chosen = tuple(case for case in self.cases if (split == "all" or case.split == split)
                       and (source_lang is None or case.source_lang == source_lang)
                       and (target_lang is None or case.target_lang == target_lang))
        _require(bool(chosen), "No cases match the filters")
        return chosen

    def row(self, case: LiteraryCase) -> dict[str, Any]:
        return {**self.metadata(), "case_id": case.case_id, "document_id": case.document_id,
                "split": case.split, "source_lang": case.source_lang, "target_lang": case.target_lang,
                "source": case.source, "reference": case.reference,
                "source_paragraphs": list(case.source_paragraphs),
                "reference_paragraphs": list(case.reference_paragraphs),
                "tags": list(case.tags), "review_note": case.review_note}

    def summary(self, cases: tuple[LiteraryCase, ...]) -> dict[str, Any]:
        docs = {case.document_id: case for case in cases}
        return {**self.metadata(), "documents": len(docs), "cases": len(cases),
                "source_paragraphs": sum(len(c.source_paragraphs) for c in docs.values()),
                "multi_paragraph_documents": sum(len(c.source_paragraphs) > 1 for c in docs.values()),
                "documents_by_source": dict(sorted(Counter(c.source_lang for c in docs.values()).items())),
                "documents_by_split": dict(sorted(Counter(c.split for c in docs.values()).items())),
                "cases_by_split": dict(sorted(Counter(c.split for c in cases).items())),
                "cases_by_pair": dict(sorted(Counter(f"{c.source_lang}->{c.target_lang}" for c in cases).items())),
                "documents_by_tag": dict(sorted(Counter(t for c in docs.values() for t in c.tags).items()))}


def load_corpus(path: str | Path = DEFAULT_CORPUS) -> LiteraryCorpus:
    """Validate the entire corpus before filtering; fail closed on malformed data."""
    try:
        raw = json.loads(Path(path).read_text(encoding="utf-8-sig"), object_pairs_hook=_unique_object)
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise CorpusError(f"Cannot read corpus {path}: {exc}") from exc
    _object_fields(raw, ROOT_FIELDS, "corpus")
    _require(type(raw["schema_version"]) is int and raw["schema_version"] == 1,
             "Unsupported schema_version")
    corpus_id = _text(raw["corpus_id"], "corpus_id")
    version = _text(raw["corpus_version"], "corpus_version")
    _require(re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", corpus_id) is not None, "Invalid corpus_id")
    _require(re.fullmatch(r"\d+\.\d+\.\d+", version) is not None, "Invalid corpus_version")
    _require(raw["source_origin"] == "original_ai_authored_for_yomu", "Unsupported source_origin for schema v1")
    _require(raw["reference_status"] in ("draft_unreviewed", "human_reviewed"), "Invalid reference_status")
    _require(isinstance(raw["documents"], list) and bool(raw["documents"]), "Expected nonempty documents")
    ids: set[str] = set()
    texts: dict[str, str] = {}
    seen_pairs: set[tuple[str, str, str]] = set()
    cases = []
    for i, document in enumerate(raw["documents"]):
        where = f"documents[{i}]"
        _object_fields(document, DOCUMENT_FIELDS, where)
        id_ = _text(document["id"], f"{where}.id")
        lang = _text(document["source_lang"], f"{id_}.source_lang")
        split = _text(document["split"], f"{id_}.split")
        _require(lang in LANGUAGES and split in SPLITS, f"{id_}: unknown language or split")
        _require(re.fullmatch(r"[a-z]{2}-[a-z0-9]+(?:-[a-z0-9]+)*", id_) is not None
                 and id_.startswith(lang + "-"), f"{id_}: invalid document ID")
        _require(id_ not in ids, f"Duplicate document ID: {id_}")
        ids.add(id_)
        source = _paragraphs(document["source_paragraphs"], f"{id_}.source_paragraphs")
        key = _normalized_duplicate_key(source)
        _require(key not in texts, f"Duplicate source text: {id_} and {texts.get(key)}")
        texts[key] = id_
        tags = document["tags"]
        _require(isinstance(tags, list) and bool(tags) and all(isinstance(t, str) and t in TAGS for t in tags),
                 f"{id_}: invalid tags")
        _require(len(tags) == len(set(tags)), f"{id_}: duplicate tag")
        _require("paragraph_context" not in tags or len(source) > 1, f"{id_}: paragraph_context needs multiple paragraphs")
        note = _text(document["review_note"], f"{id_}.review_note")
        refs = document["references"]
        targets = {target for src, target in PAIRS_V1 if src == lang}
        _require(isinstance(refs, dict) and set(refs) == targets,
                 f"{id_}: expected exactly these reference languages: {sorted(targets)}")
        for target in sorted(targets):
            ref = _paragraphs(refs[target], f"{id_}.{target}")
            _require(len(ref) == len(source), f"{id_}.{target}: paragraph counts differ")
            _require(_normalized_duplicate_key(ref) != key, f"{id_}.{target}: reference copies source text")
            cases.append(LiteraryCase(id_, split, lang, target, source, ref, tuple(tags), note))
            seen_pairs.add((split, lang, target))
    expected = {(split, src, tgt) for split in SPLITS for src, tgt in PAIRS_V1}
    _require(seen_pairs == expected, f"Missing split/pair coverage: {sorted(expected - seen_pairs)}")
    # Ignore JSON formatting, key order, BOM and Windows line endings; preserve
    # all text, list order and paragraph boundaries in the fingerprint.
    canonical = json.dumps(raw, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return LiteraryCorpus(corpus_id, version, 1, raw["source_origin"], raw["reference_status"],
                          hashlib.sha256(canonical).hexdigest(), tuple(sorted(cases, key=lambda case: case.case_id)))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--corpus", type=Path, default=DEFAULT_CORPUS)
    parser.add_argument("--split", choices=("all", *SPLITS), default="all")
    parser.add_argument("--source-lang", choices=LANGUAGES)
    parser.add_argument("--target-lang", choices=LANGUAGES)
    parser.add_argument("--format", choices=("summary", "jsonl"), default="summary")
    args = parser.parse_args(argv)
    try:
        corpus = load_corpus(args.corpus)
        cases = corpus.select(split=args.split, source_lang=args.source_lang, target_lang=args.target_lang)
    except CorpusError as exc:
        parser.error(str(exc))
    if args.format == "summary":
        print(json.dumps(corpus.summary(cases), ensure_ascii=False, indent=2))
    else:
        for case in cases:
            print(json.dumps(corpus.row(case), ensure_ascii=False))
    return 0


if __name__ == "__main__":
    # Preserve Japanese/Korean output when redirecting in a Windows terminal.
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    sys.exit(main())
