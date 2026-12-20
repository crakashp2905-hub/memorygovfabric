"""Eligible.count_upto equals min(limit, len) without listing the store."""

from __future__ import annotations

import unittest
from types import SimpleNamespace

from memorygovfabric._fabric.retrieval import Eligible


class CountUpTo(unittest.TestCase):
    def test_it_matches_min_of_limit_and_len_and_stops_early(self) -> None:
        memories = {f"m{i}": SimpleNamespace(id=f"m{i}", n=i) for i in range(100)}
        even = Eligible(memories, (lambda m: m.n % 2 == 0,))  # type: ignore[arg-type]
        for limit in (1, 10, 50, 51, 200):
            self.assertEqual(even.count_upto(limit), min(limit, len(even)))
        seen: list[int] = []

        def watch(m: SimpleNamespace) -> bool:
            seen.append(m.n)
            return True

        Eligible(memories, (watch,)).count_upto(5)  # type: ignore[arg-type]
        self.assertEqual(len(seen), 5)


if __name__ == "__main__":
    unittest.main()
