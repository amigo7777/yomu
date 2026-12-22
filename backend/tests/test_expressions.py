"""Stage 7.5: actual analyzers, occurrence boundaries, API and legacy isolation."""
import unittest
from unittest.mock import Mock, patch

from fastapi.testclient import TestClient
from pydantic import ValidationError

from app import nlp
from app.config import settings
from app.db import get_db
from app.kb import word_meanings
from app.main import app
from app.nlp.expressions import ENTRIES, VERSION, recognize
from app.nlp.wsd import service as wsd_service
from app.providers.languages import SUPPORTED_TRANSLATION_PAIRS
from app.routers import context_lookup as context_route
from app.routers.expressions import ExpressionLookupIn
from app.security import create_token
from scripts.evaluate_expressions import CASES, evaluate


class ExpressionTests(unittest.TestCase):
    def test_reference_catalog_all_entries_and_supported_target_languages(self):
        self.assertEqual(len({e.id for e in ENTRIES}), len(ENTRIES))
        self.assertEqual({e.id for e in ENTRIES}, {id for case in CASES for id in case.expected})
        for entry in ENTRIES:
            self.assertEqual(set(entry.glosses), {t for s, t in SUPPORTED_TRANSLATION_PAIRS if s == entry.lang})
            self.assertTrue(all(2 <= len(p) <= 6 for p in entry.patterns))
        for case in CASES:
            for source, target in sorted(SUPPORTED_TRANSLATION_PAIRS):
                if source != case.lang:
                    continue
                with self.subTest(case=case.text, target=target):
                    row = evaluate(case, target)
                    self.assertTrue(row["passed"], row)
                    for m in row["matches"]:
                        self.assertEqual((m["status"], m["gloss_lang"], m["version"]),
                                         ("candidate", target, VERSION))
                        self.assertTrue(m["gloss"])

    def test_unicode_repeated_occurrences_and_selection(self):
        text = "🐈 He gave up. She gave up."
        tokens = nlp.analyze("en", text)
        first, second = recognize("en", text, tokens, "ru")
        self.assertEqual((first.start, first.end, second.start, second.end), (5, 12, 18, 25))
        self.assertEqual(recognize("en", text, tokens, "ru", (18, 22)), [second])
        self.assertEqual(recognize("en", text, tokens, "ru", (5, 25)), [first, second])
        self.assertEqual(recognize("en", text, tokens, "ru", (11, 19)), [])
        self.assertEqual(recognize("en", text, tokens, "ru", (2, 4)), [])
        with self.assertRaises(ValueError):
            recognize("en", text, tokens, "ru", (0, 100))

    def test_longest_pattern_and_explicit_particle(self):
        text = "Pay attention to this. Pay attention."
        first, second = recognize("en", text, nlp.analyze("en", text), "ru")
        self.assertEqual((first.surface, second.surface), ("Pay attention to", "Pay attention"))
        self.assertEqual(first.id, second.id)
        text = "気をつけた。気がついた。"
        m, = recognize("ja", text, nlp.analyze("ja", text), "en")
        self.assertEqual(m.surface, "気をつけた")
        self.assertEqual(m.canonical, "気をつける")

    def test_invalid_pos_and_punctuation_are_not_guessed(self):
        tokens = [{"s": "give", "t": "w", "l": "give", "p": "NOUN"},
                  {"s": " ", "t": "x"}, {"s": "up", "t": "w", "l": "up", "p": "ADV"}]
        self.assertEqual(recognize("en", "give up", tokens, "ru"), [])
        with self.assertRaises(ValueError):
            recognize("en", "give ups", tokens, "ru")
        for text in ("He gave, up.", "He gave 🐈 up.", "He gave\u2029up."):
            with self.subTest(text=text):
                self.assertEqual(recognize("en", text, nlp.analyze("en", text), "ru"), [])

    def test_literal_use_remains_candidate_not_verified_translation(self):
        text = "The workers broke the ice on the lake."
        m, = recognize("en", text, nlp.analyze("en", text), "ru")
        self.assertEqual(m.id, "en-break-ice")
        self.assertEqual(m.status, "candidate")
        self.assertEqual(m.source, "yomu_expression_lexicon")
        self.assertEqual(recognize("en", text, nlp.analyze("en", text), "ko"), [])

    def test_paragraph_meanings_preserve_word_results_and_pagination(self):
        db = Mock()
        text = "He gave up. " * 12
        with patch.object(word_meanings.DictionaryCandidateGenerator, "generate_many",
                          side_effect=lambda lang, tokens: [[] for _ in tokens]), \
                patch.object(word_meanings, "_fill_missing") as mt:
            head = word_meanings.meanings(db, "en", text, "ru", "Он сдался.", None, 0)
            tail = word_meanings.meanings(db, "en", text, "ru", "Он сдался.", None, 32)
        self.assertEqual(len(head["expressions"]), 12)
        self.assertEqual(tail["expressions"], [])
        self.assertEqual((head["total"], len(head["words"]), len(tail["words"])), (36, 32, 4))
        self.assertEqual([w["surface"] for w in head["words"][:3]], ["He", "gave", "up"])
        self.assertNotIn("expression", {w["kind"] for w in head["words"]})
        self.assertEqual(mt.call_count, 2)  # Existing optional word MT path only.


class ExpressionApiTests(unittest.TestCase):
    def setUp(self):
        self.db = Mock()
        self.db.get.return_value = Mock()
        app.dependency_overrides[get_db] = lambda: self.db
        self.addCleanup(app.dependency_overrides.pop, get_db)
        config = patch.object(settings, "jwt_secret", "test-expressions-" * 4)
        config.start()
        self.addCleanup(config.stop)
        self.client = TestClient(app)
        self.addCleanup(self.client.close)
        self.headers = {"Authorization": f"Bearer {create_token(1)}"}
        self.body = {"lang": "en", "target_lang": "ru", "text": "He gave up. She gave up.",
                     "source_start": 16, "source_end": 20}

    def test_auth_and_occurrence_selection_no_dictionary_or_embedding(self):
        path = "/api/lookup/expressions"
        self.assertEqual(self.client.post(path, json=self.body).status_code, 401)
        with patch.object(wsd_service, "embedding_session") as encoder, \
                patch.object(word_meanings, "get_translator") as mt:
            response = self.client.post(path, headers=self.headers, json=self.body)
        self.assertEqual(response.status_code, 200, response.text)
        out = response.json()
        match, = out["expressions"]
        self.assertEqual((match["surface"], match["start"], match["end"]), ("gave up", 16, 23))
        self.assertEqual(out["offset_encoding"], "unicode_codepoint")
        self.assertEqual((out["source_start"], out["source_end"]), (16, 20))
        self.db.execute.assert_not_called()
        self.db.scalars.assert_not_called()
        self.db.commit.assert_not_called()
        encoder.assert_not_called()
        mt.assert_not_called()

    def test_schema_rejects_bad_offsets_and_language_and_inside_word(self):
        for overrides in ({"source_start": True}, {"source_start": -1},
                          {"source_end": None}, {"source_end": 50},
                          {"source_start": 20}, {"source_end": "20"},
                          {"offset_encoding": "utf16"}, {"target_lang": "ko"},
                          {"text": " "}, {"text": "x" * 3001}):
            with self.subTest(overrides=overrides), self.assertRaises(ValidationError):
                ExpressionLookupIn(**{**self.body, **overrides})
        response = self.client.post("/api/lookup/expressions", headers=self.headers,
                                    json={**self.body, "source_start": 17})
        self.assertEqual(response.status_code, 422)
        response = self.client.post("/api/lookup/expressions", headers=self.headers,
                                    json={**self.body, "source_start": None, "source_end": None})
        self.assertEqual(len(response.json()["expressions"]), 2)

    def test_context_api_keeps_expression_candidate_separate_from_wsd_and_alignment(self):
        from app.context_lookup_schemas import ContextLookupIn
        body = ContextLookupIn(lang="en", target_lang="ru", text="He gave up.", source_kind="phrase",
                               source_start=3, source_end=10, mode="alignment")
        with patch.object(wsd_service, "embedding_session") as encoder, \
                patch.object(context_route, "DictionaryCandidateGenerator") as generator:
            out = context_route.context_lookup(body, db=self.db, user=Mock()).model_dump(mode="json")
        self.assertEqual(out["status"], "unresolved")  # no target translation
        self.assertEqual(out["lexical"]["assessments"], [])
        self.assertEqual(out["expressions"][0]["id"], "en-give-up")
        self.assertEqual(out["expressions"][0]["status"], "candidate")
        self.assertIsNone(out["word_alignment"]["suggested_span"])
        generator.assert_not_called()
        encoder.assert_not_called()
