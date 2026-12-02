"""Импорт уровней слов (JLPT N5–N1 / TOPIK 1–6) из CSV с колонками: word,level[,reading,gloss_en].

Запуск:  docker compose exec api python -m scripts.import_levels ja /tmp/jlpt.csv
Если слова нет в словаре, оно будет добавлено (полезно для корейского, где нет готового словаря).
"""
import csv
import sys

from sqlalchemy import select

from app.db import Base, SessionLocal, engine
from app.models import DictEntry
from app.nlp.levels import normalize


def main(lang: str, path: str) -> None:
    Base.metadata.create_all(engine)
    updated = added = 0
    with SessionLocal() as db, open(path, encoding="utf-8-sig", newline="") as f:
        for row in csv.DictReader(f):
            word, level = (row.get("word") or "").strip(), normalize(lang, row.get("level"))
            if not word or not level:
                continue
            entries = db.scalars(select(DictEntry).where(DictEntry.lang == lang, DictEntry.headword == word)).all()
            if entries:
                for e in entries:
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
    main(sys.argv[1], sys.argv[2])
