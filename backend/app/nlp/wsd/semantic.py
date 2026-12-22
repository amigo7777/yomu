"""Experimental, abstaining semantic ranking over the existing WSD assessments.

Uses a local embedding provider; never calls machine translation or aligns words.
All scores are heuristic similarities, not calibrated probabilities.
"""
from collections.abc import Sequence
from dataclasses import dataclass
import logging
import math

from ..alignment.base import EmbeddingProvider
from ..dictionary_candidates import DictionaryCandidate
from .context import WordContext
from .resolver import CandidateAssessment, WSDResult, WordSenseDisambiguator
from .senses import alternatives as _alternatives, evidence_gloss, preferred_candidate, same_sense


@dataclass(frozen=True)
class SemanticRankingProfile:
    target_weight: float = 0.60
    group_weight: float = 0.65
    lexical_weight: float = 0.05
    min_similarity: float = 0.45
    min_margin: float = 0.05
    max_texts: int = 256
    max_text_chars: int = 2000

    def __post_init__(self):
        weights = (self.target_weight, self.group_weight, self.lexical_weight)
        if any(not math.isfinite(w) or not 0 <= w <= 1 for w in weights):
            raise ValueError("Weights must be finite and between 0 and 1")
        if not math.isfinite(self.min_similarity) or not -1 <= self.min_similarity <= 1:
            raise ValueError("Invalid similarity threshold")
        if not math.isfinite(self.min_margin) or not 0 < self.min_margin <= 2:
            raise ValueError("Margin must be positive and at most 2")
        if any(type(n) is not int or n < 1 for n in (self.max_texts, self.max_text_chars)):
            raise ValueError("Embedding budgets must be positive integers")


@dataclass(frozen=True)
class RankedCandidate:
    # Index into lexical.assessments; never an invented dictionary sense ID.
    candidate_index: int
    gloss: str
    gloss_lang: str
    reading_match: str
    eligible: bool
    group_source_cosine: float
    group_target_cosine: float | None
    best_alternative: str
    alternative_source_cosine: float
    alternative_target_cosine: float | None
    semantic_similarity: float
    lexical_evidence: float
    score: float


@dataclass(frozen=True)
class SemanticRankingResult:
    status: str
    reason: str
    context_mode: str
    profile: SemanticRankingProfile
    lexical: WSDResult
    ranked: tuple[RankedCandidate, ...] = ()
    top_index: int | None = None  # index into lexical.assessments
    margin: float | None = None  # between the first two eligible candidates
    suggested_index: int | None = None
    embedding_text_count: int = 0


def _normalized_vectors(provider: EmbeddingProvider, texts: list[str]) -> dict[str, tuple[float, ...]]:
    raw = list(provider.encode(texts))
    if len(raw) != len(texts):
        raise ValueError("Embedding count mismatch")
    vectors = {}
    dimension = None
    for text, vector in zip(texts, raw):
        v = tuple(float(x) for x in vector)
        norm = math.hypot(*v)
        if not v or not math.isfinite(norm) or norm == 0 or (dimension is not None and len(v) != dimension):
            raise ValueError("Invalid embedding")
        dimension = len(v)
        vectors[text] = tuple(x/norm for x in v)
    return vectors


def _cosine(a: Sequence[float], b: Sequence[float]) -> float:
    return max(-1.0, min(1.0, sum(x*y for x, y in zip(a, b))))


def _lexical_evidence(assessment: CandidateAssessment) -> float:
    if assessment.status != "supported":
        return 0.0
    return max((1.0 if m.match_type == "exact" else 0.75
                for m in assessment.matches if m.match_type in ("exact", "lemma")), default=0.0)


class SemanticRanker:
    """Rank complete gloss groups and alternatives against source/target context.

    The semantic model does not see a verified target word span yet. Never
    promote its suggestion to a final word translation, especially for broad
    alignment units or repeated source lemmas.
    """

    def __init__(self, provider: EmbeddingProvider, profile: SemanticRankingProfile | None = None):
        self.provider = provider
        self.profile = profile or SemanticRankingProfile()
        self.wsd = WordSenseDisambiguator()

    def rank(self, context: WordContext, candidates: Sequence[DictionaryCandidate]) -> SemanticRankingResult:
        return self.rank_assessments(self.wsd.resolve(context, candidates))

    def rank_assessments(self, lexical: WSDResult) -> SemanticRankingResult:
        """Reuse the lexical baseline rather than modify or override it."""
        p = self.profile
        context = lexical.context
        target = context.target
        narrow = target is not None and target.scope == "single_sentence" and bool(target.text.strip())
        mode = "source_and_target" if narrow else "source_only"
        def result(status, reason, **kwargs):
            return SemanticRankingResult(status, reason, mode, p, lexical, **kwargs)

        if not lexical.assessments:
            return result("no_candidates", "dictionary_empty")
        source = context.source_text
        if not source.strip():
            return result("unresolved", "missing_source_context")
        target_text = target.text if narrow else None
        # Include the complete group even when an alternative is shared by
        # multiple senses, otherwise their semantic scores could be identical.
        candidates = [a.candidate for a in lexical.assessments]
        groups = [evidence_gloss(a.candidate, a.excluded_alternatives).strip() for a in lexical.assessments]
        alternatives = [_alternatives(g) for g in groups]
        if not all(g and parts for g, parts in zip(groups, alternatives)):
            return result("unresolved", "empty_gloss")
        texts = list(dict.fromkeys([source] + ([target_text] if target_text else [])
                                   + groups + [part for parts in alternatives for part in parts]))
        count = len(texts)
        if count > p.max_texts or any(len(text) > p.max_text_chars for text in texts):
            # Do not silently drop competitors, split input, or truncate.
            return result("unresolved", "embedding_budget_exceeded", embedding_text_count=count)
        try:
            vectors = _normalized_vectors(self.provider, texts)
        except Exception:
            # Expected for missing model files, overlong tokenizer inputs, or
            # invalid vectors. Never change the retained lexical result.
            # Log the failure locally for diagnostics.
            logging.getLogger(__name__).exception("Semantic ranking embeddings unavailable")
            return result("unresolved", "embedding_unavailable", embedding_text_count=count)

        def similarities(text: str) -> tuple[float, float | None, float]:
            s = _cosine(vectors[source], vectors[text])
            t = _cosine(vectors[target_text], vectors[text]) if target_text else None
            combined = (1-p.target_weight)*s + p.target_weight*t if t is not None else s
            return s, t, combined

        rows = []
        for i, (assessment, group, parts) in enumerate(zip(lexical.assessments, groups, alternatives)):
            c = assessment.candidate
            gs, gt, g = similarities(group)
            # Deterministic tie handling follows original alternative order.
            best, (a_s, a_t, a) = max(((part, similarities(part)) for part in parts), key=lambda x: x[1][2])
            semantic = p.group_weight*g + (1-p.group_weight)*a
            evidence = _lexical_evidence(assessment) if narrow and not context.repeated_in_sentence else 0.0
            score = (1-p.lexical_weight)*semantic + p.lexical_weight*evidence
            rows.append(RankedCandidate(i, c.gloss, c.gloss_lang, c.reading_match,
                                        c.reading_match != "mismatch", gs, gt, best, a_s, a_t,
                                        semantic, evidence, score))

        # Incompatible readings are retained but are not selection candidates.
        ranked = tuple(sorted(rows, key=lambda row: (not row.eligible, -row.score, row.candidate_index)))
        eligible = [r for r in ranked if r.eligible]
        top = eligible[0] if eligible else None
        # Compare distinct senses, not two language representations of the
        # same explicitly identified native sense. Keep all original scores.
        competitor = next((r for r in eligible[1:] if not same_sense(
            candidates, top.candidate_index, r.candidate_index)), None) if top else None
        margin = top.score-competitor.score if competitor is not None else None
        details = dict(ranked=ranked, top_index=top.candidate_index if top else None, margin=margin,
                       embedding_text_count=count)
        if top is None:
            return result("unresolved", "reading_conflict", **details)
        if not narrow:
            return result("unresolved", context.target_status if target is None else "alignment_scope_too_broad_or_partial",
                          **details)
        if context.repeated_in_sentence:
            return result("ambiguous", "repeated_lemma_in_sentence", **details)
        if lexical.suggested_index is not None and not same_sense(candidates, lexical.suggested_index, top.candidate_index):
            return result("ambiguous", "lexical_semantic_conflict", **details)
        if any(not r.eligible and r.score > top.score for r in ranked):
            return result("ambiguous", "reading_semantic_conflict", **details)
        if top.reading_match == "unknown" and any(a.status == "reading_conflict" for a in lexical.assessments):
            return result("ambiguous", "conflicting_reading_evidence", **details)
        if margin is None:
            return result("unresolved", "no_competing_candidate", **details)
        if top.semantic_similarity < p.min_similarity:
            return result("unresolved", "low_semantic_similarity", **details)
        if margin < p.min_margin:
            return result("ambiguous", "small_score_margin", **details)
        suggestion = preferred_candidate(candidates, [r.candidate_index for r in eligible], target.lang)
        return result("suggested", "semantic_threshold_and_margin_met", suggested_index=suggestion, **details)
