"""Prepare context-enabled model inputs without silently truncating source text."""
from collections.abc import Callable
import re

from ..config import settings
from ..nlp.languages import get_language_module, get_source_module
from .result import SourceSpan
from ..nlp.context import ContextBudgetError, ContextGroupBuilder


def _split_long(text: str, count: Callable[[str], int], limit: int) -> list[str]:
    """Prefer punctuation/whitespace cuts, otherwise use code point boundaries.

    Every emitted slice is checked with the actual tokenizer. No assumption
    about monotonic token counts is required for correctness.
    """
    parts = []
    while text:
        if count(text) <= limit:
            parts.append(text)
            break
        end = min(len(text) - 1, limit)
        while end > 0 and count(text[:end]) > limit:
            end //= 2
        if end == 0:
            raise ContextBudgetError("Cannot fit a source character in input budget")
        preferred = max((i + 1 for i, c in enumerate(text[:end])
                         if c in "、，；：,;:" or c.isspace()), default=0)
        if preferred and preferred >= end // 2 and count(text[:preferred]) <= limit:
            end = preferred
        parts.append(text[:end])
        text = text[end:]
    return parts


def contextual_spans(text: str, lang: str, count: Callable[[str], int]) -> list[SourceSpan]:
    if not get_source_module(lang).contextual_translation:
        raise ValueError(f"Context grouping is not enabled for {lang}")
    segmenter = get_language_module(lang).segmenter
    limit = settings.translation_context_max_tokens
    builder = ContextGroupBuilder(
        count, max_tokens=limit,
        max_sentences=settings.translation_context_max_sentences,
        segmenter=segmenter,
    )
    result = []
    # Blank lines delimit paragraphs; single newlines may be PDF line wraps.
    boundaries = [(0, 0)] + [(m.start(), m.end()) for m in re.finditer(
        r"\r?\n[^\S\r\n]*\r?\n", text)] + [(len(text), len(text))]
    for left, right in zip(boundaries, boundaries[1:]):
        base = left[1]
        paragraph = text[base:right[0]]
        pending = []
        def flush():
            if pending:
                source = paragraph[pending[0].start:pending[-1].end]
                origin = base + pending[0].start
                result.extend(SourceSpan(g.text, origin + g.start, origin + g.end)
                              for g in builder.build(source))
                pending.clear()
        for sentence in segmenter(paragraph):
            if count(sentence.text) > limit:
                flush()
                offset = base + sentence.start
                for part in _split_long(sentence.text, count, limit):
                    result.append(SourceSpan(part, offset, offset + len(part)))
                    offset += len(part)
            else:
                pending.append(sentence)
        flush()
    return result


def japanese_spans(text: str, count: Callable[[str], int]) -> list[SourceSpan]:
    """Compatibility entry point used by existing scripts and tests."""
    return contextual_spans(text, "ja", count)


def japanese_inputs(text: str, count: Callable[[str], int]) -> list[str]:
    return [span.text for span in japanese_spans(text, count)]
