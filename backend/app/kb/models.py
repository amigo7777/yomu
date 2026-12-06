from sqlalchemy import Index, Integer, String, Text, UniqueConstraint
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
