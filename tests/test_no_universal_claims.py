"""No product document claims universal memory visibility or atomic cross-system effects.

CP00-06 is a standing rule: report what is unknown, and never claim to see
every memory or to make effects atomic across arbitrary third-party systems.
The explicit-unknown half is pinned where it is produced (blast radius
unknowns and unobserved paths, scanner coverage MF-COV-002, gateway
`unobserved_paths`). This is the other half: a sentence in a current product
document that *asserts* such a property fails the suite. A sentence that
denies it ("does not claim universal visibility") is what the docs should say,
and passes.
"""

from __future__ import annotations

import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

# Current-state product documents. Historical records (changelog, release
# notes, research results) are never rewritten and are not scanned.
EXCLUDE = ("docs/releases/", "docs/release-notes/", "docs/RELEASE_NOTES_",
           "docs/product/completion/CHECKLIST.md")

CLAIMS = re.compile(
    r"universal(?:ly)?\s+(?:memory\s+)?visib"
    r"|sees?\s+every\s+memory|every\s+memory\s+(?:operation|read|write)\s+is\s+(?:visible|observed)"
    r"|complete\s+visibility\s+(?:into|of|over)\s+(?:all|every)"
    r"|atomic(?:ally)?\s+(?:effects?\s+)?across\s+(?:arbitrary|any|all|every)"
    r"|guarantee[sd]?\s+atomic\w*\b.{0,60}\bacross\b", re.I)
NEGATION = re.compile(r"\b(not|never|no|cannot|can't|isn't|doesn't|does not|without|nor|"
                      r"refuses?|avoid|neither)\b", re.I)


def documents() -> list[Path]:
    out = [ROOT / "README.md"]
    out += sorted((ROOT / "docs").rglob("*.md"))
    return [p for p in out if p.is_file()
            and not any(str(p.relative_to(ROOT)).replace("\\", "/").startswith(e) for e in EXCLUDE)]


def affirmative_claims(text: str) -> list[str]:
    found = []
    for sentence in re.split(r"(?<=[.!?])\s+|\n\s*\n", text):
        if CLAIMS.search(sentence) and not NEGATION.search(sentence):
            found.append(" ".join(sentence.split())[:200])
    return found


class NoUniversalClaims(unittest.TestCase):
    def test_no_product_document_asserts_universal_visibility_or_atomicity(self) -> None:
        offenders = {str(p.relative_to(ROOT)): hits for p in documents()
                     if (hits := affirmative_claims(p.read_text(encoding="utf-8")))}
        self.assertEqual(offenders, {})

    def test_the_scan_reaches_the_product_documents(self) -> None:
        names = {str(p.relative_to(ROOT)).replace("\\", "/") for p in documents()}
        self.assertIn("README.md", names)
        self.assertIn("docs/SCANNER.md", names)
        self.assertGreater(len(names), 20)

    def test_control_an_assertion_is_caught_and_a_denial_is_not(self) -> None:
        self.assertTrue(affirmative_claims("The fabric provides universal memory visibility."))
        self.assertTrue(affirmative_claims("Effects are applied atomically across any provider."))
        self.assertTrue(affirmative_claims("It sees every memory your agents write."))
        self.assertEqual(affirmative_claims(
            "It does not claim universal visibility. It sees only what the adapter reads."), [])
        self.assertEqual(affirmative_claims(
            "Effects are never atomic across arbitrary third-party systems."), [])
        # Atomicity inside one store is a real, tested property, not this claim.
        self.assertEqual(affirmative_claims("Guarantee atomic memory lifecycle transitions."), [])
        self.assertTrue(affirmative_claims("We guarantee atomic writes across every provider."))


if __name__ == "__main__":
    unittest.main()
