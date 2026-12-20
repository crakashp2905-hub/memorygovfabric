"""The maintenance cycle lets requests through between tasks, and runs whole-log health checks on a cadence."""

from __future__ import annotations

import threading
import unittest
from unittest import mock

from memorygovfabric import MemoryFabric
from memorygovfabric.manager import MemoryManager, findings


class _CountingLock:
    """An RLock that numbers each outermost acquisition."""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self.depth = 0
        self.acquisitions = 0

    def __enter__(self) -> "_CountingLock":
        self._lock.acquire()
        self.depth += 1
        if self.depth == 1:
            self.acquisitions += 1
        return self

    def __exit__(self, *exc: object) -> None:
        self.depth -= 1
        self._lock.release()

    def acquire(self, *a: object, **k: object) -> bool:
        self.__enter__()
        return True

    def release(self) -> None:
        self.__exit__()


class LockIsHeldPerTask(unittest.TestCase):
    def test_the_lock_is_released_between_tasks(self) -> None:
        f = MemoryFabric(":memory:", auto_activate=True)
        self.addCleanup(f.close)
        f.remember("a", "pump P1 max pressure is 4 bar", scope="team")
        lock = _CountingLock()
        f.lock = lock
        m = MemoryManager(f)
        seen: dict[str, int] = {}

        def wrap(name: str):
            real = getattr(m, f"_task_{name}")

            def task(since: int) -> dict:
                self.assertGreaterEqual(lock.depth, 1, f"{name} ran without the lock")
                seen[name] = lock.acquisitions
                return real(since)
            return task

        with mock.patch.object(m, "_task_audit", wrap("audit")), \
                mock.patch.object(m, "_task_conflicts", wrap("conflicts")):
            report = m.run_once()
        self.assertTrue(report.leader)
        # Each task took the lock afresh: it was free in between, so a request
        # waits for one task at most, not the whole cycle.
        self.assertLess(seen["audit"], seen["conflicts"])
        self.assertEqual(lock.depth, 0)


class HealthCadence(unittest.TestCase):
    def setUp(self) -> None:
        self.f = MemoryFabric(":memory:", auto_activate=True)
        self.addCleanup(self.f.close)
        self.now = [1000.0]
        self.m = MemoryManager(self.f, clock=lambda: self.now[0], health_every_s=600)

    def test_runs_first_then_carries_then_runs_again(self) -> None:
        calls: list[int] = []
        problem = {"levels": {"warn": 1}, "problems": ["append-only enforcement"]}

        def health_now() -> dict:
            calls.append(1)
            return dict(problem)

        with mock.patch.object(self.m, "_health_now", health_now):
            first = self.m.run_once().tasks["health"]
            self.now[0] += 60
            second = self.m.run_once().tasks["health"]
            self.now[0] += 600
            third = self.m.run_once().tasks["health"]
        self.assertEqual(len(calls), 2)
        self.assertEqual(first, problem)
        self.assertEqual(second["problems"], problem["problems"])
        self.assertEqual(second["carried_from_s_ago"], 60.0)
        self.assertNotIn("carried_from_s_ago", third)
        # A carried result still reaches the review queue.
        self.assertIn({"kind": "health", "check": "append-only enforcement"}, findings(self.f))

    def test_a_zero_cadence_runs_every_cycle(self) -> None:
        m = MemoryManager(self.f, clock=lambda: self.now[0], health_every_s=0)
        calls: list[int] = []
        with mock.patch.object(m, "_health_now", lambda: calls.append(1) or {"levels": {},
                                                                              "problems": []}):
            m.run_once()
            m.run_once()
        self.assertEqual(len(calls), 2)


if __name__ == "__main__":
    unittest.main()
