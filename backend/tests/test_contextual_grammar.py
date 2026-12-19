"""Regression tests for the seeded grammar cards and real Japanese tokenization."""
import unittest
from unittest.mock import Mock

from app import kb
from app.kb.seed import load_seed
from app.nlp.ja import analyze


class SeedSession:
    """Small in-memory stand-in for the seed/exact-key queries; no live DB needed."""

    def __init__(self):
        self.rows = {}

    def scalar(self, stmt):
        params = stmt.compile().params
        if "key_1" in params:
            return self.rows.get((params["lang_1"], params["key_1"]))
        aliases = params["aliases_1"]
        return next((row for (lang, _), row in self.rows.items()
                     if lang == params["lang_1"] and all(a in row.aliases for a in aliases)), None)

    def add(self, row):
        self.rows[(row.lang, row.key)] = row

    def commit(self):
        pass


class ContextualGrammarTests(unittest.TestCase):
    def setUp(self):
        self.db = SeedSession()
        load_seed(self.db)
        self.mt = Mock(side_effect=AssertionError("Grammar cards must not use MT"))

    def card(self, text, surface):
        token = next(t for t in analyze(text) if t["s"] == surface)
        out = kb.resolve(self.db, "ja", token, text, self.mt)
        self.mt.assert_not_called()
        return out

    def test_attributive_copula_uses_specific_article(self):
        for text in ("静かな谷に長い影を落としていた", "きれいな花"):
            with self.subTest(text=text):
                card = self.card(text, "な")
                self.assertEqual(card["kind"], "grammar")
                self.assertEqual(card["lemma"], "だ")
                self.assertEqual(card["grammar"]["title"], "な — определительная форма связки だ")
                self.assertEqual(card["level"], "N5")
                self.assertIn("静かな谷", [e["src"] for e in card["grammar"]["examples"]])

    def test_copula_before_no_after_noun(self):
        card = self.card("学生なのだ。", "な")
        self.assertIn("学生なのだ", card["grammar"]["explanation"])

    def test_predicate_copula_has_correct_article(self):
        card = self.card("谷は静かだ。", "だ")
        self.assertEqual(card["grammar"]["title"], "だ — связка «есть, является»")
        self.assertIn("после существительного", card["grammar"]["explanation"])
        self.assertIn("谷は静かだ。", [e["src"] for e in card["grammar"]["examples"]])

    def test_final_na_still_uses_particle_article(self):
        for text in ("行くな。", "いい天気だな。"):
            with self.subTest(text=text):
                card = self.card(text, "な")
                self.assertEqual(card["lemma"], "な")
                self.assertEqual(card["grammar"]["title"], "な — запрет или восклицание")
                self.assertEqual(card["grammar"]["kind"], "particle")

    def test_missing_specific_entry_does_not_fall_back_to_wrong_article(self):
        del self.db.rows["ja", "な@助動詞"]
        card = self.card("静かな谷", "な")
        self.assertIsNone(card["grammar"])
        self.assertIn("в справочнике пока нет статьи", card["notice"])

    def test_morpheme_uses_same_resolver(self):
        parts = kb._parts(self.db, "ja", {"m": [
            {"f": "静か", "l": "静か", "p": "形状詞"},
            {"f": "な", "l": "だ", "p": "助動詞"},
        ]})
        self.assertEqual(parts[1]["kb"]["title"], "な — определительная форма связки だ")

    def test_korean_tagged_key_still_takes_priority(self):
        row = kb._grammar_for_form(self.db, "ko", "ㄴ", "ㄴ", "ETM")
        self.assertIsNotNone(row)
        self.assertEqual(row.key, "ㄴ@ETM")

    def test_seed_upgrades_old_article_but_preserves_reviewed_rows(self):
        old = self.db.rows["ja", "だ"]
        old.explanation = "Старая статья"
        del self.db.rows["ja", "な@助動詞"]
        particle = self.db.rows["ja", "な"]
        particle.status = "reviewed"
        particle.explanation = "Reviewed by a person"
        load_seed(self.db)
        self.assertIn("после существительного", old.explanation)
        self.assertIn(("ja", "な@助動詞"), self.db.rows)
        self.assertEqual(particle.explanation, "Reviewed by a person")
