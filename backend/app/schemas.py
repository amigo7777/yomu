from datetime import datetime
from typing import Literal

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
    reading: str | None = Field(default=None, max_length=200)
    translation: str | None = None
    context: str | None = None
    book_id: int | None = None
    target_lang: TargetLanguage | None = None
    translation_lang: TargetLanguage | None = None
    kind: Literal["word", "name", "legacy"] = "word"
    source: str | None = Field(default=None, max_length=100)
    trust: Literal["curated", "dictionary", "auto"] | None = None

    @model_validator(mode="after")
    def validate_value(self):
        if not self.word.strip() or not self.surface.strip():
            raise ValueError("Word and surface must not be blank")
        if self.target_lang is None:
            # Existing clients never declared the language of the actual value.
            if self.translation_lang is not None or self.kind != "word":
                raise ValueError("Explicit target_lang required")
            self.target_lang = default_target(self.lang)
            self.kind = "legacy"
            self.source = self.trust = None
        elif self.kind == "legacy":
            raise ValueError("Legacy values must not be newly declared")
        validate_pair(self.lang, self.target_lang)
        if self.kind == "name" and self.lang not in ("ja", "ko"):
            raise ValueError("Cyrillic name readings are supported for Japanese and Korean")
        if self.translation is not None and not self.translation.strip():
            self.translation = None
        if self.translation is None:
            if self.translation_lang is not None:
                raise ValueError("No value for translation_lang")
        elif self.kind != "legacy":
            expected = "ru" if self.kind == "name" else self.target_lang
            if self.translation_lang is None:
                self.translation_lang = expected
            if self.translation_lang != expected:
                raise ValueError("Value language does not match the declared kind and target")
        return self


class VocabTranslationOut(BaseModel):
    target_lang: TargetLanguage
    translation_lang: TargetLanguage | None
    kind: Literal["word", "name", "legacy"]
    translation: str | None
    source: str | None
    trust: Literal["curated", "dictionary", "auto"] | None
    surface: str
    reading: str | None
    context: str | None
    book_id: int | None
    created_at: datetime


class VocabOut(BaseModel):
    # Historical single-value projection remains available for older clients.
    # Current clients must read the explicit translations list.
    id: int
    lang: SourceLanguage
    word: str
    surface: str
    reading: str | None
    translation: str | None
    context: str | None
    book_id: int | None
    created_at: datetime
    translations: list[VocabTranslationOut]


class VocabKeyOut(BaseModel):
    word: str
    target_lang: TargetLanguage
