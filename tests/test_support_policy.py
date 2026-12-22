"""The support, disclosure and end-of-life policy exists and agrees with the code (CP16-07)."""

from __future__ import annotations

import re
import unittest
from pathlib import Path

import memorygovfabric
from memorygovfabric.model import SCHEMA_VERSION

ROOT = Path(__file__).resolve().parents[1]


class SupportPolicy(unittest.TestCase):
    def test_the_policy_has_every_section_the_checklist_asks_for(self) -> None:
        text = (ROOT / "docs" / "SUPPORT.md").read_text(encoding="utf-8")
        for heading in ("## Who is supported", "## Reporting a problem",
                        "## Reporting a vulnerability", "## End of life and upgrades"):
            self.assertIn(heading, text)

    def test_vulnerabilities_go_to_a_private_channel(self) -> None:
        text = (ROOT / "SECURITY.md").read_text(encoding="utf-8")
        reporting = text.split("## Reporting", 1)[1]
        self.assertIn("privately", reporting)
        self.assertIn("never in an issue", reporting)
        self.assertRegex(reporting, r"Acknowledged within \*\*\d+ working days\*\*")

    def test_the_supported_versions_table_names_the_current_source_version(self) -> None:
        text = (ROOT / "docs" / "VERSIONING.md").read_text(encoding="utf-8")
        table = text.split("## Supported versions", 1)[1].split("\n\n", 2)[1]
        current = [row for row in table.splitlines() if "current source version" in row]
        self.assertEqual(len(current), 1, table)
        self.assertIn(f"| {memorygovfabric.__version__} |", current[0])
        # Until the owner pushes the tag, the page must say there is none.
        self.assertIn("not tagged", current[0])

    def test_the_migration_table_reaches_the_schema_version(self) -> None:
        text = (ROOT / "docs" / "MIGRATION.md").read_text(encoding="utf-8")
        self.assertTrue(re.search(rf"(?m)^\| (?:\*\*)?{re.escape(SCHEMA_VERSION)}(?:\*\*)? \|", text),
                        f"docs/MIGRATION.md has no row for schema {SCHEMA_VERSION}")


if __name__ == "__main__":
    unittest.main()
