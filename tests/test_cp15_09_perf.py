"""CP15-09 harness: budgets are judged as registered, and a tiny run works end to end."""

from __future__ import annotations

import unittest
from pathlib import Path

from experiments import cp15_09_perf as perf

ROOT = Path(__file__).resolve().parents[1]


def _trial(lat: float, lost: int = 0, ops: float = 50.0) -> dict:
    return {"requests": 30, "ok": 30 - lost, "lost": lost, "shed_retries": 0,
            "ops_per_s": ops, "server_rss_peak_bytes": 1,
            "latencies_ms": {op: [lat] * 10 for op in perf.OPS}}


class Budgets(unittest.TestCase):
    def test_the_registration_and_the_code_state_the_same_budgets(self) -> None:
        text = (ROOT / "research/prereg/cp15-09-performance-v1.md").read_text(encoding="utf-8")
        for c in perf.CLIENTS:
            self.assertIn(f"{c} client", text)
        for needle in ("≤ 500 ms", "10 clients ≤ 2,000 ms", "50 clients ≤ 5,000 ms",
                       "≤ 250 ms", "≤ 1,000 ms", "≤ 2,500 ms", "≥ 10 ops/s", "80%",
                       "4,096 bytes", "≤ 10 s at 10k", "≤ 60 s at 100k", "≤ 600 s at 1M"):
            self.assertIn(needle, text)
        self.assertEqual(perf.P99_BUDGET_MS, {1: 500.0, 10: 2000.0, 50: 5000.0})
        self.assertEqual(perf.P95_BUDGET_MS, {1: 250.0, 10: 1000.0, 50: 2500.0})
        self.assertEqual(perf.RECOVERY_BUDGET_S,
                         {10_000: 10.0, 100_000: 60.0, 1_000_000: 600.0})

    def test_a_cell_passes_only_inside_every_budget(self) -> None:
        self.assertTrue(perf.judge(10_000, 10, [_trial(100.0)], True)["passed"])
        self.assertFalse(perf.judge(10_000, 10, [_trial(2500.0)], True)["passed"])
        self.assertFalse(perf.judge(10_000, 10, [_trial(10.0, lost=1)], True)["passed"])
        self.assertFalse(perf.judge(10_000, 50, [_trial(10.0, ops=5.0)], True)["passed"])

    def test_an_unregistered_size_or_profile_is_judged_against_nothing(self) -> None:
        self.assertIsNone(perf.judge(2_000, 10, [_trial(1.0)], True)["passed"])
        self.assertIsNone(perf.judge(10_000, 10, [_trial(1.0)], False)["passed"])


class Growth(unittest.TestCase):
    def test_a_size_is_an_exact_total_and_the_cap_sits_above_it(self) -> None:
        import os
        import random
        import tempfile

        from memorygovfabric import MemoryFabric

        with tempfile.TemporaryDirectory() as tmp:
            db = os.path.join(tmp, "s.db")
            f = MemoryFabric(db, auto_activate=True)
            for i in range(7):
                f.remember("ag", f"extra note {i}", scope="team")
            f.close()
            built = perf.grow(db, 0, 40, random.Random(0))
            self.assertEqual(built["records_written"], 33)
            f = MemoryFabric(db)
            self.assertEqual(len(f.state.memories), 40)
            f.close()
        self.assertGreater(perf.headroom(1_000_000), 1_000_000)


class Smoke(unittest.TestCase):
    def test_a_small_run_reports_every_measure(self) -> None:
        out = perf.run((300,), (1, 3), 1)
        row = out["sizes"][0]
        self.assertGreater(row["disk_bytes_per_record"], 0)
        self.assertIsNotNone(row["recovery"]["recovery_s"])
        self.assertEqual([c["clients"] for c in row["cells"]], [1, 3])
        for cell in row["cells"]:
            self.assertEqual(cell["lost"], 0)
            self.assertIsNone(cell["passed"])
            self.assertIn("p99", cell["latency_ms"]["recall"])


if __name__ == "__main__":
    unittest.main()
