"""Real PostgreSQL integration tests (each test uses a disposable schema).

Set YOMU_TEST_MIGRATION_POSTGRES_URL to a dedicated test database.
"""
import os
import subprocess
import sys
import unittest
from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4

import sqlalchemy as sa
from alembic import command
from alembic.migration import MigrationContext
from alembic.script import ScriptDirectory
from sqlalchemy.schema import CreateSchema, DropSchema

from app import models
from app.db import Base
from app.kb import models as kb_models, lexicon_models
from app.migrate import migration_config, require_schema_head


class RevisionTests(unittest.TestCase):
    def test_linear_history_and_frozen_initial_table_set(self):
        scripts = ScriptDirectory.from_config(migration_config())
        self.assertEqual(scripts.get_heads(), ["0002_legacy_vocab"])
        self.assertEqual(scripts.get_revision("0002_legacy_vocab").down_revision, "0001_baseline")
        baseline = scripts.get_revision("0001_baseline").module.BASELINE
        self.assertEqual(set(baseline.tables), set(Base.metadata.tables))
        self.assertIsNot(baseline, Base.metadata)


@unittest.skipUnless(os.getenv("YOMU_TEST_MIGRATION_POSTGRES_URL"), "requires dedicated PostgreSQL test DB")
class PostgreSQLMigrationTests(unittest.TestCase):
    def setUp(self):
        url = os.environ["YOMU_TEST_MIGRATION_POSTGRES_URL"]
        self.admin = sa.create_engine(url)
        self.addCleanup(self.admin.dispose)
        self.schema = "migration_test_" + uuid4().hex
        with self.admin.begin() as conn:
            conn.execute(CreateSchema(self.schema))
        self.addCleanup(self.drop_schema)
        self.engine = sa.create_engine(url, connect_args={"options": f"-csearch_path={self.schema}"})
        self.addCleanup(self.engine.dispose)

    def drop_schema(self):
        with self.admin.begin() as conn:
            conn.execute(DropSchema(self.schema, cascade=True))

    def alembic(self, operation, *args):
        config = migration_config()
        with self.engine.connect() as conn:
            config.attributes["connection"] = conn
            operation(config, *args)

    def heads(self):
        with self.engine.connect() as conn:
            return MigrationContext.configure(conn).get_current_heads()

    def upgrade(self):
        self.alembic(command.upgrade, "head")

    def snapshot(self):
        with self.engine.connect() as conn:
            tables = sa.inspect(conn).get_table_names()
            return {name: sorted(map(repr, conn.execute(
                sa.select(Base.metadata.tables[name])).all()))
                for name in tables if name in Base.metadata.tables}

    def seed_legacy(self):
        with self.engine.begin() as conn:
            conn.execute(sa.insert(models.User), {"id": 1, "email": "test@example.test", "password_hash": "hash"})
            conn.execute(sa.insert(models.Book), {"id": 1, "owner_id": 1, "title": "本", "lang": "ja", "file_key": "test/book"})
            conn.execute(sa.insert(models.Paragraph), {"id": 1, "book_id": 1, "idx": 0, "text": "本を読む。", "tokens": [{"s": "本"}]})
            conn.execute(sa.insert(models.DictEntry), {"lang": "ja", "headword": "本", "glosses": {"en": ["book"]}})
            conn.execute(sa.insert(models.TranslationCache), {"key": "fixture", "value": {"translation": "Книга"}})
            for item_id, lang, word, translation in [
                (1, "ja", "本", "книга"), (2, "ru", "ребёнок", None), (3, "ko", "책", "книга")
            ]:
                conn.execute(sa.insert(models.VocabItem), {
                    "id": item_id, "user_id": 1, "lang": lang, "word": word, "surface": word,
                    "translation": translation, "context": "context", "book_id": 1})

    def test_fresh_database_and_repeatable_upgrade(self):
        with self.assertRaisesRegex(RuntimeError, "not at Alembic head"):
            require_schema_head(self.engine)
        self.upgrade()
        require_schema_head(self.engine)
        self.assertEqual(set(sa.inspect(self.engine).get_table_names()), set(Base.metadata.tables) | {"alembic_version"})
        self.alembic(command.check)
        self.upgrade()
        self.assertEqual(self.heads(), ("0002_legacy_vocab",))

    def test_adopt_full_existing_database_without_changing_user_data(self):
        Base.metadata.create_all(self.engine)
        self.seed_legacy()
        now = models.now()
        with self.engine.begin() as conn:
            conn.execute(sa.insert(models.ReadingPosition), {"user_id": 1, "book_id": 1, "paragraph": 1})
            conn.execute(sa.insert(models.VocabTranslation), {"item_id": 3, "target_lang": "en", "translation_lang": "en", "kind": "word", "translation": "book", "surface": "책"})
            conn.execute(sa.insert(models.StudySchedule), {"item_id": 3, "target_lang": "en", "due_at": now, "card_data": "fixture", "revision": 1})
            conn.execute(sa.insert(models.StudyReview), {"item_id": 3, "target_lang": "en", "revision": 1, "reviewed_at": now, "due_at": now, "rating": 3})
            conn.execute(sa.insert(lexicon_models.DictionaryDataset), {"id": 1, "key": "fixture", "version": "1", "title": "Fixture", "license_name": "fixture", "attribution": "fixture"})
            conn.execute(sa.insert(lexicon_models.DictionaryLexeme), {"id": 1, "dataset_id": 1, "external_id": "1", "lang": "ja", "headword": "本"})
            conn.execute(sa.insert(lexicon_models.DictionarySense), {"id": 1, "lexeme_id": 1, "position": 0})
            conn.execute(sa.insert(lexicon_models.DictionaryGloss), {"sense_id": 1, "lang": "en", "position": 0, "text": "book"})
        before = self.snapshot()
        self.upgrade()
        self.alembic(command.check)
        after = self.snapshot()
        for table in before:
            if table != "vocab_translations":
                self.assertEqual(before[table], after[table], table)
        self.assertTrue(set(before["vocab_translations"]).issubset(after["vocab_translations"]))
        with self.engine.connect() as conn:
            values = conn.execute(sa.select(models.VocabTranslation.__table__).order_by(models.VocabTranslation.item_id)).mappings().all()
        self.assertEqual([(v["item_id"], v["target_lang"], v["kind"], v["translation_lang"], v["translation"]) for v in values],
                         [(1, "ru", "legacy", None, "книга"), (2, "en", "legacy", None, None), (3, "en", "word", "en", "book")])
        self.upgrade()
        self.assertEqual(after, self.snapshot())
        with self.assertRaisesRegex(RuntimeError, "restore a verified backup"):
            self.alembic(command.downgrade, "base")
        self.assertEqual(after, self.snapshot())
        self.assertEqual(self.heads(), ("0002_legacy_vocab",))

    def test_adopt_early_schema_and_create_missing_tables(self):
        names = ("users", "books", "paragraphs", "dict_entries", "vocab_items", "translation_cache")
        Base.metadata.create_all(self.engine, tables=[Base.metadata.tables[n] for n in names])
        self.seed_legacy()
        before = self.snapshot()
        self.upgrade()
        require_schema_head(self.engine)
        self.alembic(command.check)
        after = self.snapshot()
        self.assertEqual({name: after[name] for name in names}, before)
        self.assertEqual(len(after["vocab_translations"]), 3)

    def test_incompatible_schema_rolls_back_all_changes(self):
        Base.metadata.create_all(self.engine, tables=[models.User.__table__])
        with self.engine.begin() as conn:
            conn.execute(sa.text("ALTER TABLE users ALTER COLUMN email TYPE VARCHAR(30)"))
            conn.execute(sa.insert(models.User), {"email": "test@example.test", "password_hash": "hash"})
        before = self.snapshot()
        with self.assertRaisesRegex(RuntimeError, "differs from the frozen Yomu baseline"):
            self.upgrade()
        self.assertEqual(self.snapshot(), before)
        self.assertEqual(sa.inspect(self.engine).get_table_names(), ["users"])
        self.assertEqual(self.heads(), ())

    def test_missing_check_constraint_rejected(self):
        Base.metadata.create_all(self.engine)
        with self.engine.begin() as conn:
            conn.execute(sa.text("ALTER TABLE vocab_translations DROP CONSTRAINT ck_vocab_value_kind"))
        with self.assertRaisesRegex(RuntimeError, "CHECK constraint names differ"):
            self.upgrade()
        self.assertEqual(self.heads(), ())

    def test_changed_check_definition_rejected(self):
        Base.metadata.create_all(self.engine)
        with self.engine.begin() as conn:
            conn.execute(sa.text("ALTER TABLE vocab_translations DROP CONSTRAINT ck_vocab_value_kind"))
            conn.execute(sa.text("ALTER TABLE vocab_translations ADD CONSTRAINT ck_vocab_value_kind CHECK (true)"))
        with self.assertRaisesRegex(RuntimeError, "CHECK constraint definitions differ"):
            self.upgrade()
        self.assertEqual(self.heads(), ())


    def test_concurrent_migrators_serialize(self):
        # Alembic's environment context is process-local; simulate two
        # independent containers, not two threads sharing Alembic globals.
        url = self.engine.url.update_query_dict({"options": f"-csearch_path={self.schema}"})
        env = dict(os.environ, DATABASE_URL=url.render_as_string(hide_password=False))
        args = [sys.executable, "-m", "alembic", "-c",
                migration_config().config_file_name, "upgrade", "head"]
        def run():
            return subprocess.run(args, env=env, capture_output=True, text=True, timeout=60)
        with ThreadPoolExecutor(max_workers=2) as pool:
            futures = [pool.submit(run) for _ in range(2)]
            for future in futures:
                result = future.result(timeout=65)
                self.assertEqual(result.returncode, 0, result.stderr)
        require_schema_head(self.engine)
        self.alembic(command.check)
