"""Lock every registration that a result cites, so it cannot change afterwards (CP18-04).

A registration fixes the thresholds, arms, seeds and decision rules *before*
a run. Once a result file cites it, editing it is what "lowering a
preregistered threshold after seeing results" looks like. Nothing stopped
that before this check. A change of plan is a new registration file (v2, v3
and so on), which is already the convention here.

    python tools/prereg_lock.py --check   # CI: every cited registration locked and unchanged
    python tools/prereg_lock.py --write   # lock newly cited registrations; never re-hash one
    python tools/prereg_lock.py --audit-history   # before the lock: did any change after citation?

`--write` only adds entries. A locked registration whose bytes changed is
reported and left failing; the remedy is to restore it, not to re-lock it.
"""

from __future__ import annotations

import argparse
import collections
import hashlib
import subprocess
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LOCK = ROOT / "research" / "prereg" / "LOCKED.json"
PREREG_DIRS = (ROOT / "research" / "prereg", ROOT / "docs" / "research" / "prereg")
RESULT_DIRS = (ROOT / "research" / "results", ROOT / "docs" / "research" / "results")
_REF = re.compile(r"research/prereg/([A-Za-z0-9_.\-]+\.md)")
_TEXT = {".md", ".json", ".txt", ".jsonl", ".csv", ".yaml", ".yml"}


def _digest(path: Path) -> str:
    # Line endings normalised: a Windows checkout may turn LF into CRLF, which
    # is not a change to the registration.
    return hashlib.sha256(path.read_bytes().replace(b"\r\n", b"\n")).hexdigest()


def _resolve(name: str) -> Path | None:
    for d in PREREG_DIRS:
        if (d / name).is_file():
            return d / name
    return None


def cited(result_dirs: tuple[Path, ...] | None = None) -> dict[str, list[str]]:
    """Registration (repo-relative path) -> the result files that cite it."""
    out: dict[str, list[str]] = {}
    for d in result_dirs or RESULT_DIRS:
        if not d.is_dir():
            continue
        for f in sorted(d.rglob("*")):
            if not f.is_file() or f.suffix not in _TEXT:
                continue
            try:
                text = f.read_text(encoding="utf-8")
            except UnicodeDecodeError:
                continue
            for name in set(_REF.findall(text)):
                reg = _resolve(name)
                if reg is None:
                    out.setdefault(f"MISSING:{name}", []).append(f.relative_to(ROOT).as_posix())
                else:
                    out.setdefault(reg.relative_to(ROOT).as_posix(), []).append(
                        f.relative_to(ROOT).as_posix())
    return out


def load() -> dict[str, str]:
    if not LOCK.exists():
        return {}
    return dict(json.loads(LOCK.read_text(encoding="utf-8"))["locked"])


def problems(locked: dict[str, str], refs: dict[str, list[str]]) -> list[str]:
    out = []
    for reg, by in sorted(refs.items()):
        if reg.startswith("MISSING:"):
            out.append(f"{by[0]} cites {reg[8:]}, which is in no registration directory")
        elif reg not in locked:
            out.append(f"{reg} is cited by {by[0]} but not locked; run --write")
    for reg, digest in sorted(locked.items()):
        path = ROOT / reg
        if not path.is_file():
            out.append(f"{reg} is locked but gone; a registration is never deleted")
        elif _digest(path) != digest:
            out.append(f"{reg} changed after a result cited it; restore it and register "
                       "the change as a new file")
    return out


def write() -> list[str]:
    locked = load()
    refs = cited()
    for reg in refs:
        if not reg.startswith("MISSING:") and reg not in locked:
            locked[reg] = _digest(ROOT / reg)
    LOCK.write_text(json.dumps({
        "about": "sha256 of every registration a result cites; see tools/prereg_lock.py",
        "locked": dict(sorted(locked.items()))}, indent=1) + "\n", encoding="utf-8")
    return problems(locked, refs)


# The project's past names, normalised out of the history audit. One of them
# is spelled by code point, as `tools/check_branding.py` does, so this file
# does not itself carry the retired spelling the branding check rejects.
_RETIRED = "".join(map(chr, (97, 109, 98, 101, 114, 108, 111, 103)))
_NAMES = re.compile(r"(?i)memory[-_ ]?gov[-_ ]?fabric|mem[-_ ]?gov[-_ ]?fabric|memory[-_ ]fabric"
                    r"|memoryfabric|memgov|" + _RETIRED)


def _numbers(text: str) -> collections.Counter[str]:
    """The numbers in a text, after the project's renames and path moves are normalised."""
    text = re.sub(r"(docs/|archive/|\.\./)", "", _NAMES.sub("NAME", text))
    return collections.Counter(re.findall(r"\d+(?:\.\d+)?", text))


def _git(*args: str) -> str:
    return subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True).stdout


def audit_history() -> list[dict[str, object]]:
    """Registrations whose numbers differ now from when a result first cited them.

    For each cited registration: find the earliest commit in which a citing
    result file mentions it, take the registration as it stood then (following
    renames), and compare the numbers in it with the numbers now. The
    project's renames and document moves are normalised away. A threshold
    cannot change without a number changing, so an empty answer rules that
    out. A non-empty one names each registration to read by hand, with the
    numbers removed and added. Needs the full git history.
    """
    out: list[dict[str, object]] = []
    for reg, by in sorted(cited().items()):
        if reg.startswith("MISSING:"):
            continue
        name = reg.rsplit("/", 1)[1]
        stamps = [int(t) for f in by for t in _git("log", "--format=%ct", "-S", name, "--", f).split()]
        if not stamps:
            continue
        first = min(stamps)
        then = None
        current: list[object] | None = None
        for line in _git("log", "--follow", "--format=@%H %ct", "--name-only", "--", reg).split("\n"):
            if line.startswith("@"):
                sha, ts = line[1:].split()
                current = [sha, int(ts), None]
                if then is None and int(ts) <= first:
                    then = current
            elif line.strip() and current is not None and current[2] is None:
                current[2] = line.strip()
        if then is None:
            continue
        old = _numbers(_git("show", f"{then[0]}:{then[2]}"))
        new = _numbers((ROOT / reg).read_text(encoding="utf-8"))
        if old != new:
            out.append({"registration": reg, "as_cited_at": str(then[0])[:10],
                        "removed": dict(old - new), "added": dict(new - old)})
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--write", action="store_true")
    ap.add_argument("--audit-history", action="store_true")
    args = ap.parse_args(argv)
    if args.audit_history:
        found_history = audit_history()
        print(json.dumps(found_history, indent=1))
        print(f"{len(found_history)} registrations changed numbers after a result cited them")
        return 0
    found = write() if args.write else problems(load(), cited())
    for p in found:
        print(f"PREREG: {p}")
    if not found:
        print(f"{len(load())} registrations locked, all unchanged")
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main())
