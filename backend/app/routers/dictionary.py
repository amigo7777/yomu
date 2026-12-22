import logging
import json
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field, StrictInt, model_validator
from sqlalchemy.orm import Session

from .. import kb
from ..db import get_db
from ..deps import get_current_user
from ..models import User
from ..providers import FallbackTranslator, get_translator
from ..providers.languages import SourceLanguage, TargetLanguage, default_target, requires_local, supports_local, validate_pair
from ..config import settings
from .translate import cached
from ..providers.cache_key import translation_cache_key
from ..providers.word_batch import clean_gloss
from ..context_lookup_schemas import SentenceAlignmentIn
from ..nlp.expressions import ExpressionMatch
from ..kb.word_meanings import meanings

log = logging.getLogger(__name__)
router = APIRouter(tags=["dictionary"])


class LookupIn(BaseModel):
    lang: SourceLanguage
    token: dict  # токен из текста книги: s, l, r, ro, p, pl, n, m
    context: str | None = Field(default=None, max_length=500)
    target_lang: TargetLanguage | None = None

    @model_validator(mode="after")
    def check_pair(self):
        if self.target_lang is None:
            self.target_lang = default_target(self.lang)
        validate_pair(self.lang, self.target_lang)
        return self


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

    target = body.target_lang or default_target(body.lang)

    def mt(word: str, context: str | None) -> tuple[str, str]:
        if requires_local(body.lang, target) and not supports_local(
            settings.translation_provider, settings.translation_fallback.strip().lower(),
        ):
            raise ValueError("This translation pair requires local MADLAD/NLLB providers")
        # Distinguish languages, provider configuration, model and legacy
        # context-sensitive provider requests. Never read old unscoped keys.
        remote = "claude" in (settings.translation_provider, settings.translation_fallback.strip().lower())
        key = "word-v3:" + translation_cache_key(word, body.lang, False, target)
        if remote:
            key += json.dumps(context, ensure_ascii=False)

        def compute():
            translator = get_translator()
            if isinstance(translator, FallbackTranslator):
                text, source = translator.translate_word_with_source(word, body.lang, context, target_lang=target)
            elif target == "ru" and body.lang in ("ja", "ko"):
                text, source = translator.translate_word(word, body.lang, context), translator.name
            else:
                text, source = translator.translate_word(word, body.lang, context, target_lang=target), translator.name
            return {"v": clean_gloss(word, text, target), "source": source}

        value = cached(db, key, compute, cacheable=lambda v: bool(v["v"]))
        if not value["v"]:
            raise ValueError("No suitable word translation")
        return value["v"], value["source"]

    return kb.resolve(db, body.lang, tok, body.context, mt, target_lang=target)


# This is a separate, optional read request: it never changes the translation
# or its cache and never delays the /translate response itself.

class WordMeaningsIn(BaseModel):
    lang: SourceLanguage
    target_lang: TargetLanguage
    text: str = Field(min_length=1, max_length=3000)
    translation: str = Field(min_length=1, max_length=12000)
    alignment: SentenceAlignmentIn | None = None
    offset: StrictInt = Field(default=0, ge=0, le=3000)

    @model_validator(mode="after")
    def check_pair(self):
        validate_pair(self.lang, self.target_lang)
        if not self.text.strip() or not self.translation.strip():
            raise ValueError("Text and translation must not be blank")
        return self


class WordMeaningOut(BaseModel):
    index: int
    surface: str
    lemma: str
    text: str | None
    lang: TargetLanguage | None
    kind: Literal["grammar", "name", "context", "dictionary", "auto", "unavailable"]
    source: str | None


class WordMeaningsOut(BaseModel):
    source_lang: SourceLanguage
    target_lang: TargetLanguage
    offset: int
    total: int
    next_offset: int | None
    words: list[WordMeaningOut]
    expressions: list[ExpressionMatch] = Field(default_factory=list)


@router.post("/lookup/meanings", response_model=WordMeaningsOut)
def lookup_meanings(body: WordMeaningsIn, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    try:
        return meanings(db, body.lang, body.text, body.target_lang, body.translation,
                        body.alignment.model_dump() if body.alignment else None, body.offset)
    except ValueError as e:
        raise HTTPException(422, str(e)) from e


class DictionarySourceOut(BaseModel):
    key: str
    version: str
    title: str
    source_url: str | None
    license_name: str
    license_url: str | None
    attribution: str


@router.get("/dictionary/sources", response_model=list[DictionarySourceOut])
def dictionary_sources(db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    from sqlalchemy import select
    from ..kb.lexicon_models import DictionaryDataset
    return db.scalars(select(DictionaryDataset).where(DictionaryDataset.enabled.is_(True))
                      .order_by(DictionaryDataset.key, DictionaryDataset.version)).all()
