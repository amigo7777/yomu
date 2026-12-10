import threading

from ..config import settings
from ..nlp import textcheck
from ..nlp.common import split_sentences

_CODES = {"ja": "jpn_Jpan", "ko": "kor_Hang"}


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

    def _run(self, text: str, lang: str, beams: int) -> str:
        import torch

        self._tok.src_lang = _CODES[lang]
        inputs = self._tok(text, return_tensors="pt", truncation=True, max_length=400).to(self._device)
        with torch.no_grad():
            out = self._model.generate(
                **inputs,
                forced_bos_token_id=self._tok.convert_tokens_to_ids("rus_Cyrl"),
                max_new_tokens=textcheck.token_budget(inputs["input_ids"].shape[1]),
                num_beams=beams,
            )
        return self._tok.batch_decode(out, skip_special_tokens=True)[0]

    def translate(self, text: str, lang: str) -> str:
        with self._lock:
            self._load()
            sentences = split_sentences(text, lang) or [text]
            return " ".join(textcheck.collapse_repeats(self._run(s, lang, 4)) for s in sentences)

    def translate_word(self, word: str, lang: str, context: str | None = None) -> str:
        with self._lock:
            self._load()
            return self._run(word, lang, 4)
