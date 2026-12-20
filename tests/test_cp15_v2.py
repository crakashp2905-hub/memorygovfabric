"""CP15 v2 harness: generator invariants, scoring, and registration/code agreement."""

from __future__ import annotations

import unittest
from pathlib import Path

from experiments import cp15_v2 as v2

ROOT = Path(__file__).resolve().parents[1]
REG = ROOT / "research/prereg/cp15-v2-lineage-free.md"


class Registration(unittest.TestCase):
    def test_the_registration_and_the_code_agree(self) -> None:
        text = REG.read_text(encoding="utf-8")
        for kind, share in v2.MIX:
            self.assertIn(f"| {kind} | {round(share * 100)}% |", text)
        self.assertEqual(v2.DEV_SEEDS, tuple(range(20262001, 20262006)))
        self.assertEqual(v2.HELDOUT_SEEDS, tuple(range(20262101, 20262111)))
        self.assertIn("seeds 20262001-20262005, 200 episodes", text)
        self.assertIn("seeds 20262101-20262110, 200 episodes", text)
        self.assertEqual(v2.EPISODES, 200)
        for needle in ("within 0.005", "H < 0.02", "10,000 resamples", "seed 7"):
            self.assertIn(needle, text)


class Generator(unittest.TestCase):
    def setUp(self) -> None:
        self.eps = v2.make_episodes(1, n=200)

    def test_deterministic_and_the_mix_is_as_registered(self) -> None:
        again = v2.make_episodes(1, n=200)
        self.assertEqual([(e.kind, e.query, e.truth) for e in self.eps],
                         [(e.kind, e.query, e.truth) for e in again])
        for kind, share in v2.MIX:
            self.assertEqual(sum(e.kind == kind for e in self.eps), round(share * 200))

    def test_records_stay_within_their_entity(self) -> None:
        for e in self.eps:
            for st in e.steps:
                if st.record is not None:
                    self.assertEqual(st.record.entity, e.entity)
                    self.assertEqual(v2.norm_ident(st.record.text), v2.norm_ident(e.query))

    def test_stale_copies_match_the_query_at_least_as_well_as_the_replacement(self) -> None:
        """The registered phrasing rule: relevance cannot do the arms' work for them."""
        for e in self.eps:
            texts = [st.record.text for st in e.steps if st.record is not None]
            q = v2.tokens(e.query)
            overlap = [len(q & v2.tokens(t)) for t in texts]
            if e.kind in ("corrected", "restated", "reingested", "stale_read"):
                replacement = overlap[-1]
                self.assertGreaterEqual(overlap[0], replacement)
                self.assertGreater(replacement, overlap[1])  # beats the distractor

    def test_the_hyphenated_identifier_is_one_token(self) -> None:
        self.assertIn("p7", v2.tokens("pump P-7"))
        self.assertIn("gold12", v2.tokens("plan GOLD-12"))
        self.assertEqual(v2.norm_ident("P-7 and Gold12"), {"p7", "gold12"})


class Scoring(unittest.TestCase):
    def test_oracle_is_perfect_and_vector_is_not(self) -> None:
        eps = v2.make_episodes(3, n=60)
        oracle = v2.means(v2.summarise([v2.run_plain("oracle", eps)]))
        vector = v2.means(v2.summarise([v2.run_plain("vector", eps)]))
        self.assertEqual(oracle["correct"], 1.0)
        self.assertLess(vector["correct"], oracle["correct"])

    def test_paired_ci_brackets_the_mean(self) -> None:
        d, lo, hi = v2.paired_ci([0.5, 0.6, 0.7], [0.4, 0.4, 0.4], seed=7, reps=500)
        self.assertAlmostEqual(d, 0.2)
        self.assertLessEqual(lo, d)
        self.assertGreaterEqual(hi, d)

    def test_the_fabric_arm_runs_end_to_end(self) -> None:
        rows, extra = v2.run_fabric(v2.make_episodes(5, n=20), replay=True)
        self.assertEqual(len(rows), 20)
        self.assertGreater(extra["events"], 0)
        table = v2.means(v2.summarise([rows]))
        self.assertGreaterEqual(table["correct"], 0.0)


class Containment(unittest.TestCase):
    def test_uses_the_dev_seeds_only_and_measures_every_withdrawal(self) -> None:
        from experiments import cp15_v2_containment as c

        self.assertNotIn("HELDOUT", c.__doc__ or "")
        self.assertIn("dev", c.__doc__ or "")
        import inspect
        self.assertIn("DEV_SEEDS", inspect.getsource(c.main))
        self.assertNotIn("HELDOUT_SEEDS", inspect.getsource(c))
        row = c.measure(5)
        expected = sum(st.op == "withdraw" for ep in v2.make_episodes(5) for st in ep.steps)
        self.assertEqual(row["withdrawals"], expected)
        self.assertEqual(row["visible_after"], 0)


if __name__ == "__main__":
    unittest.main()
