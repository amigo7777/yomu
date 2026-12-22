"""Experimental occurrence-to-target-span alignment (word or selected source phrase).

No monotonic word-order assumption, fabricated translation, or final reader UI action.
Spans are exact Unicode code point offsets in the original full texts.
"""
from collections.abc import Sequence
from dataclasses import dataclass
import logging
import math
import re

from ..alignment.base import EmbeddingProvider
from ..dictionary_candidates import DictionaryCandidate
from .context import TargetContext, WordContext, WordOccurrence, word_occurrences
from .resolver import WSDResult, WordSenseDisambiguator
from .senses import evidence_gloss, preferred_candidate, same_sense
from .semantic import (
    SemanticRanker, SemanticRankingResult, _alternatives, _cosine, _normalized_vectors,
)

log = logging.getLogger(__name__)
# Keep compounds and contractions intact; punctuation separates runs. A target
# segmenter for non-whitespace writing systems is a separate extension.
_WORD = re.compile(r"[^\W_]+(?:[-’'][^\W_]+)*", re.UNICODE)
_SUPPORTED_TARGET_LANGS = frozenset(("ru", "en"))


@dataclass(frozen=True)
class TargetSpan:
    text: str
    start: int
    end: int
    word_count: int


@dataclass(frozen=True)
class WordAlignmentProfile:
    source_weight: float = 0.30
    gloss_weight: float = 0.55
    context_weight: float = 0.15
    gloss_group_weight: float = 0.35
    lexical_weight: float = 0.10
    length_penalty: float = 0.025
    min_similarity: float = 0.45
    min_margin: float = 0.04
    min_candidate_margin: float = 0.04
    max_span_words: int = 4
    max_spans: int = 256
    max_texts: int = 384
    max_text_chars: int = 2000

    def __post_init__(self):
        weights = (self.source_weight, self.gloss_weight, self.context_weight,
                   self.gloss_group_weight, self.lexical_weight)
        if any(not math.isfinite(w) or not 0 <= w <= 1 for w in weights):
            raise ValueError("Invalid weight")
        if not math.isclose(sum(weights[:3]), 1.0):
            raise ValueError("Source, gloss and context weights must sum to one")
        if not math.isfinite(self.length_penalty) or not 0 <= self.length_penalty <= 1:
            raise ValueError("Invalid length penalty")
        if not math.isfinite(self.min_similarity) or not -1 <= self.min_similarity <= 1:
            raise ValueError("Invalid similarity threshold")
        if any(not math.isfinite(m) or not 0 < m <= 2 for m in (self.min_margin, self.min_candidate_margin)):
            raise ValueError("Invalid margin")
        if any(type(n) is not int or n < 1 for n in
               (self.max_span_words, self.max_spans, self.max_texts, self.max_text_chars)):
            raise ValueError("Budgets must be positive integers")


@dataclass(frozen=True)
class SpanCandidateScore:
    candidate_index: int  # index into lexical.assessments, not a JMdict sense ID
    gloss: str
    gloss_lang: str
    group_cosine: float
    best_alternative: str
    alternative_cosine: float
    gloss_similarity: float
    context_similarity: float
    semantic_similarity: float
    lexical_evidence: float
    score: float


@dataclass(frozen=True)
class RankedSpan:
    span: TargetSpan
    source_cosine: float
    semantic_similarity: float
    score: float
    candidate_scores: tuple[SpanCandidateScore, ...]


@dataclass(frozen=True)
class WordAlignmentResult:
    status: str
    reason: str
    source_kind: str
    profile: WordAlignmentProfile
    lexical: WSDResult
    semantic: SemanticRankingResult | None = None
    ranked_spans: tuple[RankedSpan, ...] = ()
    margin: float | None = None
    suggested_span: TargetSpan | None = None
    suggested_candidate_index: int | None = None
    candidate_reason: str | None = None
    candidate_margin: float | None = None
    embedding_text_count: int = 0  # additional unique texts, not stage 5.6 count
    offset_encoding: str = "unicode_codepoint"


def phrase_occurrences(text: str, tokens: Sequence[dict], phrase: str) -> list[WordOccurrence]:
    """Find explicit source phrases at word/morpheme boundaries, not substrings.

    A phrase is an analysis request, not a new dictionary lemma. Whitespace
    inside a phrase is allowed, but punctuation/non-word tokens are not crossed.
    """
    word_occurrences(text, tokens)  # validate the complete token stream
    if not phrase or phrase != phrase.strip() or "\n" in phrase or "\r" in phrase:
        raise ValueError("Invalid source phrase")
    starts, ends, barriers = set(), set(), []
    pos = 0
    for token in tokens:
        surface = token["s"]
        end = pos+len(surface)
        if token.get("t") == "w":
            starts.add(pos)
            ends.add(end)
            parts = token.get("m") or ()
            forms = [p.get("f") for p in parts]
            if forms and all(isinstance(f, str) and f for f in forms) and "".join(forms) == surface:
                cursor = pos
                for form in forms:
                    starts.add(cursor)
                    cursor += len(form)
                    ends.add(cursor)
        elif not surface.isspace() or "\n" in surface or "\r" in surface:
            barriers.append((pos, end))
        pos = end
    found = []
    cursor = 0
    while (start := text.find(phrase, cursor)) >= 0:
        end = start+len(phrase)
        if start in starts and end in ends and not any(a < end and start < b for a,b in barriers):
            found.append(WordOccurrence(start, end, {"s": phrase, "l": phrase, "t": "w", "kind": "phrase"}))
        cursor = start+1
    return found


def target_spans(target: TargetContext, max_words: int) -> list[TargetSpan]:
    """Enumerate position-preserving contiguous n-grams separated by whitespace."""
    if target.lang not in _SUPPORTED_TARGET_LANGS:
        raise ValueError("Unsupported target language")
    if type(max_words) is not int or max_words < 1:
        raise ValueError("Invalid max_words")
    if target.end-target.start != len(target.text) or target.start < 0:
        raise ValueError("Invalid target offsets")
    words = list(_WORD.finditer(target.text))
    spans = []
    for i, first in enumerate(words):
        for j in range(i, min(i+max_words, len(words))):
            last = words[j]
            if j > i:
                gap = target.text[words[j-1].end():last.start()]
                if not gap.isspace() or "\n" in gap or "\r" in gap:
                    break
            start, end = first.start(), last.end()
            spans.append(TargetSpan(target.text[start:end], target.start+start, target.start+end, j-i+1))
    return spans


class WordPhraseAligner:
    """Rank target spans jointly with dictionary candidates and stage 5.6 context."""

    def __init__(self, provider: EmbeddingProvider, profile: WordAlignmentProfile | None = None):
        self.provider = provider
        self.profile = profile or WordAlignmentProfile()
        self.ranker = SemanticRanker(provider)
        self.wsd = WordSenseDisambiguator()

    def align(self, context: WordContext, candidates: Sequence[DictionaryCandidate] = ()) -> WordAlignmentResult:
        lexical = self.wsd.resolve(context, candidates)
        return self.align_assessments(lexical)

    def align_assessments(self, lexical: WSDResult) -> WordAlignmentResult:
        """Reuse an existing lexical result without repeating dictionary evidence checks."""
        return self._align(lexical, None)

    def align_ranked(self, semantic: SemanticRankingResult) -> WordAlignmentResult:
        """Reuse the previous semantic result when it is already available."""
        return self._align(semantic.lexical, semantic)

    def _align(self, lexical: WSDResult, semantic: SemanticRankingResult | None) -> WordAlignmentResult:
        p = self.profile
        ctx = lexical.context
        kind = "phrase" if ctx.occurrence.token.get("kind") == "phrase" else "word"
        def result(status, reason, **details):
            return WordAlignmentResult(status, reason, kind, p, lexical, semantic, **details)

        source = ctx.occurrence.token.get("s")
        a, b = ctx.occurrence.start-ctx.source_start, ctx.occurrence.end-ctx.source_start
        if not isinstance(source, str) or not (0 <= a < b <= len(ctx.source_text)) or ctx.source_text[a:b] != source:
            raise ValueError("Invalid source occurrence")
        target = ctx.target
        if target is None:
            return result("unresolved", ctx.target_status)
        if target.lang not in _SUPPORTED_TARGET_LANGS:
            return result("unresolved", "unsupported_target_language")
        if len(target.text) > p.max_text_chars:
            return result("unresolved", "span_budget_exceeded")
        spans = target_spans(target, p.max_span_words)
        if not spans:
            return result("unresolved", "no_target_spans")
        if len(spans) > p.max_spans:
            return result("unresolved", "span_budget_exceeded")

        compatible = [i for i, a in enumerate(lexical.assessments) if a.candidate.reading_match != "mismatch"]
        if lexical.assessments and not compatible:
            return result("unresolved", "reading_conflict")
        # No context prior is fabricated for a phrase or a word absent from the dictionary.
        if compatible:
            if semantic is None:
                semantic = self.ranker.rank_assessments(lexical)
            prior = {r.candidate_index: r.semantic_similarity for r in semantic.ranked if r.eligible}
            if not all(i in prior for i in compatible):
                return result("unresolved", "embedding_unavailable" if semantic.reason == "embedding_unavailable"
                              else "semantic_ranking_unavailable")
        else:
            prior = {}

        candidates = [a.candidate for a in lexical.assessments]
        groups = {i: evidence_gloss(candidates[i], lexical.assessments[i].excluded_alternatives).strip()
                  for i in compatible}
        alternatives = {i: _alternatives(group) for i, group in groups.items()}
        texts = list(dict.fromkeys([source] + [span.text for span in spans]
                                   + list(groups.values()) + [v for parts in alternatives.values() for v in parts]))
        count = len(texts)
        if count > p.max_texts or any(len(text) > p.max_text_chars for text in texts):
            return result("unresolved", "embedding_budget_exceeded", embedding_text_count=count)
        try:
            vectors = _normalized_vectors(self.provider, texts)
        except Exception:
            log.exception("Word alignment embeddings unavailable")
            return result("unresolved", "embedding_unavailable", embedding_text_count=count)

        rows = []
        for span in spans:
            source_cos = _cosine(vectors[source], vectors[span.text])
            penalty = p.length_penalty*(span.word_count-1)
            pairs = []
            for i in compatible:
                assessment = lexical.assessments[i]
                c = assessment.candidate
                group_cos = _cosine(vectors[groups[i]], vectors[span.text])
                best, alt_cos = max(((part, _cosine(vectors[part], vectors[span.text]))
                                    for part in alternatives[i]), key=lambda item: item[1])
                gloss_sim = p.gloss_group_weight*group_cos+(1-p.gloss_group_weight)*alt_cos
                sim = p.source_weight*source_cos+p.gloss_weight*gloss_sim+p.context_weight*prior[i]
                # Whole-span lexical evidence only; a larger span cannot claim
                # evidence for a nested shorter match.
                evidence = max((1.0 if m.match_type == "exact" else .75 for m in assessment.matches
                                if assessment.status == "supported" and m.target_start == span.start
                                and m.target_end == span.end and m.target_text == span.text), default=0.0)
                score = (1-p.lexical_weight)*sim+p.lexical_weight*evidence-penalty
                pairs.append(SpanCandidateScore(i, c.gloss, c.gloss_lang, group_cos, best, alt_cos,
                                                gloss_sim, prior[i], sim, evidence, score))
            ordered = tuple(sorted(pairs, key=lambda pair: (-pair.score, pair.candidate_index)))
            sim = ordered[0].semantic_similarity if ordered else source_cos
            score = ordered[0].score if ordered else source_cos-penalty
            rows.append(RankedSpan(span, source_cos, sim, score, ordered))
        ranked = tuple(sorted(rows, key=lambda row: (-row.score, row.span.start, row.span.end)))
        top = ranked[0]
        margin = top.score-ranked[1].score if len(ranked) > 1 else None
        details = dict(ranked_spans=ranked, margin=margin, embedding_text_count=count)
        if target.scope != "single_sentence":
            return result("unresolved", "alignment_scope_too_broad_or_partial", **details)
        if ctx.repeated_in_sentence:
            return result("ambiguous", "repeated_source_in_sentence", **details)
        if top.semantic_similarity < p.min_similarity:
            return result("unresolved", "low_span_similarity", **details)
        if margin is None:
            return result("unresolved", "no_competing_span", **details)
        if margin < p.min_margin:
            other = ranked[1].span
            overlap = top.span.start < other.end and other.start < top.span.end
            return result("ambiguous", "ambiguous_span_boundary" if overlap else "small_span_margin", **details)

        # Span localization and sense selection are separate decisions. The same
        # target text can support several dictionary groups.
        suggestion = None
        candidate_reason = "no_dictionary_candidates"
        candidate_margin = None
        if top.candidate_scores:
            pair = top.candidate_scores[0]
            alternatives_on_span = [r for r in top.candidate_scores[1:]
                                    if not same_sense(candidates, pair.candidate_index, r.candidate_index)]
            candidate_margin = pair.score-alternatives_on_span[0].score if alternatives_on_span else None
            previous = (lexical.suggested_index, semantic.suggested_index if semantic else None)
            if any(index is not None and not same_sense(candidates, index, pair.candidate_index) for index in previous):
                candidate_reason = "context_span_candidate_conflict"
            elif candidate_margin is None:
                candidate_reason = "no_competing_candidate"
            elif candidate_margin < p.min_candidate_margin:
                candidate_reason = "small_candidate_margin"
            elif semantic is not None and semantic.reason in ("reading_semantic_conflict", "conflicting_reading_evidence"):
                candidate_reason = "reading_conflict"
            else:
                suggestion = preferred_candidate(candidates, [r.candidate_index for r in top.candidate_scores], target.lang)
                candidate_reason = "span_candidate_margin_met"
        return result("suggested", "span_threshold_and_margin_met", suggested_span=top.span,
                      suggested_candidate_index=suggestion, candidate_reason=candidate_reason,
                      candidate_margin=candidate_margin, **details)
