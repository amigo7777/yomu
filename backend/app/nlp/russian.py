"""Conservative Russian sentence segmentation with exact source offsets."""
import re
from .common import SentenceSegment

_END = re.compile(r'[.!?…]+[»”"’\)\]]*')
_ABBR = frozenset({"г", "ул", "им", "рис", "стр", "т", "д", "е", "п", "др", "проф", "акад", "см", "руб"})


def segment_russian_sentences(text: str) -> list[SentenceSegment]:
    result = []
    start = 0

    def emit(end):
        nonlocal start
        raw = text[start:end]
        left = start + len(raw) - len(raw.lstrip())
        right = start + len(raw.rstrip())
        if left < right:
            result.append(SentenceSegment(len(result), text[left:right], left, right))
        start = end

    for match in _END.finditer(text):
        pos, end = match.span()
        tail = text[end:].lstrip()
        if match.group() == "." and tail:
            if pos > 0 and text[pos-1].isdigit() and end < len(text) and text[end].isdigit():
                continue
            word = re.search(r'[А-Яа-яЁё]+$', text[start:pos])
            if word and (word.group().lower() in _ABBR or
                         (len(word.group()) == 1 and word.group().isupper())):
                continue
        if tail and tail[0].islower():
            continue
        emit(end)
    emit(len(text))
    return result
