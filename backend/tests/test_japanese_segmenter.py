import unittest

from app.nlp.common import SentenceSegment, segment_japanese_sentences, split_sentences


class JapaneseSentenceSegmenterTests(unittest.TestCase):
    def texts(self, source):
        return [segment.text for segment in segment_japanese_sentences(source)]

    def test_basic_sentences(self):
        self.assertEqual(
            self.texts("今日は晴れです。明日は雨です！本当ですか？"),
            ["今日は晴れです。", "明日は雨です！", "本当ですか？"],
        )

    def test_dialogue_and_closing_quotes(self):
        self.assertEqual(
            self.texts("彼は言った。「行きましょう！」そして歩き出した。"),
            ["彼は言った。", "「行きましょう！」", "そして歩き出した。"],
        )

    def test_nested_brackets_and_quotes_are_kept(self):
        source = "彼女は「これは（大切な話）です。」と言った。"
        self.assertEqual(
            self.texts(source),
            ["彼女は「これは（大切な話）です。」", "と言った。"],
        )

    def test_consecutive_terminators_form_one_boundary(self):
        self.assertEqual(
            self.texts("本当！？次はどうする……"),
            ["本当！？", "次はどうする……"],
        )

    def test_ellipsis_does_not_end_sentence(self):
        self.assertEqual(
            self.texts("ええ……そうですね。次へ進みます。"),
            ["ええ……そうですね。", "次へ進みます。"],
        )

    def test_newline_is_not_a_boundary(self):
        self.assertEqual(
            self.texts("これは一つの\n文です。次の文です。"),
            ["これは一つの\n文です。", "次の文です。"],
        )

    def test_text_without_terminator(self):
        self.assertEqual(self.texts("まだ終わっていない文章"), ["まだ終わっていない文章"])

    def test_whitespace_is_excluded_and_offsets_are_exact(self):
        source = "  猫です。\n  犬です！  "
        segments = segment_japanese_sentences(source)
        self.assertEqual(
            segments,
            [
                SentenceSegment(0, "猫です。", 2, 6),
                SentenceSegment(1, "犬です！", 9, 13),
            ],
        )
        for segment in segments:
            self.assertEqual(source[segment.start:segment.end], segment.text)

    def test_indices_are_sequential(self):
        segments = segment_japanese_sentences("一。二。三。")
        self.assertEqual([segment.index for segment in segments], [0, 1, 2])

    def test_compatibility_wrapper_for_japanese(self):
        self.assertEqual(split_sentences("一。二！", "ja"), ["一。", "二！"])

    def test_korean_behavior_is_preserved(self):
        self.assertEqual(split_sentences("안녕하세요. 반갑습니다!", "ko"), ["안녕하세요.", "반갑습니다!"])


if __name__ == "__main__":
    unittest.main()
