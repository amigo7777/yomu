import unittest

from app.nlp import textcheck as t


class TextCheckTests(unittest.TestCase):
    def test_detects_loops(self):
        self.assertTrue(t.has_repetition("Он сказал, что он пошёл домой домой домой домой."))
        self.assertTrue(t.has_repetition("Я иду домой. Я иду домой. Я иду домой. Я иду домой."))
        self.assertTrue(t.has_repetition("Ааааааааааааа!"))
        self.assertTrue(t.has_repetition("ха-ха-ха-ха-ха-ха-ха-ха"))

    def test_normal_text_not_flagged(self):
        for s in ["Очень, очень красивый день.", "Он шёл и шёл, шёл долго.", "Мама мыла раму. Она устала.",
                  "Нет, нет и ещё раз нет!"]:
            self.assertFalse(t.has_repetition(s), s)

    def test_degenerate_by_length_and_empty(self):
        self.assertTrue(t.looks_degenerate("", "猫"))
        self.assertTrue(t.looks_degenerate("слово " * 3 + "а" * 200, "猫"))
        self.assertFalse(t.looks_degenerate("Кошка сидит на крыше.", "猫が屋根に座っている。"))

    def test_collapse(self):
        self.assertEqual(t.collapse_repeats("Я иду домой домой домой домой."), "Я иду домой.")
        self.assertEqual(t.collapse_repeats("Он ушёл. Он ушёл. Он ушёл. Он ушёл."), "Он ушёл.")
        self.assertEqual(t.collapse_repeats("Нормальный текст без повторов."), "Нормальный текст без повторов.")

    def test_budget(self):
        self.assertEqual(t.token_budget(1), 24)
        self.assertEqual(t.token_budget(20), 76)
        self.assertEqual(t.token_budget(1000), 400)


if __name__ == "__main__":
    unittest.main()
