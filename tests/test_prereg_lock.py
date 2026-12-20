"""Registrations a result cites are hash-locked; an edit after the fact fails (CP18-04)."""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import prereg_lock  # noqa: E402


class TheRepository(unittest.TestCase):
    def test_every_cited_registration_is_locked_and_unchanged(self) -> None:
        out = subprocess.run([sys.executable, "tools/prereg_lock.py", "--check"], cwd=ROOT,
                             capture_output=True, text=True)
        self.assertEqual(out.returncode, 0, out.stdout + out.stderr)


class TheGuard(unittest.TestCase):
    def setUp(self) -> None:
        tmp = Path(tempfile.mkdtemp())
        (tmp / "research" / "prereg").mkdir(parents=True)
        (tmp / "research" / "results").mkdir(parents=True)
        self.reg = tmp / "research" / "prereg" / "x-v1.md"
        # Bytes, not text: text mode on Windows would already write CRLF.
        self.reg.write_bytes(b"Pass if the gain is at least 0.05.\n")
        (tmp / "research" / "results" / "x.json").write_text(
            json.dumps({"registration": "research/prereg/x-v1.md"}), encoding="utf-8")
        patches = [mock.patch.object(prereg_lock, "ROOT", tmp),
                   mock.patch.object(prereg_lock, "LOCK", tmp / "research/prereg/LOCKED.json"),
                   mock.patch.object(prereg_lock, "PREREG_DIRS", (tmp / "research/prereg",)),
                   mock.patch.object(prereg_lock, "RESULT_DIRS", (tmp / "research/results",))]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)
        self.tmp = tmp

    def check(self) -> list[str]:
        return prereg_lock.problems(prereg_lock.load(), prereg_lock.cited())

    def test_an_unlocked_citation_fails_until_written(self) -> None:
        self.assertIn("not locked", self.check()[0])
        self.assertEqual(prereg_lock.write(), [])
        self.assertEqual(self.check(), [])

    def test_lowering_a_threshold_afterwards_fails_and_write_does_not_hide_it(self) -> None:
        prereg_lock.write()
        self.reg.write_text("Pass if the gain is at least 0.01.\n", encoding="utf-8")
        self.assertIn("changed after a result cited it", self.check()[0])
        self.assertIn("changed after a result cited it", prereg_lock.write()[0])
        self.assertIn("changed after a result cited it", self.check()[0])

    def test_deleting_a_locked_registration_fails(self) -> None:
        prereg_lock.write()
        self.reg.unlink()
        found = self.check()
        self.assertTrue(any("locked but gone" in p for p in found), found)

    def test_a_new_registration_file_is_the_way_to_change_plan(self) -> None:
        prereg_lock.write()
        (self.tmp / "research/prereg/x-v2.md").write_text("Pass if at least 0.01.\n",
                                                          encoding="utf-8")
        (self.tmp / "research/results/x2.md").write_text("see research/prereg/x-v2.md\n",
                                                         encoding="utf-8")
        self.assertEqual(prereg_lock.write(), [])
        self.assertEqual(self.check(), [])

    def test_a_windows_checkout_is_not_a_change(self) -> None:
        # Found by CI on Windows: paths came back with backslashes, and a
        # CRLF checkout would change every hash.
        prereg_lock.write()
        self.reg.write_bytes(self.reg.read_bytes().replace(b"\n", b"\r\n"))
        self.assertEqual(self.check(), [])
        self.assertTrue(all("\\" not in k for k in prereg_lock.cited()))

    def test_a_citation_of_a_missing_registration_fails(self) -> None:
        (self.tmp / "research/results/y.md").write_text("research/prereg/nope.md",
                                                        encoding="utf-8")
        prereg_lock.write()
        self.assertTrue(any("in no registration directory" in p for p in self.check()))


if __name__ == "__main__":
    unittest.main()
