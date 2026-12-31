from datetime import datetime, timezone

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, ForeignKeyConstraint, Index, Integer, String, Text, UniqueConstraint
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from .db import Base


def now() -> datetime:
    return datetime.now(timezone.utc)


class User(Base):
    __tablename__ = "users"
    id: Mapped[int] = mapped_column(primary_key=True)
    email: Mapped[str] = mapped_column(String(255), unique=True, index=True)
    password_hash: Mapped[str] = mapped_column(String(255))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class Book(Base):
    __tablename__ = "books"
    id: Mapped[int] = mapped_column(primary_key=True)
    owner_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    title: Mapped[str] = mapped_column(String(300))
    lang: Mapped[str] = mapped_column(String(8))  # ja | ko
    visibility: Mapped[str] = mapped_column(String(16), default="private")  # private | unlisted | public
    status: Mapped[str] = mapped_column(String(16), default="pending")  # pending | processing | ready | failed
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    file_key: Mapped[str] = mapped_column(String(500))
    paragraphs_count: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class Paragraph(Base):
    __tablename__ = "paragraphs"
    id: Mapped[int] = mapped_column(primary_key=True)
    book_id: Mapped[int] = mapped_column(ForeignKey("books.id", ondelete="CASCADE"))
    idx: Mapped[int] = mapped_column(Integer)
    text: Mapped[str] = mapped_column(Text)
    tokens: Mapped[list] = mapped_column(JSONB)
    __table_args__ = (Index("ix_paragraph_book_idx", "book_id", "idx"),)


class DictEntry(Base):
    __tablename__ = "dict_entries"
    id: Mapped[int] = mapped_column(primary_key=True)
    lang: Mapped[str] = mapped_column(String(8))
    headword: Mapped[str] = mapped_column(String(200))
    reading: Mapped[str | None] = mapped_column(String(200), nullable=True)
    glosses: Mapped[dict] = mapped_column(JSONB, default=dict)  # {"en": [...], "ru": [...]}
    level: Mapped[str | None] = mapped_column(String(16), nullable=True)  # N5..N1 | TOPIK1..TOPIK6
    __table_args__ = (Index("ix_dict_lang_headword", "lang", "headword"),)


class VocabItem(Base):
    __tablename__ = "vocab_items"
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    lang: Mapped[str] = mapped_column(String(8))
    word: Mapped[str] = mapped_column(String(200))  # словарная форма
    surface: Mapped[str] = mapped_column(String(200))
    reading: Mapped[str | None] = mapped_column(String(200), nullable=True)
    translation: Mapped[str | None] = mapped_column(Text, nullable=True)
    context: Mapped[str | None] = mapped_column(Text, nullable=True)
    book_id: Mapped[int | None] = mapped_column(ForeignKey("books.id", ondelete="SET NULL"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    __table_args__ = (UniqueConstraint("user_id", "lang", "word", name="uq_vocab_user_lang_word"),)


class VocabTranslation(Base):
    """One saved value per target language, with its own reading/context."""
    __tablename__ = "vocab_translations"
    item_id: Mapped[int] = mapped_column(ForeignKey("vocab_items.id", ondelete="CASCADE"), primary_key=True)
    target_lang: Mapped[str] = mapped_column(String(8), primary_key=True)
    translation_lang: Mapped[str | None] = mapped_column(String(8), nullable=True)
    kind: Mapped[str] = mapped_column(String(8))  # word | name | legacy
    translation: Mapped[str | None] = mapped_column(Text, nullable=True)
    source: Mapped[str | None] = mapped_column(String(100), nullable=True)
    trust: Mapped[str | None] = mapped_column(String(16), nullable=True)
    surface: Mapped[str] = mapped_column(String(200))
    reading: Mapped[str | None] = mapped_column(String(200), nullable=True)
    context: Mapped[str | None] = mapped_column(Text, nullable=True)
    book_id: Mapped[int | None] = mapped_column(ForeignKey("books.id", ondelete="SET NULL"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    __table_args__ = (
        CheckConstraint("target_lang IN ('ru','en','ja','ko')", name="ck_vocab_target_lang"),
        CheckConstraint("translation_lang IS NULL OR translation_lang IN ('ru','en','ja','ko')",
                        name="ck_vocab_translation_lang"),
        CheckConstraint("kind IN ('word','name','legacy')", name="ck_vocab_value_kind"),
        CheckConstraint(
            "(kind = 'legacy' AND translation_lang IS NULL) OR "
            "(kind != 'legacy' AND ((translation IS NULL AND translation_lang IS NULL) OR "
            "(translation IS NOT NULL AND translation_lang IS NOT NULL AND "
            "((kind = 'word' AND translation_lang = target_lang) OR "
            "(kind = 'name' AND translation_lang = 'ru')))))",
            name="ck_vocab_value_language",
        ),
    )


class StudySchedule(Base):
    """FSRS state, one per saved word and target language; never copies content."""
    __tablename__ = "study_schedules"
    item_id: Mapped[int] = mapped_column(primary_key=True)
    target_lang: Mapped[str] = mapped_column(String(8), primary_key=True)
    due_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    card_data: Mapped[str] = mapped_column(Text)
    revision: Mapped[int] = mapped_column(Integer)
    __table_args__ = (
        ForeignKeyConstraint(["item_id", "target_lang"],
                             ["vocab_translations.item_id", "vocab_translations.target_lang"], ondelete="CASCADE"),
        CheckConstraint("revision > 0", name="ck_study_schedule_revision"),
    )


class StudyReview(Base):
    """Append-only rating history for future learning statistics."""
    __tablename__ = "study_reviews"
    item_id: Mapped[int] = mapped_column(primary_key=True)
    target_lang: Mapped[str] = mapped_column(String(8), primary_key=True)
    revision: Mapped[int] = mapped_column(primary_key=True)
    reviewed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    rating: Mapped[int] = mapped_column(Integer)
    due_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    __table_args__ = (
        ForeignKeyConstraint(["item_id", "target_lang"],
                             ["study_schedules.item_id", "study_schedules.target_lang"], ondelete="CASCADE"),
        CheckConstraint("rating BETWEEN 1 AND 4", name="ck_study_review_rating"),
    )


class TranslationCache(Base):
    __tablename__ = "translation_cache"
    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    value: Mapped[dict] = mapped_column(JSONB)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class ReadingPosition(Base):
    __tablename__ = "reading_positions"
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    book_id: Mapped[int] = mapped_column(ForeignKey("books.id", ondelete="CASCADE"), primary_key=True)
    paragraph: Mapped[int] = mapped_column(Integer)  # one-based, explicitly marked
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
