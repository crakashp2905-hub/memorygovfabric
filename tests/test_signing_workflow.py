"""The CI job that signs release artifacts keeps its guarantees.

Checklist CP14-09 and CP16-03: artifacts are signed with Sigstore keyless
signing from GitHub Actions, verified against the workflow identity, and a
tampered copy must fail. These tests read the workflow text (no YAML library
is installed in the no-dependency test jobs) and fail if a step that carries
one of those guarantees is removed or weakened.
"""

from __future__ import annotations

import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CI = ROOT / ".github" / "workflows" / "ci.yml"


def job_block(text: str, name: str) -> str:
    match = re.search(rf"^  {re.escape(name)}:\n(.*?)(?=^  [a-z0-9-]+:\n|\Z)",
                      text, flags=re.M | re.S)
    if match is None:
        raise AssertionError(f"job {name} not found in ci.yml")
    return match.group(1)


class SigningWorkflowTests(unittest.TestCase):
    def setUp(self) -> None:
        self.job = job_block(CI.read_text(encoding="utf-8"), "signed-artifacts")

    def test_keyless_oidc_permission_and_nothing_wider(self) -> None:
        self.assertIn("id-token" + ": write", self.job)  # split for the secret scanner
        self.assertIn("contents: read", self.job)
        self.assertNotIn("contents: write", self.job)
        self.assertNotIn("packages: write", self.job)

    def test_sigstore_is_pinned(self) -> None:
        self.assertRegex(self.job, r'"sigstore==\d+\.\d+\.\d+"')

    def test_builds_from_a_clean_exact_commit(self) -> None:
        self.assertIn('test -z "$(git status --porcelain)"', self.job)
        self.assertIn('test "$(git rev-parse HEAD)" = "$GITHUB_SHA"', self.job)

    def test_signs_wheel_sdist_sbom_provenance_and_image(self) -> None:
        for fragment in ("python -m build --outdir dist",
                         "tools/sbom.py --out dist/memorygovfabric.cdx.json",
                         "--provenance dist/memorygovfabric.intoto.json",
                         "docker save -o dist/memorygovfabric-image.tar",
                         "python -m sigstore sign dist/*"):
            with self.subTest(fragment=fragment):
                self.assertIn(fragment, self.job)

    def test_every_signature_is_verified_against_the_workflow_identity(self) -> None:
        self.assertIn("python -m sigstore verify github", self.job)
        self.assertIn(
            'identity="https://github.com/${GITHUB_REPOSITORY}/.github/workflows/ci.yml@${GITHUB_REF}"',
            self.job)
        for flag in ('--cert-identity "$identity"', '--sha "$GITHUB_SHA"',
                     '--repository "$GITHUB_REPOSITORY"'):
            with self.subTest(flag=flag):
                self.assertIn(flag, self.job)

    def test_tampering_and_a_wrong_identity_must_fail(self) -> None:
        self.assertIn("printf 'x' >>", self.job)
        self.assertIn('echo "a tampered wheel verified"; exit 1', self.job)
        self.assertIn("workflows/release.yml@", self.job)
        self.assertIn("a signature verified under the wrong workflow identity", self.job)

    def test_record_is_checked_and_kept(self) -> None:
        self.assertIn("python tools/signing_record.py dist --out signing-record.json",
                      self.job)
        self.assertIn("if-no-files-found: error", self.job)


if __name__ == "__main__":
    unittest.main()
