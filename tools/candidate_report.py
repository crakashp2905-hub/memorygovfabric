"""Every CI gate on one exact candidate commit, with its test counts kept apart.

    python tools/candidate_report.py --sha <full sha> --write

Reads the commit's check runs and each job's log through `gh api` (REST), and
writes `research/results/candidates/<sha>.json` and `.md`. For every job it
records the conclusion and, where the job ran pytest or unittest, the counts the
runner itself printed. They are kept apart, never summed into one "passing" number:

- `collected`: what pytest collected (passed + failed + errors + skipped +
  xfailed + xpassed, plus deselected when reported);
- `passed`, `failed`, `errors`, `skipped`, `xfailed`, `xpassed`;
- `not_run`: deselected tests, plus every job that did not run at all
  (conclusion `skipped`, `cancelled`, or still pending).

A job whose log holds no pytest summary is reported as a gate with its
conclusion only (lint, scans, builds, drills). Nothing is inferred for it.
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
REPO = "crakashp2905-hub/memorygovfabric"
OUT = ROOT / "research" / "results" / "candidates"
KEYS = ("passed", "failed", "errors", "skipped", "xfailed", "xpassed", "deselected")

# pytest's final line, e.g. "== 3 failed, 4626 passed, 145 skipped, 2 warnings,
# 4346 subtests passed in 349.83s ==". Subtests are reported separately.
_SUMMARY = re.compile(r"((?:\d+ [a-z]+(?: [a-z]+)?, )*\d+ [a-z]+(?: [a-z]+)?) in [0-9.]+s")
_PART = re.compile(r"(\d+) (subtests passed|subtests failed|subtests skipped|[a-z]+)")


def parse_pytest(log: str) -> dict[str, int] | None:
    """The counts from the last pytest summary line in a log, or None."""
    found = None
    for line in log.splitlines():
        m = _SUMMARY.search(line)
        if m and re.search(r"\b(passed|failed|error|errors|skipped|deselected)\b", m.group(1)):
            found = m.group(1)
    if found is None:
        return None
    counts = {k: 0 for k in KEYS}
    subtests = {"subtests_passed": 0, "subtests_failed": 0, "subtests_skipped": 0}
    for n, word in _PART.findall(found):
        if word.startswith("subtests"):
            subtests[word.replace(" ", "_")] += int(n)
            continue
        word = {"error": "errors"}.get(word, word)
        if word in counts:
            counts[word] += int(n)
    counts["collected"] = sum(counts[k] for k in KEYS)
    counts.update(subtests)
    return counts


_RAN = re.compile(r"\bRan (\d+) tests? in [0-9.]+s")
_VERDICT = re.compile(r"^(?:\S+\s)?(OK|FAILED)(?: \(([^)]*)\))?\s*$")


def parse_unittest(log: str) -> dict[str, int] | None:
    """Summed counts over every unittest run in a log, or None.

    `Ran N tests` and the verdict line after it (`OK (skipped=3)`,
    `FAILED (failures=1, errors=2)`). A job can run unittest more than once;
    each run's counts are added, since the runs are distinct test sets.
    """
    counts = {k: 0 for k in KEYS}
    runs = 0
    pending: int | None = None
    for line in log.splitlines():
        m = _RAN.search(line)
        if m:
            pending = int(m.group(1))
            continue
        v = _VERDICT.match(line.strip()) if pending is not None else None
        if v and pending is not None:
            extra = dict((k.strip(), int(n)) for k, n in
                         (part.split("=") for part in (v.group(2) or "").split(",") if "=" in part))
            failed, errors = extra.get("failures", 0), extra.get("errors", 0)
            skipped = extra.get("skipped", 0)
            xfailed, xpassed = extra.get("expected failures", 0), extra.get("unexpected successes", 0)
            counts["failed"] += failed
            counts["errors"] += errors
            counts["skipped"] += skipped
            counts["xfailed"] += xfailed
            counts["xpassed"] += xpassed
            counts["passed"] += pending - failed - errors - skipped - xfailed - xpassed
            runs += 1
            pending = None
    if not runs:
        return None
    counts["collected"] = sum(counts[k] for k in KEYS)
    counts["unittest_runs"] = runs
    return counts


def _gh(path: str) -> str:
    return subprocess.run(["gh", "api", path], capture_output=True, text=True,
                          check=True).stdout


def collect(sha: str) -> dict[str, Any]:
    runs = json.loads(_gh(f"repos/{REPO}/commits/{sha}/check-runs?per_page=100"))["check_runs"]
    jobs = []
    for run in sorted(runs, key=lambda r: r["name"]):
        conclusion = run.get("conclusion") or run.get("status")
        counts = None
        if conclusion in ("success", "failure"):
            try:
                log = _gh(f"repos/{REPO}/actions/jobs/{run['id']}/logs")
                counts = parse_pytest(log) or parse_unittest(log)
            except subprocess.CalledProcessError:
                counts = None
        jobs.append({"name": run["name"], "conclusion": conclusion, "pytest": counts})
    return summarise(sha, jobs)


def summarise(sha: str, jobs: list[dict[str, Any]]) -> dict[str, Any]:
    ran = [j for j in jobs if j["conclusion"] in ("success", "failure")]
    not_run_jobs = [j["name"] for j in jobs if j not in ran]
    with_tests = [j for j in ran if j["pytest"]]
    return {
        "sha": sha, "jobs": jobs,
        "gates": len(jobs),
        "gates_passed": sum(j["conclusion"] == "success" for j in jobs),
        "gates_failed": [j["name"] for j in jobs if j["conclusion"] == "failure"],
        "gates_not_run": not_run_jobs,
        "jobs_with_pytest": len(with_tests),
        "jobs_without_pytest": [j["name"] for j in ran if not j["pytest"]],
        "all_gates_passed": bool(jobs) and all(j["conclusion"] == "success" for j in jobs),
    }


def markdown(r: dict[str, Any]) -> str:
    lines = [f"# Candidate `{r['sha']}`", "",
             "Generated by `tools/candidate_report.py` from the commit's check runs and job logs.",
             "", f"- Gates: {r['gates']}; passed {r['gates_passed']}; "
             f"failed {len(r['gates_failed'])}; not run {len(r['gates_not_run'])}",
             f"- All gates passed: **{'yes' if r['all_gates_passed'] else 'no'}**",
             "", "Test counts are per job, as pytest printed them; they are not summed, "
             "because the jobs run overlapping subsets on different platforms.", "",
             "| job | conclusion | collected | passed | failed | errors | skipped | not run (deselected) |",
             "|---|---|---|---|---|---|---|---|"]
    for j in r["jobs"]:
        p = j["pytest"]
        if p:
            cells = " | ".join(str(p.get(k, 0)) for k in
                               ("collected", "passed", "failed", "errors", "skipped", "deselected"))
            lines.append(f"| {j['name']} | {j['conclusion']} | {cells} |")
        else:
            lines.append(f"| {j['name']} | {j['conclusion']} | - | - | - | - | - | - |")
    lines += ["", "A dash means the job ran no pytest (lint, scans, builds, drills): its "
              "conclusion is the gate.", ""]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--sha", required=True)
    ap.add_argument("--write", action="store_true")
    args = ap.parse_args(argv)
    if not re.fullmatch(r"[0-9a-f]{40}", args.sha):
        ap.error("--sha must be a full 40-character commit id")
    report = collect(args.sha)
    if args.write:
        OUT.mkdir(parents=True, exist_ok=True)
        (OUT / f"{args.sha}.json").write_text(json.dumps(report, indent=2) + "\n",
                                              encoding="utf-8")
        (OUT / f"{args.sha}.md").write_text(markdown(report), encoding="utf-8")
    sys.stdout.write(markdown(report))
    return 0 if report["all_gates_passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
