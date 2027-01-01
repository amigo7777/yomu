"""Additive migration and concurrency-safe creation for personal vocabulary."""
from sqlalchemy import case, exists, func, literal, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.engine import Connection, Engine
from sqlalchemy.orm import Session

from .models import VocabItem, VocabTranslation, now


def _insert_for(dialect: str):
    if dialect == "postgresql":
        return pg_insert
    if dialect == "sqlite":
        return sqlite_insert
    raise RuntimeError(f"Unsupported vocabulary storage dialect: {dialect}")


def backfill_legacy_vocab(engine: Engine) -> int:
    """Copy old single values byte-for-byte; never infer actual gloss language.

    Legacy helper retained for tests and explicit maintenance. Production
    backfill runs once in Alembic revision 0002_legacy_vocab, not at startup.
    """
    with engine.begin() as conn:
        return _backfill(conn)


def _backfill(conn: Connection) -> int:
    v, t = VocabItem.__table__, VocabTranslation.__table__
    rows = select(
        v.c.id, case((v.c.lang == "ru", "en"), else_="ru"),
        literal(None), literal("legacy"), v.c.translation,
        literal(None), literal(None), v.c.surface, v.c.reading,
        v.c.context, v.c.book_id, v.c.created_at,
    ).where(~exists(select(t.c.item_id).where(t.c.item_id == v.c.id)))
    stmt = _insert_for(conn.dialect.name)(t).from_select([
        "item_id", "target_lang", "translation_lang", "kind", "translation",
        "source", "trust", "surface", "reading", "context", "book_id", "created_at",
    ], rows, include_defaults=False).on_conflict_do_nothing(
        index_elements=[t.c.item_id, t.c.target_lang])
    if conn.dialect.name == "postgresql":
        # psycopg may report -1 for INSERT ... SELECT. Count only actually
        # inserted rows in SQL, including when another startup won a conflict.
        inserted = stmt.returning(t.c.item_id).cte("inserted_vocab_values")
        return conn.scalar(select(func.count()).select_from(inserted))
    return conn.execute(stmt).rowcount


def locked_word(db: Session, user_id: int, lang: str, word: str, **initial) -> VocabItem:
    """Find/create the unique parent and lock it before changing its children.

    Concurrent first saves cannot create two parents or lose another target
    language. The parent row serializes all value updates/deletions.
    """
    query = select(VocabItem).where(
        VocabItem.user_id == user_id, VocabItem.lang == lang, VocabItem.word == word,
    ).with_for_update()
    parent = db.scalar(query)
    if parent is None:
        stmt = _insert_for(db.get_bind().dialect.name)(VocabItem).values(
            user_id=user_id, lang=lang, word=word, created_at=now(), **initial,
        ).on_conflict_do_nothing(index_elements=["user_id", "lang", "word"])
        db.execute(stmt)
        parent = db.scalar(query)
    if parent is None:
        raise RuntimeError("Vocabulary parent could not be created")
    return parent
