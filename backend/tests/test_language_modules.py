"""Registry contracts and regression tests without MT/embedding downloads."""
import hashlib
import subprocess
import sys
import unittest
from typing import get_args
from unittest.mock import Mock, patch

from app import nlp, parsing
from app.config import settings
from app.context_lookup_schemas import SourceLang, TargetLang
from app.nlp.alignment.aligner import TranslationAligner
from app.nlp.alignment.service import SUPPORTED_ALIGNMENT_PAIRS
from app.nlp.common import SentenceSegment, segment_japanese_sentences, split_sentences
from app.nlp.context import ContextGroupBuilder
from app.nlp.languages import LANGUAGE_MODULES, SourceLanguage
from app.nlp.wsd.context import build_context, word_occurrences
from app.providers.cache_key import translation_cache_key
from app.providers.context_input import contextual_spans, japanese_spans
from app.providers.languages import MADLAD_TARGET_CODES, NLLB_SOURCE_CODES, NLLB_TARGET_CODES, TargetLanguage, validate_pair
from app.providers.result import SourceSpan, assemble, legacy_spans
from app.routers import translate as route
from app.schemas import TranslateIn


class LanguageModuleTests(unittest.TestCase):
    def test_registered_source_and_target_capabilities_are_separate(self):
        self.assertEqual(set(LANGUAGE_MODULES), {"ja", "ko", "ru", "en"})
        self.assertEqual(nlp.SUPPORTED, ("ja", "ko", "en", "ru"))
        self.assertEqual(set(get_args(SourceLanguage)), set(nlp.SUPPORTED))
        self.assertEqual(set(get_args(SourceLang)), set(nlp.SUPPORTED))
        self.assertEqual(set(NLLB_SOURCE_CODES), set(nlp.SUPPORTED))
        self.assertEqual(set(get_args(TargetLang)), {"ru", "en"})
        self.assertEqual(set(get_args(TargetLanguage)), {"ru", "en", "ja", "ko"})
        self.assertEqual(set(NLLB_TARGET_CODES), {"ru", "en", "ja", "ko"})
        self.assertEqual(set(MADLAD_TARGET_CODES), set(NLLB_TARGET_CODES))
        self.assertEqual(SUPPORTED_ALIGNMENT_PAIRS, {("ja", "ru"), ("ja", "en")})
        for lang, module in LANGUAGE_MODULES.items():
            self.assertEqual(module.code, lang)
            self.assertIs(nlp.get_language_module(lang), module)
            self.assertEqual(module.source is not None, lang in nlp.SUPPORTED)
        self.assertTrue(nlp.get_source_module("ja").contextual_translation)
        self.assertFalse(nlp.get_source_module("ko").contextual_translation)
        self.assertFalse(nlp.get_source_module("en").contextual_translation)
        self.assertIsNotNone(nlp.get_source_module("en").grammar)
        self.assertFalse(nlp.get_source_module("ru").contextual_translation)
        self.assertIsNotNone(nlp.get_source_module("ru").grammar)

    def test_unsupported_source_is_rejected_explicitly(self):
        for lang in ("de", "fr"):
            with self.subTest(lang=lang):
                with self.assertRaises(ValueError):
                    nlp.analyze(lang, "text")
                with self.assertRaises(ValueError):
                    parsing.extract_paragraphs("test.txt", b"text", lang)
                with self.assertRaises(ValueError):
                    validate_pair(lang, "en")
        with self.assertRaises(ValueError):
            nlp.segment_sentences("text", "fr")
        # A provider code alone must not enable an unsupported book language.
        with patch.dict(NLLB_SOURCE_CODES, {"fr": "fra_Latn"}), self.assertRaises(ValueError):
            validate_pair("fr", "ru")

    def test_registry_import_does_not_initialize_heavy_analyzers(self):
        code = """
import sys
from app import nlp
from app.providers import languages
assert nlp.SUPPORTED == ("ja", "ko", "en", "ru")
assert nlp.segment_sentences("Dr. Smith arrived.", "en")[0].text == "Dr. Smith arrived."
assert nlp.segment_sentences("고양이.", "ko")[0].text == "고양이."
for module in ("app.nlp.ja", "app.nlp.ko", "app.nlp.en", "app.nlp.ru", "app.nlp.ru_grammar", "app.nlp.en_grammar", "app.nlp.grammar_patterns",
               "fugashi", "kiwipiepy", "spacy", "pymorphy3", "torch", "transformers", "sentence_transformers"):
    assert module not in sys.modules, module
"""
        result = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=30)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_original_morphology_and_grammar_are_reused(self):
        from app.nlp import ja, ko
        from app.nlp.grammar_patterns import recognize

        text = "🐈 雨が降っていた。静かな谷。"
        tokens = nlp.analyze("ja", text)
        self.assertEqual(tokens, ja.analyze(text))
        self.assertEqual("".join(token["s"] for token in tokens), text)
        patterns = nlp.get_source_module("ja").grammar(tokens)
        self.assertEqual(patterns, recognize(tokens))
        self.assertIn("aspect_past", [p["id"] for p in patterns])
        text = "🐈 고양이가 잔다. 손을 들었다."
        tokens = nlp.analyze("ko", text)
        self.assertEqual(tokens, ko.analyze(text))
        self.assertEqual("".join(token["s"] for token in tokens), text)
        self.assertIsNone(nlp.get_source_module("ko").grammar)

    def test_all_segmenters_keep_exact_unicode_offsets(self):
        for lang, text, expected in (
            ("ja", "　🐈猫。\n 猫。 「犬！？」", ["🐈猫。", "猫。", "「犬！？」"]),
            ("ko", " \t고양이.\n고양이.  「개!?」\r\n끝", ["고양이.", "고양이.", "「개!?」", "끝"]),
            ("en", "  Dr. Smith arrived. 🐈 The cat slept. ", ["Dr. Smith arrived.", "🐈 The cat slept."]),
            ("ru", "  г. Москва. 🐈 Кошка спит. ", ["г. Москва.", "🐈 Кошка спит."]),
        ):
            with self.subTest(lang=lang):
                segments = nlp.segment_sentences(text, lang)
                self.assertEqual([s.text for s in segments], expected)
                self.assertEqual(split_sentences(text, lang), expected)
                self.assertEqual([s.index for s in segments], list(range(len(segments))))
                previous = 0
                for segment in segments:
                    self.assertLessEqual(previous, segment.start)
                    self.assertEqual(text[previous:segment.start].strip(), "")
                    self.assertEqual(text[segment.start:segment.end], segment.text)
                    previous = segment.end
                self.assertEqual(text[previous:].strip(), "")
                self.assertEqual(nlp.segment_sentences(" \n\t ", lang), [])

    def test_korean_repeated_offsets_and_legacy_input_compatibility(self):
        text = " 🐈고양이.\n고양이.  끝 "
        segments = nlp.segment_sentences(text, "ko")
        self.assertEqual(segments, [
            SentenceSegment(0, "🐈고양이.", 1, 6),
            SentenceSegment(1, "고양이.", 7, 11),
            SentenceSegment(2, "끝", 13, 14),
        ])
        self.assertEqual(legacy_spans(text, "ko"), [
            SourceSpan(s.text, s.start, s.end) for s in segments
        ])
        self.assertEqual(legacy_spans("  ", "ko"), [SourceSpan("  ", 0, 2)])
        self.assertEqual(nlp.segment_sentences(" 猫。\n 猫。", "ja"),
                         segment_japanese_sentences(" 猫。\n 猫。"))

    def test_context_uses_exact_second_korean_sentence(self):
        text = "손을 들었다.\n손을 들었다."
        tokens = nlp.analyze("ko", text)
        occurrences = word_occurrences(text, tokens)
        index = next(i for i, o in enumerate(occurrences) if o.start == text.rindex("손"))
        context = build_context(text, "ko", occurrences, index)
        self.assertEqual(context.source_text, "손을 들었다.")
        self.assertEqual(context.source_start, text.rindex("손"))
        self.assertFalse(context.repeated_in_sentence)

    def test_context_builder_accepts_other_segmenters_without_enabling_pairs(self):
        text = "Dr. Smith arrived. He left."
        groups = ContextGroupBuilder(len, max_sentences=1,
                                     segmenter=nlp.get_language_module("en").segmenter).build(text)
        self.assertEqual([g.text for g in groups], ["Dr. Smith arrived.", "He left."])
        self.assertTrue(all(text[g.start:g.end] == g.text for g in groups))
        with self.assertRaises(ValueError):
            contextual_spans("고양이. 개.", "ko", len)

    def test_context_input_compatibility_and_paragraph_boundaries(self):
        text = " 猫。 犬。\n\n 鳥。"
        with patch.multiple(settings, translation_context_max_sentences=2, translation_context_max_tokens=100):
            spans = contextual_spans(text, "ja", len)
            self.assertEqual(spans, japanese_spans(text, len))
            self.assertEqual([s.text for s in spans], ["猫。 犬。", "鳥。"])
            self.assertTrue(all(text[s.start:s.end] == s.text for s in spans))

    def test_default_aligner_capability_is_not_expanded(self):
        aligner = TranslationAligner(Mock())
        self.assertEqual(set(aligner.segmenters), {"ja", "ru", "en"})
        for lang, segmenter in aligner.segmenters.items():
            self.assertIs(segmenter, nlp.get_language_module(lang).segmenter)
        # Custom injection remains available to offline experiments.
        custom = TranslationAligner(Mock(), segmenters={"ko": nlp.get_language_module("ko").segmenter})
        self.assertIn("ko", custom.segmenters)

    def test_source_import_encodings_and_paragraph_joiners(self):
        self.assertEqual(parsing.extract_paragraphs("a.txt", "猫。\n犬。".encode("cp932"), "ja"), ["猫。", "犬。"])
        self.assertEqual(parsing.extract_paragraphs("b.txt", "고양이.\n개.".encode("cp949"), "ko"),
                         ["고양이.", "개."])
        with patch.object(parsing, "MAX_PARAGRAPH", 8):
            self.assertEqual(parsing._split_long("猫。 犬。 鳥。 山。 川。", "ja"),
                             ["猫。犬。鳥。山。", "川。"])
            self.assertEqual(parsing._split_long("개. 고양이. 새. 산.", "ko"), ["개. 고양이.", "새. 산."])


class LanguageModuleApiTests(unittest.TestCase):
    def test_existing_translation_cache_keys_and_grammar_shape(self):
        translator = Mock()
        translator.name = "madlad"
        translator.translate.return_value = "Перевод."
        translator.translate_detailed.side_effect = lambda text, lang, *, target_lang: assemble(
            text, lang, target_lang, "madlad", "test",
            [(SourceSpan(text, 0, len(text)), "Translation.")])
        with patch.multiple(route, get_translator=Mock(return_value=translator),
                            word_levels=Mock(return_value={}), alignment_requested=Mock(return_value=False)), \
                patch.multiple(settings, translation_provider="madlad", translation_fallback=""):
            for lang, text, suffix in (("ja", "雨が降っていた。", ":ja-nlp-v2:grammar-v1"),
                                       ("ko", "비가 내렸다.", "")):
                for target_lang in ("ru", "en"):
                    with self.subTest(source=lang, target=target_lang):
                        db = Mock()
                        db.get.return_value = None
                        value = route.translate(TranslateIn(lang=lang, text=text, explain=False,
                                                             target_lang=target_lang), db, Mock())
                        expected = translation_cache_key(text, lang, False, target_lang) + suffix
                        self.assertEqual(db.merge.call_args.args[0].key, hashlib.sha256(expected.encode()).hexdigest())
                        self.assertEqual((value["source_lang"], value["target_lang"]), (lang, target_lang))
                        self.assertEqual("grammar_patterns" in value, lang == "ja")
                        self.assertEqual("grammar_offset_encoding" in value, lang == "ja")
                        if lang == "ja":
                            self.assertIn("aspect_past", [g["id"] for g in value["grammar_patterns"]])
