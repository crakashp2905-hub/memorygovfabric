"""Top-k pruning in LexicalIndex.search returns exactly what a full scan does."""

from __future__ import annotations

import heapq
import math
import random
import unittest

from memorygovfabric.vectors import UBIQUITOUS_MIN_DOCS, UBIQUITOUS_SHARE, LexicalIndex


def brute(index: LexicalIndex, query: str, k: int, allowed=None, floor=0.0):
    q = set(index._tokens(query))
    w = index._idf()
    n = len(index._terms)
    cap = UBIQUITOUS_SHARE * n if n >= UBIQUITOUS_MIN_DOCS else float("inf")
    informative = {t for t in q if len(index._postings.get(t, ())) <= cap} or q
    out = []
    for key, terms in index._terms.items():
        if allowed is not None and key not in allowed or not terms:
            continue
        if not terms & informative:
            continue
        s = sum(w.get(t, 0.0) for t in terms & q) / math.sqrt(len(terms))
        if s > floor:
            out.append((key, s))
    return heapq.nsmallest(k, out, key=lambda p: (-p[1], p[0]))


class TestPruning(unittest.TestCase):
    def test_matches_a_full_scan_in_large_stores_too(self):
        from unittest import mock

        with mock.patch("memorygovfabric.vectors.UBIQUITOUS_MIN_DOCS", 20), \
                mock.patch(f"{__name__}.UBIQUITOUS_MIN_DOCS", 20):
            self.test_matches_a_full_scan()

    def test_matches_a_full_scan(self):
        for seed in range(25):
            rng = random.Random(seed)
            vocab = [f"w{i}" for i in range(rng.randrange(5, 60))]
            common = vocab[:3]
            index = LexicalIndex()
            for d in range(rng.randrange(20, 400)):
                words = common + rng.sample(vocab, rng.randrange(1, min(12, len(vocab))))
                index.add(f"d{d:04d}", " ".join(words))
            for d in rng.sample(sorted(index._terms), 5):
                index.remove(d)
            keys = sorted(index._terms)
            for _ in range(20):
                query = " ".join(rng.sample(vocab, rng.randrange(1, 6)))
                k = rng.choice((1, 3, 5, 20))
                allowed = set(rng.sample(keys, len(keys) // 2)) if rng.random() < 0.3 else None
                self.assertEqual(index.search(query, k=k, restrict_to=allowed, min_relevance=0.0),
                                 brute(index, query, k, allowed), (seed, query, k))

    def test_the_shortest_first_scan_matches_a_full_scan(self):
        from unittest import mock

        for threshold in (0, 4):
            with self.subTest(threshold=threshold), \
                    mock.patch("memorygovfabric.vectors.SORTED_POSTING_MIN", threshold):
                self.test_matches_a_full_scan()
                self.test_matches_a_full_scan_in_large_stores_too()

    def test_sorted_postings_follow_writes(self):
        from unittest import mock

        with mock.patch("memorygovfabric.vectors.SORTED_POSTING_MIN", 2):
            for seed in range(20):
                rng = random.Random(1000 + seed)
                vocab = [f"w{i}" for i in range(30)]
                index = LexicalIndex()

                def write(d: int) -> None:
                    index.add(f"d{d:03d}", " ".join(rng.sample(vocab, rng.randrange(1, 10))))

                for d in range(150):
                    write(d)
                for step in range(120):
                    query = " ".join(rng.sample(vocab, rng.randrange(1, 4)))
                    k = rng.choice((1, 3, 5))
                    self.assertEqual(index.search(query, k=k, min_relevance=0.0),
                                     brute(index, query, k), (seed, step))
                    roll = rng.random()
                    if roll < 0.4:
                        write(rng.randrange(200))  # new, or re-added at another length
                    elif roll < 0.7 and index._terms:
                        index.remove(rng.choice(sorted(index._terms)))
                # Every kept list is exactly the sorted posting it stands for.
                for term, ordered in index._sorted.items():
                    self.assertEqual(ordered, sorted((len(index._terms[key]), key)
                                                     for key in index._postings[term]))

    def test_a_large_common_term_stops_early(self):
        index = LexicalIndex()
        for i in range(3000):
            # Ten documents are shorter than the rest; with k=5 only they and
            # no longer document can be in the top five.
            extra = "" if i % 300 == 0 else f" visit v{i} reading r{i}"
            index.add(f"m{i:04d}", f"pump seal site{i % 7}{extra}")
        scored: list[str] = []
        real = index._terms.__class__.__getitem__

        class Counting(dict):
            def __getitem__(self, key):
                scored.append(key)
                return real(self, key)

        hits = index.search("pump seal", k=5)
        self.assertEqual(hits, brute(index, "pump seal", 5))
        index._terms = Counting(index._terms)
        self.assertEqual(index.search("pump seal", k=5), hits)
        self.assertLess(len(scored), 100)

    def test_a_score_equal_to_the_bound_is_kept(self):
        # Found by test_sorted_postings_follow_writes: the bound was summed by
        # subtraction, came out a rounding error below a tying document's
        # score, and the strict comparison cut that document.
        bad = []
        for seed in range(300):
            rng = random.Random(seed)
            vocab = [f"w{i}" for i in range(30)]
            index = LexicalIndex()
            for d in range(150):
                index.add(f"d{d:03d}", " ".join(rng.sample(vocab, rng.randrange(1, 10))))
            for _ in range(50):
                query = " ".join(rng.sample(vocab, rng.randrange(1, 4)))
                k = rng.choice((1, 3, 5))
                if index.search(query, k=k, min_relevance=0.0) != brute(index, query, k):
                    bad.append((seed, query, k))
        self.assertEqual(bad, [])

    def test_common_words_do_not_scan_the_store(self):
        index = LexicalIndex()
        for i in range(5000):
            index.add(f"m{i}", f"pump relief pressure unit u{i} site s{i % 40}")
        hits = index.search("pump relief pressure u4321", k=20)
        self.assertEqual(hits, [("m4321", hits[0][1])])
        self.assertEqual(len(index.search("pump relief", k=5)), 5)


if __name__ == "__main__":
    unittest.main()
