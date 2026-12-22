"""Authenticated, model-free expression lookup for reader and future subtitles."""
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field, model_validator

from .. import nlp
from ..deps import get_current_user
from ..models import User
from ..nlp.expressions import ExpressionMatch, recognize
from ..nlp.wsd.context import word_occurrences
from ..providers.languages import SourceLanguage, TargetLanguage, validate_pair

router = APIRouter(tags=["dictionary"])
Offset = Annotated[int, Field(strict=True, ge=0, le=3000)]


class ExpressionLookupIn(BaseModel):
    lang: SourceLanguage
    target_lang: TargetLanguage
    text: str = Field(min_length=1, max_length=3000)
    source_start: Offset | None = None
    source_end: Offset | None = None
    offset_encoding: Literal["unicode_codepoint"] = "unicode_codepoint"

    @model_validator(mode="after")
    def check_selection(self):
        validate_pair(self.lang, self.target_lang)
        if not self.text.strip():
            raise ValueError("Text must not be blank")
        if self.source_start is not None or self.source_end is not None:
            if (self.source_start is None or self.source_end is None
                    or not 0 <= self.source_start < self.source_end <= len(self.text)):
                raise ValueError("Invalid source offsets")
        return self


class ExpressionLookupOut(BaseModel):
    source_lang: SourceLanguage
    target_lang: TargetLanguage
    offset_encoding: Literal["unicode_codepoint"] = "unicode_codepoint"
    source_start: int | None
    source_end: int | None
    expressions: list[ExpressionMatch]


@router.post("/lookup/expressions", response_model=ExpressionLookupOut)
def lookup_expressions(body: ExpressionLookupIn, user: User = Depends(get_current_user)):
    tokens = nlp.analyze(body.lang, body.text)
    selection = None
    try:
        if body.source_start is not None:
            selection = (body.source_start, body.source_end)
            words = word_occurrences(body.text, tokens)
            if (not any(w.start == selection[0] for w in words)
                    or not any(w.end == selection[1] for w in words)):
                raise ValueError("Selection does not match server word boundaries")
        matches = recognize(body.lang, body.text, tokens, body.target_lang, selection)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    return ExpressionLookupOut(source_lang=body.lang, target_lang=body.target_lang,
                               source_start=body.source_start, source_end=body.source_end,
                               expressions=matches)
