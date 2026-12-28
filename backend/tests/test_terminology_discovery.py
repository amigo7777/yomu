import unittest

from app.nlp.terminology_discovery import discover_names
from tests.test_terminology import book


class NameDiscoveryTests(unittest.TestCase):
    def test_japanese_occurrences_and_offsets(self):
        def analyzer(lang, text):
            return [{"s": "😀", "t": "x"}, {"s": "美咲", "t": "w", "n": "given", "r": "みさき"},
                    {"s": "。", "t": "x"}]
        b = book(("😀美咲。", ""), ("😀美咲。", None))
        result = discover_names(b, analyzer=analyzer)
        self.assertEqual(len(result), 1)
        self.assertEqual(result[0]["paragraph_count"], 2)
        self.assertEqual(result[0]["reading"], "みさき")
        self.assertEqual([o["start"] for o in result[0]["occurrences"]], [1, 1])

    def test_korean_particles_and_english_possessives(self):
        for lang, surface, head, tok in [
                ("ko", "서울에서", "서울", {"l": "서울", "n": "proper"}),
                ("en", "Anna's", "Anna", {"p": "PROPN", "m": [{"f": "Anna"}]})]:
            with self.subTest(lang=lang):
                b = book((surface, ""), source=lang)
                result = discover_names(b, analyzer=lambda *_: [{"s": surface, "t": "w", **tok}])
                self.assertEqual(result[0]["occurrences"][0]["text"], head)
                self.assertEqual(result[0]["occurrences"][0]["end"], len(head))

    def test_russian_lemma_can_group_inflections(self):
        b = book(("Анна", ""), ("Анны", ""), source="ru", target="en")
        result = discover_names(b, analyzer=lambda _, t: [{"s": t, "t": "w", "p": "NOUN"}],
                                russian_name=lambda t: ("анна", "given"))
        self.assertEqual(result[0]["headword"], "анна")
        self.assertEqual(result[0]["paragraph_count"], 2)

    def test_invalid_token_stream_is_not_silently_accepted(self):
        b = book(("美咲。", ""))
        for tokens in [[], [{"s": "wrong", "t": "x"}], [{"s": "", "t": "x"}]]:
            with self.subTest(tokens=tokens), self.assertRaises(ValueError):
                discover_names(b, analyzer=lambda *_: tokens)

    def test_existing_analyzers_smoke(self):
        for lang, target, original, expected in [
            ("ja", "ru", "東京に行った。", "東京"),
            ("ko", "ru", "서울에서 만났다.", "서울"),
            ("en", "ru", "Anna arrived.", "Anna"),
            ("ru", "en", "Анна пришла.", "анна"),
        ]:
            with self.subTest(lang=lang):
                result = discover_names(book((original, ""), source=lang, target=target))
                self.assertIn(expected, [c["headword"] for c in result])
