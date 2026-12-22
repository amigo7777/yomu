"""Conservative source-sense identity and gloss evidence for multilingual WSD.

A shared explicit native sense is evidence of equivalence; matching translations,
legacy row/index pairs, and overlapping (multi-origin) candidates are not.
"""
from collections.abc import Sequence
from functools import lru_cache

from ..dictionary_candidates import DictionaryCandidate
from .lexical import _normalize, _russian_analyzer

def sense_key(candidate: DictionaryCandidate) -> tuple | None:
    keys = set()
    for origin in candidate.origins:
        if (origin.source != "lexicon" or not origin.dataset_key or not origin.dataset_version
                or origin.sense_id is None):
            return None
        keys.add((candidate.source_lang, candidate.headword, candidate.reading,
                  origin.dataset_key, origin.dataset_version, origin.entry_id, origin.sense_id))
    return next(iter(keys)) if len(keys) == 1 else None


def same_sense(candidates: Sequence[DictionaryCandidate], left: int, right: int) -> bool:
    if left == right:
        return True
    key = sense_key(candidates[left])
    return key is not None and key == sense_key(candidates[right])


def preferred_candidate(candidates: Sequence[DictionaryCandidate], ranked_indices: Sequence[int],
                        target_lang: str) -> int:
    """Return a target-language representation of the winning explicit sense.

    The first index is the evidence winner; prefer a unique linked target gloss.
    Never switch to a candidate with a conflicting reading or inferred sense.
    """
    top = ranked_indices[0]
    if candidates[top].gloss_lang == target_lang:
        return top
    linked = [i for i in ranked_indices if candidates[i].gloss_lang == target_lang
              and candidates[i].reading_match != "mismatch" and same_sense(candidates, top, i)]
    return linked[0] if len(linked) == 1 else top


def alternatives(gloss: str) -> tuple[str, ...]:
    return tuple(dict.fromkeys(part.strip() for part in gloss.split(";") if part.strip()))


@lru_cache(maxsize=8192)
def _russian_pos_kind(word: str) -> str | None:
    tags = {p.tag.POS for p in _russian_analyzer().parse(word) if p.is_known}
    return ("noun" if tags == {"NOUN"} else
            "verb" if tags and tags <= {"INFN", "VERB"} else None)


def excluded_alternatives(candidate: DictionaryCandidate) -> tuple[str, ...]:
    """Suppress a clear mixed noun/verb import anomaly as contextual evidence.

    Scoped to WikDict EN→RU and source-declared noun/verb senses. Require a
    compatible synonym in the same group and only exclude single known words
    with exclusively opposite POS parses. Keep unknown/ambiguous/multiword
    glosses and entirely transposed groups (legitimate translation shifts).
    Original dictionary text is never changed.
    """
    if candidate.source_lang != "en" or candidate.gloss_lang != "ru" or not candidate.origins:
        return ()
    if any(o.source != "lexicon" or o.dataset_key != "wikdict-en-ru" for o in candidate.origins):
        return ()
    positions = {o.sense_pos for o in candidate.origins}
    if positions not in ({"n"}, {"v"}):
        return ()
    expected = "noun" if positions == {"n"} else "verb"
    parts = alternatives(candidate.gloss)
    if len(parts) < 2:
        return ()
    compatible, opposite = [], []
    for part in parts:
        word = _normalize(part, "ru")
        if not word.isalpha() or not all("а" <= c <= "я" for c in word):
            continue
        kind = _russian_pos_kind(word)
        if kind == expected:
            compatible.append(part)
        elif kind:
            opposite.append(part)
    return tuple(opposite) if compatible else ()


def evidence_gloss(candidate: DictionaryCandidate, excluded: tuple[str, ...]) -> str:
    if not excluded:
        return candidate.gloss
    return "; ".join(p for p in alternatives(candidate.gloss) if p not in excluded)
