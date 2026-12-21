import unittest
from unittest.mock import Mock

from app import kb, nlp
from app.kb.candidates import DictionaryCandidateGenerator
from app.kb.korean_translit import name_reading


class NameAndArticleTests(unittest.TestCase):
    def test_established_names_and_approximate_reading(self):
        for spelling, expected in (("라쇼몬", "Расёмон"), ("서울", "Сеул"), ("아쿠타가와", "Акутагава")):
            self.assertEqual(name_reading(spelling), (expected, False))
        self.assertEqual(name_reading("김민수"), ("Кимминсу", True))
        self.assertEqual(name_reading("김 민수"), ("Ким Минсу", True))
        self.assertEqual(name_reading("Mixed"), (None, True))

    def test_name_lemma_excludes_particle_and_never_uses_mt(self):
        db, mt = Mock(), Mock()
        tok = {"s":"라쇼몬의", "l":"라쇼몬", "p":"NNP", "pl":"имя собственное", "n":"proper", "m":[]}
        card = kb.resolve(db, "ko", tok, None, mt)
        self.assertEqual(card["translation"], "Расёмон")
        self.assertEqual(card["kind"], "name")
        self.assertEqual(card["name"]["translit"], "Расёмон")
        self.assertFalse(card["name"]["guessed"])
        mt.assert_not_called()
        tok.update(s="김민수", l="김민수")
        card = kb.resolve(db, "ko", tok, None, mt)
        self.assertTrue(card["name"]["guessed"])
        self.assertEqual(card["trust"], "auto")
        mt.assert_not_called()

    def test_english_articles_ignore_mt_and_legacy_dictionary(self):
        db, mt = Mock(), Mock(return_value=("2004 года","madlad"))
        for sentence, word in (("A book.", "A"), ("An apple.", "An"), ("The book.", "The")):
            tok = next(t for t in nlp.analyze("en", sentence) if t["s"] == word)
            card = kb.resolve(db, "en", tok, sentence, mt)
            self.assertEqual((card["kind"], card["trust"]), ("grammar", "curated"))
            self.assertIsNone(card["translation"])
            self.assertTrue(card["grammar"]["examples"])
            self.assertIn("артикль", card["grammar"]["title"])
            self.assertEqual(DictionaryCandidateGenerator(db).generate("en", tok), [])
        mt.assert_not_called()
        db.scalars.assert_not_called()

    def test_letter_a_is_not_article_when_not_determiner(self):
        db, mt = Mock(), Mock(return_value=("буква A","madlad"))
        db.scalars.return_value.all.return_value = []
        db.execute.return_value.mappings.return_value.all.return_value = []
        tok = {"s":"A", "l":"a", "p":"NOUN", "pl":"существительное", "m":[]}
        card = kb.resolve(db, "en", tok, None, mt)
        self.assertEqual(card["kind"], "word")
        mt.assert_called_once()
