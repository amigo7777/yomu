import unittest

from app.nlp.grammar_patterns import recognize, _RULES
from app.nlp.ja import analyze


class GrammarPatternTests(unittest.TestCase):
    def check_pattern(self, text, kind, surface):
        matches = recognize(analyze(text))
        match = next(m for m in matches if m["id"] == kind)
        self.assertEqual(match["surface"], surface)
        self.assertEqual(text[match["start"]:match["end"]], surface)

    def test_past_aspect(self):
        self.check_pattern("雨が降っていた。", "aspect_past", "ていた")

    def test_voiced_aspect(self):
        self.check_pattern("本を読んでいる。", "aspect", "でいる")

    def test_completion(self):
        self.check_pattern("食べてしまう。", "completion", "てしまう")

    def test_preparation(self):
        self.check_pattern("書いておく。", "preparation", "ておく")

    def test_consequence(self):
        self.check_pattern("雨だ。だから帰る。", "consequence", "だから")

    def test_permission(self):
        self.check_pattern("食べてもいい。", "permission", "てもいい")

    def test_prohibition(self):
        self.check_pattern("食べてはいけない。", "prohibition", "てはいけない")

    def test_obligation(self):
        self.check_pattern("行かなければならない。", "obligation", "なければならない")

    def test_ability(self):
        self.check_pattern("読むことができる。", "ability", "ことができる")

    def test_change(self):
        self.check_pattern("読めるようになる。", "change", "ようになる")

    def test_no_match_across_punctuation(self):
        self.assertFalse(recognize(analyze("食べて。いる。")))

    def test_no_nominal_de_aspect(self):
        self.assertFalse(recognize(analyze("家でいる。")))

    def test_repeated_offsets(self):
        text = "読んでいる。読んでいる。"
        matches = recognize(analyze(text))
        self.assertEqual(len(matches), 2)
        self.assertEqual([m["start"] for m in matches], [2, 8])
        self.assertEqual([m["end"] for m in matches], [5, 11])
        for match in matches:
            self.assertEqual(text[match["start"]:match["end"]], "でいる")

    def test_every_registered_form_matches_real_unidic_morphemes(self):
        for kind, surface, meaning in _RULES:
            prefix = {"obligation": "行か", "change": "読める", "ability": "話す",
                      "consequence": "雨だ。"}.get(kind, "読ん" if surface.startswith("で") else "食べ")
            with self.subTest(kind=kind, surface=surface):
                text = prefix + surface + "。"
                self.assertEqual(recognize(analyze(text)), [dict(
                    id=kind, pattern=surface, surface=surface, start=len(prefix),
                    end=len(prefix + surface), meaning=meaning, status="candidate")])

    def test_aspect_preserves_tense_and_polarity_and_exact_offsets(self):
        text = "🐈 本を読んでいます。雨が降っていませんでした。食べていないです。食べていました。"
        matches = recognize(analyze(text))
        self.assertEqual([(m["id"], m["surface"]) for m in matches], [
            ("aspect", "でいます"), ("aspect_past_negative", "ていませんでした"),
            ("aspect_negative", "ていないです"), ("aspect_past", "ていました")])
        for m in matches:
            self.assertEqual(text[m["start"]:m["end"]], m["surface"])
        self.assertEqual(matches[0]["start"], text.index("でいます"))

    def test_passive_and_causative_stems(self):
        self.check_pattern("本が読まれています。", "aspect", "ています")
        self.check_pattern("子供に食べさせています。", "aspect", "ています")
        self.check_pattern("本が読ませられていました。", "aspect_past", "ていました")
        self.check_pattern("読めないようになりました。", "change", "ようになりました")

    def test_no_false_positive_or_cross_boundary_for_new_forms(self):
        for text in ("家でいます。", "静かでいます。", "ここでいませんでした。",
                     "食べて。います。", "食べて います。", "食べてもよくない。",
                     "雨ですから帰る。", "食べていります。"):
            with self.subTest(text=text):
                self.assertFalse(recognize(analyze(text)))

    def test_empty(self):
        self.assertEqual(recognize([]), [])
