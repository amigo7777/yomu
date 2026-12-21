"""Shared transaction-owned bulk import for versioned lexical snapshots."""
from collections.abc import Iterator
from dataclasses import dataclass

from sqlalchemy import insert, select, update
from sqlalchemy.orm import Session

from .lexicon_import import DatasetInput, LexemeInput
from .lexicon_models import DictionaryDataset, DictionaryGloss, DictionaryLexeme, DictionarySense


@dataclass(frozen=True)
class SkipEntry:
    reason: str


def _batch(db, dataset_id, entries):
    lexemes = db.execute(insert(DictionaryLexeme).returning(DictionaryLexeme.id, DictionaryLexeme.external_id),
                         [dict(dataset_id=dataset_id, **e.model_dump(exclude={"senses"})) for e in entries])
    ids = {external: lexeme_id for lexeme_id, external in lexemes}
    senses = [dict(lexeme_id=ids[e.external_id], position=position, pos=s.pos, note=s.note)
              for e in entries for position, s in enumerate(e.senses)]
    returned = db.execute(insert(DictionarySense).returning(DictionarySense.id, DictionarySense.lexeme_id,
                                                            DictionarySense.position), senses)
    sense_ids = {(lexeme_id, position): sid for sid, lexeme_id, position in returned}
    glosses = []
    for e in entries:
        for i, s in enumerate(e.senses):
            positions = {}
            for g in s.glosses:
                position = positions.get(g.lang, 0)
                positions[g.lang] = position + 1
                glosses.append(dict(sense_id=sense_ids[ids[e.external_id], i], position=position,
                                    lang=g.lang, text=g.text))
    db.execute(insert(DictionaryGloss), glosses)


def import_lexical_rows(rows: Iterator[DatasetInput | LexemeInput | None | SkipEntry],
                        db: Session | None = None, *, replace_active: bool = False,
                        batch_size: int = 500) -> dict:
    """Validate (db=None) or import within the caller's single transaction."""
    if not 1 <= batch_size <= 1000:
        raise ValueError("Invalid batch size")
    meta = next(rows)
    if not isinstance(meta, DatasetInput):
        raise ValueError("Missing dataset metadata")
    counts = dict(dataset=meta.key, version=meta.version, source_entries=0,
                  lexemes=0, senses=0, glosses=0, skipped_no_translations=0)
    dataset = None
    if db is not None:
        existing = db.scalars(select(DictionaryDataset).where(DictionaryDataset.key == meta.key)).all()
        if any(r.version == meta.version for r in existing):
            raise ValueError("Dataset revision already exists")
        if any(r.enabled for r in existing) and not replace_active:
            raise ValueError("An active revision already exists; use --replace-active to replace it")
        dataset = DictionaryDataset(**meta.model_dump(mode="json"))
        db.add(dataset)
        db.flush()
    pending = []
    seen_ids = set()
    for entry in rows:
        counts["source_entries"] += 1
        if isinstance(entry, SkipEntry):
            key = "skipped_" + entry.reason
            counts[key] = counts.get(key, 0) + 1
            continue
        if entry is None:
            counts["skipped_no_translations"] += 1
            continue
        if entry.external_id in seen_ids:
            raise ValueError(f"Duplicate external_id: {entry.external_id}")
        seen_ids.add(entry.external_id)
        counts["lexemes"] += 1
        counts["senses"] += len(entry.senses)
        counts["glosses"] += sum(len(s.glosses) for s in entry.senses)
        if dataset is not None:
            pending.append(entry)
            if len(pending) >= batch_size:
                _batch(db, dataset.id, pending)
                pending.clear()
    if not counts["lexemes"]:
        raise ValueError("No translated entries in source")
    if dataset is not None:
        if pending:
            _batch(db, dataset.id, pending)
        if replace_active:
            db.execute(update(DictionaryDataset).where(DictionaryDataset.key == meta.key,
                                                       DictionaryDataset.id != dataset.id)
                       .values(enabled=False))
    return counts
