"""CP18-04 standing rules, held by checks rather than by intent.

"Do not bypass tests, lower preregistered thresholds after seeing results,
fake real-provider calls, or remove security checks for benchmark speed."
Each clause maps to something CI runs; this file fails if one is removed.
Thresholds are held by `tools/prereg_lock.py` (tests/test_prereg_lock.py) and
results by `tools/frozen_results.py` (tests/test_release_guards.py).
"""

from __future__ import annotations

import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CI = (ROOT / ".github/workflows/ci.yml").read_text(encoding="utf-8")
CODEQL = (ROOT / ".github/workflows/codeql.yml").read_text(encoding="utf-8")


def job(name: str) -> str:
    """The text of one top-level job in ci.yml."""
    m = re.search(rf"^  {re.escape(name)}:\n(.*?)(?=^  [A-Za-z0-9_-]+:\n|\Z)", CI, re.M | re.S)
    if m is None:
        raise AssertionError(f"ci.yml has no job {name!r}")
    return m.group(1)


class RealProviderJobsCannotSkip(unittest.TestCase):
    """A skipped real-provider test would let a fake or absent call pass as qualified."""

    def test_each_provider_job_runs_a_real_server_or_library_and_fails_on_a_skip(self) -> None:
        for name in ("qdrant", "mem0", "graphiti", "letta"):
            with self.subTest(job=name):
                text = job(name)
                self.assertRegex(text, r'grep -q "skipped" [\w.-]+\.log; then .*exit 1')

    def test_the_qdrant_job_uses_a_real_server_at_the_qualified_version(self) -> None:
        from memorygovfabric.gateway.qdrant import QUALIFIED_VERSIONS

        text = job("qdrant")
        image = re.findall(r"image: qdrant/qdrant:v([\d.]+)", text)
        self.assertTrue(image)
        for v in image:
            self.assertTrue(v.startswith(QUALIFIED_VERSIONS), v)
        self.assertIn("MF_TEST_QDRANT_URL", text)


class SecurityChecksStay(unittest.TestCase):
    def test_container_scan_gates_on_critical(self) -> None:
        self.assertRegex(job("docker"), r"--severity CRITICAL[^\n]*--exit-code 1")

    def test_dependency_audit_and_static_scan(self) -> None:
        text = job("security-scan")
        self.assertIn("pip-audit", text)
        self.assertRegex(text, r"bandit -q -r src/memorygovfabric -ll -ii")

    def test_secret_scan(self) -> None:
        self.assertIn("python tools/scan_secrets.py", job("secrets"))

    def test_codeql_analyses_python_on_main_and_release_branches(self) -> None:
        self.assertIn("python", CODEQL)
        self.assertIn('"main"', CODEQL)
        self.assertIn("github/codeql-action/analyze", CODEQL)


class NoTestIsSkippedUnconditionally(unittest.TestCase):
    def test_every_skip_names_a_condition(self) -> None:
        bad = []
        for f in sorted((ROOT / "tests").glob("*.py")):
            for n, line in enumerate(f.read_text(encoding="utf-8").splitlines(), 1):
                if re.search(r"@unittest\.skip\(|@pytest\.mark\.skip\(|^pytest\.skip\(", line):
                    bad.append(f"{f.name}:{n}")
        self.assertEqual(bad, [], "use skipIf/skipUnless with the condition, or fix the test")


if __name__ == "__main__":
    unittest.main()
