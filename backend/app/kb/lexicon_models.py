"""Versioned lexical data (stage 7.1). Legacy dict_entries/enrichments remain intact."""
from sqlalchemy import Boolean, CheckConstraint, ForeignKey, Index, Integer, String, Text, UniqueConstraint, true
from sqlalchemy.orm import Mapped, mapped_column

from ..db import Base


class DictionaryDataset(Base):
    __tablename__ = "dictionary_datasets"
    id: Mapped[int] = mapped_column(primary_key=True)
    key: Mapped[str] = mapped_column(String(80))
    version: Mapped[str] = mapped_column(String(80))
    title: Mapped[str] = mapped_column(String(300))
    source_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Record declared license, not a claim that commercial use has been cleared.
    license_name: Mapped[str] = mapped_column(String(200))
    license_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    attribution: Mapped[str] = mapped_column(Text)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True, server_default=true())
    __table_args__ = (UniqueConstraint("key", "version", name="uq_dictionary_dataset_version"),)


class DictionaryLexeme(Base):
    __tablename__ = "dictionary_lexemes"
    id: Mapped[int] = mapped_column(primary_key=True)
    dataset_id: Mapped[int] = mapped_column(ForeignKey("dictionary_datasets.id", ondelete="CASCADE"))
    external_id: Mapped[str] = mapped_column(String(200))
    lang: Mapped[str] = mapped_column(String(8))
    # Each record has one exact searchable spelling and optionally one reading.
    # A source with multiple spellings/readings supplies distinct external IDs.
    headword: Mapped[str] = mapped_column(String(200))
    reading: Mapped[str | None] = mapped_column(String(200), nullable=True)
    level: Mapped[str | None] = mapped_column(String(16), nullable=True)
    __table_args__ = (
        UniqueConstraint("dataset_id", "external_id", name="uq_dictionary_lexeme_external"),
        Index("ix_dictionary_lexeme_language_headword", "lang", "headword"),
    )


class DictionarySense(Base):
    __tablename__ = "dictionary_senses"
    id: Mapped[int] = mapped_column(primary_key=True)
    lexeme_id: Mapped[int] = mapped_column(ForeignKey("dictionary_lexemes.id", ondelete="CASCADE"))
    position: Mapped[int] = mapped_column(Integer)
    pos: Mapped[str | None] = mapped_column(String(100), nullable=True)
    note: Mapped[str | None] = mapped_column(Text, nullable=True)
    __table_args__ = (
        UniqueConstraint("lexeme_id", "position", name="uq_dictionary_sense_position"),
        CheckConstraint("position >= 0", name="ck_dictionary_sense_position"),
    )


class DictionaryGloss(Base):
    __tablename__ = "dictionary_glosses"
    id: Mapped[int] = mapped_column(primary_key=True)
    sense_id: Mapped[int] = mapped_column(ForeignKey("dictionary_senses.id", ondelete="CASCADE"))
    lang: Mapped[str] = mapped_column(String(8))
    position: Mapped[int] = mapped_column(Integer)
    text: Mapped[str] = mapped_column(Text)
    __table_args__ = (
        UniqueConstraint("sense_id", "lang", "position", name="uq_dictionary_gloss_position"),
        CheckConstraint("position >= 0", name="ck_dictionary_gloss_position"),
        CheckConstraint("length(trim(text)) > 0", name="ck_dictionary_gloss_nonblank"),
    )
