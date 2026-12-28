import gc
import logging

from ..config import settings
from ..nlp import get_source_module, segment_sentences, textcheck
from ..nlp.context import ContextBudgetError
from .concurrency import InferenceGate
from .context_input import contextual_spans
from .languages import default_target, madlad_input, validate_pair
from .result import TranslationResult, WindowGeneration, assemble, legacy_spans
from .word_batch import clean_batch, validate_words

log = logging.getLogger(__name__)


class DegenerateOutput(RuntimeError):
    """Модель зациклилась, и повтор со штрафом за повторы не помог."""


class IncompleteWindowOutput(DegenerateOutput):
    """Joint generation reached its decoding cap or did not finish with EOS."""


class MadladTranslator:
    """Локальный перевод моделью MADLAD-400 (Apache 2.0). Язык результата задаётся целевым префиксом (<2ru> / <2en>).

    Память (3B параметров): bf16/fp16 ≈ 6 ГБ видеопамяти, 8bit ≈ 3–4 ГБ, 4bit ≈ 2–3 ГБ.
    """

    name = "madlad"
    # Never silently collapse corrupt output into an apparently valid translation.
    raise_on_degenerate = True

    def __init__(self, *, local_files_only: bool = False) -> None:
        self._local_files_only = local_files_only
        self._gate = InferenceGate(settings.madlad_max_waiters, settings.madlad_queue_timeout_seconds)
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
                "Локальный перевод не установлен: установите requirements-ml.txt."
            ) from e

        cuda = torch.cuda.is_available()
        device = "cuda" if cuda else "cpu"
        tokenizer = AutoTokenizer.from_pretrained(settings.madlad_model, local_files_only=self._local_files_only)
        quant = settings.madlad_quant.strip().lower()
        kwargs: dict = {}
        # T5-модели в fp16 могут давать переполнение, поэтому bf16 предпочтительнее, где он поддерживается
        bf16 = cuda and torch.cuda.is_bf16_supported()
        dtype = torch.bfloat16 if bf16 else (torch.float16 if cuda else torch.float32)
        if cuda and quant in ("8bit", "4bit"):
            from transformers import BitsAndBytesConfig

            kwargs["quantization_config"] = (
                BitsAndBytesConfig(load_in_8bit=True)
                if quant == "8bit"
                else BitsAndBytesConfig(load_in_4bit=True, bnb_4bit_compute_dtype=dtype)
            )
            kwargs["device_map"] = {"": 0}
        else:
            kwargs["torch_dtype"] = dtype
            if not bf16 and cuda:
                log.warning("bf16 недоступен: в fp16 MADLAD может выдавать мусор; при проблемах задайте MADLAD_QUANT=8bit")
        model = AutoModelForSeq2SeqLM.from_pretrained(settings.madlad_model, low_cpu_mem_usage=True, local_files_only=self._local_files_only, **kwargs)
        if "device_map" not in kwargs:
            model = model.to(device)
        self._model = model.eval()
        self._tok = tokenizer
        self._device = device
        log.info("MADLAD загружен: device=%s dtype=%s quant=%s", self._device, dtype, quant or "нет")

    def prepare(self) -> dict:
        """Load once, expose actual device/model metadata for offline evaluation."""
        with self._gate.slot():
            self._load()
            config = getattr(self._model, "config", None)
            quant = settings.madlad_quant.strip().lower()
            return {"device": self._device,
                    "dtype": str(getattr(self._model, "dtype", "unknown")),
                    "quantization": quant if self._device == "cuda" and quant in ("8bit", "4bit") else "none",
                    "model_revision": getattr(config, "_commit_hash", None)}

    def inference_stats(self) -> dict:
        return self._gate.snapshot()

    def release(self) -> None:
        """Release model references in the offline, process-local benchmark."""
        import torch
        with self._gate.slot():
            self._model = self._tok = None
            gc.collect()
            if torch.cuda.is_available():
                torch.cuda.empty_cache()

    def _run(self, text: str, beams: int, strict: bool = False, *, contextual: bool = False,
             target_lang: str = "ru", require_complete: bool = False) -> str:
        import torch

        ids = self._tok(madlad_input(text, target_lang), return_tensors="pt",
                        truncation=not contextual, max_length=400).input_ids
        if contextual and ids.shape[1] > settings.translation_context_max_tokens:
            raise ValueError("Context input exceeds token budget")
        ids = ids.to(self._model.device)
        kwargs = dict(max_new_tokens=textcheck.token_budget(ids.shape[1]), num_beams=beams)
        if strict:  # второй заход, если первый зациклился
            kwargs.update(no_repeat_ngram_size=3, repetition_penalty=1.2)
        with torch.no_grad():
            out = self._model.generate(input_ids=ids, **kwargs)
        if require_complete:
            # MADLAD/T5 generate includes the initial decoder-start token.
            # Even forced EOS at the cap is not evidence of completeness.
            sequence = out[0]
            tokens = sequence.tolist() if hasattr(sequence, "tolist") else list(sequence)
            eos = self._model.generation_config.eos_token_id
            eos_ids = eos if isinstance(eos, (tuple, list)) else [eos]
            if (len(tokens) <= 1 or len(tokens) - 1 >= kwargs["max_new_tokens"]
                    or tokens[-1] not in eos_ids):
                raise IncompleteWindowOutput("Joint generation did not finish before decoding cap")
        return self._tok.decode(out[0], skip_special_tokens=True)

    def _safe_run(self, text: str, strict: bool = False, *, contextual: bool = False,
                  target_lang: str = "ru", require_complete: bool = False) -> str:
        import torch

        completion = {"require_complete": True} if require_complete else {}
        try:
            return self._run(text, 4, strict, contextual=contextual, target_lang=target_lang, **completion)
        except torch.cuda.OutOfMemoryError:
            log.warning("Не хватило видеопамяти, повтор без beam search")
        # Leave the exception handler before reclaiming memory: its
        # traceback can retain generation tensors until the exception clears.
        gc.collect()
        torch.cuda.empty_cache()
        return self._run(text, 1, strict, contextual=contextual, target_lang=target_lang, **completion)

    def _sentence(self, text: str, *, contextual: bool = False, target_lang: str = "ru",
                  require_complete: bool = False) -> str:
        completion = {"require_complete": True} if require_complete else {}
        out = self._safe_run(text, contextual=contextual, target_lang=target_lang, **completion)
        if not textcheck.looks_degenerate(out, text):
            return out
        log.warning("MADLAD: подозрительный результат, повтор с ограничением повторов")
        out = self._safe_run(text, strict=True, contextual=contextual, target_lang=target_lang, **completion)
        if not textcheck.looks_degenerate(out, text):
            return out
        raise DegenerateOutput("MADLAD не смог сформировать корректный перевод после повторной попытки")

    def translate(self, text: str, lang: str, *, target_lang: str = "ru") -> str:
        return self.translate_detailed(text, lang, target_lang=target_lang).translation

    def translate_detailed(self, text: str, lang: str, *, target_lang: str = "ru") -> TranslationResult:
        validate_pair(lang, target_lang)
        with self._gate.slot():
            self._load()
            if settings.translation_context_enabled and get_source_module(lang).contextual_translation:
                spans = contextual_spans(text, lang, lambda s: len(self._tok(
                    madlad_input(s, target_lang), truncation=False, add_special_tokens=True
                ).input_ids))
                pairs = ((s, self._sentence(s.text, contextual=True, target_lang=target_lang)) for s in spans)
            else:
                pairs = ((s, self._sentence(s.text, target_lang=target_lang)) for s in legacy_spans(text, lang))
            return assemble(text, lang, target_lang, self.name, settings.madlad_model, pairs)

    def translate_paragraph_window(self, paragraphs: tuple[str, str], lang: str, *,
                                   target_lang: str) -> WindowGeneration:
        """Experimental joint generation; not called by Reader or regular translate."""
        validate_pair(lang, target_lang)
        if not settings.translation_context_enabled or not get_source_module(lang).contextual_translation:
            raise ValueError("Paragraph window requires the existing context-enabled source language")
        if len(paragraphs) != 2 or any(not p.strip() for p in paragraphs):
            raise ValueError("Expected two nonempty paragraphs")
        if sum(len(segment_sentences(p, lang)) for p in paragraphs) > settings.translation_context_max_sentences:
            raise ContextBudgetError("Window exceeds sentence budget")
        text = "\n\n".join(paragraphs)
        with self._gate.slot():
            self._load()
            count = len(self._tok(madlad_input(text, target_lang), truncation=False,
                                  add_special_tokens=True).input_ids)
            if count > settings.translation_context_max_tokens:
                raise ContextBudgetError("Window exceeds token budget")
            target = self._sentence(text, contextual=True, target_lang=target_lang, require_complete=True)
        return WindowGeneration(text, target, lang, target_lang, self.name, settings.madlad_model, count)

    def translate_word(self, word: str, lang: str, context: str | None = None,
                       *, target_lang: str | None = None) -> str:
        target = default_target(lang) if target_lang is None else target_lang
        validate_pair(lang, target)
        with self._gate.slot():
            self._load()
            return self._sentence(word) if target == "ru" else self._sentence(word, target_lang=target)

    def translate_word_batch(self, words: list[str], lang: str, *, target_lang: str) -> tuple[str, list[str | None]]:
        validate_pair(lang, target_lang)
        validate_words(words)
        with self._gate.slot(optional=True):
            import torch
            self._load()
            inputs = self._tok([madlad_input(w, target_lang) for w in words],
                               padding=True, truncation=False, return_tensors="pt").to(self._device)
            if inputs["input_ids"].shape[1] > 160:
                raise ValueError("Word batch exceeds token budget")
            with torch.no_grad():
                output = self._model.generate(**inputs, max_new_tokens=32, num_beams=1)
            texts = self._tok.batch_decode(output, skip_special_tokens=True)
            return self.name, clean_batch(words, texts, target_lang)
