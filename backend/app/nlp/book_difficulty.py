"""Descriptive, bounded book diagnostics over stored NLP tokens (no model inference)."""
from collections import Counter
from dataclasses import dataclass, field
import math
import re
import unicodedata

from .languages import get_source_module, segment_sentences
from .levels import CEFR, JA, match_reading

SAMPLE_PARAGRAPHS = 16
MAX_PARAGRAPH_CHARS = 2000
MIN_LEVEL_TOKENS = 20
MIN_LEVEL_COVERAGE = 0.5
SCALES = {"ja": tuple(JA), "ko": tuple(f"TOPIK{i}" for i in range(1, 7)),
          "en": tuple(CEFR), "ru": ()}
CONTENT_POS = {
    "ja": {"名詞", "動詞", "形容詞", "形状詞", "副詞"},
    "ko": {"NNG", "VV", "VA", "MAG"},
    "en": {"NOUN", "VERB", "ADJ", "ADV"},
    "ru": {"NOUN", "ADJF", "ADJS", "COMP", "VERB", "INFN", "PRTF", "PRTS", "GRND", "ADVB"},
}


def sample_indices(total: int) -> list[int]:
    """Evenly spaced, reproducible indices including the first/last paragraph."""
    count = min(max(total, 0), SAMPLE_PARAGRAPHS)
    if count <= 1:
        return list(range(count))
    return [i * (total - 1) // (count - 1) for i in range(count)]


def lexical_key(lang: str, token: dict) -> tuple[str, str] | None:
    if token.get("t") != "w" or token.get("n") or token.get("p") not in CONTENT_POS[lang]:
        return None
    lemma = token.get("l")
    parts = token.get("m") or []
    if lang == "en" and len(parts) > 1:
        lemma = parts[0].get("l")  # lexical head of a combined contraction
    if not isinstance(lemma, str) or not any(c.isalpha() for c in lemma):
        return None
    if lang in ("en", "ru"):
        lemma = unicodedata.normalize("NFC", lemma.lower())
    if not 0 < len(lemma) <= 200:
        return None
    reading = token.get("lr") or (token.get("r") if token.get("s") == lemma else "")
    return lemma, (reading or "") if lang == "ja" else ""


def _level(lang: str, value: str | None) -> str | None:
    s = (value or "").upper().replace(" ", "")
    if lang == "ko":
        m = re.fullmatch(r"(?:TOPIK)?([1-6])(?:급)?", s)
        s = f"TOPIK{m[1]}" if m else ""
    return s if s in SCALES[lang] else None


def resolve_level(lang: str, reading: str, entries: list[tuple[str | None, str | None]]) -> str | None:
    # Do not let a different reading, or a conflicting/untagged homograph,
    # manufacture level evidence. Without reading, all entries must agree.
    if lang == "ja" and reading:
        indices = match_reading([r for r, _ in entries], reading)
        entries = [entries[i] for i in indices]
    levels = {_level(lang, level) for _, level in entries}
    return next(iter(levels)) if len(levels) == 1 and None not in levels else None


def _grammar_ready(lang: str, words: list[dict]) -> bool:
    if lang == "ko" or not words:
        return False
    for word in words:
        parts = word.get("m") or []
        if not isinstance(parts, list) or not parts:
            return False
        for part in parts:
            if not isinstance(part, dict):
                return False
            if lang == "en" and not (part.get("tag") and part.get("dep") and type(part.get("head")) is int):
                return False
            if lang == "ru" and not isinstance(part.get("features"), dict):
                return False
            if lang == "ja" and not (part.get("f") and part.get("p") and part.get("l")):
                return False
    return True


@dataclass
class Sample:
    lang: str
    requested: int
    paragraphs: int = 0
    words: int = 0
    sentence_words: int = 0
    sentences: int = 0
    grammar_paragraphs: int = 0
    grammar_words: int = 0
    grammar: Counter = field(default_factory=Counter)
    lexical: Counter = field(default_factory=Counter)

    def add(self, text: str, tokens: list[dict]) -> None:
        # Legacy/inconsistent token streams cannot yield trustworthy offsets.
        if (not text or len(text) > MAX_PARAGRAPH_CHARS or not isinstance(tokens, list)
                or len(tokens) > len(text) or not all(isinstance(t, dict) and isinstance(t.get("s"), str)
                    and t["s"] and t.get("t") in ("w", "x") for t in tokens)
                or "".join(t["s"] for t in tokens) != text):
            return
        self.paragraphs += 1
        words = [t for t in tokens if t["t"] == "w"]
        self.words += len(words)
        for t in words:
            key = lexical_key(self.lang, t)
            if key:
                self.lexical[key] += 1
        segments = segment_sentences(text, self.lang)
        counts = [0] * len(segments)
        cursor = j = 0
        for t in tokens:
            while j < len(segments) and cursor >= segments[j].end:
                j += 1
            if t["t"] == "w" and j < len(segments) and segments[j].start <= cursor and cursor + len(t["s"]) <= segments[j].end:
                counts[j] += 1
            cursor += len(t["s"])
        self.sentences += sum(n > 0 for n in counts)
        self.sentence_words += sum(counts)
        if _grammar_ready(self.lang, words):
            recognizer = get_source_module(self.lang).grammar
            if recognizer is not None:
                self.grammar.update(m["id"] for m in recognizer(tokens))
                self.grammar_paragraphs += 1
                self.grammar_words += len(words)

    @property
    def lemmas(self) -> set[str]:
        return {lemma for lemma, _ in self.lexical}

    def report(self, levels: dict, saved: set[str], review: set[str]) -> dict:
        count = sum(self.lexical.values())
        distribution = dict.fromkeys(SCALES[self.lang], 0)
        for (lemma, reading), frequency in self.lexical.items():
            level = resolve_level(self.lang, reading, levels.get(lemma, []))
            if level:
                distribution[level] += frequency
        known = sum(distribution.values())
        estimate = None
        if known >= MIN_LEVEL_TOKENS and known / count >= MIN_LEVEL_COVERAGE:
            threshold, accumulated = math.ceil(known * 0.8), 0
            for level, frequency in distribution.items():
                accumulated += frequency
                if accumulated >= threshold:
                    estimate = level
                    break
        saved_count = sum(n for (lemma, _), n in self.lexical.items() if lemma in saved)
        review_count = sum(n for (lemma, _), n in self.lexical.items() if lemma in review)
        return dict(sampled_paragraphs=self.paragraphs, requested_paragraphs=self.requested,
                    word_tokens=self.words, content_tokens=count, unique_lemmas=len(self.lemmas),
                    level_counts=distribution, levelled_tokens=known, unlevelled_tokens=count-known,
                    lexical_estimate=estimate, sentences=self.sentences,
                    mean_sentence_words=round(self.sentence_words / self.sentences, 2) if self.sentences else None,
                    grammar_paragraphs=self.grammar_paragraphs, grammar_words=self.grammar_words,
                    grammar_candidates=sum(self.grammar.values()) if self.grammar_words else None,
                    grammar_types=dict(sorted(self.grammar.items())),
                    grammar_per_100_words=round(100*sum(self.grammar.values())/self.grammar_words, 2) if self.grammar_words else None,
                    saved_tokens=saved_count, review_tokens=review_count,
                    review_coverage=round(review_count/count, 4) if count else None)


def recommendation_key(report: dict) -> tuple:
    # No cross-language scale mapping or claim of mastery. For ties use
    # a transparent structural proxy, not a purported difficulty score.
    return (-report["review_tokens"] / report["content_tokens"],
            report["mean_sentence_words"] if report["mean_sentence_words"] is not None else math.inf,
            report["id"])
