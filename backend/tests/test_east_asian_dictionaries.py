"""Integration tests for the supplemental Japanese and official Korean lexicons."""
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch
from zipfile import ZipFile

from sqlalchemy import JSON, MetaData, create_engine, event, func, select
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Session

from app import kb, nlp
from app.kb.candidates import DictionaryCandidateGenerator
from app.kb.krdict import import_krdict
from app.kb.lexicon import native_card
from app.kb.lexicon_models import DictionaryDataset, DictionaryGloss, DictionaryLexeme, DictionarySense
from app.kb.models import Enrichment, KanjiEntry
from app.kb.wikdict import import_wikdict
from app.kb.word_meanings import _dictionary, meanings
from app.models import DictEntry
from tests.test_wikdict import entry, tei


def feat(att, val):
    return f'<feat att="{att}" val="{val}" />'


def equivalent(lang, word):
    return f'<Equivalent>{feat("language", lang)}{feat("lemma", word)}{feat("definition", "definition only")}</Equivalent>'


def word(id_, head, pos="명사", band="초급", unit="단어", translations=None):
    if translations is None:
        translations = [[("러시아어", "школа"), ("영어", "school")]]
    senses = "".join(
        f'<Sense att="id" val="{i}">{feat("definition", "뜻")}' +
        "".join(equivalent(lang, text) for lang, text in equivalents) + "</Sense>"
        for i, equivalents in enumerate(translations, 1)
    )
    return (f'<LexicalEntry att="id" val="{id_}">{feat("lexicalUnit", unit)}'
            f'{feat("partOfSpeech", pos)}{feat("vocabularyLevel", band)}'
            f'<Lemma>{feat("writtenForm", head)}</Lemma>'
            f'<WordForm>{feat("type", "발음")}{feat("pronunciation", head)}'
            f'{feat("sound", "https://example.net/audio.wav")}</WordForm>{senses}</LexicalEntry>')


def xml(words, date="2026/12/19 12:00:00", source="kor"):
    return ('<?xml version="1.0" encoding="UTF-8"?>'
            '<!DOCTYPE LexicalResource SYSTEM "https://example.invalid/never-load.dtd">'
            '<LexicalResource dtdVersion="16"><GlobalInformation>'
            + feat("label", "한국어기초사전 - 국립국어원 제공") + feat("creationDate", date) +
            feat("languageCoding", "ISO 639-3") + '</GlobalInformation><Lexicon>' +
            feat("language", source) + words + '</Lexicon></LexicalResource>')


class EastAsianDictionaryTests(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine("sqlite://")
        @event.listens_for(self.engine, "connect")
        def foreign_keys(connection, _):
            connection.execute("PRAGMA foreign_keys=ON")
        metadata = MetaData()
        for model in (DictionaryDataset, DictionaryLexeme, DictionarySense, DictionaryGloss,
                      DictEntry, Enrichment, KanjiEntry):
            table = model.__table__.to_metadata(metadata)
            for column in table.columns:
                if isinstance(column.type, JSONB):
                    column.type = JSON()
        metadata.create_all(self.engine)
        tmp = tempfile.TemporaryDirectory()
        self.path = Path(tmp.name) / "dictionary.zip"
        self.ja = Path(tmp.name) / "jpn-rus.tei"
        self.addCleanup(tmp.cleanup)
        self.addCleanup(self.engine.dispose)

    def archive(self, *members):
        with ZipFile(self.path, "w") as archive:
            for i, member in enumerate(members):
                archive.writestr(f"{i}.xml", member)

    def import_ko(self, **kw):
        with Session(self.engine) as db, db.begin():
            return import_krdict(self.path, db, batch_size=1, **kw)

    def import_ja(self):
        self.ja.write_text(tei("ja", entry("本", "n", [["книга"]], "ru") +
                              entry("学校", "n", [["школа"]], "ru")), encoding="utf-8")
        with Session(self.engine) as db, db.begin():
            return import_wikdict(self.ja, "ja-ru", db)

    def test_real_format_boundaries_and_multilingual_sense_positions(self):
        self.archive(xml(word(1, "학교", translations=[
            [("러시아어", "школа"), ("영어", "school"), ("일본어", "学校")],
            [("러시아어", "(нет эквивалента)"), ("영어", "academy")],
            [("러시아어", "училище"), ("영어", "(no equivalent expression)")],
            [("러시아어", "(нет эквивалента)"), ("영어", "(no equivalent expression)")],
        ]) + word(1, "학교 속담", unit="속담") + word(2, "없는", translations=[])))
        result = import_krdict(self.path)
        self.assertEqual(result["source_entries"], 3)
        self.assertEqual(result["lexemes"], 1)
        self.assertEqual(result["senses"], 3)
        self.assertEqual(result["glosses"], 4)
        self.assertEqual(result["skipped_non_words"], 1)
        self.assertEqual(result["skipped_no_translations"], 1)
        self.assertEqual(result, self.import_ko())
        with Session(self.engine) as db:
            lex = db.scalar(select(DictionaryLexeme))
            self.assertEqual(lex.external_id, "1")
            self.assertEqual(lex.headword, "학교")
            self.assertIsNone(lex.level)
            glosses = db.scalars(select(DictionaryGloss).order_by(DictionaryGloss.id)).all()
            self.assertEqual({(g.lang, g.position, g.text) for g in glosses},
                             {("ru", 0, "школа"), ("en", 0, "school"),
                              ("en", 0, "academy"), ("ru", 0, "училище")})
            self.assertEqual(glosses[0].sense_id, glosses[1].sense_id)
            self.assertNotEqual(glosses[0].sense_id, glosses[2].sense_id)
            senses = db.scalars(select(DictionarySense)).all()
            self.assertTrue(all("초급" in s.note and "audio.wav" not in s.note for s in senses))
            candidates = DictionaryCandidateGenerator(db).generate("ko", {"s": "학교에서", "l": "학교", "p": "NNG"})
            self.assertEqual({c.gloss for c in candidates}, {"школа", "school", "academy", "училище"})
            self.assertTrue(all(c.origins[0].dataset_key == "krdict-ko" for c in candidates))
            self.assertEqual({c.origins[0].source_vocabulary_level for c in candidates}, {"초급"})

    def test_ko_derived_verb_and_educational_prior_not_wsd(self):
        self.archive(xml(word(1, "먹다", "동사", "고급", translations=[[("러시아어", "оглохнуть")]]) +
                         word(2, "먹다", "동사", "초급", translations=[[("러시아어", "есть; кушать")],
                                                                     [("러시아어", "пить")]]) +
                         word(3, "공부하다", "명사", translations=[[("러시아어", "неверный существительный вариант")]]) +
                         word(4, "공부하다", "동사", translations=[[("러시아어", "учиться"), ("영어", "study")]])))
        self.import_ko()
        mt = Mock(side_effect=AssertionError("Machine translation not expected"))
        with Session(self.engine) as db, patch("app.kb._find_grammar", return_value=None):
            tok = next(t for t in nlp.analyze("ko", "먹었다.") if t.get("t") == "w")
            card = kb.resolve(db, "ko", tok, None, mt)
            self.assertEqual(card["translation"], "есть; кушать")
            self.assertEqual(card["entries"][0]["source_vocabulary_level"], "초급")
            candidates = DictionaryCandidateGenerator(db).generate("ko", tok)
            self.assertIn("оглохнуть", [c.gloss for c in candidates])  # retained for real WSD
            self.assertTrue(_dictionary(candidates, "ru")[0].startswith("есть; кушать"))
            derived = next(t for t in nlp.analyze("ko", "공부했다.") if t.get("t") == "w")
            self.assertEqual(derived["l"], "공부하다")
            self.assertEqual(kb.resolve(db, "ko", derived, None, mt)["translation"], "учиться")
            self.assertNotIn("неверный существительный вариант",
                             [c.gloss for c in DictionaryCandidateGenerator(db).generate("ko", derived)])
            with patch("app.kb.word_meanings.get_translator") as factory:
                page = meanings(db, "ko", "공부했다.", "en", "I studied.", None, 0)
                self.assertIn(page["words"][0]["kind"], ("context", "dictionary"))
                factory.assert_not_called()
            mt.assert_not_called()

    def test_ja_supplement_does_not_replace_matched_reading_or_level(self):
        self.import_ja()
        tok = {"s": "本", "l": "本", "r": "ほん", "lr": "ほん", "p": "名詞"}
        mt = Mock(side_effect=AssertionError("Machine translation not expected"))
        with Session(self.engine) as db:
            db.add(DictEntry(lang="ja", headword="本", reading="ほん", glosses={"en": ["book"]}, level="N5"))
            db.add(DictEntry(lang="ja", headword="本", reading="もと", glosses={"ru": ["основа"]}, level="N3"))
            db.commit()
            card = kb.resolve(db, "ja", tok, None, mt)
            self.assertEqual(card["translation"], "книга")
            self.assertEqual(card["level"], "N5")
            self.assertEqual(card["entries"][0]["dataset_key"], "wikdict-ja-ru")
            self.assertIn("не содержит чтений", card["notice"])
            self.assertEqual(card["supplemental_en"], ["book"])
            self.assertEqual(card["entries"][0]["en"], [])  # no invented sense relation
            db.add(DictEntry(lang="ja", headword="本", reading="ほん", glosses={"ru": ["книга (JMdict)"]}))
            db.commit()
            card = kb.resolve(db, "ja", tok, None, mt)
            self.assertEqual(card["translation"], "книга (JMdict)")
            self.assertEqual(card["source"], "jmdict")
            self.assertEqual(card["level"], "N5")
            self.assertIsNone(native_card(db, "ja", {**tok, "p": "動詞"}, "ru"))
            candidates = DictionaryCandidateGenerator(db).generate("ja", tok)
            self.assertTrue(any(c.gloss == "книга" for c in candidates))

    def test_transaction_duplicate_mixed_archive_bad_lang_and_late_error(self):
        self.archive(xml(word(1, "학교")))
        self.import_ko()
        with self.assertRaisesRegex(ValueError, "already exists"):
            self.import_ko()
        new = xml(word(2, "학생"), "2026/12/20 12:00:00")
        for bad in (xml(word(3, "집"), "2026/12/21 12:00:00"),
                    xml(word(2, "집"), "2026/12/20 12:00:00"),
                    xml(word(3, "집"), "2026/12/20 12:00:00", source="jpn"),
                    new[:-1]):
            self.archive(new, bad)
            with self.assertRaises((ValueError, SyntaxError)):
                self.import_ko(replace_active=True)
            with Session(self.engine) as db:
                self.assertEqual(db.scalar(select(func.count()).select_from(DictionaryDataset)), 1)
                self.assertEqual(db.scalar(select(func.count()).select_from(DictionaryLexeme)), 1)
                self.assertTrue(db.scalar(select(DictionaryDataset)).enabled)
        self.archive(new)
        self.import_ko(replace_active=True)
        with Session(self.engine) as db:
            self.assertEqual([(x.version, x.enabled) for x in db.scalars(select(DictionaryDataset).order_by(DictionaryDataset.id))],
                             [("2026-12-19", False), ("2026-12-20", True)])

    def test_entity_declaration_rejected(self):
        self.archive(xml(word(1, "학교")).replace('SYSTEM "https://example.invalid/never-load.dtd"',
                                                '[<!ENTITY e SYSTEM "file:///etc/passwd">]'))
        with self.assertRaises(ValueError):
            import_krdict(self.path)
