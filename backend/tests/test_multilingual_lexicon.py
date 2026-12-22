"""Native dictionary schema, import and compatibility with the legacy readers."""
from copy import deepcopy
import unittest
from unittest.mock import Mock, patch

from pydantic import ValidationError
from sqlalchemy import JSON, MetaData, create_engine, event, func, select
from sqlalchemy.dialects import postgresql
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Session
from sqlalchemy.schema import CreateTable

from app import kb, nlp
from app.kb.candidates import DictionaryCandidateGenerator
from app.kb.lexicon import native_records
from app.kb.lexicon_import import SnapshotInput, insert_snapshot
from app.kb.lexicon_models import DictionaryDataset, DictionaryLexeme, DictionarySense, DictionaryGloss
from app.kb.models import Enrichment, KanjiEntry
from app.kb.word_meanings import _dictionary, meanings
from app.models import DictEntry
from app.context_lookup_schemas import ContextLookupIn
from app.routers.context_lookup import context_lookup
from app.nlp.wsd.context import build_context, word_occurrences
from app.nlp.wsd.resolver import WordSenseDisambiguator
from app.nlp.dictionary_candidates import lookup_forms

MODELS = (DictionaryDataset, DictionaryLexeme, DictionarySense, DictionaryGloss)


def payload():
    return {
        "dataset": {"key": "test-lexicon", "version": "1", "title": "Synthetic test data",
                    "license_name": "Test fixture only", "attribution": "Yomu test authors",
                    "source_url": "https://example.org/dictionary"},
        "entries": [
            {"external_id": "ja-hand", "lang": "ja", "headword": "手", "reading": "て", "senses": [
                {"pos": "noun", "glosses": [{"lang": "en", "text": "hand"}, {"lang": "en", "text": "arm"},
                                             {"lang": "ru", "text": "рука"}]},
                {"pos": "noun", "glosses": [{"lang": "en", "text": "way"}, {"lang": "ko", "text": "방법"}]},
                {"glosses": [{"lang": "ru", "text": "рука"}]}]},
            {"external_id": "ja-other-reading", "lang": "ja", "headword": "手", "reading": "しゅ", "senses": [
                {"glosses": [{"lang": "ru", "text": "другая форма"}]}]},
            {"external_id": "en-book", "lang": "en", "headword": "book", "senses": [
                {"pos": "noun", "glosses": [{"lang": "ru", "text": "книга"}, {"lang": "ja", "text": "本"}]},
                {"pos": "verb", "glosses": [{"lang": "ru", "text": "бронировать"}]}]},
            {"external_id": "ru-book", "lang": "ru", "headword": "книга", "senses": [
                {"glosses": [{"lang": "en", "text": "book"}, {"lang": "ja", "text": "本"}, {"lang": "ko", "text": "책"}]}]},
            {"external_id": "ko-book", "lang": "ko", "headword": "책", "senses": [
                {"glosses": [{"lang": "ru", "text": "книга"}]}]},
            {"external_id": "ko-other", "lang": "ko", "headword": "手", "senses": [
                {"glosses": [{"lang": "ru", "text": "другой исходный язык"}]}]},
        ],
    }


class LexiconTests(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine("sqlite://")
        @event.listens_for(self.engine, "connect")
        def enable_foreign_keys(connection, _):
            connection.execute("PRAGMA foreign_keys=ON")
        metadata = MetaData()
        for model in (*MODELS, DictEntry, Enrichment, KanjiEntry):
            table = model.__table__.to_metadata(metadata)
            for column in table.columns:
                if isinstance(column.type, JSONB):
                    column.type = JSON()
        metadata.create_all(self.engine)
        self.db = Session(self.engine)
        self.addCleanup(self.engine.dispose)
        self.addCleanup(self.db.close)

    def load(self, raw=None):
        snapshot = SnapshotInput.model_validate(raw or payload())
        result = insert_snapshot(self.db, snapshot)
        self.db.commit()
        return result

    def count(self, model):
        return self.db.scalar(select(func.count()).select_from(model))

    def russian_snapshot(self, *entries):
        raw = payload()
        raw["dataset"]["key"] = "wikdict-ru-en"
        raw["entries"] = [
            {"external_id": f"ru-{i}", "lang": "ru", "headword": headword,
             "senses": [{"pos": pos, "glosses": [{"lang": "en", "text": gloss}]}]}
            for i, (headword, gloss, pos) in enumerate(entries)
        ]
        self.load(raw)

    def test_selected_language_uses_native_dictionary_and_labels_alternatives(self):
        self.load()
        mt = Mock(side_effect=AssertionError("No machine translation expected"))
        cases = [
            ("ja", "en", {"s": "手", "l": "手", "r": "て", "p": "名詞"}, "hand; arm"),
            ("ja", "ru", {"s": "手", "l": "手", "r": "て", "p": "名詞"}, "рука"),
            ("en", "ja", {"s": "books", "l": "book", "p": "NOUN"}, "本"),
            ("ru", "ja", {"s": "книгу", "l": "книга", "p": "NOUN"}, "本"),
            ("ru", "ko", {"s": "книгу", "l": "книга", "p": "NOUN"}, "책"),
            ("ru", "en", {"s": "книгу", "l": "книга", "p": "NOUN"}, "book"),
        ]
        for lang, target, token, expected in cases:
            with self.subTest(lang=lang, target=target):
                card = kb.resolve(self.db, lang, token, None, mt, target_lang=target)
                self.assertEqual((card["source_lang"], card["target_lang"], card["translation_lang"]),
                                 (lang, target, target))
                self.assertEqual(card["source"], "dictionary")
                self.assertIn(expected, card["translation"])
                self.assertTrue(all(g["lang"] not in (lang, target) for g in card["supplemental_glosses"]))
                self.assertNotIn("другая форма", str(card))
        mt.assert_not_called()

    def test_missing_target_uses_direct_mt_not_another_dictionary_language(self):
        self.load()
        token = {"s": "책", "l": "책", "p": "NNG"}
        self.db.add(Enrichment(kind="word", lang="ko", key="책", ru=["книга"], status="reviewed"))
        self.db.commit()
        mt = Mock(return_value=("book", "madlad"))
        card = kb.resolve(self.db, "ko", token, None, mt, target_lang="en")
        self.assertEqual((card["translation"], card["translation_lang"], card["source"]), ("book", "en", "mt:madlad"))
        self.assertEqual(card["supplemental_glosses"], [
            {"lang": "ru", "values": ["книга"], "dataset_keys": ["test-lexicon"]}])
        mt.assert_called_once_with("책", None)
        mt.return_value = ("книга", "madlad")
        card = kb.resolve(self.db, "ko", token, None, mt, target_lang="en")
        self.assertIsNone(card["translation"])
        self.assertIsNone(card["translation_lang"])
        self.assertEqual(card["target_lang"], "en")
        self.assertIn("Перевод не получен", card["notice"])
        self.assertEqual(card["supplemental_glosses"][0]["lang"], "ru")

    def test_legacy_reading_and_target_language(self):
        token = {"s": "手", "l": "手", "r": "て", "p": "名詞"}
        self.db.add_all([
            DictEntry(lang="ja", headword="手", reading="て", glosses={"en": ["hand"], "ru": ["рука"]}, level="N5"),
            DictEntry(lang="ja", headword="手", reading="しゅ", glosses={"en": ["wrong"], "ru": ["другая форма"]}, level="N3"),
        ])
        self.db.commit()
        mt = Mock()
        card = kb.resolve(self.db, "ja", token, None, mt, target_lang="en")
        self.assertEqual((card["translation"], card["translation_lang"], card["level"]), ("hand", "en", "N5"))
        self.assertEqual(card["supplemental_glosses"][0]["values"], ["рука"])
        self.assertNotIn("wrong", str(card))
        mt.assert_not_called()

    def test_russian_spelling_fallback_reaches_card_and_context(self):
        self.russian_snapshot(("ребено́к", "child", "n"),
                              ("ребено́к", "give birth", "v"))
        text = "Дети читают."
        occurrences = word_occurrences(text, nlp.analyze("ru", text))
        token = occurrences[0].token
        self.assertEqual(token["l"], "ребёнок")
        # Existing exact queries remain exact.
        self.assertEqual(native_records(self.db, "ru", ["ребёнок", "ребенок", "ребе́нок"]), [])
        cs = DictionaryCandidateGenerator(self.db).generate("ru", token)
        candidate, = cs
        self.assertEqual((candidate.headword, candidate.form_match, candidate.gloss),
                         ("ребено́к", "lemma_yo_variant", "child"))
        mt = Mock(side_effect=AssertionError("no MT"))
        card = kb.resolve(self.db, "ru", token, None, mt)
        self.assertEqual(card["translation"], "child")
        self.assertIn("варианту написания", card["notice"])
        self.assertEqual(card["entries"][0]["headword"], candidate.headword)
        ctx = build_context(text, "ru", occurrences, 0,
                            translation="The children read.", target_lang="en")
        result = WordSenseDisambiguator().resolve(ctx, cs)
        self.assertEqual(result.status, "suggested")
        self.assertEqual(result.assessments[0].matches[0].target_text, "children")
        body = ContextLookupIn(lang="ru", text=text, source_start=0, source_end=4,
                               target_lang="en", translation="The children read.")
        output = context_lookup(body, db=self.db, user=Mock()).model_dump(mode="json")
        self.assertEqual(output["status"], "suggested")
        self.assertEqual(output["lexical"]["assessments"][0]["candidate"]["form_match"], "lemma_yo_variant")
        mt.assert_not_called()

    def test_russian_spelling_tier_priority_and_homonym_preservation(self):
        self.russian_snapshot(("ребёнок", "child", "n"), ("ребено́к", "other", "n"),
                              ("ребё́нок", "infant", "n"), ("ёлка", "wrong POS", "v"),
                              ("ё́лка", "fir tree", "n"), ("елка", "other tree", "n"),
                              ("за́мок", "castle", "n"), ("замо́к", "lock", "n"),
                              ("всё", "everything", "pronoun"))
        generator = DictionaryCandidateGenerator(self.db)
        def find(lemma):
            return generator.generate("ru", {"s": lemma, "l": lemma, "p": "NOUN"})
        self.assertEqual([(c.headword, c.form_match) for c in find("ребёнок")],
                         [("ребёнок", "lemma_and_surface")])
        self.assertEqual([(c.headword, c.form_match) for c in find("ёлка")],
                         [("ё́лка", "lemma_stress_variant")])
        self.assertEqual({(c.headword, c.gloss) for c in find("замок")},
                         {("за́мок", "castle"), ("замо́к", "lock")})
        self.assertEqual([c.gloss for c in find("за́мок")], ["castle"])
        self.assertEqual(find("все"), [])
        self.assertEqual(find("несуществующее"), [])

    def test_russian_spelling_keys_bounded_and_native_only(self):
        token = {"s": "Дети", "l": "ребёнок", "p": "NOUN"}
        self.assertEqual(lookup_forms(token, "en"), lookup_forms(token))
        forms = lookup_forms(token, "ru")
        self.assertEqual(forms["ребе\u0341нок"], "lemma_yo_variant")
        self.assertEqual(forms["ребё́нок"], "lemma_stress_variant")
        self.assertNotIn("всё", lookup_forms({"s": "все"}, "ru"))
        self.assertNotIn("Де́ти", forms)
        self.assertLessEqual(len(forms), 44)
        for lemma in ("а" * 11, "б" * 33, "два слова"):
            self.assertEqual(lookup_forms({"s": lemma}, "ru"), {lemma: "lemma_and_surface"})
        self.db.add(DictEntry(lang="ru", headword="ребено́к", glosses={"en": ["child"]}))
        self.load()
        self.assertEqual(DictionaryCandidateGenerator(self.db).generate("ru", token), [])

    def test_import_preserves_multilingual_sense_and_ids(self):
        result = self.load()
        self.assertEqual(result, {"dataset": "test-lexicon", "version": "1", "lexemes": 6, "senses": 9, "glosses": 15})
        dataset = self.db.scalar(select(DictionaryDataset))
        self.assertEqual(dataset.license_name, "Test fixture only")
        self.assertEqual(dataset.source_url, "https://example.org/dictionary")
        rows = native_records(self.db, "ja", ["手"])
        self.assertEqual(len(rows), 4)
        self.assertEqual(rows[0].glosses, {"en": ["hand; arm"], "ru": ["рука"]})
        self.assertEqual(rows[1].glosses, {"en": ["way"], "ko": ["방법"]})
        self.assertNotEqual(rows[0].sense_id, rows[1].sense_id)
        self.assertEqual(len(rows[0].gloss_ids["en"]), 2)
        self.assertEqual(len(set(rows[0].gloss_ids["en"])), 2)
        candidates = DictionaryCandidateGenerator(self.db).generate("ja", {"s": "手", "r": "て"})
        ru = next(c for c in candidates if c.gloss == "рука")
        self.assertEqual(len(ru.origins), 2)  # same string, distinct real senses
        self.assertEqual(len({o.sense_id for o in ru.origins}), 2)
        self.assertTrue(all(o.source == "lexicon" and o.dataset_key == "test-lexicon" for o in ru.origins))
        self.assertNotIn("другой исходный язык", [c.gloss for c in candidates])
        self.assertEqual(next(c for c in candidates if c.gloss == "другая форма").reading_match, "mismatch")

    def test_legacy_and_native_coexist_no_fabricated_alignment(self):
        self.db.add(DictEntry(lang="ja", headword="手", reading="て", glosses={"en": ["way"], "ru": ["рука", "метод"]}))
        self.db.add(Enrichment(kind="word", lang="ja", key="手", reading="て", ru=["рука"], status="reviewed"))
        self.load()
        candidates = DictionaryCandidateGenerator(self.db).generate("ja", {"s": "手", "r": "て"})
        hand = next(c for c in candidates if c.gloss == "рука")
        self.assertEqual({o.source for o in hand.origins}, {"dictionary", "enrichment", "lexicon"})
        self.assertTrue(all(o.sense_id is None and not o.gloss_ids for o in hand.origins if o.source != "lexicon"))
        way = next(c for c in candidates if c.gloss == "way")
        self.assertEqual(len(way.origins), 2)
        self.assertEqual({o.source for o in way.origins}, {"dictionary", "lexicon"})
        self.assertEqual(self.count(DictEntry), 1)
        self.assertEqual(self.count(Enrichment), 1)
        self.assertEqual(_dictionary(candidates, "ko"), ("방법", "dictionary"))

    def test_reader_and_wsd_receive_normalized_data_without_mt(self):
        self.load()
        mt = Mock(side_effect=AssertionError("No machine translation expected"))
        for lang, token, expected in (
            ("en", {"s": "books", "l": "book", "p": "NOUN"}, "книга"),
            ("ru", {"s": "книгу", "l": "книга", "p": "NOUN"}, "book"),
            ("ko", {"s": "책", "l": "책", "p": "NNG"}, "книга"),
            ("ja", {"s": "手", "l": "手", "r": "て", "p": "名詞"}, "рука"),
        ):
            with self.subTest(lang=lang):
                card = kb.resolve(self.db, lang, token, None, mt)
                self.assertIn(expected, card["translation"])
                self.assertEqual(card["source"], "dictionary")
                self.assertEqual(card["trust"], "dictionary")
                self.assertTrue(card["entries"][0]["sense_id"])
        self.assertNotIn("другая форма", card["translation"])
        with patch("app.kb.word_meanings.get_translator") as factory:
            value = meanings(self.db, "ru", "Книга.", "ja", "本。", None, 0)
            self.assertEqual(value["words"][0]["text"], "本")
            self.assertEqual(value["words"][0]["kind"], "dictionary")
            factory.assert_not_called()
        text = "手を上げた。"
        occurrences = word_occurrences(text, nlp.analyze("ja", text))
        ctx = build_context(text, "ja", occurrences, 0, translation="Он поднял руку.", target_lang="ru")
        choices = DictionaryCandidateGenerator(self.db).generate("ja", occurrences[0].token)
        result = WordSenseDisambiguator().resolve(ctx, choices)
        self.assertEqual(result.status, "suggested")
        self.assertEqual(result.assessments[result.suggested_index].candidate.gloss, "рука")
        # WSD selects a gloss, not one of its two original senses.
        self.assertEqual(len(result.assessments[result.suggested_index].candidate.origins), 2)
        mt.assert_not_called()

    def test_context_api_schema_serializes_source_sense_and_gloss_ids(self):
        self.load()
        body = ContextLookupIn(lang="ja", text="手を上げた。", source_start=0, source_end=1,
                               target_lang="ru", translation="Он поднял руку.")
        output = context_lookup(body, db=self.db, user=Mock()).model_dump(mode="json")
        self.assertEqual(output["status"], "suggested")
        assessment = output["lexical"]["assessments"][output["lexical"]["suggested_index"]]
        origins = assessment["candidate"]["origins"]
        self.assertEqual({o["sense_position"] for o in origins}, {0, 2})
        self.assertEqual({o["external_id"] for o in origins}, {"ja-hand"})
        self.assertTrue(all(o["dataset_key"] == "test-lexicon" and o["gloss_ids"] for o in origins))

    def test_wikdict_mixed_gloss_guard_in_card_paragraph_and_context_api(self):
        raw = payload()
        raw["dataset"]["key"] = "wikdict-en-ru"
        raw["entries"] = [{"external_id": "book-n", "lang": "en", "headword": "book",
                           "senses": [{"pos": "n", "glosses": [
                               {"lang": "ru", "text": "кни́га"}, {"lang": "ru", "text": "заброни́ровать"}]}]}]
        self.load(raw)
        token = {"s": "book", "l": "book", "p": "NOUN"}
        card = kb.resolve(self.db, "en", token, None, Mock(side_effect=AssertionError("no MT")))
        self.assertEqual(card["translation"], "кни́га")
        self.assertEqual(card["entries"][0]["ru"], ["кни́га; заброни́ровать"])
        self.assertEqual(card["entries"][0]["excluded_alternatives"], ["заброни́ровать"])
        body = ContextLookupIn(lang="en", text="I read a book.", source_start=9, source_end=13,
                               target_lang="ru", translation="Я забронировал комнату.")
        output = context_lookup(body, db=self.db, user=Mock()).model_dump(mode="json")
        self.assertEqual(output["status"], "unresolved")
        row, = output["lexical"]["assessments"]
        self.assertEqual(row["excluded_alternatives"], ["заброни́ровать"])
        self.assertEqual(row["candidate"]["gloss"], "кни́га; заброни́ровать")
        with patch("app.kb.word_meanings._fill_missing"):
            paragraph = meanings(self.db, "en", "I read a book.", "ru", "Я забронировал комнату.", None, 0)
        word = next(w for w in paragraph["words"] if w["lemma"] == "book")
        self.assertEqual((word["kind"], word["text"]), ("dictionary", "кни́га"))
        self.assertEqual(self.count(DictionaryGloss), 2)

    def test_native_other_language_does_not_hide_legacy_gloss(self):
        raw = payload()
        raw["entries"] = [{"external_id": "ru-book", "lang": "ru", "headword": "книга", "senses": [
            {"glosses": [{"lang": "ja", "text": "本"}]}]}]
        self.load(raw)
        self.db.add(DictEntry(lang="ru", headword="книга", glosses={"en": ["volume"]}))
        self.db.commit()
        mt = Mock()
        card = kb.resolve(self.db, "ru", {"s": "книгу", "l": "книга"}, None, mt)
        self.assertEqual(card["translation"], "volume")
        self.assertEqual(card["translation_lang"], "en")
        mt.assert_not_called()

    def test_disabled_dataset_ignored_and_legacy_card_unchanged(self):
        raw = payload()
        raw["dataset"]["enabled"] = False
        self.load(raw)
        self.db.add(DictEntry(lang="ru", headword="книга", glosses={"en": ["volume"]}))
        self.db.commit()
        mt = Mock()
        card = kb.resolve(self.db, "ru", {"s": "книгу", "l": "книга"}, None, mt)
        self.assertEqual(card["translation"], "volume")
        self.assertEqual(native_records(self.db, "ru", ["книга"]), [])
        mt.assert_not_called()

    def test_duplicate_revision_rejected_without_overwrite_and_rollback(self):
        self.load()
        with self.assertRaisesRegex(ValueError, "already exists"):
            insert_snapshot(self.db, SnapshotInput.model_validate(payload()))
        self.db.rollback()
        self.assertEqual(self.count(DictionaryDataset), 1)
        self.assertEqual(self.count(DictionaryLexeme), 6)
        raw = payload()
        raw["dataset"]["version"] = "2"
        insert_snapshot(self.db, SnapshotInput.model_validate(raw))
        self.db.rollback()
        self.assertEqual(self.count(DictionaryDataset), 1)
        self.assertEqual(self.count(DictionaryGloss), 15)

    def test_input_rejects_bad_language_empty_gloss_duplicate_ids_and_license(self):
        for field in ("language", "gloss", "id", "license", "extra"):
            raw = deepcopy(payload())
            if field == "language":
                raw["entries"][0]["lang"] = "JA"
            elif field == "gloss":
                raw["entries"][0]["senses"][0]["glosses"][0]["text"] = "  "
            elif field == "id":
                raw["entries"][1]["external_id"] = raw["entries"][0]["external_id"]
            elif field == "license":
                del raw["dataset"]["license_name"]
            else:
                raw["dataset"]["unexpected"] = True
            with self.subTest(field=field), self.assertRaises(ValidationError):
                SnapshotInput.model_validate(raw)
        self.assertEqual(self.count(DictionaryDataset), 0)

    def test_postgresql_ddl_and_cascades_do_not_touch_legacy(self):
        for model in MODELS:
            ddl = str(CreateTable(model.__table__).compile(dialect=postgresql.dialect()))
            self.assertIn(model.__tablename__, ddl)
        self.load()
        self.db.add(DictEntry(lang="ru", headword="книга", glosses={"en": ["volume"]}))
        self.db.commit()
        self.db.delete(self.db.scalar(select(DictionaryDataset)))
        self.db.commit()
        for model in MODELS:
            self.assertEqual(self.count(model), 0)
        self.assertEqual(self.count(DictEntry), 1)
