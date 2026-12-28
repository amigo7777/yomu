import copy
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

from app.config import settings
from app.nlp.context import ContextBudgetError
from app.providers.result import SourceSpan, WindowGeneration, assemble
from scripts import evaluate_madlad, evaluate_translation_quality as quality
from scripts.literary_corpus import load_corpus
from tests.test_translation_quality import perfect_or_dummy_rows


class WindowRunTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.directory = Path(self.tmp.name)
        self.corpus = load_corpus()
        self.cases = self.corpus.select(split="dev", source_lang="ja", target_lang="ru")
        self.multi = next(c for c in self.cases if len(c.source_paragraphs) == 2)
        self.engine = Mock()
        self.engine.name = "madlad"
        self.engine.prepare.return_value = {"device": "cpu", "dtype": "float32", "quantization": "none",
                                            "model_revision": "fixture"}
        self.engine.translate_detailed.side_effect = self.independent
        self.engine.translate_paragraph_window.side_effect = self.joint
        self.encoder = Mock()
        self.encoder.encode.side_effect = self.encode
        self.quality_check = {"status": "no_flags", "flags": [], "checks": {"semantic": {"status": "completed"}}}
        self.output = self.directory / "run.jsonl"

    def independent(self, text, lang, *, target_lang):
        self.engine.release.assert_not_called()
        return assemble(text, lang, target_lang, "madlad", "fixture",
                        [(SourceSpan(text, 0, len(text)), "Отдельный перевод.")])

    def joint(self, source, lang, *, target_lang):
        self.engine.release.assert_not_called()
        self.assertEqual(source, self.multi.source_paragraphs)
        return WindowGeneration("\n\n".join(source), "Брат ушёл. Мисаки ждала.", lang, target_lang,
                                "madlad", "fixture", 30)

    def encode(self, texts):
        self.engine.release.assert_called_once_with()
        mapping = {self.multi.source_paragraphs[0]: [1, 0], self.multi.source_paragraphs[1]: [0, 1],
                   "Брат ушёл.": [1, 0], "Мисаки ждала.": [0, 1]}
        return [mapping[t] for t in texts]

    def cli(self, *args):
        with patch.multiple(settings, madlad_model="fixture", translation_context_enabled=True,
                            translation_context_max_tokens=400), \
                patch("app.providers.madlad.MadladTranslator", return_value=self.engine), \
                patch("app.nlp.alignment.labse.LabseEmbeddingProvider", return_value=self.encoder) as factory, \
                patch("app.providers.paragraph_window.TranslationQualityChecker.check",
                      return_value=self.quality_check):
            code = evaluate_madlad.main(["--source-lang", "ja", "--target-lang", "ru", "--paragraph-context",
                                         "--output", str(self.output), *args])
            self.assertTrue(factory.call_args.kwargs["local_files_only"])
            return code

    def rows(self):
        return [json.loads(line) for line in self.output.read_text(encoding="utf-8").splitlines()]

    def write(self, name, rows):
        path = self.directory / name
        path.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in rows), encoding="utf-8")
        return path

    def test_end_to_end_and_same_selection_metrics(self):
        self.assertEqual(self.cli(), 0)
        run = quality.read_run(self.output, self.corpus)
        self.assertEqual(run.header["mode"], "paragraph_window_v1")
        self.assertEqual(run.summary["paragraph_windows"]["statuses"], {"accepted": 1, "independent": 2})
        self.assertEqual(run.rows[self.multi.case_id]["translation_paragraphs"], ["Брат ушёл.", "Мисаки ждала."])
        self.assertEqual(self.engine.translate_detailed.call_count, 4)
        self.engine.translate_paragraph_window.assert_called_once()
        baseline = quality.read_run(self.write("base.jsonl", perfect_or_dummy_rows(self.corpus)), self.corpus)
        quality.comparable(run, baseline)
        if quality.installed_version("sacrebleu"):
            lexical = quality.LexicalMetrics()
            candidate_report = quality.score_run(run, lexical, None)
            baseline_report = quality.score_run(baseline, lexical, None)
            self.assertEqual(candidate_report["multi_paragraph_by_pair"]["ja->ru"]["paragraphs"], 2)
            self.assertIn("chrf", quality.comparison(candidate_report, baseline_report,
                                                     "multi_paragraph_by_pair")["ja->ru"]["delta"])

    def test_window_provenance_tampering(self):
        self.assertEqual(self.cli(), 0)
        original = self.rows()
        index = next(i for i, row in enumerate(original) if row.get("case_id") == self.multi.case_id)
        for alter in [
            lambda w: w.update(paragraph_indices=[0, 0]),
            lambda w: w["partition"]["parts"][0].update(end=2),
            lambda w: w["partition"]["parts"][0].update(similarity=0.1),
            lambda w: w.update(input_tokens=401),
            lambda w: w["checks"][0].update(status="review"),
        ]:
            rows = copy.deepcopy(original)
            alter(rows[index]["paragraph_windows"][0])
            with self.assertRaises(quality.EvaluationError):
                quality.read_run(self.write("bad.jsonl", rows), self.corpus)

    def test_budget_fallback_and_no_encoder(self):
        self.engine.translate_paragraph_window.side_effect = ContextBudgetError("long window")
        self.assertEqual(self.cli(), 0)
        run = quality.read_run(self.output, self.corpus)
        self.assertEqual(run.summary["paragraph_windows"]["fallback_reasons"], {"source_budget": 1})
        self.assertEqual(run.rows[self.multi.case_id]["translation_paragraphs"], ["Отдельный перевод."] * 2)
        self.encoder.encode.assert_not_called()
        rows = self.rows()
        case = next(r for r in rows if r.get("case_id") == self.multi.case_id)
        case["paragraph_windows"][0]["independent_translations"][0] = "Подменённый перевод."
        with self.assertRaises(quality.EvaluationError):
            quality.read_run(self.write("bad-fallback.jsonl", rows), self.corpus)

    def test_release_failure_does_not_load_encoder(self):
        self.engine.release.side_effect = RuntimeError("release failed")
        self.assertEqual(self.cli(), 1)
        run = quality.read_run(self.output, self.corpus)
        self.assertEqual(run.summary["failed"], 3)
        self.encoder.encode.assert_not_called()

    def test_invalid_cli_rejects_context_off_and_other_languages(self):
        with patch("app.providers.madlad.MadladTranslator") as factory:
            for args in (["--context", "off", "--source-lang", "ja"], ["--source-lang", "ko"]):
                with self.subTest(args=args), self.assertRaises(SystemExit) as exc:
                    evaluate_madlad.main(["--paragraph-context", "--output", str(self.output), *args])
                self.assertEqual(exc.exception.code, 2)
            factory.assert_not_called()

    def test_explicit_comparison_conditions(self):
        self.assertEqual(self.cli(), 0)
        candidate = quality.read_run(self.output, self.corpus)
        # Reuse the valid input but alter recorded baseline environment.
        rows = self.rows()
        rows[1]["device"] = "cuda"
        other = quality.read_run(self.write("changed.jsonl", rows), self.corpus)
        conditions = quality.comparison_conditions(candidate, other)
        self.assertEqual(conditions["status"], "different")
        self.assertIn("model.device", conditions["differences"])
