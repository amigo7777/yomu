"""TEI import, revision isolation, and end-to-end dictionary lookup."""
import tempfile
from pathlib import Path
import unittest
from unittest.mock import Mock, patch

from sqlalchemy import JSON, MetaData, create_engine, event, func, select
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Session

from app import kb, nlp
from app.kb.candidates import DictionaryCandidateGenerator
from app.kb.lexicon_models import DictionaryDataset, DictionaryLexeme, DictionarySense, DictionaryGloss
from app.kb.models import Enrichment, KanjiEntry
from app.kb.wikdict import import_wikdict
from app.kb.word_meanings import meanings
from app.models import DictEntry
from app.nlp.wsd.lexical import LexicalMatcher
from app.routers.dictionary import dictionary_sources


def entry(head, pos, translations, target, note=""):
    senses = "".join(
        '<sense><cit type="trans" xml:lang="' + target + '">' +
        "".join(f"<quote>{g}</quote>" for g in glosses) +
        "</cit>" + (f"<sense><def>{note}</def></sense>" if note else "") + "</sense>"
        for glosses in translations)
    return f"<entry><form><orth>{head}</orth></form><gramGrp><pos>{pos}</pos></gramGrp>{senses}</entry>"


def tei(source, entries, version="1", license_url="https://creativecommons.org/licenses/by-sa/4.0/legalcode"):
    return f"""<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE TEI SYSTEM "unavailable.dtd">
<TEI xmlns="http://www.tei-c.org/ns/1.0"><teiHeader><fileDesc>
<titleStmt><title>Test WikDict</title></titleStmt><editionStmt><edition>{version}</edition></editionStmt>
<publicationStmt><availability><p>Fixture <ref target="{license_url}">CC BY-SA</ref></p></availability></publicationStmt>
<sourceDesc><p>Fixture credits</p></sourceDesc></fileDesc></teiHeader>
<text><body xml:lang="{source}">{entries}</body></text></TEI>"""


class WikdictTests(unittest.TestCase):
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
        self.path = Path(tmp.name) / "dictionary.tei"
        self.addCleanup(tmp.cleanup)
        self.addCleanup(self.engine.dispose)

    def write(self, text):
        self.path.write_text(text, encoding="utf-8")

    def snapshot(self, version="1"):
        return tei("en", entry("book", "n", [["книга", "том"], ["тетрадь"]], "ru", "written work")
                   + entry("book", "v", [["бронировать"]], "ru"), version)

    def install(self, pair="en-ru", **kw):
        with Session(self.engine) as db, db.begin():
            return import_wikdict(self.path, pair, db, batch_size=1, **kw)

    def test_validate_and_import_preserve_senses_order_and_metadata(self):
        self.write(self.snapshot())
        validation = import_wikdict(self.path, "en-ru")
        self.assertEqual(validation["lexemes"], 2)
        self.assertEqual(validation["senses"], 3)
        self.assertEqual(validation["glosses"], 4)
        self.assertEqual(validation, self.install())
        with Session(self.engine) as db:
            senses = db.scalars(select(DictionarySense).order_by(DictionarySense.id)).all()
            self.assertEqual([(s.pos, s.position) for s in senses], [("n", 0), ("n", 1), ("v", 0)])
            self.assertEqual(senses[0].note, "written work")
            sources = dictionary_sources(db, Mock())
            self.assertEqual(len(sources), 1)
            self.assertEqual(sources[0].version, "1")
            self.assertIn("Fixture credits", sources[0].attribution)

    def test_lookup_and_paragraph_no_mt_for_both_directions(self):
        self.write(self.snapshot())
        self.install()
        self.write(tei("ru", entry("книга", "n", [["book", "volume"]], "en")))
        self.install("ru-en")
        mt = Mock(side_effect=AssertionError("Machine translation not expected"))
        with Session(self.engine) as db:
            for lang, token, want, reject in [
                ("en", {"s": "books", "l": "book", "p": "NOUN"}, "книга", "бронировать"),
                ("en", {"s": "book", "l": "book", "p": "VERB"}, "бронировать", "книга"),
                ("ru", {"s": "книгу", "l": "книга", "p": "NOUN"}, "book", "книга"),
            ]:
                card = kb.resolve(db, lang, token, None, mt)
                self.assertEqual(card["source"], "dictionary")
                self.assertIn(want, card["translation"])
                self.assertNotIn(reject, card["translation"])
                candidates = DictionaryCandidateGenerator(db).generate(lang, token)
                self.assertTrue(all(c.origins[0].dataset_key.startswith("wikdict-") for c in candidates))
                self.assertFalse(any(reject in c.gloss for c in candidates))
            with patch("app.kb.word_meanings.get_translator") as factory:
                page = meanings(db, "ru", "Книга.", "en", "A volume.", None, 0)
                self.assertIn(page["words"][0]["kind"], ("context", "dictionary"))
                factory.assert_not_called()
            mt.assert_not_called()
            # Article handling still wins over an imported lexical entry.
            card = kb.resolve(db, "en", {"s": "a", "l": "a", "p": "DET"}, None, mt)
            self.assertEqual(card["kind"], "grammar")

    def test_revisions_and_atomic_rollback(self):
        self.write(self.snapshot())
        self.install()
        with self.assertRaisesRegex(ValueError, "already exists"):
            self.install()
        self.write(self.snapshot("2"))
        with self.assertRaisesRegex(ValueError, "active revision"):
            self.install()
        self.write(self.snapshot("2").replace("</body>", '<entry><form><orth>broken</orth></form></entry></body>')[:-1])
        with self.assertRaises(Exception):
            self.install(replace_active=True)
        with Session(self.engine) as db:
            self.assertEqual(db.scalar(select(func.count()).select_from(DictionaryDataset)), 1)
            self.assertEqual(db.scalar(select(func.count()).select_from(DictionaryLexeme)), 2)
            self.assertTrue(db.scalar(select(DictionaryDataset)).enabled)
        self.write(self.snapshot("2"))
        self.install(replace_active=True)
        with Session(self.engine) as db:
            self.assertEqual([(x.version, x.enabled) for x in db.scalars(select(DictionaryDataset).order_by(DictionaryDataset.id))],
                             [("1", False), ("2", True)])
            self.assertEqual([x.version for x in dictionary_sources(db, Mock())], ["2"])

    def test_russian_stress_annotations_match_without_changing_offsets(self):
        for text, gloss in (("Он читает книгу.", "кни́га"), ("Он читает кни́гу.", "книга")):
            matches = LexicalMatcher("ru", text).match(gloss)
            self.assertEqual(len(matches), 1)
            match = matches[0]
            self.assertEqual(match.target_text, text[match.target_start:match.target_end])
            self.assertEqual(match.target_start, 10)
            self.assertEqual(match.target_end, len(text)-1)

    def test_bad_direction_license_and_entities_rejected(self):
        for xml in (
            self.snapshot().replace('xml:lang="en"', 'xml:lang="ru"'),
            self.snapshot().replace('xml:lang="ru"', 'xml:lang="ja"'),
            self.snapshot().replace("https://creativecommons.org/licenses/by-sa/4.0/legalcode", "https://example.org/license"),
            self.snapshot().replace('SYSTEM "unavailable.dtd"', '[<!ENTITY e SYSTEM "file:///etc/passwd">]').replace("книга", "&e;"),
            self.snapshot()[:-1],
            tei("en", '<entry><form><orth>no translation</orth></form></entry>'),
        ):
            with self.subTest(xml=xml[:100]), self.assertRaises(Exception):
                self.write(xml)
                self.install()
        with Session(self.engine) as db:
            self.assertEqual(db.scalar(select(func.count()).select_from(DictionaryDataset)), 0)
