"""The candidate report keeps collected, passed, skipped and not-run apart."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))

import candidate_report as cr  # noqa: E402


class ParsePytest(unittest.TestCase):
    def test_full_summary_with_subtests(self) -> None:
        log = ("2026-12-20T13:00:00Z ....\n"
               "2026-12-20T13:06:00Z = 3 failed, 4626 passed, 145 skipped, 2 warnings, "
               "4346 subtests passed in 349.83s (0:05:49) =\n")
        c = cr.parse_pytest(log)
        assert c is not None
        self.assertEqual((c["failed"], c["passed"], c["skipped"]), (3, 4626, 145))
        self.assertEqual(c["collected"], 3 + 4626 + 145)
        self.assertEqual(c["subtests_passed"], 4346)

    def test_errors_and_deselected_are_counted_separately(self) -> None:
        c = cr.parse_pytest("== 10 passed, 2 deselected, 1 error in 0.5s ==")
        assert c is not None
        self.assertEqual((c["passed"], c["deselected"], c["errors"]), (10, 2, 1))
        self.assertEqual(c["collected"], 13)

    def test_a_log_without_pytest_is_not_guessed(self) -> None:
        self.assertIsNone(cr.parse_pytest("All checks passed!\nSuccess: no issues found"))
        self.assertIsNone(cr.parse_pytest("Successfully built memorygovfabric-0.21.0.tar.gz"))

    def test_the_last_summary_wins(self) -> None:
        c = cr.parse_pytest("== 1 passed in 0.1s ==\n== 5 passed, 1 skipped in 2.0s ==")
        assert c is not None
        self.assertEqual((c["passed"], c["skipped"]), (5, 1))


class ParseUnittest(unittest.TestCase):
    def test_runs_are_summed_and_kinds_kept_apart(self) -> None:
        log = ("2026-12-20T13:47:27.29Z Ran 3 tests in 0.037s\n"
               "2026-12-20T13:47:27.29Z OK\n"
               "2026-12-20T13:58:57.18Z Ran 40 tests in 10.6s\n"
               "2026-12-20T13:58:57.18Z FAILED (failures=1, errors=2, skipped=5)\n")
        c = cr.parse_unittest(log)
        assert c is not None
        self.assertEqual(c["unittest_runs"], 2)
        self.assertEqual((c["passed"], c["failed"], c["errors"], c["skipped"]), (35, 1, 2, 5))
        self.assertEqual(c["collected"], 43)

    def test_no_run_means_none(self) -> None:
        self.assertIsNone(cr.parse_unittest("OK\nall good"))


class Summarise(unittest.TestCase):
    def test_gates_that_did_not_run_are_named_not_counted_as_passed(self) -> None:
        jobs = [{"name": "test", "conclusion": "success", "pytest": {"passed": 1}},
                {"name": "lint", "conclusion": "success", "pytest": None},
                {"name": "pg", "conclusion": "skipped", "pytest": None},
                {"name": "mac", "conclusion": "failure", "pytest": {"passed": 0}}]
        r = cr.summarise("a" * 40, jobs)
        self.assertEqual(r["gates_passed"], 2)
        self.assertEqual(r["gates_failed"], ["mac"])
        self.assertEqual(r["gates_not_run"], ["pg"])
        self.assertEqual(r["jobs_without_pytest"], ["lint"])
        self.assertFalse(r["all_gates_passed"])
        self.assertIn("| pg | skipped |", cr.markdown(r))


if __name__ == "__main__":
    unittest.main()
