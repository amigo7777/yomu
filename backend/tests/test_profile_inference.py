"""Profiling/report tests with tiny providers and no ML dependencies."""
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from scripts import profile_inference as script
from scripts.literary_corpus import load_corpus


class ProfilerTests(unittest.TestCase):
    def setUp(self):
        self.cases = load_corpus().select(split="dev", source_lang="ja", target_lang="ru")
        self.report = {"phases": []}
        self.madlad = Mock(spec=["prepare", "translate_detailed", "release"])
        self.madlad.prepare.return_value = {"device": "cpu"}
        self.madlad.translate_detailed.side_effect = lambda text, lang, *, target_lang: SimpleNamespace(
            source_text=text, source_lang=lang, target_lang=target_lang, translation="Текст.")
        self.encoder = Mock(spec=["encode"])
        self.encoder.encode.side_effect = lambda texts: [[1.0, 0.0] for _ in texts]
        self.factories = {"madlad_factory": Mock(return_value=self.madlad),
                          "labse_factory": Mock(return_value=self.encoder)}

    def test_load_warm_release_and_same_input(self):
        def encoder_factory():
            self.madlad.release.assert_called_once()
            return self.encoder
        self.factories["labse_factory"].side_effect = encoder_factory
        script.profile(self.report, self.cases, component="both", warm_repeats=2, **self.factories)
        phases = {p["name"]: p for p in self.report["phases"]}
        self.assertEqual(list(phases), ["madlad_load", "madlad_first", "madlad_warm_1", "madlad_warm_2",
            "madlad_release", "labse_first_encode_including_load", "labse_warm_1", "labse_warm_2", "labse_release"])
        self.assertEqual(self.madlad.translate_detailed.call_count, 12)
        self.madlad.prepare.assert_called_once()
        self.assertEqual(self.encoder.encode.call_count, 3)
        self.assertEqual(phases["madlad_first"]["output_sha256"], phases["madlad_warm_2"]["output_sha256"])
        self.assertEqual(phases["labse_first_encode_including_load"]["output_sha256"],
                         phases["labse_warm_2"]["output_sha256"])
        self.assertEqual(phases["labse_warm_1"]["dimension"], 2)
        self.assertEqual(set(self.report["warm_median_seconds"]), {"madlad", "labse"})
        self.assertTrue(all(p["status"] == "ok" and p["cuda_peak"] is None for p in phases.values()))
        self.assertIsNone(self.report["madlad_inference_stats"])  # baseline compatibility
        json.dumps(self.report, allow_nan=False)

    def test_components_are_independent(self):
        script.profile(self.report, self.cases, component="labse", warm_repeats=1, **self.factories)
        self.factories["madlad_factory"].assert_not_called()
        self.assertEqual(list(self.report["warm_median_seconds"]), ["labse"])

    def test_failure_retains_phase_and_no_encoder_load(self):
        self.madlad.prepare.side_effect = RuntimeError("no local model")
        with self.assertRaises(RuntimeError):
            script.profile(self.report, self.cases, component="both", warm_repeats=1, **self.factories)
        self.assertEqual(self.report["phases"][0]["status"], "error")
        self.factories["labse_factory"].assert_not_called()

    def test_allocator_peaks_are_separate_from_rss(self):
        cuda = Mock()
        cuda.memory_allocated.return_value = 10
        cuda.memory_reserved.return_value = 20
        cuda.max_memory_allocated.return_value = 30
        cuda.max_memory_reserved.return_value = 40
        phases = []
        with patch.object(script, "_rss", return_value=(100, 150)):
            self.assertEqual(script.measure(phases, "fake", lambda: "ok", cuda=cuda), "ok")
        self.assertEqual(phases[0]["rss_sampled_peak_bytes"], 100)
        self.assertEqual(phases[0]["rss_process_hwm_bytes"], 150)
        self.assertEqual(phases[0]["cuda_peak"], {"allocated_bytes": 30, "reserved_bytes": 40})
        cuda.reset_peak_memory_stats.assert_called_once()

    def test_output_is_never_overwritten(self):
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "existing.json"
            path.write_text("unchanged", encoding="utf-8")
            with self.assertRaises(SystemExit) as exc:
                script.main(["--output", str(path)])
            self.assertEqual(exc.exception.code, 2)
            self.assertEqual(path.read_text(encoding="utf-8"), "unchanged")
