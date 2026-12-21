"""Russian-source contracts with real morphology and mocked MT."""
import hashlib
import unittest
from unittest.mock import Mock, patch

from pydantic import ValidationError

from app import kb, nlp, parsing
from app.config import settings
from app.context_lookup_schemas import ContextLookupIn
from app.nlp import levels
from app.providers import FallbackTranslator
from app.providers.cache_key import translation_cache_key
from app.providers.result import SourceSpan, assemble
from app.routers import books, dictionary, translate
from app.schemas import TranslateIn, VocabIn


class RussianSourceTests(unittest.TestCase):
    def test_dictionary_morphology_and_exact_unicode(self):
        text = "Дети читали интересную книгу.\nЁж 🐈 по-русски, 3,14, Yomu!"
        tokens = nlp.analyze("ru", text)
        self.assertEqual("".join(t["s"] for t in tokens), text)
        words = {t["s"]: t for t in tokens if t["t"] == "w"}
        for surface, lemma, feature in (
            ("Дети", "ребёнок", "множественное число"),
            ("читали", "читать", "прошедшее время"),
            ("интересную", "интересный", "женский род"),
            ("книгу", "книга", "винительный падеж"),
            ("Ёж", "ёж", "единственное число"),
        ):
            with self.subTest(surface=surface):
                self.assertEqual(words[surface]["l"], lemma)
                self.assertIn(feature, words[surface]["m"][0]["d"])
        self.assertIn("по-русски", words)
        self.assertEqual(words["3,14"]["p"], "NUMR")
        self.assertEqual(words["Yomu"]["p"], "X")
        for t in words.values():
            self.assertEqual((t["r"], t["ro"], t["m"][0]["f"]), ("", "", t["s"]))
        self.assertEqual(nlp.analyze("ru", ""), [])

    def test_import_and_server_sentence_metadata(self):
        text = "г. Москва. Дети читали книгу."
        for encoding in ("utf-8", "cp1251"):
            self.assertEqual(parsing.extract_paragraphs("book.txt", text.encode(encoding), "ru"), [text])
        tokens = nlp.analyze("ru", text)
        p = Mock(idx=0, text=text, tokens=tokens)
        db, user = Mock(), Mock(id=1)
        db.get.return_value = Mock(id=1, lang="ru", status="ready", owner_id=1)
        db.scalars.return_value = [p]
        row = books.paragraphs(1, db=db, user=user)[0]
        self.assertEqual(row["tokens"], tokens)
        self.assertEqual([s["text"] for s in row["sentences"]], ["г. Москва.", "Дети читали книгу."])
        self.assertTrue(all(text[s["start"]:s["end"]] == s["text"] for s in row["sentences"]))
        db.commit.assert_not_called()

    def test_request_defaults_pairs_cache_and_no_external_explainer(self):
        text = "Дети читали книгу."
        self.assertEqual(TranslateIn(lang="ru", text=text).target_lang, "en")
        for target in ("ru", "fr"):
            with self.assertRaises(ValidationError):
                TranslateIn(lang="ru", text=text, target_lang=target)
        translator = Mock()
        translator.name = "madlad"
        outputs = {"en": "The children were reading a book.", "ja": "子供たちは本を読んでいた。", "ko": "아이들은 책을 읽고 있었다."}
        translator.translate_detailed.side_effect = lambda text, lang, *, target_lang: assemble(
            text, lang, target_lang, "madlad", "test",
            [(SourceSpan(text, 0, len(text)), outputs[target_lang])])
        db = Mock()
        db.get.return_value = None
        with patch.multiple(settings, translation_provider="madlad", translation_fallback="nllb"), \
                patch.multiple(translate, get_translator=Mock(return_value=translator),
                               get_explainer=Mock(), word_levels=Mock()):
            keys = set()
            for target, output in outputs.items():
                val = translate.translate(TranslateIn(lang="ru", text=text, target_lang=target), db, Mock())
                self.assertEqual((val["source_lang"], val["target_lang"], val["translation"]), ("ru", target, output))
                self.assertFalse(val["explained"])
                self.assertIsNone(val["alignment"])
                self.assertIsNone(val["level"])
                self.assertEqual(val["grammar_offset_encoding"], "unicode_codepoint")
                self.assertTrue(any(g["id"] == "ru_subject_verb_agreement" and g["surface"] == "Дети читали"
                                    for g in val["grammar_patterns"]))
                self.assertTrue(all(text[g["start"]:g["end"]] == g["surface"] for g in val["grammar_patterns"]))
                self.assertIn("читать", [w["lemma"] for w in val["words"]])
                key = db.merge.call_args.args[0].key
                self.assertEqual(key, hashlib.sha256((translation_cache_key(text, "ru", False, target) + ":ru-nlp-v2:grammar-v1").encode()).hexdigest())
                keys.add(key)
            self.assertEqual(len(keys), 3)
            translate.get_explainer.assert_not_called()
            translate.word_levels.assert_not_called()

    def test_word_card_english_only_and_vocabulary(self):
        token = nlp.analyze("ru", "книгу")[0]
        db = Mock()
        mt = Mock(return_value=("book", "madlad"))
        db.scalars.return_value.all.return_value = [Mock(glosses={"ru": ["книга"]})]
        db.execute.return_value.mappings.return_value.all.return_value = []
        card = kb.resolve(db, "ru", token, None, mt)
        self.assertEqual((card["lemma"], card["translation"], card["translation_lang"]), ("книга", "book", "en"))
        self.assertEqual(card["trust"], "auto")
        self.assertIn("винительный падеж", card["parts"][0]["label"])
        self.assertIsNone(card["level"])
        mt.assert_called_once_with("книга", None)
        db.scalars.return_value.all.return_value = [Mock(glosses={"ru": ["книга"], "en": ["book", "volume"]})]
        mt.reset_mock()
        card = kb.resolve(db, "ru", token, None, mt)
        self.assertEqual(card["translation"], "book; volume")
        self.assertEqual(card["trust"], "dictionary")
        mt.assert_not_called()
        self.assertEqual(VocabIn(lang="ru", word="книга", surface="книгу").lang, "ru")
        self.assertIsNone(levels.normalize("ru", "N5"))
        self.assertIsNone(levels.hardest("ru", ["B1"]))

    def test_lookup_local_only_and_cache_provenance(self):
        token = nlp.analyze("ru", "книгу")[0]
        db = Mock()
        db.scalars.return_value.all.return_value = []
        db.execute.return_value.mappings.return_value.all.return_value = []
        db.get.return_value = None
        translator = Mock()
        translator.name = "nllb"
        translator.translate_word.return_value = "book"
        with patch.multiple(settings, translation_provider="madlad", translation_fallback="nllb"), \
                patch.object(dictionary, "get_translator", return_value=translator):
            card = dictionary.lookup(dictionary.LookupIn(lang="ru", token=token), db, Mock())
            self.assertEqual(card["translation"], "book")
            self.assertEqual(card["source"], "mt:nllb")
            translator.translate_word.assert_called_once_with("книга", "ru", None, target_lang="en")
        with patch.multiple(settings, translation_provider="madlad", translation_fallback="claude"), \
                patch.object(dictionary, "get_translator") as factory:
            card = dictionary.lookup(dictionary.LookupIn(lang="ru", token=token), db, Mock())
            self.assertIsNone(card["translation"])
            factory.assert_not_called()
        primary, fallback = Mock(), Mock()
        primary.name, fallback.name = "madlad", "claude"
        service = FallbackTranslator(primary, fallback)
        for t in ("en", "ja", "ko"):
            with self.assertRaises(ValueError):
                service.translate_detailed("Книга.", "ru", target_lang=t)
        with self.assertRaises(ValueError):
            service.translate_word("книга", "ru")
        primary.translate_word.assert_not_called()
        fallback.translate_word.assert_not_called()

    def test_context_schema_russian_source(self):
        args = dict(lang="ru", text="Кошка спит.", source_start=0, source_end=5,
                    translation="The cat sleeps.")
        self.assertEqual(ContextLookupIn(**args).target_lang, "en")
        for target in ("ja", "ko", "ru"):
            with self.assertRaises(ValidationError):
                ContextLookupIn(**args, target_lang=target)
