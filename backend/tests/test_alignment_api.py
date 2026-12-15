import unittest
from unittest.mock import Mock, patch
from app.nlp.alignment import service
from app.providers.result import SourceSpan, assemble
from app.routers import translate as router_module
from app.schemas import TranslateIn


class AlignmentApiTests(unittest.TestCase):
    def setUp(self):
        self.result = assemble("猫。", "ja", "ru", "madlad", "test",
                               [(SourceSpan("猫。", 0, 2), "Кот.")])

    def test_disabled(self):
        with patch.object(service.settings, "translation_alignment_enabled", False):
            self.assertFalse(service.alignment_requested("ja", "猫。"))

    def test_supported(self):
        with patch.multiple(service.settings, translation_alignment_enabled=True,
                            translation_provider="madlad", translation_fallback="nllb",
                            translation_alignment_max_chars=10):
            self.assertTrue(service.alignment_requested("ja", "猫。"))
            self.assertFalse(service.alignment_requested("ko", "고양이"))
            self.assertFalse(service.alignment_requested("ja", "猫"*11))

    def test_failure(self):
        aligner = Mock()
        aligner.align.side_effect = RuntimeError("model unavailable")
        with patch.object(service, "_aligner", aligner):
            self.assertIsNone(service.try_alignment(self.result))

    def test_busy(self):
        with service._lock:
            self.assertIsNone(service.try_alignment(self.result))

    def test_cache_failure_not_saved(self):
        db = Mock()
        db.get.return_value = None
        value = {"translation": "Кот.", "alignment": None}
        self.assertEqual(router_module.cached(db, "key", lambda: value,
                         cacheable=lambda v: v["alignment"] is not None), value)
        db.merge.assert_not_called()
        db.commit.assert_not_called()

    def test_router_preserves_translation(self):
        translator = Mock()
        translator.translate_detailed.return_value = self.result
        db = Mock()
        db.get.return_value = None
        with patch.object(router_module, "alignment_requested", return_value=True), \
             patch.object(router_module, "get_translator", return_value=translator), \
             patch.object(router_module.nlp, "analyze", return_value=[]), \
             patch.object(router_module.grammar, "describe", return_value=[]), \
             patch.object(router_module, "try_alignment", return_value=None):
            value = router_module.translate(TranslateIn(lang="ja", text="猫。", explain=False), db, Mock())
        self.assertEqual(value["translation"], "Кот.")
        self.assertEqual(value["source"], "madlad")
        self.assertIsNone(value["alignment"])
        translator.translate.assert_not_called()
        db.merge.assert_not_called()
