"""Dashboard roles are enforced by the server, not by the browser (CP13-07).

A named operator given a role answers only on the routes that role's tabs
use; everything else is a 403 from the server, whatever the page shows. The
role tables are checked against the page's own code, so a tab cannot call a
route its role is refused, and the page's view selector cannot drift from
what the server enforces.
"""

from __future__ import annotations

import json
import re
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path

from memorygovfabric import MemoryFabric
from memorygovfabric.observability.auth import (AuthConfig, InsecureConfiguration,
                                              load_operator_file, load_operators)
from memorygovfabric.observability.roles import (COMMON, ROLE_TABS, ROLES, TAB_ROUTES,
                                               allowed_routes, permits)
from memorygovfabric.observability.server import build_server

PAGE = (Path(__file__).resolve().parents[1] / "src" / "memorygovfabric" / "observability"
        / "static" / "dashboard.html").read_text(encoding="utf-8")
TOKENS = {name: name[0] * 40 for name in ("ivy", "rex", "sec", "dev", "ops")}


def _functions(js: str) -> dict[str, str]:
    out = {}
    for m in re.finditer(r"(?:async\s+)?function\s+(\w+)\s*\(", js):
        start, depth = js.index("{", m.end()), 0
        for i in range(start, len(js)):
            depth += {"{": 1, "}": -1}.get(js[i], 0)
            if depth == 0:
                out[m.group(1)] = js[start:i]
                break
    return out


FUNCS = _functions(PAGE)


def _routes(name: str, seen: set[str] | None = None) -> set[str]:
    seen = set() if seen is None else seen
    if name in seen or name not in FUNCS:
        return set()
    seen.add(name)
    body = FUNCS[name]
    out = set(re.findall(r'["`]/api/([a-z_-]+)', body))
    for callee in set(re.findall(r"\b(\w+)\s*\(", body)):
        out |= _routes(callee, seen)
    return out


class TheTablesMatchThePage(unittest.TestCase):
    def test_role_tabs_are_the_pages_role_tabs(self) -> None:
        block = re.search(r"const ROLE_TABS = \{(.*?)\n\};", PAGE, flags=re.S)
        assert block is not None
        for role, tabs in ROLE_TABS.items():
            with self.subTest(role=role):
                m = re.search(rf"{role}: \[([^\]]*)\]", block.group(1))
                assert m is not None
                self.assertEqual(tuple(re.findall(r'"([a-z-]+)"', m.group(1))), tabs)

    def test_each_tab_calls_only_the_routes_recorded_for_it(self) -> None:
        loaders = dict(re.findall(r'^\s+"?([a-z-]+)"?: (load\w+),', PAGE, flags=re.M))
        loaders.update({"graph": "loadGraph", "audit": "loadAudit"})
        for tab, fn in loaders.items():
            with self.subTest(tab=tab):
                called = _routes(fn) | (_routes("loadAgentMap") if tab == "graph" else set())
                self.assertLessEqual(called, TAB_ROUTES[tab] | COMMON)

    def test_no_role_is_refused_a_route_its_tabs_call(self) -> None:
        loaders = dict(re.findall(r'^\s+"?([a-z-]+)"?: (load\w+),', PAGE, flags=re.M))
        for role, tabs in ROLE_TABS.items():
            allowed = allowed_routes(role)
            assert allowed is not None
            for tab in tabs:
                with self.subTest(role=role, tab=tab):
                    self.assertLessEqual(_routes(loaders.get(tab, "")), allowed)

    def test_permits(self) -> None:
        self.assertTrue(permits(None, "/api/audit"))
        self.assertTrue(permits("developer", "/api/audit"))
        self.assertFalse(permits("individual", "/api/audit"))
        self.assertFalse(permits("individual", "/api/posture"))
        self.assertTrue(permits("individual", "/api/memories/abc"))
        self.assertTrue(permits("security", "/api/posture"))
        self.assertTrue(permits("individual", "/"))
        self.assertFalse(permits("individual", "/metrics"))
        self.assertTrue(permits("security", "/metrics"))
        with self.assertRaises(ValueError):
            allowed_routes("admin")


class TheOperatorsFile(unittest.TestCase):
    def write(self, text: str) -> str:
        handle = tempfile.NamedTemporaryFile("w", suffix=".ops", delete=False)
        self.addCleanup(Path(handle.name).unlink)
        handle.write(text)
        handle.close()
        return handle.name

    def test_a_role_suffix_is_read_and_optional(self) -> None:
        path = self.write(f"ivy:{TOKENS['ivy']}:individual\nops:{TOKENS['ops']}\n")
        operators, roles = load_operator_file(path)
        self.assertEqual(operators, {"ivy": TOKENS["ivy"], "ops": TOKENS["ops"]})
        self.assertEqual(roles, {"ivy": "individual"})
        self.assertEqual(load_operators(path), operators)

    def test_an_unknown_role_is_refused(self) -> None:
        with self.assertRaisesRegex(InsecureConfiguration, "unknown role"):
            load_operator_file(self.write(f"ivy:{TOKENS['ivy']}:admin\n"))

    def test_every_role_is_accepted(self) -> None:
        lines = "".join(f"u{i}:{chr(97 + i) * 40}:{r}\n" for i, r in enumerate(ROLES))
        self.assertEqual(sorted(load_operator_file(self.write(lines))[1].values()),
                         sorted(ROLES))


class TheServerEnforcesIt(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.fabric = MemoryFabric(auto_activate=True, seed=1)
        cls.mid = cls.fabric.remember("agent-a", "A memory worth protecting.")
        auth = AuthConfig(token=None, operators=dict(TOKENS),
                          roles={"ivy": "individual", "rex": "reviewer", "sec": "security",
                                 "dev": "developer"})
        cls.server = build_server(cls.fabric, host="127.0.0.1", port=0, quiet=True, auth=auth)
        cls.port = cls.server.server_address[1]
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls) -> None:
        cls.server.shutdown()
        cls.server.server_close()
        cls.fabric.close()

    def get(self, who: str, path: str) -> tuple[int, dict]:
        req = urllib.request.Request(f"http://127.0.0.1:{self.port}{path}",
                                     headers={"Authorization": f"Bearer {TOKENS[who]}"})
        try:
            with urllib.request.urlopen(req, timeout=10) as res:
                raw = res.read()
                return res.status, json.loads(raw) if raw.startswith(b"{") else {}
        except urllib.error.HTTPError as exc:
            return exc.code, json.loads(exc.read() or b"{}")

    def test_a_route_outside_the_role_is_refused_by_the_server(self) -> None:
        for who, path in (("ivy", "/api/posture"), ("ivy", "/api/audit"),
                          ("rex", "/api/gateway"), ("ivy", "/metrics"), ("sec", "/api/user-catalog")):
            with self.subTest(who=who, path=path):
                status, body = self.get(who, path)
                self.assertEqual(status, 403)
                self.assertNotIn(self.mid, json.dumps(body))

    def test_routes_inside_the_role_answer(self) -> None:
        for who, path in (("ivy", "/api/agents"), ("ivy", f"/api/memories/{self.mid}"),
                          ("rex", "/api/review"), ("sec", "/api/posture"), ("sec", "/metrics"),
                          ("dev", "/api/audit"), ("ops", "/api/posture")):
            with self.subTest(who=who, path=path):
                self.assertEqual(self.get(who, path)[0], 200)

    def test_whoami_names_the_role_the_page_follows(self) -> None:
        self.assertEqual(self.get("ivy", "/api/whoami")[1],
                         {"operator": "ivy", "role": "individual",
                          "tabs": list(ROLE_TABS["individual"])})
        self.assertEqual(self.get("ops", "/api/whoami")[1]["role"], None)
        self.assertIn('await api("/api/whoami")', PAGE)
        self.assertIn('$("role-select").disabled = true', PAGE)


if __name__ == "__main__":
    unittest.main()
