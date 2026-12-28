"""Reproducible, model-free contention probe; run in both baseline and candidate.

Artificial delays and 8 threads expose duplicate cold creation and cache misses.
These are operation counts and simulated timings, not GPU benchmarks.
"""
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier, Lock
from time import perf_counter, sleep
from unittest.mock import patch
import json

from app import providers
from app.config import settings
from app.routers.translate import cached


def _parallel(call, workers=8):
    barrier = Barrier(workers)
    def task(_):
        barrier.wait(timeout=5)
        return call()
    with ThreadPoolExecutor(max_workers=workers) as pool:
        start = perf_counter()
        values = list(pool.map(task, range(workers)))
        return values, perf_counter() - start


def probe():
    factory_calls = 0
    lock = Lock()
    def factory(_):
        nonlocal factory_calls
        with lock:
            factory_calls += 1
        sleep(0.1)
        return object()
    providers._get_translator.cache_clear()
    try:
        with patch.object(providers, "_make", new=factory), patch.multiple(
                settings, translation_provider="madlad", translation_fallback=""):
            instances, cold_time = _parallel(providers.get_translator)
    finally:
        providers._get_translator.cache_clear()

    generation_calls = cache_writes = 0
    rows = {}
    model_lock = Lock()
    class Session:
        def get(self, cls, key):
            with lock:
                return rows.get(key)
        def merge(self, row):
            self.row = row
        def commit(self):
            nonlocal cache_writes
            with lock:
                rows[self.row.key] = self.row
                cache_writes += 1
        def rollback(self):
            pass
    def compute():
        nonlocal generation_calls
        # The real MADLAD already serializes inference within an instance.
        with model_lock:
            generation_calls += 1
            sleep(0.1)
            return {"translation": "Кот.", "source": "madlad"}
    values, cache_time = _parallel(lambda: cached(Session(), "synthetic-perf-fixture", compute))
    return {"mode": "synthetic_8_threads_100ms", "cold_factory_calls": factory_calls,
            "distinct_translator_instances": len({id(v) for v in instances}),
            "cold_factory_elapsed_seconds": cold_time,
            "same_key_generation_calls": generation_calls, "cache_writes": cache_writes,
            "same_key_elapsed_seconds": cache_time, "identical_responses": all(v == values[0] for v in values)}


if __name__ == "__main__":
    print(json.dumps(probe(), ensure_ascii=False, indent=2))
