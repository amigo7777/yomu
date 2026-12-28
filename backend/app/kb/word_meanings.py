"""Bounded optional paragraph glosses: rules, contextual evidence, dictionary, batch MT."""
import hashlib
import logging
import threading
from collections import defaultdict
from dataclasses import asdict

from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import nlp
from ..config import settings
from ..models import TranslationCache
from ..nlp.dictionary_candidates import DictionaryCandidate, source_sense_order
from ..nlp.expressions import recognize as recognize_expressions
from ..nlp.wsd.context import build_context, word_occurrences
from ..nlp.wsd.resolver import WordSenseDisambiguator
from ..nlp.wsd.senses import evidence_gloss, excluded_alternatives
from ..providers import get_translator
from ..providers.cache_key import translation_cache_key
from ..providers.concurrency import InferenceBusy
from ..providers.languages import LOCAL_PROVIDERS, supports_local
from ..providers.word_batch import MAX_WORD_BATCH, clean_gloss
from . import _is_function_pos, english_articles, korean_translit, translit
from .candidates import DictionaryCandidateGenerator

log = logging.getLogger(__name__)
PAGE_SIZE = 32
# At most one optional MT page per API process; other callers still get
# grammar, contextual, dictionary and cached results immediately.
_BATCH_SLOT = threading.BoundedSemaphore(1)


def _word_result(index: int, token: dict) -> dict:
    return {
        "index": index, "surface": token["s"], "lemma": token["l"],
        "text": None, "lang": None, "kind": "unavailable", "source": None,
    }


def _fixed(lang: str, token: dict, target: str) -> tuple[str, str, str] | None:
    article = english_articles.article(token["s"], token["l"], token.get("p", "")) if lang == "en" else None
    if article:
        return article["title"] + " (обычно отдельно не переводится)", "ru", "grammar"
    if _is_function_pos(lang, token.get("p", "")):
        return "; ".join(dict.fromkeys(m.get("d", "") for m in token.get("m", []) if m.get("d"))) or token.get("pl", "Служебное слово"), "ru", "grammar"
    if token.get("n") and lang in ("ja", "ko"):
        if target == "ru":
            if lang == "ko":
                text, _ = korean_translit.name_reading(token["l"])
            else:
                reading = token.get("lr") or token.get("r")
                text = translit.to_cyrillic(reading) if reading else None
        else:
            text = token.get("ro") if target == "en" else None
        # Always keep name transliteration separate from lexical meanings.
        return (text, target, "name") if text else ("Имя собственное", "ru", "grammar")
    return None


def _dictionary(candidates: list[DictionaryCandidate], target: str) -> tuple[str, str] | None:
    valid = [c for c in candidates if c.gloss_lang == target and c.reading_match != "mismatch"]
    if not valid:
        return None
    # Prefer compatible readings; keep up to two alternatives, never imply
    # that lexical order alone resolves an ambiguous sense.
    if any(c.reading_match == "match" for c in valid):
        valid = [c for c in valid if c.reading_match == "match"]
    def rank(c):
        return (0 if any(o.source in ("dictionary", "lexicon") or o.status == "reviewed" for o in c.origins) else 1,
                c.form_match == "surface")
    valid.sort(key=lambda c: (rank(c), source_sense_order(c)))
    preferred = [c for c in valid if rank(c) == rank(valid[0])]
    text = "; ".join(list(dict.fromkeys(evidence_gloss(c, excluded_alternatives(c)) for c in preferred))[:2])
    source = "dictionary" if all(any(o.source in ("dictionary", "lexicon") for o in c.origins) for c in preferred[:2]) else "enrichment"
    return text, source


def _cache_key(word: str, lang: str, target: str) -> str:
    return hashlib.sha256(("word-gloss-batch-v1:" + translation_cache_key(word, lang, False, target)).encode()).hexdigest()


def _fill_missing(db: Session, missing: dict[str, list[dict]], lang: str, target: str) -> None:
    if not missing or not supports_local(settings.translation_provider, settings.translation_fallback.strip().lower()):
        return
    keys = {_cache_key(word, lang, target): word for word in missing}
    cached = dict(db.execute(select(TranslationCache.key, TranslationCache.value)
                             .where(TranslationCache.key.in_(list(keys)))).all())
    def apply(word, text, provider):
        for result in missing[word]:
            result.update(text=text, lang=target, kind="auto", source=provider)
    remaining = []
    for key, word in keys.items():
        value = cached.get(key) or {}
        text = clean_gloss(word, value.get("text"), target)
        provider = value.get("source")
        if text and provider in LOCAL_PROVIDERS:
            apply(word, text, provider)
        else:
            remaining.append((key, word))
    # Release the read transaction before optional local inference; do not
    # load a model if dictionary / cached values suffice.
    db.rollback()
    if not remaining:
        return
    if not _BATCH_SLOT.acquire(blocking=False):
        for _, word in remaining:
            for result in missing[word]:
                result["source"] = "busy"
        return
    try:
        try:
            translator = get_translator()
        except Exception:
            log.warning("Optional word gloss provider unavailable", exc_info=True)
            return
        writes = []
        for start in range(0, len(remaining), MAX_WORD_BATCH):
            batch = remaining[start:start+MAX_WORD_BATCH]
            words = [word for _, word in batch]
            try:
                provider, texts = translator.translate_word_batch(words, lang, target_lang=target)
                if provider not in LOCAL_PROVIDERS or len(texts) != len(batch):
                    raise ValueError("Invalid word batch response")
                for (key, word), raw in zip(batch, texts):
                    text = clean_gloss(word, raw, target)
                    if text:
                        apply(word, text, provider)
                        writes.append(TranslationCache(key=key, value={"text": text, "source": provider}))
            except InferenceBusy:
                # Preserve completed batches; stop before competing with a
                # pending interactive translation for the remaining words.
                for _, word in remaining[start:]:
                    for result in missing[word]:
                        result["source"] = "busy"
                break
            except Exception:
                log.warning("Optional word gloss batch failed", exc_info=True)
        if writes:
            try:
                for row in writes:
                    db.merge(row)
                db.commit()
            except Exception:
                db.rollback()
                log.warning("Could not cache word glosses", exc_info=True)
    finally:
        _BATCH_SLOT.release()


def meanings(db: Session, lang: str, text: str, target: str, translation: str,
             alignment: dict | None, offset: int) -> dict:
    tokens = nlp.analyze(lang, text)
    occurrences = word_occurrences(text, tokens)
    # Full-text expressions only on the first page, independent of word MT.
    expressions = [asdict(m) for m in recognize_expressions(lang, text, tokens, target)] if offset == 0 else []
    page = occurrences[offset:offset+PAGE_SIZE]
    candidates = DictionaryCandidateGenerator(db).generate_many(lang, [o.token for o in page])
    words = []
    resolver = WordSenseDisambiguator()
    missing = defaultdict(list)
    for i, (occ, choices) in enumerate(zip(page, candidates), offset):
        tok = occ.token
        result = _word_result(i, tok)
        words.append(result)
        fixed = _fixed(lang, tok, target)
        if fixed:
            meaning, meaning_lang, kind = fixed
            result.update(text=meaning, lang=meaning_lang, kind=kind, source="rules")
            continue
        if choices and target in ("ru", "en"):
            try:
                context = build_context(text, lang, occurrences, i, translation=translation,
                                        target_lang=target, alignment=alignment)
                evidence = resolver.resolve(context, choices)
                if evidence.status == "suggested" and evidence.suggested_index is not None:
                    assessment = evidence.assessments[evidence.suggested_index]
                    matches = list(dict.fromkeys(m.target_text for m in assessment.matches))
                    if len(matches) == 1:
                        result.update(text=matches[0], lang=target, kind="context", source="lexical")
                        continue
            except ValueError:
                # Invalid/absent sentence boundaries must not prevent a dictionary gloss.
                pass
        gloss = _dictionary(choices, target)
        if gloss:
            value, source = gloss
            result.update(text=value, lang=target, kind="dictionary", source=source)
            continue
        lemma = tok.get("l")
        if lemma and len(lemma) <= 80 and any(c.isalpha() for c in lemma):
            missing[lemma].append(result)
    _fill_missing(db, missing, lang, target)
    end = offset + len(page)
    return {"source_lang": lang, "target_lang": target, "offset": offset,
            "total": len(occurrences), "next_offset": end if end < len(occurrences) else None,
            "words": words, "expressions": expressions}
