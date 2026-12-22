"""Stage 7.7: real relational storage, legacy upgrade, API ownership and language contracts."""
from datetime import datetime, timezone
from concurrent.futures import ThreadPoolExecutor
import os
from threading import Barrier
from uuid import uuid4
import unittest
from unittest.mock import patch

from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event, select
from sqlalchemy.orm import Session
from sqlalchemy.schema import CreateSchema, DropSchema
from sqlalchemy.pool import StaticPool

from app.config import settings
from app.db import get_db
from app.models import Book, User, VocabItem, VocabTranslation
from app.routers import vocab
from app.security import create_token
from app.vocab_store import backfill_legacy_vocab

STAMP = datetime(2026, 1, 2, 3, 4, 5, tzinfo=timezone.utc)


class MultilingualVocabTests(unittest.TestCase):
    def setUp(self):
        # Default test run is SQLite. The optional PostgreSQL run creates a
        # randomly named disposable schema, not tables in a user's schema.
        pg_url = os.environ.get("YOMU_TEST_VOCAB_POSTGRES_URL")
        if pg_url:
            admin = create_engine(pg_url)
            schema = "yomu_vocab_test_" + uuid4().hex
            with admin.begin() as conn:
                conn.execute(CreateSchema(schema))
            self.addCleanup(admin.dispose)

            def drop():
                with admin.begin() as conn:
                    conn.execute(DropSchema(schema, cascade=True))
            self.addCleanup(drop)
            self.engine = create_engine(pg_url, connect_args={"options": f"-csearch_path={schema}"})
        else:
            self.engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
            @event.listens_for(self.engine, "connect")
            def foreign_keys(connection, _):
                connection.execute("PRAGMA foreign_keys=ON")

        # Start with the exact legacy parent tables, before creating children.
        for model in (User, Book, VocabItem):
            model.__table__.create(self.engine)
        with Session(self.engine) as db:
            db.add_all([User(id=1, email="one@example.com", password_hash="unused"),
                        User(id=2, email="two@example.com", password_hash="unused")])
            db.flush()
            db.add_all([
                Book(id=1, owner_id=1, title="Japanese", lang="ja", file_key="one"),
                Book(id=2, owner_id=2, title="Private", lang="ja", file_key="two"),
                Book(id=3, owner_id=2, title="Public", lang="ja", visibility="public", file_key="three"),
            ])
            db.commit()
        self.app = FastAPI()
        self.app.include_router(vocab.router, prefix="/api")

        def session():
            with Session(self.engine, expire_on_commit=False) as db:
                yield db

        self.app.dependency_overrides[get_db] = session
        self.client = TestClient(self.app)
        self.addCleanup(self.client.close)
        self.addCleanup(self.engine.dispose)
        secret = patch.object(settings, "jwt_secret", "test-only-vocabulary-secret-" * 3)
        secret.start()
        self.addCleanup(secret.stop)
        self.headers = {i: {"Authorization": f"Bearer {create_token(i)}"} for i in (1, 2)}

    def upgrade(self):
        VocabTranslation.__table__.create(self.engine, checkfirst=True)
        return backfill_legacy_vocab(self.engine)

    def save(self, user=1, **overrides):
        payload = {"lang": "ja", "word": "手", "surface": "手", "reading": "て",
                   "target_lang": "ru", "translation_lang": "ru", "translation": "рука",
                   "context": "手を上げた。", "kind": "word", "source": "dictionary",
                   "trust": "dictionary", "book_id": 1, **overrides}
        return self.client.post("/api/vocab", json=payload, headers=self.headers[user])

    def get(self, path="/api/vocab", user=1):
        response = self.client.get(path, headers=self.headers[user])
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    def delete(self, path, user=1):
        return self.client.delete(path, headers=self.headers[user])

    def test_upgrade_preserves_ids_text_context_and_unknown_actual_language(self):
        with Session(self.engine) as db:
            db.add_all([
                VocabItem(id=40, user_id=1, lang="ja", word="手", surface="手", reading="て",
                          translation="hand; arm", context="手を上げた。", book_id=1, created_at=STAMP),
                VocabItem(id=41, user_id=1, lang="ru", word="книга", surface="книгу",
                          translation="book", context="Я читаю книгу.", created_at=STAMP),
                VocabItem(id=42, user_id=2, lang="ko", word="책", surface="책",
                          translation=None, context="책을 읽었다.", created_at=STAMP),
            ])
            db.commit()
        self.assertEqual(self.upgrade(), 3)
        self.assertEqual(self.upgrade(), 0)
        by_id = {v["id"]: v for v in self.get()}
        self.assertEqual(set(by_id), {40, 41})
        hand = by_id[40]
        value, = hand["translations"]
        self.assertEqual((value["target_lang"], value["kind"], value["translation_lang"]), ("ru", "legacy", None))
        for field in ("translation", "surface", "reading", "context", "book_id", "created_at"):
            self.assertEqual(hand[field], value[field])
        self.assertEqual(value["translation"], "hand; arm")
        self.assertEqual(by_id[41]["translations"][0]["target_lang"], "en")
        self.assertIsNone(self.get(user=2)[0]["translations"][0]["translation"])

        response = self.save(target_lang="en", translation_lang="en", translation="hand", context="手が痛い。")
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["id"], 40)
        values = {v["target_lang"]: v for v in response.json()["translations"]}
        self.assertEqual(values["ru"], value)
        self.assertEqual(values["en"]["context"], "手が痛い。")
        self.assertEqual(self.upgrade(), 0)

    def test_save_all_supported_pairs_and_distinct_contexts(self):
        self.upgrade()
        cases = [
            ("ja", "手", "ru", "рука"), ("ja", "手", "en", "hand"),
            ("ko", "책", "ru", "книга"), ("ko", "책", "en", "book"),
            ("en", "book", "ru", "книга"), ("en", "book", "ja", "本"),
            ("ru", "книга", "en", "book"), ("ru", "книга", "ja", "本"), ("ru", "книга", "ko", "책"),
        ]
        for lang, word, target, translation in cases:
            with self.subTest(lang=lang, target=target):
                response = self.save(lang=lang, word=word, surface=word, reading=None, book_id=None,
                                     target_lang=target, translation_lang=target, translation=translation,
                                     context=f"context {target}")
                self.assertEqual(response.status_code, 200, response.text)
        rows = self.get()
        self.assertEqual(len(rows), 4)
        self.assertEqual(sum(len(row["translations"]) for row in rows), 9)
        for row in rows:
            for v in row["translations"]:
                self.assertEqual(v["target_lang"], v["translation_lang"])
                self.assertEqual(v["context"], f"context {v['target_lang']}")
        self.assertEqual(self.get("/api/vocab/keys?lang=ru"), [
            {"word": "книга", "target_lang": "en"}, {"word": "книга", "target_lang": "ja"},
            {"word": "книга", "target_lang": "ko"}])
        self.assertEqual(self.get("/api/vocab/lemmas?lang=ru&target_lang=ko"), ["книга"])
        self.assertEqual(self.get("/api/vocab/lemmas?lang=ja"), ["手"])
        filtered, = self.get("/api/vocab?lang=ru&target_lang=ja")
        self.assertEqual([v["target_lang"] for v in filtered["translations"]], ["ja"])
        # Saving the same pair updates only that value and keeps the ID.
        before = next(row for row in rows if row["lang"] == "ja")
        result = self.save(target_lang="en", translation_lang="en", translation="arm").json()
        self.assertEqual(result["id"], before["id"])
        self.assertEqual(len(result["translations"]), 2)
        self.assertEqual(result["translation"], "рука")
        self.assertEqual(next(v for v in result["translations"] if v["target_lang"] == "en")["translation"], "arm")

    def test_missing_value_and_old_client_do_not_overwrite_explicit_value(self):
        self.upgrade()
        saved = self.save().json()
        response = self.save(translation=None, translation_lang=None, context="unavailable")
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["translations"], saved["translations"])
        old = self.client.post("/api/vocab", json={"lang": "ja", "word": "手", "surface": "手",
                                                  "translation": "hand"}, headers=self.headers[1])
        self.assertEqual(old.status_code, 200, old.text)
        self.assertEqual(old.json()["translations"], saved["translations"])
        legacy = self.client.post("/api/vocab", json={"lang": "ru", "word": "тест", "surface": "тест",
                                                     "translation": "test"}, headers=self.headers[1])
        self.assertEqual(legacy.status_code, 200, legacy.text)
        val, = legacy.json()["translations"]
        self.assertEqual((val["target_lang"], val["translation_lang"], val["kind"]), ("en", None, "legacy"))
        missing = self.save(word="山", surface="山", translation=None, translation_lang=None).json()
        self.assertIsNone(missing["translations"][0]["translation"])

    def test_name_is_cyrillic_reading_not_english_translation(self):
        self.upgrade()
        result = self.save(lang="ko", word="라쇼몬", surface="라쇼몬", kind="name", book_id=None,
                           target_lang="en", translation_lang="ru", translation="Расёмон")
        self.assertEqual(result.status_code, 200, result.text)
        v, = result.json()["translations"]
        self.assertEqual((v["kind"], v["target_lang"], v["translation_lang"]), ("name", "en", "ru"))
        self.assertIsNone(result.json()["translation"])  # no historical RU-target value

    def test_invalid_languages_values_and_book_access(self):
        self.upgrade()
        for overrides in (
            {"target_lang": "ja"}, {"target_lang": "en", "translation_lang": "ru"},
            {"target_lang": "fr"}, {"translation": None}, {"kind": "legacy"}, {"word": " "},
            {"lang": "en", "book_id": None, "kind": "name"},
            {"kind": "name", "target_lang": "en", "translation_lang": "en"},
            {"lang": "ko", "book_id": 1},
        ):
            with self.subTest(overrides=overrides):
                self.assertEqual(self.save(**overrides).status_code, 422)
        for path in ("/api/vocab?lang=ja&target_lang=ja", "/api/vocab/lemmas?lang=ja&target_lang=ja"):
            self.assertEqual(self.client.get(path, headers=self.headers[1]).status_code, 422)
        self.assertEqual(self.save(book_id=2).status_code, 404)
        self.assertEqual(self.save(book_id=999).status_code, 404)
        self.assertEqual(self.save(book_id=3).status_code, 200)

    def test_access_and_individual_deletion_never_restore_deleted_target(self):
        self.upgrade()
        ru = self.save().json()
        item_id = ru["id"]
        self.assertEqual(self.save(target_lang="en", translation_lang="en", translation="hand").status_code, 200)
        other = self.save(user=2, book_id=None).json()
        self.assertNotEqual(other["id"], item_id)
        self.assertEqual(len(self.get(user=2)), 1)
        self.assertEqual(len(self.get("/api/vocab/keys?lang=ja", user=2)), 1)
        self.assertEqual(self.delete(f"/api/vocab/{item_id}/translations/ru", user=2).status_code, 404)
        self.assertEqual(self.delete(f"/api/vocab/{item_id}", user=2).status_code, 404)
        for path in ("/api/vocab", "/api/vocab/keys?lang=ja", "/api/vocab/lemmas?lang=ja"):
            self.assertEqual(self.client.get(path).status_code, 401)
        self.assertEqual(self.delete(f"/api/vocab/{item_id}/translations/ru").status_code, 204)
        self.assertEqual(self.upgrade(), 0)
        remaining, = self.get()
        self.assertIsNone(remaining["translation"])
        self.assertEqual([v["target_lang"] for v in remaining["translations"]], ["en"])
        self.assertEqual(self.delete(f"/api/vocab/{item_id}/translations/ru").status_code, 404)
        self.assertEqual(self.delete(f"/api/vocab/{item_id}/translations/en").status_code, 204)
        self.assertEqual(self.get(), [])
        self.assertEqual(self.upgrade(), 0)
        self.assertEqual(self.delete(f"/api/vocab/{other['id']}", user=2).status_code, 204)
        with Session(self.engine) as db:
            self.assertEqual(list(db.scalars(select(VocabTranslation))), [])
            self.assertEqual(list(db.scalars(select(VocabItem))), [])

    def test_removing_book_keeps_value_context(self):
        self.upgrade()
        self.save()
        self.save(target_lang="en", translation_lang="en", translation="hand")
        with Session(self.engine) as db:
            db.delete(db.get(Book, 1))
            db.commit()
        row, = self.get()
        self.assertIsNone(row["book_id"])
        self.assertTrue(all(v["book_id"] is None and v["context"] == "手を上げた。" for v in row["translations"]))


    def test_concurrent_first_saves_keep_both_values(self):
        if self.engine.dialect.name != "postgresql":
            self.skipTest("PostgreSQL row-lock integration test")
        self.upgrade()
        gate = Barrier(2)

        def save(target, value):
            gate.wait(timeout=10)
            return self.save(target_lang=target, translation_lang=target, translation=value)

        with ThreadPoolExecutor(max_workers=2) as pool:
            calls = [pool.submit(save, "ru", "рука"), pool.submit(save, "en", "hand")]
            results = [call.result(timeout=20) for call in calls]
        self.assertTrue(all(result.status_code == 200 for result in results),
                        [result.text for result in results])
        self.assertEqual(len({result.json()["id"] for result in results}), 1)
        row, = self.get()
        self.assertEqual({value["target_lang"]: value["translation"] for value in row["translations"]},
                         {"ru": "рука", "en": "hand"})
