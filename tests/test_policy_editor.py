"""The dashboard's policy editor drafts and checks, and writes nothing (CP07-08).

The Policies tab can load a preset template, check an edited bundle against
the policy in force through a dry run on the registry opened read-only, and
download the bundle with the `policy propose` command to run. The server still
has no mutating endpoint: a proposal is made from the CLI or SDK by a
registered proposer.
"""

from __future__ import annotations

import json
import os
import shutil
import tempfile
import unittest
from pathlib import Path

from memorygovfabric import MemoryFabric, policy_code
from memorygovfabric.policy_code import PolicyRegistry

KEY = b"k" * 32
PAGE = (Path(__file__).resolve().parents[1] / "src" / "memorygovfabric" / "observability"
        / "static" / "dashboard.html").read_text(encoding="utf-8")
ENV = ("MEMORY_FABRIC_POLICY_REGISTRY", "MEMORY_FABRIC_POLICY_KEY_FILE")


def bundle(name: str = "base", sources: int = 1) -> dict[str, object]:
    return {"schema": policy_code.SCHEMA, "name": name,
            "tools": {"issue_refund": {"evidence": {"min_independent_sources": sources}}},
            "agents": {"bot": ["issue_refund"]}, "approvers": ["lead"]}


class TheEditorRoutes(unittest.TestCase):
    def setUp(self) -> None:
        from memorygovfabric.observability.server import Api

        self.dir = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.dir, True)
        (self.dir / "key").write_bytes(KEY)
        self.reg_path = self.dir / "pol.db"
        saved = {k: os.environ.pop(k, None) for k in ENV}

        def restore() -> None:
            for k, v in saved.items():
                os.environ.pop(k, None)
                if v is not None:
                    os.environ[k] = v
        self.addCleanup(restore)
        self.fabric = MemoryFabric(str(self.dir / "store.db"))
        self.addCleanup(self.fabric.close)
        self.api = Api(self.fabric)

    def draft(self, data: object) -> dict:
        text = data if isinstance(data, str) else json.dumps(data)
        return self.api.handle("/api/policies/draft", {"bundle": [text]})

    def test_a_template_loads_and_validates(self) -> None:
        for mode in ("personal", "team", "regulated"):
            with self.subTest(mode=mode):
                t = self.api.handle("/api/policies/template", {"mode": [mode]})
                self.assertEqual(policy_code.parse(t["bundle"]).name, f"{mode}-preset")
                self.assertTrue(self.draft(t["bundle"])["valid"])
        with self.assertRaises(Exception):
            self.api.handle("/api/policies/template", {"mode": ["root"]})

    def test_an_invalid_draft_shows_the_machine_readable_refusal(self) -> None:
        bad = bundle()
        bad["tools"] = {"issue_refund": {"evidence": {"min_independent_sources": "two"}}}
        r = self.draft(bad)
        self.assertFalse(r["valid"])
        self.assertTrue(r["refused"]["code"])
        self.assertFalse(self.draft("{not json")["valid"])

    def test_without_a_registry_it_validates_only(self) -> None:
        r = self.draft(bundle())
        self.assertEqual((r["valid"], r["configured"], r["bundle"]), (True, False, "base"))

    def test_with_a_registry_it_dry_runs_and_writes_nothing(self) -> None:
        with PolicyRegistry(self.reg_path, signing_key=KEY, approvers={"boss"}) as reg:
            reg.approve("base", reg.propose(bundle(sources=2), "lead").revision, "boss",
                        acknowledge_loosening=True)
        os.environ["MEMORY_FABRIC_POLICY_REGISTRY"] = str(self.reg_path)
        os.environ["MEMORY_FABRIC_POLICY_KEY_FILE"] = str(self.dir / "key")
        before = self.reg_path.read_bytes()
        looser = self.draft(bundle(sources=1))
        tighter = self.draft(bundle(sources=3))
        self.assertEqual(self.reg_path.read_bytes(), before, "the editor writes nothing")
        self.assertTrue(looser["valid"] and looser["configured"])
        self.assertTrue(looser["loosens"])
        self.assertFalse(tighter["loosens"])
        self.assertTrue(any("min_independent_sources" in c["setting"] for c in tighter["changes"]))
        with PolicyRegistry(self.reg_path, signing_key=KEY, read_only=True) as reg:
            self.assertEqual([r.status for r in reg.history()], ["active"])

    def test_an_oversized_draft_is_refused(self) -> None:
        with self.assertRaises(Exception):
            self.draft("x" * 40_000)

    def test_the_page_has_the_editor_and_no_write(self) -> None:
        for needle in ('id="policy-editor"', 'id="policy-draft"', '"/api/policies/draft?"',
                       '"/api/policies/template?mode="', "memorygovfabric policy propose"):
            self.assertIn(needle, PAGE)
        self.assertNotIn('method: "POST"', PAGE)


if __name__ == "__main__":
    unittest.main()
