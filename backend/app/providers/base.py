from typing import Protocol


class Translator(Protocol):
    name: str

    def translate(self, text: str, lang: str, *, target_lang: str = "ru") -> str: ...

    def translate_word(self, word: str, lang: str, context: str | None = None) -> str: ...


class Explainer(Protocol):
    name: str

    def explain(self, text: str, lang: str, words: list[dict]) -> dict: ...


from .result import TranslationResult


class DetailedTranslator(Translator, Protocol):
    def translate_detailed(self, text: str, lang: str, *, target_lang: str = "ru") -> TranslationResult: ...
