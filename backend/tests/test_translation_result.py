import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from app.config import settings
from app.providers import FallbackTranslator
from app.providers.cache_key import translation_cache_key
from app.providers.context_input import japanese_spans
from app.providers.madlad import MadladTranslator
from app.providers.result import SourceSpan, assemble, legacy_spans


class TranslationResultTests(unittest.TestCase):
    def test_offsets_repeated_paragraphs(self):
        text = " 猫。\n\n 猫。"
        spans = japanese_spans(text, len)
        self.assertEqual([(s.start, s.end) for s in spans], [(1, 3), (6, 8)])
        self.assertTrue(all(text[s.start:s.end] == s.text for s in spans))

    def test_long_offsets(self):
        text = " 長い文章、さらに長い文章。"
        with patch.object(settings, "translation_context_max_tokens", 5):
            spans = japanese_spans(text, len)
        self.assertEqual("".join(s.text for s in spans), text.strip())
        self.assertTrue(all(text[s.start:s.end] == s.text for s in spans))

    def test_legacy_repeated(self):
        self.assertEqual([s.start for s in legacy_spans("猫。 猫。", "ja")], [0, 3])

    def test_assemble(self):
        result = assemble("猫。犬。", "ja", "ru", "test", "model",
                          [(SourceSpan("猫。", 0, 2), "Кот."),
                           (SourceSpan("犬。", 2, 4), "Пёс.")])
        self.assertEqual(result.translation, "Кот. Пёс.")
        for g in result.groups:
            self.assertEqual(result.translation[g.target_start:g.target_end], g.target_text)

    def test_madlad_legacy_equivalence(self):
        model = MadladTranslator()
        model._tok = lambda s, **kw: SimpleNamespace(input_ids=list(s))
        with patch.object(settings, "translation_context_enabled", True), patch.object(model, "_load"), patch.object(model, "_sentence", return_value="Кот и пёс.") as run:
            detailed = model.translate_detailed("猫。犬。", "ja")
            run.assert_called_once_with("猫。犬。", contextual=True, target_lang="ru")
            self.assertEqual(model.translate("猫。犬。", "ja"), detailed.translation)

    def test_madlad_korean_legacy_equivalence(self):
        model = MadladTranslator()
        with patch.object(model, "_load"), patch.object(model, "_sentence", side_effect=lambda s, *a, **kw: s):
            detailed = model.translate_detailed("고양이. 개.", "ko")
            self.assertEqual(model.translate("고양이. 개.", "ko"), detailed.translation)
            self.assertEqual(len(detailed.groups), 2)

    def test_fallback_provenance(self):
        primary, fallback = MadladTranslator(), Mock(name="future")
        fallback.name = "future-local"
        expected = assemble("猫。", "ja", "ru", "future-local", "model", [(SourceSpan("猫。", 0, 2), "Кот.")])
        with patch("app.providers.languages.LOCAL_PROVIDERS", frozenset({"madlad", "future-local"})), \
                patch.object(primary, "translate_detailed", side_effect=RuntimeError), patch.object(fallback, "translate_detailed", return_value=expected):
            self.assertEqual(FallbackTranslator(primary, fallback).translate_detailed("猫。", "ja"), expected)

    def test_cache_configuration(self):
        key = translation_cache_key("猫。", "ja", False)
        with patch.object(settings, "translation_context_enabled", not settings.translation_context_enabled):
            self.assertNotEqual(key, translation_cache_key("猫。", "ja", False))
        self.assertNotEqual(key, translation_cache_key("猫。", "ja", False, "en"))
