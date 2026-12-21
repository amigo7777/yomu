import threading

from ..config import settings
from ..nlp import get_source_module, textcheck
from .context_input import contextual_spans
from .languages import NLLB_SOURCE_CODES, NLLB_TARGET_CODES, default_target, validate_pair
from .result import TranslationResult, assemble, legacy_spans
from .word_batch import clean_batch, validate_words


class NllbTranslator:
    """Локальный машинный перевод (NLLB-200). Использует GPU, если доступен."""

    name = "nllb"

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._tok = None
        self._model = None
        self._device = "cpu"

    def _load(self) -> None:
        if self._model is not None:
            return
        try:
            import torch
            from transformers import AutoModelForSeq2SeqLM, AutoTokenizer
        except ImportError as e:
            raise RuntimeError(
                "Локальный перевод не установлен (образ собран с WITH_NLLB=0). "
                "Включите WITH_NLLB=1 или TRANSLATION_PROVIDER=claude."
            ) from e
        self._device = "cuda" if torch.cuda.is_available() else "cpu"
        self._tok = AutoTokenizer.from_pretrained(settings.nllb_model)
        model = AutoModelForSeq2SeqLM.from_pretrained(settings.nllb_model)
        if self._device == "cuda":
            model = model.half()
        self._model = model.to(self._device).eval()

    def _run(self, text: str, lang: str, beams: int, *, contextual: bool = False, target_lang: str = "ru") -> str:
        import torch

        self._tok.src_lang = NLLB_SOURCE_CODES[lang]
        inputs = self._tok(text, return_tensors="pt", truncation=not contextual,
                           max_length=400).to(self._device)
        if contextual and inputs["input_ids"].shape[1] > settings.translation_context_max_tokens:
            raise ValueError("Context input exceeds token budget")
        with torch.no_grad():
            out = self._model.generate(
                **inputs,
                forced_bos_token_id=self._tok.convert_tokens_to_ids(NLLB_TARGET_CODES[target_lang]),
                max_new_tokens=textcheck.token_budget(inputs["input_ids"].shape[1]),
                num_beams=beams,
            )
        return self._tok.batch_decode(out, skip_special_tokens=True)[0]

    def translate(self, text: str, lang: str, *, target_lang: str = "ru") -> str:
        return self.translate_detailed(text, lang, target_lang=target_lang).translation

    def translate_detailed(self, text: str, lang: str, *, target_lang: str = "ru") -> TranslationResult:
        validate_pair(lang, target_lang)
        with self._lock:
            self._load()
            if settings.translation_context_enabled and get_source_module(lang).contextual_translation:
                self._tok.src_lang = NLLB_SOURCE_CODES[lang]
                spans = contextual_spans(text, lang, lambda s: len(self._tok(
                    s, truncation=False, add_special_tokens=True
                ).input_ids))
                pairs = ((s, textcheck.collapse_repeats(
                    self._run(s.text, lang, 4, contextual=True, target_lang=target_lang))) for s in spans)
            else:
                pairs = ((s, textcheck.collapse_repeats(self._run(s.text, lang, 4, target_lang=target_lang)))
                         for s in legacy_spans(text, lang))
            return assemble(text, lang, target_lang, self.name, settings.nllb_model, pairs)

    def translate_word(self, word: str, lang: str, context: str | None = None,
                       *, target_lang: str | None = None) -> str:
        target = default_target(lang) if target_lang is None else target_lang
        validate_pair(lang, target)
        with self._lock:
            self._load()
            return self._run(word, lang, 4) if target == "ru" else self._run(word, lang, 4, target_lang=target)

    def translate_word_batch(self, words: list[str], lang: str, *, target_lang: str) -> tuple[str, list[str | None]]:
        validate_pair(lang, target_lang)
        validate_words(words)
        import torch
        with self._lock:
            self._load()
            self._tok.src_lang = NLLB_SOURCE_CODES[lang]
            inputs = self._tok(words, padding=True, truncation=False, return_tensors="pt").to(self._device)
            if inputs["input_ids"].shape[1] > 160:
                raise ValueError("Word batch exceeds token budget")
            with torch.no_grad():
                output = self._model.generate(
                    **inputs, forced_bos_token_id=self._tok.convert_tokens_to_ids(NLLB_TARGET_CODES[target_lang]),
                    max_new_tokens=32, num_beams=1)
            texts = self._tok.batch_decode(output, skip_special_tokens=True)
            return self.name, clean_batch(words, texts, target_lang)
