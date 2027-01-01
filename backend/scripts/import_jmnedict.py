"""Импорт имён и топонимов из JMnedict (официальный XML: JMnedict.xml или .xml.gz) в таблицу name_entries.

Источник: http://www.edrdg.org/enamdict/enamdict_doc.html (JMnedict). Лицензия данных — CC BY-SA 4.0 (EDRDG);
перед публикацией проекта проверьте условия и укажите авторство.

  docker compose cp JMnedict.xml.gz api:/tmp/JMnedict.xml.gz
  docker compose exec api python -m scripts.import_jmnedict /tmp/JMnedict.xml.gz
"""
import gzip
import io
import re
import sys
import xml.etree.ElementTree as ET

from sqlalchemy import delete, insert

from app.db import SessionLocal, engine
from app.migrate import require_schema_head
from app.kb.models import NameEntry

_STD = {"amp", "lt", "gt", "quot", "apos"}


def _read(path: str) -> bytes:
    opener = gzip.open if path.endswith(".gz") else open
    with opener(path, "rb") as f:
        raw = f.read().decode("utf-8")
    raw = re.sub(r"<!DOCTYPE.*?\]>", "", raw, flags=re.S)  # внутренний DTD с сущностями убираем

    def ent(m: re.Match) -> str:
        return m.group(0) if m.group(1) in _STD else m.group(1)  # &surname; → surname

    return re.sub(r"&([A-Za-z0-9_-]+);", ent, raw).encode("utf-8")


def main(path: str) -> None:
    require_schema_head(engine)
    rows: list[dict] = []
    total = 0
    with SessionLocal() as db:
        db.execute(delete(NameEntry))
        db.commit()
        for _, el in ET.iterparse(io.BytesIO(_read(path))):
            if el.tag != "entry":
                continue
            kebs = [k.findtext("keb") for k in el.findall("k_ele") if k.findtext("keb")]
            rebs = [r.findtext("reb") for r in el.findall("r_ele") if r.findtext("reb")]
            types = sorted({t.text for tr in el.findall("trans") for t in tr.findall("name_type") if t.text})
            gloss = next((d.text for tr in el.findall("trans") for d in tr.findall("trans_det") if d.text), None)
            for head in kebs or rebs:
                for reb in rebs:
                    rows.append({"headword": head, "reading": reb, "types": types, "gloss": (gloss or "")[:200] or None})
            el.clear()
            if len(rows) >= 5000:
                db.execute(insert(NameEntry), rows)
                db.commit()
                total += len(rows)
                rows = []
        if rows:
            db.execute(insert(NameEntry), rows)
            db.commit()
            total += len(rows)
    print(f"Импортировано записей имён: {total}")


if __name__ == "__main__":
    main(sys.argv[1])
