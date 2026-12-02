import logging

from fastapi import APIRouter, Depends, Query
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..db import get_db
from ..deps import get_current_user
from ..models import DictEntry, User
from ..providers import get_translator
from .translate import cached

log = logging.getLogger(__name__)
router = APIRouter(tags=["dictionary"])


@router.get("/lookup")
def lookup(
    lang: str = Query(pattern="^(ja|ko)$"),
    word: str = Query(min_length=1, max_length=200),
    surface: str | None = None,
    context: str | None = Query(default=None, max_length=500),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    heads = [word] + ([surface] if surface and surface != word else [])
    rows = db.scalars(
        select(DictEntry).where(DictEntry.lang == lang, DictEntry.headword.in_(heads)).limit(6)
    ).all()
    entries = [
        {"headword": e.headword, "reading": e.reading, "en": (e.glosses or {}).get("en", []),
         "ru": (e.glosses or {}).get("ru", []), "level": e.level}
        for e in rows
    ]
    translation, error, source = None, None, None
    try:
        translator = get_translator()
        source = translator.name
        # перевод слова кэшируется по самому слову; Claude учитывает контекст, поэтому ключ включает его
        key = f"w:{lang}:{source}:{word}" + (f":{context}" if source == "claude" and context else "")
        translation = cached(
            db, key, lambda: {"v": translator.translate_word(word, lang, context)}
        )["v"]
    except Exception as e:
        log.warning("Перевод слова не получен: %s", e)
        error = str(e)
    return {"word": word, "entries": entries, "translation": translation, "source": source, "error": error}
