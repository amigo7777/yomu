SUPPORTED = ("ja", "ko")


def analyze(lang: str, text: str) -> list[dict]:
    """Разбивает текст на токены. Склейка всех 's' даёт исходный текст."""
    if lang == "ja":
        from .ja import analyze as run
    elif lang == "ko":
        from .ko import analyze as run
    else:
        raise ValueError(f"Язык не поддерживается: {lang}")
    return run(text)
