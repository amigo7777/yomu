"""Stage 9.8: adaptive workload policy and real queue/history contracts."""
from datetime import datetime, timedelta, timezone
import unittest
from unittest.mock import patch

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.adaptive_learning import choose_workload
from app.models import Book, ReadingPosition, StudyReview, StudySchedule
from app.routers import adaptive
from tests.test_study import STAMP, StudyFixture


def choose(**changes):
    values = dict(goal=20, answers_today=0, new_today=0, repeat_attempts=0,
                  recalled=0, due_reviews=0, due_new=30, total=30)
    return choose_workload(**(values | changes))


class PolicyTests(unittest.TestCase):
    def test_pace_and_thresholds(self):
        for attempts, recalled, pace, limit in (
            (0, 0, "cautious", 2), (9, 0, "cautious", 2),
            (10, 6, "consolidate", 0), (10, 7, "steady", 4),
            (20, 16, "steady", 4), (20, 17, "expand", 5),
        ):
            with self.subTest(pace=pace, attempts=attempts, recalled=recalled):
                p = choose(repeat_attempts=attempts, recalled=recalled)
                self.assertEqual((p.pace,p.new_daily_limit), (pace,limit))
        self.assertEqual(choose(goal=40,repeat_attempts=20,recalled=20).new_daily_limit,8)
        self.assertEqual(choose(goal=5).new_daily_limit,1)

    def test_daily_budget_and_due_reviews_first(self):
        p = choose(answers_today=15, due_reviews=4, due_new=10)
        self.assertEqual((p.action,p.planned_reviews,p.planned_new,p.remaining_answers),("review",4,1,5))
        p = choose(answers_today=15,due_reviews=20)
        self.assertEqual((p.planned_reviews,p.planned_new),(5,0))
        self.assertEqual(choose(answers_today=20,due_reviews=30).action,"goal_met")
        self.assertEqual(choose(answers_today=25).remaining_answers,0)
        self.assertEqual(choose(new_today=2).action,"new_limit")
        self.assertEqual(choose(new_today=3,due_reviews=1).action,"review")

    def test_empty_and_not_due(self):
        self.assertEqual(choose(due_new=0,total=0).action,"empty")
        self.assertEqual(choose(due_new=0,total=10).action,"nothing_due")
        self.assertEqual(choose(repeat_attempts=10,recalled=5).action,"new_limit")


class AdaptiveApiTests(StudyFixture):
    def setUp(self):
        super().setUp()
        ReadingPosition.__table__.create(self.engine)
        self.client.app.include_router(adaptive.router,prefix="/api")
        clock = patch("app.routers.adaptive.now", return_value=STAMP)
        self.plan_clock = clock.start()
        self.addCleanup(clock.stop)

    def plan(self, user=1, lang="ja", target="ru", goal=20, tz="UTC"):
        r = self.client.get("/api/learning/plan", params=dict(lang=lang,target_lang=target,goal=goal,tz=tz),
                            headers=self.headers[user])
        self.assertEqual(r.status_code,200,r.text)
        self.assertEqual(r.headers["cache-control"],"no-store")
        return r.json()

    def test_auth_validation_and_no_data(self):
        self.assertEqual(self.client.get("/api/learning/plan?lang=ja&target_lang=ru").status_code,401)
        for query in ("lang=fr&target_lang=ru","lang=ja&target_lang=ko","lang=ja&target_lang=ru&goal=4",
                      "lang=ja&target_lang=ru&goal=61","lang=ja&target_lang=ru&tz=bad"):
            self.assertEqual(self.client.get("/api/learning/plan?"+query,headers=self.headers[1]).status_code,422)
        self.assertEqual(self.plan()["action"],"empty")

    def test_new_limit_uses_existing_reviews_and_ordinary_queue_unrestricted(self):
        for word in ("山","川","花"):
            self.save(word=word,surface=word)
        p = self.plan()
        self.assertEqual((p["due_new"],p["planned_new"],p["new_daily_limit"]),(3,2,2))
        self.assertEqual(p["queue"]["card"],self.queue()["card"])
        for n in (1,2):
            self.assertEqual(self.rate(self.plan()["queue"]["card"],"easy").status_code,200)
            p = self.plan()
            self.assertEqual((p["answers_today"],p["new_today"],p["repeat_attempts"]),(n,n,0))
        self.assertEqual(p["action"],"new_limit")
        self.assertIsNone(p["queue"]["card"])
        self.assertEqual(p["due_new"],1)
        self.assertTrue(self.queue()["card"]["is_new"])

    def test_due_review_precedence_and_no_future_cards(self):
        self.save(word="山",surface="山")
        self.rate(self.plan()["queue"]["card"],"again")
        self.save(word="川",surface="川")
        p = self.plan()
        self.assertEqual((p["due_reviews"],p["due_new"]),(0,1))
        self.assertTrue(p["queue"]["card"]["is_new"])
        future = STAMP + timedelta(minutes=20)
        self.plan_clock.return_value = future
        self.clock.return_value = future
        p = self.plan()
        self.assertEqual(p["action"],"review")
        self.assertFalse(p["queue"]["card"]["is_new"])
        self.assertEqual(self.rate(p["queue"]["card"],"good").status_code,200)
        self.assertEqual(self.plan()["repeat_attempts"],1)

    def test_pair_user_and_history_scope_and_no_mutation(self):
        item = self.save()
        self.save(target_lang="en",translation_lang="en",translation="hand")
        self.save(user=2)
        self.rate(self.plan()["queue"]["card"],"easy")
        with Session(self.engine) as db:
            schedule = db.get(StudySchedule,(item["id"],"ru"))
            schedule.revision = 15
            # 10 recent repeat attempts, 4 recalled; older and initial
            # attempts must not influence the seven-calendar-day recall.
            for rev in range(2,16):
                db.add(StudyReview(item_id=item["id"],target_lang="ru",revision=rev,
                    reviewed_at=STAMP-timedelta(days=2 if rev<=11 else 8),
                    rating=3 if rev<=5 or rev>11 else 1,due_at=STAMP))
            db.commit()
        self.save(word="川",surface="川")
        self.save(target_lang="en",translation_lang="en",word="川",surface="川",translation="river")
        p = self.plan()
        self.assertEqual((p["repeat_attempts"],p["recalled"],p["pace"],p["action"]),(10,4,"consolidate","new_limit"))
        self.assertEqual((self.plan(target="en")["repeat_attempts"], self.plan(user=2)["answers_today"]),(0,0))
        self.assertEqual(self.plan(target="en")["pace"],"cautious")
        with Session(self.engine) as db:
            self.assertEqual(len(db.scalars(select(StudyReview)).all()),15)
            self.assertEqual(len(db.scalars(select(StudySchedule)).all()),1)

    def test_timezone_boundary_and_goal_met(self):
        item = self.save()
        at = datetime(2030,1,2,0,15,tzinfo=timezone.utc)
        self.clock.return_value = at-timedelta(hours=1)
        self.rate(self.queue()["card"],"easy")
        with Session(self.engine) as db:
            schedule = db.get(StudySchedule,(item["id"],"ru"))
            schedule.revision = 6
            for rev in range(2,7):
                db.add(StudyReview(item_id=item["id"],target_lang="ru",revision=rev,
                    reviewed_at=at-timedelta(minutes=40),rating=3,due_at=at))
            db.commit()
        self.plan_clock.return_value = at
        self.assertEqual(self.plan(goal=5,tz="UTC")["answers_today"],0)
        p = self.plan(goal=5,tz="America/New_York")
        self.assertEqual((p["local_date"],p["answers_today"],p["action"]),("2030-01-01",6,"goal_met"))
        self.assertIsNone(p["queue"]["card"])

    def test_reading_hint_scope_and_unfinished(self):
        with Session(self.engine) as db:
            b = db.get(Book,1)
            b.status,b.paragraphs_count = "ready",5
            db.add_all([Book(id=2,owner_id=2,title="Secret",lang="ja",file_key="test",status="ready",paragraphs_count=8),
                        Book(id=3,owner_id=1,title="Finished",lang="ja",file_key="test",status="ready",paragraphs_count=8)])
            db.flush()
            db.add_all([ReadingPosition(user_id=1,book_id=1,paragraph=2,updated_at=STAMP-timedelta(days=1)),
                        ReadingPosition(user_id=1,book_id=2,paragraph=3,updated_at=STAMP),
                        ReadingPosition(user_id=1,book_id=3,paragraph=8,updated_at=STAMP)])
            db.commit()
        self.assertEqual(self.plan()["reading"],dict(id=1,title="Example",paragraph=2,total=5))
        self.assertIsNone(self.plan(user=2)["reading"])
        self.assertIsNone(self.plan(lang="en",target="ru")["reading"])
