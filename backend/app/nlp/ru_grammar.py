"""Conservative Russian grammar candidates using one dictionary analysis.

No dependency parser, translation, model calls or inference from display labels.
Only uninterrupted local word runs are considered. Compatible alternative
dictionary parses supply evidence, not a replacement for the primary parse.
"""
from collections.abc import Mapping
from dataclasses import dataclass
import re


@dataclass(frozen=True)
class Analysis:
    pos: str
    lemma: str
    features: Mapping[str, str]

    def get(self, name: str) -> str | None:
        return self.features.get(name)


@dataclass(frozen=True)
class Word:
    surface: str
    start: int
    end: int
    options: tuple[Analysis, ...]

    @property
    def primary(self) -> Analysis:
        return self.options[0]


_CASE_FAMILY = {"gen1": "gent", "gen2": "gent", "acc2": "accs", "loc1": "loct", "loc2": "loct"}
_CASE_NAME = {
    "nomn": "именительный", "gent": "родительный", "datv": "дательный",
    "accs": "винительный", "ablt": "творительный", "loct": "предложный",
}
_CASE_ORDER = tuple(_CASE_NAME)
_NUMBER_NAME = {"sing": "единственное число", "plur": "множественное число"}
_GENDER_NAME = {"masc": "мужской род", "femn": "женский род", "neut": "средний род"}
_PERSON_NAME = {"1per": "1-е лицо", "2per": "2-е лицо", "3per": "3-е лицо"}
_NOMINAL = {"NOUN", "NPRO"}

# Only common government patterns. Some prepositions permit several cases;
# an ambiguous form must not be assigned a case just from a preposition.
_PREPOSITION_CASES: dict[str, frozenset[str]] = {}
for forms, cases in (
    ("без для до из из-за из-под от у около после возле вместо кроме ради вокруг вдоль против", "gent"),
    ("к ко благодаря согласно вопреки навстречу", "datv"),
    ("над надо перед передо", "ablt"),
    ("при", "loct"),
    ("через сквозь про", "accs"),
    ("в во на о об обо", "accs loct"),
    ("за под подо", "accs ablt"),
    ("между меж", "gent ablt"),
    ("с со", "gent accs ablt"),
    ("по", "datv accs loct"),
):
    for form in forms.split():
        _PREPOSITION_CASES[form] = frozenset(cases.split())

_MODAL_VERBS = {
    "мочь": ("ru_modal_ability", "Возможность", "Глагол «мочь» с инфинитивом выражает возможность или способность совершить действие."),
    "уметь": ("ru_modal_ability", "Способность", "Глагол «уметь» с инфинитивом указывает на способность или навык."),
    "хотеть": ("ru_modal_desire", "Желание", "Глагол «хотеть» с инфинитивом выражает желание совершить действие."),
}
_NECESSITY = ("ru_modal_necessity", "Необходимость / обязанность", "Модальное слово с инфинитивом выражает необходимость или обязанность совершить действие.")
_PERMISSION = ("ru_modal_permission", "Возможность / разрешение", "Слово «можно» с инфинитивом выражает возможность или разрешение.")
_PROHIBITION = ("ru_modal_prohibition", "Запрет / невозможность", "Слово «нельзя» с инфинитивом выражает запрет или невозможность.")


def _case(a: Analysis) -> str | None:
    value = a.get("case")
    return _CASE_FAMILY.get(value, value)


def _analysis(part: dict) -> Analysis | None:
    features = part.get("features")
    if not isinstance(features, Mapping) or not features:
        # PREP/PRCL typically have no inflectional features. An explicitly
        # present empty mapping still proves a current structured analysis.
        if not isinstance(features, Mapping) or part.get("p") not in {"PREP", "PRCL", "ADVB", "PRED"}:
            return None
    pos, lemma = part.get("p"), part.get("l")
    if not isinstance(pos, str) or not isinstance(lemma, str):
        return None
    return Analysis(pos, lemma, features)


def _runs(tokens: list[dict]) -> list[list[Word]]:
    runs, run = [], []
    cursor = 0

    def flush():
        nonlocal run
        if run:
            runs.append(run)
            run = []

    for token in tokens:
        surface = token["s"]
        end = cursor + len(surface)
        parts = token.get("m") or []
        if token.get("t") == "w":
            if len(parts) != 1 or parts[0].get("f") != surface:
                flush()
            else:
                primary = _analysis(parts[0])
                if primary is None:
                    flush()
                else:
                    options = [primary]
                    options.extend(a for p in (parts[0].get("alternatives") or [])[:7]
                                   if isinstance(p, dict) and (a := _analysis(p)) is not None)
                    run.append(Word(surface, cursor, end, tuple(options)))
        else:
            # Whitespace from line wrapping is fine; punctuation or a blank
            # line is a hard boundary even when sentence segmentation differs.
            normalized = surface.replace("\r\n", "\n").replace("\r", "\n")
            if surface.strip() or re.search(r"\n[^\S\n]*\n", normalized):
                flush()
        cursor = end
    flush()
    return runs


def _agreement(adj: Analysis, noun: Analysis) -> tuple[str, str, str | None] | None:
    if adj.pos != "ADJF" or noun.pos != "NOUN":
        return None
    case, number = _case(noun), noun.get("number")
    if case not in _CASE_NAME or case != _case(adj) or number not in _NUMBER_NAME or number != adj.get("number"):
        return None
    gender = noun.get("gender") if number == "sing" else None
    if number == "sing" and (gender not in _GENDER_NAME or gender != adj.get("gender")):
        return None
    # Where animacy is encoded for the adjective's accusative form, it
    # must also be compatible with the noun (e.g. "нового ученика").
    if case == "accs" and adj.get("animacy") and noun.get("animacy") and adj.get("animacy") != noun.get("animacy"):
        return None
    return case, number, gender


def _case_text(cases: set[str]) -> str:
    names = [_CASE_NAME[c] for c in _CASE_ORDER if c in cases]
    return (names[0] + " падеж") if len(names) == 1 else "возможные падежи: " + ", ".join(names)


def _adjacent_agreement(a: Word, b: Word, allowed_cases: set[str] | None = None) -> str | None:
    matches = {m for adj in a.options for noun in b.options if (m := _agreement(adj, noun))}
    if allowed_cases is not None:
        matches = {m for m in matches if m[0] in allowed_cases}
    if not matches:
        return None
    cases = {m[0] for m in matches}
    numbers = {m[1] for m in matches}
    genders = {m[2] for m in matches}
    details = [_case_text(cases)]
    if len(numbers) == 1:
        details.append(_NUMBER_NAME[next(iter(numbers))])
    if len(genders) == 1 and (gender := next(iter(genders))) in _GENDER_NAME:
        details.append(_GENDER_NAME[gender])
    return "Возможное согласование определения с существительным: " + "; ".join(details) + "."


def _governed(run: list[Word], index: int) -> tuple[int, set[str]] | None:
    prep = run[index].primary
    allowed = _PREPOSITION_CASES.get(prep.lemma) if prep.pos == "PREP" else None
    if not allowed:
        return None
    # Permit at most three consecutive full adjectives, then a noun/pronoun.
    j = index + 1
    while j < len(run) and j-index <= 3 and run[j].primary.pos == "ADJF":
        j += 1
    if j >= len(run) or j-index > 4:
        return None
    cases = set()
    for noun in run[j].options:
        case = _case(noun)
        if noun.pos not in _NOMINAL or case not in allowed:
            continue
        if j > index+1 and not all(any(_agreement(adj, noun) for adj in word.options)
                                    for word in run[index+1:j]):
            continue
        cases.add(case)
    if not cases:
        return None
    return j, cases


def _finite(a: Analysis) -> bool:
    return a.pos == "VERB" and a.get("mood") == "indc" and a.get("tense") in {"pres", "past", "futr"}


def _subject_agreement(subject: Word, verb: Word) -> str | None:
    details = set()
    for s in subject.options:
        if s.pos not in _NOMINAL or _case(s) != "nomn":
            continue
        number = s.get("number")
        if number not in _NUMBER_NAME:
            continue
        for v in verb.options:
            if not _finite(v) or number != v.get("number"):
                continue
            if v.get("tense") == "past":
                if number == "sing" and s.get("gender") and s.get("gender") != v.get("gender"):
                    continue
                gender = s.get("gender") if number == "sing" else None
                details.add((_NUMBER_NAME[number], _GENDER_NAME.get(gender, "")))
            else:
                person = "3per" if s.pos == "NOUN" else s.get("person")
                if person not in _PERSON_NAME or person != v.get("person"):
                    continue
                details.add((_NUMBER_NAME[number], _PERSON_NAME[person]))
    if not details:
        return None
    # Do not select one reading when several locally compatible ones exist.
    if len(details) == 1:
        number, extra = next(iter(details))
        return f"Возможное согласование подлежащего со сказуемым: {number}" + (f", {extra}." if extra else ".")
    return "Возможное согласование подлежащего со сказуемым по числу; разбор неоднозначен."


def _gap(word: Word, *, conditional: bool = False) -> bool:
    return (word.primary.pos == "ADVB" or
            (word.primary.pos == "PRCL" and word.surface.lower() in ({"не", "бы", "б"} if conditional else {"не"})))


def _following(run: list[Word], i: int, *, conditional: bool = False) -> int | None:
    j = i + 1
    while j < len(run) and j-i <= 2 and _gap(run[j], conditional=conditional):
        j += 1
    return j if j < len(run) and not _gap(run[j], conditional=conditional) else None


def _modal(a: Analysis, surface: str) -> tuple[str, str, str] | None:
    if _finite(a) and a.lemma in _MODAL_VERBS:
        return _MODAL_VERBS[a.lemma]
    s = surface.lower()
    if a.pos in {"PRED", "ADVB", "ADJS"}:
        if s in {"надо", "нужно", "необходимо", "должен", "должна", "должно", "должны"}:
            return _NECESSITY
        if s == "можно":
            return _PERMISSION
        if s == "нельзя":
            return _PROHIBITION
    if a.pos in {"ADJS", "PRTS"} and s in {"обязан", "обязана", "обязано", "обязаны"}:
        return _NECESSITY
    return None


def recognize(tokens: list[dict]) -> list[dict]:
    text = "".join(t["s"] for t in tokens)
    found: dict[tuple[str, int, int], dict] = {}

    def add(kind, pattern, first, last, meaning):
        start, end = first.start, last.end
        found[(kind, start, end)] = {
            "id": kind, "pattern": pattern, "surface": text[start:end], "start": start, "end": end,
            "meaning": meaning, "status": "candidate",
        }

    for run in _runs(tokens):
        governed_heads: dict[int, set[str]] = {}
        for i, word in enumerate(run):
            governed = _governed(run, i)
            if governed:
                j, cases = governed
                governed_heads[j] = cases
                add("ru_case_government", "Предлог + падежная форма", word, run[j],
                    f"Предлог «{word.surface.lower()}»: {_case_text(cases)}.")
        for i, word in enumerate(run):
            if i+1 < len(run) and (meaning := _adjacent_agreement(word, run[i+1], governed_heads.get(i+1))):
                add("ru_adjective_agreement", "Согласование прилагательного и существительного", word, run[i+1], meaning)
            preceding_negation = (i > 0 and run[i-1].primary.pos == "PRCL" and run[i-1].surface.lower() == "не")
            verb_start = run[i-1] if preceding_negation else word
            j = _following(run, i)
            if j is not None:
                next_word = run[j]
                if i not in governed_heads and (meaning := _subject_agreement(word, next_word)):
                    add("ru_subject_verb_agreement", "Согласование подлежащего и сказуемого", word, next_word, meaning)
                if (any(_finite(a) and a.lemma == "быть" and a.get("tense") == "futr" for a in word.options)
                        and any(a.pos == "INFN" and a.get("aspect") == "impf" for a in next_word.options)):
                    add("ru_compound_future", "Составное будущее время", verb_start, next_word,
                        "Будущая форма глагола «быть» + инфинитив несовершенного вида выражает будущее время." +
                        (" Частица «не» отрицает действие." if preceding_negation else ""))
            modal_end = _following(run, i, conditional=True)
            if modal_end is not None and any(a.pos == "INFN" for a in run[modal_end].options):
                modal = next((m for a in word.options if (m := _modal(a, word.surface))), None)
                if modal:
                    kind, pattern, meaning = modal
                    # "должно быть" can be an introductory expression meaning
                    # "probably"; do not decide between the two without syntax.
                    if not (word.surface.lower() == "должно" and run[modal_end].primary.lemma == "быть"):
                        if preceding_negation:
                            meaning = "Отрицательная модальная конструкция. Частица «не» отрицает модальное значение. " + meaning
                        add(kind, pattern, verb_start, run[modal_end], meaning)
            if (word.surface.lower().endswith(("ся", "сь"))
                    and any(a.pos in {"VERB", "INFN", "GRND"} and a.lemma.endswith("ся") for a in word.options)):
                add("ru_reflexive", "Возвратная форма глагола", word, word,
                    "Постфикс «-ся/-сь» образует возвратную форму. Он может выражать действие на себя, взаимность, страдательное или другое значение; точное значение зависит от контекста.")
            if word.primary.pos == "PRCL" and word.surface.lower() in {"бы", "б"}:
                def past(w):
                    return any(_finite(a) and a.get("tense") == "past" for a in w.options)
                if i and past(run[i-1]):
                    start = i-1
                    if start > 0 and run[start-1].primary.pos == "PRCL" and run[start-1].surface.lower() == "не":
                        start -= 1
                    first, last = run[start], word
                else:
                    k = i+1
                    # "если бы я пришёл" / "я бы не пришёл".
                    if k < len(run) and any(a.pos in _NOMINAL and _case(a) == "nomn" for a in run[k].options):
                        k += 1
                    while k < len(run) and k-i <= 3 and _gap(run[k]):
                        k += 1
                    if k >= len(run) or not past(run[k]):
                        continue
                    first, last = word, run[k]
                add("ru_conditional", "Сослагательное наклонение", first, last,
                    "Форма прошедшего времени с частицей «бы/б» может выражать условное, желаемое или гипотетическое действие.")
    return sorted(found.values(), key=lambda p: (p["start"], p["end"], p["id"]))
