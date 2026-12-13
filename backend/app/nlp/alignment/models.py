from dataclasses import dataclass
from ..common import SentenceSegment


@dataclass(frozen=True, slots=True)
class AlignmentUnit:
    group_index: int
    source_indices: tuple[int, ...]
    target_indices: tuple[int, ...]
    source_start: int | None
    source_end: int | None
    target_start: int | None
    target_end: int | None
    alignment_type: str
    cost: float
    status: str


@dataclass(frozen=True, slots=True)
class AlignmentResult:
    source_lang: str
    target_lang: str
    source_segments: tuple[SentenceSegment, ...]
    target_segments: tuple[SentenceSegment, ...]
    units: tuple[AlignmentUnit, ...]
    total_cost: float
