import unittest

from app.nlp.common import split_sentences
from app.nlp.english import segment_english_sentences


class EnglishSentenceSegmenterTests(unittest.TestCase):
    def assert_segments(self, text, expected):
        segments = segment_english_sentences(text)
        self.assertEqual([s.text for s in segments], expected)
        self.assertEqual([s.index for s in segments], list(range(len(expected))))
        last = 0
        for segment in segments:
            self.assertLessEqual(last, segment.start)
            self.assertEqual(text[segment.start:segment.end], segment.text)
            self.assertEqual(text[last:segment.start].strip(), "")
            self.assertEqual(segment.text, segment.text.strip())
            last = segment.end
        self.assertEqual(text[last:].strip(), "")
        self.assertEqual(split_sentences(text, "en"), expected)
        return segments

    def test_sentences_and_trailing_fragment(self):
        self.assert_segments("The cat slept. The dog ran! Did you see it? No ending",
                             ["The cat slept.", "The dog ran!", "Did you see it?", "No ending"])

    def test_honorifics_initials_and_numbered_abbreviations(self):
        self.assert_segments("Dr. J. R. R. Tolkien met Mrs. Smith. See Fig. 2. They left.",
                             ["Dr. J. R. R. Tolkien met Mrs. Smith.", "See Fig. 2.", "They left."])

    def test_abbreviations_and_initialisms(self):
        self.assert_segments("Use e.g. apples, i.e. fruit. The U.S. Army arrived. They left the U.S. He stayed.",
                             ["Use e.g. apples, i.e. fruit.", "The U.S. Army arrived.",
                              "They left the U.S.", "He stayed."])

    def test_sentence_final_time(self):
        self.assert_segments("At 3.14 p.m. I left. At 2 p.m. yesterday I arrived.",
                             ["At 3.14 p.m.", "I left.", "At 2 p.m. yesterday I arrived."])

    def test_decimal_versions_urls_and_email(self):
        self.assert_segments("Version 2.1 costs $3.14. Visit https://example.com/a?x=1.2. Email a.b@example.org.",
                             ["Version 2.1 costs $3.14.", "Visit https://example.com/a?x=1.2.",
                              "Email a.b@example.org."])

    def test_dialogue_lowercase_attribution(self):
        self.assert_segments('“Stop!” she said. "Really?" he asked. “Yes!”',
                             ['“Stop!” she said.', '"Really?" he asked.', '“Yes!”'])

    def test_dialogue_proper_name_attribution(self):
        self.assert_segments('“Go!” Alice said. “No!” I whispered. “Wait!” He ran.',
                             ['“Go!” Alice said.', '“No!” I whispered.', '“Wait!”', "He ran."])

    def test_nested_closers_and_punctuation_cluster(self):
        self.assert_segments('He yelled (“Stop!!?”). “Yes!” Next.',
                             ['He yelled (“Stop!!?”).', '“Yes!”', 'Next.'])

    def test_ellipsis_inside_and_between_sentences(self):
        self.assert_segments("Well... maybe not. He stopped… Then he left.",
                             ["Well... maybe not.", "He stopped…", "Then he left."])

    def test_line_wraps_and_blank_lines(self):
        self.assert_segments("A long\nline ends. \r\n\r\nNo punctuation\n \nAnother paragraph.",
                             ["A long\nline ends.", "No punctuation", "Another paragraph."])

    def test_repeated_and_supplementary_character_offsets(self):
        text = "  🐈 Cat.\t🐈 Cat.  "
        segments = self.assert_segments(text, ["🐈 Cat.", "🐈 Cat."])
        self.assertEqual([(s.start, s.end) for s in segments], [(2, 8), (9, 15)])

    def test_conservative_no_space(self):
        self.assert_segments("example.com is a domain. A.B.C. Corp. filed a report.",
                             ["example.com is a domain.", "A.B.C. Corp. filed a report."])

    def test_empty_and_punctuation(self):
        for text, expected in (("", []), (" \n\t ", []), ("…?!", ["…?!"]), ("No punctuation", ["No punctuation"])):
            with self.subTest(text=text):
                self.assert_segments(text, expected)
