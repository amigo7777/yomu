"""Language-neutral translation provenance, using Unicode code point offsets."""
from dataclasses import dataclass
from collections.abc import Iterable


@dataclass(frozen=True, slots=True)
class SourceSpan:
    text: str
    start: int
    end: int


@dataclass(frozen=True, slots=True)
class TranslatedGroup:
    index: int
    source_text: str
    source_start: int
    source_end: int
    target_text: str
    target_start: int
    target_end: int


@dataclass(frozen=True, slots=True)
class TranslationResult:
    source_text: str
    translation: str
    source_lang: str
    target_lang: str
    provider: str
    model: str
    groups: tuple[TranslatedGroup, ...]


@dataclass(frozen=True, slots=True)
class WindowGeneration:
    """One model generation over exactly two adjacent source paragraphs."""
    source_text: str
    translation: str
    source_lang: str
    target_lang: str
    provider: str
    model: str
    input_tokens: int


def assemble(text: str, source_lang: str, target_lang: str, provider: str,
             model: str, pairs: Iterable[tuple[SourceSpan, str]]) -> TranslationResult:
    groups = []
    offset = 0
    for span, target in pairs:
        if text[span.start:span.end] != span.text:
            raise ValueError("Invalid source span")
        if groups:
            offset += 1  # exactly the legacy space separator
        groups.append(TranslatedGroup(len(groups), span.text, span.start,
                                      span.end, target, offset, offset + len(target)))
        offset += len(target)
    return TranslationResult(text, " ".join(g.target_text for g in groups),
                             source_lang, target_lang, provider, model, tuple(groups))


def legacy_spans(text: str, lang: str) -> list[SourceSpan]:
    from ..nlp import segment_sentences
    segments = segment_sentences(text, lang)
    # Retain the old fallback for empty/whitespace-only model inputs.
    return ([SourceSpan(s.text, s.start, s.end) for s in segments]
            or [SourceSpan(text, 0, len(text))])
