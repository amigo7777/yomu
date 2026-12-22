"""Public contract for a single occurrence-level contextual lookup."""
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from .providers.languages import SourceLanguage as SourceLang, default_target, validate_pair
from .nlp.wsd.context import WordContext
from .nlp.expressions import ExpressionMatch
from .nlp.wsd.resolver import CandidateAssessment
from .nlp.wsd.semantic import RankedCandidate, SemanticRankingProfile
from .nlp.wsd.word_alignment import RankedSpan, TargetSpan, WordAlignmentProfile

TargetLang = Literal["ru", "en"]  # supported target span matchers; Japanese/Korean remain disabled
Offset = Annotated[int, Field(strict=True, ge=0, le=4000)]
SourceKind = Literal["word", "phrase"]
LookupMode = Literal["lexical", "semantic", "alignment"]


class SentenceSegmentIn(BaseModel):
    # Match the fields returned by /translate; ignore unrelated metadata.
    index: Offset
    start: Offset
    end: Offset
    text: str = Field(min_length=1, max_length=4000)


class AlignmentUnitIn(BaseModel):
    source_indices: list[Offset] = Field(max_length=16)
    target_indices: list[Offset] = Field(max_length=16)
    source_start: Offset | None
    source_end: Offset | None
    target_start: Offset | None
    target_end: Offset | None
    alignment_type: str = Field(max_length=16)
    status: Literal["matched", "possible_addition", "possible_omission"]


class SentenceAlignmentIn(BaseModel):
    source_lang: SourceLang
    target_lang: TargetLang
    offset_encoding: str = Field(max_length=32)
    source_segments: list[SentenceSegmentIn] = Field(max_length=256)
    target_segments: list[SentenceSegmentIn] = Field(max_length=256)
    units: list[AlignmentUnitIn] = Field(max_length=256)


class ContextLookupIn(BaseModel):
    lang: SourceLang
    text: str = Field(min_length=1, max_length=1000, description="Exact original text, no normalization or trimming")
    source_start: Offset
    source_end: Offset
    source_kind: SourceKind = "word"
    offset_encoding: Literal["unicode_codepoint"] = "unicode_codepoint"
    target_lang: TargetLang = "ru"
    translation: str | None = Field(default=None, min_length=1, max_length=4000)
    alignment: SentenceAlignmentIn | None = None
    mode: LookupMode = "lexical"

    @model_validator(mode="after")
    def validate_selection(self):
        if "target_lang" not in self.model_fields_set:
            self.target_lang = default_target(self.lang)
        validate_pair(self.lang, self.target_lang)
        if not self.text.strip():
            raise ValueError("Source text must not be blank")
        if not 0 <= self.source_start < self.source_end <= len(self.text):
            raise ValueError("Invalid source offsets")
        if self.source_end - self.source_start > 200:
            raise ValueError("Selected source range exceeds 200 characters")
        if self.translation is not None and not self.translation.strip():
            raise ValueError("Translation must not be blank")
        if self.alignment is not None and self.translation is None:
            raise ValueError("Sentence alignment requires the exact translation")
        if self.source_kind == "phrase" and self.mode != "alignment":
            raise ValueError("Phrase selection requires alignment mode")
        return self


class LexicalEvidenceOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    status: str
    reason: str
    assessments: tuple[CandidateAssessment, ...]
    suggested_index: int | None


class SemanticEvidenceOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    status: str
    reason: str
    context_mode: str
    profile: SemanticRankingProfile
    ranked: tuple[RankedCandidate, ...]
    top_index: int | None
    margin: float | None
    suggested_index: int | None
    embedding_text_count: int


class WordAlignmentOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    status: str
    reason: str
    profile: WordAlignmentProfile
    ranked_spans: tuple[RankedSpan, ...]
    span_count: int
    margin: float | None
    suggested_span: TargetSpan | None
    suggested_candidate_index: int | None
    candidate_reason: str | None
    candidate_margin: float | None
    embedding_text_count: int


class ContextLookupOut(BaseModel):
    offset_encoding: Literal["unicode_codepoint"] = "unicode_codepoint"
    source_kind: SourceKind
    mode: LookupMode
    status: str
    reason: str
    context: WordContext
    lexical: LexicalEvidenceOut
    semantic: SemanticEvidenceOut | None = None
    word_alignment: WordAlignmentOut | None = None
    embedding_model: str | None = None
    expressions: list[ExpressionMatch] = Field(default_factory=list)
