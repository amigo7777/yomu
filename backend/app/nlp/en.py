"""Local English morphology; preserve original code-point offsets and whitespace."""
from functools import lru_cache
from threading import Lock

_POS = {
    "ADJ": "прилагательное", "ADP": "предлог", "ADV": "наречие",
    "AUX": "вспомогательный глагол", "CCONJ": "сочинительный союз",
    "DET": "определитель", "INTJ": "междометие", "NOUN": "существительное",
    "NUM": "числительное", "PART": "частица", "PRON": "местоимение",
    "PROPN": "имя собственное", "SCONJ": "подчинительный союз",
    "VERB": "глагол", "X": "другое",
}
_FEATURES = {
    "Number": {"Sing": "единственное число", "Plur": "множественное число"},
    "Tense": {"Past": "прошедшее время", "Pres": "настоящее время"},
    "VerbForm": {"Fin": "личная форма", "Inf": "инфинитив", "Part": "причастие", "Ger": "форма на -ing"},
    "Aspect": {"Prog": "продолженная форма", "Perf": "перфектная форма"},
    "Degree": {"Pos": "положительная степень", "Cmp": "сравнительная степень", "Sup": "превосходная степень"},
    "Person": {"1": "1-е лицо", "2": "2-е лицо", "3": "3-е лицо"},
    "Case": {"Nom": "именительный падеж", "Acc": "объектная форма"},
    "Poss": {"Yes": "притяжательная форма"}, "Polarity": {"Neg": "отрицание"},
}
_SUFFIXES = {"n't", "'s", "'re", "'m", "'ve", "'d", "'ll"}
_lock = Lock()


@lru_cache(maxsize=1)
def _pipeline():
    import spacy
    return spacy.load("en_core_web_sm", exclude=["ner"])


def _part(token):
    label = _POS.get(token.pos_, "другое")
    features = [
        labels[value] for key, labels in _FEATURES.items()
        for value in token.morph.get(key) if value in labels
    ]
    return {"f": token.text, "p": token.pos_, "l": token.lemma_ or token.text,
            "d": ", ".join([label, *features])}


def analyze(text: str) -> list[dict]:
    if not text:
        return []
    with _lock:
        doc = _pipeline()(text)
    out = []
    end = 0
    for token in doc:
        if token.idx > end:
            out.append({"s": text[end:token.idx], "t": "x"})
        adjacent = token.idx == end
        end = token.idx + len(token.text)
        if (adjacent and out and out[-1]["t"] == "w"
                and token.text.lower().replace("’", "'") in _SUFFIXES):
            # Keep contractions clickable as a whole; each original component
            # retains its own context-dependent lemma and morphological label.
            out[-1]["s"] += token.text
            out[-1]["l"] = out[-1]["s"].lower().replace("’", "'")
            out[-1]["m"].append(_part(token))
            continue
        if token.is_space or token.is_punct or token.like_url or token.like_email or not any(c.isalnum() for c in token.text):
            out.append({"s": token.text, "t": "x"})
            continue
        part = _part(token)
        out.append({"s": token.text, "t": "w", "l": part["l"], "r": "", "ro": "",
                    "p": token.pos_, "pl": _POS.get(token.pos_, "другое"), "m": [part]})
    if end < len(text):
        out.append({"s": text[end:], "t": "x"})
    return out
