"""Local English morphology; preserve original code-point offsets and whitespace."""
import re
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


def _part(token, surface):
    label = _POS.get(token.pos_, "другое")
    lemma, tag, dep = token.lemma_ or token.text, token.tag_, token.dep_
    # 's / 'd + been have only the perfect reading (has / had been) in
    # standard English. Models may incorrectly parse 's as passive be.
    contraction = token.text.lower()
    corrected = False
    if contraction in ("'s", "'d") and dep in ("aux", "auxpass"):
        following = next((token.doc[i] for i in range(token.i + 1, len(token.doc))
                          if not token.doc[i].is_space), None)
        if (following is not None and following.text.lower() == "been"
                and following.tag_ == "VBN"
                and not re.search(r"\n[^\S\n]*\n", token.doc.text[token.idx:following.idx])):
            lemma, tag, dep = "have", "VBZ" if contraction == "'s" else "VBD", "aux"
            corrected = True

    # Tense/Aspect on a non-finite form do not describe the tense of its
    # clause. A VBG after "were", for instance, belongs to Past Continuous.
    verb = token.pos_ in ("VERB", "AUX")
    nonfinite = verb and tag in ("VB", "VBG", "VBN")
    skip = {"Aspect"} if verb else set()
    if nonfinite or corrected:
        skip.update(("Tense", "VerbForm"))
    features = [
        labels[value] for key, labels in _FEATURES.items() if key not in skip
        for value in token.morph.get(key) if value in labels
    ]
    if nonfinite:
        features.append({
            "VB": "базовая форма глагола",
            "VBG": "форма на -ing",
            "VBN": "причастие (III форма глагола)",
        }[tag])
    elif corrected:
        features.extend(("настоящее время" if tag == "VBZ" else "прошедшее время", "личная форма"))
    return {"f": surface, "p": token.pos_, "l": lemma,
            "d": ", ".join([label, *features]),
            "tag": tag, "dep": dep, "head": token.head.idx}


def correct_legacy_token(token: dict) -> dict:
    """Fix labels in stored stage-6.5 English books, without loading spaCy.

    Only previously emitted English non-finite labels are changed. Old
    tokens do not gain synthetic POS/dependency evidence.
    """
    parts = token.get("m")
    if not isinstance(parts, list):
        return token
    corrected = []
    for part in parts:
        if not isinstance(part, dict) or part.get("tag") or not isinstance(part.get("d"), str):
            corrected.append(part)
            continue
        labels = part["d"].split(", ")
        if part.get("p") in ("VERB", "AUX") and any(
                f in labels for f in ("причастие", "форма на -ing", "инфинитив")):
            form = ("форма на -ing" if "настоящее время" in labels or "форма на -ing" in labels
                    else "причастие (III форма глагола)" if "прошедшее время" in labels and "причастие" in labels
                    else "базовая форма глагола" if "инфинитив" in labels else "причастие")
            labels = [v for v in labels if v not in {
                "настоящее время", "прошедшее время", "продолженная форма", "перфектная форма",
                "причастие", "форма на -ing", "инфинитив"}]
            corrected.append({**part, "d": ", ".join([*labels, form])})
        else:
            corrected.append(part)
    return {**token, "m": corrected} if corrected != parts else token


def analyze(text: str) -> list[dict]:
    if not text:
        return []
    with _lock:
        # Normalize internal typographical apostrophes for the model only;
        # every offset and surface below is taken from the original string.
        doc = _pipeline()(re.sub(r"(?<=\w)’(?=\w)", "'", text))
    out = []
    end = 0
    for token in doc:
        if token.idx > end:
            out.append({"s": text[end:token.idx], "t": "x"})
        adjacent = token.idx == end
        end = token.idx + len(token.text)
        surface = text[token.idx:end]
        if (adjacent and out and out[-1]["t"] == "w"
                and token.text.lower().replace("’", "'") in _SUFFIXES):
            # Keep contractions clickable as a whole; each original component
            # retains its own context-dependent lemma and morphological label.
            out[-1]["s"] += surface
            out[-1]["l"] = out[-1]["s"].lower().replace("’", "'")
            out[-1]["m"].append(_part(token, surface))
            continue
        if token.is_space or token.is_punct or token.like_url or token.like_email or not any(c.isalnum() for c in token.text):
            out.append({"s": surface, "t": "x"})
            continue
        part = _part(token, surface)
        out.append({"s": surface, "t": "w", "l": part["l"], "r": "", "ro": "",
                    "p": token.pos_, "pl": _POS.get(token.pos_, "другое"), "m": [part]})
    if end < len(text):
        out.append({"s": text[end:], "t": "x"})
    return out
