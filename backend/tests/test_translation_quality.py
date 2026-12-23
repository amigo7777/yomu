import copy
import importlib.util
import json
import os
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from scripts import evaluate_translation_quality as quality
from scripts.evaluate_madlad import evaluate
from scripts.literary_corpus import load_corpus


HAS_SACREBLEU = importlib.util.find_spec("sacrebleu") is not None


def perfect_or_dummy_rows(corpus, *, split="dev", source_lang="ja", target_lang="ru",
                          failed=False, load_failed=False, perfect=True):
    """Structure-realistic report, not a real translation or quality result."""
    cases = corpus.select(split=split, source_lang=source_lang, target_lang=target_lang)
    lookup = {(case.source_lang, case.target_lang, source): ref
              for case in cases for source, ref in zip(case.source_paragraphs, case.reference_paragraphs)}
    engine = Mock()
    engine.name = "madlad"
    engine.prepare.return_value = {"device": "cpu", "dtype": "float32", "model_revision": "fixture",
                                   "quantization": "none"}
    if load_failed:
        engine.prepare.side_effect = RuntimeError("missing model")
    failing_source = cases[0].source_paragraphs[0]

    def translate(source, lang, *, target_lang):
        if failed and source == failing_source:
            raise RuntimeError("generation failed")
        return SimpleNamespace(provider="madlad", model="fixture", source_lang=lang, target_lang=target_lang,
                               source_text=source, translation=lookup[lang, target_lang, source] if perfect else "XXXX",
                               groups=[])

    engine.translate_detailed.side_effect = translate
    rows = []
    evaluate(corpus, cases, engine, configuration={"model": "fixture", "split": split,
             "source_lang": source_lang, "target_lang": target_lang}, emit=rows.append)
    return rows


class RunFixture(unittest.TestCase):
    def setUp(self):
        self.corpus = load_corpus()
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.directory = Path(self.tmp.name)

    def write(self, rows, name="run.jsonl"):
        path = self.directory / name
        path.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in rows) + "\n", encoding="utf-8")
        return path

    def load(self, **kw):
        return quality.read_run(self.write(perfect_or_dummy_rows(self.corpus, **kw)), self.corpus)

    def cli(self, input_path, output_path, *extra):
        return quality.main(["--input", str(input_path), "--output", str(output_path), *extra])


class ValidationTests(RunFixture):
    def test_existing_stage_8_2_schema(self):
        run = self.load()
        self.assertEqual(len(run.cases), 3)
        self.assertEqual(run.summary["status"], "ok")
        self.assertEqual(len(run.sha256), 64)

    def test_all_nine_pairs_and_load_failure(self):
        run = self.load(source_lang=None, target_lang=None)
        self.assertEqual(len(run.cases), 27)
        self.assertEqual(len({quality.pair(c) for c in run.cases}), 9)
        failure = self.load(load_failed=True)
        self.assertEqual(failure.summary["status"], "load_failed")
        self.assertEqual(failure.rows, {})
        self.assertEqual(len(failure.cases), 3)

    def test_reject_tampered_fingerprint_selection_and_rows(self):
        good = perfect_or_dummy_rows(self.corpus)
        changes = [
            lambda r: r[0].update(corpus_sha256="wrong"),
            lambda r: r[0].update(case_ids=r[0]["case_ids"][:-1]),
            lambda r: r[0]["configuration"].update(split="test"),
            lambda r: r[2].update(reference="fake"),
            lambda r: r[2].update(source="fake"),
            lambda r: r[2].update(provider="nllb"),
            lambda r: r[2].update(translation_paragraphs=[]),
            lambda r: r[2].update(translation="not the paragraph"),
            lambda r: r[2]["paragraph_results"][0].update(index=1),
            lambda r: r[2].update(elapsed_seconds=float("nan")),
            lambda r: r[-1].update(succeeded=2),
            lambda r: r[-1].update(by_pair={}),
            lambda r: r.pop(),
            lambda r: r.pop(2),
            lambda r: r.insert(3, r[2]),
            lambda r: r.__setitem__(3, r[2]),
        ]
        for change in changes:
            with self.subTest(change=change):
                rows = copy.deepcopy(good)
                change(rows)
                with self.assertRaises(quality.EvaluationError):
                    quality.read_run(self.write(rows), self.corpus)

    def test_bad_json_duplicate_key(self):
        path = self.directory / "duplicate.jsonl"
        path.write_text('{"type":"run","type":"summary"}\n', encoding="utf-8")
        with self.assertRaisesRegex(quality.EvaluationError, "Duplicate"):
            quality.read_run(path, self.corpus)

    def test_reject_noncomparable_baseline(self):
        original = self.load()
        different = self.load(split="test")
        with self.assertRaisesRegex(quality.EvaluationError, "Incompatible"):
            quality.comparable(original, different)
        different = self.load(source_lang="ko")
        with self.assertRaisesRegex(quality.EvaluationError, "Incompatible"):
            quality.comparable(original, different)

    def test_invalid_cli_before_metrics_or_model(self):
        input_path = self.write(perfect_or_dummy_rows(self.corpus)[:-1])
        output = self.directory / "score.json"
        with patch.object(quality, "LexicalMetrics") as lexical, patch.object(quality, "CometMetric") as comet:
            with self.assertRaises(SystemExit) as exc:
                self.cli(input_path, output, "--comet")
            self.assertEqual(exc.exception.code, 2)
            lexical.assert_not_called()
            comet.assert_not_called()
            self.assertFalse(output.exists())


@unittest.skipUnless(HAS_SACREBLEU, "Install optional requirements-evaluation.txt for real lexical metric tests")
class MetricTests(RunFixture):
    def test_real_bleu_chrf_per_pair_and_tokenizer(self):
        result = quality.score_run(self.load(source_lang=None, target_lang=None), quality.LexicalMetrics(), None)
        self.assertEqual(len(result["by_pair"]), 9)
        for name, info in result["by_pair"].items():
            with self.subTest(pair=name):
                self.assertEqual(info["status"], "complete")
                self.assertAlmostEqual(info["metrics"]["bleu"], 100)
                self.assertAlmostEqual(info["metrics"]["chrf"], 100)
                self.assertEqual(info["metrics"]["bleu_tokenizer"], quality.BLEU_TOKENIZERS[name.split("->")[1]])
                self.assertIn("version:2.5.1", info["metrics"]["bleu_signature"])
                self.assertEqual(info["scored_paragraphs"], info["paragraphs"])
                self.assertNotIn("comet", info["metrics"])

    def test_failure_null_aggregate_not_filtered_to_easy_cases(self):
        result = quality.score_run(self.load(failed=True), quality.LexicalMetrics(), None)
        pair = result["by_pair"]["ja->ru"]
        self.assertEqual((pair["status"], pair["succeeded"], pair["failed"]), ("incomplete", 2, 1))
        self.assertIsNone(pair["metrics"])
        self.assertIsNone(result["case_scores"][0]["metrics"])
        self.assertIsNotNone(result["case_scores"][1]["metrics"])
        failed_load = quality.score_run(self.load(load_failed=True), quality.LexicalMetrics(), None)
        self.assertEqual(failed_load["by_pair"]["ja->ru"]["not_run"], 3)
        self.assertIsNone(failed_load["by_pair"]["ja->ru"]["metrics"])

    def test_comet_triples_and_paragraph_weighted_aggregation(self):
        run = self.load()
        expected = [t for c in run.cases for t in quality.segments(c, run.rows[c.case_id])]
        scores = [0.2 + i * 0.1 for i in range(len(expected))]
        comet = Mock()
        comet.score.return_value = scores
        result = quality.score_run(run, quality.LexicalMetrics(), comet)
        comet.score.assert_called_once_with(expected)
        self.assertAlmostEqual(result["by_pair"]["ja->ru"]["metrics"]["comet"], sum(scores)/len(scores))
        self.assertEqual([v for c in result["case_scores"] for v in c["comet_paragraph_scores"]], scores)
        comet.score.return_value = [float("nan")] * len(expected)
        result = quality.score_run(run, quality.LexicalMetrics(), comet)
        self.assertIsNotNone(result["comet_error"])
        self.assertNotIn("comet", result["by_pair"]["ja->ru"]["metrics"])

    def test_cli_saved_report_comparison_and_no_overwrite(self):
        source = self.write(perfect_or_dummy_rows(self.corpus))
        baseline = self.write(perfect_or_dummy_rows(self.corpus, perfect=False), "baseline.jsonl")
        out = self.directory / "score.json"
        with patch.object(quality, "CometMetric") as comet:
            self.assertEqual(self.cli(source, out, "--baseline", str(baseline)), 0)
            comet.assert_not_called()
        report = json.loads(out.read_text(encoding="utf-8"))
        self.assertEqual(report["status"], "ok")
        self.assertEqual(report["metric_policy"]["comet"]["status"], "not_requested")
        delta = report["comparison"]["ja->ru"]["delta"]
        self.assertGreater(delta["bleu"], 90)
        self.assertGreater(delta["chrf"], 90)
        before = out.read_bytes()
        with self.assertRaises(SystemExit):
            self.cli(source, out)
        self.assertEqual(out.read_bytes(), before)

    def test_cli_partial_and_comet_load_failed_exit_nonzero(self):
        source = self.write(perfect_or_dummy_rows(self.corpus, failed=True))
        out = self.directory / "score.json"
        self.assertEqual(self.cli(source, out), 1)
        self.assertIsNone(json.loads(out.read_text(encoding="utf-8"))["candidate"]["by_pair"]["ja->ru"]["metrics"])
        source = self.write(perfect_or_dummy_rows(self.corpus))
        out = self.directory / "comet-error.json"
        with patch.object(quality, "CometMetric", side_effect=RuntimeError("no local model")):
            self.assertEqual(self.cli(source, out, "--comet"), 1)
        report = json.loads(out.read_text(encoding="utf-8"))
        self.assertEqual(report["status"], "incomplete")
        self.assertEqual(report["metric_policy"]["comet"]["status"], "load_failed")
        self.assertAlmostEqual(report["candidate"]["by_pair"]["ja->ru"]["metrics"]["bleu"], 100)

    def test_no_delta_for_incomplete_pair(self):
        lex = quality.LexicalMetrics()
        a = quality.score_run(self.load(), lex, None)
        b = quality.score_run(self.load(failed=True), lex, None)
        self.assertIsNone(quality.comparison(a, b)["ja->ru"]["delta"])


class CometAdapterTests(unittest.TestCase):
    def test_fixed_checkpoint_and_offline_token_guard(self):
        import sys
        model = Mock()
        model.encoder.max_positions = 8
        model.encoder.tokenizer.return_value = {"input_ids": [1, 2, 3]}
        model.predict.return_value = SimpleNamespace(scores=[0.8])
        snapshot = Mock(return_value="/cache/official")
        loader = Mock(return_value=model)
        fake_hf = SimpleNamespace(snapshot_download=snapshot)
        fake_comet = SimpleNamespace(load_from_checkpoint=loader)
        fake_torch = SimpleNamespace(cuda=SimpleNamespace(is_available=lambda: False))
        with patch.dict(sys.modules, {"huggingface_hub": fake_hf, "comet": fake_comet, "torch": fake_torch}), \
                patch.dict(os.environ, {}, clear=False):
            metric = quality.CometMetric(allow_download=False, batch_size=4, device="cpu")
            self.assertEqual(os.environ["HF_HUB_OFFLINE"], "1")
            self.assertEqual(os.environ["TRANSFORMERS_OFFLINE"], "1")
            snapshot.assert_called_once_with(repo_id=quality.COMET_MODEL, revision=quality.COMET_REVISION,
                                             allow_patterns=["checkpoints/model.ckpt", "hparams.yaml"], local_files_only=True)
            loader.assert_called_once_with(str(Path("/cache/official/checkpoints/model.ckpt")), local_files_only=True)
            triple = {"src": "猫", "mt": "Кот", "ref": "Кошка"}
            self.assertEqual(metric.score([triple]), [0.8])
            model.predict.assert_called_once_with([triple], batch_size=4, gpus=0, accelerator="cpu",
                                                  num_workers=0, progress_bar=False)
            model.predict.reset_mock()
            model.encoder.tokenizer.return_value = {"input_ids": list(range(7))}
            with self.assertRaisesRegex(quality.EvaluationError, "token budget"):
                metric.score([triple])
            model.predict.assert_not_called()


if __name__ == "__main__":
    unittest.main()
