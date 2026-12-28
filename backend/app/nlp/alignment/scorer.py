"""Batch-encoded contiguous spans and provisional alignment costs."""
from dataclasses import dataclass
import math
import re
from .base import EmbeddingProvider


@dataclass(frozen=True, slots=True)
class AlignmentProfile:
    length_ratio: float = 1.0
    semantic_weight: float = .70
    length_weight: float = .15
    structure_weight: float = .10
    group_weight: float = .05
    gap_cost: float = .65

    def __post_init__(self):
        values = (self.length_ratio, self.semantic_weight, self.length_weight,
                  self.structure_weight, self.group_weight, self.gap_cost)
        if any(not math.isfinite(x) or x < 0 for x in values) or self.length_ratio == 0:
            raise ValueError("Invalid alignment profile")
        if not math.isclose(sum(values[1:5]), 1.0):
            raise ValueError("Weights must sum to one")


class AlignmentScorer:
    def __init__(self, provider: EmbeddingProvider, source: list[str],
                 target: list[str], k: int, profile: AlignmentProfile):
        self.profile = profile
        self.spans = {}
        for side, seq in enumerate((source, target)):
            for i in range(len(seq)):
                for a in range(1, min(k, len(seq)-i)+1):
                    self.spans[side, i, a] = " ".join(seq[i:i+a])
        texts = list(dict.fromkeys(self.spans.values())) if source and target else []
        vectors = list(provider.encode(texts)) if texts else []
        if len(vectors) != len(texts):
            raise ValueError("Embedding count mismatch")
        self.vectors = {}
        dimension = None
        for text, vector in zip(texts, vectors):
            v = tuple(float(x) for x in vector)
            norm = math.hypot(*v)
            if not v or not math.isfinite(norm) or norm == 0 or (dimension is not None and len(v) != dimension):
                raise ValueError("Invalid embedding")
            dimension = len(v)
            self.vectors[text] = tuple(x/norm for x in v)

    def cosine(self, i: int, j: int, a: int, b: int) -> float:
        """Raw semantic similarity of two nonempty spans (not alignment cost)."""
        s, t = self.spans[0, i, a], self.spans[1, j, b]
        return max(-1., min(1., sum(x*y for x,y in zip(self.vectors[s], self.vectors[t]))))

    def cost(self, i: int, j: int, a: int, b: int) -> float:
        p = self.profile
        if not a or not b:
            return p.gap_cost * (a+b)
        s, t = self.spans[0, i, a], self.spans[1, j, b]
        cosine = self.cosine(i, j, a, b)
        semantic = (1-cosine)/2
        ls, lt = len(re.sub(r"\s", "", s)), len(re.sub(r"\s", "", t))
        length = min(1., abs(math.log((lt+1e-6)/(p.length_ratio*ls+1e-6))))
        structure = float(bool(re.search(r"[?？]", s)) != bool(re.search(r"[?？]", t)))
        # Scale by consumed units; charge an additional merge penalty.
        return (a+b)/2*(p.semantic_weight*semantic + p.length_weight*length +
                        p.structure_weight*structure) + p.group_weight*(a+b-2)
