"""Read-only database adapter for stage 5.4 and batched paragraph glosses."""
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import DictEntry
from ..nlp.dictionary_candidates import (
    DictionaryCandidate, LexicalRecord, build_candidates, lookup_forms,
)
from . import _is_function_pos, english_articles
from .models import Enrichment
from .lexicon import native_records


def lexical_token(lang: str, token: dict) -> bool:
    return not (token.get("t", "w") != "w" or token.get("n")
                or _is_function_pos(lang, str(token.get("p") or ""))
                or (lang == "en" and english_articles.article(token.get("s"), token.get("l"), token.get("p"))))


class DictionaryCandidateGenerator:
    def __init__(self, db: Session):
        self.db = db

    def generate(self, lang: str, token: dict) -> list[DictionaryCandidate]:
        return self.generate_many(lang, [token])[0]

    def generate_many(self, lang: str, tokens: list[dict]) -> list[list[DictionaryCandidate]]:
        """Three indexed reads for a bounded page (legacy, enrichment, normalized)."""
        eligible = [lexical_token(lang, token) for token in tokens]
        heads = list(dict.fromkeys(head for token, ok in zip(tokens, eligible) if ok for head in lookup_forms(token)))
        if not heads:
            return [[] for _ in tokens]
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
        native_heads = list(dict.fromkeys(head for token, ok in zip(tokens, eligible)
                                         if ok for head in lookup_forms(token, lang)))
        records.extend(native_records(self.db, lang, native_heads))
        return [build_candidates(lang, token, records) if ok else [] for token, ok in zip(tokens, eligible)]
