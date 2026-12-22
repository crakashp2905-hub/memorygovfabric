"""The status page and results manifest are generated, current, and free of version contradictions."""

from __future__ import annotations

import sys
import unittest
from unittest import mock
from tempfile import TemporaryDirectory
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))

import results_manifest  # noqa: E402
import status_at_head  # noqa: E402
import count_tests  # noqa: E402


class StatusAtHead(unittest.TestCase):
    def test_unstamped_status_does_not_depend_on_checkout_tags(self) -> None:
        with mock.patch.object(status_at_head, "tags", side_effect=AssertionError("local refs consulted")):
            self.assertIn("not enumerated", status_at_head.render())

    def test_manifest_hash_is_reproducible_across_checkout_line_endings(self) -> None:
        with TemporaryDirectory() as directory:
            path = Path(directory) / "fixture.json"
            path.write_bytes(b'{\n "value": 1\n}\n')
            lf = results_manifest.entry(path)
            path.write_bytes(b'{\r\n "value": 1\r\n}\r\n')
            crlf = results_manifest.entry(path)
            self.assertEqual(lf["file_sha256"], crlf["file_sha256"])

    def test_no_version_contradictions(self) -> None:
        self.assertEqual(status_at_head.contradictions(status_at_head.versions()), [])

    def test_latest_release_notes_status_is_read_from_the_newest_notes(self) -> None:
        versions = status_at_head.versions()
        self.assertEqual(versions["package"], "0.21.0")
        self.assertEqual(versions["latest_release_notes"], "0.21.0")
        self.assertEqual(versions["latest_release_notes_status"], "untagged qualification notes")
        self.assertIn("not evidence that the source version was released", status_at_head.render())

    def test_user_release_status_uses_current_source_and_tag_facts(self) -> None:
        readme = (ROOT / "README.md").read_text(encoding="utf-8")
        versioning = (ROOT / "docs/VERSIONING.md").read_text(encoding="utf-8")
        docs_index = (ROOT / "archive" / "README.md").read_text(encoding="utf-8")
        self.assertIn("(source version 0.21.0)", readme)
        self.assertIn("(source version 0.21.0), not tagged and not on PyPI: [release notes](docs/RELEASE_NOTES_0.21.0.md)", readme)
        self.assertIn("0.13.0 qualification baseline (untagged, unpublished)", docs_index)
        self.assertNotIn("0.14.0", versioning)
        self.assertNotIn("latest minor (0.12.x, once tagged)", versioning)

    def test_page_is_current(self) -> None:
        self.assertEqual(status_at_head.OUT.read_text(encoding="utf-8"), status_at_head.render(),
                         "regenerate: python tools/status_at_head.py --write")

    def test_manifest_is_current(self) -> None:
        self.assertEqual(results_manifest.OUT.read_text(encoding="utf-8"), results_manifest.render(),
                         "regenerate: python tools/results_manifest.py --write")

    def test_generated_status_check_passes_at_current_tree(self) -> None:
        self.assertEqual(status_at_head.main(["--check"]), 0)

    def test_test_count_check_passes_at_current_tree(self) -> None:
        self.assertEqual(count_tests.main(["--check"]), 0)

    def test_detects_a_drifted_spec(self) -> None:
        v = dict(status_at_head.versions(), spec_header="0.0.1")
        self.assertTrue(status_at_head.contradictions(v))

    def test_manifest_never_invents_a_field(self) -> None:
        for row in results_manifest.build()["rows"]:
            if row["git_sha"] is None:
                self.assertIsNone(row["git_sha_source"])
            self.assertEqual(len(row["file_sha256"]), 64)
            self.assertIn(row["population"], results_manifest.POPULATIONS)

    def test_population_requires_explicit_supported_label(self) -> None:
        with TemporaryDirectory() as directory:
            path = Path(directory) / "population.json"
            path.write_text('{"population":"synthetic_scripted"}', encoding="utf-8")
            self.assertEqual(results_manifest.entry(path)["population"], "synthetic_scripted")
            path.write_text('{"model_id":"unknown-model"}', encoding="utf-8")
            self.assertEqual(results_manifest.entry(path)["population"], "unclassified")
            path.write_text('{"population":"scripted-but-not-enumerated"}', encoding="utf-8")
            self.assertEqual(results_manifest.entry(path)["population"], "unclassified")


if __name__ == "__main__":
    unittest.main()
