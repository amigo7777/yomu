"""Regression cases for native sense identities and contextual morphology.

Synthetic embeddings verify decisions and margins, not LaBSE accuracy.
"""
from dataclasses import replace
import unittest
from unittest.mock import patch

from app.nlp import analyze
from app.nlp.dictionary_candidates import LexicalRecord, build_candidates
from app.nlp.grammar import correct_ko_token, correct_cached_ko_words, describe
from app.nlp.wsd import build_context, word_occurrences, WordSenseDisambiguator
from app.nlp.wsd.lexical import LexicalMatcher, russian_lemma
from app.nlp.wsd.semantic import SemanticRanker
from app.nlp.wsd.word_alignment import WordPhraseAligner
from app.nlp.wsd.senses import sense_key, same_sense, excluded_alternatives
from app.kb.word_meanings import _dictionary


def context(lang, text, lemma, translation, target):
    occurrences = word_occurrences(text, analyze(lang, text))
    index = next(i for i, o in enumerate(occurrences) if o.token["l"] == lemma)
    return build_context(text, lang, occurrences, index, translation=translation, target_lang=target)


def krdict(sense, ru, en, entry=1, headword="손", **overrides):
    fields = dict(dataset_key="krdict-ko", dataset_version="fixture",
                  sense_id=sense, sense_pos="명사", sense_position=sense)
    fields.update(overrides)
    return LexicalRecord("lexicon", entry, headword, None, {"ru": [ru], "en": [en]}, **fields)


def wikdict(sense, gloss, pos="n"):
    return LexicalRecord("lexicon", 1, "book", None, {"ru": [gloss]},
                         dataset_key="wikdict-en-ru", dataset_version="fixture", sense_id=sense, sense_pos=pos)


class Encoder:
    def __init__(self, strong, weak=()):
        self.strong = set(strong)
        self.weak = set(weak)
        self.calls = []
    def encode(self, texts):
        self.calls.append(list(texts))
        return [(1, 0) if t in self.strong else (.94, .34) if t in self.weak else (0, 1)
                for t in texts]


class NativeSenseTests(unittest.TestCase):
    def setUp(self):
        self.ctx = context("ko", "손을 들었다.", "손", "Он поднял руку.", "ru")
        self.records = [krdict(1, "рука", "hand"), krdict(2, "помощь", "help")]
        self.cs = build_candidates("ko", self.ctx.occurrence.token, self.records)
        self.encoder = Encoder([self.ctx.source_text, self.ctx.target.text,
                                "손을", "руку", "hand", "рука"], ["помощь"])

    def test_siblings_not_competitors_in_semantic_and_span_ranking(self):
        # Both language glosses score highly; only a genuinely different
        # sense should determine the margin. Original rows remain inspectable.
        result = SemanticRanker(self.encoder).rank(self.ctx, self.cs)
        self.assertEqual(result.status, "suggested")
        self.assertEqual(self.cs[result.suggested_index].gloss, "рука")
        self.assertEqual(len(result.ranked), 4)
        self.assertGreater(result.margin, .05)
        aligned = WordPhraseAligner(self.encoder).align_ranked(result)
        self.assertEqual(aligned.suggested_span.text, "руку")
        self.assertIsNotNone(aligned.suggested_candidate_index)
        self.assertEqual(self.cs[aligned.suggested_candidate_index].gloss, "рука")

    def test_other_language_winner_uses_explicit_target_representation(self):
        enc = Encoder([self.ctx.source_text, self.ctx.target.text, "hand"])
        result = SemanticRanker(enc).rank(self.ctx, self.cs)
        self.assertEqual(result.status, "suggested")
        self.assertEqual(self.cs[result.top_index].gloss, "hand")
        self.assertEqual(self.cs[result.suggested_index].gloss, "рука")
        self.assertEqual(result.lexical.suggested_index, result.suggested_index)

    def test_single_native_sense_not_two_competing_candidates(self):
        candidates = build_candidates("ko", self.ctx.occurrence.token, self.records[:1])
        result = SemanticRanker(self.encoder).rank(self.ctx, candidates)
        self.assertEqual(result.reason, "no_competing_candidate")
        self.assertIsNone(result.margin)
        self.assertIsNone(result.suggested_index)

    def test_identity_does_not_use_entry_index_or_transitive_overlap(self):
        a = self.cs[0]
        self.assertIsNotNone(sense_key(a))
        origin = a.origins[0]
        for changed in (replace(origin, sense_id=99), replace(origin, dataset_version="other"),
                        replace(origin, dataset_key="another"), replace(origin, entry_id=99),
                        replace(origin, sense_id=None)):
            self.assertFalse(same_sense([a, replace(a, origins=(changed,))], 0, 1))
        self.assertIsNone(sense_key(replace(a, origins=(origin, replace(origin, sense_id=99)))))
        self.assertIsNone(sense_key(replace(a, origins=(origin, replace(origin, source="dictionary")))))

    def test_shared_gloss_different_senses_does_not_force_link(self):
        cs = build_candidates("ko", self.ctx.occurrence.token,
                              [krdict(1, "рука", "hand"), krdict(2, "помощь", "hand")])
        shared = next(c for c in cs if c.gloss == "hand")
        self.assertEqual(len(shared.origins), 2)
        self.assertIsNone(sense_key(shared))
        rank = SemanticRanker(Encoder([self.ctx.source_text, self.ctx.target.text, "hand", "рука"])).rank(self.ctx, cs)
        self.assertEqual(rank.status, "ambiguous")
        self.assertIsNone(rank.suggested_index)

    def test_no_pairing_legacy_or_separate_datasets(self):
        cs = build_candidates("ko", self.ctx.occurrence.token, [
            LexicalRecord("dictionary", 1, "손", None, {"en": ["hand"], "ru": ["рука"]})])
        self.assertFalse(same_sense(cs, 0, 1))
        cs = build_candidates("ko", self.ctx.occurrence.token, [
            krdict(1, "рука", "hand"), krdict(1, "помощь", "help", dataset_version="different")])
        self.assertFalse(same_sense(cs, 0, 1))


class MorphologyTests(unittest.TestCase):
    def test_target_russian_infinitive_with_ambiguous_standalone_parse(self):
        self.assertIsNone(russian_lemma("есть"))
        self.assertEqual(russian_lemma("ел"), "есть")
        for surface in ("ел", "ела"):
            text = f"🐈 {surface} рис."
            with self.subTest(surface=surface):
                match, = LexicalMatcher("ru", text, 20).match("есть; кушать")
                self.assertEqual((match.match_type, match.target_text), ("lemma", surface))
                self.assertEqual(text[match.target_start-20:match.target_end-20], surface)
        self.assertEqual(LexicalMatcher("ru", "Он был дома.").match("есть"), ())
        # "ели" can also be the plural of "ель".
        self.assertIsNone(russian_lemma("ели"))
        self.assertEqual(LexicalMatcher("ru", "В лесу росли ели.").match("есть"), ())
        self.assertEqual(LexicalMatcher("ru", "Они стали работать.").match("сталь"), ())

    def test_korean_food_sense_matches_russian_past_form(self):
        ctx = context("ko", "밥을 먹었다.", "먹다", "Он ел рис.", "ru")
        cs = build_candidates("ko", ctx.occurrence.token, [
            krdict(1, "есть; кушать", "eat", headword="먹다", sense_pos="동사"),
            krdict(2, "принимать (лекарство)", "take medicine", headword="먹다", sense_pos="동사"),
            krdict(3, "стареть", "age", headword="먹다", sense_pos="동사"),
        ])
        result = WordSenseDisambiguator().resolve(ctx, cs)
        self.assertEqual(result.status, "suggested")
        row = result.assessments[result.suggested_index]
        self.assertEqual(row.candidate.gloss, "есть; кушать")
        self.assertEqual(row.matches[0].target_text, "ел")

    def test_target_english_inflections_and_original_offsets(self):
        text = "🐈 The children booked rooms and went home."
        matcher = LexicalMatcher("en", text, 30)
        for word, surface in (("child", "children"), ("book", "booked"), ("room", "rooms"), ("go", "went")):
            with self.subTest(word=word):
                match, = matcher.match(word)
                self.assertEqual(match.match_type, "lemma")
                self.assertEqual(match.target_text, surface)
                self.assertEqual(text[match.target_start-30:match.target_end-30], surface)
        self.assertEqual(matcher.match("book", source_pos="NOUN"), ())
        self.assertEqual(matcher.match("child", source_pos="VERB"), ())

    def test_missing_english_analyzer_preserves_exact(self):
        with patch("app.nlp.en.analyze", side_effect=RuntimeError("missing")):
            self.assertEqual(LexicalMatcher("en", "The children.").match("children")[0].match_type, "exact")
            self.assertEqual(LexicalMatcher("en", "The children.").match("child"), ())

    def test_en_lemma_available_to_russian_and_korean_sources(self):
        for lang, source, lemma in (("ru", "Дети читают.", "ребёнок"), ("ko", "아이가 읽는다.", "아이")):
            ctx = context(lang, source, lemma, "The children read.", "en")
            cs = build_candidates(lang, ctx.occurrence.token,
                                  [LexicalRecord("dictionary", 1, lemma, None, {"en": ["child", "adult"]})])
            result = WordSenseDisambiguator().resolve(ctx, cs)
            self.assertEqual(result.status, "suggested")
            self.assertEqual(cs[result.suggested_index].gloss, "child")

    def test_mixed_wikdict_alt_not_used_or_displayed_as_evidence(self):
        ctx = context("en", "I read a book.", "book", "Я забронировал комнату.", "ru")
        cs = build_candidates("en", ctx.occurrence.token, [wikdict(1, "кни́га; заброни́ровать"), wikdict(2, "том")])
        result = WordSenseDisambiguator().resolve(ctx, cs)
        self.assertEqual(result.status, "unresolved")
        row = next(a for a in result.assessments if a.excluded_alternatives)
        self.assertEqual(row.excluded_alternatives, ("заброни́ровать",))
        self.assertEqual(row.candidate.gloss, "кни́га; заброни́ровать")
        self.assertNotIn("заброни", _dictionary(cs, "ru")[0])
        enc = Encoder([ctx.source_text, ctx.target.text, "кни́га"])
        ranked = SemanticRanker(enc).rank_assessments(result)
        self.assertNotIn("заброни́ровать", enc.calls[0])
        self.assertNotIn(row.candidate.gloss, enc.calls[0])
        aligned = WordPhraseAligner(enc).align_ranked(ranked)
        self.assertTrue(all("заброни́ровать" not in batch for batch in enc.calls))

    def test_only_clear_mixed_noun_verb_groups_filtered(self):
        token = {"s": "book", "l": "book", "p": "NOUN"}
        for gloss in ("бронировать", "книга; забронировать место", "книга; столовая"):
            cs, = build_candidates("en", token, [wikdict(1, gloss)])
            self.assertEqual(excluded_alternatives(cs), ())
        cs, = build_candidates("en", token, [LexicalRecord("dictionary", 1, "book", None, {"ru": ["книга; забронировать"]})])
        self.assertEqual(excluded_alternatives(cs), ())
        verb, = build_candidates("en", {**token, "p": "VERB"}, [wikdict(1, "бронировать; книга", "v")])
        self.assertEqual(excluded_alternatives(verb), ("книга",))

    def test_korean_derived_pos_and_old_data_no_morpheme_changes(self):
        for text, expected, label in (("공부했다.", "VV", "глагол"),
                                      ("행복했다.", "VA", "прилагательное"),
                                      ("조용했다.", "VA", "прилагательное")):
            tokens = analyze("ko", text)
            token = tokens[0]
            self.assertEqual((token["p"], token["pl"]), (expected, label))
            self.assertEqual("".join(t["s"] for t in tokens), text)
            old = {**token, "p": token["m"][0]["p"], "pl": token["m"][0]["d"]}
            corrected = correct_ko_token(old)
            self.assertEqual(corrected, token)
            self.assertEqual(correct_cached_ko_words(describe([old])), describe([token]))
            self.assertNotEqual(old["p"], corrected["p"])
        self.assertEqual(analyze("ko", "학교에서")[0]["p"], "NNG")

class DiagnosticTests(unittest.TestCase):
    def test_all_smoke_cases_select_one_real_occurrence(self):
        from scripts.evaluate_multilingual_wsd import CASES, occurrence_context
        for case in CASES:
            with self.subTest(case=case.name):
                ctx = occurrence_context(case)
                self.assertEqual(ctx.occurrence.token["l"], case.lemma)
                self.assertEqual(ctx.target.scope, "single_sentence")
