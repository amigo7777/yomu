from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..db import get_db
from ..deps import get_current_user
from ..models import Book, User, VocabItem, VocabTranslation
from ..providers.languages import SourceLanguage, TargetLanguage, default_target, validate_pair
from ..schemas import VocabIn, VocabKeyOut, VocabOut, VocabTranslationOut
from ..vocab_store import locked_word

router = APIRouter(prefix="/vocab", tags=["vocab"])


def _translations(db: Session, item_id: int) -> list[VocabTranslation]:
    return list(db.scalars(select(VocabTranslation).where(VocabTranslation.item_id == item_id)
                           .order_by(VocabTranslation.target_lang)))


def _utc(value: datetime) -> datetime:
    # SQLite tests store naive UTC; Postgres returns aware timestamps.
    return value.astimezone(timezone.utc) if value.tzinfo is not None else value.replace(tzinfo=timezone.utc)


def _out(v: VocabItem, values: list[VocabTranslation]) -> VocabOut:
    return VocabOut(
        id=v.id, lang=v.lang, word=v.word, surface=v.surface, reading=v.reading, translation=v.translation,
        context=v.context, book_id=v.book_id, created_at=_utc(v.created_at),
        translations=[VocabTranslationOut.model_validate(value, from_attributes=True).model_copy(
            update={"created_at": _utc(value.created_at)}) for value in values],
    )


def _validate_pair(lang: SourceLanguage, target: TargetLanguage):
    try:
        validate_pair(lang, target)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc


@router.get("", response_model=list[VocabOut])
def list_vocab(lang: SourceLanguage | None = None, target_lang: TargetLanguage | None = None,
               db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    if lang and target_lang:
        _validate_pair(lang, target_lang)
    q = (select(VocabItem, VocabTranslation).join(VocabTranslation, VocabTranslation.item_id == VocabItem.id)
         .where(VocabItem.user_id == user.id).order_by(VocabItem.id.desc(), VocabTranslation.target_lang))
    if lang:
        q = q.where(VocabItem.lang == lang)
    if target_lang:
        q = q.where(VocabTranslation.target_lang == target_lang)
    groups = {}
    for parent, value in db.execute(q):
        group = groups.setdefault(parent.id, (parent, []))
        group[1].append(value)
    return [_out(parent, values) for parent, values in groups.values()]


@router.get("/keys", response_model=list[VocabKeyOut])
def keys(lang: SourceLanguage = Query(), db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    """Lightweight reader state, without sending translations or contexts."""
    q = (select(VocabItem.word, VocabTranslation.target_lang)
         .join(VocabTranslation, VocabTranslation.item_id == VocabItem.id)
         .where(VocabItem.user_id == user.id, VocabItem.lang == lang)
         .order_by(VocabItem.word, VocabTranslation.target_lang))
    return [VocabKeyOut(word=word, target_lang=target) for word, target in db.execute(q)]


@router.get("/lemmas", response_model=list[str])
def lemmas(lang: SourceLanguage = Query(), target_lang: TargetLanguage | None = None,
           db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    target = target_lang or default_target(lang)
    _validate_pair(lang, target)
    q = (select(VocabItem.word).join(VocabTranslation, VocabTranslation.item_id == VocabItem.id)
         .where(VocabItem.user_id == user.id, VocabItem.lang == lang, VocabTranslation.target_lang == target))
    return list(db.scalars(q))


@router.post("", response_model=VocabOut)
def add(body: VocabIn, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    if body.book_id is not None:
        book = db.get(Book, body.book_id)
        if book is None or (book.owner_id != user.id and book.visibility == "private"):
            raise HTTPException(404, "Книга не найдена")
        if book.lang != body.lang:
            raise HTTPException(422, "Язык книги не совпадает с языком слова")
    target = body.target_lang
    parent = locked_word(db, user.id, body.lang, body.word, surface=body.surface, reading=body.reading,
                         context=body.context, book_id=body.book_id, translation=None)
    value = db.get(VocabTranslation, (parent.id, target))
    fields = dict(translation=body.translation, translation_lang=body.translation_lang, kind=body.kind,
                  source=body.source, trust=body.trust, surface=body.surface, reading=body.reading,
                  context=body.context, book_id=body.book_id)
    if value is None:
        value = VocabTranslation(item_id=parent.id, target_lang=target, **fields)
        db.add(value)
    elif not ((body.translation is None and value.translation is not None)
              or (body.kind == "legacy" and value.kind != "legacy")):
        # Never erase a usable value with a failed lookup, or downgrade
        # explicit metadata from an old client that cannot declare languages.
        for key, field in fields.items():
            setattr(value, key, field)
    if target == default_target(parent.lang):
        # Keep the old API/storage projection bounded to the historical target.
        parent.translation = value.translation
        parent.surface, parent.reading = value.surface, value.reading
        parent.context, parent.book_id = value.context, value.book_id
    db.commit()
    return _out(parent, _translations(db, parent.id))


def _locked_owned(db: Session, item_id: int, user: User) -> VocabItem:
    v = db.scalar(select(VocabItem).where(VocabItem.id == item_id, VocabItem.user_id == user.id).with_for_update())
    if not v:
        raise HTTPException(404, "Слово не найдено")
    return v


@router.delete("/{item_id}/translations/{target_lang}", status_code=204)
def remove_translation(item_id: int, target_lang: TargetLanguage,
                       db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    v = _locked_owned(db, item_id, user)
    values = _translations(db, v.id)
    value = next((value for value in values if value.target_lang == target_lang), None)
    if value is None:
        raise HTTPException(404, "Значение не найдено")
    if len(values) == 1:
        db.delete(v)  # children cascade; no empty parent to migrate next startup
    else:
        db.delete(value)
        if target_lang == default_target(v.lang):
            v.translation = None
    db.commit()


@router.delete("/{item_id}", status_code=204)
def remove(item_id: int, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    v = _locked_owned(db, item_id, user)
    db.delete(v)
    db.commit()
