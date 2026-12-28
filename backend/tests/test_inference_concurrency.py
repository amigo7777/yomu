"""Model-free regression tests for cold creation, bounded admission and cache sharing."""
from concurrent.futures import ThreadPoolExecutor
import sys
from threading import Event
from time import monotonic, sleep
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch
import weakref

from fastapi import HTTPException

from app.config import settings
from app import providers
from app.providers.concurrency import InferenceBusy, InferenceGate, SingleFlight
from app.providers.madlad import MadladTranslator
from app.routers import translate as route
from app.schemas import TranslateIn
from scripts.profile_contention import probe


def until(predicate, timeout=3):
    deadline = monotonic() + timeout
    while not predicate():
        if monotonic() >= deadline:
            raise AssertionError("Thread did not reach expected state")
        sleep(.005)


class GateTests(unittest.TestCase):
    def test_fifo_capacity_and_optional_priority(self):
        gate = InferenceGate(2, 3)
        order = []

        def work(label):
            with gate.slot():
                order.append(label)

        with ThreadPoolExecutor(max_workers=2) as pool:
            with gate.slot():
                first = pool.submit(work, "first")
                until(lambda: gate.snapshot()["waiting"] == 1)
                second = pool.submit(work, "second")
                until(lambda: gate.snapshot()["waiting"] == 2)
                with self.assertRaises(InferenceBusy), gate.slot():
                    self.fail("Full queue admitted another caller")
                with self.assertRaises(InferenceBusy), gate.slot(optional=True):
                    self.fail("Optional work waited")
            first.result(timeout=3)
            second.result(timeout=3)
        self.assertEqual(order, ["first", "second"])
        self.assertEqual(gate.snapshot()["peak_waiters"], 2)
        self.assertEqual(gate.snapshot()["rejected_busy"], 2)
        self.assertEqual(gate.snapshot()["completed"], 3)
        self.assertEqual(gate.snapshot()["waiting"], 0)

    def test_timeout_removes_ticket_and_failure_releases_slot(self):
        gate = InferenceGate(1, .05)
        def work():
            with gate.slot():
                return "unexpected"
        with ThreadPoolExecutor(max_workers=1) as pool:
            with gate.slot():
                with self.assertRaises(InferenceBusy):
                    pool.submit(work).result(timeout=3)
            self.assertEqual(pool.submit(work).result(timeout=3), "unexpected")
        with self.assertRaises(ValueError), gate.slot():
            raise ValueError("inference failed")
        with gate.slot(optional=True):
            pass
        result = gate.snapshot()
        self.assertEqual(result["timed_out"], 1)
        self.assertEqual(result["failed"], 1)
        self.assertEqual(result["waiting"], 0)
        self.assertFalse(result["active"])

    def test_optional_batch_never_loads_while_interactive_active(self):
        model = MadladTranslator()
        with model._gate.slot(), patch.object(model, "_load") as load:
            with self.assertRaises(InferenceBusy):
                model.translate_word_batch(["猫"], "ja", target_lang="ru")
            load.assert_not_called()

    def test_oom_retry_drops_exception_frame_before_empty_cache(self):
        model = MadladTranslator()
        class OOM(RuntimeError):
            pass
        class Tensor:
            pass
        refs = []
        beams_seen = []
        def run(text, beams, strict, **kwargs):
            beams_seen.append(beams)
            if beams == 4:
                tensor = Tensor()
                refs.append(weakref.ref(tensor))
                raise OOM("simulated")
            self.assertIsNone(refs[0]())
            self.assertEqual(kwargs, {"contextual": True, "target_lang": "en", "require_complete": True})
            return "Cat."
        def empty_cache():
            self.assertIsNone(refs[0]())
        fake = SimpleNamespace(cuda=SimpleNamespace(OutOfMemoryError=OOM, empty_cache=empty_cache))
        with patch.dict(sys.modules, {"torch": fake}), patch.object(model, "_run", new=run):
            self.assertEqual(model._safe_run("猫。", contextual=True, target_lang="en", require_complete=True), "Cat.")
        self.assertEqual(beams_seen, [4, 1])

    def test_busy_http_503_no_cache_write(self):
        translator = Mock()
        translator.translate_detailed.side_effect = InferenceBusy("busy")
        db = Mock()
        db.get.return_value = None
        with patch.object(route, "get_translator", return_value=translator), \
             patch.object(route, "alignment_requested", return_value=False), \
             patch.object(route.nlp, "analyze", return_value=[]), \
             patch.object(route.grammar, "describe", return_value=[]), \
             patch.multiple(settings, translation_provider="madlad", translation_fallback=""):
            with self.assertRaises(HTTPException) as exc:
                route.translate(TranslateIn(lang="ja", text="猫。"), db, Mock())
        self.assertEqual(exc.exception.status_code, 503)
        db.merge.assert_not_called()
        db.commit.assert_not_called()
        self.assertGreaterEqual(db.rollback.call_count, 1)


class SingleFlightTests(unittest.TestCase):
    def test_probe_coalesces_factory_and_cache(self):
        result = probe()
        self.assertEqual(result["cold_factory_calls"], 1)
        self.assertEqual(result["distinct_translator_instances"], 1)
        self.assertEqual(result["same_key_generation_calls"], 1)
        self.assertEqual(result["cache_writes"], 1)
        self.assertTrue(result["identical_responses"])

    def test_join_failure_is_not_cached_and_different_key_not_blocked(self):
        flight = SingleFlight()
        entered, joined, release = Event(), Event(), Event()
        def bad():
            entered.set()
            if not release.wait(3):
                raise AssertionError("Leader not released")
            raise RuntimeError("model failed")
        def call(key, fn, on_join=lambda: None):
            return flight.run(key, fn, on_join=on_join, timeout_seconds=3)
        with ThreadPoolExecutor(max_workers=3) as pool:
            leader = pool.submit(call, "same", bad)
            try:
                self.assertTrue(entered.wait(3))
                follower = pool.submit(call, "same", lambda: self.fail("duplicate"), joined.set)
                self.assertTrue(joined.wait(3))
                self.assertEqual(pool.submit(call, "other", lambda: 42).result(timeout=3), 42)
            finally:
                release.set()
            for future in (leader, follower):
                with self.assertRaisesRegex(RuntimeError, "model failed"):
                    future.result(timeout=3)
        self.assertEqual(call("same", lambda: "retry succeeded"), "retry succeeded")

    def test_join_budget_timeout_and_leader_continues(self):
        flight = SingleFlight(max_joiners=1)
        entered, joined, release = Event(), Event(), Event()
        def work():
            entered.set()
            if not release.wait(3):
                raise AssertionError("Leader not released")
            return {"ok": True}
        def call(key, fn, on_join=lambda: None, timeout=3):
            return flight.run(key, fn, on_join=on_join, timeout_seconds=timeout)
        with ThreadPoolExecutor(max_workers=2) as pool:
            leader = pool.submit(call, "same", work)
            try:
                self.assertTrue(entered.wait(3))
                follower = pool.submit(call, "same", lambda: self.fail("duplicate"), joined.set, .3)
                self.assertTrue(joined.wait(3))
                with self.assertRaisesRegex(InferenceBusy, "Too many"):
                    call("same", lambda: self.fail("duplicate"))
                with self.assertRaisesRegex(InferenceBusy, "timed out"):
                    follower.result(timeout=3)
                self.assertFalse(leader.done())
            finally:
                release.set()
            self.assertEqual(leader.result(timeout=3), {"ok": True})
        self.assertEqual(call("same", lambda: {"new": True}), {"new": True})

    def test_cache_hit_bypasses_busy_flights_and_late_hit_rechecked(self):
        db = Mock()
        db.get.return_value = SimpleNamespace(value={"translation": "Кот."})
        with patch.object(route._cache_flights, "run") as flight:
            self.assertEqual(route.cached(db, "hit", lambda: self.fail("cache hit")), {"translation": "Кот."})
            flight.assert_not_called()
        db = Mock()
        db.get.side_effect = [None, SimpleNamespace(value={"translation": "Кот."})]
        self.assertEqual(route.cached(db, "race", lambda: self.fail("late hit")), {"translation": "Кот."})
        db.merge.assert_not_called()

    def test_cached_join_releases_session_and_does_not_share_mutable_value(self):
        first_db, second_db = Mock(), Mock()
        first_db.get.return_value = None
        second_db.get.return_value = None
        joined, computing, release = Event(), Event(), Event()
        second_db.rollback.side_effect = joined.set
        def compute():
            self.assertEqual(first_db.rollback.call_count, 2)
            computing.set()
            if not release.wait(3):
                raise AssertionError("Leader not released")
            return {"words": [{"surface": "猫"}], "alignment": None}
        with ThreadPoolExecutor(max_workers=2) as pool:
            # Uncacheable partial alignment still shares only overlapping work.
            leader = pool.submit(route.cached, first_db, "partial-test", compute, cacheable=lambda v: False)
            try:
                self.assertTrue(computing.wait(3))
                follower = pool.submit(route.cached, second_db, "partial-test", lambda: self.fail("duplicate"))
                self.assertTrue(joined.wait(3))
            finally:
                release.set()
            a, b = leader.result(timeout=3), follower.result(timeout=3)
        a["words"][0]["surface"] = "changed"
        self.assertEqual(b["words"][0]["surface"], "猫")
        first_db.merge.assert_not_called()
        second_db.get.assert_called_once()
        second_db.merge.assert_not_called()
        # The completed partial result is not retained in memory or DB.
        self.assertEqual(route.cached(first_db, "partial-test", lambda: 5, cacheable=lambda v: False), 5)
