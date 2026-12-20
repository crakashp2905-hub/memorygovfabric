"""consensus.support reads its candidates from the claim index; it must agree with a full scan."""

from __future__ import annotations

import os
import random
import tempfile
import unittest

from memorygovfabric import MemoryFabric
from memorygovfabric.conflicts import claim
from memorygovfabric.consensus import _candidates, support


class _Scan:
    """The same store seen without a log, so `support` takes the full-scan path."""

    def __init__(self, fabric: MemoryFabric) -> None:
        self.state = fabric.state
        self._f = fabric

    def source_root(self, mid: str) -> str:
        return self._f.source_root(mid)


def _view(s) -> list:
    return [(v.value, v.memories, v.agents, v.independent_sources) for v in s.values]


class IndexedSupportMatchesTheScan(unittest.TestCase):
    def setUp(self) -> None:
        self.dir = tempfile.TemporaryDirectory()
        self.db = os.path.join(self.dir.name, "s.db")
        self.fabric = MemoryFabric(self.db, auto_activate=True)

    def tearDown(self) -> None:
        self.fabric.close()
        self.dir.cleanup()

    def check(self, texts: list[str]) -> None:
        for text in texts:
            for tenant in (None, "tn_default", "tn_other"):
                self.assertEqual(_view(support(self.fabric, text, tenant_id=tenant)),
                                 _view(support(_Scan(self.fabric), text, tenant_id=tenant)),
                                 (text, tenant))  # type: ignore[arg-type]

    def test_through_writes_revisions_erasure_and_another_process(self) -> None:
        rng = random.Random(3)
        units = [f"P-{n}" for n in range(6)]
        ids = []
        for i in range(120):
            unit = rng.choice(units)
            ids.append(self.fabric.remember(
                f"ag{i % 5}", f"Pump {unit} runs at {rng.choice((40, 55, 70))} C on line 2.",
                scope="team", tenant_id=rng.choice(("tn_default", "tn_other"))))
        queries = [f"Pump {u} runs at 55 C." for u in units] + ["no identifier here"]
        self.check(queries)
        found = [q for q in queries if support(self.fabric, q).values]
        self.assertGreaterEqual(len(found), 5)  # the comparison is not vacuous
        for mid in rng.sample(ids, 10):
            self.fabric.revise(mid, f"Pump {rng.choice(units)} runs at 99 C on line 2.",
                               "ops", "re-measured")
        for mid in rng.sample(ids, 3):
            self.fabric.erase_content(mid, "subject request")
        for mid in rng.sample(ids, 5):
            self.fabric.forget(mid, "wrong")
        self.check(queries + [f"Pump {u} runs at 99 C." for u in units])
        other = MemoryFabric(self.db, auto_activate=True)
        try:
            other.remember("ag9", "Pump P-1 runs at 55 C on line 2.", scope="team")
        finally:
            other.close()
        self.fabric.refresh()
        self.check(queries)

    def test_a_claim_without_identifiers_has_no_candidates(self) -> None:
        self.fabric.remember("ag", "the pump runs warm", scope="team")
        self.assertEqual(_candidates(self.fabric, claim("the pump runs warm")), [])


if __name__ == "__main__":
    unittest.main()
