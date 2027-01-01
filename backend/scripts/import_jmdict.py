"""Импорт словаря JMdict (формат jmdict-simplified, JSON) в таблицу dict_entries.

Скачайте jmdict-simplified: https://github.com/scriptin/jmdict-simplified/releases
(файл jmdict-eng-*.json — английские значения; jmdict-all-*.json добавит русские, где они есть).

Запуск:  docker compose exec api python -m scripts.import_jmdict /path/to/jmdict-eng.json
(файл сначала скопируйте в контейнер: docker compose cp file.json api:/tmp/jmdict.json)
"""
import json
import sys

from sqlalchemy import delete, insert

from app.db import SessionLocal, engine
from app.migrate import require_schema_head
from app.models import DictEntry

LANGS = {"eng": "en", "rus": "ru"}


def main(path: str) -> None:
    require_schema_head(engine)
    with open(path, encoding="utf-8") as f:
        words = json.load(f)["words"]
    rows = []
    for w in words:
        glosses: dict[str, list[str]] = {"en": [], "ru": []}
        for sense in w.get("sense", [])[:6]:
            by_lang: dict[str, list[str]] = {}
            for g in sense.get("gloss", []):
                code = LANGS.get(g.get("lang"))
                if code:
                    by_lang.setdefault(code, []).append(g["text"])
            for code, items in by_lang.items():
                glosses[code].append("; ".join(items))
        reading = w["kana"][0]["text"] if w.get("kana") else None
        heads = [k["text"] for k in w.get("kanji", [])] or [k["text"] for k in w.get("kana", [])]
        for h in heads[:3]:
            rows.append({"lang": "ja", "headword": h, "reading": reading, "glosses": glosses, "level": None})
    with SessionLocal() as db:
        db.execute(delete(DictEntry).where(DictEntry.lang == "ja", DictEntry.level.is_(None)))
        for i in range(0, len(rows), 5000):
            db.execute(insert(DictEntry), rows[i : i + 5000])
            db.commit()
    print(f"Импортировано записей: {len(rows)}")


if __name__ == "__main__":
    main(sys.argv[1])
