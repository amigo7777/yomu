"""Conservative English verb-chain recognition from one spaCy analysis.

Use tags and dependency links, not Russian display strings or suffix guesses.
The public result follows the Japanese grammar candidate contract.
"""
from collections import defaultdict
from dataclasses import dataclass
import re


@dataclass(frozen=True)
class Morph:
    form: str
    lemma: str
    pos: str
    tag: str
    dep: str
    head: int  # original code-point offset of the dependency head
    start: int
    end: int
    run: int


_AUX = {"aux", "auxpass"}
_SUBJECT = {"nsubj", "nsubjpass"}
_FINITE = {"VBP": "Present", "VBZ": "Present", "VBD": "Past"}
_VERB = {"VERB", "AUX"}
_BLANK_LINE = re.compile(r"(?:\r?\n)[^\S\r\n]*(?:\r?\n)")
_NEG = {"not", "n't"}


def _morphs(tokens):
    cursor = run = 0
    for token in tokens:
        surface = token["s"]
        parts = token.get("m", [])
        if (token.get("t") == "w" and parts and
                "".join(p.get("f", "") for p in parts) == surface):
            for part in parts:
                end = cursor + len(part["f"])
                # Older stored tokens lack these fields: do not infer syntax.
                if (part.get("tag") and part.get("dep") and
                        type(part.get("head")) is int):
                    yield Morph(part["f"], part["l"].lower(), part["p"], part["tag"],
                                part["dep"], part["head"], cursor, end, run)
                else:
                    # Missing evidence breaks a chain rather than disappearing.
                    run += 1
                cursor = end
        else:
            if surface.strip() or _BLANK_LINE.search(surface):
                run += 1
            cursor += len(surface)


def _anchor(morph, by_start):
    """Follow nested auxiliary heads, rejecting loops or missing evidence."""
    seen = set()
    while morph.dep in _AUX:
        if morph.start in seen or morph.head not in by_start:
            return None
        seen.add(morph.start)
        morph = by_start[morph.head]
    return morph.start


def _valid_gap(gap, anchor, chain, by_start):
    if gap.pos == "ADV" or gap.form.lower().replace("’", "'") in _NEG:
        return _anchor(by_start[gap.head], by_start) == anchor.start if gap.head in by_start else False
    # Inversion: allow one simple nominal subject and its local modifiers
    # between the first (finite) auxiliary and the rest of the chain.
    if len(chain) < 2 or not chain[0].end <= gap.start < chain[1].start:
        return False
    cur = gap
    seen = set()
    while cur.dep in {"det", "amod", "compound", "poss", "nummod"}:
        if cur.start in seen or cur.head not in by_start:
            return False
        seen.add(cur.start)
        cur = by_start[cur.head]
        if not chain[0].end <= cur.start < chain[1].start:
            return False
    return (cur.dep in _SUBJECT and cur.pos in {"NOUN", "PROPN", "PRON"}
            and cur.head in by_start
            and _anchor(by_start[cur.head], by_start) == anchor.start)


def _classify(chain):
    """Validate morphological government and order:
    modal? -> perfect have? -> progressive be? -> passive be? -> main verb.
    """
    first = chain[0]
    if first.tag == "MD" and len(chain) > 1:
        tense = "Future" if first.lemma == "will" else "Modal"
    else:
        tense = _FINITE.get(first.tag)
    if tense is None:
        return None

    perfect = progressive = passive = False
    for i, (aux, next_verb) in enumerate(zip(chain, chain[1:])):
        if aux.dep not in _AUX or aux.pos not in _VERB or next_verb.pos not in _VERB:
            return None
        if aux.tag == "MD":
            if i != 0 or next_verb.tag != "VB":
                return None
        elif aux.lemma == "do":
            if i != 0 or len(chain) != 2 or first.tag not in _FINITE or next_verb.tag != "VB":
                return None
        elif aux.lemma == "have":
            if perfect or progressive or passive or aux.dep != "aux" or next_verb.tag != "VBN":
                return None
            perfect = True
        elif aux.lemma == "be":
            # 's + a past participle can be "has" or "is". A parser
            # guess alone is not reliable enough to distinguish them.
            if aux.form.lower().replace("’", "'") == "'s" and next_verb.tag == "VBN":
                return None
            if (next_verb.tag == "VBG" and aux.dep == "aux"
                    and not progressive and not passive):
                progressive = True
            elif (next_verb.tag == "VBN" and aux.dep == "auxpass"
                    and not passive and i == len(chain) - 2):
                passive = True
            else:
                return None
        else:
            return None

    aspect = ("Perfect Continuous" if perfect and progressive else
              "Perfect" if perfect else "Continuous" if progressive else "Simple")
    name = f"{tense} {aspect}" if tense != "Modal" else (
        "Modal + verb" if aspect == "Simple" else f"Modal {aspect}")
    kind = f"en_{tense.lower()}_{aspect.lower().replace(' ', '_')}"
    if passive:
        name = "Modal Passive" if name == "Modal + verb" else name + " Passive"
        kind += "_passive"
    time = {
        "Present": "Форма настоящего времени.",
        "Past": "Форма прошедшего времени.",
        "Future": "Конструкция с will; обычно будущее время.",
        "Modal": "Модальный глагол; значение зависит от выбранного модального глагола и контекста.",
    }[tense]
    simple = {
        "Present": "Обычно описывает регулярные действия, факты или состояния.",
        "Past": "Обычно описывает действие или состояние в прошлом.",
        "Future": "Может выражать прогноз, решение или намерение.",
        "Modal": "После модального глагола используется базовая форма.",
    }[tense]
    explanation = {
        "Simple": simple,
        "Continuous": "Be + форма на -ing: действие в процессе.",
        "Perfect": "Have + III форма: действие или состояние соотнесено с другим моментом.",
        "Perfect Continuous": "Have + been + форма на -ing: длительность действия или состояния до некоторого момента.",
    }[aspect]
    if passive:
        explanation += (" Пассивный залог (be + III форма): действие направлено на подлежащее;"
                        " некоторые сочетания могут обозначать состояние.")
    return kind, name, f"{time} {explanation}"


def recognize(tokens: list[dict]) -> list[dict]:
    text = "".join(t["s"] for t in tokens)
    morphs = list(_morphs(tokens))
    by_start = {m.start: m for m in morphs}
    order = {m.start: i for i, m in enumerate(morphs)}
    aux_by_anchor = defaultdict(list)
    for m in morphs:
        if m.dep in _AUX and m.pos in _VERB:
            root = _anchor(m, by_start)
            if root is not None:
                aux_by_anchor[root].append(m)

    result = []
    for anchor in morphs:
        if anchor.pos not in _VERB or anchor.dep in _AUX:
            continue
        chain = [*aux_by_anchor[anchor.start], anchor]
        if any(m.run != anchor.run or m.start >= anchor.start for m in chain[:-1]):
            continue  # do not drop an auxiliary separated by punctuation
        start = chain[0].start
        members = {m.start for m in chain}
        interval = morphs[order[start]:order[anchor.start] + 1]
        if (_BLANK_LINE.search(text[start:anchor.end]) or
                any(m.start not in members and not _valid_gap(m, anchor, chain, by_start) for m in interval)):
            continue
        if classification := _classify(chain):
            kind, pattern, meaning = classification
            end = anchor.end
            following = order[anchor.start] + 1
            if (len(chain) == 1 and anchor.form.lower().replace("’", "'") == "'s"
                    and following < len(morphs)):
                complement = morphs[following]
                if (complement.run == anchor.run and complement.head == anchor.start
                        and complement.dep in {"attr", "acomp"}
                        and (complement.tag == "VBN" or
                             (complement.pos == "NOUN" and complement.form.lower().endswith("ing")))):
                    # The model can mistake "She's reading" for an attributive
                    # noun and "She's gone" for an adjective. Abstain instead
                    # of presenting a misleading simple-tense fragment.
                    continue
            # Two common local constructions involving a following to-infinitive.
            # Do not mistake lexical "go to school" / "use a pen to write" for them.
            if following + 1 < len(morphs):
                marker, infinitive = morphs[following:following + 2]
                if (marker.run == infinitive.run == anchor.run
                        and marker.form.lower() == "to" and marker.tag == "TO"
                        and marker.dep == "aux" and marker.head == infinitive.start
                        and infinitive.tag == "VB" and infinitive.pos in _VERB
                        and infinitive.dep == "xcomp" and infinitive.head == anchor.start
                        and not _BLANK_LINE.search(text[start:infinitive.end])):
                    if kind in {"en_present_continuous", "en_past_continuous"} and anchor.lemma == "go":
                        kind, pattern = "en_be_going_to", "Be going to + verb"
                        meaning = ("Конструкция обычно выражает намерение или прогноз; "
                                   "в контексте также возможно буквальное движение с целью.")
                        end = infinitive.end
                    elif kind == "en_past_simple" and anchor.form.lower() == "used" and len(chain) == 1:
                        kind, pattern = "en_used_to", "Used to + verb"
                        meaning = "Привычное действие или состояние в прошлом, часто в противопоставлении настоящему."
                        end = infinitive.end
            # Include immediately following negation of a finite copula.
            if len(chain) == 1 and end == anchor.end and following < len(morphs):
                m = morphs[following]
                if (m.run == anchor.run and m.dep == "neg" and m.head == anchor.start
                        and m.form.lower().replace("’", "'") in _NEG):
                    end = m.end
            result.append(dict(id=kind, pattern=pattern, surface=text[start:end],
                               start=start, end=end, meaning=meaning, status="candidate"))

    # For equal starts prefer the longer coherent span; otherwise emit in
    # text order without overlapping candidates.
    result.sort(key=lambda m: (m["start"], -(m["end"] - m["start"])))
    accepted = []
    for item in result:
        if not accepted or item["start"] >= accepted[-1]["end"]:
            accepted.append(item)
    return accepted
