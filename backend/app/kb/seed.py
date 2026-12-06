"""Загрузка начального справочника служебных слов из JSON-файлов в таблицу grammar_items."""
import json
import logging
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from .models import GrammarItem

log = logging.getLogger(__name__)
DATA = Path(__file__).parent / "data"
FILES = {"ja": "grammar_ja.json", "ko": "grammar_ko.json"}


def load_seed(db: Session) -> None:
    for lang, name in FILES.items():
        path = DATA / name
        try:
            items = json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            log.exception("Не удалось прочитать справочник %s", path)
            continue
        added = updated = 0
        for it in items:
            try:
                row = db.scalar(select(GrammarItem).where(GrammarItem.lang == lang, GrammarItem.key == it["key"]))
                fields = dict(
                    aliases=it.get("aliases", []), kind=it["kind"], title=it["title"],
                    explanation=it["explanation"], examples=it.get("examples", []), level=it.get("level"),
                )
                if row is None:
                    db.add(GrammarItem(lang=lang, key=it["key"], source="seed", status="auto", **fields))
                    added += 1
                elif row.source == "seed" and row.status != "reviewed":
                    for k, v in fields.items():
                        setattr(row, k, v)
                    updated += 1
            except Exception:
                log.exception("Пропущена запись справочника: %r", it.get("key"))
        db.commit()
        log.info("Справочник %s: добавлено %d, обновлено %d", lang, added, updated)
