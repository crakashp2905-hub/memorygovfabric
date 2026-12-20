"""The product-completion ledger stays valid and refuses statuses its evidence cannot carry."""

from __future__ import annotations

import copy
import importlib.util
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
_spec = importlib.util.spec_from_file_location("completion_ledger", ROOT / "tools" / "completion_ledger.py")
assert _spec and _spec.loader
ledger_tool = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(ledger_tool)


class CompletionLedger(unittest.TestCase):
    def setUp(self) -> None:
        self.spec = ledger_tool.parse_spec()
        self.ledger = ledger_tool.load()

    def test_every_checkbox_has_a_stable_id(self) -> None:
        self.assertEqual(len(self.spec["tasks"]), 175)
        self.assertEqual(self.spec["tasks"]["CP03-01"]["section"], "03")
        self.assertTrue(self.spec["tasks"]["CP03-01"]["text"].startswith("Define adapter read contract"))
        self.assertTrue(self.spec["tasks"]["CP18-06"]["text"].startswith("Produce final release report"))

    def test_the_committed_ledger_is_valid_and_rendered(self) -> None:
        self.assertEqual(ledger_tool.validate(self.ledger, self.spec, history=False), [])
        self.assertEqual(ledger_tool.PAGE.read_text(encoding="utf-8"),
                         ledger_tool.render(self.ledger, self.spec))

    def _errors_for(self, tid: str, **task: object) -> list[str]:
        ledger = copy.deepcopy(self.ledger)
        ledger["tasks"][tid] = {"class": "NEW", **task}
        return ledger_tool.validate(ledger, self.spec, history=False)

    def test_done_needs_evidence_a_test_and_a_commit(self) -> None:
        errors = self._errors_for("CP03-01", status="DONE")
        self.assertTrue(any("names no evidence" in e for e in errors))
        self.assertTrue(any("names no test" in e for e in errors))
        self.assertTrue(any("verified_sha" in e for e in errors))

    def test_references_must_exist(self) -> None:
        errors = self._errors_for("CP03-01", status="DONE", evidence=["docs/nope.md"],
                                  tests=["tests/test_nope.py"], verified_sha="0" * 40)
        self.assertTrue(any("docs/nope.md does not exist" in e for e in errors))
        self.assertTrue(any("tests/test_nope.py does not exist" in e for e in errors))

    def test_blocked_needs_what_it_is_blocked_on(self) -> None:
        errors = self._errors_for("CP03-01", status="BLOCKED_EXTERNAL")
        self.assertTrue(any("needs blocked_on" in e for e in errors))

    def test_reuse_names_the_code_it_reuses(self) -> None:
        ledger = copy.deepcopy(self.ledger)
        ledger["tasks"]["CP03-01"] = {"status": "NOT_STARTED", "class": "REUSE"}
        self.assertTrue(any("REUSE names no existing code" in e
                            for e in ledger_tool.validate(ledger, self.spec, history=False)))

    def test_unknown_statuses_and_missing_tasks_are_refused(self) -> None:
        ledger = copy.deepcopy(self.ledger)
        ledger["tasks"]["CP03-01"]["status"] = "PASSED"
        del ledger["tasks"]["CP03-02"]
        errors = ledger_tool.validate(ledger, self.spec, history=False)
        self.assertTrue(any("'PASSED' is not one of" in e for e in errors))
        self.assertTrue(any("CP03-02: in the spec but not in the ledger" in e for e in errors))


if __name__ == "__main__":
    unittest.main()


class SectionEighteenRecords(unittest.TestCase):
    """Every field §18 names, for every task, derived and never invented."""

    def setUp(self) -> None:
        self.spec = ledger_tool.parse_spec()
        self.ledger = ledger_tool.load()

    def test_records_are_committed_and_current(self) -> None:
        self.assertEqual(ledger_tool.RECORDS.read_text(encoding="utf-8"),
                         ledger_tool.records(self.ledger))

    def test_every_record_carries_every_field(self) -> None:
        import json

        data = json.loads(ledger_tool.RECORDS.read_text(encoding="utf-8"))
        self.assertEqual(len(data["tasks"]), 175)
        for row in data["tasks"]:
            self.assertEqual(tuple(row), ledger_tool.RECORD_FIELDS)
            self.assertTrue(row["owner"])

    def test_derived_fields_come_only_from_what_the_task_records(self) -> None:
        ledger = copy.deepcopy(self.ledger)
        ledger["tasks"]["CP03-01"] = {"status": "IN_PROGRESS", "class": "NEW", "note": "half"}
        r = ledger_tool.record(ledger, "CP03-01")
        self.assertIsNone(r["command"])          # no tests, no command
        self.assertIsNone(r["verified_sha"])
        self.assertIsNone(r["environment"])      # nothing was run
        self.assertEqual(r["result"], "open: half")
        ledger["tasks"]["CP03-01"] = {"status": "DONE", "class": "NEW", "evidence": ["README.md"],
                                      "tests": ["tests/test_completion_ledger.py::X",
                                                "tests/test_completion_ledger.py"],
                                      "verified_sha": "a" * 40}
        r = ledger_tool.record(ledger, "CP03-01")
        self.assertEqual(r["command"], "python -m pytest -q tests/test_completion_ledger.py")
        self.assertTrue(r["result"].startswith("passed at aaaaaaaaaa"))
        self.assertEqual(r["environment"], ledger["environment"])

    def test_prerequisites_are_checked(self) -> None:
        ledger = copy.deepcopy(self.ledger)
        ledger["tasks"]["CP03-01"]["prerequisites"] = ["CP99-01"]
        self.assertTrue(any("is not a task" in e for e in
                            ledger_tool.validate(ledger, self.spec, history=False)))
        ledger["tasks"]["CP03-01"] = {"status": "DONE", "class": "NEW", "evidence": ["README.md"],
                                      "tests": ["tests/test_completion_ledger.py"],
                                      "verified_sha": "a" * 40, "prerequisites": ["CP15-11"]}
        self.assertTrue(any("DONE while prerequisite CP15-11" in e for e in
                            ledger_tool.validate(ledger, self.spec, history=False)))
