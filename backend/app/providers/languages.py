"""Translation capabilities, separate from the languages that Reader can analyze."""
from typing import Literal

from ..nlp.languages import SUPPORTED, SourceLanguage

TargetLanguage = Literal["ru", "en", "ja", "ko"]

# Only expose pairs with the existing source analyzers. Model support alone
# does not imply that a language is supported for reading books.
MADLAD_TARGET_CODES = {"ru": "ru", "en": "en", "ja": "ja", "ko": "ko"}
SUPPORTED_TRANSLATION_PAIRS = frozenset({
    ("ja", "ru"), ("ja", "en"), ("ko", "ru"), ("ko", "en"),
    ("en", "ru"), ("en", "ja"),
    ("ru", "en"), ("ru", "ja"), ("ru", "ko"),
})
LOCAL_PROVIDERS = frozenset({"madlad"})


def validate_pair(source_lang: str, target_lang: str) -> None:
    if ((source_lang, target_lang) not in SUPPORTED_TRANSLATION_PAIRS
            or source_lang not in SUPPORTED or target_lang not in MADLAD_TARGET_CODES):
        raise ValueError(f"Unsupported translation pair: {source_lang} -> {target_lang}")


def default_target(source: str) -> TargetLanguage:
    return "en" if source == "ru" else "ru"


def madlad_input(text: str, target_lang: str) -> str:
    """Use exactly the same prefix for input budgeting and generation."""
    if target_lang not in MADLAD_TARGET_CODES:
        raise ValueError(f"Unsupported MADLAD target language: {target_lang}")
    return f"<2{MADLAD_TARGET_CODES[target_lang]}> {text}"


def requires_local(source: str, target: str) -> bool:
    validate_pair(source, target)
    return True  # all translation directions now require approved local providers


def supports_local(primary: str, fallback: str = "") -> bool:
    # Never silently translate to Russian or use an unregistered/remote provider.
    return primary in LOCAL_PROVIDERS and (not fallback or fallback in LOCAL_PROVIDERS)


# Compatibility for callers of the stage 6.1 helper.
supports_english = supports_local
