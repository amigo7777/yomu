import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from scripts import evaluate_terminology_consistency as script
from scripts.literary_corpus import load_corpus
from tests.test_translation_quality import perfect_or_dummy_rows


class TerminologyReportTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.directory = Path(self.tmp.name)
        self.output = self.directory / "result.json"

    def write(self, name, data):
        path = self.directory / name
        path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        return path

    def saved(self, **kwargs):
        path = self.directory / "run.jsonl"
        rows = perfect_or_dummy_rows(load_corpus(), **kwargs)
        path.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in rows), encoding="utf-8")
        return path

    def cli(self, *args):
        return script.main([*map(str, args), "--output", str(self.output)])

    def report(self):
        return json.loads(self.output.read_text(encoding="utf-8"))

    def test_demo_exact_signals(self):
        self.assertEqual(self.cli("--demo"), 0)
        result = self.report()
        self.assertEqual(result["summary"]["demo"]["expected_signals_detected"], 3)
        self.assertEqual(result["summary"]["demo"]["unexpected_signals"], [])
        self.assertEqual(result["documents"][1]["terminology"]["entries"][0]["signals"], [])

    def test_saved_run_scopes_glossary_and_ignores_reference(self):
        run = self.saved(perfect=False)
        glossary = Path(script.__file__).parent / "data" / "terminology_ja02_example.json"
        with patch.object(script, "discover_names", return_value=[]) as discovery:
            self.assertEqual(self.cli("--input", run, "--glossary", glossary, "--discover-names"), 0)
        report = self.report()
        self.assertEqual(discovery.call_count, 3)
        self.assertEqual([d["terminology"]["status"] for d in report["documents"]],
                         ["not_configured", "completed", "not_configured"])
        entry = report["documents"][1]["terminology"]["entries"][0]
        self.assertEqual(entry["signals"], [{"kind": "no_listed_target_form", "paragraph_ids": ["1"]}])
        self.assertTrue(all(p["translation"] == "XXXX" for d in report["documents"] for p in d["paragraphs"]))
        self.assertFalse(report["policy"]["uses_reference_translation"])
        self.assertNotIn("reference_paragraphs", self.output.read_text(encoding="utf-8"))

    def test_saved_run_failure_is_incomplete_not_missing_form(self):
        run = self.saved(load_failed=True)
        glossary = Path(script.__file__).parent / "data" / "terminology_ja02_example.json"
        self.assertEqual(self.cli("--input", run, "--glossary", glossary), 1)
        result = self.report()
        self.assertEqual(result["summary"]["status"], "incomplete")
        self.assertEqual(result["summary"]["by_pair"]["ja->ru"]["untranslated_paragraphs"], 4)
        self.assertEqual(result["documents"][1]["terminology"]["entries"][0]["signals"], [])

    def test_book_input_and_wrong_scope(self):
        base = {"schema_version": 1, "book_id": "story", "source_lang": "en", "target_lang": "ru"}
        book = self.write("book.json", {**base, "paragraphs": [
            {"id": "p1", "source": "Anna arrived.", "translation": "Анна пришла."},
            {"id": "p2", "source": "Anna waited.", "translation": "Анной."},
        ]})
        entries = [{"id": "anna", "kind": "name", "source_forms": ["Anna"],
                    "preferred_target": "Анна", "accepted_forms": ["Анной"]}]
        wrong = self.write("wrong.json", {**base, "book_id": "other", "entries": entries})
        with self.assertRaises(SystemExit) as exc:
            self.cli("--book", book, "--glossary", wrong)
        self.assertEqual(exc.exception.code, 2)
        self.assertFalse(self.output.exists())
        glossary = self.write("glossary.json", {**base, "entries": entries})
        self.assertEqual(self.cli("--book", book, "--glossary", glossary), 0)
        self.assertEqual(self.report()["summary"]["by_pair"]["en->ru"]["signals"], {})

    def test_discovery_failure_preserves_rules(self):
        with patch.object(script, "discover_names", side_effect=RuntimeError("analyzer unavailable")):
            self.assertEqual(self.cli("--demo", "--discover-names"), 1)
        result = self.report()
        self.assertEqual(result["summary"]["demo"]["expected_signals_detected"], 3)
        self.assertEqual(result["summary"]["by_pair"]["ja->ru"]["name_discovery_statuses"], {"error": 2})

    def test_reject_duplicate_keys_and_existing_output(self):
        source = self.directory / "duplicate.json"
        source.write_text('{"schema_version":1,"schema_version":2}', encoding="utf-8")
        with self.assertRaises(SystemExit):
            self.cli("--book", source, "--discover-names")
        self.output.write_text("untouched", encoding="utf-8")
        with self.assertRaises(SystemExit):
            self.cli("--demo")
        self.assertEqual(self.output.read_text(encoding="utf-8"), "untouched")

    def test_no_glossary_and_no_discovery_rejected(self):
        with self.assertRaises(SystemExit):
            self.cli("--input", self.saved())
