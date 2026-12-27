import unittest
from unittest.mock import patch

from app.nlp.translation_checks import numeric_check, negation_check, script_check


class LexicalCheckTests(unittest.TestCase):
    def test_numeric_unicode_counts_and_offsets(self):
        source, target = "本を１５冊と１５冊買った。", "Купил 15 и 50 книг."
        status, flags = numeric_check(source, target)
        self.assertEqual(status["source_integers"], 2)
        self.assertEqual(flags[0]["kind"], "numeric_mismatch")
        self.assertEqual(flags[0]["evidence"]["reason"], "different_explicit_integers")
        for text, key in [(source, "source_spans"), (target, "target_spans")]:
            for evidence in flags[0][key]:
                self.assertEqual(text[evidence["start"]:evidence["end"]], evidence["text"])
        self.assertEqual(numeric_check("１５冊。", "15 книг.")[1], [])
        self.assertEqual(numeric_check("15 и 2", "2 and 15")[1], [])

    def test_written_numbers_advisory_and_complex_abstention(self):
        _, flags = numeric_check("15 книг", "fifteen books")
        self.assertEqual(flags[0]["evidence"]["reason"], "source_integer_not_explicit")
        for source, target in [("1,000", "1000"), ("1 000", "1000"), ("3.5", "3,5"), ("-15", "15"), ("12:30", "12 30")]:
            with self.subTest(source=source):
                status, flags = numeric_check(source, target)
                self.assertEqual(status["reason"], "complex_numeric_format")
                self.assertEqual(flags, [])

    def test_negation_not_count_or_substring(self):
        self.assertEqual(negation_check("Он никогда не был дома.", "He was never home.", "ru", "en")[1], [])
        self.assertEqual(negation_check("Небо синее.", "The sky is blue.", "ru", "en")[1], [])
        self.assertEqual(negation_check("He didn't go.", "Он ушёл.", "en", "ru")[1][0]["kind"],
                         "negation_marker_mismatch")

    def test_morphological_markers_with_injected_analyzer(self):
        negative = [{"s": "来なかった", "t": "w", "m": [{"p": "助動詞", "l": "ない"}]}]
        positive = [{"s": "少ない", "t": "w", "m": [{"p": "形容詞", "l": "少ない"}]}]
        with patch("app.nlp.translation_checks.analyze", return_value=negative):
            self.assertEqual(negation_check("来なかった", "Он пришёл", "ja", "ru")[1][0]["source_spans"][0]["text"],
                             "来なかった")
        with patch("app.nlp.translation_checks.analyze", return_value=positive):
            self.assertEqual(negation_check("少ない", "Мало", "ja", "ru")[1], [])

    def test_source_copy_and_residue_not_generic_target_script(self):
        self.assertEqual(script_check("猫が眠っている。", "猫が眠っている。", "ja")[0]["kind"], "possible_source_copy")
        flags = script_check("猫が眠っている。", "Кошка 眠っている.", "ja")
        self.assertEqual(flags[0]["kind"], "possible_source_script_residue")
        self.assertEqual(script_check("猫が眠っている。", "Кошка 日本.", "ja"), [])
        self.assertEqual(script_check("Hello John", "Bonjour John", "en"), [])


class FakeTopics:
    """Orthogonal concept vectors, not real embeddings."""
    def __init__(self):
        self.calls = []

    def encode(self, texts):
        self.calls.append(list(texts))
        vectors = []
        for text in texts:
            topics = ("cat" in text.lower() or "猫" in text or "кош" in text.lower(),
                      "train" in text.lower() or "電車" in text or "поезд" in text.lower(),
                      "election" in text.lower() or "выбор" in text.lower())
            vector = [float(t) for t in topics]
            vectors.append(vector if any(vector) else [0.0, 0.0, 0.0])
        return vectors


class CompletenessTests(unittest.TestCase):
    def setUp(self):
        from app.nlp.translation_quality import TranslationQualityChecker
        self.provider = FakeTopics()
        self.checker = TranslationQualityChecker(self.provider)
        self.source = "Cats sleep. Trains arrive."

    def check(self, target):
        return self.checker.check(self.source, target, "en", "ru")

    def test_bidirectional_omission_addition(self):
        omitted = self.check("Кошки спят.")
        self.assertEqual(omitted["status"], "review")
        self.assertEqual([f["kind"] for f in omitted["flags"]], ["possible_omission"])
        evidence = omitted["flags"][0]
        self.assertEqual(evidence["source_spans"][0]["text"], "Trains arrive.")
        self.assertEqual(evidence["evidence"]["best_similarity"], 0)
        added = self.check("Кошки спят. Поезда прибывают. Выборы завтра.")
        self.assertEqual([f["kind"] for f in added["flags"]], ["possible_addition"])
        self.assertEqual(added["flags"][0]["target_spans"][0]["text"], "Выборы завтра.")
        self.assertEqual(len(self.provider.calls), 2)
        for text, key in [(self.source, "source_spans"), ("Кошки спят. Поезда прибывают. Выборы завтра.", "target_spans")]:
            for evidence in added["flags"][0][key]:
                self.assertEqual(text[evidence["start"]:evidence["end"]], evidence["text"])

    def test_reorder_and_merge_not_automatically_errors(self):
        for target in ["Поезда прибывают. Кошки спят.", "Кошки спят, а поезда прибывают."]:
            with self.subTest(target=target):
                result = self.check(target)
                self.assertEqual(result["status"], "no_flags")
                self.assertEqual(result["flags"], [])
        result = self.checker.check("Cats sleep and trains arrive.", "Кошки спят. Поезда прибывают.", "en", "ru")
        self.assertEqual(result["status"], "no_flags")
        best = result["checks"]["semantic"]["coverage"]["source"][0]
        self.assertEqual(best["best_opposing_indices"], [0, 1])

    def test_empty_repetition_and_punctuation(self):
        from app.nlp.translation_quality import TranslationQualityChecker
        checker = TranslationQualityChecker()
        self.assertEqual(checker.check("Cats sleep.", "", "en", "ru")["flags"][0]["kind"], "empty_translation")
        self.assertEqual(checker.check("Cats sleep.", "…", "en", "ru")["flags"][0]["kind"], "possible_empty_content")
        results = checker.check("Cats sleep.", "Кошки спят. Кошки спят.", "en", "ru")
        self.assertIn("possible_repetition", [f["kind"] for f in results["flags"]])
        self.assertEqual(checker.check("Cats sleep. Cats sleep.", "Кошки спят. Кошки спят.", "en", "ru")["flags"], [])
        self.assertEqual(self.provider.calls, [])

    def test_limits_errors_and_disabled(self):
        from app.nlp.translation_quality import TranslationQualityChecker, QualityProfile
        with self.assertRaises(ValueError):
            QualityProfile(similarity_threshold=float("nan"))
        bounded = TranslationQualityChecker(self.provider, QualityProfile(max_sentences=1))
        self.assertEqual(bounded.check(self.source, "Кошки спят.", "en", "ru")["checks"]["semantic"]["status"],
                         "skipped_limit")
        self.assertEqual(self.provider.calls, [])
        bounded = TranslationQualityChecker(self.provider, QualityProfile(max_chars=3))
        self.assertEqual(bounded.check(self.source, "Кошки спят.", "en", "ru")["status"], "incomplete")
        with patch.object(self.provider, "encode", side_effect=RuntimeError("no cached model")):
            result = self.checker.check("I bought 15 books.", "Я купил 50 книг.", "en", "ru")
            self.assertEqual(result["status"], "incomplete")
            self.assertEqual(result["checks"]["semantic"]["status"], "error")
            self.assertIn("numeric_mismatch", [f["kind"] for f in result["flags"]])
        result = TranslationQualityChecker().check(self.source, "Кошки спят.", "en", "ru")
        self.assertEqual(result["checks"]["semantic"]["status"], "disabled")
        self.assertEqual(result["status"], "no_flags")

    def test_real_japanese_korean_morphology(self):
        for source_lang, negative, positive in (
            ("ja", "彼は来ませんでした。", "本は少ない。"),
            ("ko", "그는 오지 않았다.", "안녕하세요."),
        ):
            with self.subTest(lang=source_lang):
                self.assertEqual(negation_check(negative, "Он пришёл.", source_lang, "ru")[1][0]["kind"],
                                 "negation_marker_mismatch")
                self.assertEqual(negation_check(positive, "Мало.", source_lang, "ru")[1], [])


class ProvenanceTests(unittest.TestCase):
    def test_exact_unicode_source_and_target_gaps(self):
        from app.nlp.translation_checks import provenance_check
        source, target = "猫。犬。", "Кошка. Собака."
        groups = [{"index": 0, "source_text": "猫。", "source_start": 0, "source_end": 2,
                   "target_text": "Кошка.", "target_start": 0, "target_end": 6}]
        status, flags = provenance_check(source, target, groups)
        self.assertEqual(status["status"], "completed")
        self.assertEqual([f["kind"] for f in flags], ["source_group_gap", "target_group_gap"])
        self.assertEqual(flags[0]["source_spans"][0]["text"], "犬。")
        self.assertEqual(flags[1]["target_spans"][0]["text"], " Собака.")
        groups.append({"index": 1, "source_text": "犬。", "source_start": 2, "source_end": 4,
                       "target_text": "Собака.", "target_start": 7, "target_end": 14})
        self.assertEqual(provenance_check(source, target, groups)[1], [])

    def test_malformed_provenance_is_incomplete_not_a_false_omission(self):
        from app.nlp.translation_quality import TranslationQualityChecker
        group = {"index": 0, "source_text": "Cats", "source_start": 0, "source_end": 99,
                 "target_text": "Кошки", "target_start": 0, "target_end": 5}
        result = TranslationQualityChecker().check("Cats", "Кошки", "en", "ru", groups=[group])
        self.assertEqual(result["status"], "incomplete")
        self.assertEqual(result["checks"]["provenance"]["status"], "error")
        self.assertEqual(result["flags"], [])
