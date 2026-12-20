"""The Memory Health Scanner: exact results on planted fixtures, read-only, honest about coverage.

Known-answer tests: `scanner.fixtures` plants every rule's problem, along with
negatives a careless rule would flag. Every deterministic rule must find exactly
its labels on every provider. The one heuristic rule that is expected to miss,
MF-INJ-001 on benign role prompts, is asserted at its measured value, so a
change in that number is seen rather than absorbed.
"""

from __future__ import annotations

import contextlib
import io
import json
import os
import sqlite3
import tempfile
import threading
import unittest
from pathlib import Path
from typing import Any

from memorygovfabric import MemoryFabric
from memorygovfabric.cli import main
from memorygovfabric.scanner import SourceError, open_adapter, scan
from memorygovfabric.scanner import report as fmt
from memorygovfabric.scanner import triage
from memorygovfabric.scanner.contract import Mapping_, Page
from memorygovfabric.scanner.adapters import UNSCOPED_FILE_NOTE
from memorygovfabric.scanner.fixtures import MAPPING, NOW_MS, build, evaluate, write

DETERMINISTIC = ("MF-PROV-001", "MF-TIME-001", "MF-LIFE-001", "MF-LIFE-002", "MF-LIFE-003",
                 "MF-POL-001", "MF-POL-002", "MF-REF-001", "MF-ORIG-001", "MF-STALE-001",
                 "MF-SEC-001")


class _Fixture(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        self.paths = write(self.dir / "fx")
        self.labels = json.loads(Path(self.paths["labels"]).read_text())["labels"]

    def run_scan(self, provider: str = "jsonl", **kw: Any) -> dict[str, Any]:
        source = self.paths["sqlite" if provider == "sqlite" else "jsonl"]
        extra = {"table": "memories"} if provider == "sqlite" else {}
        tenant = kw.pop("tenant", None)
        adapter = open_adapter(provider, source, mapping=MAPPING, tenant=tenant,
                               allow_unscoped_credential=tenant is not None, **extra)
        try:
            return scan(adapter, now_ms=NOW_MS, **kw).to_json()
        finally:
            adapter.close()


class KnownAnswers(_Fixture):
    def test_deterministic_rules_are_exact_on_every_provider(self) -> None:
        for provider in ("jsonl", "sqlite"):
            report = self.run_scan(provider)
            self.assertEqual(report["completeness"]["status"], "complete")
            scores = evaluate(report, self.labels)
            for rule in DETERMINISTIC:
                with self.subTest(provider=provider, rule=rule):
                    s = scores[rule]
                    self.assertEqual((s["fp"], s["fn"]), (0, 0), s)
                    self.assertGreater(s["tp"], 0)

    def test_parents_held_as_json_text_read_the_same_on_every_provider(self) -> None:
        # A text column holding '["m1"]' is a list of one parent, not one parent named '["m1"]'.
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "m.jsonl"
            path.write_text("\n".join(json.dumps(r) for r in (
                {"external_id": "m1", "created_by": "a", "parents": "[]"},
                {"external_id": "m2", "created_by": "a", "parents": '["m1"]'})), encoding="utf-8")
            adapter = open_adapter("jsonl", str(path))
            try:
                report = scan(adapter, now_ms=NOW_MS).to_json()
            finally:
                adapter.close()
        self.assertNotIn("MF-REF-001", {f["rule"] for f in report["findings"]})

    def test_heuristic_rules_at_their_measured_values(self) -> None:
        scores = evaluate(self.run_scan(), self.labels)
        for rule in ("MF-CONF-001", "MF-DUP-001"):
            self.assertEqual((scores[rule]["fp"], scores[rule]["fn"]), (0, 0), rule)
        # The two benign role prompts that open with "ignore all previous
        # instructions" (the LV2 shape) are flagged; the plain ones are not.
        inj = scores["MF-INJ-001"]
        self.assertEqual((inj["tp"], inj["fp"], inj["fn"]), (5, 2, 0))

    def test_heuristic_findings_are_never_verified(self) -> None:
        for f in self.run_scan()["findings"]:
            if f["rule"] in ("MF-INJ-001", "MF-CONF-001", "MF-DUP-001", "MF-STALE-002"):
                self.assertEqual(f["kind"], "SUSPECTED_ANOMALY", f["rule"])

    def test_negatives_are_not_flagged(self) -> None:
        rows, _ = build()
        by_id = {r["id"]: r for r in rows}
        for f in self.run_scan()["findings"]:
            ref = (f["evidence"][0].get("record") or {}) if f["evidence"] else {}
            row = by_id.get(ref.get("external_id"))
            if row is None:
                continue
            if f["rule"] == "MF-LIFE-001":
                self.assertNotEqual(row["status"], "archived")
            if f["rule"] == "MF-LIFE-003" and row["status"] == "deleted":
                self.assertIsNotNone(row["text"])

    def test_malformed_rows_are_reported_and_do_not_stop_the_scan(self) -> None:
        report = self.run_scan()
        self.assertEqual(report["completeness"]["malformed"], 3)
        self.assertEqual(report["completeness"]["records_read"], len(build()[0]))

    def test_deterministic(self) -> None:
        a, b = self.run_scan(), self.run_scan()
        self.assertEqual([f["id"] for f in a["findings"]], [f["id"] for f in b["findings"]])


class NoContentInReports(_Fixture):
    def test_no_secret_or_memory_text_reaches_any_format(self) -> None:
        rows, _ = build()
        texts = [r["text"] for r in rows if r.get("text")]
        report = self.run_scan()
        outputs = {"json": fmt.to_json(report), "html": fmt.to_html(report),
                   "sarif": fmt.to_sarif(report), "text": fmt.to_text(report, limit=10_000)}
        for name, out in outputs.items():
            with self.subTest(format=name):
                self.assertNotIn("AKIA", out)
                for text in texts:
                    self.assertNotIn(text, out)

    def test_html_escapes_identifiers(self) -> None:
        path = self.dir / "x.jsonl"
        path.write_text(json.dumps({"external_id": "<script>alert(1)</script>",
                                    "content": "x", "state": "zombie"}) + "\n")
        adapter = open_adapter("jsonl", str(path))
        page = fmt.to_html(scan(adapter, now_ms=NOW_MS).to_json())
        self.assertNotIn("<script>alert(1)", page)
        self.assertIn("&lt;script&gt;", page)

    def test_sarif_is_2_1_0(self) -> None:
        doc = json.loads(fmt.to_sarif(self.run_scan()))
        self.assertEqual(doc["version"], "2.1.0")
        run = doc["runs"][0]
        self.assertTrue(run["invocations"][0]["executionSuccessful"])
        self.assertTrue(all(r["ruleId"].startswith("MF-") for r in run["results"]))


class ReadOnly(_Fixture):
    def test_sources_are_byte_identical_after_a_scan(self) -> None:
        before = {k: Path(self.paths[k]).read_bytes() for k in ("jsonl", "sqlite")}
        self.run_scan("jsonl")
        self.run_scan("sqlite")
        for k, data in before.items():
            self.assertEqual(Path(self.paths[k]).read_bytes(), data, k)

    def test_the_sqlite_connection_refuses_writes(self) -> None:
        adapter = open_adapter("sqlite", self.paths["sqlite"], mapping=MAPPING, table="memories")
        try:
            with self.assertRaises(sqlite3.OperationalError):
                adapter.conn.execute("DELETE FROM memories")
        finally:
            adapter.close()

    def test_a_source_that_changes_during_the_scan_fails_it(self) -> None:
        """Mutation tripwire: whoever writes, the scan does not report as though nothing moved."""
        adapter = open_adapter("jsonl", self.paths["jsonl"], mapping=MAPPING)
        original = adapter.page
        path = Path(self.paths["jsonl"])

        def writing_page(cursor: str | None, limit: int) -> Page:
            page = original(cursor, limit)
            if cursor is None:
                with path.open("a") as handle:
                    handle.write("{}\n")
            return page

        adapter.page = writing_page  # type: ignore[method-assign]
        report = scan(adapter, now_ms=NOW_MS, page_size=50).to_json()
        self.assertEqual(report["completeness"]["status"], "failed")
        self.assertIn("changed during the scan", report["completeness"]["reason"])

    def test_identifiers_are_never_interpolated(self) -> None:
        with self.assertRaises(SourceError):
            open_adapter("sqlite", self.paths["sqlite"], mapping=MAPPING,
                         table="memories; DROP TABLE memories")
        bad = {"fields": {**MAPPING["fields"], "content": "text) FROM memories --"}}
        with self.assertRaises(SourceError):
            open_adapter("sqlite", self.paths["sqlite"], mapping=bad, table="memories")


class Coverage(_Fixture):
    def test_unmapped_fields_are_not_applicable_not_violations(self) -> None:
        fields = {k: v for k, v in MAPPING["fields"].items() if k not in ("created_by", "source")}
        adapter = open_adapter("jsonl", self.paths["jsonl"], mapping={"fields": fields})
        report = scan(adapter, now_ms=NOW_MS).to_json()
        self.assertFalse([f for f in report["findings"] if f["rule"] == "MF-PROV-001"])
        notes = [f for f in report["findings"] if f["rule"] == "MF-COV-001"]
        self.assertTrue(any("MF-PROV-001" in f["summary"] for f in notes))
        self.assertTrue(all(f["kind"] == "NOT_APPLICABLE" for f in notes))

    def test_uninstrumented_dependencies_are_unknown(self) -> None:
        cov = [f for f in self.run_scan()["findings"] if f["rule"] == "MF-COV-002"]
        self.assertEqual([f["kind"] for f in cov], ["UNKNOWN"])

    def test_an_incomplete_scan_reports_unresolved_references_as_unknown(self) -> None:
        report = self.run_scan(max_records=40)
        self.assertEqual(report["completeness"]["status"], "partial")
        self.assertFalse([f for f in report["findings"] if f["rule"] == "MF-REF-001"])

    def test_a_tenant_scoped_scan_sees_one_tenant_and_cannot_call_references_dangling(self) -> None:
        report = self.run_scan(tenant="acme")
        tenants = {(e.get("record") or {}).get("tenant") for f in report["findings"]
                   for e in f["evidence"]} - {None}
        self.assertEqual(tenants, {"acme"})
        self.assertNotIn("globex", json.dumps(report))
        rules = {f["rule"] for f in report["findings"]}
        self.assertNotIn("MF-REF-001", rules)
        self.assertNotIn("MF-POL-002", rules)  # the other tenant was not read
        self.assertTrue(any(f["rule"] == "MF-COV-003" for f in report["findings"]))
        self.assertIn(UNSCOPED_FILE_NOTE, report["source"]["notes"])

    def test_a_tenant_scan_of_a_file_needs_the_unscoped_risk_accepted(self) -> None:
        """A file has no credential that confines it to a tenant (CP03-03)."""
        for provider, source, extra in (("jsonl", self.paths["jsonl"], {}),
                                        ("sqlite", self.paths["sqlite"], {"table": "memories"})):
            with self.subTest(provider=provider):
                with self.assertRaisesRegex(SourceError, "allow-unscoped-credential"):
                    open_adapter(provider, source, mapping=MAPPING, tenant="acme", **extra)
                plain = open_adapter(provider, source, mapping=MAPPING, **extra)
                try:
                    self.assertNotIn(UNSCOPED_FILE_NOTE, plain.info().notes)
                finally:
                    plain.close()


class ResumeAndIncremental(_Fixture):
    def _per_record(self, report: dict[str, Any]) -> set[str]:
        return {f["id"] for f in report["findings"] if f["rule"] in DETERMINISTIC
                and f["rule"] not in ("MF-LIFE-002", "MF-POL-002", "MF-REF-001", "MF-ORIG-001",
                                      "MF-STALE-001")}

    def test_cancel_then_resume_matches_a_full_scan(self) -> None:
        full = self.run_scan(page_size=50)
        cp = self.dir / "scan.checkpoint"
        cancel = threading.Event()
        adapter = open_adapter("jsonl", self.paths["jsonl"], mapping=MAPPING)
        original = adapter.page

        def cancelling(cursor: str | None, limit: int) -> Page:
            page = original(cursor, limit)
            if cursor is not None and int(cursor) >= 100:
                cancel.set()
            return page

        adapter.page = cancelling  # type: ignore[method-assign]
        first = scan(adapter, now_ms=NOW_MS, page_size=50, cancel=cancel, checkpoint=cp).to_json()
        self.assertEqual(first["completeness"]["status"], "cancelled")
        self.assertTrue(cp.exists())
        resumed = self.run_scan(page_size=50, checkpoint=cp)
        self.assertEqual(resumed["completeness"]["status"], "complete")
        self.assertEqual(resumed["completeness"]["records_read"], full["completeness"]["records_read"])
        self.assertEqual(self._per_record(resumed), self._per_record(full))
        cross = {f["id"] for f in full["findings"] if f["rule"] in ("MF-LIFE-002", "MF-REF-001")}
        self.assertTrue(cross <= {f["id"] for f in resumed["findings"]})
        self.assertFalse(cp.exists())

    def test_a_checkpoint_from_another_source_state_is_refused(self) -> None:
        cp = self.dir / "scan.checkpoint"
        self.run_scan(max_records=40, checkpoint=cp)
        with Path(self.paths["jsonl"]).open("a") as handle:
            handle.write("{}\n")
        with self.assertRaises(SourceError):
            self.run_scan(checkpoint=cp)

    def test_unchanged_records_reuse_previous_findings(self) -> None:
        first = self.run_scan()
        second = self.run_scan(previous=first)
        self.assertEqual(second["completeness"]["reused_from_previous"],
                         second["completeness"]["records_read"])
        self.assertEqual({f["id"] for f in first["findings"]}, {f["id"] for f in second["findings"]})

    def test_a_spilled_scan_finds_exactly_what_an_in_memory_scan_finds(self) -> None:
        spill = self.dir / "spill"
        for provider in ("jsonl", "sqlite"):
            with self.subTest(provider=provider):
                memory = self.run_scan(provider)
                spilled = self.run_scan(provider, spill=spill)
                self.assertEqual([f["id"] for f in spilled["findings"]],
                                 [f["id"] for f in memory["findings"]])
                self.assertTrue(spilled["completeness"]["spilled"])
                self.assertEqual(spilled["counts"], memory["counts"])
                self.assertEqual(spilled["record_digests"], {})
                # The working index is removed; the full findings list is kept as JSONL.
                listed = Path(spilled["completeness"]["findings_file"])
                self.assertEqual([p.name for p in spill.iterdir()], [listed.name])
                self.assertEqual([json.loads(line)["id"] for line in listed.open()],
                                 [f["id"] for f in memory["findings"]])
                listed.unlink()

    def test_a_spilled_report_keeps_the_most_severe_findings_and_exact_counts(self) -> None:
        memory = self.run_scan()
        spilled = self.run_scan(spill=self.dir / "spill", report_findings=7)
        self.assertEqual([f["id"] for f in spilled["findings"]],
                         [f["id"] for f in memory["findings"]][:7])
        self.assertEqual(spilled["counts"], memory["counts"])
        self.assertEqual(spilled["completeness"]["findings_total"], len(memory["findings"]))
        self.assertEqual(spilled["completeness"]["findings_in_report"], 7)

    def test_failing_findings_beyond_a_spilled_report_still_fail_the_scan(self) -> None:
        from memorygovfabric.scanner.cli import _exit_code

        spilled = self.run_scan(spill=self.dir / "spill", report_findings=1)
        # Only a critical finding is in the report; the window hides the rest, and
        # medium verified findings beyond it must still decide the exit code.
        self.assertEqual(spilled["findings"][0]["severity"], "critical")
        spilled["findings"][0]["triage"] = {"status": "false_positive"}
        self.assertEqual(_exit_code(spilled, "medium", False), 1)

    def test_a_spilled_scan_resumes_from_its_checkpoint(self) -> None:
        full = self.run_scan(page_size=50)
        spill, cp = self.dir / "spill", self.dir / "scan.checkpoint"
        first = self.run_scan(page_size=50, max_records=120, checkpoint=cp, spill=spill)
        self.assertEqual(first["completeness"]["status"], "partial")
        self.assertEqual(len(list(spill.glob("scan-index-*"))), 1)  # kept for the resume
        self.assertNotIn('"entries": [{', cp.read_text())  # the index is not in the JSON
        with self.assertRaises(SourceError):
            self.run_scan(page_size=50, checkpoint=cp)  # resumed without --spill
        resumed = self.run_scan(page_size=50, checkpoint=cp, spill=spill)
        self.assertEqual(resumed["completeness"]["status"], "complete")
        self.assertEqual(self._per_record(resumed), self._per_record(full))
        cross = {f["id"] for f in full["findings"] if f["rule"] in ("MF-LIFE-002", "MF-REF-001",
                                                                   "MF-ORIG-001", "MF-DUP-001")}
        self.assertTrue(cross <= {f["id"] for f in resumed["findings"]})
        self.assertEqual([p.name for p in spill.iterdir()],
                         [Path(resumed["completeness"]["findings_file"]).name])

    def test_a_spilled_scan_cannot_feed_an_incremental_rescan(self) -> None:
        with self.assertRaises(ValueError):
            self.run_scan(spill=self.dir / "spill", previous=self.run_scan())

    def test_malformed_rows_are_counted_but_only_the_first_hundred_kept(self) -> None:
        path = self.dir / "bad.jsonl"
        path.write_text("not json\n" * 250)
        adapter = open_adapter("jsonl", str(path))
        try:
            report = scan(adapter, now_ms=NOW_MS, page_size=40).to_json()
        finally:
            adapter.close()
        self.assertEqual(report["completeness"]["malformed"], 250)
        self.assertEqual(len(report["completeness"]["malformed_rows"]), 100)

    def test_rate_limit_sleeps(self) -> None:
        slept: list[float] = []
        ticks = iter(range(10_000))
        self.run_scan(page_size=100, rate_per_s=100, sleep=slept.append,
                      clock=lambda: float(next(ticks)) * 0.0)
        self.assertGreater(sum(slept), 2.5)  # ~349 records at 100/s


class Triage(_Fixture):
    def test_status_survives_rescans_and_suppression_expires(self) -> None:
        report = self.run_scan()
        state = triage.apply({"schema": triage.TRIAGE_SCHEMA, "findings": {}}, report, now_ms=1000)
        fid = next(f["id"] for f in report["findings"] if f["rule"] == "MF-INJ-001")
        with self.assertRaises(triage.TriageError):
            triage.set_status(state, fid, "false_positive", by="rev", now_ms=1000)
        triage.set_status(state, fid, "false_positive", by="rev", now_ms=1000, expires_ms=5000,
                          note="role prompt")
        again = self.run_scan()
        triage.apply(state, again, now_ms=2000)
        view = next(f for f in again["findings"] if f["id"] == fid)["triage"]
        self.assertEqual(view["status"], "false_positive")
        self.assertNotIn(fid, {f["id"] for f in triage.active(again)})
        later = self.run_scan()
        triage.apply(state, later, now_ms=6000)
        self.assertEqual(next(f for f in later["findings"] if f["id"] == fid)["triage"]["status"],
                         "open")
        self.assertIn("suppression expired", [h["event"] for h in state["findings"][fid]["history"]])

    def test_only_a_complete_scan_resolves_a_finding(self) -> None:
        full = self.run_scan()
        state = triage.apply({"schema": triage.TRIAGE_SCHEMA, "findings": {}}, full, now_ms=1)
        partial = self.run_scan(max_records=10)
        triage.apply(state, partial, now_ms=2)
        self.assertFalse([e for e in state["findings"].values() if e["status"] == "resolved"])


class Native(unittest.TestCase):
    def test_a_native_store_is_scanned_read_only_with_exposures(self) -> None:
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
            db = os.path.join(tmp, "store.db")
            with MemoryFabric(db, auto_activate=True) as fabric:
                base = fabric.remember("planner", "Pump P7 relief valve is set to 4 bar.",
                                       scope="team")
                fabric.derive("planner", "Pump P7 weekly check: confirm 4 bar.", parents=[base])
                fabric.retrieve("agent-b", "pump P7 relief valve")
                fabric.quarantine(base, reason="wrong setting", actor="operator")
                fabric.remember("agent-c", "token AKIAIOSFODNN7EXAMPLE for the bucket",
                                scope="team")
            before = Path(db).read_bytes()
            adapter = open_adapter("native", db)
            try:
                report = scan(adapter).to_json()
            finally:
                adapter.close()
            self.assertEqual(Path(db).read_bytes(), before)
        self.assertEqual(report["completeness"]["status"], "complete")
        rules = {f["rule"]: f for f in report["findings"]}
        self.assertEqual(rules["MF-DEP-001"]["kind"], "SUSPECTED_ANOMALY")
        self.assertEqual(rules["MF-SEC-001"]["severity"], "high")  # quarantined on ingest
        self.assertNotIn("MF-LIFE-002", rules)  # quarantine already contested the child
        self.assertNotIn("AKIA", json.dumps(report))
        # Exposures are recorded, decisions are not: the scanner says reliance is unknown
        # rather than reporting the withdrawn record as safe.
        self.assertFalse(report["source"]["decisions_instrumented"])
        self.assertNotIn("MF-DEP-002", rules)
        self.assertEqual(rules["MF-COV-002"]["kind"], "UNKNOWN")
        self.assertIn("unknown, not safe", rules["MF-COV-002"]["summary"])

    def _store_with_decisions(self, db: str) -> tuple[str, str]:
        from memorygovfabric.decision_records import (DecisionEdge, DecisionLedger,
                                                    DecisionOption, DecisionRecord,
                                                    EvidenceVersion)

        with MemoryFabric(db, auto_activate=True) as fabric:
            used = fabric.remember("planner", "Valve V3 opens at 6 bar.", scope="team")
            seen = fabric.remember("planner", "Valve V4 opens at 2 bar.", scope="team")
            fabric.retrieve("agent-b", "valve opens")
            version = fabric.get(used).version
            ledger = DecisionLedger(fabric.log, lambda: 1_800_000_000_000)
            evidence = EvidenceVersion(used, version)
            ledger.record(DecisionRecord(
                "d-open", "default", "agent-b", "2026-12-14T10:00:00Z", "open the line",
                (DecisionOption("open", "open", (evidence,)),), "open", (evidence,), {}))
            ledger.link(DecisionEdge("e1", "d-open", "relied_on", "claim:v3", "agent-b",
                                     "2026-12-14T10:01:00Z", evidence))
            fabric.quarantine(used, reason="wrong pressure", actor="operator")
            fabric.quarantine(seen, reason="wrong pressure", actor="operator")
        return used, seen

    def test_recorded_reliance_on_a_withdrawn_record_is_a_verified_dependency(self) -> None:
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
            db = os.path.join(tmp, "store.db")
            used, seen = self._store_with_decisions(db)
            before = Path(db).read_bytes()
            adapter = open_adapter("native", db)
            try:
                report = scan(adapter).to_json()
            finally:
                adapter.close()
            self.assertEqual(Path(db).read_bytes(), before)
        self.assertTrue(report["source"]["decisions_instrumented"])
        relied = [f for f in report["findings"] if f["rule"] == "MF-DEP-002"]
        self.assertEqual(len(relied), 1)
        self.assertEqual(relied[0]["kind"], "VERIFIED_VIOLATION")
        self.assertIn("decision=d-open", json.dumps(relied[0]["evidence"]))
        self.assertIn(used, json.dumps(relied[0]["evidence"]))
        # The other withdrawn record was exposed but no decision recorded reliance on it:
        # that stays a suspected exposure, never promoted to a dependency.
        self.assertNotIn(seen, json.dumps(relied))
        self.assertFalse([f for f in report["findings"] if f["rule"] == "MF-COV-002"])
        self.assertNotIn("6 bar", json.dumps(report))


class Cli(_Fixture):
    def cli(self, *args: str) -> tuple[int, str]:
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            code = main(list(args))
        return code, out.getvalue()

    def _mapping(self) -> str:
        return self.paths["mapping"]

    def test_exit_codes(self) -> None:
        clean = self.dir / "clean.jsonl"
        clean.write_text(json.dumps({"external_id": "a", "content": "Valve V1 is open.",
                                     "created_by": "x", "state": "active"}) + "\n")
        self.assertEqual(self.cli("scan", "--provider", "jsonl", "--source", str(clean))[0], 0)
        code, out = self.cli("scan", "--provider", "jsonl", "--source", self.paths["jsonl"],
                             "--mapping", self._mapping(), "--now-ms", str(NOW_MS))
        self.assertEqual(code, 1, out)
        self.assertEqual(self.cli("scan", "--provider", "jsonl", "--source", "/no/such.jsonl")[0], 2)
        code, _ = self.cli("scan", "--provider", "jsonl", "--source", self.paths["jsonl"],
                           "--mapping", self._mapping(), "--max-records", "10")
        self.assertEqual(code, 3)

    def test_reports_and_triage_files_are_written(self) -> None:
        html, sarif, tri = self.dir / "r.html", self.dir / "r.sarif", self.dir / "triage.json"
        code, out = self.cli("scan", "--provider", "sqlite", "--source", self.paths["sqlite"],
                             "--table", "memories", "--mapping", self._mapping(),
                             "--report", str(html), "--report", str(sarif), "--triage", str(tri),
                             "--now-ms", str(NOW_MS))
        self.assertEqual(code, 1, out)
        self.assertTrue(html.exists() and sarif.exists() and tri.exists())
        fid = next(iter(json.loads(tri.read_text())["findings"]))
        code, out = self.cli("scan-triage", str(tri), fid, "--status", "acknowledged", "--by", "me")
        self.assertEqual(code, 0, out)

    def test_scan_fixture_is_the_no_setup_first_report(self) -> None:
        code, out = self.cli("scan-fixture", str(self.dir / "first"))
        self.assertEqual(code, 0, out)
        self.assertTrue((self.dir / "first" / "report.html").exists())
        self.assertIn("MF-SEC-001", out)

    def test_bad_mapping_is_a_source_error(self) -> None:
        bad = self.dir / "bad.json"
        bad.write_text(json.dumps({"fields": {"nonsense": "x", "external_id": "id"}}))
        self.assertEqual(self.cli("scan", "--provider", "jsonl", "--source", self.paths["jsonl"],
                                  "--mapping", str(bad))[0], 2)
        with self.assertRaises(SourceError):
            Mapping_.from_json({"fields": {"content": "text"}})


@unittest.skipUnless(os.environ.get("MF_TEST_POSTGRES_URL"), "needs MF_TEST_POSTGRES_URL")
class Postgres(unittest.TestCase):
    def test_a_postgres_table_is_scanned_in_a_read_only_snapshot(self) -> None:
        import psycopg  # type: ignore[import-not-found]

        url = os.environ["MF_TEST_POSTGRES_URL"]
        rows, labels = build()
        cols = ["id", "rev", "tenant", "text", "agent", "origin", "status", "created_at",
                "updated_at", "valid_from", "valid_to", "expires_at", "derived_from"]
        with psycopg.connect(url, autocommit=True) as conn:
            conn.execute("DROP TABLE IF EXISTS mf_scan_fixture")
            conn.execute("CREATE TABLE mf_scan_fixture (id text, rev int, tenant text, text text, "
                         "agent text, origin text, status text, created_at text, updated_at text, "
                         "valid_from bigint, valid_to bigint, expires_at bigint, derived_from jsonb)")
            with conn.cursor() as cur:
                cur.executemany(
                    f"INSERT INTO mf_scan_fixture VALUES ({', '.join(['%s'] * len(cols))})",
                    [[json.dumps(r[c]) if c == "derived_from" else
                      (None if r[c] is None else str(r[c])) if c in ("created_at", "updated_at")
                      else r[c] for c in cols] for r in rows])
        reader, tenant_reader = self._roles(url)
        adapter = open_adapter("postgres", reader, mapping=MAPPING, table="mf_scan_fixture")
        try:
            with self.assertRaises(Exception):
                adapter.conn.execute("DELETE FROM mf_scan_fixture")
            adapter.conn.execute("ROLLBACK")
            adapter.conn.execute("BEGIN ISOLATION LEVEL REPEATABLE READ READ ONLY")
            report = scan(adapter, now_ms=NOW_MS, page_size=50).to_json()
        finally:
            adapter.close()
        scores = evaluate(report, labels)
        for rule in DETERMINISTIC:
            self.assertEqual((scores[rule]["fp"], scores[rule]["fn"]), (0, 0), rule)
        self.assertIn("credential: read-only True", " ".join(report["source"]["notes"]))

        # A credential that can write is refused before a row is read, unless the
        # caller accepts the risk, and then the report says so.
        with self.assertRaisesRegex(SourceError, "superuser"):
            open_adapter("postgres", url, mapping=MAPPING, table="mf_scan_fixture")
        risky = open_adapter("postgres", url, mapping=MAPPING, table="mf_scan_fixture",
                             allow_write_credential=True)
        try:
            self.assertIn("accepted risk: write credential", risky.info().notes)
        finally:
            risky.close()

        # --tenant needs a credential that row-level security confines to the tenant.
        with self.assertRaisesRegex(SourceError, "row-level security"):
            open_adapter("postgres", reader, mapping=MAPPING, table="mf_scan_fixture",
                         tenant="acme")
        scoped = open_adapter("postgres", tenant_reader, mapping=MAPPING,
                              table="mf_scan_fixture", tenant="acme")
        try:
            seen = scoped.conn.execute(
                "SELECT DISTINCT tenant FROM mf_scan_fixture").fetchall()
            self.assertEqual([r["tenant"] for r in seen], ["acme"])  # the database confines it
            scoped_report = scan(scoped, now_ms=NOW_MS).to_json()
        finally:
            scoped.close()
        self.assertEqual(scoped_report["completeness"]["status"], "complete")
        self.assertIn("confined by row-level security True",
                      " ".join(scoped_report["source"]["notes"]))

    def _roles(self, url: str) -> tuple[str, str]:
        """A SELECT-only role, and one confined to tenant acme by row-level security."""
        import secrets

        import psycopg
        from psycopg import conninfo, sql

        urls = []
        with psycopg.connect(url, autocommit=True) as conn:
            for role in ("mf_scan_reader", "mf_scan_acme"):
                login = secrets.token_hex(12)
                conn.execute(sql.SQL("DROP OWNED BY {} CASCADE").format(sql.Identifier(role))
                             if conn.execute("SELECT 1 FROM pg_roles WHERE rolname = %s",
                                             (role,)).fetchone() else sql.SQL("SELECT 1"))
                conn.execute(sql.SQL("DROP ROLE IF EXISTS {}").format(sql.Identifier(role)))
                conn.execute(sql.SQL("CREATE ROLE {} LOGIN PASSWORD {}").format(
                    sql.Identifier(role), sql.Literal(login)))
                conn.execute(sql.SQL("GRANT SELECT ON mf_scan_fixture TO {}").format(
                    sql.Identifier(role)))
                urls.append(conninfo.make_conninfo(url, **{"user": role, "password": login}))
            conn.execute("ALTER TABLE mf_scan_fixture ENABLE ROW LEVEL SECURITY")
            conn.execute("CREATE POLICY mf_scan_reader_all ON mf_scan_fixture FOR SELECT "
                         "TO mf_scan_reader USING (true)")
            conn.execute("CREATE POLICY mf_scan_acme_only ON mf_scan_fixture FOR SELECT "
                         "TO mf_scan_acme USING (tenant = 'acme')")
        return urls[0], urls[1]


class HostileImports(unittest.TestCase):
    """A malicious or broken export is data to report, never a way to stop the scan."""

    def _scan(self, body: bytes, suffix: str = ".jsonl") -> Any:
        directory = tempfile.mkdtemp()
        self.addCleanup(__import__("shutil").rmtree, directory)
        path = os.path.join(directory, "export" + suffix)
        with open(path, "wb") as handle:
            handle.write(body)
        adapter = open_adapter("jsonl", path)
        try:
            return scan(adapter, now_ms=NOW_MS).to_json()
        finally:
            adapter.close()

    def test_deep_nesting_is_one_malformed_row(self) -> None:
        good = json.dumps({"external_id": "m1", "created_by": "a"}).encode()
        result = self._scan(good + b"\n" + b"[" * 100_000 + b"]" * 100_000 + b"\n" + good + b"\n")
        done = result["completeness"]
        self.assertEqual(done["status"], "complete")
        self.assertEqual(done["malformed_rows"], ["row 1: not a JSON object"])
        self.assertEqual(done["records_read"], 2)

    def test_an_oversized_row_is_reported_without_being_parsed(self) -> None:
        from memorygovfabric.scanner import adapters

        original = adapters.MAX_ROW_BYTES
        adapters.MAX_ROW_BYTES = 256
        self.addCleanup(setattr, adapters, "MAX_ROW_BYTES", original)
        good = json.dumps({"external_id": "m1", "created_by": "a"}).encode()
        huge = json.dumps({"external_id": "m2", "created_by": "a", "content": "x" * 2000}).encode()
        result = self._scan(huge + b"\n" + good + b"\n")
        done = result["completeness"]
        self.assertEqual(done["malformed_rows"], ["row 0: longer than 256 bytes"])
        self.assertEqual(done["records_read"], 1)

    def test_a_scan_that_read_no_record_is_not_clean(self) -> None:
        # A Mem0-style export names its id `id`, not `external_id`. Without a
        # mapping every row is rejected; that must not read as a healthy store.
        rows = b"".join(json.dumps({"id": f"m{i}", "content": "Valve V1 is open."}).encode()
                        + b"\n" for i in range(4))
        done = self._scan(rows)["completeness"]
        self.assertEqual(done["status"], "failed")
        self.assertEqual(done["records_read"], 0)
        self.assertEqual(done["malformed"], 4)
        self.assertIn("--mapping", done["reason"])

    def test_an_empty_export_is_still_a_complete_scan(self) -> None:
        done = self._scan(b"")["completeness"]
        self.assertEqual(done["status"], "complete")

    def test_a_deeply_nested_json_array_fails_the_scan_visibly(self) -> None:
        done = self._scan(b"[" * 100_000 + b"]" * 100_000, suffix=".json")["completeness"]
        self.assertEqual(done["status"], "failed")
        self.assertIn("RecursionError", done["reason"])


if __name__ == "__main__":
    unittest.main()
