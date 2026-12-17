"""Opt-in contextual lookup using the shared API encoder, never machine translation."""
from collections.abc import Sequence
from dataclasses import dataclass
import logging
from typing import Literal

from ...config import settings
from ..alignment.service import embedding_session
from ..dictionary_candidates import DictionaryCandidate
from .context import WordContext
from .resolver import WSDResult, WordSenseDisambiguator
from .semantic import SemanticRanker, SemanticRankingProfile, SemanticRankingResult
from .word_alignment import WordAlignmentProfile, WordAlignmentResult, WordPhraseAligner

log = logging.getLogger(__name__)
LookupMode = Literal["lexical", "semantic", "alignment"]


@dataclass(frozen=True)
class ContextualEvidence:
    lexical: WSDResult
    semantic: SemanticRankingResult | None = None
    word_alignment: WordAlignmentResult | None = None


def analyze_context(context: WordContext, candidates: Sequence[DictionaryCandidate],
                    mode: LookupMode) -> ContextualEvidence:
    """Keep lexical evidence even when a requested model step cannot run."""
    lexical = WordSenseDisambiguator().resolve(context, candidates)
    if mode == "lexical":
        return ContextualEvidence(lexical)
    if mode not in ("semantic", "alignment"):
        raise ValueError("Unsupported lookup mode")

    def semantic_result(status: str, reason: str) -> ContextualEvidence:
        narrow = context.target is not None and context.target.scope == "single_sentence"
        return ContextualEvidence(lexical, SemanticRankingResult(
            status, reason, "source_and_target" if narrow else "source_only",
            SemanticRankingProfile(), lexical))

    def alignment_result(reason: str) -> ContextualEvidence:
        kind = "phrase" if context.occurrence.token.get("kind") == "phrase" else "word"
        return ContextualEvidence(lexical, word_alignment=WordAlignmentResult(
            "unresolved", reason, kind, WordAlignmentProfile(), lexical))

    # Do not reserve the model slot when the requested analysis has no input.
    if mode == "semantic" and not lexical.assessments:
        return semantic_result("no_candidates", "dictionary_empty")
    if mode == "alignment" and context.target is None:
        return alignment_result(context.target_status)

    def unavailable(reason: str) -> ContextualEvidence:
        if mode == "semantic":
            return semantic_result("unresolved", reason)
        return alignment_result(reason)

    # The new route must not trigger a download. If the existing sentence
    # service is configured to allow downloads we cannot safely share its slot
    # for a cold lookup; keep the lexical result instead of loading a second model.
    if not settings.translation_alignment_local_files_only:
        return unavailable("local_model_required")
    try:
        with embedding_session() as provider:
            if provider is None:
                return unavailable("embedding_busy")
            if mode == "semantic":
                semantic = SemanticRanker(provider).rank_assessments(lexical)
                return ContextualEvidence(lexical, semantic)
            alignment = WordPhraseAligner(provider).align_assessments(lexical)
            return ContextualEvidence(lexical, alignment.semantic, alignment)
    except Exception:
        log.exception("Contextual lookup model analysis failed")
        return unavailable("embedding_unavailable")
