from datetime import datetime, timezone
from unittest.mock import patch

from sqlalchemy.orm import Session

from app.models import Book, ReadingPosition, VocabItem
from app.routers import statistics
from tests import test_study


class StatisticsTests(test_study.StudyFixture):
    def setUp(self):
        super().setUp()
        ReadingPosition.__table__.create(self.engine)
        self.client.app.include_router(statistics.router, prefix="/api")
        self.at = datetime(2035, 1, 1, 22, tzinfo=timezone.utc)
        self.clock.return_value = self.at
        clock = patch.object(statistics, "now", return_value=self.at)
        clock.start()
        self.addCleanup(clock.stop)

    def stats(self, query="", user=1):
        res = self.client.get("/api/statistics" + query, headers=self.headers[user])
        self.assertEqual(res.status_code, 200, res.text)
        self.assertEqual(res.headers["cache-control"], "no-store")
        return res.json()

    def test_calendar_and_multiple_targets(self):
        self.save()
        self.save(target_lang="en", translation_lang="en", translation="hand")
        with Session(self.engine) as db:
            db.query(VocabItem).update({VocabItem.created_at: self.at})
            db.commit()
        self.assertEqual(self.stats()["stages"]["new"], 2)
        for target, rating in (("ru", "easy"), ("en", "again")):
            self.assertEqual(self.rate(self.queue("?target_lang=" + target)["card"], rating).status_code, 200)
        data = self.stats("?days=7&tz=Asia/Tokyo&lang=ja")
        self.assertEqual((data["saved"], data["studied"], data["due"]), (1, 1, 0))
        self.assertEqual(len(data["days"]), 7)
        self.assertEqual(data["days"][-1], dict(date="2035-01-02", reviews=2, recalled=1, added=1))
        self.assertEqual(self.stats()["days"][-1]["date"], "2035-01-01")
        for empty in (self.stats("?lang=ru"), self.stats(user=2)):
            self.assertEqual(empty["saved"] + sum(empty["stages"].values()), 0)
            self.assertFalse(any(d["reviews"] for d in empty["days"]))

    def test_book_access_and_boundaries(self):
        with Session(self.engine) as db:
            book = db.get(Book, 1)
            book.status, book.paragraphs_count = "ready", 5
            db.commit()
        def mark(n, user=1):
            return self.client.put("/api/statistics/books/1", json={"paragraph": n}, headers=self.headers[user])
        for bad in (0, 6, True, "2"):
            self.assertEqual(mark(bad).status_code, 422)
        self.assertEqual(mark(2, 2).status_code, 404)
        for n in (3, 5, 2):
            self.assertEqual(mark(n).status_code, 200)
            self.assertEqual(self.stats()["books"][0]["paragraph"], n)
        self.assertFalse(self.stats(user=2)["books"])
        self.assertFalse(self.stats("?lang=en")["books"])

    def test_auth_and_filters(self):
        self.assertEqual(self.client.get("/api/statistics").status_code, 401)
        for query in ("?days=0", "?lang=fr", "?tz=unknown"):
            self.assertEqual(self.client.get("/api/statistics"+query, headers=self.headers[1]).status_code, 422)
