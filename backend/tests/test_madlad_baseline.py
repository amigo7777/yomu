import hashlib
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

from fastapi import HTTPException

from app.config import Settings, settings
from app.providers import get_translator, validate_translation_configuration, _get_translator
from app.providers.cache_key import translation_cache_key
from app.providers.languages import LOCAL_PROVIDERS, SUPPORTED_TRANSLATION_PAIRS
from app.providers.madlad import MadladTranslator, DegenerateOutput
from app.providers.result import SourceSpan, assemble
from app.routers import translate
from app.schemas import TranslateIn
from scripts.evaluate_madlad import evaluate, main
from scripts.literary_corpus import load_corpus


class LocalOnlyTests(unittest.TestCase):
    def test_explicit_and_legacy_configuration(self):
        self.assertEqual(LOCAL_PROVIDERS, {"madlad"})
        with self.assertLogs("app.config", level="WARNING"):
            old = Settings(_env_file=None, translation_provider=" MADLAD ", translation_fallback=" NLLB ")
        self.assertEqual(old.translation_provider, "madlad")
        self.assertEqual(old.translation_fallback, "")
        for primary, fallback in (("nllb", ""), ("claude", ""), ("unknown", ""), ("madlad", "nllb"), ("madlad", "claude")):
            with self.subTest(primary=primary, fallback=fallback), patch.multiple(settings, translation_provider=primary, translation_fallback=fallback):
                with self.assertRaises(RuntimeError):
                    validate_translation_configuration()
                with self.assertRaises(RuntimeError):
                    get_translator()
        with patch.multiple(settings, translation_provider="madlad", translation_fallback=""):
            try:
                self.assertIsInstance(get_translator(), MadladTranslator)
                self.assertIsNone(get_translator()._model)
            finally:
                _get_translator.cache_clear()
        self.assertIsNone(importlib.util.find_spec("app.providers.nllb"))
        self.assertIsNone(importlib.util.find_spec("app.providers.claude"))

    def test_new_cache_namespace_does_not_read_old_translations(self):
        def digest(k):
            return hashlib.sha256(k.encode()).hexdigest()
        text = "猫。"
        old = json.dumps(["translation-v2", "ja", "ru", False, "madlad", "nllb", settings.madlad_model,
                          settings.madlad_quant, "facebook/nllb-200-distilled-600M", settings.translation_context_enabled,
                          settings.translation_context_max_sentences, settings.translation_context_max_tokens,
                          settings.anthropic_model, text], ensure_ascii=False, separators=(",", ":"))
        suffix = ":ja-nlp-v2:grammar-v1"
        db = Mock()
        db.get.side_effect = lambda cls, key: Mock(value={"translation": "старый", "source": "nllb"}) if key == digest(old + suffix) else None
        translator = Mock()
        translator.translate_detailed.return_value = assemble(text, "ja", "ru", "madlad", "test",
                                                              [(SourceSpan(text, 0, len(text)), "Кошка.")])
        with patch.multiple(settings, translation_provider="madlad", translation_fallback=""), \
                patch.multiple(translate, get_translator=Mock(return_value=translator), word_levels=Mock(return_value={}),
                               alignment_requested=Mock(return_value=False)):
            result = translate.translate(TranslateIn(lang="ja", text=text, explain=True), db, Mock())
            self.assertEqual((result["translation"], result["source"], result["explained"]), ("Кошка.", "madlad", False))
            self.assertEqual(db.get.call_args.args[1], digest(translation_cache_key(text, "ja", False) + suffix))
        db.merge.assert_called_once()
        self.assertNotEqual(db.merge.call_args.args[0].key, digest(old + suffix))

    def test_no_nonlocal_response_or_failed_retry_is_cached(self):
        db = Mock(); db.get.return_value = None
        translator = Mock()
        text = "猫。"
        with patch.multiple(settings, translation_provider="madlad", translation_fallback=""), \
                patch.multiple(translate, get_translator=Mock(return_value=translator), word_levels=Mock(return_value={}),
                               alignment_requested=Mock(return_value=False)):
            for provider in ("nllb", "claude"):
                translator.translate_detailed.return_value = assemble(text, "ja", "ru", provider, "test",
                    [(SourceSpan(text, 0, len(text)), "Кот.")])
                with self.assertRaises(HTTPException) as exc:
                    translate.translate(TranslateIn(lang="ja", text=text), db, Mock())
                self.assertEqual(exc.exception.status_code, 502)
            translator.translate_detailed.side_effect = DegenerateOutput("retry failed")
            with self.assertRaises(HTTPException) as exc:
                translate.translate(TranslateIn(lang="ja", text=text), db, Mock())
            self.assertEqual(exc.exception.status_code, 503)
        db.merge.assert_not_called()
        db.commit.assert_not_called()

    def test_all_pairs_route_local_even_for_legacy_explain(self):
        translator = Mock()
        translator.translate_detailed.side_effect = lambda text, lang, *, target_lang: assemble(
            text, lang, target_lang, "madlad", "test", [(SourceSpan(text, 0, len(text)), "output")])
        with patch.multiple(settings, translation_provider="madlad", translation_fallback=""), \
                patch.multiple(translate, get_translator=Mock(return_value=translator), word_levels=Mock(return_value={}),
                               alignment_requested=Mock(return_value=False)), patch.object(translate.nlp, "analyze", return_value=[]):
            for lang, target in SUPPORTED_TRANSLATION_PAIRS:
                with self.subTest(lang=lang, target=target):
                    db = Mock(); db.get.return_value = None
                    val = translate.translate(TranslateIn(lang=lang, text="test", target_lang=target, explain=True), db, Mock())
                    self.assertEqual((val["source_lang"], val["target_lang"], val["source"], val["explained"]),
                                     (lang, target, "madlad", False))
                    translator.translate_detailed.assert_called_with("test", lang, target_lang=target)


class BaselineTests(unittest.TestCase):
    def setUp(self):
        self.corpus = load_corpus()
        self.cases = self.corpus.select(split="test", source_lang="ja", target_lang="ru")
        self.engine = Mock(name="engine")
        self.engine.name = "madlad"
        self.engine.prepare.return_value = {"device": "cpu", "dtype": "float32", "model_revision": "test", "quantization": "none"}
        self.engine.translate_detailed.side_effect = lambda text, lang, *, target_lang: assemble(
            text, lang, target_lang, "madlad", "fixture", [(SourceSpan(text, 0, len(text)), "Тест.")])
        self.rows = []
        self.conf = {"model": "fixture", "context_enabled": True}

    def run_baseline(self):
        return evaluate(self.corpus, self.cases, self.engine, configuration=self.conf, emit=self.rows.append)

    def test_success_and_exact_paragraph_calls(self):
        summary = self.run_baseline()
        self.assertEqual((summary["succeeded"], summary["failed"], summary["not_run"]), (5, 0, 0))
        self.assertEqual([r["type"] for r in self.rows], ["run", "model", *(["case"]*5), "summary"])
        self.assertEqual(self.rows[0]["corpus_sha256"], self.corpus.sha256)
        self.engine.prepare.assert_called_once_with()
        expected = [(p, c.source_lang, c.target_lang) for c in self.cases for p in c.source_paragraphs]
        self.assertEqual([(call.args[0], call.args[1], call.kwargs["target_lang"]) for call in self.engine.translate_detailed.call_args_list], expected)
        for row, case in zip(self.rows[2:-1], self.cases):
            self.assertEqual(row["case_id"], case.case_id)
            self.assertEqual(row["reference"], case.reference)
            self.assertEqual(row["translation"], "\n\n".join(["Тест."]*len(case.source_paragraphs)))
            self.assertEqual(len(row["paragraph_results"]), len(case.source_paragraphs))

    def test_error_retained_no_partial_translation_and_next_case_runs(self):
        original = self.engine.translate_detailed.side_effect
        fail_paragraph = self.cases[1].source_paragraphs[1]
        def fail(text, lang, *, target_lang):
            if text == fail_paragraph:
                raise DegenerateOutput("retry failed")
            return original(text, lang, target_lang=target_lang)
        self.engine.translate_detailed.side_effect = fail
        summary = self.run_baseline()
        self.assertEqual((summary["succeeded"], summary["failed"]), (4, 1))
        row = self.rows[3]
        self.assertEqual((row["status"], row["translation"], row["completed_paragraphs"]), ("error", None, 1))
        self.assertEqual(row["paragraph_results"], [])
        self.assertEqual(self.rows[4]["status"], "ok")

    def test_invalid_provider_result_and_load_failure(self):
        self.engine.translate_detailed.side_effect = lambda text, lang, *, target_lang: assemble(text, lang, target_lang, "nllb", "fixture", [(SourceSpan(text, 0, len(text)), "Тест.")])
        result = self.run_baseline()
        self.assertEqual((result["succeeded"], result["failed"]), (0, 5))
        self.rows.clear(); self.engine.translate_detailed.reset_mock()
        self.engine.prepare.side_effect = RuntimeError("no local weights")
        result = self.run_baseline()
        self.assertEqual((result["status"], result["not_run"]), ("load_failed", 5))
        self.engine.translate_detailed.assert_not_called()

    def test_cli_writes_new_file_only_and_local_cache_default(self):
        with tempfile.TemporaryDirectory() as tmp:
            output = Path(tmp)/"baseline.jsonl"
            args = ["--source-lang", "ja", "--target-lang", "ru", "--output", str(output)]
            with patch.object(settings, "madlad_model", "fixture"), patch("app.providers.madlad.MadladTranslator", return_value=self.engine) as factory:
                self.assertEqual(main(args), 0)
                factory.assert_called_once_with(local_files_only=True)
                rows = [json.loads(line) for line in output.read_text(encoding="utf-8").splitlines()]
                self.assertEqual(rows[0]["configuration"]["split"], "dev")
                self.assertEqual(rows[-1]["succeeded"], 3)
                existing = output.read_bytes()
                self.engine.prepare.reset_mock()
                with self.assertRaises(SystemExit) as exc:
                    main(args)
                self.assertEqual(exc.exception.code, 2)
                self.assertEqual(output.read_bytes(), existing)
                self.engine.prepare.assert_not_called()


if __name__ == "__main__":
    unittest.main()
