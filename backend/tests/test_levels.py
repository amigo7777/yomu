import unittest

from app.nlp.levels import match_reading


class MatchReadingTests(unittest.TestCase):
    def test_homonyms(self):
        self.assertEqual(match_reading(["したためる", "みとめる"], "みとめる"), [1])

    def test_katakana_and_multiple_readings(self):
        self.assertEqual(match_reading(["ナニ", "なん", "いや"], "なに・なん"), [0, 1])
        self.assertEqual(match_reading(["コート"], "こうと"), [])

    def test_no_reading_or_no_match(self):
        self.assertEqual(match_reading(["あ"], ""), [])
        self.assertEqual(match_reading(["あ"], None), [])
        self.assertEqual(match_reading([None, "い"], "い"), [1])


if __name__ == "__main__":
    unittest.main()
