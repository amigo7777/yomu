import copy
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from collections import Counter

from scripts.literary_corpus import DEFAULT_CORPUS, PAIRS_V1, CorpusError, load_corpus


class LiteraryCorpusTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.raw = json.loads(DEFAULT_CORPUS.read_text(encoding="utf-8"))
        cls.corpus = load_corpus()

    def load_modified(self, change):
        raw = copy.deepcopy(self.raw)
        change(raw)
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "corpus.json"
            path.write_text(json.dumps(raw, ensure_ascii=False), encoding="utf-8")
            return load_corpus(path)

    def test_pinned_v01_summary_and_fingerprint(self):
        c = self.corpus
        summary = c.summary(c.cases)
        self.assertEqual(c.corpus_version, "0.1.0")
        self.assertEqual(c.sha256, "a3100413598fd72a7fea4100cbd5b5962c65e44de1d9ea4c9b9d91bc05df8b9c")
        self.assertEqual(c.reference_status, "draft_unreviewed")
        self.assertEqual(summary["documents"], 32)
        self.assertEqual(summary["cases"], 72)
        self.assertEqual(summary["source_paragraphs"], 48)
        self.assertEqual(summary["multi_paragraph_documents"], 16)
        self.assertEqual(summary["documents_by_source"], {lang: 8 for lang in ("en", "ja", "ko", "ru")})
        self.assertEqual(summary["documents_by_split"], {"dev": 12, "test": 20})
        self.assertEqual(summary["cases_by_split"], {"dev": 27, "test": 45})
        self.assertEqual(len({case.case_id for case in c.cases}), 72)

    def test_pair_matrix_matches_product(self):
        from app.providers.languages import SUPPORTED_TRANSLATION_PAIRS
        self.assertLessEqual(PAIRS_V1, SUPPORTED_TRANSLATION_PAIRS)
        counts = Counter((c.source_lang, c.target_lang, c.split) for c in self.corpus.cases)
        self.assertEqual({(src, tgt) for src, tgt, _ in counts}, PAIRS_V1)
        for src, tgt in PAIRS_V1:
            self.assertEqual(counts[src, tgt, "dev"], 3)
            self.assertEqual(counts[src, tgt, "test"], 5)

    def test_splits_are_disjoint_at_document_level(self):
        dev = self.corpus.select(split="dev")
        test = self.corpus.select(split="test")
        self.assertTrue({c.document_id for c in dev}.isdisjoint(c.document_id for c in test))
        self.assertTrue({c.source for c in dev}.isdisjoint(c.source for c in test))
        for cases in (dev, test):
            for document in {c.document_id for c in cases}:
                group = [c for c in cases if c.document_id == document]
                self.assertEqual(len({c.source for c in group}), 1)
                self.assertEqual(len({c.source_paragraphs for c in group}), 1)

    def test_filter_and_summary(self):
        cases = self.corpus.select(split="test", source_lang="ja", target_lang="ru")
        self.assertEqual([c.case_id for c in cases], [f"ja-0{i}:ru" for i in range(4, 9)])
        summary = self.corpus.summary(cases)
        self.assertEqual(summary["documents"], 5)
        self.assertEqual(summary["cases_by_pair"], {"ja->ru": 5})
        self.assertEqual(summary["cases_by_split"], {"test": 5})
        self.assertEqual(len(self.corpus.select(source_lang="ru")), 24)
        self.assertEqual(len(self.corpus.select(target_lang="ru")), 24)
        self.assertEqual(len(self.corpus.select(target_lang="ko")), 8)

    def test_invalid_selection(self):
        for filters in ({"source_lang": "ja", "target_lang": "ko"}, {"source_lang": "ja", "target_lang": "ja"},
                        {"split": "train"}, {"source_lang": "fr"}, {"target_lang": "fr"}):
            with self.subTest(filters=filters), self.assertRaises(CorpusError):
                self.corpus.select(**filters)

    def test_paragraph_boundaries_and_provenance_export(self):
        c = next(c for c in self.corpus.cases if c.case_id == "ja-05:ru")
        row = self.corpus.row(c)
        self.assertEqual(row["source"], "\n\n".join(row["source_paragraphs"]))
        self.assertEqual(row["reference"], "\n\n".join(row["reference_paragraphs"]))
        self.assertEqual(len(row["source_paragraphs"]), 2)
        self.assertEqual(len(row["reference_paragraphs"]), 2)
        self.assertIn("paragraph_context", row["tags"])
        self.assertEqual(row["corpus_sha256"], self.corpus.sha256)
        self.assertEqual(row["reference_status"], "draft_unreviewed")
        self.assertEqual(row["source_origin"], "original_ai_authored_for_yomu")
        self.assertEqual(row["case_id"], "ja-05:ru")

    def test_existing_segmenters_preserve_corpus_paragraph_text(self):
        from app.nlp import segment_sentences
        documents = {case.document_id: case for case in self.corpus.cases}
        for document in documents.values():
            for paragraph in document.source_paragraphs:
                with self.subTest(id=document.document_id, paragraph=paragraph):
                    segments = segment_sentences(paragraph, document.source_lang)
                    self.assertTrue(segments)
                    end = 0
                    for index, segment in enumerate(segments):
                        self.assertEqual(segment.index, index)
                        self.assertGreater(segment.end, segment.start)
                        self.assertGreaterEqual(segment.start, end)
                        self.assertFalse(paragraph[end:segment.start].strip())
                        self.assertEqual(paragraph[segment.start:segment.end], segment.text)
                        end = segment.end
                    self.assertFalse(paragraph[end:].strip())

    def test_fingerprint_ignores_file_formatting_but_not_text(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "corpus.json"
            path.write_bytes(("\ufeff" + json.dumps(self.raw, ensure_ascii=False, sort_keys=True, indent=4)
                              .replace("\n", "\r\n")).encode("utf-8"))
            self.assertEqual(load_corpus(path).sha256, self.corpus.sha256)
        other = self.load_modified(lambda raw: raw["documents"][0]["references"]["en"].__setitem__(0, "A different sentence."))
        self.assertNotEqual(other.sha256, self.corpus.sha256)

    def test_duplicate_id(self):
        with self.assertRaisesRegex(CorpusError, "Duplicate document ID"):
            self.load_modified(lambda raw: raw["documents"].append(copy.deepcopy(raw["documents"][0])))

    def test_duplicate_source_even_across_splits(self):
        def change(raw):
            raw["documents"][3]["source_paragraphs"] = raw["documents"][0]["source_paragraphs"][:]
        with self.assertRaisesRegex(CorpusError, "Duplicate source text"):
            self.load_modified(change)

    def test_missing_and_unsupported_references(self):
        for action in (lambda refs: refs.pop("ru"), lambda refs: refs.update(ko=["참조"]),
                       lambda refs: refs.update(ru=[])):
            with self.subTest(action=action), self.assertRaises(CorpusError):
                self.load_modified(lambda raw: action(raw["documents"][0]["references"]))

    def test_mismatched_paragraph_count(self):
        with self.assertRaisesRegex(CorpusError, "paragraph counts differ"):
            self.load_modified(lambda raw: raw["documents"][1]["references"].update(ru=["Один абзац."]))

    def test_rejects_empty_non_string_control_and_non_nfc_text(self):
        for bad in ("", "  ", 1, None, " leading", "two\nlines", "null\0", "e\u0301"):
            with self.subTest(bad=bad), self.assertRaises(CorpusError):
                self.load_modified(lambda raw: raw["documents"][0]["source_paragraphs"].__setitem__(0, bad))

    def test_reference_cannot_copy_source(self):
        with self.assertRaisesRegex(CorpusError, "copies source"):
            self.load_modified(lambda raw: raw["documents"][0]["references"].update(ru=raw["documents"][0]["source_paragraphs"][:]))

    def test_rejects_bad_schema_version_origin_status(self):
        for key, bad in (("schema_version", True), ("schema_version", 2), ("corpus_version", "latest"),
                         ("source_origin", "unknown"), ("reference_status", "unknown")):
            with self.subTest(key=key, bad=bad), self.assertRaises(CorpusError):
                self.load_modified(lambda raw: raw.update({key: bad}))

    def test_rejects_malformed_metadata_and_tags(self):
        for change in ({"source_lang": "fr"}, {"split": "train"}, {"id": "ko-01"},
                       {"tags": []}, {"tags": ["not-a-tag"]}, {"tags": ["idiom", "idiom"]},
                       {"tags": ["paragraph_context"]}, {"review_note": ""}, {"extra": 1}):
            with self.subTest(change=change), self.assertRaises(CorpusError):
                self.load_modified(lambda raw: raw["documents"][0].update(change))

    def test_missing_split_pair_coverage(self):
        with self.assertRaisesRegex(CorpusError, "Missing split/pair coverage"):
            self.load_modified(lambda raw: raw.update(documents=[d for d in raw["documents"]
                                  if not (d["source_lang"] == "ko" and d["split"] == "test")]))

    def test_invalid_json_and_duplicate_keys(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "bad.json"
            for content in ('{"schema_version":', '{"schema_version":1,"schema_version":2}'):
                path.write_text(content, encoding="utf-8")
                with self.subTest(content=content), self.assertRaises(CorpusError):
                    load_corpus(path)
            with self.assertRaises(CorpusError):
                load_corpus(Path(tmp) / "missing.json")

    def cli(self, *args):
        return subprocess.run([sys.executable, "-m", "scripts.literary_corpus", *args],
                              cwd=DEFAULT_CORPUS.parent.parent.parent, capture_output=True,
                              encoding="utf-8", check=False)

    def test_cli_summary_and_jsonl(self):
        summary = self.cli("--split", "test", "--source-lang", "ja", "--target-lang", "ru")
        self.assertEqual(summary.returncode, 0, summary.stderr)
        self.assertEqual(json.loads(summary.stdout)["cases"], 5)
        exported = self.cli("--split", "test", "--source-lang", "ja", "--target-lang", "ru", "--format", "jsonl")
        self.assertEqual(exported.returncode, 0, exported.stderr)
        rows = [json.loads(line) for line in exported.stdout.splitlines()]
        self.assertEqual(rows, [self.corpus.row(c) for c in self.corpus.select(split="test", source_lang="ja", target_lang="ru")])
        self.assertEqual(exported.stderr, "")

    def test_cli_errors_do_not_emit_partial_data(self):
        run = self.cli("--source-lang", "ja", "--target-lang", "ko", "--format", "jsonl")
        self.assertNotEqual(run.returncode, 0)
        self.assertEqual(run.stdout, "")
        self.assertIn("Unsupported corpus pair", run.stderr)
        run = self.cli("--corpus", "not-existing-corpus.json", "--format", "jsonl")
        self.assertNotEqual(run.returncode, 0)
        self.assertEqual(run.stdout, "")


if __name__ == "__main__":
    unittest.main()
