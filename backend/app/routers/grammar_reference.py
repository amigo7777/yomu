from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from ..db import get_db
from ..deps import get_current_user
from ..kb.grammar_reference import catalog
from ..models import User
from ..nlp.languages import SourceLanguage

router = APIRouter(prefix="/grammar", tags=["grammar"])


class Example(BaseModel):
    src: str
    ru: str = ""


class ConjugationForm(BaseModel):
    label: str
    plain: str
    polite: str


class GrammarEntry(BaseModel):
    reference_id: str
    title: str
    explanation: str
    examples: list[Example]
    kind: str
    level: str | None
    aliases: list[str]
    pattern_ids: list[str]
    source: str
    review_status: str
    forms: list[ConjugationForm] | None = None


class GrammarCatalog(BaseModel):
    lang: SourceLanguage
    explanation_lang: str = "ru"
    entries: list[GrammarEntry]


@router.get("", response_model=GrammarCatalog)
def get_catalog(lang: SourceLanguage, db: Session = Depends(get_db),
                user: User = Depends(get_current_user)):
    return GrammarCatalog(lang=lang, entries=catalog(db, lang))
