import unittest

from app.nlp.ja import analyze
from app.nlp.romanization import reading, romanize


class JapaneseRomanizationTests(unittest.TestCase):
    def test_sokuon_across_morphemes(self):
        self.assertEqual(romanize([
            {"f": "降っ", "pos": "動詞", "reading": "フッ"},
            {"f": "て", "pos": "助詞"},
            {"f": "い", "pos": "動詞"},
            {"f": "た", "pos": "助動詞"},
        ]), ("ふっていた", "futteita"))

    def test_dictionary_reading(self):
        self.assertEqual(reading("生", "ナマ"), "なま")

    def test_particles(self):
        for kana, expected in [("は", "wa"), ("へ", "e"), ("を", "o")]:
            with self.subTest(kana=kana):
                self.assertEqual(romanize([{"f": kana, "pos": "助詞"}]), (kana, expected))

    def test_long_vowels(self):
        self.assertEqual(romanize([{"f": "東京", "pos": "名詞", "reading": "トウキョウ"}]),
                         ("とうきょう", "toukyou"))

    def test_kana_combinations(self):
        self.assertEqual(romanize([{"f": "学校", "pos": "名詞", "reading": "ガッコウ"}]),
                         ("がっこう", "gakkou"))

    def test_fallback(self):
        self.assertEqual(reading("ねこ"), "ねこ")

    def test_analyzer_regression(self):
        text = "雨が降っていた。"
        tokens = analyze(text)
        self.assertEqual("".join(t["s"] for t in tokens), text)
        word = next(t for t in tokens if t["s"] == "降っていた")
        self.assertEqual(word["ro"], "futteita")
        self.assertEqual(word["r"], "ふっていた")
        self.assertEqual(word["l"], "降る")
