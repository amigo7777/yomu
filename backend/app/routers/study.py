import json

from fastapi import APIRouter, Depends, HTTPException, Response
from sqlalchemy import and_, case, func, select
from sqlalchemy.orm import Session

from ..db import get_db
from ..deps import get_current_user
from ..models import StudyReview, StudySchedule, User, VocabItem, VocabTranslation, now
from ..providers.languages import SourceLanguage, TargetLanguage, validate_pair
from ..study import RATINGS, review, review_token, utc
from ..study_schemas import StudyCardOut, StudyQueueOut, StudyReviewIn, StudyReviewOut

router = APIRouter(prefix="/study", tags=["study"])
V, T, S = VocabItem, VocabTranslation, StudySchedule
DUE = func.coalesce(S.due_at, T.created_at)


def eligible(user_id: int):
    # A virtual new card is already available as soon as the user saves a
    # usable vocabulary value. No backfill or per-save side effect is needed.
    return (select(V, T, S)
            .join(T, T.item_id == V.id)
            .outerjoin(S, and_(S.item_id == T.item_id, S.target_lang == T.target_lang))
            .where(V.user_id == user_id, T.kind == "word", T.translation_lang == T.target_lang,
                   T.translation.is_not(None), func.trim(T.translation) != ""))


def card_out(row) -> StudyCardOut | None:
    """Render the same review identity in ordinary and adaptive queues."""
    if row is None:
        return None
    item, value, schedule = row
    return StudyCardOut(
        item_id=item.id, lang=item.lang, target_lang=value.target_lang, word=item.word,
        surface=value.surface, reading=value.reading, translation=value.translation,
        context=value.context, book_id=value.book_id, trust=value.trust,
        due_at=utc(schedule.due_at if schedule else value.created_at),
        is_new=schedule is None, review_token=review_token(item, value, schedule),
    )


@router.get("/next", response_model=StudyQueueOut)
def next_card(response: Response, lang: SourceLanguage | None = None, target_lang: TargetLanguage | None = None,
              db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    response.headers["Cache-Control"] = "no-store"
    if lang and target_lang:
        try:
            validate_pair(lang, target_lang)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
    at = now()
    query = eligible(user.id)
    if lang:
        query = query.where(V.lang == lang)
    if target_lang:
        query = query.where(T.target_lang == target_lang)
    total, due_count, next_due = db.execute(query.with_only_columns(
        func.count(), func.count().filter(DUE <= at), func.min(DUE).filter(DUE > at)
    ).order_by(None)).one()
    row = db.execute(query.where(DUE <= at).order_by(
        # Finish overdue repetitions before introducing new cards.
        case((S.item_id.is_(None), 1), else_=0), DUE, V.id, T.target_lang
    ).limit(1)).first()
    return StudyQueueOut(total=total, due_count=due_count, next_due_at=utc(next_due) if next_due else None,
                         card=card_out(row))


@router.post("/review", response_model=StudyReviewOut)
def submit_review(body: StudyReviewIn, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    # Same parent lock as vocab saves and deletes; PostgreSQL serializes
    # concurrent reviews and edits, including the first review of a new card.
    item = db.scalar(select(V).where(V.id == body.item_id, V.user_id == user.id).with_for_update())
    if item is None:
        raise HTTPException(404, "Карточка не найдена")
    row = db.execute(eligible(user.id).where(V.id == item.id, T.target_lang == body.target_lang)).first()
    if row is None:
        raise HTTPException(404, "Карточка не найдена")
    _, value, schedule = row
    at = now()
    if (body.review_token != review_token(item, value, schedule)
            or utc(schedule.due_at if schedule else value.created_at) > at):
        raise HTTPException(409, "Карточка уже изменилась или ещё не готова к повторению. Обновите очередь.")
    updated = review(item.id, schedule, body.rating, at)
    revision = (schedule.revision if schedule else 0) + 1
    if schedule is None:
        schedule = StudySchedule(item_id=item.id, target_lang=value.target_lang)
        db.add(schedule)
    schedule.card_data = json.dumps(updated.to_dict())
    schedule.due_at = updated.due
    schedule.revision = revision
    db.flush()
    db.add(StudyReview(item_id=item.id, target_lang=value.target_lang, revision=revision,
                       reviewed_at=at, rating=RATINGS[body.rating].value, due_at=updated.due))
    db.commit()
    return StudyReviewOut(due_at=utc(updated.due))
