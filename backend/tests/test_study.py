"""Stages 9.1–9.3: FSRS scheduling, vocabulary lifecycle and ownership."""
from datetime import datetime, timedelta, timezone
from concurrent.futures import ThreadPoolExecutor
import json
import os
from threading import Barrier
import unittest
from unittest.mock import patch
from uuid import uuid4

from fastapi import FastAPI
from fastapi.testclient import TestClient
from fsrs import Card, State
from sqlalchemy import create_engine, event, select
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool
from sqlalchemy.schema import CreateSchema, DropSchema

from app.config import settings
from app.db import get_db
from app.models import Book, StudyReview, StudySchedule, User, VocabItem, VocabTranslation
from app.routers import study, vocab
from app.security import create_token

STAMP = datetime.now(timezone.utc) + timedelta(days=1)


class StudyFixture(unittest.TestCase):
    def setUp(self):
        pg_url = os.environ.get("YOMU_TEST_VOCAB_POSTGRES_URL")
        if pg_url:
            admin = create_engine(pg_url)
            schema = "yomu_study_test_" + uuid4().hex
            with admin.begin() as conn:
                conn.execute(CreateSchema(schema))
            self.addCleanup(admin.dispose)
            def drop():
                with admin.begin() as conn:
                    conn.execute(DropSchema(schema, cascade=True))
            self.addCleanup(drop)
            self.engine = create_engine(pg_url, connect_args={"options": f"-csearch_path={schema}"})
        else:
            self.engine = create_engine("sqlite://", connect_args={"check_same_thread": False},
                                        poolclass=StaticPool)
            @event.listens_for(self.engine, "connect")
            def foreign_keys(connection, _):
                connection.execute("PRAGMA foreign_keys=ON")

        # Existing app tables first, then additive startup schema creation.
        for model in (User, Book, VocabItem, VocabTranslation):
            model.__table__.create(self.engine)
        with Session(self.engine) as db:
            db.add_all([User(id=1, email="a@example.org", password_hash="unused"),
                        User(id=2, email="b@example.org", password_hash="unused")])
            db.flush()
            db.add(Book(id=1, owner_id=1, title="Example", lang="ja", file_key="test"))
            db.commit()
        for model in (StudySchedule, StudyReview):
            model.__table__.create(self.engine, checkfirst=True)
        self.addCleanup(self.engine.dispose)
        app = FastAPI()
        app.include_router(vocab.router, prefix="/api")
        app.include_router(study.router, prefix="/api")
        def session():
            with Session(self.engine, expire_on_commit=False) as db:
                yield db
        app.dependency_overrides[get_db] = session
        self.client = TestClient(app)
        self.addCleanup(self.client.close)
        secret = patch.object(settings, "jwt_secret", "study-test-secret-" * 4)
        secret.start()
        self.addCleanup(secret.stop)
        clock = patch("app.routers.study.now", return_value=STAMP)
        self.clock = clock.start()
        self.addCleanup(clock.stop)
        self.headers = {i: {"Authorization": f"Bearer {create_token(i)}"} for i in (1, 2)}

    def save(self, user=1, **overrides):
        body = {"lang": "ja", "word": "手", "surface": "手", "reading": "て",
                "target_lang": "ru", "translation_lang": "ru", "translation": "рука",
                "context": "手を上げた。", "kind": "word", "source": "dictionary",
                "trust": "dictionary", "book_id": 1 if user == 1 else None, **overrides}
        res = self.client.post("/api/vocab", json=body, headers=self.headers[user])
        self.assertEqual(res.status_code, 200, res.text)
        return res.json()

    def queue(self, query="", user=1):
        res = self.client.get("/api/study/next" + query, headers=self.headers[user])
        self.assertEqual(res.status_code, 200, res.text)
        return res.json()

    def rate(self, card, rating="good", user=1, **overrides):
        body = {"item_id": card["item_id"], "target_lang": card["target_lang"],
                "review_token": card["review_token"], "rating": rating, **overrides}
        return self.client.post("/api/study/review", json=body, headers=self.headers[user])


class StudyTests(StudyFixture):
    def test_auto_cards_language_target_context_and_eligibility(self):
        self.save()
        self.save(target_lang="en", translation_lang="en", translation="hand", context="手が痛い。")
        self.save(word="山", surface="山", translation=None, translation_lang=None)
        self.save(word="東京", surface="東京", kind="name", translation="Токио")
        legacy = self.client.post("/api/vocab", json={"lang": "ja", "word": "川", "surface": "川",
                                                     "translation": "river"}, headers=self.headers[1])
        self.assertEqual(legacy.status_code, 200)
        self.save(user=2)
        q = self.queue()
        self.assertEqual((q["total"], q["due_count"]), (2, 2))
        card = self.queue("?lang=ja&target_lang=ru")["card"]
        self.assertEqual((card["translation"], card["context"], card["book_id"], card["reading"]),
                         ("рука", "手を上げた。", 1, "て"))
        self.assertTrue(card["is_new"])
        self.assertEqual(self.queue("?target_lang=en")["card"]["context"], "手が痛い。")
        self.assertEqual(self.queue("?lang=ko")["total"], 0)
        self.assertEqual(self.queue(user=2)["total"], 1)
        with Session(self.engine) as db:
            self.assertEqual(db.scalars(select(StudySchedule)).all(), [])

    def test_existing_values_and_repeated_schema_startup_keep_progress(self):
        # Simulate saving before installing stage 9, then upgrading in place.
        for model in (StudyReview, StudySchedule):
            model.__table__.drop(self.engine)
        item = self.save()
        for model in (StudySchedule, StudyReview):
            model.__table__.create(self.engine, checkfirst=True)
        card = self.queue()["card"]
        self.assertEqual(card["item_id"], item["id"])
        self.assertEqual(self.rate(card, "easy").status_code, 200)
        for model in (StudySchedule, StudyReview):
            model.__table__.create(self.engine, checkfirst=True)
        self.save()
        q = self.queue()
        self.assertEqual((q["total"], q["due_count"]), (1, 0))
        self.assertEqual(self.client.get("/api/vocab", headers=self.headers[1]).json()[0]["id"], item["id"])
        with Session(self.engine) as db:
            self.assertEqual(len(db.scalars(select(StudyReview)).all()), 1)
            schedule = db.get(StudySchedule, (item["id"], "ru"))
            self.assertEqual(schedule.revision, 1)
            self.assertIsNotNone(schedule.card_data)

    def test_fsrs_all_ratings_and_repeat(self):
        for rating in ("again", "hard", "good", "easy"):
            with self.subTest(rating=rating):
                self.save(word=rating, surface=rating)
                card = self.queue()["card"]
                self.assertEqual(card["word"], rating)
                res = self.rate(card, rating)
                self.assertEqual(res.status_code, 200, res.text)
                due = datetime.fromisoformat(res.json()["due_at"])
                self.assertGreater(due, STAMP)
                self.assertEqual(self.rate(card, rating).status_code, 409)
                with Session(self.engine) as db:
                    state = db.get(StudySchedule, (card["item_id"], "ru"))
                    restored = Card.from_dict(json.loads(state.card_data))
                    self.assertEqual(restored.due, due)
                    self.assertEqual(restored.last_review, STAMP)
                    self.assertIsNotNone(restored.difficulty)
                    self.assertIsNotNone(restored.stability)
                    self.assertEqual(restored.state, State.Review if rating == "easy" else State.Learning)
        q = self.queue()
        self.assertEqual((q["total"], q["due_count"], q["card"]), (4, 0, None))
        self.clock.return_value = datetime.fromisoformat(q["next_due_at"])
        card = self.queue()["card"]
        self.assertFalse(card["is_new"])
        res = self.rate(card)
        self.assertEqual(res.status_code, 200, res.text)
        with Session(self.engine) as db:
            history = db.scalars(select(StudyReview).where(StudyReview.item_id == card["item_id"])
                                 .order_by(StudyReview.revision)).all()
            self.assertEqual([x.revision for x in history], [1, 2])
            self.assertEqual([x.rating for x in history], [1, 3])

    def test_stale_content_ownership_and_independent_schedule(self):
        self.save()
        stale = self.queue()["card"]
        self.save(translation="кисть")
        self.assertEqual(self.rate(stale).status_code, 409)
        card = self.queue()["card"]
        self.assertEqual(card["translation"], "кисть")
        self.assertEqual(self.rate(card, user=2).status_code, 404)
        for overrides in ({"rating": "unknown"}, {"item_id": True}, {"review_token": "bad"}):
            self.assertEqual(self.rate(card, **overrides).status_code, 422)
        self.assertEqual(self.client.get("/api/study/next").status_code, 401)
        self.assertEqual(self.client.get("/api/study/next?lang=ja&target_lang=ja",
                                         headers=self.headers[1]).status_code, 422)
        self.assertEqual(self.rate(card, "easy").status_code, 200)
        self.save(target_lang="en", translation_lang="en", translation="hand")
        en = self.queue()["card"]
        self.assertEqual(en["target_lang"], "en")
        self.assertTrue(en["is_new"])
        self.assertEqual(self.rate(en).status_code, 200)

        # Deleting one translation removes only its schedule and history.
        res = self.client.delete(f"/api/vocab/{card['item_id']}/translations/ru", headers=self.headers[1])
        self.assertEqual(res.status_code, 204, res.text)
        with Session(self.engine) as db:
            self.assertIsNone(db.get(StudySchedule, (card["item_id"], "ru")))
            self.assertIsNone(db.get(StudyReview, (card["item_id"], "ru", 1)))
            self.assertIsNotNone(db.get(StudySchedule, (card["item_id"], "en")))
        self.assertEqual(self.rate(card).status_code, 404)
        self.assertEqual(self.queue()["total"], 1)
        self.save()
        self.assertTrue(self.queue("?target_lang=ru")["card"]["is_new"])
        self.assertEqual(self.rate(card).status_code, 409)
        self.assertEqual(self.client.delete(f"/api/vocab/{card['item_id']}", headers=self.headers[1]).status_code, 204)
        self.assertEqual(self.queue()["total"], 0)
        with Session(self.engine) as db:
            self.assertEqual(db.scalars(select(StudyReview)).all(), [])
            self.assertEqual(db.scalars(select(StudySchedule)).all(), [])

    def test_deleted_book_preserves_context(self):
        self.save()
        with Session(self.engine) as db:
            db.delete(db.get(Book, 1))
            db.commit()
        card = self.queue()["card"]
        self.assertIsNone(card["book_id"])
        self.assertEqual(card["context"], "手を上げた。")

    @unittest.skipUnless(os.environ.get("YOMU_TEST_VOCAB_POSTGRES_URL"), "requires disposable PostgreSQL schema")
    def test_concurrent_first_reviews_commit_only_once(self):
        self.save()
        card = self.queue()["card"]
        barrier = Barrier(2)
        def submit(_):
            barrier.wait(timeout=10)
            return self.rate(card).status_code
        with ThreadPoolExecutor(max_workers=2) as pool:
            self.assertEqual(sorted(pool.map(submit, range(2))), [200, 409])
        with Session(self.engine) as db:
            self.assertEqual(len(db.scalars(select(StudyReview)).all()), 1)
