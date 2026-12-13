import logging
from functools import lru_cache

from ..config import settings

log = logging.getLogger(__name__)


def _make(name: str):
    if name == "claude":
        from .claude import ClaudeProvider

        return ClaudeProvider()
    if name == "madlad":
        from .madlad import MadladTranslator

        return MadladTranslator()
    from .nllb import NllbTranslator

    return NllbTranslator()


class FallbackTranslator:
    """Основной переводчик с запасным: если основной упал или зациклился, перевод делает запасной.

    name возвращает того, кто перевёл в последний раз (роутер читает его сразу после перевода).
    """

    def __init__(self, primary, fallback) -> None:
        self.primary, self.fallback = primary, fallback
        if hasattr(primary, "raise_on_degenerate"):
            primary.raise_on_degenerate = True
        self.name = primary.name

    def _call(self, method: str, *args):
        try:
            result = getattr(self.primary, method)(*args)
            self.name = self.primary.name
            return result
        except Exception as e:  # noqa: BLE001
            log.warning("Основной переводчик %s не справился (%s), перевожу через %s", self.primary.name, e, self.fallback.name)
            result = getattr(self.fallback, method)(*args)
            self.name = self.fallback.name
            return result

    def translate(self, text: str, lang: str) -> str:
        return self._call("translate", text, lang)

    def translate_detailed(self, text: str, lang: str):
        return self._call("translate_detailed", text, lang)

    def translate_word(self, word: str, lang: str, context: str | None = None) -> str:
        return self._call("translate_word", word, lang, context)


@lru_cache
def get_translator():
    primary = _make(settings.translation_provider)
    fb = settings.translation_fallback.strip().lower()
    if fb and fb != settings.translation_provider:
        return FallbackTranslator(primary, _make(fb))
    return primary


@lru_cache
def get_explainer():
    """Объяснения даёт Claude, если указан ключ. Иначе — только разбор по правилам."""
    if not settings.anthropic_api_key:
        return None
    from .claude import ClaudeProvider

    return ClaudeProvider()
