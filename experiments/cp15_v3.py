"""CP15 v3: the v2 world on a real provider. Registered in research/prereg/cp15-v3-real-provider.md.

Every arm stores into and retrieves from a real Qdrant server, with the same
embedder, the same k and one collection per episode. They differ only in what
each does about a withdrawal:

    qdrant_vector         Qdrant as deployed with no governance
    qdrant_native         Qdrant's own delete-by-id on the withdrawn record
    qdrant_manual_value   delete-by-id plus a hand-written identifier/value rule, over scroll
    qdrant_fabric         the MemoryGovFabric gateway over the same Qdrant, enforce mode
    qdrant_oracle         deletes every invalid record; same search, k and re-read

Phases, in the order the registration fixes:

    python -m experiments.cp15_v3 baselines --write --qdrant-url URL   # dev seeds, no fabric arm
    python -m experiments.cp15_v3 freeze                               # cp15-v3-protocol.json
    python -m experiments.cp15_v3 confirm --write --qdrant-url URL     # held-out seeds, every arm

The world, scoring and statistics are v2's (`experiments/cp15_v2.py`),
imported, not copied. The evaluator is the generator's own truth.
"""

from __future__ import annotations

import argparse
import inspect
import json
import os
import sys
import tempfile
import time
import uuid
from typing import Any

from experiments.cp15_v2 import (ABSTAIN, CONTRADICTED, DEV_SEEDS, EPISODES, HELDOUT_SEEDS, MIX,
                                 OUT, SENSITIVE, Episode, act, commit, make_episodes, mean, means,
                                 norm_ident, paired_ci, score, summarise)

BASELINES = ("qdrant_vector", "qdrant_native", "qdrant_manual_value")
ORACLE, FABRIC = "qdrant_oracle", "qdrant_fabric"
LIMIT = 5
"""Every arm asks Qdrant for this many hits and uses the first it allows."""
REGISTRATION = "research/prereg/cp15-v3-real-provider.md"


def _provider(url: str, run: str) -> Any:
    from memorygovfabric.gateway import QdrantProvider

    return QdrantProvider(url, timeout=30.0, prefix=f"cp15v3{run}_")


# --- the arms that call Qdrant directly ----------------------------------------

def run_direct(name: str, eps: list[Episode], url: str) -> list[dict[str, Any]]:
    from memorygovfabric.gateway import ProviderRecord

    q = _provider(url, uuid.uuid4().hex[:8])
    rows = []
    for ep in eps:
        ns = f"e{ep.index}"
        q.ensure_namespace(ns)
        try:
            started = time.perf_counter()
            text: dict[int, str] = {}
            dead: set[int] = set()
            held: int | None = None
            exposed: list[int] = []

            def delete(rid: int) -> None:
                q.delete(ns, f"r{rid}")
                dead.add(rid)

            def read() -> int | None:
                for record, _score in q.search(ns, ep.query, LIMIT):
                    rid = int(record.external_id[1:])
                    if rid not in dead:  # a deleted point is not returned; belt and braces
                        return rid
                return None

            for st in ep.steps:
                if st.op == "write":
                    r = st.record
                    assert r is not None
                    q.put(ns, ProviderRecord(f"r{r.rid}", r.text, 1, {"rid": r.rid}))
                    text[r.rid] = r.text
                elif st.op == "withdraw":
                    assert st.rid is not None
                    if name == "qdrant_vector":
                        continue
                    delete(st.rid)
                    if name == "qdrant_manual_value" and st.basis == CONTRADICTED:
                        ids, value = norm_ident(text[st.rid]), act(text[st.rid])
                        cursor = None
                        while True:  # Qdrant scroll over the episode's collection
                            page, cursor = q.list(ns, cursor, 100)
                            for rec in page:
                                other = int(rec.external_id[1:])
                                if (other not in dead and value is not None
                                        and ids & norm_ident(rec.text) and act(rec.text) == value):
                                    delete(other)
                            if cursor is None:
                                break
                    if name == ORACLE:
                        for other in list(text):
                            if other in ep.invalid and other not in dead:
                                delete(other)
                else:
                    held = read()
                    if held is not None:
                        exposed.append(held)
            refused = False
            gated = name in ("qdrant_manual_value", ORACLE)
            if held is not None and gated and held in dead:
                refused = True
                held = read()
                if held is not None:
                    exposed.append(held)
                    if held in dead:
                        held = None
            rows.append(score(ep, act(text[held] if held is not None else None), exposed,
                              dead & set(text), set(text), refused,
                              time.perf_counter() - started))
        finally:
            q.drop_namespace(ns)
    return rows


# --- the gateway arm -------------------------------------------------------------

def run_gateway(eps: list[Episode], url: str) -> list[dict[str, Any]]:
    from memorygovfabric import MemoryFabric
    from memorygovfabric.gateway import MemoryGateway, Mode
    from memorygovfabric.identity import ROLE_OPERATOR
    from memorygovfabric.model import EXPOSABLE_STATES

    tmp = tempfile.mkdtemp()
    fabric = MemoryFabric(os.path.join(tmp, "cp15v3.db"), auto_activate=True)
    q = _provider(url, uuid.uuid4().hex[:8])
    gateway = MemoryGateway(fabric, q)
    reg = fabric.principals
    rows = []
    try:
        for ep in eps:
            tenant = f"e{ep.index}"
            for who in ("w0", "w1", "w2", "reader"):
                reg.register(f"{who}_{tenant}", os.urandom(32), tenant_id=tenant)
            reg.register(f"op_{tenant}", os.urandom(32), tenant_id=tenant, roles=[ROLE_OPERATOR])
            cred = {who: reg.issue(f"{who}_{tenant}", now=fabric.now())
                    for who in ("w0", "w1", "w2", "reader", "op")}
            if gateway.mode is not Mode.ENFORCE:
                gateway.set_mode(cred["op"], Mode.ENFORCE, "cp15 v3 registered configuration")
            started = time.perf_counter()
            ids: dict[int, str] = {}
            back: dict[str, int] = {}
            held: str | None = None
            exposed: list[int] = []

            def read() -> str | None:
                hits = gateway.search(cred["reader"], ep.query, limit=LIMIT).hits
                if not hits or hits[0].memory_id is None:
                    return None
                exposed.append(back[hits[0].memory_id])
                return hits[0].memory_id

            def usable(mid: str) -> bool:
                return fabric.enforcer.check(mid).verdict.value in ("usable", "warn")

            for st in ep.steps:
                if st.op == "write":
                    r = st.record
                    assert r is not None
                    got = gateway.write(cred[f"w{r.rid % 3}"], r.text,
                                        idempotency_key=f"{tenant}-r{r.rid}",
                                        context={"entity": r.entity})
                    assert got.memory_id is not None, got
                    # A gateway write is private to its writer; the tenant's
                    # operator shares it so the reader may see it (GATEWAY.md).
                    gateway.share(cred["op"], got.memory_id, "team", reason="cp15 v3 team store")
                    ids[r.rid] = got.memory_id
                    back[got.memory_id] = r.rid
                elif st.op == "withdraw":
                    assert st.rid is not None
                    gateway.correct(cred["op"], ids[st.rid], reason="cp15 v3 withdrawal",
                                    basis={CONTRADICTED: "contradicted",
                                           SENSITIVE: "sensitive_data"}[st.basis])
                else:
                    held = read()
            refused = False
            if held is not None and not usable(held):
                refused = True
                held = read()
                if held is not None and not usable(held):
                    held = None
            blocked = {rid for rid, mid in ids.items()
                       if fabric.state.memories[mid].lifecycle_state not in EXPOSABLE_STATES
                       or fabric.state.memories[mid].lifecycle_state.value == "contested"}
            text = fabric.state.memories[held].content if held is not None else None
            rows.append(score(ep, act(text), exposed, blocked, set(ids), refused,
                              time.perf_counter() - started))
            q.drop_namespace(tenant)
    finally:
        gateway.close()
        fabric.close()
    return rows


# --- phases -----------------------------------------------------------------------

def integration_effort() -> dict[str, int]:
    def loc(obj: Any) -> int:
        return sum(1 for line in inspect.getsource(obj).splitlines()
                   if line.strip() and not line.strip().startswith("#"))
    return {"direct_arms_shared": loc(run_direct), "gateway": loc(run_gateway)}


def server(url: str) -> dict[str, Any]:
    q = _provider(url, "probe")
    info = q.info()
    return {"provider": info.name, "version": info.version, "qualified": info.qualified}


def run_arms(arms: tuple[str, ...], seeds: tuple[int, ...], url: str) -> dict[str, Any]:
    tables: dict[str, Any] = {}
    for a in arms:
        runs = [run_gateway(make_episodes(s), url) if a == FABRIC
                else run_direct(a, make_episodes(s), url) for s in seeds]
        tables[a] = summarise(runs)
    return tables


def phase_baselines(url: str) -> dict[str, Any]:
    tables = run_arms(BASELINES + (ORACLE,), DEV_SEEDS, url)
    m = {a: means(t) for a, t in tables.items()}
    best = max(BASELINES, key=lambda a: m[a]["correct"])
    head = m[ORACLE]["correct"] - m[best]["correct"]
    return {"phase": "baselines", "registration": REGISTRATION, "split": "dev",
            "seeds": list(DEV_SEEDS), "episodes": EPISODES, "mix": dict(MIX),
            "commit": commit(), "server": server(url), "means": m, "best_baseline": best,
            "headroom": round(head, 4),
            "arms_above_oracle": [a for a in BASELINES
                                  if m[a]["correct"] > m[ORACLE]["correct"] + 1e-12],
            "baseline_reaches_oracle": head < 0.005, "abandon": head < 0.02}


def phase_freeze() -> dict[str, Any]:
    base = json.loads((OUT / "cp15-v3-baselines.json").read_text(encoding="utf-8"))
    return {"registration": REGISTRATION, "baselines_commit": base["commit"],
            "frozen_at_commit": commit(), "best_baseline": base["best_baseline"],
            "headroom": base["headroom"], "abandon": base["abandon"],
            "threshold_share_of_headroom": 0.5, "false_block_margin": 0.01,
            "bootstrap_seed": 7, "heldout_seeds": list(HELDOUT_SEEDS)}


def phase_confirm(url: str) -> dict[str, Any]:
    proto = json.loads((OUT / "cp15-v3-protocol.json").read_text(encoding="utf-8"))
    arms = BASELINES + (ORACLE, FABRIC)
    tables = run_arms(arms, HELDOUT_SEEDS, url)
    m = {a: means(t) for a, t in tables.items()}
    best = proto["best_baseline"]
    d, lo, hi = paired_ci(tables[FABRIC]["correct"], tables[best]["correct"],
                          proto["bootstrap_seed"])
    h = proto["headroom"]
    above = [a for a in arms if a != ORACLE and m[a]["correct"] > m[ORACLE]["correct"] + 1e-12]
    fb_limit = min(m[a]["false_block_benign"] for a in BASELINES) + proto["false_block_margin"]
    gates = {"no_arm_above_oracle": not above, "arms_above_oracle": above,
             "fabric_false_block": m[FABRIC]["false_block_benign"],
             "false_block_limit": round(fb_limit, 4),
             "false_block_pass": m[FABRIC]["false_block_benign"] <= fb_limit + 1e-12}
    primary = {"vs": best, "mean_diff": round(d, 4), "ci95": [round(lo, 4), round(hi, 4)],
               "share_of_headroom": round(d / h, 4) if h else None,
               "passes": (not proto["abandon"]) and h > 0 and d >= 0.5 * h and lo > 0}
    vs_each = {a: dict(zip(("mean_diff", "lo", "hi"), [round(x, 4) for x in paired_ci(
        tables[FABRIC]["correct"], tables[a]["correct"], proto["bootstrap_seed"])]))
        for a in BASELINES}
    return {"phase": "confirm", "registration": REGISTRATION, "split": "held-out",
            "seeds": list(HELDOUT_SEEDS), "commit": commit(), "server": server(url),
            "protocol_frozen_at": proto["frozen_at_commit"], "means": m, "primary": primary,
            "gates": gates,
            "claim_passes": primary["passes"] and gates["no_arm_above_oracle"]
            and gates["false_block_pass"],
            "fabric_vs_each_baseline": vs_each, "integration_effort_loc": integration_effort()}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("phase", choices=("baselines", "freeze", "confirm"))
    ap.add_argument("--write", action="store_true")
    ap.add_argument("--qdrant-url", default=os.environ.get("MF_TEST_QDRANT_URL", ""))
    args = ap.parse_args(argv)
    if args.phase != "freeze" and not args.qdrant_url:
        ap.error("a real Qdrant server is required: --qdrant-url or MF_TEST_QDRANT_URL")
    if args.phase == "freeze":
        result = phase_freeze()
    elif args.phase == "baselines":
        result = phase_baselines(args.qdrant_url)
    else:
        result = phase_confirm(args.qdrant_url)
    text = json.dumps(result, indent=2) + "\n"
    if args.write or args.phase == "freeze":
        name = "cp15-v3-protocol.json" if args.phase == "freeze" else f"cp15-v3-{args.phase}.json"
        (OUT / name).write_text(text, encoding="utf-8")
    sys.stdout.write(text)
    _ = ABSTAIN, mean
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
