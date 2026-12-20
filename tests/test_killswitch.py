"""The action kill switch (killswitch.py): halting stops every gated action at once."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from memorygovfabric import MemoryFabric
from memorygovfabric.actions import ACTIONS_HALTED, ActionGate, ActionPolicy, ToolRule
from memorygovfabric.killswitch import ENV_HALT, halt, halt_path, resume, status
from memorygovfabric.observability.health import classify

_ROOT = Path(__file__).resolve().parents[1]


def _gate(fabric: MemoryFabric) -> ActionGate:
    return ActionGate(fabric, ActionPolicy(
        tools={"notify": ToolRule("notify", protected=False)},
        grants={"agent": frozenset({"notify"})},
    ))


class TestKillSwitch(unittest.TestCase):
    def setUp(self) -> None:
        self.dir = tempfile.TemporaryDirectory()
        self.db = os.path.join(self.dir.name, "store.db")
        self.fabric = MemoryFabric(self.db)
        self.env = patch.dict(os.environ, {}, clear=False)
        self.env.start()
        os.environ.pop(ENV_HALT, None)

    def tearDown(self) -> None:
        self.env.stop()
        self.fabric.close()
        self.dir.cleanup()

    def test_a_halt_refuses_an_action_the_gate_would_allow_and_resume_restores_it(self) -> None:
        gate = _gate(self.fabric)
        self.assertTrue(gate.authorize("notify", "agent").allowed)
        halt(self.fabric, "suspected poisoning", "oncall")
        decision = gate.authorize("notify", "agent")
        self.assertFalse(decision.allowed)
        self.assertEqual(decision.reason_codes, (ACTIONS_HALTED,))
        ran: list[str] = []
        result = gate.execute("notify", "agent", ran.append, key="k1")
        self.assertEqual(ran, [])
        self.assertFalse(getattr(result, "allowed", False))
        self.assertTrue(resume(self.fabric))
        self.assertTrue(gate.authorize("notify", "agent").allowed)

    def test_the_halt_reaches_another_process_without_a_restart(self) -> None:
        gate = _gate(self.fabric)
        self.assertTrue(gate.authorize("notify", "agent").allowed)
        out = subprocess.run(
            [sys.executable, "-m", "memorygovfabric", "--db", self.db, "halt-actions",
             "--reason", "drill", "--actor", "oncall"],
            capture_output=True, text=True, cwd=_ROOT, timeout=60,
            env={**os.environ, "PYTHONPATH": str(_ROOT / "src")})
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertEqual(gate.authorize("notify", "agent").reason_codes, (ACTIONS_HALTED,))
        st = subprocess.run(
            [sys.executable, "-m", "memorygovfabric", "--db", self.db, "--json", "actions-status"],
            capture_output=True, text=True, cwd=_ROOT, timeout=60,
            env={**os.environ, "PYTHONPATH": str(_ROOT / "src")})
        self.assertEqual(st.returncode, 3)
        self.assertEqual(json.loads(st.stdout)["actor"], "oncall")
        back = subprocess.run(
            [sys.executable, "-m", "memorygovfabric", "--db", self.db, "resume-actions"],
            capture_output=True, text=True, cwd=_ROOT, timeout=60,
            env={**os.environ, "PYTHONPATH": str(_ROOT / "src")})
        self.assertEqual(back.returncode, 0, back.stderr)
        self.assertTrue(gate.authorize("notify", "agent").allowed)

    def test_the_environment_switch_halts_a_store_with_no_file(self) -> None:
        mem = MemoryFabric(":memory:")
        try:
            self.assertIsNone(halt_path(mem))
            with self.assertRaises(ValueError):
                halt(mem, "x", "y")
            os.environ[ENV_HALT] = "orchestrator drain"
            self.assertEqual(_gate(mem).authorize("notify", "agent").reason_codes,
                             (ACTIONS_HALTED,))
            self.assertEqual(status(mem)["source"], "environment")
        finally:
            mem.close()

    def test_an_unreadable_halt_file_still_halts(self) -> None:
        path = halt_path(self.fabric)
        assert path is not None
        path.write_text("{not json", encoding="utf-8")
        self.assertTrue(status(self.fabric)["halted"])
        self.assertFalse(_gate(self.fabric).authorize("notify", "agent").allowed)

    def test_a_halt_needs_a_reason_and_an_actor(self) -> None:
        for reason, actor in (("", "oncall"), ("why", " ")):
            with self.assertRaises(ValueError):
                halt(self.fabric, reason, actor)
        self.assertIsNone(status(self.fabric))

    def test_health_reports_unsafe_to_execute_while_halted(self) -> None:
        ok = classify(store_readable=True, integrity_ok=True, pending_corrections=0)
        self.assertEqual(ok["level"], "healthy")
        halted = classify(store_readable=True, integrity_ok=True, pending_corrections=0,
                          actions_halted={"halted": True, "reason": "drill"})
        self.assertEqual(halted["level"], "unsafe-to-execute")
        self.assertEqual(halted["reason_codes"], ["actions_halted"])
        self.assertFalse(halted["actions_allowed_by_health"])

    def test_the_dashboard_health_route_sees_the_halt(self) -> None:
        from memorygovfabric.observability.server import Api

        api = Api(self.fabric)
        before = api.health_snapshot()["level"]
        halt(self.fabric, "drill", "oncall")
        after = api.health_snapshot()
        self.assertNotEqual(before, "unsafe-to-execute")
        self.assertEqual(after["reason_codes"], ["actions_halted"])


if __name__ == "__main__":
    unittest.main()
