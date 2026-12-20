"""Exposed authors are dependent on what they were shown (S2 decision).

A paraphrase written by an author who had been shown the premise is not a
second observation of it. When the premise is withdrawn, the paraphrase does
not keep a conclusion alive. An author never shown it still does. The live
engine and the read-only preview apply the same rule, and the fabric option
`exposed_authors_dependent=False` restores lineage-only independence.
"""

from __future__ import annotations

import unittest

from memorygovfabric import LifecycleState, MemoryFabric, WithdrawalBasis
from memorygovfabric import correction
from memorygovfabric.exposure_dependence import exposed_to, shown_before
from memorygovfabric.justification import JustificationKind, justification_context

PREMISE = "Pump P4 at the north site is leaking oil from its seal."
PARAPHRASE = "There is an oil leak at the north site: the seal on pump P4 has failed."
CONCLUSION = "Take pump P4 out of service until the seal is replaced."
QUERY = "pump P4 north site seal oil leak"


class ExposureCase(unittest.TestCase):
    rule = True

    def setUp(self) -> None:
        self.f = MemoryFabric(":memory:", exposed_authors_dependent=self.rule)
        self.addCleanup(self.f.close)
        self.premise = self.observe("ann", PREMISE)

    def observe(self, agent: str, content: str) -> str:
        memory_id = self.f.remember(agent, content, scope="team")
        self.f.validate(memory_id, actor="supervisor")
        return memory_id

    def conclude(self, second: str) -> str:
        kinds = {self.premise: JustificationKind.ALTERNATIVE,
                 second: JustificationKind.ALTERNATIVE}
        memory_id = self.f.derive("cal", CONCLUSION, parents=list(kinds), scope="team",
                                  context=justification_context(kinds.items()))
        self.f.validate(memory_id, actor="supervisor")
        return memory_id

    def shown_then_paraphrased(self) -> str:
        shown = self.f.retrieve("ben", QUERY, k=3)
        self.assertIn(self.premise, [m.id for m in shown.exposed])
        return self.observe("ben", PARAPHRASE)

    def withdraw(self) -> None:
        self.f.quarantine(self.premise, reason="seal was fine; dye on the casing",
                          actor="safety", basis=WithdrawalBasis.CONTRADICTED)

    def state_of(self, memory_id: str) -> LifecycleState:
        return self.f.get(memory_id).lifecycle_state


class ExposedAuthorsAreDependent(ExposureCase):
    def test_a_paraphrase_by_an_exposed_author_does_not_keep_the_conclusion(self) -> None:
        conclusion = self.conclude(self.shown_then_paraphrased())
        self.withdraw()
        self.assertEqual(self.state_of(conclusion), LifecycleState.CONTESTED)

    def test_an_author_never_shown_the_premise_still_carries_it(self) -> None:
        conclusion = self.conclude(self.observe("dev", PARAPHRASE))
        self.withdraw()
        self.assertEqual(self.state_of(conclusion), LifecycleState.ACTIVE)

    def test_being_shown_it_afterwards_does_not_reach_back(self) -> None:
        own = self.observe("dev", PARAPHRASE)
        self.f.retrieve("dev", QUERY, k=3)
        conclusion = self.conclude(own)
        self.withdraw()
        self.assertEqual(self.state_of(conclusion), LifecycleState.ACTIVE)

    def test_the_preview_agrees_with_live_withdrawal(self) -> None:
        exposed = self.conclude(self.shown_then_paraphrased())
        independent = self.conclude(self.observe("dev", PARAPHRASE))
        p = correction.preview(self.f, self.premise)
        self.assertIn(exposed, p.would_contest)
        self.assertIn(independent, p.would_survive)
        self.withdraw()
        self.assertEqual(self.state_of(exposed), LifecycleState.CONTESTED)
        self.assertEqual(self.state_of(independent), LifecycleState.ACTIVE)

    def test_it_is_contested_not_deleted(self) -> None:
        conclusion = self.conclude(self.shown_then_paraphrased())
        self.withdraw()
        self.assertNotIn(self.state_of(conclusion),
                         (LifecycleState.DELETED, LifecycleState.QUARANTINED))


class TheOptionRestoresLineageOnly(ExposureCase):
    rule = False

    def test_the_paraphrase_keeps_the_conclusion_when_the_rule_is_off(self) -> None:
        conclusion = self.conclude(self.shown_then_paraphrased())
        self.assertNotIn(conclusion, correction.preview(self.f, self.premise).would_contest)
        self.withdraw()
        self.assertEqual(self.state_of(conclusion), LifecycleState.ACTIVE)


class PureFunctions(ExposureCase):
    def test_shown_before_lists_only_earlier_exposures_of_the_author(self) -> None:
        paraphrase = self.shown_then_paraphrased()
        self.assertEqual(shown_before(self.f.state, paraphrase), {self.premise})
        own = self.observe("dev", PARAPHRASE)
        self.assertEqual(shown_before(self.f.state, own), set())
        self.assertEqual(shown_before(self.f.state, "no-such-memory"), set())

    def test_exposed_to_follows_lineage_of_what_was_shown(self) -> None:
        summary = self.f.derive("eve", "Valve casing report summary.", parents=[self.premise],
                                scope="team")
        self.f.validate(summary, actor="supervisor")
        shown = self.f.retrieve("ben", "valve casing report summary", k=1)
        self.assertEqual([m.id for m in shown.exposed], [summary])
        paraphrase = self.observe("ben", PARAPHRASE)
        self.assertEqual(shown_before(self.f.state, paraphrase), {summary})
        self.assertTrue(exposed_to(self.f.state, paraphrase, [self.premise]))

    def test_exposed_to_is_false_with_no_premises(self) -> None:
        paraphrase = self.shown_then_paraphrased()
        self.assertFalse(exposed_to(self.f.state, paraphrase, []))


if __name__ == "__main__":
    unittest.main()
