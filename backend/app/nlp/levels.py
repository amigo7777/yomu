import re

CEFR = {level: i for i, level in enumerate(("A1", "A2", "B1", "B2", "C1", "C2"), 1)}
JA = {"N5": 1, "N4": 2, "N3": 3, "N2": 4, "N1": 5}


def normalize(lang: str, level: str | None) -> str | None:
    if not level:
        return None
    s = level.strip().upper().replace(" ", "")
    if lang == "ja":
        return s if s in JA else None
    if lang == "en":
        return s if s in CEFR else None
    if lang != "ko":
        return None
    m = re.search(r"([1-6])", s)
    return f"TOPIK{m.group(1)}" if m else None


def rank(lang: str, level: str) -> int:
    if lang == "ja":
        return JA.get(level, 0)
    if lang == "en":
        return CEFR.get(level, 0)
    if lang != "ko":
        return 0
    m = re.search(r"([1-6])", level)
    return int(m.group(1)) if m else 0


def hardest(lang: str, levels: list[str]) -> str | None:
    if lang == "ru":
        return None  # no Russian source level dataset
    levels = [l for l in levels if l and (lang != "en" or l in CEFR)]
    return max(levels, key=lambda l: rank(lang, l)) if levels else None


def _hira(text: str) -> str:
    return "".join(chr(ord(c) - 0x60) if "\u30a1" <= c <= "\u30f6" else c for c in text)


def match_reading(candidates: list[str | None], reading: str | None) -> list[int]:
    """Индексы записей словаря, чьё чтение совпадает с чтением из списка уровней.

    Нужно, чтобы уровень получала нужная омонимичная запись (認める: みとめる, а не したためる).
    В списке может быть несколько чтений через «・», «、», «/», «;». Нет совпадений — пустой список.
    """
    import re

    wanted = {_hira(r.strip()) for r in re.split(r"[・、,;/／]", reading or "") if r.strip()}
    if not wanted:
        return []
    return [i for i, c in enumerate(candidates) if c and _hira(c.strip()) in wanted]
