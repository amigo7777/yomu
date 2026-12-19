"""Conservative English sentence segmentation with Unicode code point offsets.

This is a deterministic baseline for English target text, not a learned
sentence-boundary model. Ambiguous abbreviations and dialogue can require
manual review. No normalization or external resources.
"""
import re

from .common import SentenceSegment

_END = re.compile(r"""([.!?…]+)([”’"'»\)\]\}]*)""")
_PARAGRAPH = re.compile(r"\r?\n[^\S\r\n]*\r?\n")
_WORD_BEFORE_PERIOD = re.compile(r"(?:[A-Za-z]+\.)*[A-Za-z]+$")
_NEXT_WORD = re.compile(r"[A-Za-z]+")
# These normally introduce the following word/number, rather than end a sentence.
_PREFIX_ABBREVIATIONS = frozenset({
    "mr", "mrs", "ms", "mx", "dr", "prof", "rev", "hon", "st", "gen",
    "col", "capt", "lt", "sgt", "sen", "rep", "gov", "pres", "no", "nos",
    "fig", "figs", "ch", "vol", "pp", "p", "e.g", "i.e", "vs",
})
_AMBIGUOUS_ABBREVIATIONS = frozenset({
    "etc", "jr", "sr", "inc", "ltd", "corp", "co", "approx", "dept",
    "a.m", "p.m", "ph.d", "m.d", "b.a", "m.a",
})
# Some abbreviations can end a sentence. Prefer a split before an ordinary
# sentence opener, not before a continuation such as "U.S. Army".
_SENTENCE_OPENERS = frozenset({
    "I", "He", "She", "It", "We", "They", "You", "This", "That", "These",
    "Those", "The", "A", "An", "Then", "However", "But", "And", "There",
    "Here", "Meanwhile", "Next", "Finally", "When", "After", "Before",
})
_QUOTE_CLOSERS = frozenset('”’"\'»')
# Attach common dialogue tags even if they start with a capitalized name
# ("Stop!" Alice said.). A lowercase continuation is handled separately.
_SPEECH_TAG = re.compile(
    r"[^\W\d_]+(?:[-'][^\W\d_]+)*(?:[ \t]+[^\W\d_]+(?:[-'][^\W\d_]+)*){0,2}"
    r"[ \t]+(?:said|asked|replied|answered|whispered|shouted|murmured|cried|"
    r"yelled|exclaimed|added|continued|called|muttered|remarked)\b"
)


def _abbreviation(text: str, start: int, dot: int, tail: str) -> bool:
    word_match = _WORD_BEFORE_PERIOD.search(text[max(start, dot - 40):dot])
    if not word_match:
        return False
    word = word_match.group()
    low = word.lower()
    if low in _PREFIX_ABBREVIATIONS:
        return True
    # Personal initials: J. R. R. Tolkien. "I." can end a sentence.
    if len(word) == 1 and word.isupper() and word != "I":
        return True
    initialism = "." in word and all(len(part) == 1 for part in word.split("."))
    if initialism or low in _AMBIGUOUS_ABBREVIATIONS:
        following = _NEXT_WORD.match(tail)
        return not (following and following.group() in _SENTENCE_OPENERS)
    return False


def segment_english_sentences(text: str) -> list[SentenceSegment]:
    result: list[SentenceSegment] = []

    def emit(start: int, end: int) -> None:
        while start < end and text[start].isspace():
            start += 1
        while end > start and text[end - 1].isspace():
            end -= 1
        if start < end:
            result.append(SentenceSegment(len(result), text[start:end], start, end))

    def paragraph(start: int, stop: int) -> None:
        cursor = start
        for match in _END.finditer(text, start, stop):
            marks, closers = match.groups()
            end = match.end()
            if end < stop and not text[end].isspace():
                # Internal punctuation (3.14, e.g., URLs, email addresses).
                # Deliberately do not guess a boundary in "word.Word".
                continue
            tail = text[end:stop].lstrip()
            if tail:
                if marks == "." and not closers and _abbreviation(text, cursor, match.start(), tail):
                    continue
                if any(c in _QUOTE_CLOSERS for c in closers):
                    if tail[0].islower() or _SPEECH_TAG.match(tail):
                        continue
                if (marks == "…" or marks.endswith("...")) and tail[0].islower():
                    continue
            emit(cursor, end)
            cursor = end
        emit(cursor, stop)

    # Blank lines delimit paragraphs; a single line wrap is just whitespace.
    cursor = 0
    for match in _PARAGRAPH.finditer(text):
        paragraph(cursor, match.start())
        cursor = match.end()
    paragraph(cursor, len(text))
    return result
