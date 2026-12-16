"""Occurrence-specific source and target context using Unicode code point offsets."""
from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from ..common import SentenceSegment, segment_japanese_sentences, split_sentences


@dataclass(frozen=True)
class WordOccurrence:
    start: int
    end: int
    token: dict


@dataclass(frozen=True)
class TargetContext:
    lang: str
    text: str
    start: int
    end: int
    provenance: str  # aligned | provided_sentence
    scope: str  # single_sentence | multiple_sentences | partial_sentence


@dataclass(frozen=True)
class WordContext:
    source_lang: str
    source_text: str
    source_start: int
    source_end: int
    occurrence: WordOccurrence
    repeated_in_sentence: bool
    target: TargetContext | None
    target_status: str


def word_occurrences(text: str, tokens: Sequence[dict]) -> list[WordOccurrence]:
    """Use the tokenizer's complete stream, not text.find(word) for each click."""
    result = []
    pos = 0
    for token in tokens:
        surface = token.get("s")
        if not isinstance(surface, str) or not surface or text[pos:pos+len(surface)] != surface:
            raise ValueError("Token stream does not reproduce source text")
        end = pos + len(surface)
        if token.get("t") == "w":
            result.append(WordOccurrence(pos, end, token))
        pos = end
    if pos != len(text):
        raise ValueError("Token stream does not cover source text")
    return result


def _sentences(text: str, lang: str) -> list[SentenceSegment]:
    if lang == "ja":
        return segment_japanese_sentences(text)
    result = []
    cursor = 0
    for sentence in split_sentences(text, lang):
        start = text.index(sentence, cursor)
        cursor = start + len(sentence)
        result.append(SentenceSegment(len(result), sentence, start, cursor))
    return result


def _span(start, end, length: int) -> bool:
    return type(start) is int and type(end) is int and 0 <= start < end <= length


def _unit_segments(text: str, segments, indices, start, end) -> bool:
    """Check that the referenced segments reproduce this unit's exact nonempty text."""
    if not isinstance(segments, (list, tuple)) or not isinstance(indices, (list, tuple)) or not indices:
        return False
    if any(type(i) is not int or not 0 <= i < len(segments) for i in indices):
        return False
    if any(b != a + 1 for a, b in zip(indices, indices[1:])):
        return False
    previous = start
    for offset, index in enumerate(indices):
        segment = segments[index]
        if not isinstance(segment, Mapping) or segment.get("index") != index:
            return False
        a, b = segment.get("start"), segment.get("end")
        if not _span(a, b, len(text)) or not previous <= a < b <= end:
            return False
        if (offset == 0 and a != start) or text[previous:a].strip() or text[a:b] != segment.get("text"):
            return False
        previous = b
    return previous == end


def _aligned_target(source: str, lang: str, sentence: SentenceSegment, occurrence: WordOccurrence,
                    translation: str, target_lang: str, alignment: Mapping) -> tuple[TargetContext | None, str]:
    if (alignment.get("offset_encoding") != "unicode_codepoint"
            or alignment.get("source_lang") != lang or alignment.get("target_lang") != target_lang):
        return None, "invalid_alignment"
    units = alignment.get("units")
    if not isinstance(units, (list, tuple)):
        return None, "invalid_alignment"
    containing = []
    for unit in units:
        if not isinstance(unit, Mapping):
            return None, "invalid_alignment"
        a, b = unit.get("source_start"), unit.get("source_end")
        if a is None and b is None and unit.get("status") == "possible_addition":
            continue
        if not _span(a, b, len(source)):
            return None, "invalid_alignment"
        if a < occurrence.end and occurrence.start < b:
            containing.append(unit)
    if not containing:
        return None, "unaligned_occurrence"
    if len(containing) != 1:
        return None, "invalid_alignment"
    unit = containing[0]
    a, b = unit["source_start"], unit["source_end"]
    if not a <= occurrence.start < occurrence.end <= b:
        return None, "unaligned_occurrence"
    if unit.get("status") != "matched":
        return None, "unaligned_occurrence"
    c, d = unit.get("target_start"), unit.get("target_end")
    si, ti = unit.get("source_indices"), unit.get("target_indices")
    if (not _span(c, d, len(translation))
            or not _unit_segments(source, alignment.get("source_segments"), si, a, b)
            or not _unit_segments(translation, alignment.get("target_segments"), ti, c, d)
            or unit.get("alignment_type") != f"{len(si)}:{len(ti)}"):
        return None, "invalid_alignment"
    if len(si) > 1 or a < sentence.start or b > sentence.end:
        scope = "multiple_sentences"
    elif a != sentence.start or b != sentence.end:
        scope = "partial_sentence"
    else:
        scope = "single_sentence"
    return TargetContext(target_lang, translation[c:d], c, d, "aligned", scope), "available"


def build_context(source: str, lang: str, occurrences: Sequence[WordOccurrence],
                  occurrence_index: int, *, translation: str | None = None,
                  target_lang: str | None = None, alignment: Mapping | None = None) -> WordContext:
    if not 0 <= occurrence_index < len(occurrences):
        raise ValueError("Invalid word occurrence index")
    occurrence = occurrences[occurrence_index]
    if (not _span(occurrence.start, occurrence.end, len(source))
            or source[occurrence.start:occurrence.end] != occurrence.token.get("s")):
        raise ValueError("Occurrence text or offsets do not match source")
    sentences = _sentences(source, lang)
    sentence = next((s for s in sentences if s.start <= occurrence.start < occurrence.end <= s.end), None)
    if sentence is None:
        raise ValueError("Occurrence is not contained in a source sentence")
    lemma = occurrence.token.get("l") or occurrence.token.get("s")
    repeated = any(o.start != occurrence.start and sentence.start <= o.start < o.end <= sentence.end
                   and (o.token.get("l") or o.token.get("s")) == lemma for o in occurrences)
    target = None
    status = "missing_translation"
    if translation and translation.strip() and target_lang:
        if alignment is not None:
            if isinstance(alignment, Mapping):
                target, status = _aligned_target(source, lang, sentence, occurrence,
                                                 translation, target_lang, alignment)
            else:
                status = "invalid_alignment"
        elif len(sentences) == 1 and not (source[:sentence.start] + source[sentence.end:]).strip():
            # Caller explicitly supplies a translation of this one source sentence.
            target = TargetContext(target_lang, translation, 0, len(translation),
                                   "provided_sentence", "single_sentence")
            status = "available"
        else:
            status = "alignment_required"
    return WordContext(lang, sentence.text, sentence.start, sentence.end,
                       occurrence, repeated, target, status)
