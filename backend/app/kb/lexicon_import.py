"""Validated input contract for small, explicitly versioned dictionary snapshots.

Source-specific bulk importers in stages 7.2/7.3 can reuse these invariants.
No automatic translation, license verification or sense matching is performed.
"""
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, HttpUrl, StringConstraints, model_validator
from sqlalchemy import select
from sqlalchemy.orm import Session

from .lexicon_models import DictionaryDataset, DictionaryGloss, DictionaryLexeme, DictionarySense

ShortText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
Language = Annotated[str, StringConstraints(pattern=r"^[a-z]{2,3}$")]
LongText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2000)]


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class DatasetInput(StrictModel):
    key: Annotated[str, StringConstraints(pattern=r"^[a-z0-9][a-z0-9_-]{0,79}$")]
    version: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=80)]
    title: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=300)]
    source_url: HttpUrl | None = None
    license_name: ShortText
    license_url: HttpUrl | None = None
    attribution: LongText
    # An unreviewed license can be explicitly recorded as unknown, but is not
    # implicitly permission to publish. Disabled snapshots are not searched.
    enabled: bool = True


class GlossInput(StrictModel):
    lang: Language
    text: LongText


class SenseInput(StrictModel):
    pos: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)] | None = None
    note: LongText | None = None
    glosses: list[GlossInput] = Field(min_length=1)


class LexemeInput(StrictModel):
    external_id: ShortText
    lang: Language
    headword: ShortText
    reading: ShortText | None = None
    level: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=16)] | None = None
    senses: list[SenseInput] = Field(min_length=1)


class SnapshotInput(StrictModel):
    dataset: DatasetInput
    entries: list[LexemeInput] = Field(min_length=1)

    @model_validator(mode="after")
    def unique_external_ids(self):
        ids = [e.external_id for e in self.entries]
        if len(set(ids)) != len(ids):
            raise ValueError("Duplicate external_id in dataset revision")
        return self


def insert_snapshot(db: Session, snapshot: SnapshotInput) -> dict:
    """Insert a new revision. Caller owns the transaction and commits once or rolls it back on error.

    Refuse to overwrite existing data. The unique DB constraint also protects
    concurrent imports. No existing revision is implicitly enabled/disabled.
    """
    meta = snapshot.dataset
    if db.scalar(select(DictionaryDataset.id).where(DictionaryDataset.key == meta.key,
                                                    DictionaryDataset.version == meta.version)) is not None:
        raise ValueError("Dataset revision already exists; choose a different version")
    dataset = DictionaryDataset(**meta.model_dump(mode="json"))
    db.add(dataset)
    db.flush()
    counts = {"dataset": meta.key, "version": meta.version, "lexemes": 0, "senses": 0, "glosses": 0}
    for entry in snapshot.entries:
        lexeme = DictionaryLexeme(dataset_id=dataset.id, **entry.model_dump(exclude={"senses"}))
        db.add(lexeme)
        db.flush()
        counts["lexemes"] += 1
        for sense_position, spec in enumerate(entry.senses):
            sense = DictionarySense(lexeme_id=lexeme.id, position=sense_position, pos=spec.pos, note=spec.note)
            db.add(sense)
            db.flush()
            counts["senses"] += 1
            positions: dict[str, int] = {}
            for gloss in spec.glosses:
                position = positions.get(gloss.lang, 0)
                db.add(DictionaryGloss(sense_id=sense.id, lang=gloss.lang, position=position, text=gloss.text))
                positions[gloss.lang] = position + 1
                counts["glosses"] += 1
    db.flush()
    return counts
