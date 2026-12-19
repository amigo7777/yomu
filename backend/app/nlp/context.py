"""Token-budgeted context groups for a single source paragraph."""
from collections.abc import Callable
from dataclasses import dataclass

from .common import SentenceSegment
from .languages import SentenceSegmenter, get_language_module


@dataclass(frozen=True, slots=True)
class ContextGroup:
    index: int
    text: str
    start: int
    end: int
    sentences: tuple[SentenceSegment, ...]
    token_count: int


class ContextBudgetError(ValueError):
    """A complete sentence cannot fit the configured input budget."""


class ContextGroupBuilder:
    def __init__(
        self,
        count_tokens: Callable[[str], int],
        *,
        max_tokens: int = 400,
        max_sentences: int = 4,
        segmenter: SentenceSegmenter | None = None,
    ) -> None:
        if max_tokens < 1 or max_sentences < 1:
            raise ValueError("Group limits must be positive")
        self.count_tokens = count_tokens
        self.max_tokens = max_tokens
        self.max_sentences = max_sentences
        # Default preserves the public Japanese builder contract.
        self.segmenter = segmenter if segmenter is not None else get_language_module("ja").segmenter

    def build(self, paragraph: str) -> list[ContextGroup]:
        """Greedily group adjacent sentences without truncating source text.

        Call once per paragraph. The counter must include model-specific
        prefixes and special tokens, with truncation disabled.
        Whitespace between groups is represented by gaps in source offsets.
        Oversized individual sentences raise ContextBudgetError; callers
        must explicitly handle them rather than silently dropping content.
        """
        groups: list[ContextGroup] = []
        pending: list[SentenceSegment] = []
        tokens = 0

        def flush() -> None:
            if pending:
                start, end = pending[0].start, pending[-1].end
                groups.append(ContextGroup(
                    len(groups), paragraph[start:end], start, end,
                    tuple(pending), tokens,
                ))
                pending.clear()

        for sentence in self.segmenter(paragraph):
            if len(pending) >= self.max_sentences:
                flush()
            if pending:
                candidate = paragraph[pending[0].start:sentence.end]
                count = self.count_tokens(candidate)
                if count <= self.max_tokens:
                    pending.append(sentence)
                    tokens = count
                    continue
                flush()

            count = self.count_tokens(sentence.text)
            if count > self.max_tokens:
                raise ContextBudgetError(
                    f"Sentence {sentence.index} at offset {sentence.start} "
                    f"requires {count} tokens (limit {self.max_tokens})"
                )
            pending.append(sentence)
            tokens = count

        flush()
        return groups
