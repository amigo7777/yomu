import unittest
from unittest.mock import Mock, patch

from app.nlp.context import ContextBudgetError
from app.providers.madlad import IncompleteWindowOutput
from app.providers.paragraph_window import ParagraphWindowTranslator
from app.providers.result import SourceSpan, WindowGeneration, assemble
from tests.test_paragraph_context import Encoder


class ParagraphWindowTests(unittest.TestCase):
    def setUp(self):
        self.source = ("猫が眠る。", "犬が走る。")
        self.target = "Кошка спит. Собака бежит."
        self.engine = Mock()
        self.engine.translate_paragraph_window.side_effect = lambda p, l, *, target_lang: WindowGeneration(
            "\n\n".join(p), self.target, l, target_lang, "madlad", "fixture", 15)
        self.engine.translate_detailed.side_effect = lambda p, l, *, target_lang: assemble(
            p, l, target_lang, "madlad", "fixture", [(SourceSpan(p, 0, len(p)), "Отдельно.")])
        self.encoder = Encoder({self.source[0]: [1, 0], self.source[1]: [0, 1],
                                "Кошка спит.": [1, 0], "Собака бежит.": [0, 1]})
        self.translator = ParagraphWindowTranslator(self.engine, self.encoder, model="fixture")

    def translate(self, source=None):
        staged = self.translator.prepare_document(source or self.source, "ja", target_lang="ru")
        return list(self.translator.resolve_document(staged, "ja", target_lang="ru"))

    def test_actual_quality_checker_and_exact_joint_slices(self):
        rows = self.translate()
        self.assertEqual([r.translation for r, _ in rows], ["Кошка спит.", "Собака бежит."])
        self.assertEqual([r.groups for r, _ in rows], [(), ()])
        self.assertEqual(rows[0][1]["status"], "accepted")
        self.assertIs(rows[0][1], rows[1][1])
        self.assertEqual(self.engine.translate_detailed.call_count, 2)

    def test_prepare_and_resolve_are_separate(self):
        staged = self.translator.prepare_document(self.source, "ja", target_lang="ru")
        self.assertEqual(self.encoder.calls, [])
        self.engine.translate_detailed.reset_mock()
        self.engine.translate_paragraph_window.reset_mock()
        list(self.translator.resolve_document(staged, "ja", target_lang="ru"))
        self.engine.translate_detailed.assert_not_called()
        self.engine.translate_paragraph_window.assert_not_called()

    def test_fallback_for_merged_translation(self):
        self.target = "Кошка спит, а собака бежит."
        rows = self.translate()
        self.assertEqual(rows[0][1]["reason"], "no_target_boundary")
        self.assertEqual([r.translation for r, _ in rows], ["Отдельно.", "Отдельно."])
        self.assertEqual(self.engine.translate_detailed.call_count, 2)

    def test_fallback_when_quality_guard_flags_content(self):
        with patch.object(self.translator.checker, "check", return_value={"status": "review",
                                                                         "checks": {}, "flags": [1]}):
            rows = self.translate()
        self.assertEqual(rows[0][1]["reason"], "quality_guard")
        self.assertEqual(self.engine.translate_detailed.call_count, 2)

    def test_fallback_budget_eos_and_unavailable_encoder(self):
        original = self.engine.translate_paragraph_window.side_effect
        for exc, reason in [(ContextBudgetError("long"), "source_budget"),
                            (IncompleteWindowOutput("cap"), "incomplete_generation"),
                            (RuntimeError("generation failed"), "generation_error")]:
            with self.subTest(reason=reason):
                self.engine.translate_paragraph_window.side_effect = exc
                self.assertEqual(self.translate()[0][1]["reason"], reason)
        self.engine.translate_paragraph_window.side_effect = original
        with patch.object(self.encoder, "encode", side_effect=RuntimeError("no encoder")):
            self.assertEqual(self.translate()[0][1]["reason"], "partition_error")

    def test_odd_tail_and_document_boundary(self):
        rows = self.translate((*self.source, "鳥。"))
        self.assertEqual([w["status"] for _, w in rows], ["accepted", "accepted", "independent"])
        self.assertEqual(rows[2][1]["paragraph_indices"], [2])
        self.translate(("猫。",))
        self.engine.translate_paragraph_window.assert_called_once_with(self.source, "ja", target_lang="ru")

    def test_invalid_provider_provenance_is_error(self):
        self.engine.translate_paragraph_window.side_effect = None
        self.engine.translate_paragraph_window.return_value = WindowGeneration("wrong", self.target,
            "ja", "ru", "madlad", "fixture", 15)
        with self.assertRaises(ValueError):
            self.translate()

    def test_independent_failure_not_silently_substituted(self):
        self.target = "Merged."
        self.engine.translate_detailed.side_effect = RuntimeError("no baseline")
        with self.assertRaises(RuntimeError):
            self.translate()
