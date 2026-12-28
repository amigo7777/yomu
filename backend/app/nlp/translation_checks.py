"""Conservative, reference-free translation diagnostics; no automatic corrections."""
from __future__ import annotations

from collections import Counter
import re
import unicodedata

from . import analyze
from .textcheck import has_repetition

# Deliberately abstain on compound formatted numbers rather than guessing
# thousands/decimal conventions, dates, ranges, fractions, and signed values.
_NUMBERS = re.compile(r"[+−-]?\d+(?:(?:[.,:/：，．–—−-]|[ \u00a0\u202f](?=\d{3}(?!\d)))\d+)*")
_NEGATION = {
    "ru": re.compile(r"\b(?:не|нет|ни|никогда|никто|ничто|ничего|нельзя|никак|никому|никого)\b", re.I),
    "en": re.compile(r"\b(?:not|no|never|nobody|nothing|neither|nor|none|nowhere)\b|\b\w+n['’]t\b", re.I),
}
# Unambiguous negative replies, not the affirmative うん or hesitation うーん.
_JA_NEGATIVE_REPLY = re.compile(
    r'(?:^|[「『“"«。！？!?\r\n])\s*(?P<reply>ううん|いいえ|ウウン|イイエ)'
    r'(?=\s*(?:$|[、，,。｡！？!?」』”"»…]))'
)
_SOURCE_SCRIPT = {
    "ja": re.compile(r"[\u3041-\u30ff\u3400-\u9fff]{2,}"),
    "ko": re.compile(r"[\uac00-\ud7a3]{2,}"),
    "ru": re.compile(r"[\u0400-\u052f]{2,}"),
}


def span(text: str, start: int, end: int) -> dict:
    return {"start": start, "end": end, "text": text[start:end]}


def flag(kind: str, source_spans=(), target_spans=(), **evidence) -> dict:
    return {"kind": kind, "source_spans": list(source_spans),
            "target_spans": list(target_spans), "evidence": evidence}


def _integer_spans(text: str) -> tuple[list[dict], bool]:
    matches = []
    for match in _NUMBERS.finditer(text):
        value = match.group()
        if not value.isdecimal():
            return [], True
        canonical = "".join(str(unicodedata.decimal(c)) for c in value).lstrip("0") or "0"
        matches.append({**span(text, *match.span()), "value": canonical})
    return matches, False


def numeric_check(source: str, target: str) -> tuple[dict, list[dict]]:
    left, complex_left = _integer_spans(source)
    right, complex_right = _integer_spans(target)
    if complex_left or complex_right:
        return {"status": "not_applicable", "reason": "complex_numeric_format"}, []
    counts_left = Counter(s["value"] for s in left)
    counts_right = Counter(s["value"] for s in right)

    def unmatched(items, counter):
        result = []
        for item in items:
            if counter[item["value"]]:
                result.append({k: item[k] for k in ("start", "end", "text")})
                counter[item["value"]] -= 1
        return result

    missing = unmatched(left, counts_left - counts_right)
    added = unmatched(right, counts_right - counts_left)
    flags = []
    if missing or added:
        reason = "different_explicit_integers" if missing and added else (
            "source_integer_not_explicit" if missing else "target_integer_not_explicit")
        flags.append(flag("numeric_mismatch", missing, added, reason=reason,
                          source_values=[s["value"] for s in left], target_values=[s["value"] for s in right]))
    return {"status": "completed", "source_integers": len(left), "target_integers": len(right)}, flags


def _negation_spans(text: str, lang: str) -> list[dict]:
    if lang in _NEGATION:
        return [span(text, *match.span()) for match in _NEGATION[lang].finditer(text)]
    # Japanese/Korean need morphological boundaries; raw substring matching
    # would confuse adjectives like 少ない or Korean words beginning with 안.
    tokens = analyze(lang, text)
    if "".join(t["s"] for t in tokens) != text:
        raise ValueError("NLP tokens do not reconstruct original text")
    offset, result = 0, []
    for token in tokens:
        surface = token["s"]
        if token.get("t") == "w":
            if lang == "ja":
                found = any((m.get("p") == "助動詞" and m.get("l") in {"ない", "ぬ", "ず", "ん"})
                            or (m.get("p") == "形容詞" and m.get("l") in {"ない", "無い"})
                            for m in token.get("m", []))
            else:
                found = any((m.get("p") == "MAG" and m.get("f") in {"안", "못"})
                            or (m.get("p") in {"VX", "VA", "VCN"} and m.get("f") in {"않", "없", "아니", "못하"})
                            for m in token.get("m", []))
            if found:
                result.append(span(text, offset, offset + len(surface)))
        offset += len(surface)
    if lang == "ja":
        # Match only complete replies at utterance boundaries. UniDic can
        # split katakana イイエ, so exact surface evidence is used here.
        for match in _JA_NEGATIVE_REPLY.finditer(text):
            start, end = match.span("reply")
            if not any(start < item["end"] and item["start"] < end for item in result):
                result.append(span(text, start, end))
        result.sort(key=lambda item: item["start"])
    return result


def negation_check(source: str, target: str, source_lang: str, target_lang: str) -> tuple[dict, list[dict]]:
    left, right = _negation_spans(source, source_lang), _negation_spans(target, target_lang)
    # Presence, not counts: negative concord and double negatives differ by language.
    flags = [] if bool(left) == bool(right) else [
        flag("negation_marker_mismatch", left, right, reason="explicit_marker_on_one_side_only")]
    return {"status": "completed", "source_markers": len(left), "target_markers": len(right)}, flags


def normalized(text: str) -> str:
    return " ".join(text.casefold().split())


def script_check(source: str, target: str, source_lang: str) -> list[dict]:
    if normalized(source) == normalized(target) and sum(c.isalpha() for c in source) >= 4:
        return [flag("possible_source_copy", [span(source, 0, len(source))], [span(target, 0, len(target))])]
    pattern = _SOURCE_SCRIPT.get(source_lang)
    if pattern is None:
        return []
    flags = []
    for match in pattern.finditer(target):
        start = source.find(match.group())
        if start >= 0:
            flags.append(flag("possible_source_script_residue",
                              [span(source, start, start + len(match.group()))], [span(target, *match.span())]))
    return flags


def _sentences(text: str, lang: str):
    from .languages import segment_sentences
    return [s for s in segment_sentences(text, lang) if any(c.isalnum() for c in s.text)]


def repetition_check(source: str, target: str, source_lang: str, target_lang: str) -> list[dict]:
    def repeated(text, lang):
        sentences = _sentences(text, lang)
        return [(a, b) for a, b in zip(sentences, sentences[1:]) if normalized(a.text) == normalized(b.text)]
    duplicated = repeated(target, target_lang)
    if duplicated and not repeated(source, source_lang):
        a, b = duplicated[0]
        return [flag("possible_repetition", (), [span(target, a.start, b.end)], reason="adjacent_duplicate_sentences")]
    if has_repetition(target) and not has_repetition(source):
        return [flag("possible_repetition", (), [span(target, 0, len(target))], reason="repetition_pattern")]
    return []


def provenance_check(source: str, target: str, groups) -> tuple[dict, list[dict]]:
    """Check declared generation spans, not whether all tokens reached the encoder."""
    if groups is None or groups == []:
        return {"status": "not_applicable", "reason": "generation_groups_unavailable"}, []
    if not isinstance(groups, (list, tuple)):
        raise ValueError("Invalid generation groups")
    ends = {"source": 0, "target": 0}
    flags = []
    for i, group in enumerate(groups):
        if not isinstance(group, dict) or type(group.get("index")) is not int or group["index"] != i:
            raise ValueError("Invalid generation group index")
        for side, text in (("source", source), ("target", target)):
            start, end = group.get(f"{side}_start"), group.get(f"{side}_end")
            if (type(start) is not int or type(end) is not int
                    or not ends[side] <= start <= end <= len(text)
                    or group.get(f"{side}_text") != text[start:end]):
                raise ValueError(f"Invalid {side} generation group offsets/text")
            if text[ends[side]:start].strip():
                gap = span(text, ends[side], start)
                flags.append(flag(f"{side}_group_gap", [gap] if side == "source" else [],
                                  [gap] if side == "target" else [], reason="uncovered_nonwhitespace"))
            ends[side] = end
    for side, text in (("source", source), ("target", target)):
        if text[ends[side]:].strip():
            gap = span(text, ends[side], len(text))
            flags.append(flag(f"{side}_group_gap", [gap] if side == "source" else [],
                              [gap] if side == "target" else [], reason="uncovered_nonwhitespace"))
    return {"status": "completed", "generation_groups": len(groups)}, flags
