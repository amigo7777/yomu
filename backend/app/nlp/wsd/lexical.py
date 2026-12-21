"""Language-specific lexical evidence. No semantic similarity or MT calls."""
from collections.abc import Callable
from dataclasses import dataclass
from functools import lru_cache
import re
import unicodedata


_WORD = re.compile(r"[^\W_]+|[^\s]", re.UNICODE)
# Keep Russian stress marks attached to their word so offsets remain exact.
_RUSSIAN_WORD = re.compile(r"(?:[^\W_][\u0301\u0341]*)+|[^\s]", re.UNICODE)
_RUSSIAN = re.compile(r"[а-яё]+")
_STOP = {
    "ru": frozenset("и а но в во на к с со от до для из по о об за не или это".split()),
    "en": frozenset("a an the to of in on at for and or but not is are".split()),
}


@dataclass(frozen=True)
class LexicalMatch:
    alternative: str
    match_type: str  # exact | lemma
    target_start: int
    target_end: int
    target_text: str


@dataclass(frozen=True)
class _Token:
    text: str
    lemma: str | None
    start: int
    end: int


def _normalize(word: str, lang: str) -> str:
    value = unicodedata.normalize("NFKC", word).casefold()
    return value.replace("ё", "е").replace("\u0301", "").replace("\u0341", "") if lang == "ru" else value


@lru_cache(maxsize=1)
def _russian_analyzer():
    # Lazy: the normal reader and translation routes do not load this dictionary.
    from pymorphy3 import MorphAnalyzer
    return MorphAnalyzer(lang="ru")


@lru_cache(maxsize=8192)
def russian_lemma(word: str) -> str | None:
    if not _RUSSIAN.fullmatch(word):
        return None
    # Do not silently choose the first parse of an ambiguous target word.
    forms = {_normalize(p.normal_form, "ru") for p in _russian_analyzer().parse(word) if p.is_known}
    return next(iter(forms)) if len(forms) == 1 else None


class LexicalMatcher:
    """Whole gloss-alternative matches; punctuation cannot be crossed implicitly."""

    def __init__(self, lang: str, text: str, start: int = 0,
                 lemmatizer: Callable[[str], str | None] | None = None):
        self.lang = lang
        self.text = text
        self.start = start
        self.lemmatizer = lemmatizer if lemmatizer is not None else (russian_lemma if lang == "ru" else None)
        self.tokens = self._tokens(text)

    def _tokens(self, text: str) -> list[_Token]:
        result = []
        for match in (_RUSSIAN_WORD if self.lang == "ru" else _WORD).finditer(text):
            word = _normalize(match.group(), self.lang)
            lemma = self.lemmatizer(word) if self.lemmatizer else None
            result.append(_Token(word, lemma, match.start(), match.end()))
        return result

    def match(self, gloss: str) -> tuple[LexicalMatch, ...]:
        result = {}
        # The importer stores groups joined by semicolon. Alternatives are only
        # lexical probes, not claimed JMdict sense IDs or cross-language pairs.
        for alternative in dict.fromkeys(part.strip() for part in gloss.split(";") if part.strip()):
            phrase = self._tokens(alternative)
            if not any(t.text.isalnum() and t.text not in _STOP.get(self.lang, ()) for t in phrase):
                continue
            for i in range(len(self.tokens) - len(phrase) + 1):
                window = self.tokens[i:i+len(phrase)]
                exact = all(a.text == b.text for a, b in zip(phrase, window))
                same = exact or all(a.text == b.text or (a.lemma is not None and a.lemma == b.lemma)
                                    for a, b in zip(phrase, window))
                if not same:
                    continue
                a, b = window[0].start, window[-1].end
                match = LexicalMatch(alternative, "exact" if exact else "lemma",
                                     self.start+a, self.start+b, self.text[a:b])
                key = (a, b)
                if key not in result or (exact and result[key].match_type != "exact"):
                    result[key] = match
        return tuple(sorted(result.values(), key=lambda m: (m.target_start, m.target_end)))
