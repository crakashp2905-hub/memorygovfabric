"""`MemoryGateway.share`: an administrator widens scope through the firewall."""

from __future__ import annotations

import unittest

from memorygovfabric.fabric import MemoryFabric
from memorygovfabric.gateway import GatewayRefused, LocalSQLiteProvider, MemoryGateway, Mode
from memorygovfabric.gateway.serving import GATEWAY_TOOLS, POST_OPS, GatewayApi
from memorygovfabric.identity import ROLE_OPERATOR

FACT = "The max pressure for pump P7 is 6 bar."


class Share(unittest.TestCase):
    def setUp(self) -> None:
        self.fabric = MemoryFabric(":memory:", auto_activate=True)
        self.addCleanup(self.fabric.close)
        reg = self.fabric.principals
        for who in ("writer", "reader"):
            reg.register(who, b"k" * 32, tenant_id="acme")
        reg.register("op", b"o" * 32, tenant_id="acme", roles=[ROLE_OPERATOR])
        now = self.fabric.now()
        self.writer, self.reader, self.op = (reg.issue(w, now=now)
                                             for w in ("writer", "reader", "op"))
        self.gateway = MemoryGateway(self.fabric, LocalSQLiteProvider())
        self.addCleanup(self.gateway.close)
        self.gateway.set_mode(self.op, Mode.ENFORCE, "test")
        self.mid = self.gateway.write(self.writer, FACT, idempotency_key="a").memory_id
        assert self.mid is not None

    def verdicts(self) -> tuple[list[str], list[str]]:
        found = self.gateway.search(self.reader, "max pressure pump P7")
        return [h.verdict for h in found.hits], [h.detail for h in found.withheld]

    def test_another_agent_reads_it_only_after_it_is_shared(self) -> None:
        self.assertEqual(self.verdicts(), ([], ["not_visible"]))
        out = self.gateway.share(self.op, self.mid, "team", reason="shift handover")
        self.assertEqual((out["scope"], out["decision"]), ("team", "allow"))
        self.assertEqual(self.verdicts(), (["allowed"], []))
        self.assertIn("share", [row["kind"] for row in self.gateway.audit_log()])

    def test_an_agent_cannot_share(self) -> None:
        with self.assertRaises(GatewayRefused) as refused:
            self.gateway.share(self.writer, self.mid, "team", reason="mine")
        self.assertEqual(refused.exception.refusal.code, "permission_denied")
        self.assertEqual(self.fabric.state.memories[self.mid].scope.value, "private")

    def test_federation_without_evidence_is_refused_and_changes_nothing(self) -> None:
        with self.assertRaises(GatewayRefused) as refused:
            self.gateway.share(self.op, self.mid, "federated", reason="publish")
        self.assertEqual(refused.exception.refusal.code, "firewall_refused")
        self.assertEqual(self.fabric.state.memories[self.mid].scope.value, "private")

    def test_an_unknown_scope_is_refused(self) -> None:
        with self.assertRaises(GatewayRefused) as refused:
            self.gateway.share(self.op, self.mid, "everyone", reason="x")
        self.assertEqual(refused.exception.refusal.code, "invalid_scope")

    def test_the_http_route_and_not_an_mcp_tool(self) -> None:
        self.assertIn("share", POST_OPS)
        self.assertNotIn("gateway_share", [t["name"] for t in GATEWAY_TOOLS])
        api = GatewayApi(self.gateway)
        status, out = api.call("share", self.op, {"memory_id": self.mid, "scope": "federated",
                                                  "reason": "x"})
        self.assertEqual((int(status), out["error"]), (409, "firewall_refused"))
        status, out = api.call("share", self.op, {"memory_id": self.mid, "scope": "team",
                                                  "reason": "x"})
        self.assertEqual((int(status), out["scope"]), (200, "team"))


if __name__ == "__main__":
    unittest.main()
