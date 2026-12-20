"""An action kill switch: stop every gated tool call now, from outside the agents.

While actions are halted, `ActionGate.authorize` (and so `execute`, which
re-authorizes inside its fence) refuses every tool with reason
``actions_halted``, before identity, grants or evidence are consulted. The
refusals are ordinary gate decisions, so they land in the log, the metrics
(`mf_actions_total{allowed="false"}`) and the dashboard like any other.
Retrieval, writes and corrections keep working: halting actions is the safe
degradation, not an outage.

Two switches, either of which halts:

* **A halt file** beside a file store, ``<store>.halt``, holding who halted it,
  when and why. `halt` writes it atomically and `resume` removes it. Every
  process on the store sees it at its next decision, nothing restarts, and it
  survives a restart. ``memorygovfabric halt-actions`` / ``resume-actions``.
* **The environment variable** ``MEMORY_FABRIC_ACTIONS_HALTED`` (any non-empty
  value is the reason), for a store with no file of its own (PostgreSQL,
  ``:memory:``) or for an orchestrator that halts by redeploying.

The switch is checked on every decision with one ``stat``; there is no cache
to go stale. It fails closed: a halt file that cannot be read still halts.
"""

from __future__ import annotations

__stability__ = "beta"

import json
import os
import time
from pathlib import Path
from typing import Any

ENV_HALT = "MEMORY_FABRIC_ACTIONS_HALTED"
ACTIONS_HALTED = "actions_halted"


def halt_path(store: Any) -> Path | None:
    """The halt file for a store (a fabric, or a store path); None if it has no file."""
    if isinstance(store, (str, os.PathLike)):
        path: Any = store
    else:
        try:
            path = store.log.path
        except Exception:
            # An unreadable store cannot locate its halt file. The gate refuses
            # its protected actions with state_unavailable anyway, and the
            # environment switch still applies.
            return None
    text = str(path)
    if not text or text == ":memory:" or "://" in text:
        return None
    return Path(text + ".halt")


def status(store: Any) -> dict[str, Any] | None:
    """Why actions are halted, or None when they are not."""
    reason = os.environ.get(ENV_HALT, "").strip()
    if reason:
        return {"halted": True, "source": "environment", "reason": reason}
    path = halt_path(store)
    if path is None or not path.exists():
        return None
    try:
        record = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(record, dict):
            raise ValueError("not an object")
    except (OSError, ValueError):
        return {"halted": True, "source": "file", "reason": "halt file present but unreadable"}
    return {"halted": True, "source": "file", **{k: record.get(k) for k in
                                                 ("reason", "actor", "at_ms")}}


def halt(store: Any, reason: str, actor: str) -> dict[str, Any]:
    """Halt every gated action on this store until `resume`."""
    if not reason.strip() or not actor.strip():
        raise ValueError("a halt needs a reason and an actor")
    path = halt_path(store)
    if path is None:
        raise ValueError(f"this store has no file to hold a halt; set {ENV_HALT} instead")
    record = {"reason": reason, "actor": actor, "at_ms": int(time.time() * 1000)}
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(record, sort_keys=True), encoding="utf-8")
    os.replace(tmp, path)
    return {"halted": True, "source": "file", **record}


def resume(store: Any) -> bool:
    """Lift a file halt. Returns whether one was lifted. The environment switch
    is lifted by whoever set it."""
    path = halt_path(store)
    if path is None or not path.exists():
        return False
    path.unlink()
    return True
