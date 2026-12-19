from .languages import SUPPORTED, get_language_module, get_source_module, segment_sentences


def analyze(lang: str, text: str) -> list[dict]:
    """Разбивает текст на токены. Склейка всех 's' даёт исходный текст."""
    return get_source_module(lang).analyze(text)
