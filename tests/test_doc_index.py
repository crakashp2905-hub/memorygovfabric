"""docs/ALL_DOCS.md lists every document in docs/, and docs/README.md stays short."""

from __future__ import annotations

import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class DocIndex(unittest.TestCase):
    def test_every_doc_is_indexed(self) -> None:
        index = (ROOT / "docs" / "ALL_DOCS.md").read_text(encoding="utf-8")
        missing = [p.name for p in sorted((ROOT / "docs").glob("*.md"))
                   if p.name not in ("README.md", "ALL_DOCS.md") and f"({p.name})" not in index]
        self.assertEqual(missing, [], "add these to docs/ALL_DOCS.md")

    def test_the_front_page_stays_short(self) -> None:
        front = (ROOT / "docs" / "README.md").read_text(encoding="utf-8")
        self.assertIn("(ALL_DOCS.md)", front)
        self.assertLessEqual(front.count(".md)"), 7, "five pages and the full index; nothing more")


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
