"""The repository's license is Apache-2.0, stated once and consistently.

The owner chose Apache-2.0 with themselves as publisher (checklist CP02-12,
CP16-01). These tests keep every place that states the license in agreement:
the root LICENSE and NOTICE, the copies the sub-distributions must ship, the
package metadata, the sdist manifest and the container label.
"""

from __future__ import annotations

import hashlib
import tomllib
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DISTRIBUTIONS = (ROOT, ROOT / "labs", ROOT / "memeval")


class LicenseTests(unittest.TestCase):
    def test_root_license_is_the_apache_2_text(self) -> None:
        text = (ROOT / "LICENSE").read_text(encoding="utf-8")
        self.assertTrue(text.lstrip().startswith("Apache License\n"))
        self.assertIn("Version 2.0, January 2004", text)
        self.assertIn("TERMS AND CONDITIONS FOR USE, REPRODUCTION, AND DISTRIBUTION", text)
        self.assertIn("END OF TERMS AND CONDITIONS", text)
        self.assertNotIn("All rights reserved", text)

    def test_notice_names_the_copyright_holder(self) -> None:
        notice = (ROOT / "NOTICE").read_text(encoding="utf-8")
        self.assertIn("Copyright 2026 C R Akash Preetham", notice)
        self.assertIn("Apache License, Version 2.0", notice)

    def test_sub_distributions_ship_identical_copies(self) -> None:
        for name in ("LICENSE", "NOTICE"):
            root = hashlib.sha256((ROOT / name).read_bytes()).hexdigest()
            for dist in DISTRIBUTIONS[1:]:
                with self.subTest(dist=dist.name, file=name):
                    copy = hashlib.sha256((dist / name).read_bytes()).hexdigest()
                    self.assertEqual(copy, root)

    def test_every_distribution_declares_apache_2(self) -> None:
        for dist in DISTRIBUTIONS:
            with self.subTest(dist=dist.name):
                project = tomllib.loads(
                    (dist / "pyproject.toml").read_text(encoding="utf-8"))["project"]
                self.assertEqual(project["license"], "Apache-2.0")
                self.assertEqual(project["license-files"], ["LICENSE", "NOTICE"])

    def test_sdist_manifest_and_image_carry_the_notice(self) -> None:
        manifest = (ROOT / "MANIFEST.in").read_text(encoding="utf-8")
        self.assertIn("include LICENSE NOTICE", manifest)
        dockerfile = (ROOT / "Dockerfile").read_text(encoding="utf-8")
        self.assertIn('org.opencontainers.image.licenses="Apache-2.0"', dockerfile)
        self.assertIn("COPY pyproject.toml README.md LICENSE NOTICE", dockerfile)

    def test_no_distribution_still_claims_proprietary(self) -> None:
        for path in (ROOT / "README.md", ROOT / "Dockerfile",
                     *(d / "pyproject.toml" for d in DISTRIBUTIONS)):
            with self.subTest(path=path.relative_to(ROOT).as_posix()):
                text = path.read_text(encoding="utf-8")
                self.assertNotIn("LicenseRef-Proprietary", text)
                self.assertNotIn("All rights reserved", text)


if __name__ == "__main__":
    unittest.main()
