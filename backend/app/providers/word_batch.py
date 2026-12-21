"""Small bounded batches for optional word glosses, separate from sentence MT."""
import re

from ..nlp.textcheck import looks_degenerate

MAX_WORD_BATCH = 8
_CHAR = {
    "ru": re.compile(r"[А-Яа-яЁё]"),
    "en": re.compile(r"[A-Za-z]"),
    "ja": re.compile(r"[ぁ-ゖァ-ヺ一-龯]"),
    "ko": re.compile(r"[가-힣]"),
}


def validate_words(words: list[str]) -> None:
    if not 1 <= len(words) <= MAX_WORD_BATCH or any(
        not isinstance(w, str) or not w.strip() or len(w) > 80 for w in words
    ):
        raise ValueError("Invalid word batch")


def clean_gloss(word: str, text: str | None, target: str) -> str | None:
    """Reject clearly bad or wrong-script isolated outputs, not certify meaning."""
    if not isinstance(text, str):
        return None
    text = text.strip()
    if not text or len(text) > 160 or looks_degenerate(text, word):
        return None
    if not _CHAR[target].search(text):
        return None
    return text


def clean_batch(words: list[str], outputs: list[str], target: str) -> list[str | None]:
    if len(outputs) != len(words):
        raise ValueError("Word batch result count mismatch")
    return [clean_gloss(word, out, target) for word, out in zip(words, outputs)]
