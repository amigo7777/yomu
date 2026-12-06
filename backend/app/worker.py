import logging
import os

from celery import Celery

from .config import settings

log = logging.getLogger(__name__)
celery_app = Celery("reader", broker=settings.redis_url)
celery_app.conf.task_acks_late = True


@celery_app.task(name="process_book")
def process_book(book_id: int) -> None:
    from . import nlp, storage
    from sqlalchemy import delete

    from .db import SessionLocal
    from .models import Book, Paragraph
    from .parsing import extract_paragraphs

    with SessionLocal() as db:
        book = db.get(Book, book_id)
        if not book:
            return
        try:
            book.status, book.error = "processing", None
            db.execute(delete(Paragraph).where(Paragraph.book_id == book.id))  # при повторной обработке
            book.paragraphs_count = 0
            db.commit()
            data = storage.get_file(book.file_key)
            paragraphs = extract_paragraphs(os.path.basename(book.file_key), data, book.lang)
            batch = []
            for i, text in enumerate(paragraphs):
                batch.append(Paragraph(book_id=book.id, idx=i, text=text, tokens=nlp.analyze(book.lang, text)))
                if len(batch) >= 100:
                    db.add_all(batch)
                    db.commit()
                    batch = []
            if batch:
                db.add_all(batch)
            book.paragraphs_count = len(paragraphs)
            book.status = "ready"
            db.commit()
        except Exception as e:  # noqa: BLE001
            log.exception("Не удалось обработать книгу %s", book_id)
            db.rollback()
            book = db.get(Book, book_id)
            book.status, book.error = "failed", str(e)[:500]
            db.commit()
