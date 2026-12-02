import gc
import logging
import threading

from ..config import settings
from ..nlp.common import split_sentences

log = logging.getLogger(__name__)


class MadladTranslator:
    """Локальный перевод моделью MADLAD-400 (Apache 2.0). Язык результата задаётся префиксом <2ru>.

    Память (3B параметров): bf16/fp16 ≈ 6 ГБ видеопамяти, 8bit ≈ 3–4 ГБ, 4bit ≈ 2–3 ГБ.
    """

    name = "madlad"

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

        cuda = torch.cuda.is_available()
        self._device = "cuda" if cuda else "cpu"
        self._tok = AutoTokenizer.from_pretrained(settings.madlad_model)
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
        model = AutoModelForSeq2SeqLM.from_pretrained(settings.madlad_model, low_cpu_mem_usage=True, **kwargs)
        if "device_map" not in kwargs:
            model = model.to(self._device)
        self._model = model.eval()
        log.info("MADLAD загружен: device=%s dtype=%s quant=%s", self._device, dtype, quant or "нет")

    def _run(self, text: str, beams: int) -> str:
        import torch

        ids = self._tok(f"<2ru> {text}", return_tensors="pt", truncation=True, max_length=400).input_ids
        ids = ids.to(self._model.device)
        with torch.no_grad():
            out = self._model.generate(input_ids=ids, max_new_tokens=400, num_beams=beams)
        return self._tok.decode(out[0], skip_special_tokens=True)

    def _safe_run(self, text: str) -> str:
        import torch

        try:
            return self._run(text, 4)
        except torch.cuda.OutOfMemoryError:
            log.warning("Не хватило видеопамяти, повтор без beam search")
            gc.collect()
            torch.cuda.empty_cache()
            return self._run(text, 1)

    def translate(self, text: str, lang: str) -> str:
        with self._lock:
            self._load()
            sentences = split_sentences(text, lang) or [text]
            return " ".join(self._safe_run(s) for s in sentences)

    def translate_word(self, word: str, lang: str, context: str | None = None) -> str:
        with self._lock:
            self._load()
            return self._safe_run(word)
