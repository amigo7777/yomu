from functools import lru_cache

from ..config import settings


@lru_cache
def get_translator():
    if settings.translation_provider == "claude":
        from .claude import ClaudeProvider

        return ClaudeProvider()
    if settings.translation_provider == "madlad":
        from .madlad import MadladTranslator

        return MadladTranslator()
    from .nllb import NllbTranslator

    return NllbTranslator()


@lru_cache
def get_explainer():
    """Объяснения даёт Claude, если указан ключ. Иначе — только разбор по правилам."""
    if not settings.anthropic_api_key:
        return None
    from .claude import ClaudeProvider

    return ClaudeProvider()
