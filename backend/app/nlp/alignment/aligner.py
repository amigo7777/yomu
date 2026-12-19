from ..common import SentenceSegment
from ..languages import SentenceSegmenter, get_language_module
from ...providers.result import TranslationResult
from .base import EmbeddingProvider
from .dynamic import DynamicProgrammingAligner
from .models import AlignmentResult, AlignmentUnit
from .scorer import AlignmentProfile, AlignmentScorer

Segmenter = SentenceSegmenter


class TranslationAligner:
    def __init__(self, embedding_provider: EmbeddingProvider, max_group_size: int = 4,
                 profile: AlignmentProfile | None = None,
                 segmenters: dict[str, Segmenter] | None = None):
        self.provider = embedding_provider
        self.dynamic = DynamicProgrammingAligner(max_group_size)
        self.profile = profile or AlignmentProfile()
        # Keep the existing default alignment capability separate from
        # segmenter availability (Korean sentence alignment is not enabled).
        self.segmenters = {lang: get_language_module(lang).segmenter
                           for lang in ("ja", "ru", "en")}
        self.segmenters.update(segmenters or {})

    def align(self, result: TranslationResult) -> AlignmentResult:
        source, target, units = [], [], []
        source_segmenter = self.segmenters.get(result.source_lang)
        target_segmenter = self.segmenters.get(result.target_lang)
        if source_segmenter is None or target_segmenter is None:
            raise ValueError("Unsupported alignment language")
        last_s = last_t = 0
        for g in result.groups:
            if not (last_s <= g.source_start <= g.source_end <= len(result.source_text)
                    and last_t <= g.target_start <= g.target_end <= len(result.translation)):
                raise ValueError("Invalid or overlapping group offsets")
            if (result.source_text[g.source_start:g.source_end] != g.source_text or
                    result.translation[g.target_start:g.target_end] != g.target_text):
                raise ValueError("Group text mismatch")
            if (result.source_text[last_s:g.source_start].strip() or
                    result.translation[last_t:g.target_start].strip()):
                raise ValueError("Uncovered text between groups")
            last_s, last_t = g.source_end, g.target_end
            ss = source_segmenter(g.source_text)
            ts = target_segmenter(g.target_text)
            def append_segments(dest, local, offset):
                for s in local:
                    dest.append(SentenceSegment(len(dest), s.text, offset+s.start, offset+s.end))
            si, ti = len(source), len(target)
            append_segments(source, ss, g.source_start)
            append_segments(target, ts, g.target_start)
            scorer = AlignmentScorer(self.provider, [s.text for s in ss],
                                     [s.text for s in ts], self.dynamic.k, self.profile)
            for step in self.dynamic.align(len(ss), len(ts), scorer.cost):
                i, j, a, b = step.i, step.j, step.a, step.b
                s = source[si+i:si+i+a]
                t = target[ti+j:ti+j+b]
                units.append(AlignmentUnit(g.index, tuple(x.index for x in s),
                    tuple(x.index for x in t), s[0].start if s else None,
                    s[-1].end if s else None, t[0].start if t else None,
                    t[-1].end if t else None, f"{a}:{b}", step.cost,
                    "possible_omission" if not b else "possible_addition" if not a else "matched"))
        if result.source_text[last_s:].strip() or result.translation[last_t:].strip():
            raise ValueError("Uncovered trailing text")
        return AlignmentResult(result.source_lang, result.target_lang, tuple(source),
                               tuple(target), tuple(units), sum(u.cost for u in units))
