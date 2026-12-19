"""Translation capabilities, separate from the languages that Reader can analyze."""
from typing import Literal

from ..nlp.languages import SUPPORTED, SourceLanguage

TargetLanguage = Literal["ru", "en"]

# Only expose pairs with the existing source analyzers. Model support alone
# does not imply that a language is supported for reading books.
NLLB_SOURCE_CODES = {"ja": "jpn_Jpan", "ko": "kor_Hang"}
NLLB_TARGET_CODES = {"ru": "rus_Cyrl", "en": "eng_Latn"}
MADLAD_TARGET_CODES = {"ru": "ru", "en": "en"}
LOCAL_PROVIDERS = frozenset({"madlad", "nllb"})


def validate_pair(source_lang: str, target_lang: str) -> None:
    if (source_lang not in SUPPORTED or source_lang not in NLLB_SOURCE_CODES
            or target_lang not in NLLB_TARGET_CODES):
        raise ValueError(f"Unsupported translation pair: {source_lang} -> {target_lang}")


def madlad_input(text: str, target_lang: str) -> str:
    """Use exactly the same prefix for input budgeting and generation."""
    if target_lang not in MADLAD_TARGET_CODES:
        raise ValueError(f"Unsupported MADLAD target language: {target_lang}")
    return f"<2{MADLAD_TARGET_CODES[target_lang]}> {text}"


def supports_english(primary: str, fallback: str = "") -> bool:
    # Never silently translate to Russian or send text to a remote provider.
    return primary in LOCAL_PROVIDERS and (not fallback or fallback in LOCAL_PROVIDERS)
