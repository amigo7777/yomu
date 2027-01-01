"""Read-only, per-language-pair adaptive study plan and eligible next card."""
from dataclasses import asdict
from datetime import date, datetime, time, timedelta, timezone
from typing import Annotated
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from pydantic import BaseModel
from sqlalchemy import and_, func, or_, select
from sqlalchemy.orm import Session

from ..adaptive_learning import Action, Pace, choose_workload
from ..db import get_db
from ..deps import get_current_user
from ..models import Book, ReadingPosition, StudyReview, User, now
from ..providers.languages import SourceLanguage, TargetLanguage, validate_pair
from ..study import RATINGS, utc
from ..study_schemas import StudyQueueOut
from .study import DUE, S, T, V, card_out, eligible

router = APIRouter(prefix="/learning", tags=["learning"])


class ReadingHint(BaseModel):
    id: int
    title: str
    paragraph: int
    total: int


class AdaptivePlanOut(BaseModel):
    lang: SourceLanguage
    target_lang: TargetLanguage
    local_date: date
    goal: int
    answers_today: int
    new_today: int
    repeat_attempts: int
    recalled: int
    due_reviews: int
    due_new: int
    pace: Pace
    action: Action
    new_daily_limit: int
    planned_reviews: int
    planned_new: int
    remaining_answers: int
    queue: StudyQueueOut
    reading: ReadingHint | None


@router.get("/plan", response_model=AdaptivePlanOut)
def plan(response: Response, lang: SourceLanguage, target_lang: TargetLanguage,
         goal: Annotated[int, Query(ge=5, le=60)] = 20,
         tz: Annotated[str, Query(max_length=100)] = "UTC",
         db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    response.headers["Cache-Control"] = "no-store"
    try:
        validate_pair(lang, target_lang)
        zone = ZoneInfo(tz)
    except (ValueError, ZoneInfoNotFoundError) as exc:
        raise HTTPException(422, "Недопустимая языковая пара или часовой пояс") from exc
    at = now()
    today = at.astimezone(zone).date()
    today_start = datetime.combine(today, time.min, zone).astimezone(timezone.utc)
    week_start = datetime.combine(today - timedelta(days=6), time.min, zone).astimezone(timezone.utc)
    query = eligible(user.id).where(V.lang == lang, T.target_lang == target_lang)
    total, due_reviews, due_new, next_due = db.execute(query.with_only_columns(
        func.count(),
        func.count().filter(DUE <= at, S.item_id.is_not(None)),
        func.count().filter(DUE <= at, S.item_id.is_(None)),
        func.min(DUE).filter(DUE > at),
    )).one()
    R = StudyReview
    history = query.join(R, and_(R.item_id == V.id, R.target_lang == T.target_lang)).where(
        R.reviewed_at.between(week_start, at))
    answers_today, new_today, repeat_attempts, recalled = db.execute(history.with_only_columns(
        func.count().filter(R.reviewed_at >= today_start),
        func.count().filter(R.reviewed_at >= today_start, R.revision == 1),
        func.count().filter(R.revision > 1),
        func.count().filter(R.revision > 1, R.rating != RATINGS["again"].value),
    )).one()
    workload = choose_workload(goal=goal, answers_today=answers_today, new_today=new_today,
                               repeat_attempts=repeat_attempts, recalled=recalled, due_reviews=due_reviews,
                               due_new=due_new, total=total)
    row = None
    if workload.action in ("review", "new"):
        kind = S.item_id.is_not(None) if workload.action == "review" else S.item_id.is_(None)
        row = db.execute(query.where(DUE <= at, kind).order_by(DUE, V.id).limit(1)).first()
    # Use only explicit reading progress. Do not fetch text or run difficulty
    # inference on every card; the recommendation page is separately on demand.
    P = ReadingPosition
    reading = db.execute(select(Book.id, Book.title, P.paragraph, Book.paragraphs_count).join(
        P, P.book_id == Book.id).where(
            P.user_id == user.id, Book.lang == lang, Book.status == "ready",
            P.paragraph < Book.paragraphs_count,
            or_(Book.owner_id == user.id, Book.visibility.in_(("public", "unlisted")))
        ).order_by(P.updated_at.desc(), Book.id).limit(1)).first()
    return AdaptivePlanOut(
        lang=lang, target_lang=target_lang, local_date=today, goal=goal,
        answers_today=answers_today, new_today=new_today, repeat_attempts=repeat_attempts,
        recalled=recalled, due_reviews=due_reviews, due_new=due_new, **asdict(workload),
        queue=StudyQueueOut(total=total, due_count=due_reviews+due_new,
                            next_due_at=utc(next_due) if next_due else None, card=card_out(row)),
        reading=ReadingHint(id=reading[0], title=reading[1], paragraph=reading[2], total=reading[3])
        if reading else None,
    )
