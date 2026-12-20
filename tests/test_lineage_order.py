"""`descendants_in_order`: every premise before what rests on it."""

from __future__ import annotations

import unittest

from memorygovfabric import MemoryFabric


class DependencyOrder(unittest.TestCase):
    def test_a_near_node_waits_for_its_far_premise(self) -> None:
        f = MemoryFabric(":memory:", auto_activate=True)
        self.addCleanup(f.close)
        t = f.remember("a", "root observation for ordering", scope="team")
        m1 = f.derive("a", "first step from the root", parents=[t], scope="team")
        m2 = f.derive("a", "second step from the first", parents=[m1], scope="team")
        near = f.derive("a", "near node resting on root and second", parents=[t, m2],
                        scope="team")
        order = [n.memory_id for n in f.lineage_graph.descendants_in_order(t)]
        self.assertEqual(set(order), {m1, m2, near})
        self.assertLess(order.index(m2), order.index(near))
        self.assertLess(order.index(m1), order.index(m2))
        # Shortest depth would have put `near` (depth 1) before `m2` (depth 2).
        depth = {n.memory_id: n.depth for n in f.lineage_graph.descendants(t)}
        self.assertLess(depth[near], depth[m2])

    def test_same_set_as_descendants_and_deterministic(self) -> None:
        f = MemoryFabric(":memory:", auto_activate=True)
        self.addCleanup(f.close)
        t = f.remember("a", "root for the fan", scope="team")
        kids = [f.derive("a", f"fan child {i} of the root", parents=[t], scope="team")
                for i in range(5)]
        once = [n.memory_id for n in f.lineage_graph.descendants_in_order(t)]
        again = [n.memory_id for n in f.lineage_graph.descendants_in_order(t)]
        self.assertEqual(once, again)
        self.assertEqual(sorted(once), sorted(kids))
        self.assertEqual(f.lineage_graph.descendants_in_order(kids[0]), [])


if __name__ == "__main__":
    unittest.main()
