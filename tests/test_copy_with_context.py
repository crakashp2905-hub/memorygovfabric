"""A re-ingested copy is recognised when the memories carry context, live and after replay."""

from __future__ import annotations

import os
import tempfile
import unittest

from memorygovfabric import MemoryFabric
from memorygovfabric.model import WithdrawalBasis

ORIGINAL = "Refunds on plan GOLD-35 are accepted within 14 days."
COPY = ORIGINAL + " Filed from the shared drive."


class CopyWithContext(unittest.TestCase):
    def test_context_does_not_hide_a_copy(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db = os.path.join(tmp, "s.db")
            f = MemoryFabric(db, auto_activate=True)
            a = f.remember("w0", ORIGINAL, scope="team", context={"entity": "gold35"})
            c = f.remember("w2", COPY, scope="team", context={"entity": "gold35"})
            self.assertEqual(f.state.copy_of.get(c), a)
            f.quarantine(a, reason="wrong", actor="op", basis=WithdrawalBasis.CONTRADICTED)
            self.assertNotEqual(f.state.memories[c].lifecycle_state.value, "active")
            f.close()
            # Rebuilt from the log, the index still recognises a later copy.
            g = MemoryFabric(db, auto_activate=True)
            try:
                d = g.remember("w1", COPY + " Again.", scope="team",
                               context={"entity": "gold35", "source": "drive"})
                self.assertIn(g.state.copy_of.get(d), {a, c})
            finally:
                g.close()

    def test_a_secret_in_a_superset_copy_does_not_withdraw_the_original(self) -> None:
        f = MemoryFabric(":memory:", auto_activate=True)
        try:
            a = f.remember("w0", ORIGINAL, scope="team")
            noted = f.remember("w1", ORIGINAL + " Escalation code 4417 for the desk.",
                               scope="team")
            self.assertEqual(f.state.copy_of.get(noted), a)
            contested = f.quarantine(noted, reason="credential", actor="op",
                                     basis=WithdrawalBasis.SENSITIVE_DATA)
            self.assertNotIn(a, contested or [])
            self.assertEqual(f.state.memories[a].lifecycle_state.value, "active")
        finally:
            f.close()

    def test_a_contradicted_copy_still_withdraws_the_original(self) -> None:
        f = MemoryFabric(":memory:", auto_activate=True)
        try:
            a = f.remember("w0", ORIGINAL, scope="team")
            c = f.remember("w2", COPY, scope="team")
            f.quarantine(c, reason="wrong", actor="op", basis=WithdrawalBasis.CONTRADICTED)
            self.assertEqual(f.state.memories[a].lifecycle_state.value, "contested")
        finally:
            f.close()


if __name__ == "__main__":
    unittest.main()
