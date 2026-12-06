from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from ..db import get_db
from ..deps import get_current_user
from ..models import User
from ..schemas import BookOut
from .books import _out, _own

router = APIRouter(prefix="/books", tags=["books"])


@router.post("/{book_id}/reprocess", response_model=BookOut)
def reprocess(book_id: int, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    """Повторно разбирает книгу (нужно после обновления разбора текста: имена, формы слов и т. д.)."""
    b = _own(db, book_id, user)
    if b.status in ("pending", "processing"):
        raise HTTPException(409, "Книга уже обрабатывается")
    b.status, b.error = "pending", None
    db.commit()
    from ..worker import process_book

    process_book.delay(b.id)
    return _out(b, user)
