import logging
from functools import lru_cache

from ..config import settings
from .languages import default_target, requires_local, supports_local, validate_pair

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

    def _call(self, method: str, *args, **kwargs):
        try:
            result = getattr(self.primary, method)(*args, **kwargs)
            self.name = self.primary.name
            return result
        except Exception as e:  # noqa: BLE001
            log.warning("Основной переводчик %s не справился (%s), перевожу через %s", self.primary.name, e, self.fallback.name)
            result = getattr(self.fallback, method)(*args, **kwargs)
            self.name = self.fallback.name
            return result

    def _translation(self, method: str, text: str, lang: str, target_lang: str):
        validate_pair(lang, target_lang)
        if requires_local(lang, target_lang) and not supports_local(self.primary.name, self.fallback.name):
            raise ValueError("This translation pair requires local MADLAD/NLLB providers")
        if target_lang == "ru" and lang != "en":
            # Preserve the old call contract, including legacy providers.
            return self._call(method, text, lang)
        return self._call(method, text, lang, target_lang=target_lang)

    def translate(self, text: str, lang: str, *, target_lang: str = "ru") -> str:
        return self._translation("translate", text, lang, target_lang)

    def translate_detailed(self, text: str, lang: str, *, target_lang: str = "ru"):
        return self._translation("translate_detailed", text, lang, target_lang)

    def translate_word(self, word: str, lang: str, context: str | None = None,
                       *, target_lang: str | None = None) -> str:
        target = default_target(lang) if target_lang is None else target_lang
        validate_pair(lang, target)
        if requires_local(lang, target) and not supports_local(self.primary.name, self.fallback.name):
            raise ValueError("This translation pair requires local MADLAD/NLLB providers")
        if target == "ru":
            return self._call("translate_word", word, lang, context)
        return self._call("translate_word", word, lang, context, target_lang=target)


    def translate_word_with_source(self, word: str, lang: str, context: str | None,
                                   *, target_lang: str) -> tuple[str, str]:
        """Return the actual provider with the result, without shared name state."""
        validate_pair(lang, target_lang)
        if requires_local(lang, target_lang) and not supports_local(self.primary.name, self.fallback.name):
            raise ValueError("This translation pair requires local MADLAD/NLLB providers")
        kwargs = {} if target_lang == "ru" else {"target_lang": target_lang}
        try:
            return self.primary.translate_word(word, lang, context, **kwargs), self.primary.name
        except Exception as e:
            log.warning("Word translation failed in %s (%s); trying %s", self.primary.name, e, self.fallback.name)
            return self.fallback.translate_word(word, lang, context, **kwargs), self.fallback.name

    def translate_word_batch(self, words: list[str], lang: str, *, target_lang: str) -> tuple[str, list[str | None]]:
        validate_pair(lang, target_lang)
        if not supports_local(self.primary.name, self.fallback.name):
            raise ValueError("Word batches require local MADLAD/NLLB providers")
        # Unlike the legacy word route, batch outcomes carry the actual
        # provider. Do not overwrite the shared last-sentence provider name.
        try:
            return self.primary.translate_word_batch(words, lang, target_lang=target_lang)
        except Exception as e:
            log.warning("Optional word batch failed in %s (%s); trying %s", self.primary.name, e, self.fallback.name)
            return self.fallback.translate_word_batch(words, lang, target_lang=target_lang)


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
