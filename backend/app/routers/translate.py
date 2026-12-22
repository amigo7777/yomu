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
from ..nlp.alignment.service import alignment_requested, try_alignment
from ..providers import get_explainer, get_translator
from ..providers.cache_key import translation_cache_key
from ..providers.languages import requires_local, supports_local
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
    target_lang = body.target_lang
    source_module = nlp.get_source_module(body.lang)
    if requires_local(body.lang, target_lang) and not supports_local(
        settings.translation_provider, settings.translation_fallback.strip().lower(),
    ):
        raise HTTPException(503, "This translation pair requires local MADLAD/NLLB providers")
    # Legacy explanations support only the original JA/KO → RU directions.
    explainer = get_explainer() if body.explain and not requires_local(body.lang, target_lang) else None

    align = alignment_requested(body.lang, text, target_lang)

    def compute():
        tokens = nlp.analyze(body.lang, text)
        words = grammar.describe(tokens)
        lv = {} if body.lang == "ru" else word_levels(db, body.lang, [w["lemma"] for w in words])
        if body.lang == "en":
            lv = {lemma: normalized for lemma, level in lv.items()
                  if (normalized := levels.normalize("en", level)) is not None}
        for w in words:
            w["level"] = lv.get(w["lemma"])
        result = {"words": words, "level": levels.hardest(body.lang, list(lv.values())), "notes": [], "tip": "", "explained": False}
        if source_module.grammar is not None:
            result["grammar_patterns"] = source_module.grammar(tokens)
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
            if requires_local(body.lang, target_lang):
                detailed = translator.translate_detailed(text, body.lang, target_lang=target_lang)
                if (detailed.source_lang != body.lang or detailed.target_lang != target_lang
                        or detailed.source_text != text):
                    raise ValueError("Translation result does not match the requested language pair/text")
                result["translation"], result["source"] = detailed.translation, detailed.provider
                result["alignment"] = try_alignment(detailed) if align else None
            elif align:
                detailed = translator.translate_detailed(text, body.lang)
                result["translation"], result["source"] = detailed.translation, detailed.provider
                result["alignment"] = try_alignment(detailed)
            else:
                result["translation"], result["source"] = translator.translate(text, body.lang), translator.name
        if align and translated:
            result["alignment"] = None
        return result

    key = translation_cache_key(text, body.lang, body.explain and explainer is not None, target_lang)
    key += source_module.cache_suffix
    if align:
        # Keep ja->ru cache keys byte-for-byte unchanged. English gets its
        # own version, separate from the pre-6.2 translation-only cache.
        version = "alignment-en-v1" if target_lang == "en" else "alignment-v1"
        key += f":{version}:" + settings.translation_alignment_model
    try:
        value = cached(db, key, compute,
                       cacheable=lambda value: not align or value.get("alignment") is not None)
        if body.lang == "ko" and isinstance(value.get("words"), list):
            value = {**value, "words": grammar.correct_cached_ko_words(value["words"])}
        # Add language metadata on read, including legacy Russian cache entries.
        return {**value, "source_lang": body.lang, "target_lang": target_lang}
    except RuntimeError as e:
        raise HTTPException(503, str(e))
    except Exception as e:
        log.exception("Ошибка перевода")
        raise HTTPException(502, f"Не удалось перевести: {e}")
