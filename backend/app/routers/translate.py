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
from ..nlp.grammar_patterns import RULE_VERSION as JA_GRAMMAR_VERSION
from ..nlp.alignment.service import alignment_requested, try_alignment
from ..providers import get_translator
from ..providers.cache_key import translation_cache_key
from ..providers.concurrency import SingleFlight
from ..providers.languages import LOCAL_PROVIDERS, supports_local
from ..schemas import TranslateIn

log = logging.getLogger(__name__)
router = APIRouter(tags=["translate"])
_cache_flights = SingleFlight()


def cached(db: Session, key: str, fn, *, cacheable=lambda value: True, admissible=lambda value: True):
    k = hashlib.sha256(key.encode()).hexdigest()
    row = db.get(TranslationCache, k)
    if row and admissible(row.value):
        return row.value

    def compute_or_read():
        # End the first read transaction before rechecking: another flight
        # may have finished after our miss but before our registration.
        db.rollback()
        row = db.get(TranslationCache, k)
        if row and admissible(row.value):
            return row.value
        # Both call sites have performed reads only. Do not retain a pool
        # connection during queueing/generation, especially on cold load.
        db.rollback()
        value = fn()
        if cacheable(value):
            db.merge(TranslationCache(key=k, value=value))
            db.commit()
        return value

    return _cache_flights.run(k, compute_or_read, on_join=db.rollback,
                              timeout_seconds=settings.madlad_queue_timeout_seconds)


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
    if not supports_local(
        settings.translation_provider, settings.translation_fallback.strip().lower(),
    ):
        raise HTTPException(503, "Only approved local translation providers are allowed")
    # Legacy explain=true stays accepted; all analysis is rule-based and local.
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
            if body.lang == "ja":
                result["grammar_rule_version"] = JA_GRAMMAR_VERSION
        # word_levels may have opened a new read transaction.
        db.rollback()
        translator = get_translator()
        detailed = translator.translate_detailed(text, body.lang, target_lang=target_lang)
        if (detailed.source_lang != body.lang or detailed.target_lang != target_lang
                or detailed.source_text != text or detailed.provider not in LOCAL_PROVIDERS):
            raise ValueError("Translation result does not match the requested pair/text or allowed provider")
        if not isinstance(detailed.translation, str) or not detailed.translation.strip():
            raise RuntimeError("Local translator returned an empty translation")
        result["translation"], result["source"] = detailed.translation, detailed.provider
        result["alignment"] = try_alignment(detailed) if align else None
        return result

    key = translation_cache_key(text, body.lang, False, target_lang)
    key += source_module.cache_suffix
    if align:
        # Separate translation-only and aligned results within the new cache namespace.
        version = "alignment-en-v1" if target_lang == "en" else "alignment-v1"
        key += f":{version}:" + settings.translation_alignment_model
    try:
        value = cached(db, key, compute,
                       cacheable=lambda value: not align or value.get("alignment") is not None,
                       admissible=lambda value: isinstance(value, dict) and value.get("source") in LOCAL_PROVIDERS
                       and isinstance(value.get("translation"), str) and bool(value["translation"].strip()))
        # Cached translations predate the new Japanese forms. Refresh just
        # the lightweight rules on old rows, preserving MT and alignment.
        # Do not mutate the shared cached dict or force another model call.
        if body.lang == "ja" and value.get("grammar_rule_version") != JA_GRAMMAR_VERSION:
            value = {**value, "grammar_patterns": source_module.grammar(nlp.analyze("ja", text)),
                     "grammar_offset_encoding": "unicode_codepoint", "grammar_rule_version": JA_GRAMMAR_VERSION}
        if body.lang == "ko" and isinstance(value.get("words"), list):
            value = {**value, "words": grammar.correct_cached_ko_words(value["words"])}
        # Add requested language metadata on every response.
        return {**value, "source_lang": body.lang, "target_lang": target_lang}
    except RuntimeError as e:
        raise HTTPException(503, str(e))
    except Exception as e:
        log.exception("Ошибка перевода")
        raise HTTPException(502, f"Не удалось перевести: {e}")
