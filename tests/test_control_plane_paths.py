"""The path map in docs/CONTROL_PLANE.md §1 matches the code (CP01-04).

Each surface's operations are read from the code, not restated, and compared
with what the document claims. A new operation on any surface fails here until
the map says what enforces it.
"""

from __future__ import annotations

import inspect
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DOC = (ROOT / "docs" / "CONTROL_PLANE.md").read_text(encoding="utf-8")


def _ops(source: str, pattern: str) -> set[str]:
    return set(re.findall(pattern, source))


class Surfaces(unittest.TestCase):
    def test_agent_api_operations(self) -> None:
        from memorygovfabric.agent_api import AgentApi

        ops = _ops(inspect.getsource(AgentApi._handle), r'operation == "([a-z_]+)"')
        self.assertEqual(ops, {"recall", "fetch", "verify", "remember"})
        for op in ops:
            self.assertIn(f"`{op}`", DOC)

    def test_gateway_http_operations_include_no_action(self) -> None:
        from memorygovfabric.gateway.serving import GatewayApi

        ops = _ops(inspect.getsource(GatewayApi._dispatch), r'op == "([a-z_]+)"')
        self.assertEqual(ops, {"write", "update", "correct", "share", "search", "reconcile",
                               "retry", "mode", "coverage", "metrics", "outbox"})
        self.assertFalse({"guard_action", "authorize_action"} & ops)
        for op in ops:
            self.assertIn(f"`{op}`", DOC)

    def test_gateway_mcp_tools_include_no_action(self) -> None:
        from memorygovfabric.gateway.serving import GATEWAY_TOOLS

        names = {t["name"] for t in GATEWAY_TOOLS}
        self.assertFalse(any("action" in n for n in names), names)

    def test_memory_mcp_tools_include_no_action(self) -> None:
        from memorygovfabric.mcp.tools import TOOLS

        names = {t["name"] for t in TOOLS}
        self.assertFalse(any("action" in n or "authorize" in n for n in names), names)
        for name in ("memory_recall", "memory_remember", "memory_challenge", "memory_retract"):
            self.assertIn(name, names)
            self.assertIn(f"`{name}`", DOC)

    def test_dashboard_refuses_every_mutating_method(self) -> None:
        from memorygovfabric.observability import server

        handler = next(c for _, c in inspect.getmembers(server, inspect.isclass)
                       if hasattr(c, "_refuse_write"))
        for method in ("do_POST", "do_PUT", "do_PATCH", "do_DELETE"):
            self.assertIs(getattr(handler, method), handler._refuse_write, method)

    def test_federation_endpoints(self) -> None:
        from memorygovfabric import transport

        paths = _ops(inspect.getsource(transport), r'"(/federation/[a-z]+)"')
        self.assertEqual(paths, {"/federation/offer", "/federation/notice",
                                 "/federation/retraction", "/federation/reconcile",
                                 "/federation/health"})
        for path in paths:
            last = path.rsplit("/", 1)[-1]
            self.assertTrue(f"`{path}`" in DOC or f"`/{last}`" in DOC, path)

    def test_every_module_the_map_names_exists(self) -> None:
        named = set(re.findall(r"`((?:[a-z_]+/)?[a-z_]+\.py)`", DOC.split("## 2.")[0]))
        named = {n for n in named if not n.startswith("tests/")}
        self.assertGreater(len(named), 15)
        src = ROOT / "src" / "memorygovfabric"
        for name in sorted(named):
            with self.subTest(module=name):
                self.assertTrue((src / name).exists() or any(src.glob(f"*/{name}")), name)


class ActivePackages(unittest.TestCase):
    def test_active_docs_do_not_point_into_the_archived_package(self) -> None:
        for doc in sorted((ROOT / "docs").glob("*.md")):
            if doc.name.startswith("RELEASE_NOTES_"):
                continue
            text = doc.read_text(encoding="utf-8")
            with self.subTest(doc=doc.name):
                self.assertNotIn("memory_fabric_neural", text)

    def test_the_wheel_ships_only_the_product(self) -> None:
        import tomllib

        config = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
        find = config["tool"]["setuptools"]["packages"]["find"]
        self.assertEqual(find["where"], ["src"])
        self.assertEqual(find["include"], ["memorygovfabric", "memorygovfabric.*"])
        self.assertFalse((ROOT / "src" / "memory_fabric_neural").exists())


if __name__ == "__main__":
    unittest.main()
