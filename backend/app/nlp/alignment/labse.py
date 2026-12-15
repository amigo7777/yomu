"""Local LaBSE encoder; no model loading at import or construction time."""
from collections.abc import Sequence
import threading


class LabseEmbeddingProvider:
    """Use LaBSE's SentenceTransformer pooling, dense projection and normalization.

    Overlong spans are rejected rather than silently truncated.
    """
    def __init__(self, model_name: str = "sentence-transformers/LaBSE",
                 device: str = "cpu", batch_size: int = 8,
                 local_files_only: bool = False):
        if batch_size < 1:
            raise ValueError("batch_size must be positive")
        self.model_name = model_name
        self.device = device
        self.batch_size = batch_size
        self.local_files_only = local_files_only
        self._model = None
        self._lock = threading.Lock()

    def _load(self):
        if self._model is None:
            try:
                from sentence_transformers import SentenceTransformer
            except ImportError as exc:
                raise RuntimeError("Install requirements-nllb.txt for LaBSE") from exc
            self._model = SentenceTransformer(
                self.model_name, device=self.device,
                local_files_only=self.local_files_only, trust_remote_code=False)
        return self._model

    def encode(self, texts: Sequence[str]) -> list[list[float]]:
        if not texts:
            return []
        with self._lock:
            model = self._load()
            # SentenceTransformer normally truncates silently. Reject instead
            # until a validated long-span pooling policy is available.
            tokenizer = model.tokenizer
            limit = model.max_seq_length
            for text in texts:
                ids = tokenizer(text, truncation=False, add_special_tokens=True)["input_ids"]
                if len(ids) > limit:
                    raise ValueError(f"LaBSE span exceeds {limit} tokens")
            vectors = model.encode(list(texts), batch_size=self.batch_size,
                                   normalize_embeddings=True,
                                   convert_to_numpy=True, show_progress_bar=False)
            return vectors.tolist()
