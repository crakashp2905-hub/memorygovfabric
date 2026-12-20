#!/usr/bin/env python3
"""The ledger for the product-completion master checklist (its §18).

    python tools/completion_ledger.py --check     # validate the ledger against the spec
    python tools/completion_ledger.py --write     # regenerate the rendered page
    python tools/completion_ledger.py --init      # create a ledger with every task NOT_STARTED
    python tools/completion_ledger.py --summary   # counts by section and status

The specification is ``docs/product/completion/CHECKLIST.md``, kept verbatim as
supplied. Every ``- [ ]`` item gets a stable id ``CP<section>-<index>``: its
section number and its position within that section, counted from 1. The spec is
frozen, so ids do not move. If it is ever revised, the revision is a new file and
a new ledger, not an edit that renumbers this one.

Statuses are the checklist's own (§18)::

    NOT_STARTED  IN_PROGRESS  DONE  FAILED  BLOCKED_RESOURCE  BLOCKED_EXTERNAL
    DEFERRED  NOT_APPLICABLE

and each task also carries the §1 classification REUSE / EXTEND / NEW / DEFER:
whether the work reuses something that exists, extends it, is new, or is
deferred.

The validator refuses a status the evidence cannot carry:

* ``DONE`` names evidence files that exist, at least one test that exists, and
  the 40-hex commit that verified it, which must be an ancestor of HEAD;
* ``FAILED`` names the evidence of the failure;
* ``BLOCKED_*`` says what it is blocked on, and ``DEFERRED`` and
  ``NOT_APPLICABLE`` say why;
* a REUSE classification names the existing code it reuses.

``--write`` also writes ``records.json``: one record per task with every field
§18 names (owner, status, prerequisites, evidence paths, test names, exact
command, verified SHA, environment, result, blocker). Fields a task does not
set are derived from what it does record (see ``record``), never invented.

Code existing is not DONE. DONE means the checkbox's own acceptance has
executable evidence.
"""

from __future__ import annotations

import sys as _sys
from pathlib import Path as _Path

_ROOT = _Path(__file__).resolve().parents[1]
if str(_ROOT) not in _sys.path:
    _sys.path.insert(0, str(_ROOT))
from benchmarks.commit_map import resolve as _resolve  # noqa: E402

import argparse
import json
import re
import subprocess
import sys
from collections import Counter
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
SPEC = ROOT / "docs" / "product" / "completion" / "CHECKLIST.md"
LEDGER = ROOT / "docs" / "product" / "completion" / "ledger.json"
PAGE = ROOT / "docs" / "product" / "completion" / "LEDGER.md"
SCHEMA_ID = "memory-fabric.completion-ledger.v1"

STATUSES = ("NOT_STARTED", "IN_PROGRESS", "DONE", "FAILED", "BLOCKED_RESOURCE",
            "BLOCKED_EXTERNAL", "DEFERRED", "NOT_APPLICABLE")
CLASSES = ("REUSE", "EXTEND", "NEW", "DEFER")
NEEDS_REASON = {"BLOCKED_RESOURCE", "BLOCKED_EXTERNAL", "DEFERRED", "NOT_APPLICABLE"}
TASK_FIELDS = {"status", "class", "reuses", "evidence", "tests", "verified_sha", "note",
               "blocked_on", "owner", "prerequisites", "command", "environment"}
RECORDS = ROOT / "docs" / "product" / "completion" / "records.json"
RECORD_FIELDS = ("id", "owner", "status", "prerequisites", "evidence", "tests", "command",
                 "verified_sha", "environment", "result", "blocker")

_SECTION = re.compile(r"^## (\d+)\. (.+?)\s*$")
_ITEM = re.compile(r"^- \[ \] (.+?)\s*$")
_SHA40 = re.compile(r"^[0-9a-f]{40}$")
_TEST = re.compile(r"^tests/test_[A-Za-z0-9_]+\.py(::[A-Za-z0-9_]+){0,2}$")


def parse_spec(path: Path = SPEC) -> dict[str, Any]:
    """Every checkbox in spec order, with its id, section and text."""
    tasks: dict[str, dict[str, Any]] = {}
    sections: dict[str, str] = {}
    section: str | None = None
    index = 0
    for line in path.read_text(encoding="utf-8").splitlines():
        heading = _SECTION.match(line)
        if heading:
            section = f"{int(heading.group(1)):02d}"
            sections[section] = heading.group(2)
            index = 0
            continue
        item = _ITEM.match(line)
        if item and section is not None:
            index += 1
            task_id = f"CP{section}-{index:02d}"
            tasks[task_id] = {"section": section, "text": item.group(1)}
    return {"tasks": tasks, "sections": sections}


def load(path: Path = LEDGER) -> dict[str, Any]:
    data: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
    return data


def init(spec: dict[str, Any]) -> dict[str, Any]:
    return {"schema": SCHEMA_ID, "spec": str(SPEC.relative_to(ROOT)),
            "baseline_sha": None,
            "tasks": {tid: {"status": "NOT_STARTED", "class": "NEW"} for tid in spec["tasks"]}}


def _is_ancestor(sha: str) -> bool:
    result = subprocess.run(["git", "merge-base", "--is-ancestor", _resolve(sha), "HEAD"], cwd=ROOT,
                            capture_output=True, check=False)
    return result.returncode == 0


def _test_exists(ref: str) -> bool:
    path, _, rest = ref.partition("::")
    file = ROOT / path
    if not file.is_file():
        return False
    if not rest:
        return True
    text = file.read_text(encoding="utf-8")
    return all(re.search(rf"\b(class|def) {re.escape(part)}\b", text) for part in rest.split("::"))


def validate(ledger: dict[str, Any], spec: dict[str, Any], *, history: bool = True) -> list[str]:
    errors: list[str] = []
    if ledger.get("schema") != SCHEMA_ID:
        errors.append(f"schema is {ledger.get('schema')!r}, expected {SCHEMA_ID}")
    tasks = ledger.get("tasks", {})
    missing = sorted(set(spec["tasks"]) - set(tasks))
    extra = sorted(set(tasks) - set(spec["tasks"]))
    errors += [f"{t}: in the spec but not in the ledger" for t in missing]
    errors += [f"{t}: in the ledger but not in the spec" for t in extra]
    for tid, task in tasks.items():
        if tid not in spec["tasks"]:
            continue
        unknown = set(task) - TASK_FIELDS
        if unknown:
            errors.append(f"{tid}: unknown fields {sorted(unknown)}")
        status, klass = task.get("status"), task.get("class")
        if status not in STATUSES:
            errors.append(f"{tid}: status {status!r} is not one of {STATUSES}")
        if klass not in CLASSES:
            errors.append(f"{tid}: class {klass!r} is not one of {CLASSES}")
        if klass == "REUSE" and not task.get("reuses"):
            errors.append(f"{tid}: REUSE names no existing code")
        for ref in task.get("reuses", []) + task.get("evidence", []):
            if not (ROOT / ref.split("::")[0]).exists():
                errors.append(f"{tid}: {ref} does not exist")
        for ref in task.get("tests", []):
            if not _TEST.match(ref) or not _test_exists(ref):
                errors.append(f"{tid}: test {ref} does not exist")
        if status == "DONE":
            if not task.get("evidence"):
                errors.append(f"{tid}: DONE names no evidence")
            if not task.get("tests"):
                errors.append(f"{tid}: DONE names no test")
            sha = task.get("verified_sha") or ""
            if not _SHA40.match(sha):
                errors.append(f"{tid}: DONE needs a 40-hex verified_sha")
            elif history and not _is_ancestor(sha):
                errors.append(f"{tid}: verified_sha {sha[:10]} is not an ancestor of HEAD")
        for pre in task.get("prerequisites", []):
            if pre not in spec["tasks"]:
                errors.append(f"{tid}: prerequisite {pre} is not a task")
            elif pre == tid:
                errors.append(f"{tid}: lists itself as a prerequisite")
            elif status == "DONE" and tasks.get(pre, {}).get("status") != "DONE":
                errors.append(f"{tid}: DONE while prerequisite {pre} is not")
        if status == "FAILED" and not task.get("evidence"):
            errors.append(f"{tid}: FAILED names no evidence of the failure")
        if status in NEEDS_REASON and not (task.get("blocked_on") or task.get("note")):
            errors.append(f"{tid}: {status} says neither what it is blocked on nor why")
        if status in {"BLOCKED_RESOURCE", "BLOCKED_EXTERNAL"} and not task.get("blocked_on"):
            errors.append(f"{tid}: {status} needs blocked_on")
    return errors


def record(ledger: dict[str, Any], tid: str) -> dict[str, Any]:
    """The full §18 record for one task: owner, status, prerequisites,
    evidence, tests, exact command, verified commit, environment, result and
    blocker.

    Fields a task does not set are derived, never invented: the owner and
    environment from the ledger's defaults, the command from the task's own
    tests, the result from its status and commit. A task with no tests has no
    command (None), and one that is not DONE has no passing result.
    """
    task = ledger["tasks"][tid]
    status = task["status"]
    tests = task.get("tests", [])
    command = task.get("command") or (
        "python -m pytest -q " + " ".join(sorted({t.split("::")[0] for t in tests}))
        if tests else None)
    sha = task.get("verified_sha") or None
    if status == "DONE":
        result = f"passed at {sha[:10]}, the commit recorded as verifying it" if sha else "DONE without a commit"
    elif status in {"BLOCKED_RESOURCE", "BLOCKED_EXTERNAL"}:
        result = "not run: blocked"
    elif status in {"DEFERRED", "NOT_APPLICABLE"}:
        result = f"not run: {status.lower()}"
    elif status == "FAILED":
        result = "failed"
    else:
        result = "open: " + (task.get("note") or "in progress")
    return {
        "id": tid,
        "owner": task.get("owner") or ledger.get("owner"),
        "status": status,
        "prerequisites": list(task.get("prerequisites", [])),
        "evidence": list(task.get("evidence", [])),
        "tests": list(tests),
        "command": command,
        "verified_sha": sha,
        "environment": task.get("environment") or (ledger.get("environment") if sha else None),
        "result": result,
        "blocker": task.get("blocked_on") or None,
    }


def records(ledger: dict[str, Any]) -> str:
    rows = [record(ledger, tid) for tid in ledger["tasks"]]
    return json.dumps({"schema": SCHEMA_ID + ".records", "fields": list(RECORD_FIELDS),
                       "tasks": rows}, indent=2) + "\n"


def summary(ledger: dict[str, Any], spec: dict[str, Any]) -> dict[str, Any]:
    by_status = Counter(t["status"] for t in ledger["tasks"].values())
    by_class = Counter(t["class"] for t in ledger["tasks"].values())
    by_section: dict[str, Counter[str]] = {}
    for tid, task in ledger["tasks"].items():
        by_section.setdefault(spec["tasks"][tid]["section"], Counter())[task["status"]] += 1
    return {"total": len(ledger["tasks"]), "by_status": dict(by_status),
            "by_class": dict(by_class),
            "by_section": {s: dict(c) for s, c in sorted(by_section.items())}}


def render(ledger: dict[str, Any], spec: dict[str, Any]) -> str:
    totals = summary(ledger, spec)
    lines = [
        "# Product completion ledger",
        "",
        "Generated by `python tools/completion_ledger.py --write` from "
        "[ledger.json](ledger.json); do not edit by hand. The spec is "
        "[CHECKLIST.md](CHECKLIST.md). A task is DONE only with evidence files, a test and "
        "the commit that verified it; code existing is not DONE.",
        "",
        f"Baseline: `{ledger.get('baseline_sha') or 'unset'}`. "
        f"{totals['total']} tasks: "
        + ", ".join(f"{s} {totals['by_status'].get(s, 0)}" for s in STATUSES
                    if totals["by_status"].get(s)) + ".",
        "",
        "| Section | " + " | ".join(STATUSES) + " |",
        "|---|" + "---:|" * len(STATUSES),
    ]
    for section, counts in totals["by_section"].items():
        lines.append(f"| {section}. {spec['sections'][section]} | "
                     + " | ".join(str(counts.get(s, 0) or "") for s in STATUSES) + " |")
    for section, title in spec["sections"].items():
        ids = [t for t, v in spec["tasks"].items() if v["section"] == section]
        if not ids:
            continue
        lines += ["", f"## {section}. {title}", "", "| ID | Status | Class | Task | Evidence / reason |",
                  "|---|---|---|---|---|"]
        for tid in ids:
            task = ledger["tasks"][tid]
            text = spec["tasks"][tid]["text"].replace("|", "\\|")
            if len(text) > 160:
                text = text[:157] + "…"
            refs = task.get("evidence", []) + task.get("tests", [])
            why = task.get("blocked_on") or task.get("note") or ""
            cell = ", ".join(f"`{r}`" for r in refs)
            if why:
                cell = f"{cell}; {why}" if cell else why
            if task.get("verified_sha"):
                cell += f" @ `{task['verified_sha'][:10]}`"
            lines.append(f"| {tid} | {task['status']} | {task['class']} | {text} | "
                         f"{cell.replace('|', '/')} |")
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--write", action="store_true")
    parser.add_argument("--init", action="store_true")
    parser.add_argument("--summary", action="store_true")
    parser.add_argument("--no-history", action="store_true",
                        help="skip checking that verified commits are ancestors of HEAD")
    args = parser.parse_args(argv)
    spec = parse_spec()
    if args.init:
        if LEDGER.exists():
            print(f"{LEDGER} exists; refusing to overwrite", file=sys.stderr)
            return 2
        LEDGER.write_text(json.dumps(init(spec), indent=2) + "\n", encoding="utf-8")
    ledger = load()
    if args.summary:
        print(json.dumps(summary(ledger, spec), indent=2))
    if args.write:
        PAGE.write_text(render(ledger, spec), encoding="utf-8")
        RECORDS.write_text(records(ledger), encoding="utf-8")
    if args.check:
        errors = validate(ledger, spec, history=not args.no_history)
        if not errors and PAGE.exists() and PAGE.read_text(encoding="utf-8") != render(ledger, spec):
            errors.append(f"{PAGE.relative_to(ROOT)} is stale; run --write")
        if not errors and (not RECORDS.exists()
                           or RECORDS.read_text(encoding="utf-8") != records(ledger)):
            errors.append(f"{RECORDS.relative_to(ROOT)} is stale; run --write")
        for key in ("owner", "environment"):
            if not ledger.get(key):
                errors.append(f"the ledger names no default {key}")
        for error in errors:
            print(error, file=sys.stderr)
        if errors:
            return 1
        print(f"ledger OK: {len(ledger['tasks'])} tasks")
    return 0


if __name__ == "__main__":
    sys.exit(main())
