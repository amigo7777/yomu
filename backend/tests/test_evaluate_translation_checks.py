import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

from scripts import evaluate_translation_checks as script
from scripts.literary_corpus import load_corpus
from tests.test_translation_quality import perfect_or_dummy_rows


class ReportTests(unittest.TestCase):
    def setUp(self):
        self.corpus = load_corpus()
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.directory = Path(self.tmp.name)

    def write(self, rows):
        path = self.directory / "run.jsonl"
        path.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in rows) + "\n", encoding="utf-8")
        return path

    def test_existing_report_and_no_reference_leak(self):
        rows = perfect_or_dummy_rows(self.corpus, perfect=False)
        original = self.write(rows)
        output = self.directory / "checks.json"
        with patch.object(script.TranslationQualityChecker, "check", return_value={
            "status": "no_flags", "offset_encoding": "unicode_codepoint", "checks": {}, "flags": []
        }) as checker:
            self.assertEqual(script.main(["--input", str(original), "--output", str(output)]), 0)
        report = json.loads(output.read_text(encoding="utf-8"))
        self.assertEqual(report["corpus"]["corpus_sha256"], self.corpus.sha256)
        self.assertFalse(report["policy"]["uses_reference_translation"])
        self.assertEqual(checker.call_count, 4)
        self.assertTrue(all(call.args[1] == "XXXX" and len(call.args) == 4 for call in checker.call_args_list))
        self.assertEqual(report["summary"]["by_pair"]["ja->ru"]["no_flags_paragraphs"], 4)
        self.assertEqual(report["summary"]["by_pair"]["ja->ru"]["evaluated_paragraphs"], 4)
        for case in report["cases"]:
            self.assertEqual(case["translation_status"], "ok")

    def test_all_nine_pairs_rules_only(self):
        original = self.write(perfect_or_dummy_rows(self.corpus, source_lang=None, target_lang=None))
        output = self.directory / "all-pairs.json"
        self.assertEqual(script.main(["--input", str(original), "--output", str(output)]), 0)
        pairs = json.loads(output.read_text(encoding="utf-8"))["summary"]["by_pair"]
        self.assertEqual(len(pairs), 9)
        self.assertEqual(sum(p["translated_cases"] for p in pairs.values()), 27)
        self.assertEqual(sum(p["incomplete_paragraphs"] for p in pairs.values()), 0)

    def test_incomplete_generation_coverage(self):
        for kwargs, field in [({"failed": True}, "failed_cases"), ({"load_failed": True}, "not_run_cases")]:
            with self.subTest(kwargs=kwargs):
                original = self.write(perfect_or_dummy_rows(self.corpus, **kwargs))
                output = self.directory / f"{field}.json"
                self.assertEqual(script.main(["--input", str(original), "--output", str(output)]), 1)
                report = json.loads(output.read_text(encoding="utf-8"))
                pair = report["summary"]["by_pair"]["ja->ru"]
                self.assertEqual(report["summary"]["status"], "incomplete")
                self.assertGreater(pair[field], 0)
                self.assertLess(pair["evaluated_paragraphs"], pair["selected_paragraphs"])

    def test_bad_input_before_provider_and_existing_file_safe(self):
        original = self.write(perfect_or_dummy_rows(self.corpus)[:-1])
        output = self.directory / "checks.json"
        with patch("app.nlp.alignment.labse.LabseEmbeddingProvider") as provider:
            with self.assertRaises(SystemExit) as exc:
                script.main(["--input", str(original), "--output", str(output), "--semantic"])
            self.assertEqual(exc.exception.code, 2)
            provider.assert_not_called()
        self.assertFalse(output.exists())
        output.write_text("untouched", encoding="utf-8")
        with self.assertRaises(SystemExit):
            script.main(["--demo", "--output", str(output)])
        self.assertEqual(output.read_text(encoding="utf-8"), "untouched")

    def test_demo_rules_flags_and_not_exercised(self):
        output = self.directory / "demo.json"
        self.assertEqual(script.main(["--demo", "--output", str(output)]), 0)
        report = json.loads(output.read_text(encoding="utf-8"))
        demo = report["summary"]["demo"]
        self.assertEqual(demo["fixtures"], 8)
        self.assertEqual(demo["expected_signals_checked"], 4)
        self.assertEqual(demo["expected_signals_detected"], 4)
        self.assertEqual(demo["expected_signals_not_exercised"], 2)

    def test_semantic_model_failure_does_not_hide_rules_or_claim_success(self):
        output = self.directory / "demo.json"
        provider = Mock()
        provider.encode.side_effect = RuntimeError("local model missing")
        with patch("app.nlp.alignment.labse.LabseEmbeddingProvider", return_value=provider) as factory:
            with patch.dict("os.environ", {}, clear=False):
                self.assertEqual(script.main(["--demo", "--output", str(output), "--semantic"]), 1)
            factory.assert_called_once_with(script.MODEL, device="cpu", batch_size=8, local_files_only=True)
        report = json.loads(output.read_text(encoding="utf-8"))
        self.assertEqual(report["summary"]["status"], "incomplete")
        self.assertEqual(report["summary"]["by_pair"]["ja->ru"]["checks"]["semantic"]["error"], 8)
        self.assertIn("numeric_mismatch", report["summary"]["by_pair"]["ja->ru"]["signals"])
