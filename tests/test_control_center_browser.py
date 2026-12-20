"""The Control Center in a real browser: authorization, keyboard, layout, redaction (CP13-07).

Runs tests/browser/control_center.mjs with Node and Playwright against a served
store. Skipped where Node or Playwright is not installed; the `browser` CI job
installs both and sets MF_REQUIRE_BROWSER so it cannot skip there.
"""

from __future__ import annotations

import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.request
from pathlib import Path

from memorygovfabric import MemoryFabric

SCRIPT = Path(__file__).resolve().parent / "browser" / "control_center.mjs"
SECRET = "AKIAIOSFODNN7EXAMPLE"


def _playwright() -> str | None:
    node = shutil.which("node")
    if not node:
        return None
    probe = subprocess.run([node, "-p", "require.resolve('playwright')"], capture_output=True,
                           text=True, cwd=tempfile.gettempdir(),
                           env={**os.environ, "NODE_PATH": os.environ.get("NODE_PATH", "")})
    if probe.returncode == 0:
        return probe.stdout.strip()
    for root in ("/opt/node-tools/node_modules/playwright", os.environ.get("MF_PLAYWRIGHT", "")):
        if root and Path(root).exists():
            return root
    return None


PLAYWRIGHT = _playwright()


@unittest.skipUnless(PLAYWRIGHT or os.environ.get("MF_REQUIRE_BROWSER"),
                     "Node and Playwright are not installed")
class ControlCenterInABrowser(unittest.TestCase):
    def test_authorization_keyboard_layout_and_redaction(self) -> None:
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp, True)
        db = os.path.join(tmp, "store.db")
        f = MemoryFabric(db, auto_activate=True)
        a = f.remember("ag_one", "Pump P-14 relief valve is set to 12 bar.", scope="team")
        f.derive("ag_two", "Restore P-14 relief after seal work.", [a])
        f.remember("ag_one", f"To deploy, export AWS_ACCESS_KEY_ID={SECRET} now.", scope="team")
        f.remember("ag_three", "Line 3 conveyor runs at 2 m/s.", scope="team",
                   tenant_id="tn_other")
        f.retrieve("ag_two", "P-14 relief", k=3)
        f.close()
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]
        operator_key = os.urandom(12).hex()
        env = {**os.environ, "MEMORY_FABRIC_TOKEN": operator_key}
        env.pop("MEMORY_FABRIC_GATEWAY_DB", None)
        server = subprocess.Popen(
            [sys.executable, "-m", "memorygovfabric", "--db", db, "serve", "--port", str(port),
             "--quiet", "--no-maintain"],
            env=env, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
        self.addCleanup(server.wait, 10)
        self.addCleanup(server.terminate)
        base = f"http://127.0.0.1:{port}"
        for _ in range(100):
            try:
                urllib.request.urlopen(base + "/healthz", timeout=0.5)
                break
            except OSError as exc:
                if getattr(exc, "code", None):
                    break
                time.sleep(0.1)
        run = subprocess.run(
            ["node", str(SCRIPT)], capture_output=True, text=True, timeout=240,
            env={**os.environ, "MF_URL": base, "MF_TOKEN": operator_key, "MF_SECRET": SECRET,
                 "MF_PLAYWRIGHT": PLAYWRIGHT or "playwright"})
        self.assertEqual(run.returncode, 0, run.stderr + run.stdout)

    def test_a_server_assigned_role_locks_the_page_and_the_api(self) -> None:
        """CP13-07: role-based restriction backed by server authorization."""
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp, True)
        db = os.path.join(tmp, "store.db")
        f = MemoryFabric(db, auto_activate=True)
        f.remember("ag_one", "Pump P-14 relief valve is set to 12 bar.", scope="team")
        f.close()
        key = os.urandom(24).hex()
        ops = os.path.join(tmp, "operators")
        Path(ops).write_text(f"ivy:{key}:individual\n", encoding="utf-8")
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]
        env = {k: v for k, v in os.environ.items()
               if k not in ("MEMORY_FABRIC_TOKEN", "MEMORY_FABRIC_GATEWAY_DB")}
        server = subprocess.Popen(
            [sys.executable, "-m", "memorygovfabric", "--db", db, "serve", "--port", str(port),
             "--quiet", "--no-maintain", "--operators-file", ops],
            env=env, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
        self.addCleanup(server.wait, 10)
        self.addCleanup(server.terminate)
        base = f"http://127.0.0.1:{port}"
        for _ in range(100):
            try:
                urllib.request.urlopen(base + "/healthz", timeout=0.5)
                break
            except OSError as exc:
                if getattr(exc, "code", None):
                    break
                time.sleep(0.1)
        run = subprocess.run(
            ["node", str(SCRIPT.parent / "roles.mjs")], capture_output=True, text=True,
            timeout=120, env={**os.environ, "MF_URL": base, "MF_TOKEN": key,
                              "MF_PLAYWRIGHT": PLAYWRIGHT or "playwright"})
        self.assertEqual(run.returncode, 0, run.stderr + run.stdout)


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
