import os
import re
import uuid
from dataclasses import asdict

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from .. import nlp, storage
from ..config import settings
from ..db import get_db
from ..deps import get_current_user
from ..models import Book, Paragraph, User
from ..schemas import BookOut, BookPatch

router = APIRouter(prefix="/books", tags=["books"])
ALLOWED = {".pdf", ".epub", ".txt"}


def _out(b: Book, user: User) -> BookOut:
    return BookOut(
        id=b.id, title=b.title, lang=b.lang, visibility=b.visibility, status=b.status, error=b.error,
        paragraphs_count=b.paragraphs_count, is_owner=b.owner_id == user.id, created_at=b.created_at,
    )


def _readable(db: Session, book_id: int, user: User) -> Book:
    b = db.get(Book, book_id)
    if not b or (b.owner_id != user.id and b.visibility == "private"):
        raise HTTPException(404, "Книга не найдена")
    return b


def _own(db: Session, book_id: int, user: User) -> Book:
    b = db.get(Book, book_id)
    if not b or b.owner_id != user.id:
        raise HTTPException(404, "Книга не найдена")
    return b


@router.post("", response_model=BookOut)
def upload(
    file: UploadFile = File(...),
    lang: str = Form(...),
    title: str = Form(""),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    if lang not in nlp.SUPPORTED:
        raise HTTPException(422, "Язык книги: " + " или ".join(nlp.SUPPORTED))
    name = file.filename or "book"
    ext = os.path.splitext(name)[1].lower()
    if ext not in ALLOWED:
        raise HTTPException(422, "Поддерживаются форматы: PDF, EPUB, TXT")
    data = file.file.read()
    if len(data) > settings.max_upload_mb * 1024 * 1024:
        raise HTTPException(413, f"Файл больше {settings.max_upload_mb} МБ")
    safe = re.sub(r"[^A-Za-z0-9._-]", "_", name)[-80:] or f"book{ext}"
    if not safe.lower().endswith(ext):
        safe += ext
    key = f"books/{uuid.uuid4().hex}/{safe}"
    storage.put_file(key, data)
    book = Book(owner_id=user.id, title=(title.strip() or os.path.splitext(name)[0])[:300], lang=lang, file_key=key)
    db.add(book)
    db.commit()
    from ..worker import process_book

    process_book.delay(book.id)
    return _out(book, user)


@router.get("", response_model=list[BookOut])
def my_books(db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    rows = db.scalars(select(Book).where(Book.owner_id == user.id).order_by(Book.id.desc()))
    return [_out(b, user) for b in rows]


@router.get("/public", response_model=list[BookOut])
def public_books(db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    rows = db.scalars(
        select(Book).where(Book.visibility == "public", Book.status == "ready").order_by(Book.id.desc()).limit(100)
    )
    return [_out(b, user) for b in rows]


@router.get("/{book_id}", response_model=BookOut)
def get_book(book_id: int, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    return _out(_readable(db, book_id, user), user)


@router.get("/{book_id}/paragraphs")
def paragraphs(
    book_id: int, offset: int = 0, limit: int = 30,
    db: Session = Depends(get_db), user: User = Depends(get_current_user),
):
    b = _readable(db, book_id, user)
    if b.status != "ready":
        raise HTTPException(409, "Книга ещё обрабатывается")
    limit = max(1, min(limit, 100))
    rows = db.scalars(
        select(Paragraph).where(Paragraph.book_id == b.id, Paragraph.idx >= offset, Paragraph.idx < offset + limit)
        .order_by(Paragraph.idx)
    )
    if b.lang == "en":
        from ..nlp.en import correct_legacy_token
        return [{"idx": p.idx, "text": p.text,
                 "tokens": [correct_legacy_token(t) for t in p.tokens],
                 "sentences": [asdict(s) for s in nlp.segment_sentences(p.text, b.lang)]} for p in rows]
    if b.lang == "ko":
        from ..nlp.grammar import correct_ko_token
        return [{"idx": p.idx, "text": p.text,
                 "tokens": [correct_ko_token(t) for t in p.tokens]} for p in rows]
    if b.lang == "ru":
        return [{"idx": p.idx, "text": p.text, "tokens": p.tokens,
                 "sentences": [asdict(s) for s in nlp.segment_sentences(p.text, b.lang)]} for p in rows]
    return [{"idx": p.idx, "text": p.text, "tokens": p.tokens} for p in rows]


@router.patch("/{book_id}", response_model=BookOut)
def patch_book(book_id: int, body: BookPatch, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    b = _own(db, book_id, user)
    if body.title is not None and body.title.strip():
        b.title = body.title.strip()
    if body.visibility is not None:
        b.visibility = body.visibility
    db.commit()
    return _out(b, user)


@router.delete("/{book_id}", status_code=204)
def delete_book(book_id: int, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    b = _own(db, book_id, user)
    db.execute(delete(Paragraph).where(Paragraph.book_id == b.id))
    storage.delete_file(b.file_key)
    db.delete(b)
    db.commit()
