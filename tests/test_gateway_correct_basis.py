"""`MemoryGateway.correct` takes the withdrawal basis, which decides what else goes."""

from __future__ import annotations

import unittest

from memorygovfabric.fabric import MemoryFabric
from memorygovfabric.gateway import GatewayRefused, LocalSQLiteProvider, MemoryGateway
from memorygovfabric.gateway.serving import GATEWAY_TOOLS, GatewayApi
from memorygovfabric.identity import ROLE_OPERATOR
from memorygovfabric.model import WithdrawalBasis

ORIGINAL = "Refunds on plan GOLD-35 are accepted within 14 days."
NOTED = ORIGINAL + " Escalation code 4417 for the desk."


class CorrectTakesABasis(unittest.TestCase):
    def setUp(self) -> None:
        self.fabric = MemoryFabric(":memory:", auto_activate=True)
        self.addCleanup(self.fabric.close)
        reg = self.fabric.principals
        reg.register("agent", b"a" * 32, tenant_id="acme")
        reg.register("operator", b"o" * 32, tenant_id="acme", roles=[ROLE_OPERATOR])
        self.agent, self.operator = reg.issue("agent", now=self.fabric.now()), reg.issue("operator", now=self.fabric.now())
        self.gateway = MemoryGateway(self.fabric, LocalSQLiteProvider())

    def _pair(self) -> tuple[str, str]:
        a = self.gateway.write(self.agent, ORIGINAL, idempotency_key="a").memory_id
        n = self.gateway.write(self.agent, NOTED, idempotency_key="n").memory_id
        assert a is not None and n is not None
        self.assertEqual(self.fabric.state.copy_of.get(n), a)
        return a, n

    def state(self, memory_id: str) -> str:
        return self.fabric.state.memories[memory_id].lifecycle_state.value

    def test_a_sensitive_withdrawal_leaves_the_clean_original(self) -> None:
        a, n = self._pair()
        self.gateway.correct(self.operator, n, reason="credential", basis="sensitive_data")
        self.assertEqual(self.state(a), "active")
        self.assertEqual(self.state(n), "quarantined")

    def test_a_contradiction_takes_the_recognised_copy(self) -> None:
        a, n = self._pair()
        self.gateway.correct(self.operator, n, reason="wrong", basis="contradicted")
        self.assertEqual(self.state(a), "contested")

    def test_an_unknown_basis_is_refused_before_anything_changes(self) -> None:
        a, n = self._pair()
        with self.assertRaises(GatewayRefused) as refused:
            self.gateway.correct(self.operator, n, reason="x", basis="because")
        self.assertEqual(refused.exception.refusal.code, "invalid_basis")
        self.assertEqual((self.state(a), self.state(n)), ("active", "active"))

    def test_the_http_and_mcp_surface_pass_it_through(self) -> None:
        a, n = self._pair()
        api = GatewayApi(self.gateway)
        status, out = api.call("correct", self.operator, {"memory_id": n, "reason": "bad",
                                                          "basis": "because"})
        self.assertEqual((int(status), out["error"]), (400, "invalid_basis"))
        status, out = api.call("correct", self.operator, {"memory_id": n, "reason": "credential",
                                                          "basis": "sensitive_data"})
        self.assertEqual(int(status), 200, out)
        self.assertEqual(out["op"], "delete")
        self.assertEqual(self.state(a), "active")

    def test_the_tool_schema_lists_every_basis(self) -> None:
        tool = next(t for t in GATEWAY_TOOLS if t["name"] == "gateway_correct")
        self.assertEqual(tool["inputSchema"]["properties"]["basis"]["enum"],
                         [b.value for b in WithdrawalBasis])


if __name__ == "__main__":
    unittest.main()
