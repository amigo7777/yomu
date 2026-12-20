from datetime import datetime

from pydantic import BaseModel, Field, model_validator

from .providers.languages import SourceLanguage, TargetLanguage, default_target, validate_pair


class Credentials(BaseModel):
    email: str = Field(min_length=3, max_length=255)
    password: str = Field(min_length=8, max_length=128)


class TokenOut(BaseModel):
    token: str


class UserOut(BaseModel):
    id: int
    email: str


class BookOut(BaseModel):
    id: int
    title: str
    lang: str
    visibility: str
    status: str
    error: str | None
    paragraphs_count: int
    is_owner: bool
    created_at: datetime


class BookPatch(BaseModel):
    title: str | None = Field(default=None, max_length=300)
    visibility: str | None = Field(default=None, pattern="^(private|unlisted|public)$")


class TranslateIn(BaseModel):
    lang: SourceLanguage
    text: str = Field(min_length=1, max_length=3000)
    explain: bool = True
    target_lang: TargetLanguage = Field(default="ru", description="Default: en for Russian source, ru for other sources")

    @model_validator(mode="after")
    def supported_pair(self):
        if "target_lang" not in self.model_fields_set:
            self.target_lang = default_target(self.lang)
        validate_pair(self.lang, self.target_lang)
        return self


class VocabIn(BaseModel):
    lang: SourceLanguage
    word: str = Field(min_length=1, max_length=200)
    surface: str = Field(min_length=1, max_length=200)
    reading: str | None = None
    translation: str | None = None
    context: str | None = None
    book_id: int | None = None


class VocabOut(VocabIn):
    id: int
    created_at: datetime
