from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

from .providers.languages import SourceLanguage, TargetLanguage


class StudyCardOut(BaseModel):
    item_id: int
    lang: SourceLanguage
    target_lang: TargetLanguage
    word: str
    surface: str
    reading: str | None
    translation: str
    context: str | None
    book_id: int | None
    trust: Literal["curated", "dictionary", "auto"] | None
    due_at: datetime
    is_new: bool
    review_token: str


class StudyQueueOut(BaseModel):
    total: int
    due_count: int
    next_due_at: datetime | None
    card: StudyCardOut | None


class StudyReviewIn(BaseModel):
    item_id: int = Field(strict=True, gt=0)
    target_lang: TargetLanguage
    rating: Literal["again", "hard", "good", "easy"]
    review_token: str = Field(pattern=r"^[a-f0-9]{64}$")


class StudyReviewOut(BaseModel):
    due_at: datetime
