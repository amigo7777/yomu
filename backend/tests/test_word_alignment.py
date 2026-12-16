import unittest
from dataclasses import replace
from unittest.mock import Mock

from app.nlp import analyze
from app.nlp.dictionary_candidates import LexicalRecord, build_candidates
from app.nlp.wsd import build_context, word_occurrences
from app.nlp.wsd.context import TargetContext
from app.nlp.wsd.semantic import SemanticRanker
from app.nlp.wsd.word_alignment import WordAlignmentProfile, WordPhraseAligner, phrase_occurrences, target_spans
from scripts.evaluate_word_alignment import CASES_WITH_SPANS, evaluate_case, summarize


class TableEncoder:
    """Controlled embeddings test ranking logic, not LaBSE quality."""
    def __init__(self, vectors, default=(0, 1)):
        self.vectors = vectors
        self.default = default
        self.calls = []

    def encode(self, texts):
        self.calls.append(list(texts))
        return [self.vectors.get(text, self.default) for text in texts]


def ctx(source="手を上げた。", target="Он поднял руку.", lemma="手", lang="ru", phrase=None):
    tokens = analyze("ja", source)
    occurrences = phrase_occurrences(source, tokens, phrase) if phrase else word_occurrences(source, tokens)
    i = 0 if phrase else next(i for i, o in enumerate(occurrences) if o.token.get("l") == lemma)
    return build_context(source, "ja", occurrences, i, translation=target, target_lang=lang)


def candidates(context, *glosses, reading="て", lang="en"):
    return build_candidates("ja", context.occurrence.token, [
        LexicalRecord("dictionary", 1, context.occurrence.token["l"], reading, {lang: list(glosses)}),
    ])


class SpanTests(unittest.TestCase):
    def test_offsets_and_punctuation_boundaries(self):
        target = TargetContext("ru", "🐈 Он взял руку, затем ключ.", 20, 46, "aligned", "single_sentence")
        # Use the exact input length including non-BMP characters.
        target = replace(target, end=target.start+len(target.text))
        spans = target_spans(target, 3)
        self.assertIn("Он взял руку", [s.text for s in spans])
        self.assertNotIn("руку, затем", [s.text for s in spans])
        self.assertNotIn("руку затем", [s.text for s in spans])
        for span in spans:
            self.assertEqual(target.text[span.start-20:span.end-20], span.text)
        self.assertEqual(next(s for s in spans if s.text == "Он").start, 22)

    def test_compounds_and_contractions(self):
        text = "Don't stop; кто-то пришёл."
        target = TargetContext("en", text, 0, len(text), "provided_sentence", "single_sentence")
        spans = target_spans(target, 1)
        self.assertEqual([s.text for s in spans], ["Don't", "stop", "кто-то", "пришёл"])

    def test_phrase_boundary_at_morpheme(self):
        source = "雨が降っていた。"
        occurrences = phrase_occurrences(source, analyze("ja", source), "ていた")
        self.assertEqual([(o.start, o.end) for o in occurrences], [(4, 7)])
        self.assertEqual(phrase_occurrences(source, analyze("ja", source), "ってい"), [])

    def test_multiword_phrase_and_boundary(self):
        source = "手を上げた。手を上げた。"
        occurrences = phrase_occurrences(source, analyze("ja", source), "手を上げた")
        self.assertEqual([(o.start,o.end) for o in occurrences], [(0,5),(6,11)])
        self.assertEqual(phrase_occurrences(source, analyze("ja", source), "た。手"), [])
        with self.assertRaises(ValueError):
            phrase_occurrences(source, [{"s": "手", "t": "w"}], "手")
        with self.assertRaises(ValueError):
            phrase_occurrences(source, analyze("ja", source), " ")


class AlignmentTests(unittest.TestCase):
    def test_cross_language_word_span_and_sense(self):
        context = ctx()
        cs = candidates(context, "hand; arm", "means; way")
        encoder = TableEncoder({context.source_text: (1, 0), context.target.text: (1, 0),
                                "手": (1, 0), "руку": (1, 0), "hand; arm": (1, 0), "hand": (1, 0)})
        result = WordPhraseAligner(encoder).align(context, cs)
        self.assertEqual(result.status, "suggested")
        self.assertEqual(result.suggested_span.text, "руку")
        self.assertEqual((result.suggested_span.start, result.suggested_span.end), (10, 14))
        self.assertEqual(cs[result.suggested_candidate_index].gloss, "hand; arm")
        self.assertEqual(result.lexical.reason, "no_target_language_candidates")
        self.assertEqual(result.semantic.lexical, result.lexical)
        self.assertTrue(all(len(call) == len(set(call)) for call in encoder.calls))

    def test_reordered_phrase_no_dictionary(self):
        context = ctx("問題を解決する手がある。", "Есть способ решить проблему.", phrase="問題を解決する")
        encoder = TableEncoder({"問題を解決する": (1, 0), "решить проблему": (1, 0)})
        result = WordPhraseAligner(encoder).align(context)
        self.assertEqual(result.source_kind, "phrase")
        self.assertEqual(result.suggested_span.text, "решить проблему")
        self.assertEqual(result.candidate_reason, "no_dictionary_candidates")
        self.assertIsNone(result.suggested_candidate_index)

    def test_lexical_match_only_exact_span(self):
        context = ctx(target="Он поднял руку.")
        cs = candidates(context, "рука", "способ", lang="ru")
        encoder = TableEncoder({}, default=(1, 0))
        result = WordPhraseAligner(encoder).align(context, cs)
        short = next(r for r in result.ranked_spans if r.span.text == "руку")
        long = next(r for r in result.ranked_spans if r.span.text == "поднял руку")
        self.assertEqual(next(p for p in short.candidate_scores if p.gloss == "рука").lexical_evidence, .75)
        self.assertEqual(next(p for p in long.candidate_scores if p.gloss == "рука").lexical_evidence, 0)

    def test_repeated_target_text_is_not_arbitrarily_selected(self):
        context = ctx(target="руку и руку")
        encoder = TableEncoder({"手": (1, 0), "руку": (1, 0)})
        result = WordPhraseAligner(encoder).align(context)
        self.assertEqual(result.reason, "small_span_margin")
        self.assertIsNone(result.suggested_span)
        self.assertNotEqual(result.ranked_spans[0].span.start, result.ranked_spans[1].span.start)

    def test_nested_span_ambiguity(self):
        context = ctx(target="Он поднял руку.")
        encoder = TableEncoder({"手": (1, 0), "руку": (1, 0), "поднял руку": (1, 0)})
        result = WordPhraseAligner(encoder).align(context)
        self.assertEqual(result.reason, "ambiguous_span_boundary")
        self.assertIsNone(result.suggested_span)

    def test_span_can_be_suggested_without_unique_candidate(self):
        context = ctx()
        cs = candidates(context, "hand; arm", "hand; worker")
        encoder = TableEncoder({context.source_text: (1, 0), context.target.text: (1, 0), "手": (1, 0),
                                "руку": (1, 0), "hand": (1, 0), "hand; arm": (1, 0), "hand; worker": (1, 0)})
        result = WordPhraseAligner(encoder).align(context, cs)
        self.assertEqual(result.suggested_span.text, "руку")
        self.assertIsNone(result.suggested_candidate_index)
        self.assertEqual(result.candidate_reason, "small_candidate_margin")

    def test_repeated_source_refuses_even_with_clear_span(self):
        context = ctx()
        context = replace(context, repeated_in_sentence=True)
        result = WordPhraseAligner(TableEncoder({"手": (1, 0), "руку": (1, 0)})).align(context)
        self.assertEqual(result.reason, "repeated_source_in_sentence")
        self.assertIsNone(result.suggested_span)

    def test_broad_or_partial_context_not_selected(self):
        for scope in ("multiple_sentences", "partial_sentence"):
            context = ctx()
            context = replace(context, target=replace(context.target, scope=scope))
            result = WordPhraseAligner(TableEncoder({"手": (1, 0), "руку": (1, 0)})).align(context)
            self.assertEqual(result.reason, "alignment_scope_too_broad_or_partial")
            self.assertIsNone(result.suggested_span)

    def test_missing_context_or_unsupported_language_no_model(self):
        provider = Mock()
        context = ctx(target=None)
        result = WordPhraseAligner(provider).align(context)
        self.assertEqual(result.status, "unresolved")
        context = ctx()
        context = replace(context, target=replace(context.target, lang="ja"))
        self.assertEqual(WordPhraseAligner(provider).align(context).reason, "unsupported_target_language")
        provider.encode.assert_not_called()

    def test_incompatible_readings_not_scored(self):
        context = ctx()
        cs = candidates(context, "hand", reading="しゅ")
        provider = Mock()
        result = WordPhraseAligner(provider).align(context, cs)
        self.assertEqual(result.reason, "reading_conflict")
        provider.encode.assert_not_called()

    def test_low_score_and_no_competitor(self):
        context = ctx()
        self.assertEqual(WordPhraseAligner(TableEncoder({"手": (1, 0)})).align(context).reason, "low_span_similarity")
        context = ctx(target="руку")
        self.assertEqual(WordPhraseAligner(TableEncoder({}, default=(1, 0))).align(context).reason, "no_competing_span")

    def test_budgets_and_model_failures(self):
        context = ctx()
        provider = Mock()
        result = WordPhraseAligner(provider, WordAlignmentProfile(max_spans=1)).align(context)
        self.assertEqual(result.reason, "span_budget_exceeded")
        result = WordPhraseAligner(provider, WordAlignmentProfile(max_texts=1)).align(context)
        self.assertEqual(result.reason, "embedding_budget_exceeded")
        provider.encode.assert_not_called()
        provider.encode.side_effect = RuntimeError("no model")
        self.assertEqual(WordPhraseAligner(provider).align(context).reason, "embedding_unavailable")

    def test_reuse_existing_semantic_assessments(self):
        context = ctx()
        cs = candidates(context, "hand", "way")
        encoder = TableEncoder({context.source_text: (1,0), context.target.text: (1,0),
                                "手": (1,0), "руку": (1,0), "hand": (1,0)})
        prior = SemanticRanker(encoder).rank(context, cs)
        result = WordPhraseAligner(encoder).align_ranked(prior)
        self.assertIs(result.semantic, prior)
        self.assertEqual(len(encoder.calls), 2)
        self.assertEqual(result.suggested_span.text, "руку")

    def test_global_offsets_for_second_aligned_sentence(self):
        source = "猫が眠っている。手を上げた。"
        target = "Кошка спит. Он поднял руку."
        a = source.index("。")+1
        b = target.index(".")+1
        alignment = {
            "source_lang": "ja", "target_lang": "ru", "offset_encoding": "unicode_codepoint",
            "source_segments": [
                {"index": 0, "start": 0, "end": a, "text": source[:a]},
                {"index": 1, "start": a, "end": len(source), "text": source[a:]},
            ],
            "target_segments": [
                {"index": 0, "start": 0, "end": b, "text": target[:b]},
                {"index": 1, "start": b+1, "end": len(target), "text": target[b+1:]},
            ],
            "units": [
                {"source_indices": [0], "target_indices": [0], "source_start": 0, "source_end": a,
                 "target_start": 0, "target_end": b, "alignment_type": "1:1", "status": "matched"},
                {"source_indices": [1], "target_indices": [1], "source_start": a, "source_end": len(source),
                 "target_start": b+1, "target_end": len(target), "alignment_type": "1:1", "status": "matched"},
            ],
        }
        occurrences = word_occurrences(source, analyze("ja", source))
        index = next(i for i, o in enumerate(occurrences) if o.token.get("l") == "手")
        context = build_context(source, "ja", occurrences, index, translation=target,
                                target_lang="ru", alignment=alignment)
        encoder = TableEncoder({"手": (1,0), "руку": (1,0)})
        result = WordPhraseAligner(encoder).align(context)
        self.assertEqual(context.occurrence.start, a)
        self.assertEqual(result.suggested_span.start, target.index("руку"))
        self.assertEqual(target[result.suggested_span.start:result.suggested_span.end], "руку")
        self.assertNotIn("Кошка", encoder.calls[0])

    def test_prior_candidate_conflict_not_overridden(self):
        context = ctx(target="Он поднял руку.", lang="ru")
        cs = candidates(context, "рука", "способ", lang="ru")
        encoder = TableEncoder({context.source_text: (0,1), context.target.text: (0,1),
                                "手": (1,0), "руку": (1,0), "способ": (1,0), "рука": (0,1)})
        result = WordPhraseAligner(encoder).align(context, cs)
        self.assertEqual(result.lexical.status, "suggested")
        self.assertEqual(result.suggested_span.text, "руку")
        self.assertEqual(result.candidate_reason, "context_span_candidate_conflict")
        self.assertIsNone(result.suggested_candidate_index)


class BenchmarkTests(unittest.TestCase):
    def test_fixture_spans_all_present(self):
        aligner = WordPhraseAligner(TableEncoder({}, default=(1, 0)))
        results = [evaluate_case(case, aligner, 2) for case in CASES_WITH_SPANS]
        metrics = summarize(results)
        self.assertEqual(metrics["cases"], 10)
        self.assertEqual(metrics["ranked_cases"], 10)
        self.assertEqual(metrics["word_cases"], 8)
        self.assertTrue(all(len(row["ranked_spans"]) <= 2 for row in results))

    def test_profile_invalid_values(self):
        for kwargs in ({"source_weight": .8}, {"min_margin": 0}, {"max_spans": 0},
                       {"length_penalty": -1}, {"gloss_group_weight": float("nan")}):
            with self.subTest(kwargs=kwargs), self.assertRaises(ValueError):
                WordAlignmentProfile(**kwargs)
