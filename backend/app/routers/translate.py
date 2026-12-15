import hashlib
import logging

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import nlp
from ..config import settings
from ..db import get_db
from ..deps import get_current_user
from ..models import DictEntry, TranslationCache, User
from ..nlp import grammar, levels
from ..nlp.grammar_patterns import recognize
from ..nlp.alignment.service import alignment_requested, try_alignment
from ..providers import get_explainer, get_translator
from ..providers.cache_key import translation_cache_key
from ..schemas import TranslateIn

log = logging.getLogger(__name__)
router = APIRouter(tags=["translate"])


def cached(db: Session, key: str, fn, *, cacheable=lambda value: True):
    k = hashlib.sha256(key.encode()).hexdigest()
    row = db.get(TranslationCache, k)
    if row:
        return row.value
    value = fn()
    if cacheable(value):
        db.merge(TranslationCache(key=k, value=value))
        db.commit()
    return value


def word_levels(db: Session, lang: str, lemmas: list[str]) -> dict[str, str]:
    if not lemmas:
        return {}
    rows = db.execute(
        select(DictEntry.headword, DictEntry.level)
        .where(DictEntry.lang == lang, DictEntry.headword.in_(set(lemmas)), DictEntry.level.is_not(None))
    ).all()
    return {h: l for h, l in rows}


@router.post("/translate")
def translate(body: TranslateIn, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    text = body.text.strip()
    explainer = get_explainer() if body.explain else None

    align = alignment_requested(body.lang, text)

    def compute():
        tokens = nlp.analyze(body.lang, text)
        words = grammar.describe(tokens)
        lv = word_levels(db, body.lang, [w["lemma"] for w in words])
        for w in words:
            w["level"] = lv.get(w["lemma"])
        result = {"words": words, "level": levels.hardest(body.lang, list(lv.values())), "notes": [], "tip": "", "explained": False}
        if body.lang == "ja":
            result["grammar_patterns"] = recognize(tokens)
            result["grammar_offset_encoding"] = "unicode_codepoint"
        translated = False
        if explainer:
            try:
                ex = explainer.explain(text, body.lang, words)
                if ex.get("translation"):
                    result["translation"], result["source"] = ex["translation"], explainer.name
                    translated = True
                result["notes"] = ex.get("notes") or []
                result["tip"] = ex.get("tip") or ""
                result["explained"] = True
                result["level"] = ex.get("level") or result["level"]
            except Exception:
                log.exception("Объяснение не получено, показываем разбор по правилам")
        if not translated:
            translator = get_translator()
            if align:
                detailed = translator.translate_detailed(text, body.lang)
                result["translation"], result["source"] = detailed.translation, detailed.provider
                result["alignment"] = try_alignment(detailed)
            else:
                result["translation"], result["source"] = translator.translate(text, body.lang), translator.name
        if align and translated:
            result["alignment"] = None
        return result

    key = translation_cache_key(text, body.lang, body.explain and explainer is not None)
    if body.lang == "ja":
        key += ":ja-nlp-v2:grammar-v1"
    if align:
        key += ":alignment-v1:" + settings.translation_alignment_model
    try:
        return cached(db, key, compute,
                      cacheable=lambda value: not align or value.get("alignment") is not None)
    except RuntimeError as e:
        raise HTTPException(503, str(e))
    except Exception as e:
        log.exception("Ошибка перевода")
        raise HTTPException(502, f"Не удалось перевести: {e}")
