import copy
import unittest

from app.nlp import analyze
from app.nlp.dictionary_candidates import LexicalRecord, build_candidates
from app.nlp.wsd import WordSenseDisambiguator, build_context, word_occurrences
from app.nlp.wsd.lexical import LexicalMatcher, russian_lemma


def record(i, head, reading, **glosses):
    return LexicalRecord("dictionary", i, head, reading, glosses)


def _hand_candidates(token):
    return build_candidates("ja", token, [
        record(1, "手", "て", ru=["рука", "способ"], en=["hand", "means"]),
    ])


def _context(text, translation=None, target_lang="ru", lemma="手"):
    occurrences = word_occurrences(text, analyze("ja", text))
    index = next(i for i, o in enumerate(occurrences) if o.token["l"] == lemma)
    return build_context(text, "ja", occurrences, index, translation=translation, target_lang=target_lang)


class LexicalTests(unittest.TestCase):
    def test_exact_boundaries_and_absolute_offsets(self):
        matcher = LexicalMatcher("en", "handmade HAND; hand.", start=15)
        matches = matcher.match("hand")
        self.assertEqual([(m.target_text, m.target_start, m.match_type) for m in matches],
                         [("HAND", 24, "exact"), ("hand", 30, "exact")])
        self.assertEqual(matcher.match("and"), ())

    def test_russian_inflection(self):
        matches = LexicalMatcher("ru", "Он поднял руку.").match("рука")
        self.assertEqual([(m.target_text, m.match_type) for m in matches], [("руку", "lemma")])
        self.assertEqual(LexicalMatcher("ru", "Дождём.").match("дождь")[0].match_type, "lemma")
        self.assertEqual(LexicalMatcher("ru", "Ёж спит.").match("еж")[0].match_type, "exact")

    def test_ambiguous_morphology_not_guessed(self):
        self.assertIsNone(russian_lemma("стали"))
        self.assertEqual(LexicalMatcher("ru", "Они стали работать.").match("сталь"), ())

    def test_whole_alternatives_and_no_punctuation_bridging(self):
        matcher = LexicalMatcher("en", "river bank. river. bank; money.")
        self.assertEqual([m.target_text for m in matcher.match("river bank; money")],
                         ["river bank", "money"])
        self.assertEqual(matcher.match("river shore"), ())
        self.assertEqual(matcher.match("the"), ())


class WSDTests(unittest.TestCase):
    def setUp(self):
        self.resolver = WordSenseDisambiguator()

    def test_same_word_different_contexts(self):
        for text, translation, expected in [
            ("手を上げた。", "Он поднял руку.", "рука"),
            ("問題を解決する手がある。", "Есть способ решить проблему.", "способ"),
        ]:
            with self.subTest(text=text):
                context = _context(text, translation)
                candidates = _hand_candidates(context.occurrence.token)
                result = self.resolver.resolve(context, candidates)
                self.assertEqual(result.status, "suggested")
                self.assertEqual(result.assessments[result.suggested_index].candidate.gloss, expected)
                self.assertEqual(len(result.assessments), len(candidates))
                self.assertTrue(all(a.status == "different_gloss_language" for a in result.assessments
                                    if a.candidate.gloss_lang == "en"))

    def test_english_diagnostic(self):
        context = _context("手を上げた。", "Raise your hand.", target_lang="en")
        result = self.resolver.resolve(context, _hand_candidates(context.occurrence.token))
        self.assertEqual(result.status, "suggested")
        self.assertEqual(result.assessments[result.suggested_index].candidate.gloss, "hand")

    def test_no_context_no_evidence_and_no_candidates(self):
        for translation, expected in [(None, "missing_translation"), ("Он улыбнулся.", "no_lexical_evidence")]:
            context = _context("手を上げた。", translation)
            result = self.resolver.resolve(context, _hand_candidates(context.occurrence.token))
            self.assertEqual((result.status, result.reason, result.suggested_index),
                             ("unresolved", expected, None))
        self.assertEqual(self.resolver.resolve(context, []).status, "no_candidates")

    def test_no_cross_language_guess(self):
        context = _context("手を上げた。", "Он поднял руку.")
        candidates = build_candidates("ja", context.occurrence.token, [record(1, "手", "て", en=["hand"])])
        self.assertEqual(self.resolver.resolve(context, candidates).reason, "no_target_language_candidates")

    def test_multiple_candidates_abstain(self):
        context = _context("手を上げた。", "Он поднял руку и нашёл способ.")
        result = self.resolver.resolve(context, _hand_candidates(context.occurrence.token))
        self.assertEqual((result.status, result.suggested_index), ("ambiguous", None))

    def test_reading_conflict_not_selected(self):
        context = _context("生の魚。", "Сырая рыба.", lemma="生")
        token = context.occurrence.token
        candidates = build_candidates("ja", token, [record(1, "生", "せい", ru=["сырой"])])
        result = self.resolver.resolve(context, candidates)
        self.assertEqual(result.reason, "reading_conflict")
        self.assertEqual(result.assessments[0].status, "reading_conflict")
        self.assertIsNone(result.suggested_index)

    def test_repeated_lemma_same_sentence_abstains(self):
        context = _context("手と手を合わせた。", "Он соединил руку с другой.")
        self.assertTrue(context.repeated_in_sentence)
        result = self.resolver.resolve(context, _hand_candidates(context.occurrence.token))
        self.assertEqual(result.reason, "repeated_lemma_in_sentence")
        self.assertIsNone(result.suggested_index)

    def test_foreign_word_rejected(self):
        context = _context("手を上げた。", "Он поднял руку.")
        candidates = build_candidates("ja", {"s": "猫"}, [record(1, "猫", "ねこ", ru=["кошка"])])
        with self.assertRaises(ValueError):
            self.resolver.resolve(context, candidates)

    def test_korean_source_uses_same_resolver(self):
        text = "손"
        token = {"s": "손", "l": "손", "t": "w", "p": "NNG"}
        context = build_context(text, "ko", word_occurrences(text, [token]), 0,
                                translation="руку", target_lang="ru")
        candidates = build_candidates("ko", token, [record(1, "손", None, ru=["рука", "помощь"])])
        result = self.resolver.resolve(context, candidates)
        self.assertEqual(result.status, "suggested")
        self.assertEqual(result.assessments[result.suggested_index].candidate.gloss, "рука")


class ContextTests(unittest.TestCase):
    def setUp(self):
        self.source = "手を上げた。手がある。"
        self.translation = "Он поднял руку. Есть способ."
        self.occurrences = word_occurrences(self.source, analyze("ja", self.source))
        self.hand = [i for i, o in enumerate(self.occurrences) if o.token["l"] == "手"]
        s = self.source.index("。") + 1
        t = self.translation.index(".") + 1
        self.alignment = {
            "source_lang": "ja", "target_lang": "ru", "offset_encoding": "unicode_codepoint",
            "source_segments": [
                {"index": 0, "start": 0, "end": s, "text": self.source[:s]},
                {"index": 1, "start": s, "end": len(self.source), "text": self.source[s:]},
            ],
            "target_segments": [
                {"index": 0, "start": 0, "end": t, "text": self.translation[:t]},
                {"index": 1, "start": t+1, "end": len(self.translation), "text": self.translation[t+1:]},
            ],
            "units": [
                {"source_indices": [0], "target_indices": [0], "source_start": 0, "source_end": s,
                 "target_start": 0, "target_end": t, "alignment_type": "1:1", "status": "matched"},
                {"source_indices": [1], "target_indices": [1], "source_start": s, "source_end": len(self.source),
                 "target_start": t+1, "target_end": len(self.translation), "alignment_type": "1:1", "status": "matched"},
            ],
        }

    def context(self, index, alignment):
        return build_context(self.source, "ja", self.occurrences, self.hand[index],
                             translation=self.translation, target_lang="ru", alignment=alignment)

    def test_repeated_surface_different_alignment_units(self):
        for index, expected in [(0, "рука"), (1, "способ")]:
            context = self.context(index, self.alignment)
            self.assertEqual(context.target.scope, "single_sentence")
            self.assertFalse(context.repeated_in_sentence)
            result = WordSenseDisambiguator().resolve(context, _hand_candidates(context.occurrence.token))
            a = result.assessments[result.suggested_index]
            self.assertEqual(a.candidate.gloss, expected)
            m = a.matches[0]
            self.assertEqual(self.translation[m.target_start:m.target_end], m.target_text)
        self.assertNotEqual(self.context(0, self.alignment).occurrence.start,
                            self.context(1, self.alignment).occurrence.start)

    def test_multi_sentence_without_alignment_refuses(self):
        context = self.context(0, None)
        self.assertIsNone(context.target)
        self.assertEqual(context.target_status, "alignment_required")

    def test_invalid_alignment_no_fallback(self):
        for mutate in [
            lambda a: a.update(offset_encoding="utf16"),
            lambda a: a["target_segments"][0].update(text="stale translation"),
            lambda a: a["units"][0].update(target_end=1000),
            lambda a: a["units"][0].update(source_indices=[-1]),
            lambda a: a["units"].append(a["units"][0]),
        ]:
            alignment = copy.deepcopy(self.alignment)
            mutate(alignment)
            with self.subTest(alignment=alignment):
                context = self.context(0, alignment)
                self.assertIsNone(context.target)
                self.assertEqual(context.target_status, "invalid_alignment")

    def test_possible_omission(self):
        alignment = copy.deepcopy(self.alignment)
        alignment["units"][0].update(status="possible_omission", target_indices=[], target_start=None,
                                     target_end=None, alignment_type="1:0")
        context = self.context(0, alignment)
        self.assertEqual(context.target_status, "unaligned_occurrence")
        self.assertIsNone(context.target)

    def test_merged_unit_retains_evidence_but_abstains(self):
        alignment = copy.deepcopy(self.alignment)
        alignment["units"] = [{
            "source_indices": [0, 1], "target_indices": [0, 1], "source_start": 0,
            "source_end": len(self.source), "target_start": 0, "target_end": len(self.translation),
            "alignment_type": "2:2", "status": "matched",
        }]
        context = self.context(0, alignment)
        result = WordSenseDisambiguator().resolve(context, _hand_candidates(context.occurrence.token))
        self.assertEqual(context.target.scope, "multiple_sentences")
        self.assertEqual(result.reason, "alignment_scope_too_broad_or_partial")
        self.assertIsNone(result.suggested_index)
        self.assertTrue(any(a.matches for a in result.assessments))

    def test_one_to_two_is_one_source_sentence(self):
        source = "手を上げた。"
        target = "Он поднял руку. Затем улыбнулся."
        boundary = target.index(".") + 1
        alignment = {
            "source_lang": "ja", "target_lang": "ru", "offset_encoding": "unicode_codepoint",
            "source_segments": [{"index": 0, "start": 0, "end": len(source), "text": source}],
            "target_segments": [
                {"index": 0, "start": 0, "end": boundary, "text": target[:boundary]},
                {"index": 1, "start": boundary+1, "end": len(target), "text": target[boundary+1:]},
            ],
            "units": [{
                "source_indices": [0], "target_indices": [0, 1], "source_start": 0,
                "source_end": len(source), "target_start": 0, "target_end": len(target),
                "alignment_type": "1:2", "status": "matched",
            }],
        }
        context = build_context(source, "ja", word_occurrences(source, analyze("ja", source)), 0,
                                translation=target, target_lang="ru", alignment=alignment)
        self.assertEqual(context.target.scope, "single_sentence")
        result = WordSenseDisambiguator().resolve(context, _hand_candidates(context.occurrence.token))
        self.assertEqual(result.status, "suggested")

    def test_partial_source_unit_retains_evidence_but_abstains(self):
        alignment = copy.deepcopy(self.alignment)
        alignment["source_segments"][0].update(end=1, text="手")
        alignment["units"][0].update(source_end=1)
        context = self.context(0, alignment)
        self.assertEqual(context.target.scope, "partial_sentence")
        result = WordSenseDisambiguator().resolve(context, _hand_candidates(context.occurrence.token))
        self.assertEqual(result.reason, "alignment_scope_too_broad_or_partial")
        self.assertIsNone(result.suggested_index)

    def test_unicode_codepoint_offsets(self):
        source = "🐈手を上げた。"
        occurrences = word_occurrences(source, analyze("ja", source))
        word = next(o for o in occurrences if o.token["s"] == "手")
        self.assertEqual((word.start, word.end), (1, 2))
        matches = LexicalMatcher("en", "🐈 hand", start=10).match("hand")
        self.assertEqual((matches[0].target_start, matches[0].target_end), (12, 16))

    def test_token_stream_validation(self):
        with self.assertRaises(ValueError):
            word_occurrences("手手", [{"s": "手", "t": "w"}])
        with self.assertRaises(ValueError):
            word_occurrences("手", [{"s": "猫", "t": "w"}])
