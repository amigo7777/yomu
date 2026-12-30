"""База знаний: цепочка обработчиков для карточки слова.

Порядок: служебные слова → имена → словарь → машинный перевод (последний запасной вариант).
Каждый ответ содержит kind (тип карточки), source и trust (степень доверия),
чтобы интерфейс показывал, откуда взят перевод.
"""
import re
from typing import Callable

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import DictEntry
from ..nlp.jamo import norm_jamo
from ..nlp.levels import normalize, match_reading
from . import english_articles, korean_translit, translit
from .models import Enrichment, GrammarItem, KanjiEntry, NameEntry
from .lexicon import native_cards
from ..providers.languages import default_target, validate_pair
from ..providers.word_batch import clean_gloss

_KANJI = re.compile(r"[\u3400-\u9fff々]")
_KATAKANA = re.compile(r"^[\u30a0-\u30ff]+$")
JA_FUNC = {"助詞", "助動詞", "接尾辞"}

NAME_LABELS = [
    ("surname", "Фамилия"), ("fem", "Женское имя"), ("masc", "Мужское имя"), ("given", "Имя"),
    ("place", "Топоним"), ("station", "Станция"), ("organization", "Организация"),
    ("company", "Компания"), ("person", "Известное лицо"),
]

MT = Callable[[str, str | None], tuple[str, str]]


def _is_function_pos(lang: str, pos: str) -> bool:
    if lang == "ja":
        return pos in JA_FUNC
    if lang != "ko":
        return False
    return pos[:1] in ("J", "E") or pos.startswith("XS") or pos in ("VCP", "VCN")


def _grammar_view(row: GrammarItem) -> dict:
    return {
        "reference_id": f"item:{row.key}",
        "title": row.title, "explanation": row.explanation, "examples": row.examples or [],
        "level": row.level, "kind": row.kind,
    }


def _find_grammar(db: Session, lang: str, keys: list[str | None], tag: str = "") -> GrammarItem | None:
    keys = [k for k in dict.fromkeys(k for k in keys if k)]
    if lang == "ko":
        keys = [norm_jamo(k) for k in keys]
        if tag:  # сначала точный ключ «форма@ТЕГ», например «ㄴ@ETM»
            keys = [f"{k}@{tag}" for k in keys] + keys
    for k in keys:
        row = db.scalar(select(GrammarItem).where(GrammarItem.lang == lang, GrammarItem.key == k).limit(1))
        if row:
            return row
    for k in keys:
        row = db.scalar(
            select(GrammarItem).where(GrammarItem.lang == lang, GrammarItem.aliases.contains([k])).limit(1)
        )
        if row:
            return row
    return None


def _grammar_for_form(
    db: Session, lang: str, surface: str | None, lemma: str | None, pos: str,
) -> GrammarItem | None:
    # UniDic distinguishes the attributive copula (な, lemma だ, 助動詞)
    # from sentence-final/prohibitive な (助詞). Do not fall back to the
    # homographic particle or the generic predicate article.
    if lang == "ja" and surface == "な" and lemma == "だ" and pos == "助動詞":
        return db.scalar(
            select(GrammarItem).where(
                GrammarItem.lang == lang, GrammarItem.key == "な@助動詞",
            ).limit(1)
        )
    return _find_grammar(db, lang, [lemma, surface], pos)


def _parts(db: Session, lang: str, tok: dict) -> list[dict]:
    morphs = tok.get("m") or []
    if not morphs or (len(morphs) == 1 and (lang not in ("en", "ru") or morphs[0].get("d") == tok.get("pl"))):
        return []
    out = []
    for m in morphs:
        kb = None
        if _is_function_pos(lang, str(m.get("p", ""))):
            row = _grammar_for_form(db, lang, m.get("f"), m.get("l"), str(m.get("p", "")))
            kb = _grammar_view(row) if row else None
        out.append({"form": m.get("f", ""), "label": m.get("d", ""), "kb": kb})
    return out


def _enriched(db: Session, kind: str, lang: str, keys: list[str]) -> dict[str, Enrichment]:
    """Значения, сгенерированные моделью. Проверенные человеком важнее, отклонённые и пустые не берём."""
    rows = db.scalars(
        select(Enrichment).where(
            Enrichment.kind == kind, Enrichment.lang == lang, Enrichment.key.in_(keys), Enrichment.status != "rejected"
        )
    ).all()
    out: dict[str, Enrichment] = {}
    for r in rows:
        if r.ru and (r.key not in out or r.status == "reviewed"):
            out[r.key] = r
    return out


def _kanji(db: Session, text: str) -> list[dict]:
    chars = list(dict.fromkeys(_KANJI.findall(text)))[:8]
    if not chars:
        return []
    rows = {r.literal: r for r in db.scalars(select(KanjiEntry).where(KanjiEntry.literal.in_(chars)))}
    gen = _enriched(db, "kanji", "ja", chars)
    return [
        {
            "literal": c, "meanings_en": rows[c].meanings_en[:4],
            "meanings_ru": (rows[c].meanings_ru or (gen[c].ru if c in gen else []))[:4],
            "on": rows[c].on_readings[:4], "kun": rows[c].kun_readings[:4], "strokes": rows[c].strokes,
        }
        for c in chars if c in rows
    ]


def _name_labels(types: list[str]) -> list[str]:
    labels = [label for key, label in NAME_LABELS if key in types]
    return labels or ["Имя собственное"]


def _name_card(db: Session, card: dict, tok: dict, s: str) -> dict:
    rows = db.scalars(select(NameEntry).where(NameEntry.headword == s).limit(12)).all()
    tok_read = translit.to_hiragana(str(tok.get("r") or ""))
    dict_reads = list(dict.fromkeys(translit.to_hiragana(r.reading) for r in rows))
    has_kanji = bool(_KANJI.search(s))
    if rows:
        primary = tok_read if tok_read in dict_reads else dict_reads[0]
        guessed = False
        types = [t for r in rows for t in (r.types or [])]
        kinds = _name_labels(types)
        notice = "Имя собственное не переводится: показана транслитерация."
        if len(dict_reads) > 1:
            notice += " У этого написания несколько возможных чтений."
        source, trust = "jmnedict", "dictionary"
    else:
        primary = tok_read or translit.to_hiragana(s)
        guessed = has_kanji
        kinds = ["Имя собственное"]
        notice = "Имя собственное не переводится: показана транслитерация."
        if guessed:
            notice += " Чтение определено программой и может быть неточным: у имён оно часто нестандартное."
        source, trust = "rules", "auto"
    alts = [
        {"reading": r, "translit": translit.to_cyrillic(r)} for r in dict_reads if r != primary
    ][:4]
    sound = translit.to_cyrillic(primary) or None
    card.update(
        kind="name", source=source, trust=trust, reading=primary,
        translation=sound, translation_lang="ru" if sound else None,
        name={"kinds": kinds, "translit": sound, "alternatives": alts, "guessed": guessed},
        notice=notice,
    )
    return card


def resolve(db: Session, lang: str, tok: dict, context: str | None, mt: MT,
            *, target_lang: str | None = None) -> dict:
    target = target_lang or default_target(lang)
    validate_pair(lang, target)
    s = str(tok.get("s", ""))[:200]
    lemma = str(tok.get("l") or s)[:200]
    pos = str(tok.get("p") or "")
    card: dict = {
        "kind": "word", "source": None, "trust": "auto", "title": s, "lemma": lemma,
        "reading": tok.get("r") or None, "romanization": tok.get("ro") or None, "pos": tok.get("pl") or None,
        "source_lang": lang, "target_lang": target, "translation_lang": None,
        "supplemental_glosses": [], "translation": None, "level": None, "grammar": None, "name": None, "entries": [], "parts": [],
        "kanji": _kanji(db, s) if lang != "ru" else [], "notice": None,
    }

    # An article is a grammatical determination rather than an isolated
    # lexical meaning. Check the actual analyzer POS before any MT/cache.
    article = english_articles.article(s, lemma, pos) if lang == "en" else None
    if article is not None:
        card.update(kind="grammar", source="rules", trust="curated", grammar=article)
        return card

    # 1. Служебные слова: не переводим машиной, а объясняем по справочнику
    if _is_function_pos(lang, pos):
        row = _grammar_for_form(db, lang, s, lemma, pos)
        if row:
            card.update(kind="grammar", source="kb", trust="curated", grammar=_grammar_view(row), level=row.level)
        else:
            card["notice"] = "Служебное слово: в справочнике пока нет статьи. Машинный перевод для таких слов не используется."
        return card

    card["parts"] = _parts(db, lang, tok)

    # 2. Имена собственные
    if tok.get("n") and lang in ("ja", "ko"):
        if lang == "ja":
            return _name_card(db, card, tok, s)
        # Korean tokens may include an attached case/topic particle.
        # Transcribe the proper-name lemma rather than the whole inflected token.
        sound, guessed = korean_translit.name_reading(lemma)
        notice = ("Приблизительная передача произношения кириллицей; для имён возможны другие варианты."
                  if sound and guessed else "Устоявшееся русское написание." if sound
                  else "Кириллическое чтение не определено. Показана романизация, если она доступна.")
        card.update(
            kind="name", source="rules", trust="auto" if guessed else "curated",
            translation=sound, translation_lang="ru" if sound else None,
            name={"kinds": ["Имя собственное"], "translit": sound, "alternatives": [], "guessed": guessed},
            notice=notice,
        )
        return card

    # 3. Rank dictionary senses independently for each language. Never
    # translate a dictionary gloss through another language or join senses
    # from independent datasets.
    native_by_lang = native_cards(db, lang, tok)
    native = native_by_lang.get(target)
    heads = list(dict.fromkeys([lemma, s]))
    rows = []
    if native is None or lang in ("ja", "ko"):
        rows = db.scalars(
            select(DictEntry).where(DictEntry.lang == lang, DictEntry.headword.in_(heads))
            .order_by(DictEntry.level.is_(None), DictEntry.id).limit(6)
        ).all()

    eligible = rows
    if lang == "ja":
        def reading_for(row):
            return ((tok.get("lr") or (tok.get("r") if lemma == s else None))
                    if row.headword == lemma else tok.get("r"))
        matched = [r for r in rows if match_reading([r.reading], reading_for(r))]
        # Exclude an explicitly incompatible reading, but preserve legacy
        # records whose reading or analyzer lemma reading is unknown.
        eligible = matched or [r for r in rows if not r.reading or not reading_for(r)]
    elif lang == "ko":
        eligible = [r for r in rows if r.headword == lemma] or rows

    def glosses(row, code):
        return [g for g in (row.glosses or {}).get(code, []) if isinstance(g, str) and g.strip()]

    # Supplementary glosses are labelled by their actual language and dataset.
    # Do not advertise a relationship to the selected target sense.
    for code in ("ru", "en", "ja", "ko"):
        if code in (lang, target):
            continue
        alternate = native_by_lang.get(code)
        values = ([alternate["translation"]] if alternate else []) + [
            g for r in eligible for g in glosses(r, code)]
        if values:
            datasets = sorted({e["dataset_key"] for e in alternate["entries"] if e.get("dataset_key")}) if alternate else []
            card["supplemental_glosses"].append({
                "lang": code, "values": list(dict.fromkeys(values))[:6],
                "dataset_keys": datasets,
            })

    if native is not None and lang in ("ja", "ko"):
        if lang == "ja" and all(e["dataset_key"] == "wikdict-ja-ru" for e in native["entries"]):
            # WikDict lacks readings: prefer a compatible legacy dictionary
            # entry only if it actually has a gloss in the requested language.
            if any(glosses(r, target) for r in matched):
                native = None
                eligible = matched
            elif matched:
                card["supplemental_en"] = list(dict.fromkeys(
                    g for r in matched for g in glosses(r, "en")
                ))[:6]
        if native is not None and not native["level"]:
            native["level"] = next((level for r in eligible if (level := normalize(lang, r.level))), None)

    if native is not None:
        card.update(native)
    else:
        card["entries"] = [
            {"headword": e.headword, "reading": e.reading, "en": glosses(e, "en"),
             "ru": glosses(e, "ru"), "level": e.level,
             "glosses": {code: glosses(e, code) for code in ("ru", "en", "ja", "ko")}}
            for e in eligible
        ] if lang != "ru" else []
        card["level"] = next((e.level for e in eligible if e.level), None) if lang != "ru" else None
        values = [g for e in eligible for g in glosses(e, target)]
        if values:
            card.update(translation="; ".join(values[:3]), translation_lang=target,
                        source="dictionary" if lang in ("en", "ru") else "jmdict", trust="dictionary")

    if lang in ("en", "ru"):
        card["level"] = normalize(lang, card["level"])
        for entry in card["entries"]:
            entry["level"] = normalize(lang, entry["level"])
    caution = "Морфологический разбор по словарю; для омонимов возможны другие варианты." if lang == "ru" else ""
    if card["translation"]:
        if caution:
            card["notice"] = " ".join(filter(None, (card["notice"], caution)))
        return card

    # Legacy enrichment is explicitly Russian only.
    if target == "ru":
        gen = _enriched(db, "word", lang, heads)
        hit = next((gen[h] for h in heads if h in gen), None)
        if hit:
            reviewed = hit.status == "reviewed"
            card.update(translation="; ".join(hit.ru[:3]), translation_lang="ru",
                        source="enrich", trust="curated" if reviewed else "auto")
            if not reviewed:
                card["notice"] = "Русское значение сгенерировано моделью по английскому словарю и может быть неточным."
            return card

    # Unknown katakana: retain the existing pronunciation-only card, even
    # when English is selected. It is not an English dictionary meaning.
    if lang == "ja" and not rows and not native_by_lang and _KATAKANA.match(s):
        sound = translit.to_cyrillic(s)
        card.update(
            kind="name", source="rules", trust="auto", translation=sound, translation_lang="ru" if sound else None,
            name={"kinds": ["Имя или заимствованное слово"], "translit": sound, "alternatives": [], "guessed": False},
            notice="Слова нет в словаре: скорее всего, это имя или заимствование. Показано, как оно звучит.",
        )
        return card

    # 4. Direct, target-specific isolated word MT. Do not pass off a
    # different-language gloss or clearly invalid output as a translation.
    word = s if lang == "en" and len(tok.get("m") or []) > 1 else lemma
    try:
        text, engine = mt(word, context)
        text = clean_gloss(word, text, target)
        if text is None:
            raise ValueError("Нет подходящего результата")
        card.update(translation=text, translation_lang=target, source=f"mt:{engine}", trust="auto")
        card["notice"] = "Словарного значения на выбранном языке нет. Автоперевод одиночного слова может быть неточным."
    except Exception:  # noqa: BLE001
        card["notice"] = "Словарного значения на выбранном языке нет. Перевод не получен."
    if caution:
        card["notice"] += " " + caution
    return card
