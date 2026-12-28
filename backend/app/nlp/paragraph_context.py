"""Conservative recovery of two paragraph boundaries after joint translation."""
from dataclasses import dataclass
import math

from .alignment.base import EmbeddingProvider
from .languages import get_language_module


@dataclass(frozen=True)
class ParagraphPartitionProfile:
    min_similarity: float = 0.65
    min_margin: float = 0.04
    max_target_sentences: int = 12
    max_text_chars: int = 2000

    def __post_init__(self):
        if not (math.isfinite(self.min_similarity) and 0 <= self.min_similarity <= 1
                and math.isfinite(self.min_margin) and 0 < self.min_margin <= 1):
            raise ValueError("Invalid partition thresholds")
        if (type(self.max_target_sentences) is not int or not 2 <= self.max_target_sentences <= 32
                or type(self.max_text_chars) is not int or not 1 <= self.max_text_chars <= 4000):
            raise ValueError("Invalid partition budget")


@dataclass(frozen=True)
class TargetParagraph:
    text: str
    start: int
    end: int
    similarity: float
    competing_similarity: float


@dataclass(frozen=True)
class ParagraphPartition:
    status: str
    reason: str
    parts: tuple[TargetParagraph, ...] = ()
    margin: float | None = None
    candidate_count: int = 0


def _vectors(provider, texts):
    data = list(provider.encode(texts))
    if len(data) != len(texts):
        raise ValueError("Embedding count mismatch")
    result, dimension = {}, None
    for text, values in zip(texts, data):
        vector = tuple(float(v) for v in values)
        norm = math.hypot(*vector)
        if not vector or not math.isfinite(norm) or norm == 0 or dimension not in (None, len(vector)):
            raise ValueError("Invalid embedding")
        dimension = len(vector)
        result[text] = tuple(v / norm for v in vector)
    return result


def partition_two(source: tuple[str, str], target: str, target_lang: str,
                  provider: EmbeddingProvider, profile: ParagraphPartitionProfile = ParagraphPartitionProfile()
                  ) -> ParagraphPartition:
    """Rank all sentence-boundary cuts; never invent split text or reorder it."""
    if len(source) != 2 or any(not s.strip() for s in source):
        raise ValueError("Expected two nonempty source paragraphs")
    if max(map(len, (*source, target))) > profile.max_text_chars:
        return ParagraphPartition("rejected", "character_budget")
    segments = get_language_module(target_lang).segmenter(target)
    if len(segments) < 2:
        return ParagraphPartition("rejected", "no_target_boundary")
    if len(segments) > profile.max_target_sentences:
        return ParagraphPartition("rejected", "sentence_budget")
    offset = 0
    for s in segments:
        if (not offset <= s.start < s.end <= len(target) or target[s.start:s.end] != s.text
                or target[offset:s.start].strip()):
            return ParagraphPartition("rejected", "uncovered_target")
        offset = s.end
    if target[offset:].strip():
        return ParagraphPartition("rejected", "uncovered_target")

    spans = [(segments[0].start, segments[i - 1].end, segments[i].start, segments[-1].end)
             for i in range(1, len(segments))]
    texts = list(dict.fromkeys([*source, *(target[a:b] for a, b, c, d in spans),
                                *(target[c:d] for a, b, c, d in spans)]))
    vectors = _vectors(provider, texts)

    def cosine(left, right):
        return max(-1., min(1., sum(a*b for a, b in zip(vectors[left], vectors[right]))))

    ranked = []
    for a, b, c, d in spans:
        left, right = target[a:b], target[c:d]
        parts = (TargetParagraph(left, a, b, cosine(source[0], left), cosine(source[1], left)),
                 TargetParagraph(right, c, d, cosine(source[1], right), cosine(source[0], right)))
        ranked.append((sum(x.similarity for x in parts) / 2, parts))
    ranked.sort(key=lambda item: -item[0])
    score, parts = ranked[0]
    margin = score - ranked[1][0] if len(ranked) > 1 else None
    reason = ("low_similarity" if any(p.similarity < profile.min_similarity for p in parts) else
              "ambiguous_assignment" if any(p.similarity-p.competing_similarity < profile.min_margin for p in parts)
              else "ambiguous_boundary" if margin is not None and margin < profile.min_margin else "supported")
    return ParagraphPartition("accepted" if reason == "supported" else "rejected",
                              reason, parts, margin, len(ranked))
