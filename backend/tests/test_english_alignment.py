"""Core and route integration tests for ja -> en, without live MT or LaBSE."""
import hashlib
import unittest
from dataclasses import asdict
from unittest.mock import Mock, patch

from app.config import settings
from app.context_lookup_schemas import SentenceAlignmentIn
from app.nlp import analyze
from app.nlp.alignment import AlignmentProfile, TranslationAligner
from app.nlp.alignment import service
from app.nlp.wsd.context import build_context, word_occurrences
from app.providers.cache_key import translation_cache_key
from app.providers.result import SourceSpan, assemble
from app.routers import translate as route
from app.schemas import TranslateIn


class Encoder:
    def __init__(self, vectors=None):
        self.vectors = vectors or {}

    def encode(self, texts):
        return [self.vectors.get(text, (0, 0, 1)) for text in texts]


def result(source, target, lang="en", source_lang="ja"):
    return assemble(source, source_lang, lang, "nllb", "fixture",
                    [(SourceSpan(source, 0, len(source)), target)])


class EnglishAlignmentTests(unittest.TestCase):
    def assert_alignment(self, tr, vectors, expected):
        value = TranslationAligner(Encoder(vectors), profile=AlignmentProfile(length_ratio=2)).align(tr)
        self.assertEqual(value.target_lang, "en")
        self.assertEqual([u.alignment_type for u in value.units], expected)
        for text, segments in ((tr.source_text, value.source_segments), (tr.translation, value.target_segments)):
            self.assertEqual([s.index for s in segments], list(range(len(segments))))
            self.assertTrue(all(text[s.start:s.end] == s.text for s in segments))
        return value

    def test_one_to_one_with_title_and_exact_offsets(self):
        value = self.assert_alignment(result("猫。犬。", "Dr. Cat. A dog."),
            {"猫。": (1, 0, 0), "Dr. Cat.": (1, 0, 0), "犬。": (0, 1, 0), "A dog.": (0, 1, 0)},
            ["1:1", "1:1"])
        self.assertEqual([(u.target_start, u.target_end) for u in value.units], [(0, 8), (9, 15)])

    def test_two_to_one(self):
        self.assert_alignment(result("猫。犬。", "A cat and a dog."),
            {"猫。 犬。": (1, 0, 0), "A cat and a dog.": (1, 0, 0), "猫。": (-1, 0, 0), "犬。": (-1, 0, 0)},
            ["2:1"])

    def test_one_to_two(self):
        self.assert_alignment(result("猫と犬。", "A cat. A dog."),
            {"猫と犬。": (1, 0, 0), "A cat. A dog.": (1, 0, 0), "A cat.": (-1, 0, 0), "A dog.": (-1, 0, 0)},
            ["1:2"])

    def test_group_boundaries_repeated_english_and_emoji(self):
        tr = assemble("猫。 猫。", "ja", "en", "madlad", "fixture",
                      [(SourceSpan("猫。", 0, 2), "🐈 Cat."), (SourceSpan("猫。", 3, 5), "🐈 Cat.")])
        a = self.assert_alignment(tr, {"猫。": (1, 0, 0), "🐈 Cat.": (1, 0, 0)}, ["1:1", "1:1"])
        self.assertEqual([u.group_index for u in a.units], [0, 1])
        self.assertEqual([(u.target_start, u.target_end) for u in a.units], [(0, 6), (7, 13)])
        self.assertEqual([(u.source_start, u.source_end) for u in a.units], [(0, 2), (3, 5)])

    def test_possible_omission_not_fake_match(self):
        a = self.assert_alignment(result("猫。", ""), {}, ["1:0"])
        self.assertEqual(a.units[0].status, "possible_omission")
        self.assertIsNone(a.units[0].target_start)

    def test_context_lookup_consumes_new_alignment_with_global_offsets(self):
        tr = result("猫が眠っている。犬が走っている。", "A cat sleeps. A dog runs.")
        a = self.assert_alignment(tr, {
            "猫が眠っている。": (1, 0, 0), "A cat sleeps.": (1, 0, 0),
            "犬が走っている。": (0, 1, 0), "A dog runs.": (0, 1, 0),
        }, ["1:1", "1:1"])
        # The response is accepted by the real context-lookup input schema.
        payload = SentenceAlignmentIn.model_validate({**asdict(a), "offset_encoding": "unicode_codepoint"}).model_dump()
        occurrences = word_occurrences(tr.source_text, analyze("ja", tr.source_text))
        index = next(i for i, o in enumerate(occurrences) if o.token.get("l") == "犬")
        ctx = build_context(tr.source_text, "ja", occurrences, index,
                            translation=tr.translation, target_lang="en", alignment=payload)
        self.assertEqual(ctx.target_status, "available")
        self.assertEqual((ctx.target.text, ctx.target.start, ctx.target.scope), ("A dog runs.", 14, "single_sentence"))
        self.assertEqual(tr.translation[ctx.target.start:ctx.target.end], ctx.target.text)


class MemoryDB:
    def __init__(self):
        self.rows = {}

    def get(self, cls, key):
        return self.rows.get(key)

    def merge(self, obj):
        self.rows[obj.key] = obj

    def commit(self):
        pass


class EnglishAlignmentApiTests(unittest.TestCase):
    def setUp(self):
        self.db = MemoryDB()
        self.translator = Mock()
        self.translator.name = "nllb"
        self.translator.translate_detailed.side_effect = lambda text, lang, *, target_lang="ru": result(
            text, "Cat." if target_lang == "en" else "Кот.", target_lang, lang)
        self.translator.translate.return_value = "Кот."
        self.provider = Mock()
        self.provider.encode.side_effect = lambda texts: [(1, 0, 0) for _ in texts]
        for p in (patch.multiple(settings, translation_provider="madlad", translation_fallback="nllb",
                                 translation_alignment_enabled=True, translation_alignment_max_chars=1000),
                  patch.multiple(service, _provider=None, _aligner=None),
                  patch.object(route, "get_translator", return_value=self.translator),
                  patch.object(route, "get_explainer", return_value=None),
                  patch.object(route.nlp, "analyze", return_value=[]),
                  patch.object(route.grammar, "describe", return_value=[]),
                  patch.object(route, "word_levels", return_value={})):
            p.start()
            self.addCleanup(p.stop)
        p = patch.object(service, "LabseEmbeddingProvider", return_value=self.provider)
        self.factory = p.start()
        self.addCleanup(p.stop)

    def request(self, target="en", source="ja", text="猫。", explain=False):
        return route.translate(TranslateIn(lang=source, text=text, target_lang=target, explain=explain),
                               self.db, Mock())

    def test_supported_pairs_and_limits(self):
        self.assertTrue(service.alignment_requested("ja", "猫。", "en"))
        self.assertTrue(service.alignment_requested("ja", "猫。"))  # legacy
        for source, target in (("ko", "en"), ("ko", "ru"), ("en", "ru"), ("ja", "ja")):
            with self.subTest(source=source, target=target):
                self.assertFalse(service.alignment_requested(source, "text", target))
        with patch.object(settings, "translation_alignment_max_chars", 1):
            self.assertFalse(service.alignment_requested("ja", "猫。", "en"))
        with patch.object(settings, "translation_alignment_enabled", False):
            self.assertFalse(service.alignment_requested("ja", "猫。", "en"))
        with patch.object(settings, "translation_fallback", "claude"):
            self.assertFalse(service.alignment_requested("ja", "猫。", "en"))

    def test_enabled_and_legacy_share_single_encoder_and_aligner(self):
        en = self.request(explain=True)
        self.assertEqual(en["translation"], "Cat.")
        self.assertEqual(en["alignment"]["target_lang"], "en")
        self.assertEqual(en["alignment"]["offset_encoding"], "unicode_codepoint")
        self.assertEqual(en["alignment"]["units"][0]["alignment_type"], "1:1")
        route.get_explainer.assert_not_called()
        aligner = service._aligner
        ru = self.request(target="ru")
        self.assertEqual(ru["translation"], "Кот.")
        self.assertEqual(ru["alignment"]["target_lang"], "ru")
        self.assertIs(service._aligner, aligner)
        self.factory.assert_called_once()
        self.translator.translate_detailed.assert_any_call("猫。", "ja", target_lang="en")
        self.translator.translate_detailed.assert_any_call("猫。", "ja")
        self.assertEqual(self.request(), en)
        self.assertEqual(self.translator.translate_detailed.call_count, 2)
        old_ru_key = translation_cache_key("猫。", "ja", False, "ru") + ":ja-nlp-v2:grammar-v1:alignment-v1:" + settings.translation_alignment_model
        self.assertIn(hashlib.sha256(old_ru_key.encode()).hexdigest(), self.db.rows)

    def test_disabled_then_enabled_does_not_reuse_translation_only_cache(self):
        with patch.object(settings, "translation_alignment_enabled", False):
            old = self.request()
            self.assertIsNone(old["alignment"])
            self.factory.assert_not_called()
        new = self.request()
        self.assertIsNotNone(new["alignment"])
        self.assertEqual(len(self.db.rows), 2)
        self.assertEqual(self.request(), new)
        self.assertEqual(self.translator.translate_detailed.call_count, 2)
        new_key = translation_cache_key("猫。", "ja", False, "en") + ":ja-nlp-v2:grammar-v1:alignment-en-v1:" + settings.translation_alignment_model
        self.assertIn(hashlib.sha256(new_key.encode()).hexdigest(), self.db.rows)

    def test_embedding_failure_preserves_translation_and_can_retry(self):
        self.provider.encode.side_effect = RuntimeError("model unavailable")
        value = self.request()
        self.assertEqual(value["translation"], "Cat.")
        self.assertIsNone(value["alignment"])
        self.assertEqual(self.db.rows, {})
        self.assertFalse(service._lock.locked())
        self.provider.encode.side_effect = lambda texts: [(1, 0, 0) for _ in texts]
        self.assertIsNotNone(self.request()["alignment"])
        self.assertEqual(len(self.db.rows), 1)

    def test_busy_slot_preserves_translation(self):
        with service._lock:
            val = self.request()
            self.assertEqual(val["translation"], "Cat.")
            self.assertIsNone(val["alignment"])
            self.factory.assert_not_called()
        self.assertEqual(self.db.rows, {})

    def test_korean_english_remains_translation_only(self):
        val = self.request(source="ko", text="고양이.")
        self.assertEqual(val["translation"], "Cat.")
        self.assertIsNone(val["alignment"])
        self.factory.assert_not_called()
        self.assertIsNone(service.try_alignment(result("고양이.", "Cat.", source_lang="ko")))
        self.factory.assert_not_called()

    def test_target_budget_prevents_encoder_load(self):
        with patch.object(settings, "translation_alignment_max_chars", 1):
            self.assertIsNone(service.try_alignment(result("猫", "Long translation.")))
        self.factory.assert_not_called()
