import unittest
from unittest.mock import Mock

from sqlalchemy import JSON, MetaData, create_engine
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Session

from app.kb.candidates import DictionaryCandidateGenerator
from app.kb.models import Enrichment
from app.kb.lexicon_models import DictionaryDataset, DictionaryLexeme, DictionarySense, DictionaryGloss
from app.models import DictEntry
from app.nlp.dictionary_candidates import LexicalRecord, build_candidates
from app.nlp.ja import analyze


def entry(entry_id, headword, reading, **glosses):
    return LexicalRecord("dictionary", entry_id, headword, reading, glosses)


class CandidateBuilderTests(unittest.TestCase):
    def test_homonyms_and_kana_normalization(self):
        rows = [entry(1, "生", "せい", ru=["жизнь"]),
                entry(2, "生", "ナマ", ru=["сырой"]),
                entry(3, "生", "なま", ru=["сырой", "необработанный"]),
                entry(4, "生", None, en=["raw"])]
        tok = {"s": "生", "l": "生", "r": "ﾅﾏ"}
        candidates = build_candidates("ja", tok, rows)
        self.assertEqual(len(candidates), 4)
        self.assertEqual([c.reading_match for c in candidates],
                         ["match", "match", "unknown", "mismatch"])
        duplicate = next(c for c in candidates if c.gloss == "сырой")
        self.assertEqual(duplicate.reading, "なま")
        self.assertEqual([o.entry_id for o in duplicate.origins], [2, 3])
        self.assertEqual(build_candidates("ja", tok, reversed(rows)), candidates)

    def test_keeps_same_gloss_for_different_readings(self):
        rows = [entry(1, "生", "せい", en=["life"]),
                entry(2, "生", "しょう", en=["life"])]
        candidates = build_candidates("ja", {"s": "生"}, rows)
        self.assertEqual(len(candidates), 2)
        self.assertEqual({c.reading for c in candidates}, {"せい", "しょう"})

    def test_inflected_word_uses_lemma_reading_and_exact_forms(self):
        tok = next(t for t in analyze("雨が降っていた。") if t["s"] == "降っていた")
        self.assertEqual(tok["r"], "ふっていた")
        self.assertEqual(tok["lr"], "ふる")
        self.assertEqual(tok["ro"], "futteita")
        rows = [entry(1, "降る", "フル", ru=["идти (об осадках)"]),
                entry(2, "降る", "くだる", en=["descend"]),
                entry(3, "降っていた", "ふっていた", en=["surface entry"]),
                entry(4, "いる", "いる", ru=["быть"])]
        candidates = build_candidates("ja", tok, rows)
        self.assertEqual(len(candidates), 3)
        self.assertEqual([(c.form_match, c.reading_match) for c in candidates],
                         [("lemma", "match"), ("surface", "match"), ("lemma", "mismatch")])
        # Books processed before this change have no lr.
        del tok["lr"]
        old = build_candidates("ja", tok, rows)
        self.assertEqual({c.reading_match for c in old if c.form_match == "lemma"}, {"unknown"})
        self.assertEqual(next(c for c in old if c.form_match == "surface").reading_match, "match")

    def test_multiple_readings(self):
        tok = {"s": "明日", "l": "明日", "r": "あす"}
        c = build_candidates("ja", tok, [entry(1, "明日", "あした / アス", en=["tomorrow"])])[0]
        self.assertEqual(c.reading_match, "match")

    def test_unreliable_reading_is_unknown(self):
        rows = [entry(1, "明日", "asu", en=["tomorrow"])]
        self.assertEqual(build_candidates("ja", {"s": "明日", "r": "あす"}, rows)[0].reading_match, "unknown")

    def test_no_false_multilingual_sense_pairing(self):
        rows = [entry(1, "手", "て", en=["hand; arm", "method"], ru=["способ"]),
                LexicalRecord("enrichment", 2, "手", "テ", {"ru": ["способ", "рука"]},
                              status="reviewed", confidence="high")]
        candidates = build_candidates("ja", {"s": "手", "r": "て"}, rows)
        self.assertEqual({(c.gloss_lang, c.gloss) for c in candidates},
                         {("en", "hand; arm"), ("en", "method"), ("ru", "способ"), ("ru", "рука")})
        merged = next(c for c in candidates if c.gloss == "способ")
        self.assertEqual([(o.source, o.entry_id, o.gloss_index, o.status) for o in merged.origins],
                         [("dictionary", 1, 0, None), ("enrichment", 2, 0, "reviewed")])

    def test_excludes_rejected_and_empty_values(self):
        rows = [entry(1, "猫", "ねこ", en=["", None, " cat ", "cat"], ru="invalid"),
                LexicalRecord("enrichment", 2, "猫", None, {"ru": ["кошка"]}, status="rejected"),
                LexicalRecord("enrichment", 3, "猫", None, {"ru": ["кот"]}, status="auto")]
        candidates = build_candidates("ja", {"s": "猫", "r": "ねこ"}, rows)
        self.assertEqual({c.gloss for c in candidates}, {"cat", "кот"})
        cat = next(c for c in candidates if c.gloss == "cat")
        self.assertEqual([o.gloss_index for o in cat.origins], [2, 3])

    def test_other_language_and_no_candidates(self):
        rows = [entry(1, "먹다", None, ru=["есть"], en=["eat"])]
        candidates = build_candidates("ko", {"s": "먹었다", "l": "먹다", "p": "VV"}, rows)
        self.assertEqual(len(candidates), 2)
        self.assertTrue(all(c.source_lang == "ko" and c.reading_match == "unknown" for c in candidates))
        self.assertEqual(build_candidates("ja", {"s": "未知"}, rows), [])
        self.assertEqual(build_candidates("ja", {}, rows), [])
        self.assertEqual(build_candidates("ja", {"s": "あ"*201}, rows), [])


class CandidateDatabaseTests(unittest.TestCase):
    def setUp(self):
        # Exercise the actual ORM SELECTs against temporary tables. Only the test
        # copies of the schema use portable JSON instead of PostgreSQL JSONB.
        self.engine = create_engine("sqlite://")
        metadata = MetaData()
        for model in (DictEntry, Enrichment, DictionaryDataset, DictionaryLexeme, DictionarySense, DictionaryGloss):
            table = model.__table__.to_metadata(metadata)
            for column in table.columns:
                if isinstance(column.type, JSONB):
                    column.type = JSON()
        metadata.create_all(self.engine)
        self.db = Session(self.engine)
        self.addCleanup(self.engine.dispose)
        self.addCleanup(self.db.close)

    def test_database_filters_and_no_legacy_six_row_limit(self):
        self.db.add_all([
            DictEntry(lang="ja", headword="生", reading="せい", glosses={"en": [f"meaning {i}"]})
            for i in range(7)
        ])
        self.db.add_all([
            DictEntry(lang="ja", headword="生", reading="なま", glosses={"ru": ["сырой"]}, level="N3"),
            DictEntry(lang="ko", headword="生", reading=None, glosses={"ru": ["wrong language"]}),
            DictEntry(lang="ja", headword="別", reading=None, glosses={"ru": ["wrong word"]}),
            Enrichment(kind="word", lang="ja", key="生", reading="なま", ru=["свежий"], status="reviewed"),
            Enrichment(kind="kanji", lang="ja", key="生", ru=["wrong kind"], status="auto"),
            Enrichment(kind="word", lang="ko", key="生", ru=["wrong language"], status="auto"),
            Enrichment(kind="word", lang="ja", key="別", ru=["wrong word"], status="rejected"),
        ])
        self.db.commit()
        generator = DictionaryCandidateGenerator(self.db)
        candidates = generator.generate("ja", {"s": "生", "l": "生", "r": "なま"})
        self.assertEqual(len(candidates), 9)
        self.assertEqual({c.gloss for c in candidates[:2]}, {"сырой", "свежий"})
        self.assertEqual(next(c for c in candidates if c.gloss == "сырой").origins[0].level, "N3")
        self.assertEqual(next(c for c in candidates if c.gloss == "свежий").origins[0].status, "reviewed")
        self.assertEqual(generator.generate("ja", {"s": "missing"}), [])
        self.assertEqual(generator.generate("ja", {"s": "別"} )[0].gloss, "wrong word")

    def test_specialized_tokens_do_not_query(self):
        db = Mock()
        generator = DictionaryCandidateGenerator(db)
        for lang, token in [
            ("ja", {"s": "は", "p": "助詞"}),
            ("ja", {"s": "東京", "n": "place"}),
            ("ja", {"s": "。", "t": "x"}),
            ("ko", {"s": "은", "p": "JX"}),
            ("ja", {"s": ""}),
        ]:
            self.assertEqual(generator.generate(lang, token), [])
        db.scalars.assert_not_called()
        db.execute.assert_not_called()
