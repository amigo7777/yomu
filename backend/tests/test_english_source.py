"""English NLP and reader/API integration using the installed local model."""
import unittest
from unittest.mock import Mock, patch

from app import nlp, parsing, kb
from app.config import settings
from app.nlp import levels
from app.nlp.grammar import describe
from app.providers import FallbackTranslator
from app.providers.result import SourceSpan, assemble
from app.routers import books, translate, dictionary
from app.schemas import TranslateIn, VocabIn
from app.routers.dictionary import LookupIn
from app.providers.cache_key import translation_cache_key
from hashlib import sha256
from pydantic import ValidationError


class EnglishSourceTests(unittest.TestCase):
    def test_exact_unicode_and_morphology(self):
        text = "  🐈 The children were reading books. I couldn’t open the door!\n"
        tokens = nlp.analyze("en", text)
        self.assertEqual("".join(t["s"] for t in tokens), text)
        words = {t["s"]: t for t in tokens if t["t"] == "w"}
        self.assertEqual(words["children"]["l"], "child")
        self.assertEqual(words["children"]["p"], "NOUN")
        self.assertIn("множественное число", words["children"]["m"][0]["d"])
        self.assertEqual(words["were"]["l"], "be")
        self.assertEqual(words["reading"]["l"], "read")
        self.assertEqual(words["books"]["l"], "book")
        contraction = words["couldn’t"]
        self.assertEqual("".join(p["f"] for p in contraction["m"]), "couldn’t")
        self.assertEqual(contraction["l"], "couldn't")
        self.assertTrue(all(not w["reading"] and not w["romanization"] for w in describe(tokens)))
        self.assertEqual(nlp.analyze("en", ""), [])
        self.assertEqual("".join(t["s"] for t in nlp.analyze("en", " \t\n ")), " \t\n ")

    def test_import_and_exact_server_sentence_offsets(self):
        text = "Dr. Smith arrived. The children were reading books."
        self.assertEqual(parsing.extract_paragraphs("book.txt", text.encode(), "en"), [text])
        self.assertEqual(parsing.extract_paragraphs("book.txt", "It's a café.".encode("cp1252"), "en"), ["It's a café."])
        p = Mock(idx=0, text=text, tokens=nlp.analyze("en", text))
        db, user = Mock(), Mock(id=1)
        db.get.return_value = Mock(id=1, lang="en", status="ready", owner_id=1)
        db.scalars.return_value = [p]
        row = books.paragraphs(1, db=db, user=user)[0]
        self.assertEqual([s["text"] for s in row["sentences"]], ["Dr. Smith arrived.", "The children were reading books."])
        for s in row["sentences"]:
            self.assertEqual(text[s["start"]:s["end"]], s["text"])

    def test_word_card_reports_morphology_without_invented_level(self):
        db = Mock()
        db.scalars.return_value.all.return_value = []
        db.execute.return_value.mappings.return_value.all.return_value = []
        tok = next(t for t in nlp.analyze("en", "The children play.") if t["s"] == "children")
        mt = Mock(return_value=("ребёнок", "madlad"))
        card = kb.resolve(db, "en", tok, None, mt)
        self.assertEqual(card["lemma"], "child")
        self.assertEqual(card["trust"], "auto")
        self.assertIn("множественное число", card["parts"][0]["label"])
        self.assertIsNone(card["level"])
        mt.assert_called_once_with("child", None)
        tok = next(t for t in nlp.analyze("en", "I couldn't sleep.") if t["s"] == "couldn't")
        kb.resolve(db, "en", tok, None, mt)
        mt.assert_called_with("couldn't", None)
        self.assertEqual(levels.normalize("en", "B2"), "B2")
        self.assertIsNone(levels.normalize("en", "TOPIK2"))
        self.assertIsNone(levels.hardest("en", ["N5", "TOPIK2"]))
        self.assertEqual(VocabIn(lang="en", word="child", surface="children").lang, "en")
        self.assertEqual(LookupIn(lang="en", token=tok).lang, "en")

    def test_translation_api_pairs_cache_and_no_claude(self):
        text = "The children were reading."
        translator = Mock(name="translator")
        translator.name = "madlad"
        translator.translate_detailed.side_effect = lambda text, lang, *, target_lang: assemble(
            text, lang, target_lang, "madlad", "test",
            [(SourceSpan(text, 0, len(text)), {"ru": "Дети читали.", "ja": "子供たちは読んでいた。"}[target_lang])])
        db = Mock()
        db.get.return_value = None
        with patch.multiple(settings, translation_provider="madlad", translation_fallback="nllb"), \
                patch.multiple(translate, get_translator=Mock(return_value=translator),
                               get_explainer=Mock(), word_levels=Mock(return_value={})):
            keys = []
            for target in ("ru", "ja"):
                value = translate.translate(TranslateIn(lang="en", text=text, target_lang=target), db, Mock())
                self.assertEqual((value["source_lang"], value["target_lang"]), ("en", target))
                self.assertIsNone(value["alignment"])
                self.assertIsNone(value["level"])
                self.assertFalse(value["explained"])
                self.assertIn("child", [w["lemma"] for w in value["words"]])
                self.assertEqual(value["grammar_patterns"], [{
                    "id": "en_past_continuous", "pattern": "Past Continuous", "surface": "were reading",
                    "start": 13, "end": 25, "status": "candidate",
                    "meaning": "Форма прошедшего времени. Be + форма на -ing: действие в процессе.",
                }])
                self.assertEqual(value["grammar_offset_encoding"], "unicode_codepoint")
                key = db.merge.call_args.args[0].key
                self.assertEqual(key, sha256((translation_cache_key(text, "en", False, target)
                                              + ":en-nlp-v2:grammar-v1").encode()).hexdigest())
                self.assertNotEqual(key, sha256((translation_cache_key(text, "en", False, target)
                                                + ":en-nlp-v1").encode()).hexdigest())
                keys.append(key)
            self.assertNotEqual(*keys)
            translate.get_explainer.assert_not_called()
        for source,target in (("en", "en"), ("ko", "ja"), ("ja", "ja"), ("ru", "ru")):
            with self.assertRaises(ValidationError):
                TranslateIn(lang=source, text=text, target_lang=target)

    def test_legacy_book_and_word_card_labels_without_reanalysis(self):
        token = {"s": "reading", "t": "w", "l": "read", "p": "VERB", "pl": "глагол", "m": [
            {"f": "reading", "l": "read", "p": "VERB",
             "d": "глагол, настоящее время, причастие, продолженная форма"}]}
        p = Mock(idx=0, text="reading", tokens=[token])
        db, user = Mock(), Mock(id=1)
        db.get.return_value = Mock(id=1, lang="en", status="ready", owner_id=1)
        db.scalars.return_value = [p]
        with patch("app.nlp.en._pipeline", side_effect=AssertionError("Must not load model")):
            row = books.paragraphs(1, db=db, user=user)[0]
            self.assertEqual(row["tokens"][0]["m"][0]["d"], "глагол, форма на -ing")
            with patch.object(dictionary.kb, "resolve", return_value={}) as resolve:
                dictionary.lookup(LookupIn(lang="en", token=token), db, user)
                self.assertEqual(resolve.call_args.args[2]["m"][0]["d"], "глагол, форма на -ing")
        self.assertIn("настоящее время", token["m"][0]["d"])  # no in-place DB mutation
        db.commit.assert_not_called()

    def test_new_pairs_reject_remote_provider_before_translation(self):
        primary, fallback = Mock(), Mock()
        primary.name, fallback.name = "madlad", "claude"
        service = FallbackTranslator(primary, fallback)
        for target in ("ru", "ja"):
            with self.assertRaises(ValueError):
                service.translate_detailed("Hello.", "en", target_lang=target)
        with self.assertRaises(ValueError):
            service.translate_word("hello", "en")
        primary.translate_detailed.assert_not_called()
        fallback.translate_detailed.assert_not_called()
        primary.translate_word.assert_not_called()
        fallback.translate_word.assert_not_called()
