"""Offline completeness checks on a source/translation paragraph pair.

Semantic support is a non-monotonic, bidirectional candidate search using
the same span embeddings as TranslationAligner, not a forced DP path.
Every signal is for human review, never a correction or a quality guarantee.
"""
from __future__ import annotations

from dataclasses import dataclass
import math

from .alignment.base import EmbeddingProvider
from .alignment.scorer import AlignmentProfile, AlignmentScorer
from .translation_checks import (
    _sentences, flag, negation_check, numeric_check, provenance_check, repetition_check, script_check, span,
)
from ..providers.languages import validate_pair


@dataclass(frozen=True, slots=True)
class QualityProfile:
    similarity_threshold: float = 0.55
    max_group_size: int = 3
    max_sentences: int = 32
    max_chars: int = 2000

    def __post_init__(self):
        if not math.isfinite(self.similarity_threshold) or not 0 <= self.similarity_threshold <= 1:
            raise ValueError("Similarity threshold must be between 0 and 1")
        for value, maximum in [(self.max_group_size, 4), (self.max_sentences, 64), (self.max_chars, 10000)]:
            if type(value) is not int or not 1 <= value <= maximum:
                raise ValueError("Invalid quality-check budget")


def _best_coverage(source, target, source_lang, target_lang, provider, profile):
    ss, ts = _sentences(source, source_lang), _sentences(target, target_lang)
    if not ss or not ts:
        return {"status": "not_applicable", "reason": "no_sentence_content"}, []
    if max(len(ss), len(ts)) > profile.max_sentences:
        return {"status": "skipped_limit", "reason": "sentence_budget"}, []
    scorer = AlignmentScorer(provider, [s.text for s in ss], [s.text for s in ts],
                             profile.max_group_size, AlignmentProfile())
    flags = []
    coverage = {}
    for reverse, query, candidates, query_text, candidate_text in (
        (False, ss, ts, source, target), (True, ts, ss, target, source),
    ):
        scores = []
        side = "target" if reverse else "source"
        for i, sentence in enumerate(query):
            best = None
            # Prefer smaller, earlier spans on exact ties. No monotonic
            # ordering assumption: both directions can detect reordering.
            for size in range(1, min(profile.max_group_size, len(candidates)) + 1):
                for j in range(len(candidates) - size + 1):
                    similarity = scorer.cosine(j, i, size, 1) if reverse else scorer.cosine(i, j, 1, size)
                    if best is None or similarity > best[0]:
                        best = (similarity, j, size)
            similarity, j, size = best
            opposing = candidates[j:j+size]
            query_span = span(query_text, sentence.start, sentence.end)
            best_span = span(candidate_text, opposing[0].start, opposing[-1].end)
            supported = similarity >= profile.similarity_threshold
            scores.append({"sentence_index": sentence.index, "sentence": query_span,
                           "best_opposing_span": best_span, "best_opposing_indices": [s.index for s in opposing],
                           "similarity": similarity, "supported": supported})
            if not supported:
                flags.append(flag("possible_addition" if reverse else "possible_omission",
                                  [best_span] if reverse else [query_span],
                                  [query_span] if reverse else [best_span],
                                  best_similarity=similarity, threshold=profile.similarity_threshold,
                                  query_side=side, opposing_span_is_best_candidate_not_confirmed_match=True))
        coverage[side] = scores
    return {"status": "completed", "similarity_threshold": profile.similarity_threshold,
            "source_sentence_count": len(ss), "target_sentence_count": len(ts),
            "coverage": coverage}, flags


class TranslationQualityChecker:
    def __init__(self, embedding_provider: EmbeddingProvider | None = None, profile: QualityProfile | None = None):
        self.provider = embedding_provider
        self.profile = profile or QualityProfile()

    def check(self, source: str, target: str, source_lang: str, target_lang: str, *, groups=None) -> dict:
        validate_pair(source_lang, target_lang)
        if not isinstance(source, str) or not source.strip() or not isinstance(target, str):
            raise ValueError("Expected nonempty source and string translation")
        checks, flags = {}, []
        if max(len(source), len(target)) > self.profile.max_chars:
            return {"status": "incomplete", "offset_encoding": "unicode_codepoint",
                    "checks": {"budget": {"status": "skipped_limit", "reason": "character_budget"}}, "flags": []}
        if not target.strip():
            flags.append(flag("empty_translation", [span(source, 0, len(source))]))
            checks["structure"] = {"status": "completed"}
            for name in ("numeric", "negation", "semantic"):
                checks[name] = {"status": "not_applicable", "reason": "empty_translation"}
        else:
            checks["numeric"], numerical = numeric_check(source, target)
            flags.extend(numerical)
            try:
                checks["negation"], negation = negation_check(source, target, source_lang, target_lang)
                flags.extend(negation)
            except Exception as exc:
                checks["negation"] = {"status": "error", "error_type": type(exc).__name__, "message": str(exc)[:300]}
            flags.extend(script_check(source, target, source_lang))
            flags.extend(repetition_check(source, target, source_lang, target_lang))
            if any(c.isalnum() for c in source) and not any(c.isalnum() for c in target):
                flags.append(flag("possible_empty_content", [span(source, 0, len(source))], [span(target, 0, len(target))]))
            checks["structure"] = {"status": "completed",
                                   "source_chars": len(source), "target_chars": len(target)}
            if self.provider is None:
                checks["semantic"] = {"status": "disabled"}
            else:
                try:
                    checks["semantic"], semantic = _best_coverage(
                        source, target, source_lang, target_lang, self.provider, self.profile)
                    flags.extend(semantic)
                except Exception as exc:
                    checks["semantic"] = {"status": "error", "error_type": type(exc).__name__, "message": str(exc)[:300]}
        try:
            checks["provenance"], provenance = provenance_check(source, target, groups)
            flags.extend(provenance)
        except ValueError as exc:
            checks["provenance"] = {"status": "error", "error_type": type(exc).__name__, "message": str(exc)}
        incomplete = any(c["status"] in {"error", "skipped_limit"} for c in checks.values())
        return {"status": "incomplete" if incomplete else "review" if flags else "no_flags",
                "offset_encoding": "unicode_codepoint", "checks": checks, "flags": flags}
