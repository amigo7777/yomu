"""Conservative, document-scoped terminology evidence. Never edits translation."""
from __future__ import annotations

from dataclasses import dataclass
import re
import unicodedata

from .languages import SUPPORTED


def _require(condition, message):
    if not condition:
        raise ValueError(message)


def _string(value, where, *, allow_empty=False):
    _require(isinstance(value, str) and (allow_empty or bool(value.strip())),
             f"{where}: expected {'a string' if allow_empty else 'a nonempty string'}")
    return value


def _fields(value, required, optional=()):
    _require(isinstance(value, dict), "Expected an object")
    _require(set(required) <= value.keys() <= set(required) | set(optional),
             f"Unexpected or missing fields: {sorted(value.keys() ^ set(required))}")


def _scope(value):
    _require(type(value["schema_version"]) is int and value["schema_version"] == 1,
             "Unsupported schema_version")
    book_id = _string(value["book_id"], "book_id")
    source, target = value["source_lang"], value["target_lang"]
    _require(source in SUPPORTED and target in SUPPORTED and source != target,
             "Expected two different supported languages")
    return book_id, source, target


def _form(value):
    value = _string(value, "form")
    _require(value.strip() == value and "\n" not in value and "\r" not in value,
             "Forms must be trimmed, single-line strings")
    _require(any(c.isalnum() for c in value), "Form must contain a letter or number")
    return value


def _forms(value, *, required=False):
    _require(isinstance(value, list) and (not required or bool(value)), "Expected a list of forms")
    return tuple(_form(v) for v in value)


def _key(value, lang):
    return value.casefold() if lang in ("ru", "en") else value


@dataclass(frozen=True)
class GlossaryEntry:
    id: str
    kind: str
    source_forms: tuple[str, ...]
    preferred_target: str
    accepted_forms: tuple[str, ...]
    review_forms: tuple[str, ...]


@dataclass(frozen=True)
class Glossary:
    book_id: str
    source_lang: str
    target_lang: str
    entries: tuple[GlossaryEntry, ...]

    @classmethod
    def from_dict(cls, value):
        _fields(value, ("schema_version", "book_id", "source_lang", "target_lang", "entries"))
        book_id, source, target = _scope(value)
        _require(isinstance(value["entries"], list) and bool(value["entries"]),
                 "Glossary must contain entries")
        entries, ids, source_keys, target_keys = [], set(), set(), set()
        for row in value["entries"]:
            _fields(row, ("id", "kind", "source_forms", "preferred_target"),
                    ("accepted_forms", "review_forms"))
            entry = GlossaryEntry(
                _string(row["id"], "entry id"), row["kind"], _forms(row["source_forms"], required=True),
                _form(row["preferred_target"]), _forms(row.get("accepted_forms", [])),
                _forms(row.get("review_forms", [])))
            _require(entry.kind in ("name", "term"), "kind must be name or term")
            _require(entry.id not in ids, f"Duplicate entry id: {entry.id}")
            ids.add(entry.id)
            for forms, lang, seen in (
                (entry.source_forms, source, source_keys),
                ((entry.preferred_target, *entry.accepted_forms, *entry.review_forms), target, target_keys),
            ):
                for form in forms:
                    key = _key(form, lang)
                    _require(key not in seen, f"Duplicate or ambiguous form ({lang}): {form}")
                    seen.add(key)
            entries.append(entry)
        return cls(book_id, source, target, tuple(entries))


@dataclass(frozen=True)
class Paragraph:
    id: str
    source: str
    translation: str | None


@dataclass(frozen=True)
class Book:
    book_id: str
    source_lang: str
    target_lang: str
    paragraphs: tuple[Paragraph, ...]

    @classmethod
    def from_dict(cls, value):
        _fields(value, ("schema_version", "book_id", "source_lang", "target_lang", "paragraphs"))
        scope = _scope(value)
        _require(isinstance(value["paragraphs"], list) and bool(value["paragraphs"]),
                 "Expected nonempty paragraphs list")
        paragraphs, ids = [], set()
        for row in value["paragraphs"]:
            _fields(row, ("id", "source", "translation"))
            id_ = _string(row["id"], "paragraph id")
            _require(id_ not in ids, f"Duplicate paragraph id: {id_}")
            ids.add(id_)
            source = _string(row["source"], "source")
            target = row["translation"]
            if target is not None:
                _string(target, "translation", allow_empty=True)
            paragraphs.append(Paragraph(id_, source, target))
        return cls(*scope, tuple(paragraphs))


def _word_char(c):
    return c.isalnum() or c in "_-‑" or unicodedata.category(c).startswith("M")


def _match(text, forms, lang):
    """Literal evidence, leftmost-longest, with original code-point offsets."""
    found = []
    western = lang in ("ru", "en")
    for entry_id, family, form, pattern in forms:
        for match in pattern.finditer(text):
            start, end = match.span()
            # Python's regex case-insensitivity has a few extra Unicode
            # equivalences (e.g. dotted I); don't confuse distinct aliases.
            if _key(match.group(), lang) != _key(form, lang):
                continue
            if western and ((start and _word_char(text[start - 1])) or
                            (end < len(text) and _word_char(text[end]))):
                continue
            found.append({"entry_id": entry_id, "family": family, "form": form,
                          "text": match.group(), "start": start, "end": end})
    result, end = [], 0
    for hit in sorted(found, key=lambda h: (h["start"], -(h["end"] - h["start"]), h["entry_id"])):
        if hit["start"] >= end:
            result.append(hit)
            end = hit["end"]
    return result


def _patterns(entries, lang, *, source):
    for entry in entries:
        groups = (("source", entry.source_forms),) if source else (
            ("approved", (entry.preferred_target, *entry.accepted_forms)),
            ("review", entry.review_forms))
        for family, forms in groups:
            for form in forms:
                yield entry.id, family, form, re.compile(
                    re.escape(form), re.IGNORECASE if lang in ("ru", "en") else 0)


def audit(book: Book, glossary: Glossary) -> dict:
    """Check only listed forms in paragraphs with a source occurrence.

    Co-occurrence is evidence for review, not word alignment or proof of error.
    Null translations are not evaluated. Approved inflections share one family.
    """
    _require((book.book_id, book.source_lang, book.target_lang) ==
             (glossary.book_id, glossary.source_lang, glossary.target_lang),
             "Glossary document or language pair does not match")
    results = {e.id: {"id": e.id, "kind": e.kind, "preferred_target": e.preferred_target,
                      "paragraphs": [], "signals": []} for e in glossary.entries}
    source_patterns = tuple(_patterns(glossary.entries, book.source_lang, source=True))
    target_patterns = tuple(_patterns(glossary.entries, book.target_lang, source=False))
    for paragraph in book.paragraphs:
        source_hits = _match(paragraph.source, source_patterns, book.source_lang)
        target_hits = _match(paragraph.translation or "", target_patterns, book.target_lang)
        for id_ in dict.fromkeys(h["entry_id"] for h in source_hits):
            source = [h for h in source_hits if h["entry_id"] == id_]
            target = [h for h in target_hits if h["entry_id"] == id_]
            signals = []
            if paragraph.translation is None:
                status = "not_evaluated"
            elif not target:
                status = "no_listed_target_form"
                signals.append(status)
            elif any(h["family"] == "review" for h in target):
                status = "review_variant"
                signals.append(status)
            else:
                status = "approved_form_observed"
            item = results[id_]
            item["paragraphs"].append({"paragraph_id": paragraph.id, "status": status,
                                       "source_matches": source, "target_matches": target})
            item["signals"].extend({"kind": s, "paragraph_ids": [paragraph.id]} for s in signals)
    for item in results.values():
        families = {}
        for paragraph in item["paragraphs"]:
            for hit in paragraph["target_matches"]:
                family = "approved" if hit["family"] == "approved" else (
                    "review:" + _key(hit["form"], book.target_lang))
                families.setdefault(family, set()).add(paragraph["paragraph_id"])
        # Distinct known renderings must occur in distinct paragraphs.
        # Accepted grammatical forms are never compared as different families.
        varying = set()
        for key, ids in families.items():
            for other, other_ids in families.items():
                if key != other and len(ids | other_ids) > 1:
                    varying.update(ids | other_ids)
        if varying:
            item["signals"].append({"kind": "cross_paragraph_variation",
                                    "paragraph_ids": [p.id for p in book.paragraphs if p.id in varying]})
    return {"offset_encoding": "unicode_codepoint", "entries": list(results.values())}
