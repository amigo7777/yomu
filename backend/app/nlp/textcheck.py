"""Проверка машинного перевода на зацикливание (MADLAD иногда повторяет одно и то же до лимита длины).

Чистые функции без зависимостей от моделей, чтобы их можно было тестировать отдельно.
"""
import re

_WORD = re.compile(r"\w+(?:-\w+)*", re.U)
_CHAR_LOOP = re.compile(r"(.{1,6}?)\1{5,}", re.S)  # «аааааа», «ха-ха-ха-ха-ха-ха»
_PHRASE_LOOP = re.compile(r"(\b\w+(?:[\s,;.!?…]+\w+){0,4}?)(?:[\s,;.!?…]+\1\b){2,}", re.I | re.U)
_WORD_LOOP = re.compile(r"\b(\w+)(?:[\s,;.!?…]+\1\b){3,}", re.I | re.U)  # одно слово подряд 4 раза и больше

MAX_NEW_TOKENS = 400


def token_budget(n_in: int) -> int:
    """Сколько токенов перевода разрешено на n_in входных. Лишний запас — это место для петли."""
    return min(MAX_NEW_TOKENS, max(24, 3 * n_in + 16))


def has_repetition(text: str) -> bool:
    return bool(_CHAR_LOOP.search(text) or _PHRASE_LOOP.search(text) or _WORD_LOOP.search(text))


def looks_degenerate(out: str, src: str) -> bool:
    out = (out or "").strip()
    if not out:
        return True
    if has_repetition(out):
        return True
    return len(out) > 6 * max(len(src), 1) + 40  # перевод в разы длиннее оригинала


def collapse_repeats(text: str) -> str:
    """Схлопывает повторяющиеся подряд слова и фразы до одного раза. Запасной вариант, если повтор не удалось убрать."""
    prev = None
    while prev != text:
        prev = text
        text = _PHRASE_LOOP.sub(r"\1", text)
        text = _WORD_LOOP.sub(r"\1", text)
        text = _CHAR_LOOP.sub(r"\1", text)
    return text.strip()
