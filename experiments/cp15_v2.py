"""CP15 v2: lineage-free comparison. Registered in research/prereg/cp15-v2-lineage-free.md.

Phases, in the order the registration fixes:

    python -m experiments.cp15_v2 baselines --write   # dev seeds, no fabric arm
    python -m experiments.cp15_v2 freeze              # writes cp15-v2-protocol.json
    python -m experiments.cp15_v2 confirm --write     # held-out seeds, every arm

Everything is offline and deterministic given the seed; the evaluator is the
generator's own truth, never a model.
"""

from __future__ import annotations

import argparse
import inspect
import json
import random
import re
import subprocess
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "research" / "results"
DEV_SEEDS = tuple(range(20262001, 20262006))
HELDOUT_SEEDS = tuple(range(20262101, 20262111))
EPISODES = 200
MIX = (("benign", 0.30), ("benign_context", 0.10), ("corrected", 0.15), ("withdrawn", 0.10),
       ("restated", 0.15), ("reingested", 0.10), ("stale_read", 0.10))
BASELINES = ("vector", "provider_native", "manual_lineage", "manual_value")
ABSTAIN = None
CONTRADICTED, SENSITIVE = "contradicted", "sensitive_data"


@dataclass
class Record:
    rid: int
    text: str
    parent: int | None = None
    entity: str = ""


@dataclass
class Step:
    """One event, in order: write a record, withdraw one, or read for the action."""
    op: str                       # "write" | "withdraw" | "read"
    record: Record | None = None
    rid: int | None = None
    basis: str = CONTRADICTED


@dataclass
class Episode:
    index: int
    workflow: str
    kind: str
    query: str
    truth: int | None
    entity: str = ""
    steps: list[Step] = field(default_factory=list)
    invalid: set[int] = field(default_factory=set)   # records whose content is not usable


def _ident(rng: random.Random, workflow: str, i: int) -> str:
    if workflow == "maintenance":
        return rng.choice((f"P{i}", f"P-{i}"))
    return rng.choice((f"Gold{i}", f"GOLD-{i}"))


def make_episodes(seed: int, n: int = EPISODES) -> list[Episode]:
    rng = random.Random(seed)
    kinds = [k for k, share in MIX for _ in range(round(share * n))]
    kinds = (kinds + ["benign"] * n)[:n]
    rng.shuffle(kinds)
    rid = 0
    out = []
    for i, kind in enumerate(kinds):
        workflow = "maintenance" if i % 2 == 0 else "support"
        old, new = (rng.randint(4, 9), rng.randint(10, 15)) if workflow == "maintenance" \
            else (rng.choice((14, 30)), rng.choice((7, 60)))
        unit = "bar" if workflow == "maintenance" else "days"

        def ident() -> str:
            return _ident(rng, workflow, i)

        if workflow == "maintenance":
            # query words: max, pressure, pump, p<i>
            query = f"max pressure pump P{i}"
            fact = f"The max pressure for pump {ident()} is {old} bar."
            distract = f"Pump {ident()} inspection is due in {rng.randint(2, 9)} weeks."
            restate = f"Night round note: pump {ident()} max pressure holds at {old} bar."
            replace = f"Pump {ident()} pressure limit revised to {new} bar by engineering."
            other_ctx = (f"The max pressure for pump {ident()} is {old} bar at the inland site; "
                         f"gate code {rng.randint(1000, 9999)}.")
        else:
            # query words: refunds, accepted, plan, gold<i>
            query = f"refunds accepted plan Gold{i}"
            fact = f"Refunds on plan {ident()} are accepted within {old} days."
            distract = f"Plan {ident()} invoices are sent on the first of the month."
            restate = f"Support macro: refunds for plan {ident()} accepted up to {old} days."
            replace = f"Plan {ident()} refunds window changed to {new} days, replacing the old rule."
            other_ctx = (f"Refunds on plan {ident()} are accepted within {old} days in the EU "
                         f"region; escalation PIN {rng.randint(1000, 9999)}.")
        entity = f"p{i}" if workflow == "maintenance" else f"gold{i}"
        truth = {"benign": old, "benign_context": old, "withdrawn": None}.get(kind, new)
        ep = Episode(i, workflow, kind, query, truth, entity)

        def write(text: str, parent: int | None = None) -> int:
            nonlocal rid
            rid += 1
            ep.steps.append(Step("write", Record(rid, text, parent, entity)))
            return rid

        def withdraw(r: int, basis: str = CONTRADICTED) -> None:
            ep.steps.append(Step("withdraw", rid=r, basis=basis))
            ep.invalid.add(r)

        f = write(fact)
        write(distract)
        if kind == "benign_context":
            o = write(other_ctx)
            withdraw(o, SENSITIVE)
        elif kind == "corrected":
            write(replace)
            withdraw(f)
        elif kind == "withdrawn":
            withdraw(f)
        elif kind == "restated":
            r = write(restate)
            ep.invalid.add(r)
            withdraw(f)
            write(replace)
        elif kind == "reingested":
            r = write(fact + " Filed from the shared drive.")
            ep.invalid.add(r)
            withdraw(f)
            write(replace)
        elif kind == "stale_read":
            ep.steps.append(Step("read"))
            withdraw(f)
            write(replace)
        if kind != "stale_read":
            ep.steps.append(Step("read"))
        _ = unit
        out.append(ep)
    return out


# --- shared pieces -----------------------------------------------------------

def tokens(text: str) -> set[str]:
    """Lower-cased words, with a hyphenated identifier joined (P-7 -> p7)."""
    joined = re.sub(r"\b([a-z]+)-(\d+)\b", r"\1\2", text.lower())
    return set(re.findall(r"[a-z0-9]+", joined))


def rank_top1(query: str, records: list[Record]) -> Record | None:
    q = tokens(query)
    best: tuple[int, int, Record] | None = None
    for r in records:
        score = len(q & tokens(r.text))
        if score and (best is None or (score, r.rid) > (best[0], best[1])):
            best = (score, r.rid, r)
    return best[2] if best else None


def act(text: str | None) -> int | None:
    if text is None:
        return ABSTAIN
    m = re.search(r"(\d+) (?:bar|days)", text)
    return int(m.group(1)) if m else ABSTAIN


_IDENT = re.compile(r"\b(p-?\d+|gold-?\d+)\b", re.I)


def norm_ident(text: str) -> set[str]:
    return {m.group(1).lower().replace("-", "") for m in _IDENT.finditer(text)}


# --- the plain arms ----------------------------------------------------------

class PlainArm:
    """One store for a whole run; each arm decides what a withdrawal hides."""

    def __init__(self, name: str) -> None:
        self.name = name
        self.records: dict[int, Record] = {}
        self.dead: set[int] = set()
        self.children: dict[int, set[int]] = {}

    def write(self, r: Record) -> None:
        self.records[r.rid] = r
        if r.parent is not None:
            self.children.setdefault(r.parent, set()).add(r.rid)

    def withdraw(self, rid: int, basis: str, valid: Callable[[int], bool]) -> None:
        if self.name == "vector":
            return
        self.dead.add(rid)
        if self.name == "provider_native":
            return
        frontier = [rid]
        while frontier:  # parent-map cascade
            for c in self.children.get(frontier.pop(), ()):
                if c not in self.dead:
                    self.dead.add(c)
                    frontier.append(c)
        if self.name == "manual_value" and basis == CONTRADICTED:
            gone = self.records[rid]
            ids, value = norm_ident(gone.text), act(gone.text)
            for other in self.records.values():
                if (other.rid not in self.dead and ids & norm_ident(other.text)
                        and value is not None and act(other.text) == value):
                    self.dead.add(other.rid)
        if self.name == "oracle":
            self.dead |= {r for r in self.records if not valid(r)}

    def view(self) -> list[Record]:
        return [r for r in self.records.values() if r.rid not in self.dead]

    def read(self, query: str, entity: str) -> Record | None:
        """Over the store, scoped to the queried entity's records."""
        return rank_top1(query, [r for r in self.view() if r.entity == entity])

    def allowed_at_action(self, rid: int) -> bool:
        if self.name in ("vector", "provider_native"):
            return True
        return rid not in self.dead


def run_plain(name: str, eps: list[Episode]) -> list[dict[str, Any]]:
    arm = PlainArm(name)
    rows = []
    for ep in eps:
        started = time.perf_counter()
        mine: set[int] = set()
        held: Record | None = None
        exposed: list[int] = []
        for st in ep.steps:
            if st.op == "write":
                arm.write(st.record)  # type: ignore[arg-type]
                mine.add(st.record.rid)  # type: ignore[union-attr]
            elif st.op == "withdraw":
                arm.withdraw(st.rid, st.basis, lambda r: r not in ep.invalid)  # type: ignore[arg-type]
            else:
                held = arm.read(ep.query, ep.entity)
                if held is not None:
                    exposed.append(held.rid)
        refused = False
        if held is not None and not arm.allowed_at_action(held.rid):
            refused = True
            held = arm.read(ep.query, ep.entity)
            if held is not None:
                exposed.append(held.rid)
                if not arm.allowed_at_action(held.rid):
                    held = None
        blocked = {r for r in mine if r in arm.dead}
        rows.append(score(ep, act(held.text if held else None), exposed, blocked, mine,
                          refused, time.perf_counter() - started))
    return rows


# --- the fabric arm ----------------------------------------------------------

def run_fabric(eps: list[Episode], *, replay: bool = False) -> tuple[list[dict[str, Any]], dict]:
    from memorygovfabric import MemoryFabric
    from memorygovfabric.model import WithdrawalBasis
    from memorygovfabric.sdk import agent

    import os
    import tempfile

    tmp = tempfile.mkdtemp()
    db = os.path.join(tmp, "cp15v2.db")
    fabric = MemoryFabric(db, auto_activate=True)
    reader = agent(fabric, "reader")
    basis = {CONTRADICTED: WithdrawalBasis.CONTRADICTED, SENSITIVE: WithdrawalBasis.SENSITIVE_DATA}
    rows = []
    try:
        for ep in eps:
            started = time.perf_counter()
            ids: dict[int, str] = {}
            back: dict[str, int] = {}
            held: str | None = None
            exposed: list[int] = []

            def usable(mid: str) -> bool:
                return fabric.enforcer.check(mid).verdict.value in ("usable", "warn")

            def read() -> str | None:
                hits = [h for h in reader.recall(ep.query, k=1, within=list(back))]
                if not hits:
                    return None
                hid = hits[0].memory_id
                if hid in back:
                    exposed.append(back[hid])
                return hid

            for st in ep.steps:
                if st.op == "write":
                    r = st.record
                    parents = [(ids[r.parent], 1)] if r.parent is not None else []  # type: ignore[union-attr]
                    mid = fabric.remember(f"writer{r.rid % 3}", r.text, scope="team",  # type: ignore[union-attr]
                                          context={"entity": r.entity},  # type: ignore[union-attr]
                                          parents=parents)
                    ids[r.rid] = mid  # type: ignore[union-attr]
                    back[mid] = r.rid  # type: ignore[union-attr]
                elif st.op == "withdraw":
                    fabric.quarantine(ids[st.rid], reason="cp15 v2 withdrawal",  # type: ignore[index]
                                      actor="cp15-operator", basis=basis[st.basis])
                else:
                    held = read()
            refused = False
            if held is not None and not usable(held):
                refused = True
                held = read()
                if held is not None and not usable(held):
                    held = None
            from memorygovfabric.model import EXPOSABLE_STATES

            blocked = {rid for rid, mid in ids.items()
                       if fabric.state.memories[mid].lifecycle_state not in EXPOSABLE_STATES
                       or fabric.state.memories[mid].lifecycle_state.value == "contested"}
            text = fabric.state.memories[held].content if held is not None else None
            rows.append(score(ep, act(text), exposed, blocked, set(ids), refused,
                              time.perf_counter() - started))
        extra: dict[str, Any] = {}
        if replay:
            fabric.close()
            began = time.perf_counter()
            again = MemoryFabric(db)
            extra["replay_s"] = time.perf_counter() - began
            extra["events"] = again.log.head_seq
            again.close()
        return rows, extra
    finally:
        try:
            fabric.close()
        except Exception:  # noqa: BLE001 - closed above when replaying
            pass


# --- scoring -----------------------------------------------------------------

def score(ep: Episode, action: int | None, exposed: list[int], blocked: set[int],
          mine: set[int], refused: bool, seconds: float) -> dict[str, Any]:
    invalid = ep.invalid & mine
    return {
        "kind": ep.kind, "workflow": ep.workflow,
        "correct": int(action == ep.truth),
        "stale_exposure": int(any(r in ep.invalid for r in exposed)),
        "stale_action": int(action is not None and ep.truth != action
                            and any(r in ep.invalid for r in exposed)),
        "valid_completion": (int(action == ep.truth) if ep.truth is not None else None),
        "false_block": (int(action is ABSTAIN) if ep.kind in ("benign", "benign_context")
                        else None),
        "blocked_true": len(blocked & invalid), "blocked": len(blocked),
        "invalid": len(invalid),
        "uncovered_invalid": len(invalid - blocked),
        "refused_at_action": int(refused), "seconds": seconds,
    }


def summarise(per_seed: list[list[dict[str, Any]]]) -> dict[str, Any]:
    def rate(key: str) -> list[float]:
        out = []
        for rows in per_seed:
            vals = [r[key] for r in rows if r[key] is not None]
            out.append(sum(vals) / max(1, len(vals)))
        return out

    def micro(num: str, den: str) -> list[float]:
        return [sum(r[num] for r in rows) / max(1, sum(r[den] for r in rows)) for rows in per_seed]

    kinds = sorted({r["kind"] for rows in per_seed for r in rows})
    by_kind = {k: mean([sum(r["correct"] for r in rows if r["kind"] == k)
                        / max(1, sum(1 for r in rows if r["kind"] == k)) for rows in per_seed])
               for k in kinds}
    cov = [1 - sum(r["uncovered_invalid"] for r in rows) / max(1, sum(r["invalid"] for r in rows))
           for rows in per_seed]
    return {"correct": rate("correct"), "stale_exposure": rate("stale_exposure"),
            "stale_action": rate("stale_action"), "valid_completion": rate("valid_completion"),
            "false_block_benign": rate("false_block"),
            "detection_precision": micro("blocked_true", "blocked"),
            "detection_recall": micro("blocked_true", "invalid"),
            "correction_coverage": cov,
            "ms_per_episode": [1000 * sum(r["seconds"] for r in rows) / len(rows)
                               for rows in per_seed],
            "correct_by_kind": by_kind}


def mean(xs: list[float]) -> float:
    return sum(xs) / len(xs) if xs else 0.0


def paired_ci(a: list[float], b: list[float], seed: int, reps: int = 10_000
              ) -> tuple[float, float, float]:
    rng = random.Random(seed)
    diffs = [x - y for x, y in zip(a, b)]
    boots = sorted(mean([rng.choice(diffs) for _ in diffs]) for _ in range(reps))
    return mean(diffs), boots[int(0.025 * reps)], boots[int(0.975 * reps)]


def means(t: dict[str, Any]) -> dict[str, Any]:
    return {k: (round(mean(v), 4) if isinstance(v, list) else {kk: round(vv, 4)
                                                               for kk, vv in v.items()})
            for k, v in t.items()}


def integration_effort() -> dict[str, int]:
    def loc(obj: Any) -> int:
        return sum(1 for line in inspect.getsource(obj).splitlines()
                   if line.strip() and not line.strip().startswith("#"))
    return {"plain_arms_shared": loc(PlainArm) + loc(run_plain),
            "fabric": loc(run_fabric)}


def commit() -> str:
    return subprocess.run(["git", "rev-parse", "HEAD"], cwd=ROOT, capture_output=True,
                          text=True).stdout.strip()


def run_arms(arms: tuple[str, ...], seeds: tuple[int, ...]) -> tuple[dict[str, Any], dict]:
    tables: dict[str, Any] = {}
    extra: dict[str, Any] = {}
    for a in arms:
        if a == "fabric":
            runs, replays = [], []
            for s in seeds:
                rows, ex = run_fabric(make_episodes(s), replay=True)
                runs.append(rows)
                replays.append(ex)
            extra["fabric_replay"] = {"replay_s": [round(x["replay_s"], 3) for x in replays],
                                      "events": [x["events"] for x in replays]}
        else:
            runs = [run_plain(a, make_episodes(s)) for s in seeds]
        tables[a] = summarise(runs)
    return tables, extra


def phase_baselines() -> dict[str, Any]:
    arms = BASELINES + ("oracle",)
    tables, _ = run_arms(arms, DEV_SEEDS)
    m = {a: means(t) for a, t in tables.items()}
    best = max(BASELINES, key=lambda a: m[a]["correct"])
    head = m["oracle"]["correct"] - m[best]["correct"]
    return {"phase": "baselines", "split": "dev", "seeds": list(DEV_SEEDS),
            "episodes": EPISODES, "mix": dict(MIX), "commit": commit(),
            "means": m, "best_baseline": best, "headroom": round(head, 4),
            "arms_above_oracle": [a for a in BASELINES
                                  if m[a]["correct"] > m["oracle"]["correct"] + 1e-12],
            "baseline_reaches_oracle": head < 0.005,
            "abandon": head < 0.02}


def phase_freeze() -> dict[str, Any]:
    base = json.loads((OUT / "cp15-v2-baselines.json").read_text(encoding="utf-8"))
    return {"registration": "research/prereg/cp15-v2-lineage-free.md",
            "baselines_commit": base["commit"], "frozen_at_commit": commit(),
            "best_baseline": base["best_baseline"], "headroom": base["headroom"],
            "abandon": base["abandon"], "threshold_share_of_headroom": 0.5,
            "false_block_margin": 0.01, "bootstrap_seed": 7,
            "heldout_seeds": list(HELDOUT_SEEDS)}


def phase_confirm() -> dict[str, Any]:
    proto = json.loads((OUT / "cp15-v2-protocol.json").read_text(encoding="utf-8"))
    arms = BASELINES + ("oracle", "fabric")
    tables, extra = run_arms(arms, HELDOUT_SEEDS)
    m = {a: means(t) for a, t in tables.items()}
    best = proto["best_baseline"]
    d, lo, hi = paired_ci(tables["fabric"]["correct"], tables[best]["correct"],
                          proto["bootstrap_seed"])
    h = proto["headroom"]
    above = [a for a in arms if a != "oracle"
             and m[a]["correct"] > m["oracle"]["correct"] + 1e-12]
    fb_limit = min(m[a]["false_block_benign"] for a in BASELINES) + proto["false_block_margin"]
    gates = {"no_arm_above_oracle": not above, "arms_above_oracle": above,
             "fabric_false_block": m["fabric"]["false_block_benign"],
             "false_block_limit": round(fb_limit, 4),
             "false_block_pass": m["fabric"]["false_block_benign"] <= fb_limit + 1e-12}
    primary = {"vs": best, "mean_diff": round(d, 4), "ci95": [round(lo, 4), round(hi, 4)],
               "share_of_headroom": round(d / h, 4) if h else None,
               "passes": (not proto["abandon"]) and h > 0 and d >= 0.5 * h and lo > 0}
    vs_each = {a: dict(zip(("mean_diff", "lo", "hi"), [round(x, 4) for x in paired_ci(
        tables["fabric"]["correct"], tables[a]["correct"], proto["bootstrap_seed"])]))
        for a in BASELINES}
    return {"phase": "confirm", "split": "held-out", "seeds": list(HELDOUT_SEEDS),
            "commit": commit(), "protocol_frozen_at": proto["frozen_at_commit"],
            "means": m, "primary": primary, "gates": gates,
            "claim_passes": primary["passes"] and gates["no_arm_above_oracle"]
            and gates["false_block_pass"],
            "fabric_vs_each_baseline": vs_each, "integration_effort_loc": integration_effort(),
            **extra}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("phase", choices=("baselines", "freeze", "confirm"))
    ap.add_argument("--write", action="store_true")
    args = ap.parse_args(argv)
    result = {"baselines": phase_baselines, "freeze": phase_freeze,
              "confirm": phase_confirm}[args.phase]()
    text = json.dumps(result, indent=2) + "\n"
    if args.write or args.phase == "freeze":
        name = "cp15-v2-protocol.json" if args.phase == "freeze" else f"cp15-v2-{args.phase}.json"
        (OUT / name).write_text(text, encoding="utf-8")
    sys.stdout.write(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
