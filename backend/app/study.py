"""Small pinned FSRS adapter and stable review identity, independent of translation."""
from datetime import datetime, timezone
from hashlib import sha256
import json

from fsrs import Card, Rating, Scheduler

from .models import StudySchedule, VocabItem, VocabTranslation

SCHEDULER = Scheduler(desired_retention=0.9, enable_fuzzing=False)
RATINGS = {"again": Rating.Again, "hard": Rating.Hard, "good": Rating.Good, "easy": Rating.Easy}


def utc(value: datetime) -> datetime:
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value.astimezone(timezone.utc)


def review_token(item: VocabItem, value: VocabTranslation, schedule: StudySchedule | None) -> str:
    # Bind the rendered answer and context as well as the schedule revision.
    # An old browser tab must not rate an overwritten value or a second review.
    fields = [item.id, item.lang, item.word, value.target_lang, utc(value.created_at).isoformat(),
              value.surface, value.reading, value.translation, value.context, value.book_id,
              schedule.revision if schedule else 0]
    return sha256(json.dumps(fields, ensure_ascii=False).encode("utf-8")).hexdigest()


def review(item_id: int, schedule: StudySchedule | None, rating: str, at: datetime) -> Card:
    card = Card.from_dict(json.loads(schedule.card_data)) if schedule else Card(card_id=item_id, due=at)
    updated, _ = SCHEDULER.review_card(card, RATINGS[rating], review_datetime=at)
    return updated
