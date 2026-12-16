import unittest
from dataclasses import replace
from unittest.mock import Mock

from app.nlp.dictionary_candidates import LexicalRecord, build_candidates
from app.nlp.wsd import build_context, word_occurrences
from app.nlp.wsd.semantic import SemanticRanker, SemanticRankingProfile
from scripts.evaluate_semantic_ranking import CASES, evaluate_case, summarize


def context(target="Он поднял руку.", target_lang="ru", repeated=False):
    source = "手を上げた。"
    token = {"s": "手", "l": "手", "r": "て", "t": "w"}
    # A complete source stream with exact offsets, independent of UniDic.
    occurrence = word_occurrences(source, [token, {"s": source[1:], "t": "x"}])
    ctx = build_context(source, "ja", occurrence, 0, translation=target, target_lang=target_lang)
    return replace(ctx, repeated_in_sentence=repeated)


def candidates(ctx, *glosses, reading="て", lang="en"):
    return build_candidates("ja", ctx.occurrence.token, [
        LexicalRecord("dictionary", 1, "手", reading, {lang: list(glosses)}),
    ])


class TableEncoder:
    """Synthetic vectors test arithmetic/abstention, not actual LaBSE quality."""
    def __init__(self, vectors, default=(0, 1)):
        self.vectors = vectors
        self.default = default
        self.calls = []

    def encode(self, texts):
        self.calls.append(list(texts))
        return [self.vectors.get(text, self.default) for text in texts]


class SemanticRankingTests(unittest.TestCase):
    def test_cross_language_ranking_and_retains_lexical(self):
        ctx = context()
        cs = candidates(ctx, "hand; arm", "means; way")
        provider = TableEncoder({ctx.source_text: (2, 0), ctx.target.text: (4, 0),
                                 "hand; arm": (3, 0), "hand": (1, 0), "arm": (1, 0)})
        result = SemanticRanker(provider).rank(ctx, cs)
        self.assertEqual(result.status, "suggested")
        self.assertEqual(result.lexical.reason, "no_target_language_candidates")
        self.assertEqual(cs[result.suggested_index].gloss, "hand; arm")
        self.assertEqual(result.ranked[0].semantic_similarity, 1.0)
        self.assertEqual(result.ranked[0].lexical_evidence, 0)
        self.assertEqual(result.ranked[0].score, .95)
        self.assertEqual(result.context_mode, "source_and_target")
        self.assertEqual(len(result.lexical.assessments), len(cs))
        self.assertEqual(len(provider.calls), 1)
        self.assertEqual(len(provider.calls[0]), len(set(provider.calls[0])))

    def test_two_contexts_change_top_gloss(self):
        physical = context()
        abstract = context("Есть способ решить проблему.")
        encoder = TableEncoder({physical.source_text: (1, 1), physical.target.text: (1, 0),
                                abstract.target.text: (0, 1), "hand": (1, 0), "means": (0, 1)})
        ranker = SemanticRanker(encoder)
        for ctx, expected in [(physical, "hand"), (abstract, "means")]:
            cs = candidates(ctx, "hand", "means")
            result = ranker.rank(ctx, cs)
            self.assertEqual(cs[result.top_index].gloss, expected)
            self.assertEqual(result.status, "suggested")

    def test_shared_alternative_group_distinguishes(self):
        ctx = context("Raise your hand.", target_lang="en")
        cs = candidates(ctx, "hand; arm", "hand; worker; help")
        provider = TableEncoder({ctx.source_text: (1, 0), ctx.target.text: (1, 0),
                                 "hand": (1, 0), "hand; arm": (1, 0)})
        result = SemanticRanker(provider).rank(ctx, cs)
        self.assertEqual(result.lexical.status, "ambiguous")
        self.assertEqual([r.best_alternative for r in result.ranked], ["hand", "hand"])
        self.assertEqual([r.lexical_evidence for r in result.ranked], [1, 1])
        self.assertEqual(result.status, "suggested")
        self.assertEqual(cs[result.suggested_index].gloss, "hand; arm")
        self.assertEqual(provider.calls[0].count("hand"), 1)

    def test_group_and_source_target_weights(self):
        ctx = context()
        cs = candidates(ctx, "hand; arm", "way")
        provider = TableEncoder({ctx.source_text: (1, 0), ctx.target.text: (0, 1),
                                 "hand; arm": (1, 0), "hand": (0, 1)})
        profile = SemanticRankingProfile(target_weight=.75, group_weight=.6, lexical_weight=0,
                                         min_similarity=0, min_margin=.01)
        result = SemanticRanker(provider, profile).rank(ctx, cs)
        row = next(r for r in result.ranked if r.gloss == "hand; arm")
        self.assertEqual(row.group_source_cosine, 1.0)
        self.assertEqual(row.group_target_cosine, 0.0)
        self.assertEqual(row.alternative_target_cosine, 1.0)
        self.assertAlmostEqual(row.semantic_similarity, .6*.25+.4*.75)

    def test_exact_tie_does_not_choose_first(self):
        ctx = context()
        cs = candidates(ctx, "hand", "way")
        result = SemanticRanker(TableEncoder({}, default=(1, 0))).rank(ctx, cs)
        self.assertEqual(result.reason, "small_score_margin")
        self.assertEqual(result.margin, 0)
        self.assertIsNone(result.suggested_index)

    def test_low_semantic_similarity(self):
        ctx = context()
        cs = candidates(ctx, "hand", "way")
        provider = TableEncoder({ctx.source_text: (1, 0), ctx.target.text: (1, 0),
                                 "way": (-1, 0)})
        result = SemanticRanker(provider).rank(ctx, cs)
        self.assertEqual(result.reason, "low_semantic_similarity")
        self.assertIsNone(result.suggested_index)

    def test_lexical_semantic_conflict_abstains(self):
        ctx = context("Raise your hand.", target_lang="en")
        cs = candidates(ctx, "hand", "way")
        provider = TableEncoder({ctx.source_text: (1, 0), ctx.target.text: (1, 0), "way": (1, 0)})
        result = SemanticRanker(provider).rank(ctx, cs)
        self.assertEqual(cs[result.lexical.suggested_index].gloss, "hand")
        self.assertEqual(cs[result.top_index].gloss, "way")
        self.assertEqual(result.reason, "lexical_semantic_conflict")
        self.assertIsNone(result.suggested_index)

    def test_reading_mismatch_retained_never_suggested(self):
        ctx = context()
        cs = candidates(ctx, "hand", "way") + candidates(ctx, "arm", reading="しゅ")
        provider = TableEncoder({ctx.source_text: (1, 0), ctx.target.text: (1, 0), "arm": (1, 0)})
        result = SemanticRanker(provider).rank(ctx, cs)
        self.assertEqual(result.ranked[-1].gloss, "arm")
        self.assertFalse(result.ranked[-1].eligible)
        self.assertEqual(result.reason, "reading_semantic_conflict")
        self.assertIsNone(result.suggested_index)
        self.assertEqual(len(result.ranked), 3)

    def test_all_readings_incompatible(self):
        ctx = context()
        result = SemanticRanker(TableEncoder({})).rank(ctx, candidates(ctx, "hand", reading="しゅ"))
        self.assertEqual(result.reason, "reading_conflict")
        self.assertIsNone(result.top_index)
        self.assertEqual(len(result.ranked), 1)

    def test_one_candidate_has_no_margin(self):
        ctx = context()
        result = SemanticRanker(TableEncoder({})).rank(ctx, candidates(ctx, "hand"))
        self.assertEqual(result.reason, "no_competing_candidate")
        self.assertIsNone(result.margin)
        self.assertIsNone(result.suggested_index)

    def test_source_only_rank_without_suggestion(self):
        ctx = context(None)
        provider = TableEncoder({ctx.source_text: (1, 0), "hand": (1, 0)})
        result = SemanticRanker(provider).rank(ctx, candidates(ctx, "hand", "way"))
        self.assertEqual(result.context_mode, "source_only")
        self.assertEqual(result.reason, "missing_translation")
        self.assertIsNone(result.suggested_index)
        self.assertIsNone(result.ranked[0].group_target_cosine)
        self.assertEqual(result.ranked[0].gloss, "hand")

    def test_broad_target_not_encoded(self):
        for scope in ("multiple_sentences", "partial_sentence"):
            ctx = context()
            ctx = replace(ctx, target=replace(ctx.target, scope=scope))
            provider = TableEncoder({ctx.source_text: (1, 0), "hand": (1, 0)})
            result = SemanticRanker(provider).rank(ctx, candidates(ctx, "hand", "way"))
            self.assertNotIn(ctx.target.text, provider.calls[0])
            self.assertEqual(result.reason, "alignment_scope_too_broad_or_partial")
            self.assertIsNone(result.suggested_index)

    def test_repeated_lemma_abstains(self):
        ctx = context(repeated=True)
        provider = TableEncoder({ctx.source_text: (1, 0), ctx.target.text: (1, 0), "hand": (1, 0)})
        result = SemanticRanker(provider).rank(ctx, candidates(ctx, "hand", "way"))
        self.assertEqual(result.reason, "repeated_lemma_in_sentence")
        self.assertIsNone(result.suggested_index)

    def test_no_candidates_does_not_load_model(self):
        provider = Mock()
        result = SemanticRanker(provider).rank(context(), [])
        self.assertEqual(result.status, "no_candidates")
        provider.encode.assert_not_called()

    def test_budget_refuses_instead_of_dropping_competitors(self):
        ctx = context()
        provider = Mock()
        profile = SemanticRankingProfile(max_texts=2)
        cs = candidates(ctx, "hand", "way")
        result = SemanticRanker(provider, profile).rank(ctx, cs)
        self.assertEqual(result.reason, "embedding_budget_exceeded")
        self.assertEqual(len(result.lexical.assessments), 2)
        self.assertEqual(result.ranked, ())
        provider.encode.assert_not_called()

    def test_unavailable_embedding_keeps_lexical_suggestion(self):
        ctx = context("Raise your hand.", target_lang="en")
        provider = Mock()
        provider.encode.side_effect = RuntimeError("model unavailable")
        result = SemanticRanker(provider).rank(ctx, candidates(ctx, "hand", "way"))
        self.assertEqual(result.reason, "embedding_unavailable")
        self.assertEqual(result.lexical.status, "suggested")
        self.assertIsNone(result.suggested_index)

    def test_bad_vectors_not_ranked(self):
        ctx = context()
        for vectors in [[], [(0, 0)]*4, [(float("nan"), 1)]*4, [(1, 0), (1,), (1, 0), (1, 0)]]:
            provider = Mock()
            provider.encode.return_value = vectors
            with self.subTest(vectors=vectors):
                result = SemanticRanker(provider).rank(ctx, candidates(ctx, "hand", "way"))
                self.assertEqual(result.reason, "embedding_unavailable")
                self.assertEqual(result.ranked, ())

    def test_profile_validation(self):
        for kwargs in [{"target_weight": -1}, {"group_weight": float("nan")},
                       {"min_margin": 0}, {"min_similarity": 1.1}, {"max_texts": 0},
                       {"max_text_chars": 2.5}]:
            with self.subTest(kwargs=kwargs), self.assertRaises(ValueError):
                SemanticRankingProfile(**kwargs)


class BenchmarkTests(unittest.TestCase):
    def test_all_cases_analyze_and_ties_not_counted_as_top1(self):
        # Remove lexical bonuses to deliberately make every candidate tie.
        ranker = SemanticRanker(TableEncoder({}, default=(1, 0)), SemanticRankingProfile(lexical_weight=0))
        rows = [evaluate_case(case, ranker) for case in CASES]
        summary = summarize(rows)
        self.assertEqual(summary["cases"], 8)
        self.assertEqual(summary["ranked_cases"], 8)
        self.assertEqual(summary["top1_correct"], 0)
        self.assertEqual(summary["suggestions"], 0)
        self.assertIsNone(summary["suggestion_precision"])

    def test_metrics_distinguish_accuracy_and_coverage(self):
        rows = [
            {"expected_rank": 1, "expected": "hand", "suggested": "hand", "reason": "ok"},
            {"expected_rank": 1, "expected": "way", "suggested": None, "reason": "small_score_margin"},
            {"expected_rank": 2, "expected": "arm", "suggested": "hand", "reason": "ok"},
        ]
        metrics = summarize(rows)
        self.assertEqual(metrics["top1_accuracy"], 2/3)
        self.assertEqual(metrics["mean_reciprocal_rank"], 2.5/3)
        self.assertEqual(metrics["suggestion_coverage"], 2/3)
        self.assertEqual(metrics["suggestion_precision"], .5)
