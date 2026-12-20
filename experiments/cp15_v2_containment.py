"""CP15 v2 containment latency: descriptive, dev seeds only, not a claim.

Containment latency is the time from a withdrawal call returning control to
the caller until the withdrawn record, and every record the withdrawal
reaches, is no longer returned by an enforced recall. It was not a
registered CP15 v2 metric, so it is measured here on the **dev** seeds:
the held-out seeds were spent on the confirm run and are not reused.

    python -m experiments.cp15_v2_containment --write

Per withdrawal it records:
- `call_ms`: the duration of `quarantine` (propagation included);
- `visible_after`: whether any record the withdrawal invalidated was still
  returned by recall straight after the call. Expected 0: the change is
  synchronous.
"""

from __future__ import annotations

import argparse
import json
import os
import statistics
import sys
import tempfile
import time
from typing import Any

from experiments import cp15_v2 as v2


def measure(seed: int) -> dict[str, Any]:
    from memorygovfabric import MemoryFabric
    from memorygovfabric.model import WithdrawalBasis
    from memorygovfabric.sdk import agent

    tmp = tempfile.mkdtemp()
    fabric = MemoryFabric(os.path.join(tmp, "c.db"), auto_activate=True)
    reader = agent(fabric, "reader")
    basis = {v2.CONTRADICTED: WithdrawalBasis.CONTRADICTED,
             v2.SENSITIVE: WithdrawalBasis.SENSITIVE_DATA}
    calls: list[float] = []
    visible = 0
    try:
        for ep in v2.make_episodes(seed):
            ids: dict[int, str] = {}
            for st in ep.steps:
                if st.op == "write":
                    r = st.record
                    assert r is not None
                    ids[r.rid] = fabric.remember(f"writer{r.rid % 3}", r.text, scope="team",
                                                 context={"entity": r.entity})
                elif st.op == "withdraw":
                    assert st.rid is not None
                    began = time.perf_counter()
                    fabric.quarantine(ids[st.rid], reason="cp15 v2 containment",
                                      actor="cp15-operator", basis=basis[st.basis])
                    calls.append(1000 * (time.perf_counter() - began))
                    gone = {ids[r] for r in ep.invalid if r in ids}
                    hits = reader.recall(ep.query, k=10, within=list(ids.values()))
                    visible += int(any(h.memory_id in gone for h in hits))
    finally:
        fabric.close()
    calls.sort()
    return {"seed": seed, "withdrawals": len(calls), "visible_after": visible,
            "call_ms_median": round(statistics.median(calls), 3),
            "call_ms_p95": round(calls[int(0.95 * (len(calls) - 1))], 3),
            "call_ms_max": round(calls[-1], 3)}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--write", action="store_true")
    args = ap.parse_args(argv)
    out = {"experiment": "cp15-v2-containment", "split": "dev", "claim": False,
           "seeds": list(v2.DEV_SEEDS), "commit": v2.commit(),
           "per_seed": [measure(s) for s in v2.DEV_SEEDS]}
    text = json.dumps(out, indent=2) + "\n"
    if args.write:
        (v2.OUT / "cp15-v2-containment.json").write_text(text, encoding="utf-8")
    sys.stdout.write(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
