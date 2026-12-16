"""Occurrence-aware lexical WSD (stage 5.5)."""
from .context import WordContext, WordOccurrence, build_context, word_occurrences
from .resolver import CandidateAssessment, WordSenseDisambiguator, WSDResult

__all__ = ["WordContext", "WordOccurrence", "build_context", "word_occurrences",
           "CandidateAssessment", "WordSenseDisambiguator", "WSDResult"]
