import re

from kiwipiepy import Kiwi
from korean_romanizer.romanizer import Romanizer

from .grammar import KO_TAG, ko_morph_label, correct_ko_token
from .jamo import norm_jamo

_kiwi = Kiwi()
_WORD = re.compile(r"[0-9A-Za-z가-힣ㄱ-ㅎㅏ-ㅣ]+")
_HANGUL = re.compile(r"[가-힣]")


def _tag(t: str) -> str:
    return t.split("-")[0]


def _lemma(ms, surface: str) -> str:
    if not ms:
        return surface
    a = _tag(ms[0].tag)
    if a in ("VV", "VA", "VX", "VCP", "VCN"):
        return ms[0].form + "다"
    if len(ms) > 1 and _tag(ms[1].tag) in ("XSV", "XSA"):
        return ms[0].form + ms[1].form + "다"
    return ms[0].form


def _romanize(s: str) -> str:
    try:
        return Romanizer(s).romanize()
    except Exception:
        return ""


def analyze(text: str) -> list[dict]:
    toks = list(_kiwi.tokenize(text))
    out: list[dict] = []
    pos = j = 0
    for m in _WORD.finditer(text):
        if m.start() > pos:
            out.append({"s": text[pos:m.start()], "t": "x"})
        pos = m.end()
        word = m.group()
        ms = []
        while j < len(toks) and toks[j].start < m.end():
            if toks[j].start >= m.start():
                ms.append(toks[j])
            j += 1
        if not _HANGUL.search(word) or not ms:
            out.append({"s": word, "t": "x"})
            continue
        head = _tag(ms[0].tag)
        tok = {
            "s": word, "t": "w", "l": _lemma(ms, word), "r": "", "ro": _romanize(word),
            "p": head, "pl": KO_TAG.get(head, head),
            "m": [
                {"f": norm_jamo(t.form), "p": _tag(t.tag), "d": ko_morph_label(norm_jamo(t.form), _tag(t.tag))}
                for t in ms
            ],
        }
        if head == "NNP":
            tok["n"] = "proper"
        out.append(correct_ko_token(tok))
    if pos < len(text):
        out.append({"s": text[pos:], "t": "x"})
    return out
