"""Read-only database adapter for stage 5.4. Not used by the legacy card resolver."""
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import DictEntry
from ..nlp.dictionary_candidates import (
    DictionaryCandidate, LexicalRecord, build_candidates, lookup_forms,
)
from . import _is_function_pos, english_articles
from .models import Enrichment


class DictionaryCandidateGenerator:
    def __init__(self, db: Session):
        self.db = db

    def generate(self, lang: str, token: dict) -> list[DictionaryCandidate]:
        # Grammar and proper names have specialized handlers; do not mix them
        # with lexical glosses. Old word tokens without "t" remain supported.
        if token.get("t", "w") != "w" or token.get("n") or _is_function_pos(lang, str(token.get("p") or "")):
            return []
        if lang == "en" and english_articles.article(token.get("s"), token.get("l"), token.get("p")):
            return []
        heads = list(lookup_forms(token))
        if not heads:
            return []
        # The existing (lang, headword) index supports this exact lookup.
        # Unlike the card view, there is no six-row cut before reading comparison.
        rows = self.db.scalars(select(DictEntry).where(
            DictEntry.lang == lang, DictEntry.headword.in_(heads),
        ).order_by(DictEntry.id)).all()
        enrichments = self.db.scalars(select(Enrichment).where(
            Enrichment.kind == "word", Enrichment.lang == lang,
            Enrichment.key.in_(heads), Enrichment.status.in_(("auto", "reviewed")),
        ).order_by(Enrichment.id)).all()
        records = [
            LexicalRecord("dictionary", row.id, row.headword, row.reading,
                          row.glosses or {}, level=row.level)
            for row in rows
        ]
        records.extend(
            LexicalRecord("enrichment", row.id, row.key, row.reading,
                          {"ru": row.ru or []}, status=row.status, confidence=row.confidence)
            for row in enrichments
        )
        return build_candidates(lang, token, records)
