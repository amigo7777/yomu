import logging

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from .. import kb
from ..db import get_db
from ..deps import get_current_user
from ..models import User
from ..providers import get_translator
from ..providers.languages import SourceLanguage, default_target, requires_local, supports_local
from ..config import settings
from .translate import cached
from ..providers.cache_key import translation_cache_key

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

    target = default_target(body.lang)

    def mt(word: str, context: str | None) -> tuple[str, str]:
        if requires_local(body.lang, target) and not supports_local(
            settings.translation_provider, settings.translation_fallback.strip().lower(),
        ):
            raise ValueError("This translation pair requires local MADLAD/NLLB providers")
        translator = get_translator()
        if body.lang == "ru":
            # Keep source, target and actual configured model identity separate
            # from historical Russian-gloss cache keys.
            key = "word-v2:" + translation_cache_key(word, body.lang, False, target)
            def compute():
                text = translator.translate_word(word, body.lang, context, target_lang=target)
                return {"v": text, "source": translator.name}
            value = cached(db, key, compute)
            return value["v"], value["source"]
        # перевод слова кэшируется по самому слову; Claude учитывает контекст, поэтому ключ включает его
        key = f"w:{body.lang}:{translator.name}:{word}" + (f":{context}" if translator.name == "claude" and context else "")
        value = cached(db, key, lambda: {"v": translator.translate_word(word, body.lang, context)})
        return value["v"], translator.name

    return kb.resolve(db, body.lang, tok, body.context, mt)
