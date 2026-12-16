"""Conservative WSD baseline: retain all candidates, allow abstention."""
from collections.abc import Sequence
from dataclasses import dataclass

from ..dictionary_candidates import DictionaryCandidate, lookup_forms
from .context import WordContext
from .lexical import LexicalMatch, LexicalMatcher


@dataclass(frozen=True)
class CandidateAssessment:
    candidate: DictionaryCandidate
    status: str
    matches: tuple[LexicalMatch, ...] = ()


@dataclass(frozen=True)
class WSDResult:
    status: str
    reason: str
    context: WordContext
    assessments: tuple[CandidateAssessment, ...]
    suggested_index: int | None = None


class WordSenseDisambiguator:
    """Suggest a candidate only with unique compatible evidence in a narrow context.

    This is not a calibrated confidence or a word alignment. A translation may
    contain errors or the same gloss may correspond to a different source word.
    """

    def resolve(self, context: WordContext, candidates: Sequence[DictionaryCandidate]) -> WSDResult:
        forms = lookup_forms(context.occurrence.token)
        if any(c.source_lang != context.source_lang or c.headword not in forms for c in candidates):
            raise ValueError("Candidate belongs to a different source word or language")
        assessments = tuple(CandidateAssessment(c, "not_evaluated") for c in candidates)
        def result(status, reason, suggested_index=None):
            return WSDResult(status, reason, context, assessments, suggested_index)

        if not candidates:
            return result("no_candidates", "dictionary_empty")
        target = context.target
        if target is None:
            return result("unresolved", context.target_status)
        if target.lang not in ("ru", "en"):
            return result("unresolved", "unsupported_target_language")
        if not any(c.gloss_lang == target.lang for c in candidates):
            assessments = tuple(CandidateAssessment(c, "different_gloss_language") for c in candidates)
            return result("unresolved", "no_target_language_candidates")

        matcher = LexicalMatcher(target.lang, target.text, target.start)
        evaluated = []
        for candidate in candidates:
            if candidate.gloss_lang != target.lang:
                evaluated.append(CandidateAssessment(candidate, "different_gloss_language"))
                continue
            matches = matcher.match(candidate.gloss)
            status = ("reading_conflict" if candidate.reading_match == "mismatch" else "supported") if matches else "not_found"
            evaluated.append(CandidateAssessment(candidate, status, matches))
        assessments = tuple(evaluated)
        supported = [i for i, a in enumerate(assessments) if a.status == "supported"]
        if not supported:
            reason = "reading_conflict" if any(a.status == "reading_conflict" for a in assessments) else "no_lexical_evidence"
            return result("unresolved", reason)
        if target.scope != "single_sentence":
            return result("unresolved", "alignment_scope_too_broad_or_partial")
        if context.repeated_in_sentence:
            return result("ambiguous", "repeated_lemma_in_sentence")
        if len(supported) != 1:
            return result("ambiguous", "multiple_supported_candidates")
        # A conflicting reading does not establish a sense, but an identical
        # span cannot distinguish unknown-reading and known-mismatch candidates.
        if candidates[supported[0]].reading_match == "unknown" and any(
                a.status == "reading_conflict" for a in assessments):
            return result("ambiguous", "conflicting_reading_evidence")
        return result("suggested", "unique_compatible_lexical_evidence", supported[0])
