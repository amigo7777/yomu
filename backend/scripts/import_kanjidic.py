"""Импорт иероглифов из KANJIDIC2 (kanjidic2.xml или .xml.gz) в таблицу kanji_entries.

Источник: https://www.edrdg.org/wiki/index.php/KANJIDIC_Project. Лицензия данных — CC BY-SA 4.0 (EDRDG);
перед публикацией проекта проверьте условия и укажите авторство.

  docker compose cp kanjidic2.xml.gz api:/tmp/kanjidic2.xml.gz
  docker compose exec api python -m scripts.import_kanjidic /tmp/kanjidic2.xml.gz

Русские значения (meanings_ru) на этом шаге пустые: их добавит этап обогащения.
"""
import gzip
import sys
import xml.etree.ElementTree as ET

from sqlalchemy import delete, insert

from app.db import SessionLocal, engine
from app.migrate import require_schema_head
from app.kb.models import KanjiEntry


def _int(v: str | None) -> int | None:
    return int(v) if v and v.isdigit() else None


def main(path: str) -> None:
    require_schema_head(engine)
    opener = gzip.open if path.endswith(".gz") else open
    rows: list[dict] = []
    total = 0
    with SessionLocal() as db, opener(path, "rb") as f:
        db.execute(delete(KanjiEntry))
        db.commit()
        for _, el in ET.iterparse(f):
            if el.tag != "character":
                continue
            literal = el.findtext("literal")
            if literal:
                misc = el.find("misc")
                rows.append({
                    "literal": literal,
                    "meanings_en": [m.text for m in el.iterfind(".//meaning") if "m_lang" not in m.attrib and m.text],
                    "meanings_ru": [],
                    "on_readings": [r.text for r in el.iterfind(".//reading[@r_type='ja_on']") if r.text],
                    "kun_readings": [r.text for r in el.iterfind(".//reading[@r_type='ja_kun']") if r.text],
                    "strokes": _int(misc.findtext("stroke_count")) if misc is not None else None,
                    "grade": _int(misc.findtext("grade")) if misc is not None else None,
                })
            el.clear()
            if len(rows) >= 2000:
                db.execute(insert(KanjiEntry), rows)
                db.commit()
                total += len(rows)
                rows = []
        if rows:
            db.execute(insert(KanjiEntry), rows)
            db.commit()
            total += len(rows)
    print(f"Импортировано иероглифов: {total}")


if __name__ == "__main__":
    main(sys.argv[1])
