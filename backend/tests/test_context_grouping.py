import unittest

from app.nlp.context import ContextBudgetError, ContextGroupBuilder


class ContextGroupingTests(unittest.TestCase):
    def test_adjacent_sentences(self):
        text = "田中さんは図書館へ行った。本を借りた。そして家に帰った。"
        groups = ContextGroupBuilder(len).build(text)
        self.assertEqual(len(groups), 1)
        self.assertEqual(groups[0].text, text)
        self.assertEqual(len(groups[0].sentences), 3)

    def test_sentence_limit(self):
        groups = ContextGroupBuilder(len, max_sentences=2).build("猫。犬。鳥。")
        self.assertEqual([g.text for g in groups], ["猫。犬。", "鳥。"])
        self.assertEqual([g.index for g in groups], [0, 1])

    def test_token_limit(self):
        groups = ContextGroupBuilder(len, max_tokens=4).build("猫。犬。鳥。")
        self.assertEqual([g.token_count for g in groups], [4, 2])

    def test_counter_includes_special_tokens(self):
        groups = ContextGroupBuilder(
            lambda text: len(text) + 2, max_tokens=5
        ).build("猫。犬。")
        self.assertEqual([g.token_count for g in groups], [4, 4])

    def test_offsets_and_whitespace(self):
        text = "  猫。\n 犬。  鳥。 "
        groups = ContextGroupBuilder(len, max_sentences=2).build(text)
        self.assertEqual(groups[0].text, "猫。\n 犬。")
        for group in groups:
            self.assertEqual(group.text, text[group.start:group.end])
        self.assertEqual(
            [s.index for g in groups for s in g.sentences], [0, 1, 2]
        )

    def test_oversized_sentence(self):
        with self.assertRaises(ContextBudgetError):
            ContextGroupBuilder(len, max_tokens=2).build("猫。長い文章。")

    def test_empty(self):
        for text in ("", " \n "):
            self.assertEqual(ContextGroupBuilder(len).build(text), [])

    def test_invalid_limits(self):
        for kwargs in ({"max_tokens": 0}, {"max_sentences": 0}):
            with self.assertRaises(ValueError):
                ContextGroupBuilder(len, **kwargs)

    def test_dialogue(self):
        text = "「猫です。」『犬です！』"
        group = ContextGroupBuilder(len).build(text)[0]
        self.assertEqual(group.text, text)
        self.assertEqual(len(group.sentences), 2)

    def test_no_terminal(self):
        self.assertEqual(ContextGroupBuilder(len).build("猫")[0].text, "猫")

    def test_exact_budget(self):
        self.assertEqual(
            ContextGroupBuilder(len, max_tokens=2).build("猫。")[0].token_count,
            2,
        )
