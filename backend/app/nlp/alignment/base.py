from collections.abc import Sequence
from typing import Protocol


class EmbeddingProvider(Protocol):
    def encode(self, texts: Sequence[str]) -> Sequence[Sequence[float]]: ...
