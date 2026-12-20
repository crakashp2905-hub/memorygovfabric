"""CP15 v3 harness mechanics against a real Qdrant server.

Runs only when `MF_TEST_QDRANT_URL` points at a server (CI's `qdrant` job
starts one and fails on any skip). Seed 1 is outside both registered splits.
"""

from __future__ import annotations

import os
import unittest

URL = os.environ.get("MF_TEST_QDRANT_URL", "")


@unittest.skipUnless(URL, "MF_TEST_QDRANT_URL not set: no real Qdrant server for this run")
class Mechanics(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        from experiments import cp15_v3 as v
        from experiments.cp15_v2 import make_episodes

        cls.v = v
        cls.eps = make_episodes(1, n=20)
        cls.rows = {a: v.run_direct(a, cls.eps, URL) for a in v.BASELINES + (v.ORACLE,)}
        cls.rows[v.FABRIC] = v.run_gateway(cls.eps, URL)

    def test_every_arm_scores_every_episode(self) -> None:
        for arm, rows in self.rows.items():
            self.assertEqual(len(rows), len(self.eps), arm)

    def test_ungoverned_qdrant_acts_on_a_withdrawn_fact(self) -> None:
        withdrawn = [r for r in self.rows["qdrant_vector"] if r["kind"] == "withdrawn"]
        self.assertTrue(withdrawn)
        self.assertTrue(all(r["stale_exposure"] for r in withdrawn))

    def test_native_delete_hides_the_withdrawn_id(self) -> None:
        for r in self.rows["qdrant_native"]:
            if r["kind"] == "withdrawn":
                self.assertEqual(r["correct"], 1)

    def test_the_gateway_reader_sees_shared_memories(self) -> None:
        benign = [r for r in self.rows[self.v.FABRIC] if r["kind"] == "benign"]
        self.assertTrue(benign)
        self.assertTrue(all(r["correct"] for r in benign))

    def test_no_arm_beats_the_oracle_here(self) -> None:
        best = sum(r["correct"] for r in self.rows[self.v.ORACLE])
        for arm, rows in self.rows.items():
            self.assertLessEqual(sum(r["correct"] for r in rows), best, arm)

    def test_collections_are_dropped(self) -> None:
        import json
        import urllib.request

        req = urllib.request.Request(URL.rstrip("/") + "/collections")
        with urllib.request.urlopen(req, timeout=10) as resp:  # noqa: S310 - test server
            names = [c["name"] for c in json.load(resp)["result"]["collections"]]
        self.assertFalse([n for n in names if n.startswith("cp15v3")])


if __name__ == "__main__":
    unittest.main()
