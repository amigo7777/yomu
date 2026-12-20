"""Russian morphology using the existing local OpenCorpora-based analyzer.

A dictionary parse is a candidate, not contextual disambiguation.
All token surfaces are exact slices of the original Unicode text.
"""
import re
from functools import lru_cache

# Include hyphenated words and decimal numbers, while leaving punctuation,
# spacing, and symbols in the original stream. Non-Cyrillic words remain
# clickable, but no Russian lexical analysis is invented for them.
_WORD = re.compile(r"[^\W\d_]+(?:[-‑][^\W\d_]+)*|\d+(?:[.,]\d+)*", re.UNICODE)
_CYRILLIC = re.compile(r"[А-Яа-яЁё]+(?:[-‑][А-Яа-яЁё]+)*")
_POS = {
    "NOUN": "существительное", "ADJF": "прилагательное", "ADJS": "краткое прилагательное",
    "COMP": "сравнительная степень", "VERB": "глагол", "INFN": "глагол",
    "PRTF": "причастие", "PRTS": "краткое причастие", "GRND": "деепричастие",
    "NUMR": "числительное", "ADVB": "наречие", "NPRO": "местоимение",
    "PRED": "предикатив", "PREP": "предлог", "CONJ": "союз",
    "PRCL": "частица", "INTJ": "междометие",
}
_FEATURES = {
    "case": {"nomn": "именительный падеж", "gent": "родительный падеж", "datv": "дательный падеж",
             "accs": "винительный падеж", "ablt": "творительный падеж", "loct": "предложный падеж",
             "voct": "звательная форма", "gen1": "первый родительный падеж",
             "gen2": "второй родительный падеж", "acc2": "второй винительный падеж",
             "loc1": "первый предложный падеж", "loc2": "второй предложный падеж"},
    "number": {"sing": "единственное число", "plur": "множественное число"},
    "gender": {"masc": "мужской род", "femn": "женский род", "neut": "средний род"},
    "animacy": {"anim": "одушевлённое", "inan": "неодушевлённое"},
    "aspect": {"perf": "совершенный вид", "impf": "несовершенный вид"},
    "tense": {"pres": "настоящее время", "past": "прошедшее время", "futr": "будущее время"},
    "person": {"1per": "1-е лицо", "2per": "2-е лицо", "3per": "3-е лицо"},
    "mood": {"indc": "изъявительное наклонение", "impr": "повелительное наклонение"},
    "voice": {"actv": "действительный залог", "pssv": "страдательный залог"},
}


@lru_cache(maxsize=1)
def _morph():
    from pymorphy3 import MorphAnalyzer
    return MorphAnalyzer()


def _word(surface: str) -> dict:
    if surface[0].isdigit():
        pos, lemma, label, details = "NUMR", surface, "число", []
    elif not _CYRILLIC.fullmatch(surface):
        pos, lemma, label, details = "X", surface, "иностранное слово", []
    else:
        # Keep the original reading in s/f; only the analyzer input can
        # normalize a non-breaking hyphen. Pymorphy's first parse is ranked
        # without sentence context, which may be wrong for homographs.
        parses = _morph().parse(surface.lower().replace("‑", "-"))
        best = parses[0]
        tag = best.tag
        pos, lemma = tag.POS or "X", best.normal_form
        label = _POS.get(pos, "неопределённая часть речи")
        details = [labels[value] for key, labels in _FEATURES.items()
                   if (value := getattr(tag, key)) in labels]
        if pos == "INFN":
            details.append("инфинитив")
    return {"s": surface, "t": "w", "l": lemma, "r": "", "ro": "", "p": pos, "pl": label,
            "m": [{"f": surface, "p": pos, "l": lemma, "d": ", ".join([label, *details])}]}


def analyze(text: str) -> list[dict]:
    tokens = []
    end = 0
    for match in _WORD.finditer(text):
        start, stop = match.span()
        if start > end:
            tokens.append({"s": text[end:start], "t": "x"})
        tokens.append(_word(match.group()))
        end = stop
    if end < len(text):
        tokens.append({"s": text[end:], "t": "x"})
    return tokens
