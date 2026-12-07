from datetime import datetime

from sqlalchemy import DateTime, Index, Integer, String, Text, UniqueConstraint, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from ..db import Base


class GrammarItem(Base):
    """Справочник служебных слов: частицы, вспомогательные глаголы, окончания, суффиксы."""

    __tablename__ = "grammar_items"
    id: Mapped[int] = mapped_column(primary_key=True)
    lang: Mapped[str] = mapped_column(String(8))
    key: Mapped[str] = mapped_column(String(100))
    aliases: Mapped[list] = mapped_column(JSONB, default=list)
    kind: Mapped[str] = mapped_column(String(24))  # particle | auxiliary | ending | suffix | ...
    title: Mapped[str] = mapped_column(String(200))
    explanation: Mapped[str] = mapped_column(Text)
    examples: Mapped[list] = mapped_column(JSONB, default=list)  # [{"src": ..., "ru": ...}]
    level: Mapped[str | None] = mapped_column(String(16), nullable=True)
    source: Mapped[str] = mapped_column(String(16), default="seed")  # seed | manual
    status: Mapped[str] = mapped_column(String(16), default="auto")  # auto | reviewed
    __table_args__ = (UniqueConstraint("lang", "key", name="uq_grammar_lang_key"),)


class NameEntry(Base):
    """Имена и топонимы (JMnedict)."""

    __tablename__ = "name_entries"
    id: Mapped[int] = mapped_column(primary_key=True)
    headword: Mapped[str] = mapped_column(String(100), index=True)
    reading: Mapped[str] = mapped_column(String(100))
    types: Mapped[list] = mapped_column(JSONB, default=list)  # surname, given, fem, masc, place, ...
    gloss: Mapped[str | None] = mapped_column(String(200), nullable=True)


class KanjiEntry(Base):
    """Иероглифы (KANJIDIC2)."""

    __tablename__ = "kanji_entries"
    literal: Mapped[str] = mapped_column(String(4), primary_key=True)
    meanings_en: Mapped[list] = mapped_column(JSONB, default=list)
    meanings_ru: Mapped[list] = mapped_column(JSONB, default=list)
    on_readings: Mapped[list] = mapped_column(JSONB, default=list)
    kun_readings: Mapped[list] = mapped_column(JSONB, default=list)
    strokes: Mapped[int | None] = mapped_column(Integer, nullable=True)
    grade: Mapped[int | None] = mapped_column(Integer, nullable=True)


class Enrichment(Base):
    """Русские значения слов и иероглифов, сгенерированные моделью (scripts/enrich.py).

    status: auto — не проверено человеком; reviewed — проверено или исправлено; rejected — отклонено, не показывается.
    """

    __tablename__ = "enrichments"
    id: Mapped[int] = mapped_column(primary_key=True)
    kind: Mapped[str] = mapped_column(String(8))  # word | kanji
    lang: Mapped[str] = mapped_column(String(8))
    key: Mapped[str] = mapped_column(String(100))
    reading: Mapped[str | None] = mapped_column(String(100), nullable=True)
    ru: Mapped[list] = mapped_column(JSONB, default=list)
    confidence: Mapped[str] = mapped_column(String(8), default="medium")
    status: Mapped[str] = mapped_column(String(16), default="auto")
    model: Mapped[str | None] = mapped_column(String(80), nullable=True)
    prompt_version: Mapped[str | None] = mapped_column(String(16), nullable=True)
    note: Mapped[str | None] = mapped_column(String(200), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    __table_args__ = (UniqueConstraint("kind", "lang", "key", name="uq_enrich_kind_lang_key"),)
