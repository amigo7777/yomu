from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..db import get_db
from ..deps import get_current_user
from ..models import User, VocabItem
from ..nlp.languages import SourceLanguage
from ..schemas import VocabIn, VocabOut

router = APIRouter(prefix="/vocab", tags=["vocab"])


def _out(v: VocabItem) -> VocabOut:
    return VocabOut(
        id=v.id, lang=v.lang, word=v.word, surface=v.surface, reading=v.reading, translation=v.translation,
        context=v.context, book_id=v.book_id, created_at=v.created_at,
    )


@router.get("", response_model=list[VocabOut])
def list_vocab(lang: str | None = None, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    q = select(VocabItem).where(VocabItem.user_id == user.id).order_by(VocabItem.id.desc())
    if lang:
        q = q.where(VocabItem.lang == lang)
    return [_out(v) for v in db.scalars(q)]


@router.get("/lemmas", response_model=list[str])
def lemmas(lang: SourceLanguage = Query(), db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    return list(db.scalars(select(VocabItem.word).where(VocabItem.user_id == user.id, VocabItem.lang == lang)))


@router.post("", response_model=VocabOut)
def add(body: VocabIn, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    v = db.scalar(select(VocabItem).where(
        VocabItem.user_id == user.id, VocabItem.lang == body.lang, VocabItem.word == body.word))
    if v:
        for k, val in body.model_dump().items():
            if val is not None:
                setattr(v, k, val)
    else:
        v = VocabItem(user_id=user.id, **body.model_dump())
        db.add(v)
    db.commit()
    return _out(v)


@router.delete("/{item_id}", status_code=204)
def remove(item_id: int, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    v = db.get(VocabItem, item_id)
    if not v or v.user_id != user.id:
        raise HTTPException(404, "Слово не найдено")
    db.delete(v)
    db.commit()
