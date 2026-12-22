"""Read normalized lexical data without inferring cross-language sense links."""
from collections import defaultdict

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..nlp.dictionary_candidates import LexicalRecord, build_candidates, lookup_forms, source_sense_order, ORDERED_DATASETS
from ..nlp.wsd.senses import evidence_gloss, excluded_alternatives
from .lexicon_models import DictionaryDataset, DictionaryGloss, DictionaryLexeme, DictionarySense


def _krdict_band(dataset_key: str, note: str | None) -> str | None:
    if dataset_key != "krdict-ko" or not note:
        return None
    prefix = "KRDict vocabulary level: "
    return next((part[len(prefix):] for part in note.split(" | ")[:2]
                 if part.startswith(prefix)), None)


def native_records(db: Session, lang: str, heads: list[str]) -> list[LexicalRecord]:
    """One indexed read, preserving dataset revision, sense and individual gloss IDs.

    Semicolon-joined alternatives form one existing WSD candidate per sense and
    gloss language. Joining across different senses/sources is never allowed.
    """
    if not heads:
        return []
    stmt = (select(DictionaryLexeme, DictionarySense, DictionaryGloss, DictionaryDataset)
            .join(DictionaryDataset, DictionaryLexeme.dataset_id == DictionaryDataset.id)
            .join(DictionarySense, DictionarySense.lexeme_id == DictionaryLexeme.id)
            .join(DictionaryGloss, DictionaryGloss.sense_id == DictionarySense.id)
            .where(DictionaryLexeme.lang == lang, DictionaryLexeme.headword.in_(heads),
                   DictionaryDataset.enabled.is_(True))
            .order_by(DictionaryLexeme.id, DictionarySense.position, DictionaryGloss.lang, DictionaryGloss.position))
    groups = {}
    for row in db.execute(stmt).mappings().all():
        entry, sense, gloss, dataset = (row[cls] for cls in (
            DictionaryLexeme, DictionarySense, DictionaryGloss, DictionaryDataset))
        group = groups.setdefault(sense.id, (entry, sense, dataset, defaultdict(list), defaultdict(list)))
        group[3][gloss.lang].append(gloss.text)
        group[4][gloss.lang].append(gloss.id)
    return [LexicalRecord(
        "lexicon", entry.id, entry.headword, entry.reading,
        {code: ["; ".join(texts)] for code, texts in meanings.items()}, level=entry.level,
        dataset_key=dataset.key, dataset_version=dataset.version, external_id=entry.external_id,
        sense_id=sense.id, sense_position=sense.position, sense_pos=sense.pos, gloss_ids={code: tuple(values) for code, values in ids.items()},
        source_vocabulary_level=_krdict_band(dataset.key, sense.note),
    ) for entry, sense, dataset, meanings, ids in groups.values()]


def native_card(db: Session, lang: str, token: dict, target: str) -> dict | None:
    """Return compatible lexical data for one explicit gloss language."""
    return native_cards(db, lang, token).get(target)


def native_cards(db: Session, lang: str, token: dict) -> dict[str, dict]:
    """One indexed lookup; rank each gloss language independently."""
    records = native_records(db, lang, list(lookup_forms(token, lang)))
    candidates = build_candidates(lang, token, records)
    return {target: card for target in ("ru", "en", "ja", "ko") if target != lang
            and (card := _native_card(lang, target, records, candidates)) is not None}


def _native_card(lang, target, records, candidates) -> dict | None:
    valid = [c for c in candidates if c.gloss_lang == target and c.reading_match != "mismatch"]
    if not valid:
        return None
    if any(c.reading_match == "match" for c in valid):
        valid = [c for c in valid if c.reading_match == "match"]
    ordered = any(o.dataset_key in ORDERED_DATASETS for c in valid for o in c.origins)
    if ordered:
        valid.sort(key=lambda c: (c.form_match == "surface", source_sense_order(c)))
    by_sense = {r.sense_id: r for r in records}
    entries = []
    seen = set()
    for c in valid:
        for origin in c.origins:
            if origin.sense_id in seen:
                continue
            seen.add(origin.sense_id)
            r = by_sense[origin.sense_id]
            excluded = excluded_alternatives(c)
            entries.append({"headword": r.headword, "reading": r.reading, "level": r.level,
                            "en": r.glosses.get("en", []), "ru": r.glosses.get("ru", []),
                            "glosses": dict(r.glosses), "sense_id": r.sense_id,
                            "sense_position": r.sense_position, "sense_pos": r.sense_pos,
                            "dataset_key": r.dataset_key, "dataset_version": r.dataset_version,
                            "external_id": r.external_id, "source_vocabulary_level": r.source_vocabulary_level,
                            **({"excluded_alternatives": list(excluded)} if excluded else {})})
    return {"translation": "; ".join(dict.fromkeys(evidence_gloss(c, excluded_alternatives(c)) for c in valid[:1 if ordered else 3])),
            "translation_lang": target, "source": "dictionary", "trust": "dictionary",
            "entries": entries[:6], "level": next((r["level"] for r in entries if r["level"]), None),
            "notice": ("Словарные значения; точное значение зависит от контекста."
                       + (" Источник не содержит чтений: возможна неоднозначность омонимов."
                          if lang == "ja" and entries and entries[0]["dataset_key"] == "wikdict-ja-ru"
                          else "")
                       + (" Найдено по варианту написания словарной формы."
                          if valid[0].form_match in ("lemma_stress_variant", "lemma_yo_variant")
                          else ""))}
