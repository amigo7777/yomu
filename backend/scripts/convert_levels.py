"""Преобразует списки слов JLPT из разных форматов в CSV для scripts.import_levels (колонки word,level,reading).

Понимает:
  - JSON вида {"挨拶": [{"reading": "あいさつ", "level": 3}], ...} (JLPT_vocab_ALL.json, числа 1..5 означают N1..N5);
  - CSV с шапкой: колонки слова (word / expression / kanji), чтения (reading / hiragana / kana) и уровня (level / jlpt);
  - CSV без колонки уровня (списки tanos.co.uk по одному на уровень): уровень берётся из имени файла (n5.csv, N3_vocab.csv...).

  python -m scripts.convert_levels /tmp/jlpt.csv /tmp/n5.csv /tmp/n4.csv ...
Если слово встречается на нескольких уровнях, берётся самый лёгкий (N5 легче N1).
"""
import csv
import json
import re
import sys

WORD_COLS = ("word", "expression", "kanji", "vocab")
READ_COLS = ("reading", "hiragana", "kana")
LEVEL_COLS = ("level", "jlpt")
EASY_TO_HARD = ["N5", "N4", "N3", "N2", "N1"]


def _lvl(v) -> str | None:
    s = str(v).strip().upper()
    if re.fullmatch(r"[1-5]", s):
        return f"N{s}"
    m = re.search(r"N\s*([1-5])", s)
    return f"N{m.group(1)}" if m else None


def _pick(row: dict, names) -> str:
    for k, v in row.items():
        if k and k.strip().lower().lstrip("﻿") in names and v and v.strip():
            return v.strip()
    return ""


def read_json(path: str):
    with open(path, encoding="utf-8") as f:
        data = json.load(f)
    for word, items in data.items():
        if not isinstance(items, list):
            continue
        for it in items:
            lvl = _lvl(it.get("level", ""))
            if lvl:
                yield word, it.get("reading", ""), lvl


def read_csv(path: str):
    from_name = _lvl(re.search(r"[Nn][1-5]", path.split("/")[-1].split("\\")[-1]).group(0)) if re.search(
        r"[Nn][1-5]", path.split("/")[-1].split("\\")[-1]) else None
    with open(path, encoding="utf-8-sig", newline="") as f:
        for row in csv.DictReader(f):
            reading = _pick(row, READ_COLS)
            word = _pick(row, WORD_COLS) or reading
            lvl = _lvl(_pick(row, LEVEL_COLS)) or from_name
            if word and lvl:
                yield word, reading, lvl


def clean(word: str) -> str:
    return re.sub(r"[（(].*?[）)]|\s", "", word)  # «あげる (=やる)» → «あげる»


def convert(sources) -> dict[str, tuple[str, str]]:
    best: dict[str, tuple[str, str]] = {}
    for word, reading, lvl in sources:
        w = clean(word)
        if not w:
            continue
        if w not in best or EASY_TO_HARD.index(lvl) < EASY_TO_HARD.index(best[w][0]):
            best[w] = (lvl, reading)
    return best


def main(out: str, paths: list[str]) -> None:
    def gen():
        for p in paths:
            yield from (read_json(p) if p.lower().endswith(".json") else read_csv(p))

    best = convert(gen())
    with open(out, "w", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(["word", "level", "reading"])
        for word, (lvl, reading) in best.items():
            w.writerow([word, lvl, reading])
    by = {}
    for lvl, _ in best.values():
        by[lvl] = by.get(lvl, 0) + 1
    print(f"Слов: {len(best)}", dict(sorted(by.items())), "->", out)


if __name__ == "__main__":
    if len(sys.argv) < 3:
        sys.exit(__doc__)
    main(sys.argv[1], sys.argv[2:])
