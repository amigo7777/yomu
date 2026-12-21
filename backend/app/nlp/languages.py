"""Registry of language-specific NLP capabilities.

A segmenter is not evidence that a language can be used to read books.
Source features, model codes and supported translation/alignment pairs are
separate contracts. Keep heavy analyzers lazy: importing the registry must
not initialize UniDic, Kiwi or any translation/embedding model.
"""
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from types import MappingProxyType
from typing import Literal

from .common import SentenceSegment, segment_japanese_sentences, segment_korean_sentences
from .english import segment_english_sentences
from .russian import segment_russian_sentences

SourceLanguage = Literal["ja", "ko", "en", "ru"]
SentenceSegmenter = Callable[[str], list[SentenceSegment]]
TokenAnalyzer = Callable[[str], list[dict]]
GrammarRecognizer = Callable[[list[dict]], list[dict]]


@dataclass(frozen=True, slots=True)
class SourceFeatures:
    analyze: TokenAnalyzer
    grammar: GrammarRecognizer | None = None
    # Preserve the translation cache namespace of each existing pipeline.
    cache_suffix: str = ""
    paragraph_joiner: str = " "
    txt_encodings: tuple[str, ...] = ("utf-8-sig",)
    contextual_translation: bool = False


@dataclass(frozen=True, slots=True)
class LanguageModule:
    code: str
    segmenter: SentenceSegmenter
    source: SourceFeatures | None = None


def _analyze_ja(text: str) -> list[dict]:
    from .ja import analyze
    return analyze(text)


def _analyze_ko(text: str) -> list[dict]:
    from .ko import analyze
    return analyze(text)


def _analyze_en(text: str) -> list[dict]:
    from .en import analyze
    return analyze(text)


def _analyze_ru(text: str) -> list[dict]:
    from .ru import analyze
    return analyze(text)


def _grammar_en(tokens: list[dict]) -> list[dict]:
    from .en_grammar import recognize
    return recognize(tokens)


def _grammar_ja(tokens: list[dict]) -> list[dict]:
    from .grammar_patterns import recognize
    return recognize(tokens)


def _grammar_ru(tokens: list[dict]) -> list[dict]:
    from .ru_grammar import recognize
    return recognize(tokens)


LANGUAGE_MODULES: Mapping[str, LanguageModule] = MappingProxyType({
    "ja": LanguageModule("ja", segment_japanese_sentences, SourceFeatures(
        analyze=_analyze_ja,
        grammar=_grammar_ja,
        cache_suffix=":ja-nlp-v2:grammar-v1",
        paragraph_joiner="",
        txt_encodings=("utf-8-sig", "cp932"),
        contextual_translation=True,
    )),
    "ko": LanguageModule("ko", segment_korean_sentences, SourceFeatures(
        analyze=_analyze_ko,
        txt_encodings=("utf-8-sig", "cp949"),
    )),
    "en": LanguageModule("en", segment_english_sentences, SourceFeatures(
        analyze=_analyze_en,
        grammar=_grammar_en,
        cache_suffix=":en-nlp-v2:grammar-v1",
        txt_encodings=("utf-8-sig", "cp1252"),
    )),
    "ru": LanguageModule("ru", segment_russian_sentences, SourceFeatures(
        analyze=_analyze_ru,
        grammar=_grammar_ru,
        cache_suffix=":ru-nlp-v2:grammar-v1",
        txt_encodings=("utf-8-sig", "cp1251"),
    )),
})

SUPPORTED = tuple(code for code, module in LANGUAGE_MODULES.items() if module.source is not None)


def get_language_module(lang: str) -> LanguageModule:
    module = LANGUAGE_MODULES.get(lang)
    if module is None:
        raise ValueError(f"Язык не поддерживается: {lang}")
    return module


def get_source_module(lang: str) -> SourceFeatures:
    source = get_language_module(lang).source
    if source is None:
        raise ValueError(f"Язык не поддерживается: {lang}")
    return source


def segment_sentences(text: str, lang: str) -> list[SentenceSegment]:
    """Return original Unicode code point offsets from the selected segmenter."""
    return get_language_module(lang).segmenter(text)
