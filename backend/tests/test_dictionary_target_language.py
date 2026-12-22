"""Stage 7.6: API defaults, pair isolation and explicit provenance."""
import unittest
from unittest.mock import Mock, patch

from pydantic import ValidationError

from app import kb
from app.config import settings
from app.providers import FallbackTranslator
from app.providers.languages import SUPPORTED_TRANSLATION_PAIRS
from app.routers import dictionary


def empty_db():
    db = Mock()
    db.scalars.return_value.all.return_value = []
    db.execute.return_value.mappings.return_value.all.return_value = []
    db.get.return_value = None
    return db


class DictionaryLanguageTests(unittest.TestCase):
    def test_all_pairs_and_legacy_defaults(self):
        tok = {"s": "x"}
        for lang, target in SUPPORTED_TRANSLATION_PAIRS:
            self.assertEqual(dictionary.LookupIn(lang=lang, token=tok, target_lang=target).target_lang, target)
        for lang, target in (("ja", "ru"), ("ko", "ru"), ("en", "ru"), ("ru", "en")):
            self.assertEqual(dictionary.LookupIn(lang=lang, token=tok).target_lang, target)
        for lang, target in (("ja", "ja"), ("ko", "ja"), ("en", "ko"), ("ru", "ru"), ("ru", "fr")):
            with self.assertRaises(ValidationError):
                dictionary.LookupIn(lang=lang, token=tok, target_lang=target)

    def test_cache_identity_and_actual_provider(self):
        db = empty_db()
        tok = {"s": "книгу", "l": "книга", "p": "NOUN"}
        translator = Mock()
        translator.name = "nllb"
        translator.translate_word.side_effect = lambda word, lang, context, target_lang: {
            "en": "book", "ja": "本", "ko": "책"}[target_lang]
        keys = set()
        with patch.multiple(settings, translation_provider="madlad", translation_fallback="nllb"), \
                patch.object(dictionary, "get_translator", return_value=translator):
            for target, want in (("en", "book"), ("ja", "本"), ("ko", "책")):
                req = dictionary.LookupIn(lang="ru", token=tok, target_lang=target)
                card = dictionary.lookup(req, db, Mock())
                self.assertEqual((card["translation"], card["translation_lang"], card["source"]),
                                 (want, target, "mt:nllb"))
                row = db.merge.call_args.args[0]
                keys.add(row.key)
                self.assertEqual(row.value, {"v": want, "source": "nllb"})
                translator.translate_word.assert_called_with("книга", "ru", None, target_lang=target)
                db.get.return_value = row
                before = translator.translate_word.call_count
                self.assertEqual(dictionary.lookup(req, db, Mock())["source"], "mt:nllb")
                self.assertEqual(translator.translate_word.call_count, before)
                db.get.return_value = None
            self.assertEqual(len(keys), 3)
            db.merge.reset_mock()
            translator.translate_word.side_effect = None
            translator.translate_word.return_value = "book"
            card = dictionary.lookup(dictionary.LookupIn(lang="ru", token=tok, target_lang="ja"), db, Mock())
            self.assertIsNone(card["translation"])
            db.merge.assert_not_called()

    def test_new_pairs_never_call_remote_provider(self):
        db = empty_db()
        with patch.multiple(settings, translation_provider="madlad", translation_fallback="claude"), \
                patch.object(dictionary, "get_translator") as factory:
            card = dictionary.lookup(dictionary.LookupIn(lang="ja", token={"s": "ねこ"}, target_lang="en"), db, Mock())
        self.assertIsNone(card["translation"])
        self.assertEqual(card["target_lang"], "en")
        factory.assert_not_called()

    def test_fallback_source_does_not_depend_on_shared_name(self):
        primary, fallback = Mock(), Mock()
        primary.name, fallback.name = "madlad", "nllb"
        primary.translate_word.side_effect = RuntimeError("failed")
        fallback.translate_word.return_value = "book"
        service = FallbackTranslator(primary, fallback)
        with patch.multiple(settings, translation_provider="madlad", translation_fallback="nllb"), \
                patch.object(dictionary, "get_translator", return_value=service):
            card = dictionary.lookup(dictionary.LookupIn(lang="ja", token={"s": "ほん"}, target_lang="en"),
                                     empty_db(), Mock())
        self.assertEqual((card["translation"], card["source"]), ("book", "mt:nllb"))
        self.assertEqual(service.name, "madlad")
        fallback.translate_word.assert_called_once_with("ほん", "ja", None, target_lang="en")

    def test_grammar_and_name_are_not_lexical_translations(self):
        mt = Mock()
        db = empty_db()
        card = kb.resolve(db, "en", {"s": "The", "l": "the", "p": "DET"}, None, mt, target_lang="ja")
        self.assertEqual((card["kind"], card["target_lang"], card["translation_lang"]), ("grammar", "ja", None))
        card = kb.resolve(db, "ko", {"s": "라쇼몬", "l": "라쇼몬", "p": "NNP", "n": "proper"}, None, mt, target_lang="en")
        self.assertEqual((card["kind"], card["target_lang"], card["translation_lang"], card["translation"]),
                         ("name", "en", "ru", "Расёмон"))
        mt.assert_not_called()
