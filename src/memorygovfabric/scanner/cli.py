"""`memorygovfabric scan`, `scan-fixture` and `scan-triage`. None of them opens --db.

Exit codes, the same for every format:

    0  the scan completed and nothing reached --fail-on
    1  the scan completed and at least one untriaged finding reached --fail-on
    2  the source could not be read as configured (missing, unmapped, bad options)
    3  the scan did not complete (cancelled, deadline, max-records, or the
       source changed under it); findings are still written, and incompleteness
       takes precedence over a clean result
"""

from __future__ import annotations

__stability__ = "beta"

import argparse
import json
import sys
import time
from pathlib import Path
from typing import Any

from . import report as fmt
from . import triage
from .adapters import open_adapter
from .contract import SourceError
from .findings import SEVERITIES, SUSPECTED, VERIFIED, severity_at_least
from .run import scan

EXIT_CLEAN, EXIT_FINDINGS, EXIT_SOURCE, EXIT_INCOMPLETE = 0, 1, 2, 3


def add_parsers(add: Any) -> None:
    p = add("scan", cmd_scan,
            "Read-only health scan of a memory store (exit 0 clean, 1 findings, 2 bad source, "
            "3 incomplete); needs no --db")
    p.add_argument("--provider", required=True, choices=["jsonl", "sqlite", "postgres", "native"],
                   help="kind of store to read (read-only)")
    p.add_argument("--source", required=True,
                   help="file path (jsonl, sqlite, native) or postgresql:// URL")
    p.add_argument("--table", help="table to scan (sqlite, postgres)")
    p.add_argument("--order-by", help="keyset column for postgres paging (default: the id column)")
    p.add_argument("--mapping", help="JSON file mapping your field names onto the scanner's")
    p.add_argument("--tenant", help="scan only this tenant's records")
    p.add_argument("--allow-write-credential", action="store_true",
                   help="postgres: accept a role that can write the table (refused by default)")
    p.add_argument("--allow-unscoped-credential", action="store_true",
                   help="with --tenant: accept a read that is not confined to the tenant, "
                   "a postgres role row-level security does not confine or any file source "
                   "(refused by default)")
    p.add_argument("--report", action="append", default=[],
                   help="write a report; format from the suffix: .json .html .sarif .txt. "
                        "Repeatable")
    p.add_argument("--triage", help="triage state file: keeps status, notes and suppressions "
                                    "across scans")
    p.add_argument("--checkpoint", help="resume file; the scan continues from it if present")
    p.add_argument("--spill", help="directory for working files holding the cross-record "
                   "index and the findings, so memory does not grow with the record count; "
                   "the report keeps the most severe --report-findings and the full list is "
                   "written there as JSONL (no --previous)")
    p.add_argument("--report-findings", type=int, default=10_000,
                   help="with --spill, how many findings the report itself holds")
    p.add_argument("--previous", help="an earlier JSON report: unchanged records reuse findings")
    p.add_argument("--stale-days", type=int, help="flag servable records unchanged this long")
    p.add_argument("--max-records", type=int,
                   help="stop after this many records; the scan is reported partial (exit 3)")
    p.add_argument("--rate", type=float, help="at most this many records per second")
    p.add_argument("--deadline", type=float, help="stop after this many seconds (exit 3)")
    p.add_argument("--page-size", type=int, default=500, help="records read per page")
    p.add_argument("--fail-on", default="high", choices=SEVERITIES,
                   help="lowest severity of a verified finding that makes the exit code 1 "
                        "(default high)")
    p.add_argument("--fail-on-suspected", action="store_true",
                   help="also let suspected findings at --fail-on set exit code 1")
    p.add_argument("--now-ms", type=int, help=argparse.SUPPRESS)

    p = add("scan-fixture", cmd_scan_fixture,
            "Write the labelled scanner fixture and scan it: the first report, with no setup")
    p.add_argument("dir", help="directory to write the fixture and report into")
    p.add_argument("--seed", type=int, default=7, help="seed for the synthetic fixture")

    p = add("scan-triage", cmd_scan_triage,
            "Set a finding's triage status in a triage file (false_positive needs --expires-days)")
    p.add_argument("triage_file", help="triage state file (created if missing)")
    p.add_argument("finding_id", help="finding id from a report (F-...)")
    p.add_argument("--status", required=True,
                   choices=[s for s in triage.STATUSES if s != "resolved"],
                   help="new status (resolved is set only by a complete scan)")
    p.add_argument("--by", required=True, help="who is making the change")
    p.add_argument("--note", help="reviewer note kept in the finding's history")
    p.add_argument("--expires-days", type=float,
                   help="days until a suppression lapses and the finding reopens")


def _load_json(path: str | None, what: str) -> Any:
    if not path:
        return None
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise SourceError(f"cannot read {what} {path}: {exc}") from exc


def _exit_code(report: dict[str, Any], fail_on: str, suspected: bool) -> int:
    if report["completeness"]["status"] != "complete":
        return EXIT_INCOMPLETE
    kinds = {VERIFIED} | ({SUSPECTED} if suspected else set())

    def failing(f: dict[str, Any]) -> bool:
        return f["kind"] in kinds and severity_at_least(f["severity"], fail_on)

    if any(failing(f) for f in triage.active(report)):
        return EXIT_FINDINGS
    # A spilled scan's report holds only the most severe findings. Failing findings
    # beyond it were never triaged, so they count.
    counted = sum(n for kind, by_sev in report.get("counts", {}).items() if kind in kinds
                  for sev, n in by_sev.items() if severity_at_least(sev, fail_on))
    shown = sum(1 for f in report["findings"] if failing(f))
    return EXIT_FINDINGS if counted > shown else EXIT_CLEAN


def cmd_scan(_fabric: Any, args: argparse.Namespace) -> int:
    try:
        mapping = _load_json(args.mapping, "mapping")
        previous = _load_json(args.previous, "previous report")
        adapter = open_adapter(args.provider, args.source, mapping=mapping, table=args.table,
                               tenant=args.tenant, order_by=args.order_by,
                               allow_write_credential=args.allow_write_credential,
                               allow_unscoped_credential=args.allow_unscoped_credential)
    except SourceError as exc:
        print(f"scan: {exc}", file=sys.stderr)
        return EXIT_SOURCE
    try:
        result = scan(adapter, now_ms=args.now_ms, stale_days=args.stale_days,
                      page_size=args.page_size, max_records=args.max_records,
                      rate_per_s=args.rate, deadline_s=args.deadline,
                      checkpoint=args.checkpoint, previous=previous, spill=args.spill,
                      report_findings=args.report_findings)
    except (SourceError, ValueError) as exc:
        print(f"scan: {exc}", file=sys.stderr)
        return EXIT_SOURCE
    finally:
        adapter.close()
    report = result.to_json()
    if args.triage:
        state = triage.load(args.triage)
        triage.apply(state, report, now_ms=int(time.time() * 1000))
        triage.save(args.triage, state)
    try:
        for path in args.report:
            fmt.write(report, path)
    except ValueError as exc:
        print(f"scan: {exc}", file=sys.stderr)
        return EXIT_SOURCE
    if getattr(args, "json", False):
        print(fmt.to_json(report))
    else:
        sys.stdout.write(fmt.to_text(report))
        for path in args.report:
            print(f"wrote {path}")
    return _exit_code(report, args.fail_on, args.fail_on_suspected)


def cmd_scan_fixture(_fabric: Any, args: argparse.Namespace) -> int:
    from .fixtures import NOW_MS, evaluate, write

    paths = write(args.dir, seed=args.seed)
    mapping = json.loads(Path(paths["mapping"]).read_text(encoding="utf-8"))
    adapter = open_adapter("jsonl", paths["jsonl"], mapping=mapping)
    try:
        report = scan(adapter, now_ms=NOW_MS).to_json()
    finally:
        adapter.close()
    out = Path(args.dir)
    fmt.write(report, str(out / "report.json"))
    fmt.write(report, str(out / "report.html"))
    labels = json.loads(Path(paths["labels"]).read_text(encoding="utf-8"))["labels"]
    scores = evaluate(report, labels)
    sys.stdout.write(fmt.to_text(report, limit=5))
    print("\nper-rule result against the planted labels:")
    for rule, s in scores.items():
        p = "n/a" if s["precision"] is None else f"{s['precision']:.2f}"
        r = "n/a" if s["recall"] is None else f"{s['recall']:.2f}"
        print(f"  {rule:<14} precision {p:>4}  recall {r:>4}  (tp {s['tp']}, fp {s['fp']}, "
              f"fn {s['fn']})")
    (out / "evaluation.json").write_text(json.dumps(scores, indent=2), encoding="utf-8")
    print(f"\nwrote {out / 'report.html'}, {out / 'report.json'} and {out / 'evaluation.json'}")
    print(f"next: memorygovfabric scan --provider sqlite --source {paths['sqlite']} --table memories "
          f"--mapping {paths['mapping']} --report {out / 'sqlite.html'}")
    return EXIT_CLEAN


def cmd_scan_triage(_fabric: Any, args: argparse.Namespace) -> int:
    now = int(time.time() * 1000)
    expires = None if args.expires_days is None else now + int(args.expires_days * 86_400_000)
    try:
        state = triage.load(args.triage_file)
        triage.set_status(state, args.finding_id, args.status, by=args.by, now_ms=now,
                          note=args.note, expires_ms=expires)
    except (triage.TriageError, OSError, ValueError) as exc:
        print(f"scan-triage: {exc}", file=sys.stderr)
        return EXIT_SOURCE
    triage.save(args.triage_file, state)
    print(f"{args.finding_id}: {args.status}")
    return EXIT_CLEAN
