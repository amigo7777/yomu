"""Optional local proper-name candidates, using existing morphological analyzers."""
from __future__ import annotations

from collections.abc import Callable

from . import analyze
from .terminology import Book, _key


def _name(token, lang, russian_name):
    if token.get("t") != "w":
        return None
    surface = token["s"]
    if lang == "ja" and token.get("n"):
        return surface, surface, token["n"], token.get("r") or None
    if lang == "ko" and token.get("n"):
        # The Korean clickable token includes attached particles. Only retain
        # the proper-name head when its lemma is an exact original prefix.
        head = token.get("l")
        if head and surface.startswith(head):
            return head, head, token["n"], None
    if lang == "en" and token.get("p") == "PROPN":
        head = token["m"][0]["f"]  # avoid merged possessive suffix
        if head and surface.startswith(head):
            return head, head, "proper", None
    if lang == "ru" and token.get("p") == "NOUN" and surface[:1].isupper():
        evidence = russian_name(surface)
        if evidence:
            lemma, kind = evidence
            return surface, lemma, kind, None
    return None


def discover_names(book: Book, *, analyzer: Callable = analyze, russian_name: Callable | None = None) -> list[dict]:
    """Group source-only name-token candidates, not bilingual alignments.

    Separate homographic Japanese readings and name kinds. No capitalization
    heuristic is sufficient alone; offsets are verified against every token.
    """
    if book.source_lang == "ru" and russian_name is None:
        from .ru import proper_name_candidate
        russian_name = proper_name_candidate
    candidates = {}
    for paragraph in book.paragraphs:
        offset = 0
        for token in analyzer(book.source_lang, paragraph.source):
            surface = token["s"]
            if not isinstance(surface, str) or not surface or not paragraph.source.startswith(surface, offset):
                raise ValueError("Analyzer did not preserve original text")
            name = _name(token, book.source_lang, russian_name)
            if name:
                part, head, kind, reading = name
                key = (_key(head, book.source_lang), kind, reading)
                candidate = candidates.setdefault(key, {"headword": head, "kind": kind, "reading": reading,
                                                          "occurrences": []})
                candidate["occurrences"].append({"paragraph_id": paragraph.id, "text": part,
                                                 "start": offset, "end": offset + len(part)})
            offset += len(surface)
        if offset != len(paragraph.source):
            raise ValueError("Analyzer did not cover original text")
    for candidate in candidates.values():
        hits = candidate["occurrences"]
        candidate["occurrence_count"] = len(hits)
        candidate["paragraph_count"] = len({hit["paragraph_id"] for hit in hits})
    return sorted(candidates.values(), key=lambda c: (-c["paragraph_count"], -c["occurrence_count"], c["headword"]))
