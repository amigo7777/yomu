"""Versioned cache identity for the current translation pipeline."""
import json
from ..config import settings


def translation_cache_key(text: str, source_lang: str, explain: bool,
                          target_lang: str = "ru") -> str:
    return json.dumps([
        "translation-v2", source_lang, target_lang, explain,
        settings.translation_provider, settings.translation_fallback,
        settings.madlad_model, settings.madlad_quant, settings.nllb_model,
        settings.translation_context_enabled,
        settings.translation_context_max_sentences,
        settings.translation_context_max_tokens,
        settings.anthropic_model, text,
    ], ensure_ascii=False, separators=(",", ":"))
