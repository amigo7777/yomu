"""Импорт уровней слов (JLPT N5–N1 / TOPIK 1–6) из CSV с колонками: word,level[,reading,gloss_en].

Запуск:  docker compose exec api python -m scripts.import_levels ja /tmp/jlpt.csv
Если слова нет в словаре, оно будет добавлено (полезно для корейского, где нет готового словаря).
Если у слова несколько записей с разными чтениями (認める: みとめる и したためる), а в CSV есть колонка reading,
уровень получают только записи с подходящим чтением. Перед импортом старые уровни этого языка сбрасываются
(чтобы не оставались уровни, проставленные всем омонимам подряд); флаг --keep оставляет их.
"""
import csv
import sys

from sqlalchemy import select, update

from app.db import SessionLocal, engine
from app.migrate import require_schema_head
from app.models import DictEntry
from app.nlp.levels import match_reading, normalize


def main(lang: str, path: str, keep: bool = False) -> None:
    require_schema_head(engine)
    updated = added = 0
    with SessionLocal() as db, open(path, encoding="utf-8-sig", newline="") as f:
        if not keep:
            db.execute(update(DictEntry).where(DictEntry.lang == lang).values(level=None))
        for row in csv.DictReader(f):
            word, level = (row.get("word") or "").strip(), normalize(lang, row.get("level"))
            if not word or not level:
                continue
            entries = db.scalars(select(DictEntry).where(DictEntry.lang == lang, DictEntry.headword == word)).all()
            if entries:
                hit = match_reading([e.reading for e in entries], row.get("reading"))
                for i, e in enumerate(entries):
                    if not hit or i in hit:
                        e.level = level
                updated += 1
            else:
                gl = (row.get("gloss_en") or "").strip()
                db.add(DictEntry(lang=lang, headword=word, reading=(row.get("reading") or None),
                                 glosses={"en": [gl] if gl else [], "ru": []}, level=level))
                added += 1
        db.commit()
    print(f"Обновлено: {updated}, добавлено: {added}")


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2], keep="--keep" in sys.argv[3:])
