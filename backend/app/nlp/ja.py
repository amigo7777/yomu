import re

import pykakasi
from fugashi import Tagger

from .grammar import JA_POS, ja_morph_label

_tagger = Tagger()
_kks = pykakasi.kakasi()
_PART_READING = {"は": ("は", "wa"), "へ": ("へ", "e"), "を": ("を", "o")}
_SKIP = {"補助記号", "空白"}
_MERGE_PARTICLES = {"て", "で", "ちゃ", "じゃ", "ば", "たり", "だり"}


def _f(feat, name):
    v = getattr(feat, name, None)
    return None if v in (None, "*", "") else v


def _read(surface: str, pos: str) -> tuple[str, str]:
    if pos == "助詞" and surface in _PART_READING:
        return _PART_READING[surface]
    items = _kks.convert(surface)
    return "".join(i["hira"] for i in items), "".join(i["hepburn"] for i in items)


def _mergeable(prev_head: str, m: dict) -> bool:
    if prev_head not in ("動詞", "形容詞", "助動詞"):
        return False
    if m["pos"] in ("助動詞", "接尾辞"):
        return True
    if m["pos"] == "助詞" and m["f"] in _MERGE_PARTICLES:
        return True
    return m["pos"] == "動詞" and m["pos2"] == "非自立可能"


def _name_kind(head: dict) -> str | None:
    """Тип собственного имени по UniDic: 名詞-固有名詞-(人名|地名|…)-(姓|名|国|…)."""
    if head["pos"] != "名詞" or head["pos2"] != "固有名詞":
        return None
    if head["pos3"] == "人名":
        return {"姓": "surname", "名": "given"}.get(head["pos4"], "person")
    if head["pos3"] == "地名":
        return "place"
    return "proper"


def _build(ms: list[dict]) -> dict:
    head = ms[0]
    hira = roma = ""
    for m in ms:
        h, r = _read(m["f"], m["pos"])
        hira += h
        roma += r
    tok = {
        "s": "".join(m["f"] for m in ms), "t": "w", "l": head["lemma"], "r": hira, "ro": roma,
        "p": head["pos"], "pl": JA_POS.get(head["pos"], head["pos"]),
        "m": [{"f": m["f"], "p": m["pos"], "l": m["lemma"], "d": ja_morph_label(m)} for m in ms],
    }
    kind = _name_kind(head)
    if kind:
        tok["n"] = kind
    return tok


def analyze(text: str) -> list[dict]:
    out: list[dict] = []
    cur: list[dict] = []
    pos = 0

    def flush():
        nonlocal cur
        if cur:
            out.append(_build(cur))
            cur = []

    for w in _tagger(text):
        s = w.surface
        idx = text.find(s, pos)
        if idx < 0:
            continue
        if idx > pos:
            flush()
            out.append({"s": text[pos:idx], "t": "x"})
        pos = idx + len(s)
        feat = w.feature
        pos1 = _f(feat, "pos1") or "名詞"
        if pos1 in _SKIP or not s.strip():
            flush()
            out.append({"s": s, "t": "x"})
            continue
        lemma = (_f(feat, "orthBase") or _f(feat, "lemma") or s).split("-")[0]
        m = {
            "f": s, "pos": pos1, "pos2": _f(feat, "pos2") or "", "pos3": _f(feat, "pos3") or "",
            "pos4": _f(feat, "pos4") or "", "lemma": lemma,
            "cform": _f(feat, "cForm"),
        }
        if cur and _mergeable(cur[0]["pos"], m):
            cur.append(m)
        else:
            flush()
            cur = [m]
    flush()
    if pos < len(text):
        out.append({"s": text[pos:], "t": "x"})
    return out
