from dataclasses import dataclass
import re


_KO_END = ".!?。"
_CLOSE = "」』）)”\"’"


@dataclass(frozen=True, slots=True)
class SentenceSegment:
    """A sentence and its character offsets in the original source text."""

    index: int
    text: str
    start: int
    end: int


_JA_TERMINATORS = frozenset("。｡！？!?")
_JA_CLOSERS = frozenset("」』）】〕〉》］｝)]}”’\"'»")
_KO_PATTERN = re.compile(
    rf"[^{re.escape(_KO_END)}\n]*[{re.escape(_KO_END)}]+"
    rf"[{re.escape(_CLOSE)}]*|[^{re.escape(_KO_END)}\n]+"
)


def segment_japanese_sentences(text: str) -> list[SentenceSegment]:
    """Split Japanese text at sentence-ending punctuation.

    Offsets are Python string (Unicode code point) indices into the original
    text. Newlines and ellipsis marks do not independently end a sentence.
    ASCII/full-width periods are intentionally not treated as terminators,
    avoiding accidental splits in abbreviations, decimals, and URLs.
    """
    segments: list[SentenceSegment] = []
    length = len(text)
    cursor = 0

    while cursor < length:
        # Ignore whitespace between sentences while keeping source offsets exact.
        while cursor < length and text[cursor].isspace():
            cursor += 1
        if cursor >= length:
            break

        start = cursor
        while cursor < length:
            if text[cursor] not in _JA_TERMINATORS:
                cursor += 1
                continue

            # Treat adjacent sentence-ending marks as one punctuation cluster.
            while cursor < length and text[cursor] in _JA_TERMINATORS:
                cursor += 1

            # Closing quotes/brackets belong to the sentence they close.
            while cursor < length and text[cursor] in _JA_CLOSERS:
                cursor += 1

            end = cursor
            sentence = text[start:end]
            if sentence.strip():
                segments.append(
                    SentenceSegment(
                        index=len(segments),
                        text=sentence,
                        start=start,
                        end=end,
                    )
                )
            break
        else:
            end = length
            sentence = text[start:end].rstrip()
            if sentence:
                actual_end = start + len(sentence)
                segments.append(
                    SentenceSegment(
                        index=len(segments),
                        text=sentence,
                        start=start,
                        end=actual_end,
                    )
                )
            cursor = length

    return segments


def segment_korean_sentences(text: str) -> list[SentenceSegment]:
    """Legacy Korean boundaries, now with direct Unicode code point offsets.

    Preserve the old pattern, including newline boundaries and closing quotes.
    No analyzer or normalization is needed for sentence segmentation.
    """
    result = []
    for match in _KO_PATTERN.finditer(text):
        raw = match.group()
        sentence = raw.strip()
        if sentence:
            start = match.start() + len(raw) - len(raw.lstrip())
            result.append(SentenceSegment(len(result), sentence, start, start + len(sentence)))
    return result


def split_sentences(text: str, lang: str) -> list[str]:
    """Compatibility wrapper returning only text from the language registry."""
    # Local import avoids a cycle: the registry also imports this module.
    from .languages import segment_sentences
    return [segment.text for segment in segment_sentences(text, lang)]
