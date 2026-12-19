import logging

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from .. import kb
from ..db import get_db
from ..deps import get_current_user
from ..models import User
from ..providers import get_translator
from ..providers.languages import SourceLanguage, supports_local
from ..config import settings
from .translate import cached

log = logging.getLogger(__name__)
router = APIRouter(tags=["dictionary"])


class LookupIn(BaseModel):
    lang: SourceLanguage
    token: dict  # токен из текста книги: s, l, r, ro, p, pl, n, m
    context: str | None = Field(default=None, max_length=500)


@router.post("/lookup")
def lookup(body: LookupIn, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    tok = body.token
    if not isinstance(tok.get("s"), str) or not tok["s"] or len(tok["s"]) > 200:
        raise HTTPException(422, "Некорректный токен")
    if not isinstance(tok.get("m", []), list) or len(tok.get("m", [])) > 30:
        raise HTTPException(422, "Некорректный токен")

    if body.lang == "en":
        from ..nlp.en import correct_legacy_token
        tok = correct_legacy_token(tok)

    def mt(word: str, context: str | None) -> tuple[str, str]:
        if body.lang == "en" and not supports_local(
            settings.translation_provider, settings.translation_fallback.strip().lower(),
        ):
            raise ValueError("English source requires local MADLAD/NLLB providers")
        translator = get_translator()
        # перевод слова кэшируется по самому слову; Claude учитывает контекст, поэтому ключ включает его
        key = f"w:{body.lang}:{translator.name}:{word}" + (f":{context}" if translator.name == "claude" and context else "")
        value = cached(db, key, lambda: {"v": translator.translate_word(word, body.lang, context)})
        return value["v"], translator.name

    return kb.resolve(db, body.lang, tok, body.context, mt)
