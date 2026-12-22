"""The alpha channel must not weaken the gate on a full release."""

from __future__ import annotations

import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class PublishChannels(unittest.TestCase):
    def setUp(self) -> None:
        self.text = (ROOT / ".github/workflows/publish-pypi.yml").read_text(encoding="utf-8")
        found = re.search(r"    if: >-\n(.*?)\n    runs-on", self.text, re.S)
        assert found is not None
        self.gate = " ".join(found.group(1).split())

    def test_each_channel_names_its_own_approved_commit(self) -> None:
        alpha, release = self.gate.split("(inputs.channel == 'release'")
        self.assertIn("inputs.channel == 'alpha' && vars.MEMORY_FABRIC_ALPHA_APPROVED_SHA == github.sha",
                      alpha)
        self.assertNotIn("RELEASE_GATES", alpha)
        self.assertIn("vars.MEMORY_FABRIC_APPROVED_SHA == github.sha", release)
        self.assertIn("vars.MEMORY_FABRIC_RELEASE_GATES_PASSED == 'true'", release)
        self.assertIn("vars.MEMORY_FABRIC_NAME_CLEARED == 'true' &&", alpha)

    def test_alpha_needs_an_alpha_classifier_and_green_ci(self) -> None:
        self.assertIn("assert 'Development Status :: 3 - Alpha' in project['classifiers']", self.text)
        self.assertIn("Exact commit has successful CI", self.text)

    def test_the_tag_release_workflow_still_needs_the_release_gates(self) -> None:
        text = (ROOT / ".github/workflows/release.yml").read_text(encoding="utf-8")
        self.assertIn("vars.MEMORY_FABRIC_RELEASE_GATES_PASSED == 'true'", text)


if __name__ == "__main__":
    unittest.main()
