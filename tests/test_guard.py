"""memorygovfabric.guard: an action is blocked when a fact it relies on stops holding."""

from __future__ import annotations

import contextlib
import io
import json
import os
import re
import tempfile
import threading
import time
import unittest
import urllib.request
import uuid
from pathlib import Path
from typing import Any

from experiments.guard_effort import CHECKS, FACT, Facts, HandGuard, check, code_lines
from memorygovfabric.guard import Blocked, Guard

URL = os.environ.get("MF_TEST_QDRANT_URL", "")


class GuardTests(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "guard.db"
        self.facts = Facts()
        self.facts.rows = {1: FACT, 2: "Refunds over 500 need approval.",
                           3: "Pump P-15 relief valve is set to 12 bar."}
        self.guard = self.open()
        self.ran: list[Any] = []

    def open(self) -> Guard:
        guard = Guard(self.facts, self.path)
        self.addCleanup(guard.close)
        return guard

    def blocked(self, *because: Any, **kw: Any) -> str:
        """The reason the action was blocked, or '' if it ran."""
        before = len(self.ran)
        try:
            self.guard.run(self.ran.append, 1, because=list(because), **kw)
        except Blocked as exc:
            self.assertEqual(len(self.ran), before, "blocked, yet the tool ran")
            return exc.reason
        self.assertEqual(len(self.ran), before + 1)
        return ""

    def test_every_behaviour_the_effort_comparison_lists(self) -> None:
        self.assertEqual({k for k, ok in check(Guard).items() if not ok}, set())

    def test_the_hand_written_version_is_a_fair_opponent(self) -> None:
        """Weakening it would flatter the guard."""
        failed = {k for k, ok in check(HandGuard).items() if not ok}
        self.assertEqual(failed, {"refiled_copy_reworded_case", "tamper_evident_history"})
        own = f"{code_lines(HandGuard)} lines and passes {len(CHECKS) - len(failed)} of the {len(CHECKS)}"
        for doc in ("README.md", "docs/GUARD.md"):
            text = (Path(__file__).resolve().parents[1] / doc).read_text(encoding="utf-8")
            self.assertIn(own, " ".join(text.split()), f"{doc} must quote the current comparison")
        self.assertGreater(len(CHECKS), 10)

    def test_reasons_name_what_happened(self) -> None:
        hit, plan = self.facts.hit(1), self.guard.conclude("Restart P-14.", because=[1])
        self.guard.withdraw(1, reason="vendor re-specified it", by="shift-lead")
        self.assertEqual(self.blocked(hit), "withdrawn")
        self.assertEqual(self.blocked(plan), "premise_failed")
        with self.assertRaisesRegex(Blocked, "withdrawn by shift-lead: vendor re-specified it"):
            self.guard.run(self.ran.append, 1, because=[hit])

    def test_correcting_the_point_makes_it_usable_again(self) -> None:
        self.guard.withdraw(1, reason="wrong", by="lead")
        self.facts.rows[1] = "Pump P-14 relief valve is set to 10 bar."
        self.assertEqual(self.blocked(1), "")

    def test_a_neighbouring_fact_is_untouched(self) -> None:
        self.guard.keep([self.facts.hit(1), self.facts.hit(3)])
        self.guard.withdraw(1, reason="wrong", by="lead")
        self.assertEqual(self.blocked(3), "")

    def test_a_conclusion_is_blocked_when_a_premise_is_edited_or_deleted(self) -> None:
        a = self.guard.conclude("a", because=[1])
        b = self.guard.conclude("b", because=[2])
        self.facts.rows[1] = "Pump P-14 relief valve is set to 10 bar."
        del self.facts.rows[2]
        self.assertEqual(self.blocked(a), "changed")
        self.assertEqual(self.blocked(b), "deleted")

    def test_keep_drops_withdrawn_hits_only(self) -> None:
        hits = [self.facts.hit(1), self.facts.hit(2)]
        self.guard.withdraw(1, reason="wrong", by="lead")
        self.assertEqual(self.guard.keep(hits), hits[1:])

    def test_a_fact_already_deleted_can_still_be_withdrawn(self) -> None:
        plan = self.guard.conclude("Restart P-14.", because=[1])
        del self.facts.rows[1]
        self.assertEqual(self.guard.withdraw(1, reason="wrong", by="lead"), ["Restart P-14."])
        self.assertEqual(self.blocked(plan), "premise_failed")
        with self.assertRaises(KeyError):
            self.guard.withdraw(404, reason="wrong", by="lead")

    def test_an_unreadable_store_blocks(self) -> None:
        self.facts.down = True
        self.assertEqual(self.blocked(1), "unverifiable")

    def test_a_held_secret_is_blocked_and_not_repeated(self) -> None:
        held = "-".join(("hunter2", "Xk93!!aaQ"))  # made up; joined so no scanner trips
        self.facts.rows[4] = "password = " + held
        with self.assertRaises(Blocked) as caught:
            self.guard.run(self.ran.append, 1, because=[4])
        self.assertEqual(caught.exception.reason, "screened")
        self.assertNotIn(held, str(caught.exception))
        self.guard.reinstate(4, reason="a fixture", by="lead")
        self.assertEqual(self.blocked(4), "")
        self.assertEqual(self.blocked(1), "", "one held fact must not block its neighbours")

    def test_reinstate_a_copy_of_a_withdrawn_fact(self) -> None:
        self.guard.withdraw(1, reason="wrong", by="lead")
        self.facts.rows[9] = FACT + " (confirmed on site)"
        self.assertEqual(self.blocked(9), "withdrawn")
        self.guard.reinstate(9, reason="confirmed", by="lead")
        self.assertEqual(self.blocked(9), "")
        self.assertEqual(self.blocked(1), "withdrawn")

    def test_tool_errors_and_results_pass_through(self) -> None:
        self.assertEqual(self.guard.run(max, 3, 7, because=[1]), 7)
        with self.assertRaises(ZeroDivisionError):
            self.guard.run(lambda: 1 // 0, because=[1])

    def test_misuse_is_refused(self) -> None:
        async def tool() -> None: ...
        with self.assertRaises(TypeError):
            self.guard.run(tool, because=[1])
        for because in ([], "1"):
            with self.assertRaises(ValueError):
                self.guard.run(self.ran.append, 1, because=because)
        self.assertEqual(self.ran, [])

    def test_a_slow_tool_still_returns_its_result(self) -> None:
        self.assertEqual(self.guard.run(lambda: time.sleep(2.3) or "done", because=[1]), "done")

    def test_a_withdrawal_cannot_land_in_the_middle_of_a_call(self) -> None:
        other, order, started = self.open(), [], threading.Event()

        def tool() -> None:
            started.set()
            time.sleep(0.5)
            order.append("tool finished")

        def withdraw() -> None:
            started.wait(5)
            other.withdraw(1, reason="wrong", by="lead")
            order.append("withdrawn")

        thread = threading.Thread(target=withdraw)
        thread.start()
        self.guard.run(tool, because=[1])
        thread.join(10)
        self.assertEqual(order, ["tool finished", "withdrawn"])
        self.assertEqual(self.blocked(1), "withdrawn")


@unittest.skipUnless(URL, "MF_TEST_QDRANT_URL not set: no real Qdrant server for this run")
class GuardOverQdrant(unittest.TestCase):
    """An existing collection the guard did not create, with its own payload shape."""

    def call(self, method: str, path: str, body: Any = None) -> Any:
        request = urllib.request.Request(URL + path, method=method,
                                         data=json.dumps(body).encode() if body else None,
                                         headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(request, timeout=10) as response:
            return json.loads(response.read())["result"]

    def setUp(self) -> None:
        self.name = "guard_" + uuid.uuid4().hex[:8]
        self.call("PUT", f"/collections/{self.name}",
                  {"vectors": {"size": 2, "distance": "Cosine"}})
        self.addCleanup(self.call, "DELETE", f"/collections/{self.name}")
        self.uid = str(uuid.uuid4())
        self.put(1, FACT)
        self.put(self.uid, "Refunds over 500 need approval.")
        tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(tmp.cleanup)
        self.guard = Guard.over_qdrant(URL, self.name, Path(tmp.name) / "g.db",
                                       text_field="doc.body")
        self.addCleanup(self.guard.close)

    def put(self, point: Any, text: str) -> None:
        self.call("PUT", f"/collections/{self.name}/points?wait=true",
                  {"points": [{"id": point, "vector": [1.0, 0.5], "payload": {"doc": {"body": text}}}]})

    def scroll(self) -> Any:
        return self.call("POST", f"/collections/{self.name}/points/scroll",
                         {"with_payload": True, "with_vector": True})["points"]

    def test_withdraw_edit_delete_and_never_write(self) -> None:
        hits = self.call("POST", f"/collections/{self.name}/points/search",
                         {"vector": [1.0, 0.5], "limit": 2, "with_payload": True})
        before = self.scroll()
        self.assertEqual(self.guard.run(max, 1, 2, because=hits), 2)
        self.guard.withdraw(1, reason="wrong", by="lead")
        with self.assertRaises(Blocked):
            self.guard.run(max, 1, 2, because=hits)
        self.assertEqual(self.guard.run(max, 1, 2, because=[self.uid]), 2)
        self.assertEqual(self.scroll(), before, "the guard must not write to Qdrant")
        self.put(self.uid, "Refunds over 200 need approval.")
        with self.assertRaises(Blocked) as changed:
            self.guard.run(max, 1, 2, because=[h for h in hits if h["id"] == self.uid])
        self.assertEqual(changed.exception.reason, "changed")
        self.call("POST", f"/collections/{self.name}/points/delete?wait=true", {"points": [self.uid]})
        with self.assertRaises(Blocked) as deleted:
            self.guard.run(max, 1, 2, because=[self.uid])
        self.assertEqual(deleted.exception.reason, "deleted")

    def test_the_readme_example_prints_what_the_readme_shows(self) -> None:
        readme = (Path(__file__).resolve().parents[1] / "README.md").read_text(encoding="utf-8")
        [code] = [c for c in re.findall(r"```python\n(.*?)```", readme, re.S) if "over_qdrant" in c]
        expected = re.search(r"\n```\n(P-14 set.*?)```", readme, re.S)
        assert expected is not None
        code = (code.replace("http://localhost:6333", URL).replace('"facts"', repr(self.name))
                .replace('text_field="text"', 'text_field="doc.body"')
                .replace('path="guard.db"', 'path=":memory:"'))
        shown = io.StringIO()
        with contextlib.redirect_stdout(shown):
            exec(compile(code, "README.md", "exec"), {})
        self.assertEqual(shown.getvalue(), expected.group(1))

    def test_a_wrong_text_field_says_what_the_point_has(self) -> None:
        with Guard.over_qdrant(URL, self.name, ":memory:") as guard:
            with self.assertRaisesRegex(ValueError, r"\['doc'\]"):
                guard.run(max, 1, 2, because=[1])


if __name__ == "__main__":
    unittest.main()
