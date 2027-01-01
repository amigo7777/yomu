"""Authenticated, read-only book assessment and a small recommendation shortlist."""
from collections import defaultdict
import json

from fastapi import APIRouter, Depends, HTTPException, Response
from fsrs import State
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from ..db import get_db
from ..deps import get_current_user
from ..models import Book, DictEntry, Paragraph, User
from ..nlp.book_difficulty import MAX_PARAGRAPH_CHARS, SCALES, Sample, recommendation_key, sample_indices
from ..nlp.languages import SourceLanguage
from .books import _readable
from .study import S, V, eligible

router = APIRouter(prefix="/difficulty", tags=["difficulty"])
RECOMMENDATION_LIMIT = 8
MIN_RECOMMENDATION_TOKENS = 20
QUERY_BATCH = 500


def _sample(db: Session, book: Book) -> Sample:
    indices = sample_indices(book.paragraphs_count)
    sample = Sample(book.lang, len(indices))
    if indices:
        # Do not fetch oversized paragraphs or scan the whole book. The
        # extractor normally splits at ~700 characters; skip exceptional ones.
        rows = db.execute(select(Paragraph.text, Paragraph.tokens).where(
            Paragraph.book_id == book.id, Paragraph.idx.in_(indices),
            func.length(Paragraph.text) <= MAX_PARAGRAPH_CHARS
        ).order_by(Paragraph.idx, Paragraph.id).limit(len(indices)))
        for text, tokens in rows:
            sample.add(text, tokens)
    return sample


def _evidence(db: Session, user_id: int, lang: str, lemmas: set[str]):
    levels = defaultdict(list)
    saved, review = set(), set()
    keys = sorted(lemmas)
    for i in range(0, len(keys), QUERY_BATCH):
        batch = keys[i:i+QUERY_BATCH]
        if SCALES[lang]:
            for lemma, reading, level in db.execute(select(
                    DictEntry.headword, DictEntry.reading, DictEntry.level).where(
                    DictEntry.lang == lang, DictEntry.headword.in_(batch)).distinct()):
                levels[lemma].append((reading, level))
        saved.update(db.scalars(select(V.word).where(
            V.user_id == user_id, V.lang == lang, V.word.in_(batch))))
        cards = eligible(user_id).where(V.lang == lang, V.word.in_(batch)).with_only_columns(V.word, S.card_data)
        for word, data in db.execute(cards):
            if data is not None:
                try:
                    if State(json.loads(data)["state"]) == State.Review:
                        review.add(word)
                except (TypeError, ValueError, KeyError):
                    pass
    return levels, saved, review


def _reports(db: Session, user_id: int, lang: str, books: list[Book]) -> list[dict]:
    samples = [(book, _sample(db, book)) for book in books]
    levels, saved, review = _evidence(db, user_id, lang, set().union(*(s.lemmas for _, s in samples)))
    return [dict(id=book.id, title=book.title, lang=book.lang, total_paragraphs=book.paragraphs_count,
                 **sample.report(levels, saved, review)) for book, sample in samples]


@router.get("/books/{book_id}")
def assess(book_id: int, response: Response, db: Session = Depends(get_db),
           user: User = Depends(get_current_user)):
    response.headers["Cache-Control"] = "no-store"
    book = _readable(db, book_id, user)
    if book.status != "ready":
        raise HTTPException(409, "Книга ещё не готова")
    if book.lang not in SCALES:
        raise HTTPException(422, "Язык не поддерживается")
    return _reports(db, user.id, book.lang, [book])[0]


@router.get("/recommendations")
def recommendations(response: Response, lang: SourceLanguage, db: Session = Depends(get_db),
                    user: User = Depends(get_current_user)):
    response.headers["Cache-Control"] = "no-store"
    books = list(db.scalars(select(Book).where(
        Book.lang == lang, Book.status == "ready", Book.paragraphs_count > 0,
        or_(Book.owner_id == user.id, Book.visibility == "public")
    ).order_by(Book.id.desc()).limit(RECOMMENDATION_LIMIT)))
    reports = _reports(db, user.id, lang, books)
    ranked = sorted((r for r in reports if r["content_tokens"] >= MIN_RECOMMENDATION_TOKENS
                     and r["mean_sentence_words"] is not None), key=recommendation_key)
    return dict(lang=lang, considered=len(books), limit=RECOMMENDATION_LIMIT,
                insufficient=len(reports)-len(ranked), has_review_evidence=any(r["review_tokens"] for r in ranked),
                books=ranked)
