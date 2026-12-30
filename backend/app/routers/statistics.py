"""Current personal vocabulary and a rolling calendar of retained reviews."""
import json
from datetime import datetime, time, timedelta, timezone
from typing import Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from fastapi import APIRouter, Depends, HTTPException, Response
from fsrs import State
from pydantic import BaseModel, Field
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from ..db import get_db
from ..deps import get_current_user
from ..models import Book, ReadingPosition, StudyReview, User, now
from ..nlp.languages import SourceLanguage
from ..study import RATINGS, utc
from .books import _readable
from .study import DUE, S, V, eligible

router = APIRouter(prefix="/statistics", tags=["statistics"])


class Position(BaseModel):
    paragraph: int = Field(strict=True, ge=1)


@router.put("/books/{book_id}")
def mark(book_id: int, body: Position, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    book = _readable(db, book_id, user)
    if book.status != "ready" or body.paragraph > book.paragraphs_count:
        raise HTTPException(422, "Абзац недоступен")
    # Serialize simultaneous first saves in two tabs for this reader.
    db.scalar(select(User.id).where(User.id == user.id).with_for_update())
    pos = db.get(ReadingPosition, (user.id, book_id))
    if pos is None:
        pos = ReadingPosition(user_id=user.id, book_id=book_id)
        db.add(pos)
    pos.paragraph, pos.updated_at = body.paragraph, now()
    db.commit()
    return body


@router.get("")
def statistics(response: Response, lang: SourceLanguage | None = None,
               days: Literal["7", "30", "90"] = "30", tz: str = "UTC",
               db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    response.headers["Cache-Control"] = "no-store"
    try:
        zone = ZoneInfo(tz)
    except (ValueError, ZoneInfoNotFoundError):
        raise HTTPException(422, "Неизвестный часовой пояс")
    at = now()
    today = at.astimezone(zone).date()
    first = today - timedelta(days=int(days) - 1)
    start = datetime.combine(first, time.min, zone).astimezone(timezone.utc)
    calendar = {first + timedelta(days=i): dict(added=0, reviews=0, recalled=0)
                for i in range(int(days))}
    scope = [V.user_id == user.id]
    if lang:
        scope.append(V.lang == lang)
    saved = db.scalar(select(func.count(V.id)).where(*scope))
    for created in db.scalars(select(V.created_at).where(*scope, V.created_at.between(start, at))):
        calendar[utc(created).astimezone(zone).date()]["added"] += 1
    R = StudyReview
    history = select(R.reviewed_at, R.rating).join(V, V.id == R.item_id).where(
        *scope, R.reviewed_at.between(start, at))
    for stamp, rating in db.execute(history.execution_options(yield_per=500)):
        day = calendar[utc(stamp).astimezone(zone).date()]
        day["reviews"] += 1
        day["recalled"] += int(rating != RATINGS["again"].value)

    stages = dict(new=0, learning=0, review=0, relearning=0, unknown=0)
    due = 0
    studied = set()
    cards = eligible(user.id).where(*scope).with_only_columns(V.id, S.card_data, DUE)
    for item_id, data, deadline in db.execute(cards.execution_options(yield_per=500)):
        due += int(utc(deadline) <= at)
        stage = "new"
        if data is not None:
            try:
                stage = State(json.loads(data)["state"]).name.lower()
            except (TypeError, KeyError, ValueError):
                stage = "unknown"
        stages[stage] += 1
        if stage == "review":
            studied.add(item_id)

    P = ReadingPosition
    books = select(Book.id, Book.title, Book.paragraphs_count, P.paragraph).join(
        P, P.book_id == Book.id).where(P.user_id == user.id, Book.status == "ready",
        Book.paragraphs_count > 0, or_(Book.owner_id == user.id, Book.visibility.in_(("public", "unlisted"))))
    if lang:
        books = books.where(Book.lang == lang)
    return dict(saved=saved, studied=len(studied), stages=stages, due=due,
                days=[dict(date=date.isoformat(), **counts) for date, counts in calendar.items()],
                books=[dict(id=id_, title=title, total=total, paragraph=min(pos, total))
                       for id_, title, total, pos in db.execute(books.order_by(P.updated_at.desc()))])
