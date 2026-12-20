"""Memory PRs reach people outside the process: a signed webhook and a dashboard view (CP10-08).

The webhook carries allowlisted fields only (no title, comment, scope or
evidence), is signed with HMAC-SHA256, and never blocks a review when the
receiver is slow or down. The dashboard reads the registry read-only.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

from memorygovfabric import MemoryFabric
from memorygovfabric import memory_prs as prs
from memorygovfabric.branching import Branches
from memorygovfabric.memory_prs import (SIGNATURE_HEADER, ProposalLedger, ProposalRefused,
                                        WebhookNotifier, snapshot)

OLD = "Pump P-4 runs at 30 bar."
NEW = "Pump P-4 runs at 25 bar."
SECRET = b"s" * 32
TITLE = "Correct P-4 rating"
COMMENT = "checked the nameplate on site"


class Receiver:
    def __init__(self, status: int = 200) -> None:
        self.bodies: list[tuple[bytes, dict[str, str]]] = []  # header names lower-cased
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self) -> None:  # noqa: N802
                body = self.rfile.read(int(self.headers["Content-Length"]))
                outer.bodies.append((body, {k.lower(): v for k, v in self.headers.items()}))
                self.send_response(status)
                self.send_header("Content-Length", "0")
                self.end_headers()

            def log_message(self, *args: object) -> None:
                return

        self.server = HTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}/hook"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self) -> None:
        self.server.shutdown()
        self.server.server_close()


class Base(unittest.TestCase):
    def setUp(self) -> None:
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.f = MemoryFabric(str(Path(self.dir.name) / "s.db"), auto_activate=True)
        self.addCleanup(self.f.close)
        self.m = self.f.remember("ana", OLD, scope="team")
        b = Branches(self.f)
        b.create("fix-p4", owner="ana", reviewers=("rev1",))
        with b.commit("fix-p4", "ana", "new rating") as c:
            c.revise(self.m, NEW)
        self.registry = Path(self.dir.name) / "prs.db"


class TheWebhook(Base):
    def test_each_step_is_posted_signed_with_allowlisted_fields_only(self) -> None:
        receiver = Receiver()
        self.addCleanup(receiver.close)
        hook = WebhookNotifier(receiver.url, SECRET)
        with ProposalLedger(self.f, self.registry, notify=hook) as ledger:
            p = ledger.open("fix-p4", "ana", TITLE, evidence=[self.m])
            ledger.review(p.proposal_id, "rev1", "approve", COMMENT)
        self.assertTrue(hook.flush(10))
        hook.close()
        self.assertEqual((hook.delivered, hook.failed, hook.dropped), (2, 0, 0))
        events = []
        for body, headers in receiver.bodies:
            expected = "sha256=" + hmac.new(SECRET, body, hashlib.sha256).hexdigest()
            self.assertEqual(headers[SIGNATURE_HEADER.lower()], expected)
            event = json.loads(body)
            self.assertLessEqual(set(event), set(prs.WEBHOOK_FIELDS))
            events.append(event)
            text = body.decode()
            for leak in (TITLE, COMMENT, self.m, OLD, NEW):
                self.assertNotIn(leak, text)
        self.assertEqual([e["event"] for e in events], ["opened", "reviewed"])
        self.assertEqual(events[1]["verdict"], "approve")
        self.assertEqual({e["proposal_id"] for e in events}, {p.proposal_id})

    def test_a_down_receiver_never_blocks_a_review(self) -> None:
        receiver = Receiver(status=500)
        self.addCleanup(receiver.close)
        hook = WebhookNotifier(receiver.url, SECRET)
        with ProposalLedger(self.f, self.registry, notify=hook) as ledger:
            p = ledger.open("fix-p4", "ana", TITLE)
            self.assertEqual(ledger.get(p.proposal_id).state, prs.OPEN)
        hook.close()
        self.assertEqual((hook.delivered, hook.failed), (0, 1))

    def test_a_full_queue_drops_and_counts(self) -> None:
        gate = threading.Event()

        def slow(request: object, timeout: float) -> object:
            gate.wait(5)
            raise OSError("down")

        hook = WebhookNotifier("https://hooks.example/x", SECRET, max_queue=1, opener=slow)
        for i in range(5):
            hook({"event": "opened", "proposal_id": str(i)})
        gate.set()
        hook.close()
        self.assertGreaterEqual(hook.dropped, 3)
        self.assertEqual(hook.delivered + hook.failed + hook.dropped, 5)

    def test_unsafe_configuration_is_refused(self) -> None:
        for url, secret in (("http://hooks.example/x", SECRET), ("file:///etc/passwd", SECRET),
                            ("https://hooks.example/x", b"short")):
            with self.subTest(url=url), self.assertRaises(ValueError):
                WebhookNotifier(url, secret)


class TheDashboardView(Base):
    def test_the_snapshot_reads_without_writing_and_omits_comments(self) -> None:
        with ProposalLedger(self.f, self.registry) as ledger:
            p = ledger.open("fix-p4", "ana", TITLE)
            ledger.review(p.proposal_id, "rev1", "approve", COMMENT)
        before = self.registry.read_bytes()
        view = snapshot(self.registry)
        self.assertEqual(self.registry.read_bytes(), before, "the view writes nothing")
        self.assertTrue(view["chain_intact"])
        self.assertEqual(view["states"], {"open": 1})
        row = view["proposals"][0]
        self.assertEqual((row["proposal_id"], row["approvals"], row["required_approvals"],
                          row["last_event"]), (p.proposal_id, 1, 1, "reviewed"))
        text = json.dumps(view)
        for leak in (COMMENT, self.m, OLD, NEW):
            self.assertNotIn(leak, text)
        self.assertEqual(snapshot(self.registry, "other-tenant")["proposals"], [])

    def test_a_read_only_ledger_refuses_writes_and_a_missing_file(self) -> None:
        with ProposalLedger(self.f, self.registry) as ledger:
            ledger.open("fix-p4", "ana", TITLE)
        with ProposalLedger(self.f, self.registry, read_only=True) as viewer:
            with self.assertRaises(ProposalRefused) as cm:
                viewer.open("fix-p4", "ana", "again")
            self.assertEqual(cm.exception.code, prs.NOT_PERMITTED)
        with self.assertRaises(Exception):
            snapshot(Path(self.dir.name) / "missing.db")
        self.assertFalse((Path(self.dir.name) / "missing.db").exists())

    def test_the_route_and_the_tab(self) -> None:
        from memorygovfabric.observability.server import Api

        saved = os.environ.pop("MEMORY_FABRIC_PR_REGISTRY", None)
        self.addCleanup(lambda: os.environ.pop("MEMORY_FABRIC_PR_REGISTRY", None)
                        if saved is None else os.environ.__setitem__(
                            "MEMORY_FABRIC_PR_REGISTRY", saved))
        api = Api(self.f)
        self.assertFalse(api.handle("/api/memory-prs", {})["configured"])
        with ProposalLedger(self.f, self.registry) as ledger:
            p = ledger.open("fix-p4", "ana", TITLE)
        os.environ["MEMORY_FABRIC_PR_REGISTRY"] = str(self.registry)
        view = api.handle("/api/memory-prs", {})
        self.assertTrue(view["configured"])
        self.assertEqual(view["proposals"][0]["proposal_id"], p.proposal_id)
        html = (Path(__file__).resolve().parents[1] / "src" / "memorygovfabric" / "observability"
                / "static" / "dashboard.html").read_text(encoding="utf-8")
        for needle in ('id="tab-memory-prs"', 'data-capability="memory.pull_requests"',
                       '"memory-prs": loadMemoryPrs', '"/api/memory-prs"'):
            self.assertIn(needle, html)


class TheCommandLine(Base):
    def test_pr_open_with_a_webhook_posts_the_step(self) -> None:
        import contextlib
        import io

        from memorygovfabric.cli import main

        receiver = Receiver()
        self.addCleanup(receiver.close)
        self.f.close()
        old = os.environ.get("MEMORY_FABRIC_PR_WEBHOOK_SECRET")
        os.environ["MEMORY_FABRIC_PR_WEBHOOK_SECRET"] = SECRET.decode()
        self.addCleanup(lambda: os.environ.pop("MEMORY_FABRIC_PR_WEBHOOK_SECRET", None)
                        if old is None else os.environ.__setitem__(
                            "MEMORY_FABRIC_PR_WEBHOOK_SECRET", old))
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            rc = main(["--db", str(Path(self.dir.name) / "s.db"), "pr", "open", "fix-p4",
                       "--actor", "ana", "--title", TITLE, "--registry", str(self.registry),
                       "--webhook", receiver.url])
        self.assertEqual(rc, 0, out.getvalue())
        self.assertEqual(len(receiver.bodies), 1)
        self.assertEqual(json.loads(receiver.bodies[0][0])["event"], "opened")

    def test_a_webhook_without_a_secret_is_refused(self) -> None:
        import contextlib
        import io

        from memorygovfabric.cli import main

        self.f.close()
        old = os.environ.pop("MEMORY_FABRIC_PR_WEBHOOK_SECRET", None)
        if old is not None:
            self.addCleanup(os.environ.__setitem__, "MEMORY_FABRIC_PR_WEBHOOK_SECRET", old)
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            rc = main(["--db", str(Path(self.dir.name) / "s.db"), "pr", "open", "fix-p4",
                       "--actor", "ana", "--registry", str(self.registry),
                       "--webhook", "https://hooks.example/x"])
        self.assertEqual(rc, 2)
        self.assertIn("MEMORY_FABRIC_PR_WEBHOOK_SECRET", out.getvalue())
        self.assertFalse(self.registry.exists())


if __name__ == "__main__":
    unittest.main()
