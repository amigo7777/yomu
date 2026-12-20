"""Language-pair contract tests without downloading or running translation models."""
from contextlib import nullcontext
import hashlib
import sys
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient
from pydantic import ValidationError

from app.config import settings
from app.providers import FallbackTranslator
from app.providers.cache_key import translation_cache_key
from app.providers.madlad import MadladTranslator
from app.providers.nllb import NllbTranslator
from app.providers.result import SourceSpan, assemble
from app.routers import translate as route
from app.schemas import TranslateIn


class FakeTensor:
    shape = (1, 10)

    def to(self, device):
        return self


class FakeBatch(dict):
    @property
    def input_ids(self):
        return self["input_ids"]

    def to(self, device):
        return self


class FakeOOM(Exception):
    pass


class FakeTokenizer:
    """Capture real provider preprocessing and target IDs, not language quality."""

    src_lang = None
    ids = {"rus_Cyrl": 100, "eng_Latn": 200, "jpn_Jpan": 300, "kor_Hang": 400}

    def __init__(self):
        self.calls = []
        self.target_codes = []

    def __call__(self, text, **kwargs):
        self.calls.append((text, self.src_lang, kwargs))
        if kwargs.get("return_tensors"):
            return FakeBatch(input_ids=FakeTensor())
        return SimpleNamespace(input_ids=list(text))

    def convert_tokens_to_ids(self, code):
        self.target_codes.append(code)
        return self.ids[code]

    def decode(self, *args, **kwargs):
        return "A cat is sleeping."

    def batch_decode(self, *args, **kwargs):
        return ["A cat is sleeping."]


class ProviderLanguageTests(unittest.TestCase):
    def setUp(self):
        self.torch = SimpleNamespace(no_grad=nullcontext, cuda=SimpleNamespace(
            OutOfMemoryError=FakeOOM, empty_cache=Mock()))
        for p in (patch.dict(sys.modules, {"torch": self.torch}),
                  patch.multiple(settings, translation_context_enabled=True,
                                 translation_context_max_sentences=4,
                                 translation_context_max_tokens=400)):
            p.start()
            self.addCleanup(p.stop)

    def model(self, cls):
        model = cls()
        model._tok = FakeTokenizer()
        model._model = Mock(device="cpu")
        model._model.generate.return_value = [[1]]
        return model

    def test_madlad_english_prefix_for_budget_generation_and_return_to_russian(self):
        model = self.model(MadladTranslator)
        text = "猫が眠っている。犬が走る。"
        en = model.translate_detailed(text, "ja", target_lang="en")
        self.assertEqual((en.source_lang, en.target_lang), ("ja", "en"))
        self.assertEqual(len(en.groups), 1)
        self.assertTrue(all(call[0].startswith("<2en> ") for call in model._tok.calls))
        self.assertTrue(any(c[2].get("return_tensors") == "pt" for c in model._tok.calls))
        self.assertTrue(any(c[2].get("add_special_tokens") for c in model._tok.calls))
        model._tok.calls.clear()
        ru = model.translate_detailed(text, "ja")
        self.assertEqual(ru.target_lang, "ru")
        self.assertTrue(all(c[0].startswith("<2ru> ") for c in model._tok.calls))

    def test_nllb_explicit_source_and_target_for_each_request(self):
        model = self.model(NllbTranslator)
        for text, src, tgt, expected_source, expected_id in (
            ("猫。犬。", "ja", "en", "jpn_Jpan", 200),
            ("고양이.", "ko", "en", "kor_Hang", 200),
            ("猫。犬。", "ja", "ru", "jpn_Jpan", 100),
            ("고양이.", "ko", "ru", "kor_Hang", 100),
        ):
            with self.subTest(source=src, target=tgt):
                model._tok.calls.clear()
                result = model.translate_detailed(text, src, target_lang=tgt)
                self.assertEqual((result.source_lang, result.target_lang), (src, tgt))
                self.assertTrue(all(c[1] == expected_source for c in model._tok.calls))
                self.assertEqual(model._model.generate.call_args.kwargs["forced_bos_token_id"], expected_id)
                self.assertEqual(model._tok.target_codes[-1], "eng_Latn" if tgt == "en" else "rus_Cyrl")
        model.translate_word("猫", "ja")
        self.assertEqual(model._model.generate.call_args.kwargs["forced_bos_token_id"], 100)

    def test_english_legacy_groups_offsets_without_context(self):
        for cls in (MadladTranslator, NllbTranslator):
            with self.subTest(provider=cls.name), patch.object(settings, "translation_context_enabled", False):
                model = self.model(cls)
                result = model.translate_detailed("猫。 犬。", "ja", target_lang="en")
                self.assertEqual(result.target_lang, "en")
                self.assertEqual(len(result.groups), 2)
                for group in result.groups:
                    self.assertEqual(result.source_text[group.source_start:group.source_end], group.source_text)
                    self.assertEqual(result.translation[group.target_start:group.target_end], group.target_text)

    def test_madlad_korean_target_and_word_default(self):
        model = self.model(MadladTranslator)
        result = model.translate_detailed("고양이. 개.", "ko", target_lang="en")
        self.assertEqual(len(result.groups), 2)
        self.assertTrue(all(c[0].startswith("<2en> ") for c in model._tok.calls))
        model.translate_word("고양이", "ko")
        self.assertTrue(model._tok.calls[-1][0].startswith("<2ru> "))

    def test_english_source_model_codes_and_default_word_target(self):
        for cls in (MadladTranslator, NllbTranslator):
            model = self.model(cls)
            for target, code, target_id in (("ru", "rus_Cyrl", 100), ("ja", "jpn_Jpan", 300)):
                with self.subTest(provider=cls.name, target=target):
                    model._tok.calls.clear()
                    result = model.translate_detailed("Dr. Smith arrived. He left.", "en", target_lang=target)
                    self.assertEqual((result.source_lang, result.target_lang), ("en", target))
                    self.assertEqual([g.source_text for g in result.groups], ["Dr. Smith arrived.", "He left."])
                    if cls is NllbTranslator:
                        self.assertTrue(all(c[1] == "eng_Latn" for c in model._tok.calls))
                        self.assertEqual(model._tok.target_codes[-1], code)
                        self.assertEqual(model._model.generate.call_args.kwargs["forced_bos_token_id"], target_id)
                    else:
                        self.assertTrue(all(c[0].startswith(f"<2{target}> ") for c in model._tok.calls))
            model.translate_word("book", "en")
            if cls is NllbTranslator:
                self.assertEqual(model._tok.target_codes[-1], "rus_Cyrl")
            else:
                self.assertTrue(model._tok.calls[-1][0].startswith("<2ru> "))

    def test_madlad_oom_retry_preserves_english(self):
        model = self.model(MadladTranslator)
        with patch.object(model, "_run", side_effect=[FakeOOM(), "A cat."]) as run:
            self.assertEqual(model._safe_run("猫。", contextual=True, target_lang="en"), "A cat.")
            self.assertEqual([c.args[1] for c in run.call_args_list], [4, 1])
            self.assertTrue(all(c.kwargs == {"contextual": True, "target_lang": "en"} for c in run.call_args_list))

    def test_madlad_degenerate_retry_preserves_english(self):
        model = self.model(MadladTranslator)
        with patch.object(model, "_safe_run", side_effect=["bad", "A cat."]) as run, \
                patch("app.providers.madlad.textcheck.looks_degenerate", side_effect=[True, False]):
            self.assertEqual(model._sentence("猫。", target_lang="en"), "A cat.")
            self.assertEqual(run.call_args_list[1].kwargs["target_lang"], "en")
            self.assertTrue(run.call_args_list[1].kwargs["strict"])

    def test_russian_source_local_model_codes_and_word_target(self):
        for cls in (MadladTranslator, NllbTranslator):
            model = self.model(cls)
            for target, code, target_id in (("en", "eng_Latn", 200), ("ja", "jpn_Jpan", 300), ("ko", "kor_Hang", 400)):
                with self.subTest(provider=cls.name, target=target):
                    model._tok.calls.clear()
                    result = model.translate_detailed("Кошка спит. Собака бежит.", "ru", target_lang=target)
                    self.assertEqual((result.source_lang, result.target_lang), ("ru", target))
                    if cls is NllbTranslator:
                        self.assertTrue(all(c[1] == "rus_Cyrl" for c in model._tok.calls))
                        self.assertEqual(model._tok.target_codes[-1], code)
                        self.assertEqual(model._model.generate.call_args.kwargs["forced_bos_token_id"], target_id)
                    else:
                        self.assertTrue(all(c[0].startswith(f"<2{target}> ") for c in model._tok.calls))
            model.translate_word("кошка", "ru", None)
            if cls is NllbTranslator:
                self.assertEqual(model._tok.target_codes[-1], "eng_Latn")
            else:
                self.assertTrue(model._tok.calls[-1][0].startswith("<2en> "))

    def test_unsupported_pairs_fail_before_loading_model(self):
        for cls in (MadladTranslator, NllbTranslator):
            model = cls()
            with patch.object(model, "_load") as load:
                for source, target in (("en", "en"), ("ko", "ja"), ("ja", "fr"), ("ru", "ru"), ("ja", "ja"), ("ja", "ko"), ("en", "ko")):
                    with self.subTest(provider=cls.name, source=source, target=target):
                        with self.assertRaises(ValueError):
                            model.translate_detailed("text", source, target_lang=target)
                load.assert_not_called()

    def test_fallback_keeps_pair_and_real_provenance(self):
        result = assemble("猫。", "ja", "en", "nllb", "test",
                          [(SourceSpan("猫。", 0, 2), "Cat.")])
        primary, fallback = MadladTranslator(), NllbTranslator()
        with patch.object(primary, "translate_detailed", side_effect=RuntimeError) as first, \
                patch.object(fallback, "translate_detailed", return_value=result) as second:
            self.assertEqual(FallbackTranslator(primary, fallback).translate_detailed(
                "猫。", "ja", target_lang="en"), result)
        first.assert_called_once_with("猫。", "ja", target_lang="en")
        second.assert_called_once_with("猫。", "ja", target_lang="en")

    def test_nonlocal_fallback_refused_before_any_call(self):
        primary = Mock(name="primary")
        primary.name = "madlad"
        fallback = Mock()
        fallback.name = "claude"
        with self.assertRaises(ValueError):
            FallbackTranslator(primary, fallback).translate_detailed("猫。", "ja", target_lang="en")
        primary.translate_detailed.assert_not_called()
        fallback.translate_detailed.assert_not_called()


class CacheDB:
    def __init__(self):
        self.rows = {}

    def get(self, cls, key):
        return self.rows.get(key)

    def merge(self, row):
        self.rows[row.key] = row

    def commit(self):
        pass


class TranslationLanguageApiTests(unittest.TestCase):
    def setUp(self):
        self.db = CacheDB()
        self.translator = Mock(name="translator")
        self.translator.name = "madlad"
        self.translator.translate.return_value = "Кот."
        self.translator.translate_detailed.side_effect = lambda text, lang, *, target_lang: assemble(
            text, lang, target_lang, "nllb", "test", [(SourceSpan(text, 0, len(text)), "Cat.")])
        for obj, attr, result in (
            (route, "get_translator", self.translator),
            (route, "get_explainer", None),
            (route, "alignment_requested", False),
            (route.nlp, "analyze", []),
            (route.grammar, "describe", []),
            (route, "word_levels", {}),
            (route, "try_alignment", None),
        ):
            p = patch.object(obj, attr, return_value=result)
            mock = p.start()
            self.addCleanup(p.stop)
            if attr == "get_explainer":
                self.explainer = mock
            if attr == "alignment_requested":
                self.align_requested = mock
        p = patch.multiple(settings, translation_provider="madlad", translation_fallback="nllb")
        p.start()
        self.addCleanup(p.stop)

    def request(self, **kw):
        return route.translate(TranslateIn(**{"lang": "ja", "text": "猫。", "explain": False, **kw}),
                               self.db, Mock())

    def test_schema_defaults_and_invalid_values(self):
        self.assertEqual(TranslateIn(lang="ja", text="猫。").target_lang, "ru")
        for bad in ("ja", "ko", "fr", "", None, 1, True):
            with self.subTest(target=bad), self.assertRaises(ValidationError):
                TranslateIn(lang="ja", text="猫。", target_lang=bad)

    def test_english_legacy_explain_flag_never_calls_claude_with_alignment_disabled(self):
        value = self.request(target_lang="en", explain=True)
        self.assertEqual(value["translation"], "Cat.")
        self.assertEqual((value["source_lang"], value["target_lang"], value["source"]), ("ja", "en", "nllb"))
        self.assertFalse(value["explained"])
        self.assertIn("grammar_patterns", value)
        self.assertIsNone(value["alignment"])
        self.translator.translate_detailed.assert_called_once_with("猫。", "ja", target_lang="en")
        self.translator.translate.assert_not_called()
        self.explainer.assert_not_called()
        self.align_requested.assert_called_once_with("ja", "猫。", "en")
        route.try_alignment.assert_not_called()

    def test_ru_default_identical_cache_and_english_separate(self):
        ru = self.request()
        en = self.request(target_lang="en")
        self.assertEqual((ru["translation"], en["translation"]), ("Кот.", "Cat."))
        self.assertEqual(self.request(target_lang="ru"), ru)
        self.assertEqual(self.request(target_lang="en", explain=True), en)
        self.translator.translate.assert_called_once_with("猫。", "ja")
        self.assertEqual(self.translator.translate_detailed.call_count, 1)
        self.assertEqual(len(self.db.rows), 2)
        old_key = translation_cache_key("猫。", "ja", False) + ":ja-nlp-v2:grammar-v1"
        self.assertIn(hashlib.sha256(old_key.encode()).hexdigest(), self.db.rows)
        # Old rows need not contain the new language metadata.
        old = self.db.rows[hashlib.sha256(old_key.encode()).hexdigest()]
        self.assertNotIn("target_lang", old.value)

    def test_wrong_result_pair_not_cached(self):
        self.translator.translate_detailed.side_effect = None
        self.translator.translate_detailed.return_value = assemble("猫。", "ja", "ru", "nllb", "test",
            [(SourceSpan("猫。", 0, 2), "Кот.")])
        with self.assertRaises(HTTPException) as exc:
            self.request(target_lang="en")
        self.assertEqual(exc.exception.status_code, 502)
        self.assertEqual(self.db.rows, {})

    def test_english_requires_local_configuration(self):
        for provider, fallback in (("claude", ""), ("madlad", "claude"), ("bad", "nllb")):
            with self.subTest(provider=provider, fallback=fallback), patch.multiple(
                    settings, translation_provider=provider, translation_fallback=fallback):
                with self.assertRaises(HTTPException) as exc:
                    self.request(target_lang="en", explain=True)
                self.assertEqual(exc.exception.status_code, 503)
        self.explainer.assert_not_called()
        route.get_translator.assert_not_called()

    def test_http_request_validation_and_english_response(self):
        app = FastAPI()
        app.include_router(route.router, prefix="/api")
        app.dependency_overrides[route.get_db] = lambda: self.db
        app.dependency_overrides[route.get_current_user] = lambda: Mock()
        with TestClient(app) as client:
            bad = client.post("/api/translate", json={"lang": "ja", "text": "猫。", "target_lang": "fr"})
            self.assertEqual(bad.status_code, 422)
            bad_source = client.post("/api/translate", json={"lang": "ru", "text": "Cat.", "target_lang": "ru"})
            self.assertEqual(bad_source.status_code, 422)
            route.get_translator.assert_not_called()
            value = client.post("/api/translate", json={"lang": "ko", "text": "고양이.", "target_lang": "en"})
            self.assertEqual(value.status_code, 200)
            self.assertEqual(value.json()["target_lang"], "en")
            self.assertEqual(value.json()["source_lang"], "ko")
