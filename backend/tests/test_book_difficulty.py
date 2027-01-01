"""Difficulty is a descriptive diagnostic, not a proficiency classifier."""
import json
import unittest
from unittest.mock import patch

from fastapi import FastAPI
from fastapi.testclient import TestClient
from fsrs import State
from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.config import settings
from app.db import get_db
from app.models import Book, DictEntry, Paragraph, StudySchedule, User, VocabItem, VocabTranslation, now
from app.nlp import analyze
from app.nlp.book_difficulty import Sample, lexical_key, recommendation_key, resolve_level, sample_indices
from app.routers import difficulty
from app.security import create_token


def word(s, lemma, pos, **extras):
    return dict(s=s, l=lemma, t="w", p=pos, **extras)


class SampleTests(unittest.TestCase):
    def test_sample_spans_book_and_is_bounded(self):
        for size in (0, 1, 4, 17, 100000):
            result = sample_indices(size)
            self.assertEqual(len(result), min(size, 16))
            self.assertEqual(result, sorted(set(result)))
            if size:
                self.assertEqual((result[0], result[-1]), (0, size-1))

    def test_reading_disambiguation_and_unlabelled_entries(self):
        rows = [("みとめる", "N3"), ("したためる", "N1")]
        self.assertEqual(resolve_level("ja", "ミトメル", rows), "N3")
        self.assertIsNone(resolve_level("ja", "", rows))
        self.assertIsNone(resolve_level("ja", "よむ", rows))
        self.assertIsNone(resolve_level("ja", "みとめる", rows + [("みとめる", None)]))
        self.assertIsNone(resolve_level("en", "", [(None, "A1"), (None, "B1")]))
        self.assertEqual(resolve_level("ko", "", [(None, "TOPIK 2")]), "TOPIK2")
        self.assertIsNone(resolve_level("ko", "", [(None, "2026")]))
        self.assertIsNone(resolve_level("ru", "", [(None, "B1")]))

    def test_content_words_and_contraction(self):
        self.assertIsNone(lexical_key("ja", word("東京", "東京", "名詞", n="place")))
        self.assertIsNone(lexical_key("ja", word("を", "を", "助詞")))
        self.assertIsNone(lexical_key("ko", word("서울", "서울", "NNP")))
        self.assertEqual(lexical_key("ko", word("먹었다", "먹다", "VV")), ("먹다",""))
        self.assertEqual(lexical_key("en", word("book's", "book's", "NOUN",
            m=[{"l":"book"},{"l":"be"}])), ("book",""))
        self.assertEqual(lexical_key("ru", word("Книгу", "Книга", "NOUN")), ("книга",""))

    def test_distribution_weighted_and_unknown_not_counted_as_hard(self):
        sample = Sample("ja", 1)
        a = word("山", "山", "名詞", lr="やま")
        b = word("海", "海", "名詞", lr="うみ")
        c = word("謎", "謎", "名詞", lr="なぞ")
        tokens = [a]*20 + [b]*5 + [c]*5
        sample.add("".join(t["s"] for t in tokens), tokens)
        levels = {"山": [("やま", "N5")], "海": [("うみ", "N2")]}
        d = sample.report(levels, {"山", "海"}, {"海"})
        self.assertEqual(d["content_tokens"], 30)
        self.assertEqual(d["unique_lemmas"], 3)
        self.assertEqual(d["level_counts"], {"N5":20,"N4":0,"N3":0,"N2":5,"N1":0})
        self.assertEqual(d["unlevelled_tokens"], 5)
        self.assertEqual(d["lexical_estimate"], "N5")  # 20/25
        self.assertEqual(d["review_tokens"], 5)
        self.assertEqual(d["saved_tokens"], 25)
        self.assertEqual(d["review_coverage"], .1667)
        self.assertIsNone(d["grammar_candidates"])  # legacy tokens lack morph evidence
        sample.add("謎"*100, [c]*100)
        self.assertIsNone(sample.report(levels, set(), set())["lexical_estimate"])

    def test_stale_and_large_paragraph_and_empty_report(self):
        sample = Sample("en", 3)
        sample.add("not the same", [word("book","book","NOUN")])
        sample.add("a"*2001, [word("a"*2001,"a","NOUN")])
        sample.add("", [])
        d = sample.report({}, set(), set())
        self.assertEqual(d["sampled_paragraphs"], 0)
        self.assertIsNone(d["review_coverage"])
        self.assertIsNone(d["mean_sentence_words"])

    def test_actual_analyzers_no_new_models_in_assessment(self):
        cases = {
            "ja":"本を読んでいます。雨が降っていた。",
            "en":"The children were reading a book. They have been waiting.",
            "ru":"Дети читали интересную книгу. Я буду читать.",
            "ko":"아이들이 책을 읽었다. 비가 왔다.",
        }
        for lang, source in cases.items():
            with self.subTest(lang=lang):
                tokens = analyze(lang, source)
                sample = Sample(lang, 1)
                sample.add(source, tokens)
                d = sample.report({}, set(), set())
                self.assertEqual(d["sampled_paragraphs"], 1)
                self.assertEqual(d["sentences"], 2)
                self.assertGreater(d["content_tokens"], 0)
                if lang == "ko":
                    self.assertIsNone(d["grammar_candidates"])
                else:
                    self.assertGreater(d["grammar_candidates"], 0)
                    self.assertEqual(d["grammar_paragraphs"], 1)
                self.assertIsNone(d["lexical_estimate"])

    def test_recommendation_uses_exact_ratio_before_length(self):
        reports = [
            dict(id=3, review_tokens=0, content_tokens=30, mean_sentence_words=2),
            dict(id=2, review_tokens=5, content_tokens=30, mean_sentence_words=8),
            dict(id=1, review_tokens=10, content_tokens=60, mean_sentence_words=7),
        ]
        self.assertEqual([r["id"] for r in sorted(reports,key=recommendation_key)], [1,2,3])


class DifficultyApiTests(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine("sqlite://", connect_args={"check_same_thread": False},
                                    poolclass=StaticPool)
        self.addCleanup(self.engine.dispose)
        for model in (User, Book, VocabItem, VocabTranslation, StudySchedule):
            model.__table__.create(self.engine)
        # Production uses PostgreSQL JSONB. SQLite fixture uses its JSON
        # storage with the same columns, without modifying production metadata.
        with self.engine.begin() as conn:
            conn.execute(text("CREATE TABLE paragraphs (id INTEGER PRIMARY KEY, book_id INTEGER, idx INTEGER, text TEXT, tokens JSON)"))
            conn.execute(text("CREATE TABLE dict_entries (id INTEGER PRIMARY KEY, lang TEXT, headword TEXT, reading TEXT, glosses JSON, level TEXT)"))
        with Session(self.engine) as db:
            db.add_all([User(id=i,email=f"u{i}@example.org",password_hash="unused") for i in (1,2)])
            db.flush()
            # 1 is mine, 2 private to another user, 3 public, 4 unlisted, 5 pending.
            for id_, owner, visibility, status in (
                    (1,1,"private","ready"),(2,2,"private","ready"),(3,2,"public","ready"),
                    (4,2,"unlisted","ready"),(5,1,"private","pending"),(6,1,"private","ready")):
                db.add(Book(id=id_,owner_id=owner,title=f"Book {id_}",lang="ja",file_key="unused",
                            paragraphs_count=1,visibility=visibility,status=status))
            db.flush()
            for id_ in (1,2,3,4,6):
                surface, reading = ("山","やま") if id_==1 else ("海","うみ")
                tokens = [word(surface,surface,"名詞",lr=reading)]*(25 if id_!=6 else 2)
                db.add(Paragraph(book_id=id_,idx=0,text="".join(t["s"] for t in tokens),tokens=tokens))
            db.add_all([DictEntry(lang="ja",headword="山",reading="やま",glosses={},level="N5"),
                        DictEntry(lang="ja",headword="海",reading="うみ",glosses={},level="N4")])
            for i, user in ((1,1),(2,2)):
                db.add(VocabItem(id=i,user_id=user,lang="ja",word="山" if user==1 else "海",surface="山" if user==1 else "海"))
                db.flush()
                db.add(VocabTranslation(item_id=i,target_lang="ru",translation_lang="ru",kind="word",translation="word",surface="山"))
                db.flush()
                db.add(StudySchedule(item_id=i,target_lang="ru",due_at=now(),revision=1,
                                     card_data=json.dumps({"state":State.Review.value})))
            db.commit()
        app = FastAPI()
        app.include_router(difficulty.router,prefix="/api")
        def session():
            with Session(self.engine) as db:
                yield db
        app.dependency_overrides[get_db] = session
        self.client = TestClient(app)
        self.addCleanup(self.client.close)
        secret = patch.object(settings,"jwt_secret","difficulty-test-secret-"*4)
        secret.start()
        self.addCleanup(secret.stop)
        self.headers = {i:{"Authorization":f"Bearer {create_token(i)}"} for i in (1,2)}

    def get(self, path, user=1):
        return self.client.get("/api/difficulty/"+path,headers=self.headers[user])

    def test_access_ready_and_recommendation_scope(self):
        self.assertEqual(self.client.get("/api/difficulty/books/1").status_code,401)
        self.assertEqual(self.get("books/2").status_code,404)
        self.assertEqual(self.get("books/1",2).status_code,404)
        self.assertEqual(self.get("books/4").status_code,200)
        self.assertEqual(self.get("books/5").status_code,409)
        self.assertEqual(self.get("recommendations?lang=fr").status_code,422)
        res = self.get("recommendations?lang=ja")
        self.assertEqual(res.status_code,200,res.text)
        self.assertEqual(res.headers["cache-control"],"no-store")
        d = res.json()
        self.assertEqual(d["considered"],3)
        self.assertEqual(d["insufficient"],1)
        self.assertEqual([b["id"] for b in d["books"]],[1,3])
        self.assertTrue(d["has_review_evidence"])

    def test_personal_evidence_is_isolated_and_not_cached(self):
        first = self.get("books/1").json()
        self.assertEqual(first["lexical_estimate"],"N5")
        self.assertEqual(first["review_coverage"],1)
        self.assertEqual(self.get("books/3").json()["review_tokens"],0)
        self.assertEqual(self.get("books/3",2).json()["review_tokens"],25)
        with Session(self.engine) as db:
            db.get(StudySchedule,(1,"ru")).card_data = '{"state":1}'
            db.commit()
        second = self.get("books/1").json()
        self.assertEqual(second["saved_tokens"],25)
        self.assertEqual(second["review_tokens"],0)
