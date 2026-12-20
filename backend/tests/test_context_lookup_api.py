"""HTTP and resource-isolation tests; no database, MT or LaBSE weights required."""
from contextlib import contextmanager
import unittest
from unittest.mock import Mock, patch

from fastapi.testclient import TestClient

from app.config import settings
from app.db import get_db
from app.main import app
from app.nlp.alignment import service as alignment_service
from app.nlp.dictionary_candidates import LexicalRecord, build_candidates
from app.nlp.wsd import service as lookup_service
from app.providers.result import SourceSpan, assemble
from app.routers import context_lookup as route
from app.security import create_token


class TableEncoder:
    """Controlled vectors exercise ranking and serialization, not model quality."""

    def __init__(self, vectors):
        self.vectors = vectors
        self.calls = []

    def encode(self, texts):
        self.calls.append(list(texts))
        return [self.vectors.get(text, (0, 1)) for text in texts]


class ContextLookupApiTests(unittest.TestCase):
    def setUp(self):
        self.db = Mock()
        self.db.get.return_value = Mock()
        app.dependency_overrides[get_db] = lambda: self.db
        self.addCleanup(app.dependency_overrides.pop, get_db)
        self.client = TestClient(app)  # intentionally do not run the DB startup lifespan
        self.addCleanup(self.client.close)
        config = patch.multiple(settings, jwt_secret="test-only-secret-" * 3,
                                translation_alignment_local_files_only=True)
        config.start()
        self.addCleanup(config.stop)
        self.headers = {"Authorization": f"Bearer {create_token(1)}"}
        gen = patch.object(route, "DictionaryCandidateGenerator")
        self.generator = gen.start()
        self.addCleanup(gen.stop)
        self.generator.return_value.generate.side_effect = self._candidates

    @staticmethod
    def _candidates(lang, token):
        return build_candidates(lang, token, [
            LexicalRecord("dictionary", 42, token["l"], token.get("lr"),
                          {"en": ["hand; arm", "means; way"]}, level="N5"),
        ])

    def post(self, **overrides):
        payload = {"lang": "ja", "text": "手を上げた。", "source_start": 0, "source_end": 1,
                   "translation": "Он поднял руку.", **overrides}
        return self.client.post("/api/lookup/context", json=payload, headers=self.headers)

    @contextmanager
    def encoder(self, provider):
        # Patch the shared encoder instance, not the ranking algorithm.
        with patch.multiple(alignment_service, _provider=provider, _aligner=None):
            yield provider

    def hand_encoder(self):
        return TableEncoder({text: (1, 0) for text in (
            "手を上げた。", "Он поднял руку.", "手", "руку", "hand; arm", "hand", "arm",
        )})

    def test_requires_existing_bearer_auth(self):
        payload = {"lang": "ja", "text": "手。", "source_start": 0, "source_end": 1}
        for headers in ({}, {"Authorization": "Bearer invalid"}):
            with self.subTest(headers=headers):
                response = self.client.post("/api/lookup/context", json=payload, headers=headers)
                self.assertEqual(response.status_code, 401)
        self.generator.assert_not_called()

    def test_registered_with_response_schema_and_legacy_routes(self):
        paths = app.openapi()["paths"]
        self.assertIn("/api/lookup", paths)
        self.assertIn("/api/translate", paths)
        operation = paths["/api/lookup/context"]["post"]
        self.assertIn("HTTPBearer", operation["security"][0])
        self.assertIn("ContextLookupOut", operation["responses"]["200"]["content"]["application/json"]["schema"]["$ref"])

    def test_default_lexical_mode_uses_server_token_and_no_encoder(self):
        with patch.object(lookup_service, "embedding_session") as session:
            response = self.post(translation="Raise your hand.", target_lang="en",
                                 token={"s": "fake", "l": "fake"})
        self.assertEqual(response.status_code, 200, response.text)
        value = response.json()
        self.assertEqual(value["mode"], "lexical")
        self.assertEqual(value["offset_encoding"], "unicode_codepoint")
        self.assertEqual(value["status"], "suggested")
        self.assertEqual(value["context"]["occurrence"]["token"]["l"], "手")
        assessment = value["lexical"]["assessments"][value["lexical"]["suggested_index"]]
        self.assertEqual(assessment["candidate"]["gloss"], "hand; arm")
        self.assertEqual(assessment["candidate"]["origins"][0]["entry_id"], 42)
        self.assertEqual(assessment["matches"][0]["target_text"], "hand")
        self.assertIsNone(value["semantic"])
        self.assertIsNone(value["word_alignment"])
        session.assert_not_called()
        self.db.rollback.assert_called_once()
        self.db.commit.assert_not_called()
        self.db.merge.assert_not_called()

    def test_russian_source_exact_occurrence_and_default_english_context(self):
        self.generator.return_value.generate.side_effect = lambda lang, token: build_candidates(
            lang, token, [LexicalRecord("dictionary", 42, token["l"], None, {"en": ["cat"]})])
        with patch.object(lookup_service, "embedding_session") as session:
            response = self.post(lang="ru", text="Кошка спит. Кошка бежит.",
                                 source_start=12, source_end=17, translation=None)
        self.assertEqual(response.status_code, 200, response.text)
        value = response.json()
        self.assertEqual(value["context"]["source_text"], "Кошка бежит.")
        self.assertEqual(value["context"]["occurrence"]["token"]["l"], "кошка")
        self.assertEqual(value["context"]["occurrence"]["start"], 12)
        session.assert_not_called()
        response = self.post(lang="ru", text="Кошка спит.", source_start=0, source_end=5,
                             translation="The cat sleeps.")
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["context"]["target"]["lang"], "en")
        self.assertEqual(response.json()["status"], "suggested")

    def test_alignment_selects_span_and_sense_and_limits_output_only(self):
        encoder = self.hand_encoder()
        with self.encoder(encoder):
            response = self.post(mode="alignment")
        self.assertEqual(response.status_code, 200, response.text)
        value = response.json()
        self.assertEqual(value["status"], "suggested")
        self.assertEqual(value["lexical"]["reason"], "no_target_language_candidates")
        self.assertIsNotNone(value["semantic"])
        word = value["word_alignment"]
        self.assertEqual(word["suggested_span"], {"text": "руку", "start": 10, "end": 14, "word_count": 1})
        index = word["suggested_candidate_index"]
        self.assertEqual(value["lexical"]["assessments"][index]["candidate"]["gloss"], "hand; arm")
        self.assertEqual(len(word["ranked_spans"]), 5)
        self.assertEqual(word["span_count"], 6)
        self.assertEqual(len(encoder.calls), 2)
        self.db.commit.assert_not_called()

    def test_semantic_mode_and_source_only_abstention(self):
        with self.encoder(self.hand_encoder()) as encoder:
            response = self.post(mode="semantic")
            self.assertEqual(response.status_code, 200, response.text)
            value = response.json()
            self.assertEqual(value["semantic"]["status"], "suggested")
            self.assertIsNone(value["word_alignment"])
            self.assertEqual(len(encoder.calls), 1)
            response = self.post(mode="semantic", translation=None)
        value = response.json()
        self.assertEqual(value["semantic"]["context_mode"], "source_only")
        self.assertIsNone(value["semantic"]["suggested_index"])
        self.assertEqual(value["reason"], "missing_translation")

    def test_empty_dictionary_semantic_does_not_reserve_slot(self):
        self.generator.return_value.generate.side_effect = None
        self.generator.return_value.generate.return_value = []
        with patch.object(lookup_service, "embedding_session") as session:
            response = self.post(mode="semantic")
        self.assertEqual(response.status_code, 200, response.text)
        value = response.json()
        self.assertEqual(value["status"], "no_candidates")
        self.assertEqual(value["semantic"]["reason"], "dictionary_empty")
        self.assertEqual(value["lexical"]["assessments"], [])
        session.assert_not_called()

    def test_ambiguous_target_does_not_promote_lexical_sense_to_word_alignment(self):
        target = "Raise your hand and hand."
        encoder = TableEncoder({text: (1, 0) for text in
                                ("手を上げた。", target, "手", "hand", "hand; arm", "arm")})
        with self.encoder(encoder):
            response = self.post(mode="alignment", target_lang="en", translation=target)
        self.assertEqual(response.status_code, 200, response.text)
        value = response.json()
        self.assertEqual(value["lexical"]["status"], "suggested")
        self.assertEqual(value["status"], "ambiguous")
        self.assertEqual(value["reason"], "small_span_margin")
        self.assertIsNone(value["word_alignment"]["suggested_span"])
        self.assertIsNone(value["word_alignment"]["suggested_candidate_index"])

    def test_phrase_no_dictionary_and_reordered_target(self):
        source = "問題を解決する手がある。"
        target = "Есть способ решить проблему."
        phrase = "問題を解決する"
        with self.encoder(TableEncoder({phrase: (1, 0), "решить проблему": (1, 0)})):
            response = self.post(text=source, translation=target, source_end=len(phrase),
                                 source_kind="phrase", mode="alignment")
        self.assertEqual(response.status_code, 200, response.text)
        value = response.json()
        self.assertEqual(value["context"]["occurrence"]["token"]["s"], phrase)
        self.assertEqual(value["source_kind"], "phrase")
        word = value["word_alignment"]
        self.assertEqual(word["suggested_span"]["text"], "решить проблему")
        self.assertIsNone(word["suggested_candidate_index"])
        self.assertEqual(value["lexical"]["assessments"], [])
        self.generator.assert_not_called()

    def test_invalid_selection_and_schema(self):
        for overrides in (
            {"source_start": -1},
            {"source_start": False},
            {"source_end": 1.0},
            {"source_end": "1"},
            {"source_end": 0},
            {"source_end": 7},
            {"source_start": 2, "source_end": 3},  # inside 上げた
            {"source_start": 5, "source_end": 6},  # punctuation
            {"source_kind": "phrase"},  # lexical phrase is not a dictionary lookup
            {"mode": "alignment", "source_kind": "phrase", "source_end": 6},
            {"target_lang": "ja"},
            {"lang": "fr"},
            {"lang": "ru", "target_lang": "ru"},
            {"lang": "en", "target_lang": "en"},
            {"offset_encoding": "utf16"},
            {"mode": "unknown"},
            {"translation": " "},
            {"text": "手" * 1001},
            {"translation": "x" * 4001},
            {"alignment": {}},
        ):
            with self.subTest(overrides=overrides):
                result = self.post(**overrides)
                self.assertEqual(result.status_code, 422, result.text)
        self.generator.assert_not_called()

    def test_english_exact_occurrence_in_sentence(self):
        response = self.post(lang="en", text="Dr. Smith arrived. He raised his hand.",
                             source_start=33, source_end=37, translation=None)
        self.assertEqual(response.status_code, 200, response.text)
        context = response.json()["context"]
        self.assertEqual(context["source_text"], "He raised his hand.")
        self.assertEqual(context["occurrence"]["token"]["l"], "hand")

    def test_second_occurrence_repeated_in_same_sentence(self):
        with self.encoder(self.hand_encoder()):
            response = self.post(text="手と手を合わせた。", source_start=2, source_end=3,
                                 translation="Он сложил руки.", mode="alignment")
        self.assertEqual(response.status_code, 200, response.text)
        value = response.json()
        self.assertEqual(value["context"]["occurrence"]["start"], 2)
        self.assertTrue(value["context"]["repeated_in_sentence"])
        self.assertEqual(value["reason"], "repeated_source_in_sentence")
        self.assertIsNone(value["word_alignment"]["suggested_span"])

    @staticmethod
    def aligned_payload():
        source = "🐈猫が眠っている。手を上げた。"
        target = "🐈 Кошка спит. Он поднял руку."
        a = source.index("手")
        b = target.index("Он")
        alignment = {
            "source_lang": "ja", "target_lang": "ru", "offset_encoding": "unicode_codepoint",
            "source_segments": [
                {"index": 0, "start": 0, "end": a, "text": source[:a]},
                {"index": 1, "start": a, "end": len(source), "text": source[a:]},
            ],
            "target_segments": [
                {"index": 0, "start": 0, "end": b-1, "text": target[:b-1]},
                {"index": 1, "start": b, "end": len(target), "text": target[b:]},
            ],
            "units": [
                {"source_indices": [0], "target_indices": [0], "source_start": 0, "source_end": a,
                 "target_start": 0, "target_end": b-1, "alignment_type": "1:1", "status": "matched",
                 "cost": .1, "group_index": 0},
                {"source_indices": [1], "target_indices": [1], "source_start": a, "source_end": len(source),
                 "target_start": b, "target_end": len(target), "alignment_type": "1:1", "status": "matched",
                 "cost": .1, "group_index": 0},
            ],
            "total_cost": .2,
        }
        return dict(text=source, translation=target, source_start=a, source_end=a+1, alignment=alignment,
                    mode="alignment")

    def test_aligned_global_unicode_offsets(self):
        payload = self.aligned_payload()
        with self.encoder(self.hand_encoder()):
            response = self.post(**payload)
        self.assertEqual(response.status_code, 200, response.text)
        value = response.json()
        self.assertEqual(value["context"]["target"]["provenance"], "aligned")
        self.assertEqual(value["context"]["target"]["text"], "Он поднял руку.")
        self.assertEqual(value["context"]["occurrence"]["start"], payload["source_start"])
        span = value["word_alignment"]["suggested_span"]
        self.assertEqual(span["start"], payload["translation"].index("руку"))
        self.assertEqual(payload["translation"][span["start"]:span["end"]], "руку")

    def test_invalid_stale_and_missing_alignment_no_encoder(self):
        with patch.object(lookup_service, "embedding_session") as session:
            payload = self.aligned_payload()
            payload["alignment"]["target_segments"][1]["text"] = "stale"
            response = self.post(**payload)
            self.assertEqual(response.status_code, 200, response.text)
            self.assertEqual(response.json()["reason"], "invalid_alignment")
            self.assertIsNone(response.json()["word_alignment"]["suggested_span"])
            payload["alignment"] = None
            self.assertEqual(self.post(**payload).json()["reason"], "alignment_required")
            self.assertEqual(self.post(mode="alignment", translation=None).json()["reason"], "missing_translation")
        session.assert_not_called()

    def test_alignment_schema_rejects_bad_offset_types(self):
        payload = self.aligned_payload()
        payload["alignment"]["units"][0]["source_start"] = "0"
        self.assertEqual(self.post(**payload).status_code, 422)

    def test_alignment_with_multiple_source_sentences_abstains(self):
        payload = self.aligned_payload()
        source, target = payload["text"], payload["translation"]
        payload["alignment"]["units"] = [{
            "source_indices": [0, 1], "target_indices": [0, 1],
            "source_start": 0, "source_end": len(source), "target_start": 0, "target_end": len(target),
            "alignment_type": "2:2", "status": "matched",
        }]
        with self.encoder(self.hand_encoder()):
            response = self.post(**payload)
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["reason"], "alignment_scope_too_broad_or_partial")
        self.assertIsNone(response.json()["word_alignment"]["suggested_span"])

    def test_busy_slot_preserves_lexical_result(self):
        provider = Mock()
        with self.encoder(provider), alignment_service._lock:
            for mode in ("semantic", "alignment"):
                with self.subTest(mode=mode):
                    value = self.post(mode=mode, target_lang="en", translation="Raise your hand.").json()
                    self.assertEqual(value["reason"], "embedding_busy")
                    self.assertEqual(value["lexical"]["status"], "suggested")
        provider.encode.assert_not_called()

    def test_model_failure_preserves_lexical_result(self):
        provider = Mock()
        provider.encode.side_effect = RuntimeError("model missing")
        with self.encoder(provider):
            response = self.post(mode="alignment", target_lang="en", translation="Raise your hand.")
        self.assertEqual(response.status_code, 200, response.text)
        value = response.json()
        self.assertEqual(value["reason"], "embedding_unavailable")
        self.assertEqual(value["lexical"]["status"], "suggested")
        self.assertIsNone(value["word_alignment"]["suggested_span"])
        self.assertFalse(alignment_service._lock.locked())

    def test_no_downloads_even_when_sentence_service_allows_them(self):
        with patch.object(settings, "translation_alignment_local_files_only", False), \
             patch.object(lookup_service, "embedding_session") as session:
            value = self.post(mode="alignment").json()
        self.assertEqual(value["reason"], "local_model_required")
        session.assert_not_called()

    def test_sentence_and_word_analysis_share_one_lazy_encoder(self):
        provider = self.hand_encoder()
        translation = assemble("手を上げた。", "ja", "ru", "madlad", "test",
                               [(SourceSpan("手を上げた。", 0, 6), "Он поднял руку.")])
        with patch.multiple(alignment_service, _provider=None, _aligner=None), \
             patch.object(alignment_service, "LabseEmbeddingProvider", return_value=provider) as factory:
            self.assertIsNotNone(alignment_service.try_alignment(translation))
            self.assertEqual(self.post(mode="alignment").json()["status"], "suggested")
            factory.assert_called_once()
            self.assertTrue(factory.call_args.kwargs["local_files_only"])

    def test_korean_word_selection_uses_existing_korean_analyzer(self):
        response = self.post(lang="ko", text="손을 들었다.", source_end=2,
                             target_lang="en", translation="Raise your hand.")
        self.assertEqual(response.status_code, 200, response.text)
        value = response.json()
        self.assertEqual(value["context"]["occurrence"]["token"]["l"], "손")
        self.assertEqual(value["lexical"]["status"], "suggested")
