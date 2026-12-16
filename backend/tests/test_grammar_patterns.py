import unittest

from app.nlp.grammar_patterns import recognize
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

    def test_empty(self):
        self.assertEqual(recognize([]), [])
