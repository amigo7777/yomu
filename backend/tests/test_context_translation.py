import unittest
from types import SimpleNamespace
from unittest.mock import patch

from app.config import settings
from app.providers import FallbackTranslator
from app.providers.context_input import japanese_inputs
from app.providers.madlad import MadladTranslator
from app.providers.nllb import NllbTranslator


class ContextTranslationTests(unittest.TestCase):
    def setUp(self):
        for key, value in (
            ("translation_context_enabled", True),
            ("translation_context_max_sentences", 4),
            ("translation_context_max_tokens", 400),
        ):
            p = patch.object(settings, key, value)
            p.start()
            self.addCleanup(p.stop)

    def test_madlad_group_and_prefix(self):
        model = MadladTranslator()
        calls = []
        def tok(text, **kwargs):
            calls.append((text, kwargs))
            return SimpleNamespace(input_ids=list(text))
        model._tok = tok
        with patch.object(model, "_load"), patch.object(model, "_sentence", return_value="ru") as run:
            self.assertEqual(model.translate("猫。犬。", "ja"), "ru")
            run.assert_called_once_with("猫。犬。", contextual=True, target_lang="ru")
        self.assertTrue(all(s.startswith("<2ru> ") and not k["truncation"]
                            and k["add_special_tokens"] for s, k in calls))

    def test_nllb_group_and_language(self):
        model = NllbTranslator()
        class Tokenizer:
            src_lang = None
            def __call__(self, text, **kwargs):
                assert self.src_lang == "jpn_Jpan"
                assert not kwargs["truncation"]
                assert kwargs["add_special_tokens"]
                return SimpleNamespace(input_ids=list(text))
        model._tok = Tokenizer()
        with patch.object(model, "_load"), patch.object(model, "_run", return_value="ru") as run:
            self.assertEqual(model.translate("猫。犬。", "ja"), "ru")
            run.assert_called_once_with("猫。犬。", "ja", 4, contextual=True, target_lang="ru")

    def test_disabled(self):
        model = MadladTranslator()
        with patch.object(settings, "translation_context_enabled", False), patch.object(model, "_load"), patch.object(model, "_sentence", return_value="ru") as run:
            self.assertEqual(model.translate("猫。犬。", "ja"), "ru ru")
            self.assertEqual(run.call_count, 2)

    def test_korean_unchanged(self):
        model = NllbTranslator()
        with patch.object(model, "_load"), patch.object(model, "_run", return_value="ru") as run:
            self.assertEqual(model.translate("고양이. 개.", "ko"), "ru ru")
            self.assertEqual(run.call_count, 2)

    def test_long_sentence_no_loss(self):
        text = "長い文章、さらに長い文章です。"
        with patch.object(settings, "translation_context_max_tokens", 5):
            parts = japanese_inputs(text, len)
        self.assertEqual("".join(parts), text)
        self.assertTrue(all(0 < len(p) <= 5 for p in parts))

    def test_paragraph_boundaries(self):
        self.assertEqual(japanese_inputs("猫。\n\n犬。", len), ["猫。", "犬。"])

    def test_empty(self):
        self.assertEqual(japanese_inputs("  ", len), [])

    def test_fallback(self):
        primary, fallback = MadladTranslator(), NllbTranslator()
        translator = FallbackTranslator(primary, fallback)
        with patch.object(primary, "translate", side_effect=RuntimeError("failed")), patch.object(fallback, "translate", return_value="ru") as run:
            self.assertEqual(translator.translate("猫。犬。", "ja"), "ru")
            run.assert_called_once_with("猫。犬。", "ja")
            self.assertEqual(translator.name, "nllb")
