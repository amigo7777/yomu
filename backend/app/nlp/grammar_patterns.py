"""Rule-based Japanese grammar candidates over existing morphological tokens."""
from dataclasses import dataclass


@dataclass(frozen=True)
class Morph:
    form: str
    lemma: str
    pos: str
    start: int
    end: int


# Exact surface sequences, checked at morphological boundaries.
# Longer matches take precedence; no matches across punctuation or whitespace.
_RULES = (
    ("obligation", "なければならない", "Необходимость, обязанность"),
    ("prohibition", "てはいけない", "Запрет"),
    ("prohibition", "ではいけない", "Запрет"),
    ("permission", "てもいい", "Разрешение"),
    ("permission", "でもいい", "Разрешение"),
    ("ability", "ことができる", "Возможность выполнения действия"),
    ("change", "ようになる", "Изменение способности или состояния"),
    ("aspect_past", "ていた", "Продолжавшееся действие или состояние в прошлом"),
    ("aspect_past", "でいた", "Продолжавшееся действие или состояние в прошлом"),
    ("aspect", "ている", "Продолжающееся действие или результирующее состояние"),
    ("aspect", "でいる", "Продолжающееся действие или результирующее состояние"),
    ("completion", "てしまう", "Завершённость действия; иногда сожаление"),
    ("completion", "でしまう", "Завершённость действия; иногда сожаление"),
    ("preparation", "ておく", "Заблаговременное действие"),
    ("preparation", "でおく", "Заблаговременное действие"),
    ("consequence", "だから", "Поэтому, следовательно"),
)
_RULES = tuple(sorted(_RULES, key=lambda rule: -len(rule[1])))


def _runs(tokens):
    cursor = 0
    run = []
    for token in tokens:
        surface = token["s"]
        parts = token.get("m", [])
        if token.get("t") != "w" or not parts or "".join(p["f"] for p in parts) != surface:
            if run:
                yield run
                run = []
            cursor += len(surface)
            continue
        for p in parts:
            end = cursor + len(p["f"])
            run.append(Morph(p["f"], p["l"], p["p"], cursor, end))
            cursor = end
    if run:
        yield run


def _valid(kind, run, i, j):
    first = run[i]
    prev = run[i - 1] if i else None
    if kind == "consequence":
        # Standalone connective or sentence-initial copula + particle.
        return i == 0 and (first.pos == "接続詞" or first.pos == "助動詞")
    if kind in ("aspect", "aspect_past", "completion", "preparation", "permission", "prohibition"):
        return (prev is not None and prev.pos == "動詞"
                and first.pos == "助詞" and first.form in ("て", "で"))
    if kind == "obligation":
        return prev is not None and prev.pos == "動詞" and first.pos in ("助動詞", "形容詞")
    if kind in ("ability", "change"):
        return prev is not None and prev.pos == "動詞"
    return False


def recognize(tokens: list[dict]) -> list[dict]:
    """Return non-overlapping candidate spans in Unicode codepoint offsets."""
    result = []
    for run in _runs(tokens):
        i = 0
        while i < len(run):
            match = None
            for kind, pattern, meaning in _RULES:
                value = ""
                for j in range(i, len(run)):
                    value += run[j].form
                    if not pattern.startswith(value):
                        break
                    if value == pattern:
                        if _valid(kind, run, i, j):
                            match = (j, dict(id=kind, pattern=pattern, surface=value,
                                             start=run[i].start, end=run[j].end,
                                             meaning=meaning, status="candidate"))
                        break
                if match:
                    break
            if match:
                j, item = match
                result.append(item)
                i = j + 1
            else:
                i += 1
    return result
