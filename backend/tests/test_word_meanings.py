"""Meaning pages with real tokenization, dictionary/WSD logic and mocked MT."""
from contextlib import nullcontext
from types import SimpleNamespace
import sys
import unittest
from unittest.mock import Mock, patch

from fastapi.testclient import TestClient
from pydantic import ValidationError

from app.config import settings
from app.db import get_db
from app.kb import word_meanings as service
from app.main import app
from app.nlp.dictionary_candidates import LexicalRecord, build_candidates
from app.providers import FallbackTranslator
from app.providers.madlad import MadladTranslator
from app.providers.concurrency import InferenceBusy
from app.providers.word_batch import clean_gloss
from app.routers.dictionary import WordMeaningsIn
from app.security import create_token


class WordMeaningsTests(unittest.TestCase):
    def setUp(self):
        self.db = Mock()
        self.db.execute.return_value.all.return_value = []
        self.db.scalars.return_value.all.return_value = []
        self.db.execute.return_value.mappings.return_value.all.return_value = []
        self.config = patch.multiple(settings, translation_provider="madlad", translation_fallback="", jwt_secret="test-meaning-secret-"*4)
        self.config.start()
        self.addCleanup(self.config.stop)

    def test_dictionary_context_and_grammar_no_model(self):
        def generate(lang, tokens):
            records = [LexicalRecord("dictionary", 1, "雨", "あめ", {"ru": ["дождь"]}),
                       LexicalRecord("dictionary", 2, "雨", "あめ", {"ru": ["осадки"]}),
                       LexicalRecord("dictionary", 3, "降る", "ふる", {"ru": ["идти; падать"]})]
            return [build_candidates(lang, tok, records) for tok in tokens]
        with patch.object(service.DictionaryCandidateGenerator, "generate_many", side_effect=generate), \
                patch.object(service, "get_translator") as factory:
            value = service.meanings(self.db, "ja", "雨が降る。", "ru", "Идёт дождь.", None, 0)
        self.assertEqual(value["total"], 3)
        self.assertEqual(value["words"][0]["kind"], "context")
        self.assertEqual(value["words"][0]["text"].lower(), "дождь")
        self.assertEqual(value["words"][1]["kind"], "grammar")
        self.assertEqual(value["words"][2]["kind"], "context")
        factory.assert_not_called()

    def test_many_sentences_no_false_context_and_target_language(self):
        def generate(lang, tokens):
            records = [LexicalRecord("dictionary",1,"手","て",{"en":["hand","way"],"ru":["рука"]})]
            return [build_candidates(lang, tok, records) for tok in tokens]
        with patch.object(service.DictionaryCandidateGenerator,"generate_many",side_effect=generate), \
                patch.object(service, "get_translator") as factory:
            value = service.meanings(self.db,"ja","手。手。","en","Hand. Way.",None,0)
        self.assertEqual([w["kind"] for w in value["words"]], ["dictionary","dictionary"])
        self.assertTrue(all(w["lang"] == "en" and "рука" not in w["text"] for w in value["words"]))
        factory.assert_not_called()

    def test_bulk_dictionary_reads_and_word_batch_dedup_cache(self):
        translator = Mock()
        translator.translate_word_batch.side_effect = lambda words, lang, *, target_lang: ("madlad", ["book" for _ in words])
        with patch.object(service, "get_translator", return_value=translator):
            value = service.meanings(self.db,"ru","книга книгу книга.","en","A book.",None,0)
        self.assertEqual(self.db.scalars.call_count,2)
        self.assertEqual(self.db.execute.call_count,2)  # one native read, one cache read
        translator.translate_word_batch.assert_called_once_with(["книга"],"ru",target_lang="en")
        self.assertEqual([(w["surface"],w["text"],w["source"]) for w in value["words"]],
                         [("книга","book","madlad"),("книгу","book","madlad"),("книга","book","madlad")])
        self.assertEqual(self.db.merge.call_count,1)
        key = self.db.merge.call_args.args[0].key
        self.db.execute.return_value.all.return_value = [(key,{"text":"book","source":"madlad"})]
        with patch.object(service, "get_translator") as factory:
            value = service.meanings(self.db,"ru","книга.","en","Book.",None,0)
        factory.assert_not_called()
        self.assertEqual(value["words"][0]["text"],"book")
        self.assertNotEqual(service._cache_key("книга","ru","en"),service._cache_key("книга","ru","ja"))

    def test_local_only_and_failure_degrades(self):
        with patch.multiple(settings, translation_provider="claude", translation_fallback=""), \
                patch.object(service,"get_translator") as factory:
            value = service.meanings(self.db,"en","A cat.","ru","Кошка.",None,0)
        factory.assert_not_called()
        self.assertEqual(value["words"][0]["kind"],"grammar")
        self.assertEqual(value["words"][1]["kind"],"unavailable")
        translator = Mock()
        translator.translate_word_batch.side_effect = RuntimeError("model unavailable")
        with patch.object(service,"get_translator",return_value=translator):
            value = service.meanings(self.db,"en","The cat.","ru","Кошка.",None,0)
        self.assertEqual([w["kind"] for w in value["words"]], ["grammar","unavailable"])
        self.db.merge.assert_not_called()
        self.assertIsNone(clean_gloss("cat","cat","ru"))
        self.assertIsNone(clean_gloss("cat","кот кот кот кот кот","ru"))

    def test_busy_slot_abstains_without_waiting(self):
        self.assertTrue(service._BATCH_SLOT.acquire(blocking=False))
        try:
            with patch.object(service,"get_translator") as factory:
                value = service.meanings(self.db,"en","The cat.","ru","Кошка.",None,0)
            factory.assert_not_called()
            self.assertEqual(value["words"][0]["kind"],"grammar")
            self.assertEqual(value["words"][1]["kind"],"unavailable")
            self.assertEqual(value["words"][1]["source"],"busy")
        finally:
            service._BATCH_SLOT.release()

    def test_interactive_contention_keeps_completed_batches(self):
        translator = Mock()
        translator.translate_word_batch.side_effect = [("madlad", ["книга"] * 8), InferenceBusy("busy")]
        missing = {f"word{i}": [{"source": None}] for i in range(10)}
        with patch.object(service, "get_translator", return_value=translator):
            service._fill_missing(self.db, missing, "en", "ru")
        self.assertEqual([v[0]["source"] for v in missing.values()], ["madlad"] * 8 + ["busy"] * 2)
        self.assertEqual(self.db.merge.call_count, 8)
        self.db.commit.assert_called_once()

    def test_bounded_pages_and_partial_model_failure(self):
        # 34 unique lemmas without needing actual dictionary data.
        text = " ".join(["word"+chr(97+i//26)+chr(97+i%26) for i in range(34)])
        # Use exact synthetic tokens to avoid a tokenizer merging unknown words.
        pieces = text.split()
        tokens = [t for i,w in enumerate(pieces) for t in (([{"s":" ","t":"x"}] if i else []) + [
            {"s":w,"l":w,"t":"w","p":"NOUN","m":[]}])]
        translator = Mock()
        translator.translate_word_batch.side_effect = lambda words, lang, *, target_lang: ("madlad", ["слово"] * len(words))
        with patch.object(service.nlp,"analyze",return_value=tokens), \
                patch.object(service,"get_translator",return_value=translator):
            page = service.meanings(self.db,"en",text,"ru","слова",None,0)
            tail = service.meanings(self.db,"en",text,"ru","слова",None,32)
        self.assertEqual((page["total"],page["next_offset"],len(page["words"])), (34,32,32))
        self.assertEqual([w["index"] for w in tail["words"]], [32,33])
        self.assertIsNone(tail["next_offset"])
        self.assertEqual([len(c.args[0]) for c in translator.translate_word_batch.call_args_list],[8,8,8,8,2])

    def test_http_auth_schema_and_result(self):
        app.dependency_overrides[get_db] = lambda: self.db
        self.addCleanup(app.dependency_overrides.pop, get_db)
        client = TestClient(app)
        self.addCleanup(client.close)
        body = {"lang":"en","target_lang":"ru","text":"The book.","translation":"Книга."}
        self.assertEqual(client.post("/api/lookup/meanings",json=body).status_code,401)
        headers={"Authorization":f"Bearer {create_token(1)}"}
        self.db.get.return_value = Mock()
        def generate(lang, tokens):
            records = [LexicalRecord("dictionary", 1, "book", None, {"ru":["книга"]})]
            return [build_candidates(lang, tok, records) for tok in tokens]
        with patch.object(service,"get_translator") as factory, \
                patch.object(service.DictionaryCandidateGenerator,"generate_many",side_effect=generate):
            res=client.post("/api/lookup/meanings",headers=headers,json=body)
        self.assertEqual(res.status_code,200,res.text)
        self.assertEqual(res.json()["words"][0]["kind"],"grammar")
        factory.assert_not_called()
        for overrides in ({"offset":False},{"offset":-1},{"offset":3001},{"target_lang":"en"},{"text":" "},{"translation":" "}):
            with self.subTest(overrides=overrides), self.assertRaises(ValidationError):
                WordMeaningsIn(**{**body,**overrides})


class BatchProviderTests(unittest.TestCase):
    def test_real_provider_batch_paths_use_padding_and_target_codes(self):
        class Batch(dict):
            def to(self, device):
                return self
        for cls in (MadladTranslator,):
            provider = cls()
            provider._tok = Mock()
            provider._tok.return_value=Batch(input_ids=SimpleNamespace(shape=(2,7)),attention_mask=Mock())
            provider._tok.batch_decode.return_value=["本","猫"]
            provider._tok.convert_tokens_to_ids.return_value=42
            provider._model=Mock(device="cpu")
            with patch.dict(sys.modules,{"torch":SimpleNamespace(no_grad=nullcontext)}):
                engine, out=provider.translate_word_batch(["книга","кошка"],"ru",target_lang="ja")
            self.assertEqual(out,["本","猫"])
            self.assertEqual(engine,provider.name)
            args, kw=provider._tok.call_args
            self.assertTrue(kw["padding"])
            self.assertIn("attention_mask",provider._model.generate.call_args.kwargs)
            self.assertEqual(args[0],["<2ja> книга","<2ja> кошка"])

    def test_fallback_local_only_and_size_limit(self):
        primary,fallback=Mock(),Mock()
        primary.name,fallback.name="madlad","future-local"
        primary.translate_word_batch.side_effect=RuntimeError()
        fallback.translate_word_batch.return_value=("future-local",["cat"])
        service=FallbackTranslator(primary,fallback)
        with patch("app.providers.languages.LOCAL_PROVIDERS", frozenset({"madlad", "future-local"})):
            self.assertEqual(service.translate_word_batch(["猫"],"ja",target_lang="en"),("future-local",["cat"]))
        self.assertEqual(service.name, "madlad")
        fallback.name="claude"
        with self.assertRaises(ValueError):
            service.translate_word_batch(["猫"],"ja",target_lang="en")
        for cls in (MadladTranslator,):
            model=cls()
            with patch.object(model,"_load") as load, self.assertRaises(ValueError):
                model.translate_word_batch(["猫"]*9,"ja",target_lang="en")
            load.assert_not_called()
