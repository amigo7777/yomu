import unittest
from unittest.mock import Mock, patch

from app.config import settings
from app.nlp.context import ContextBudgetError
from app.providers.madlad import IncompleteWindowOutput, MadladTranslator
from tests import test_translation_languages as fixtures


class WindowProviderTests(unittest.TestCase):
    def setUp(self):
        # Reuse the lightweight tokenizer and model fixtures; no Torch weights.
        self.fixture = fixtures.ProviderLanguageTests()
        self.fixture.setUp()
        self.addCleanup(self.fixture.doCleanups)
        self.model = self.fixture.model(MadladTranslator)
        self.model._model.generation_config.eos_token_id = 1

    def test_one_generation_with_correct_prefix_and_no_truncation(self):
        self.model._model.generate.return_value = [[0, 3, 1]]
        result = self.model.translate_paragraph_window(("猫。", "犬。"), "ja", target_lang="en")
        self.assertEqual(result.source_text, "猫。\n\n犬。")
        self.assertEqual(result.target_lang, "en")
        self.model._model.generate.assert_called_once()
        self.assertTrue(all(c[0].startswith("<2en> ") and c[2]["truncation"] is False
                            for c in self.model._tok.calls))

    def test_sentence_and_token_budget(self):
        for config in ({"translation_context_max_sentences": 1}, {"translation_context_max_tokens": 4}):
            with self.subTest(config=config), patch.multiple(settings, **config):
                with self.assertRaises(ContextBudgetError):
                    self.model.translate_paragraph_window(("猫。", "犬。"), "ja", target_lang="ru")
        self.model._model.generate.assert_not_called()

    def test_reject_missing_eos_or_cap(self):
        for tokens in ([0, 3, 5], [0, 3, 1]):
            with self.subTest(tokens=tokens), patch("app.providers.madlad.textcheck.token_budget",
                                                    return_value=2 if tokens[-1] == 1 else 10):
                self.model._model.generate.return_value = [tokens]
                with self.assertRaises(IncompleteWindowOutput):
                    self.model.translate_paragraph_window(("猫。", "犬。"), "ja", target_lang="ru")

    def test_release_clears_model_and_tokenizer(self):
        self.fixture.torch.cuda.is_available = Mock(return_value=True)
        self.model.release()
        self.assertIsNone(self.model._model)
        self.assertIsNone(self.model._tok)
        self.fixture.torch.cuda.empty_cache.assert_called_once()

    def test_legacy_generation_unchanged(self):
        self.model._model.generate.return_value = [[0, 3, 5]]
        self.assertTrue(self.model.translate_detailed("猫。", "ja", target_lang="en").translation)
