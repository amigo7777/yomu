"""Rule-based Japanese grammar candidates over existing morphological tokens."""
from dataclasses import dataclass


@dataclass(frozen=True)
class Morph:
    form: str
    lemma: str
    pos: str
    start: int
    end: int


# Exact surface sequences, checked at morphological boundaries. Keep the
# finite form sets explicit: adding a negation to a permission or prohibition
# can reverse its meaning, so these are not arbitrary suffix combinations.
RULE_VERSION = 2
ASPECT_IDS = ("aspect", "aspect_past", "aspect_negative", "aspect_past_negative")


def _forms(kind, prefixes, forms, meaning):
    return tuple((kind, prefix + form, meaning) for prefix in prefixes for form in forms)


_TE = ("て", "で")
_RULES = (
    *_forms("aspect", _TE, ("いる", "います"), "Продолжающееся действие или результирующее состояние"),
    *_forms("aspect_past", _TE, ("いた", "いました"), "Продолжавшееся действие или состояние в прошлом"),
    *_forms("aspect_negative", _TE, ("いない", "いません", "いないです"),
            "Отрицание продолжающегося действия или состояния"),
    *_forms("aspect_past_negative", _TE, ("いなかった", "いませんでした", "いなかったです"),
            "Отрицание действия или состояния в прошлом"),
    *_forms("obligation", ("なければ",), ("ならない", "なりません", "ならないです"), "Необходимость, обязанность"),
    *_forms("obligation", ("なければ",), ("ならなかった", "なりませんでした", "ならなかったです"), "Необходимость, обязанность в прошлом"),
    *_forms("prohibition", _TE, ("はいけない", "はいけません", "はいけないです"), "Запрет"),
    *_forms("prohibition", _TE, ("はいけなかった", "はいけませんでした", "はいけなかったです"), "Запрет в прошлом"),
    *_forms("permission", _TE, ("もいい", "もいいです", "もよい", "もよいです"), "Разрешение"),
    *_forms("permission", _TE, ("もよかった", "もよかったです"), "Разрешение или допустимость в прошлом (по контексту)"),
    *_forms("ability", ("ことが",), ("できる", "できます"), "Возможность выполнения действия"),
    *_forms("ability", ("ことが",), ("できた", "できました"), "Возможность или успешное выполнение в прошлом"),
    *_forms("ability", ("ことが",), ("できない", "できません", "できないです"), "Невозможность выполнения действия"),
    *_forms("ability", ("ことが",), ("できなかった", "できませんでした", "できなかったです"), "Невозможность выполнения действия в прошлом"),
    *_forms("change", ("ように",), ("なる", "なります"), "Изменение способности или состояния"),
    *_forms("change", ("ように",), ("なった", "なりました"), "Изменение способности или состояния в прошлом"),
    *_forms("change", ("ように",), ("ならない", "なりません", "ならないです"), "Отсутствие изменения способности или состояния"),
    *_forms("change", ("ように",), ("ならなかった", "なりませんでした", "ならなかったです"), "Отсутствие изменения способности или состояния в прошлом"),
    *_forms("completion", _TE, ("しまう", "しまいます"), "Завершённость действия; иногда сожаление"),
    *_forms("completion", _TE, ("しまった", "しまいました"), "Завершённость действия в прошлом; иногда сожаление"),
    *_forms("completion", _TE, ("しまわない", "しまいません", "しまわないです"), "Отрицание завершения или нежелательного результата"),
    *_forms("completion", _TE, ("しまわなかった", "しまいませんでした", "しまわなかったです"), "Отрицание завершения или нежелательного результата в прошлом"),
    *_forms("preparation", _TE, ("おく", "おきます"), "Заблаговременное действие"),
    *_forms("preparation", _TE, ("おいた", "おきました"), "Заблаговременное действие в прошлом"),
    *_forms("preparation", _TE, ("おかない", "おきません", "おかないです"), "Отрицание заблаговременного действия"),
    *_forms("preparation", _TE, ("おかなかった", "おきませんでした", "おかなかったです"), "Отрицание заблаговременного действия в прошлом"),
    ("consequence", "だから", "Поэтому, следовательно"),
    ("consequence", "ですから", "Поэтому, следовательно (вежливо)"),
)
# Longer matches take precedence; no matches across punctuation or whitespace.
_RULES = tuple(sorted(_RULES, key=lambda rule: -len(rule[1])))
_BY_INITIAL = {}
for rule in _RULES:
    _BY_INITIAL.setdefault(rule[1][0], []).append(rule)


def pattern_aliases(*ids: str) -> tuple[str, ...]:
    """Searchable written forms from the same rule inventory as recognition."""
    return tuple(dict.fromkeys(surface for kind, surface, _ in _RULES if kind in ids))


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


def _verb_before(run, i, *, allow_negative=False):
    # UniDic may split passive/causative endings off the verb stem. Follow
    # only known verbal auxiliaries, never copulas or nominal particles.
    auxiliaries = ("れる", "られる", "せる", "させる")
    if allow_negative:
        auxiliaries += ("ない",)
    i -= 1
    while i >= 0 and run[i].pos == "助動詞" and run[i].lemma in auxiliaries:
        i -= 1
    return i >= 0 and run[i].pos == "動詞"


def _valid(kind, run, i, j):
    first = run[i]
    prev = run[i - 1] if i else None
    if kind == "consequence":
        # Standalone connective or sentence-initial copula + particle.
        return i == 0 and (first.pos == "接続詞" or first.pos == "助動詞")
    if kind in (*ASPECT_IDS, "completion", "preparation", "permission", "prohibition"):
        if not (_verb_before(run, i) and first.pos == "助詞" and first.form in ("て", "で")):
            return False
        # いる must be the auxiliary verb, not merely the same characters.
        if kind in ASPECT_IDS:
            return i < j and run[i + 1].pos == "動詞" and run[i + 1].lemma == "いる"
        return True
    if kind == "obligation":
        return prev is not None and prev.pos == "動詞" and first.pos in ("助動詞", "形容詞")
    if kind in ("ability", "change"):
        return _verb_before(run, i, allow_negative=kind == "change")
    return False


def recognize(tokens: list[dict]) -> list[dict]:
    """Return non-overlapping candidate spans in Unicode codepoint offsets."""
    result = []
    for run in _runs(tokens):
        i = 0
        while i < len(run):
            match = None
            for kind, pattern, meaning in _BY_INITIAL.get(run[i].form[:1], ()):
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
