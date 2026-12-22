"""Generate lexical gloss candidates; do not choose a meaning or translate text.

Native records preserve explicit source senses, legacy records contain unaligned
per-language gloss groups. Keep each language and its provenance separate.
"""
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
import re
import unicodedata


@dataclass(frozen=True)
class LexicalRecord:
    """One legacy row or native source-declared sense, independent of the ORM."""

    source: str
    entry_id: int
    headword: str
    reading: str | None
    glosses: Mapping[str, list[str]]
    level: str | None = None
    status: str | None = None
    confidence: str | None = None
    dataset_key: str | None = None
    dataset_version: str | None = None
    external_id: str | None = None
    sense_id: int | None = None
    sense_position: int | None = None
    sense_pos: str | None = None
    # Native records contain one source-declared sense. Legacy records never
    # have a sense_id and their per-language indices are not aligned.
    gloss_ids: Mapping[str, tuple[int, ...]] | None = None
    source_vocabulary_level: str | None = None


@dataclass(frozen=True)
class CandidateOrigin:
    source: str
    entry_id: int
    gloss_index: int
    reading: str | None
    level: str | None
    status: str | None
    confidence: str | None
    dataset_key: str | None = None
    dataset_version: str | None = None
    external_id: str | None = None
    sense_id: int | None = None
    sense_position: int | None = None
    sense_pos: str | None = None
    gloss_ids: tuple[int, ...] = ()
    source_vocabulary_level: str | None = None


@dataclass(frozen=True)
class DictionaryCandidate:
    source_lang: str
    headword: str
    reading: str | None
    gloss_lang: str
    gloss: str
    form_match: str  # lemma | surface | lemma_and_surface | lemma_stress_variant | lemma_yo_variant
    reading_match: str  # match | mismatch | unknown; never a semantic score
    origins: tuple[CandidateOrigin, ...]


_STRESS_MARKS = ("\u0301", "\u0341")
_RU_VOWELS = frozenset("аеёиоуыэюя")
_FORM_TIERS = {"lemma_stress_variant": 1, "lemma_yo_variant": 2}


def _russian_lemma_variants(lemma: str) -> Iterable[tuple[str, str]]:
    """Bounded exact-index keys, not a fuzzy search or a new dictionary entry.

    Never guess ё from е: the analyzer's lemma may be a different word.
    Preserve explicit stress if present; for an unaccented lemma, try single
    accents at vowel positions. Keep the original headword in provenance.
    """
    normalized = unicodedata.normalize("NFC", lemma)
    plain = normalized.replace("\u0301", "")
    if (len(plain) > 32 or not re.fullmatch(r"[а-яё]+(?:-[а-яё]+)*", plain)
            or sum(c in _RU_VOWELS for c in plain) > 10):
        return
    for spelling, tier in ((normalized, "lemma_stress_variant"),
                           (normalized.replace("ё", "е"), "lemma_yo_variant")):
        if tier == "lemma_yo_variant" and spelling == normalized:
            continue
        base = spelling.replace("\u0301", "")
        yield base, tier
        if "\u0301" in spelling:
            yield spelling, tier
            yield spelling.replace("\u0301", "\u0341"), tier
        else:
            for i, char in enumerate(base):
                if char in _RU_VOWELS:
                    for mark in _STRESS_MARKS:
                        yield base[:i + 1] + mark + base[i + 1:], tier


def lookup_forms(token: dict, lang: str | None = None) -> dict[str, str]:
    """Exact indexed keys; optional native Russian spelling fallbacks."""
    surface = token.get("s")
    if not isinstance(surface, str) or not surface.strip() or len(surface) > 200:
        return {}
    lemma = token.get("l")
    if not isinstance(lemma, str) or not lemma.strip() or len(lemma) > 200:
        lemma = surface
    forms = ({lemma: "lemma_and_surface"} if lemma == surface
             else {lemma: "lemma", surface: "surface"})
    if lang == "ru":
        for variant, kind in _russian_lemma_variants(lemma):
            forms.setdefault(variant, kind)
    return forms


def _reading_key(lang: str, reading: str | None) -> str | None:
    if not isinstance(reading, str) or not reading.strip() or reading.strip() == "*":
        return None
    value = unicodedata.normalize("NFKC", reading.strip())
    if lang != "ja":
        return value
    hira = "".join(chr(ord(c) - 0x60) if "ァ" <= c <= "ヶ" else c for c in value)
    # Levels imported from CSV may list alternative readings.
    values = {r.strip() for r in re.split(r"[・、,;/]", hira) if r.strip()}
    return "/".join(sorted(values)) or None


def _kana_readings(value: str | None) -> set[str]:
    parts = set(value.split("/")) if value else set()
    if not parts or not all(re.fullmatch(r"[ぁ-ゖー]+", part) for part in parts):
        return set()
    return parts


def _reading_match(lang: str, token: dict, form: str, candidate_reading: str | None) -> str:
    if lang != "ja":
        return "unknown"
    # If the word is inflected, its full surface reading is not its lemma reading.
    reference = token.get("r") if form == "surface" else token.get("lr")
    wanted = _kana_readings(_reading_key(lang, reference))
    if not wanted and form == "lemma_and_surface":
        wanted = _kana_readings(_reading_key(lang, token.get("r")))
    available = _kana_readings(candidate_reading)
    if not wanted or not available:
        return "unknown"
    return "match" if wanted & available else "mismatch"


# WikDict TEI POS tags; do not apply this crosswalk to legacy datasets or
# unknown analyzer/source tags. Russian morphology is still tentative.
_WIKDICT_POS = {
    "ja": {
        "名詞": {"n", "pn", "abbreviation"}, "代名詞": {"pronoun"},
        "動詞": {"v"}, "形容詞": {"adj"}, "形状詞": {"adj", "n"},
        "副詞": {"adv"}, "連体詞": {"adj", "determiner"}, "接続詞": {"conjunction"},
        "感動詞": {"interjection"},
    },
    "en": {
        "NOUN": {"n"}, "PROPN": {"pn", "n"}, "VERB": {"v"},
        "AUX": {"v"}, "ADJ": {"adj", "participleAdjective"}, "ADV": {"adv"},
        "ADP": {"preposition", "postposition"}, "PRON": {"pronoun"},
        "DET": {"determiner", "pronoun"}, "CCONJ": {"conjunction"}, "SCONJ": {"conjunction"},
        "NUM": {"numeral"}, "PART": {"particle"}, "INTJ": {"interjection"},
    },
    "ru": {
        "NOUN": {"n", "pn"}, "ADJF": {"adj", "participleAdjective"},
        "ADJS": {"adj", "participleAdjective"}, "VERB": {"v"}, "INFN": {"v"},
        "PRTF": {"v", "participle", "participleAdjective"},
        "PRTS": {"v", "participle", "participleAdjective"}, "GRND": {"v", "participle"},
        "ADVB": {"adv"}, "NPRO": {"pronoun"}, "PREP": {"preposition"},
        "CONJ": {"conjunction"}, "PRCL": {"particle"}, "NUMR": {"numeral"}, "INTJ": {"interjection"},
    },
}
_WIKDICT_TAGS = set().union(*(tags for mapping in _WIKDICT_POS.values() for tags in mapping.values()))


# KRDict label crosswalk, deliberately conservative for homonyms.
_KRDICT_POS = {
    "NNG": {"명사", "의존 명사"}, "NNP": {"명사"}, "NNB": {"의존 명사", "명사"},
    "NP": {"대명사"}, "NR": {"수사"}, "VV": {"동사", "보조 동사"},
    "VA": {"형용사", "보조 형용사"}, "VX": {"보조 동사", "보조 형용사", "동사", "형용사"},
    "MAG": {"부사"}, "MAJ": {"부사"}, "MM": {"관형사"}, "IC": {"감탄사"},
}
_KRDICT_TAGS = set().union(*_KRDICT_POS.values(), {"접사", "어미", "조사"})
ORDERED_DATASETS = frozenset({"wikdict-en-ru", "wikdict-ru-en", "wikdict-ja-ru", "krdict-ko"})


def _compatible_pos(lang: str, token: dict, row: LexicalRecord) -> bool:
    pos = token.get("p")
    if row.dataset_key == "krdict-ko" and lang == "ko":
        # Kiwi reports the initial noun for a derived verb/adjective (공부하다).
        # Only override POS when its explicit suffix is in the token's analysis.
        parts = token.get("m")
        if isinstance(parts, list) and len(parts) > 1 and isinstance(parts[1], dict):
            suffix = parts[1].get("p")
            if suffix == "XSV":
                pos = "VV"
            elif suffix == "XSA":
                pos = "VA"
        allowed = _KRDICT_POS.get(pos) if isinstance(pos, str) else None
        return not allowed or row.sense_pos not in _KRDICT_TAGS or row.sense_pos in allowed
    expected = {"en": "wikdict-en-ru", "ru": "wikdict-ru-en", "ja": "wikdict-ja-ru"}
    if not row.dataset_key or row.dataset_key != expected.get(lang):
        return True
    mapping = _WIKDICT_POS.get(lang, {})
    allowed = mapping.get(pos) if isinstance(pos, str) else None
    return not allowed or row.sense_pos not in _WIKDICT_TAGS or row.sense_pos in allowed


def source_sense_order(candidate: DictionaryCandidate) -> tuple:
    """Source order for display only, not a frequency or confidence score."""
    # For KRDict, an explicit beginner entry is a better default than a
    # rare advanced homonym. This is a display prior, NOT a WSD decision
    # or a TOPIK level. Preserve all senses for actual contextual analysis.
    bands = {"초급": 0, "중급": 1, "고급": 2}
    return min(((bands.get(o.source_vocabulary_level, 3) if o.dataset_key == "krdict-ko" else 0,
                 o.entry_id, o.sense_position or 0) for o in candidate.origins
                if o.dataset_key in ORDERED_DATASETS),
               default=(float("inf"), float("inf"), float("inf")))


def build_candidates(
    lang: str, token: dict, records: Iterable[LexicalRecord],
) -> list[DictionaryCandidate]:
    """Deduplicate exact lexical glosses, preserving all contributing row/index pairs.

    Reading mismatches are retained: the analyzer and current import are imperfect.
    No bilingual sense pairing, model calls, or semantic ranking occurs here.
    """
    forms = lookup_forms(token, lang)
    grouped: dict[tuple[str, str | None, str, str], list[CandidateOrigin]] = {}
    for row in records:
        if row.headword not in forms or not _compatible_pos(lang, token, row):
            continue
        # Spelling fallback belongs only to native lexicons. Do not broaden
        # lookup of legacy or automatically enriched rows.
        if forms[row.headword] in _FORM_TIERS and row.source != "lexicon":
            continue
        if row.source == "enrichment" and row.status not in ("auto", "reviewed"):
            continue
        if row.source not in ("dictionary", "enrichment", "lexicon") or not isinstance(row.glosses, Mapping):
            continue
        reading = _reading_key(lang, row.reading)
        for gloss_lang, glosses in row.glosses.items():
            if not isinstance(gloss_lang, str) or not gloss_lang or not isinstance(glosses, list):
                continue
            for index, value in enumerate(glosses):
                if not isinstance(value, str) or not value.strip():
                    continue
                gloss = value.strip()
                key = (row.headword, reading, gloss_lang, gloss)
                origin = CandidateOrigin(row.source, row.entry_id, index, row.reading,
                                         row.level, row.status, row.confidence,
                                         row.dataset_key, row.dataset_version, row.external_id,
                                         row.sense_id, row.sense_position, row.sense_pos,
                                         (row.gloss_ids or {}).get(gloss_lang, ()), row.source_vocabulary_level)
                origins = grouped.setdefault(key, [])
                if origin not in origins:
                    origins.append(origin)

    candidates = []
    for (headword, reading, gloss_lang, gloss), origins in grouped.items():
        candidates.append(DictionaryCandidate(
            lang, headword, reading, gloss_lang, gloss, forms[headword],
            _reading_match(lang, token, forms[headword], reading),
            tuple(sorted(origins, key=lambda origin: (origin.source, origin.entry_id, origin.sense_id or 0, origin.gloss_index))),
        ))
    # Prefer the strongest available spelling tier after POS/gloss validation.
    # Do not mix an exact word with a potentially homonymous ё/e alias.
    if candidates:
        best_tier = min(_FORM_TIERS.get(c.form_match, 0) for c in candidates)
        candidates = [c for c in candidates if _FORM_TIERS.get(c.form_match, 0) == best_tier]
    # Deterministic lexical ordering, not a probability or a selected meaning.
    return sorted(candidates, key=lambda c: (
        {"match": 0, "unknown": 1, "mismatch": 2}[c.reading_match],
        c.form_match == "surface", c.headword, c.reading or "", c.gloss_lang, c.gloss,
    ))
