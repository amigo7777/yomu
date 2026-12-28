"""Process-local admission and in-flight sharing for synchronous inference.

No model imports, persistent result cache, or cross-process coordination.
"""
from collections import deque
from concurrent.futures import Future, wait
from contextlib import contextmanager
from copy import deepcopy
from threading import Condition, Lock
from time import perf_counter


class InferenceBusy(RuntimeError):
    """Retryable overload; never a model-quality failure."""


class InferenceGate:
    """One active operator, a bounded FIFO queue, and nonwaiting optional work."""

    def __init__(self, max_waiters: int, timeout_seconds: float):
        if max_waiters < 0 or timeout_seconds <= 0:
            raise ValueError("Invalid inference admission limits")
        self.max_waiters = max_waiters
        self.timeout_seconds = timeout_seconds
        self._condition = Condition()
        self._queue = deque()
        self._active = False
        self._admitted = self._busy = self._timed_out = self._peak_waiters = 0
        self._completed = self._failed = 0
        self._wait_seconds = self._work_seconds = 0.0

    @contextmanager
    def slot(self, *, optional: bool = False):
        queued_at = perf_counter()
        with self._condition:
            if self._active or self._queue:
                if optional or len(self._queue) >= self.max_waiters:
                    self._busy += 1
                    raise InferenceBusy("Model is busy; please retry")
                ticket = object()
                self._queue.append(ticket)
                self._peak_waiters = max(self._peak_waiters, len(self._queue))
                try:
                    if not self._condition.wait_for(
                        lambda: not self._active and self._queue[0] is ticket,
                        timeout=self.timeout_seconds,
                    ):
                        self._timed_out += 1
                        raise InferenceBusy("Model queue wait timed out; please retry")
                finally:
                    self._queue.remove(ticket)
                    self._condition.notify_all()
            self._active = True
            self._admitted += 1
            started = perf_counter()
            self._wait_seconds += started - queued_at
        succeeded = False
        try:
            yield
            succeeded = True
        finally:
            with self._condition:
                self._active = False
                self._completed += int(succeeded)
                self._failed += int(not succeeded)
                self._work_seconds += perf_counter() - started
                self._condition.notify_all()

    def snapshot(self):
        with self._condition:
            return {
                "active": self._active,
                "waiting": len(self._queue),
                "peak_waiters": self._peak_waiters,
                "admitted": self._admitted,
                "completed": self._completed,
                "failed": self._failed,
                "rejected_busy": self._busy,
                "timed_out": self._timed_out,
                "admitted_wait_seconds_total": self._wait_seconds,
                "work_seconds_total": self._work_seconds,
            }


class SingleFlight:
    """Share only overlapping calls with the same already-versioned cache key."""

    def __init__(self, max_joiners: int = 16):
        if max_joiners < 0:
            raise ValueError("Invalid in-flight join limit")
        self._lock = Lock()
        self._flights = {}
        self._max_joiners = max_joiners
        self._joining = 0

    def run(self, key: str, fn, *, on_join, timeout_seconds: float):
        with self._lock:
            flight = self._flights.get(key)
            leader = flight is None
            if leader:
                flight = self._flights[key] = Future()
            elif self._joining >= self._max_joiners:
                raise InferenceBusy("Too many concurrent translation requests; please retry")
            else:
                self._joining += 1
        if not leader:
            try:
                # Release the caller's own read transaction before waiting.
                on_join()
                if not wait([flight], timeout=timeout_seconds).done:
                    raise InferenceBusy("Translation wait timed out; please retry")
                return deepcopy(flight.result())
            finally:
                with self._lock:
                    self._joining -= 1
        try:
            result = fn()
            # Callers may decorate the returned payload; do not share a
            # mutable response or a SQLAlchemy session across threads.
            flight.set_result(deepcopy(result))
            return result
        except BaseException as exc:
            flight.set_exception(exc)
            raise
        finally:
            with self._lock:
                del self._flights[key]
