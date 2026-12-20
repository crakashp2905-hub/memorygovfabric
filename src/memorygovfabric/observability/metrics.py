"""Prometheus metrics for a store, from its own log: `GET /metrics` on `serve`.

Counters are folded incrementally from the log (only events since the last
scrape are read), so a scrape costs the size of what changed, not of the
store. Labels are reason codes, tools and lifecycle states, never memory
content or ids; agent ids are not labels either, since a label per agent is
unbounded cardinality.

    mf_memories{state="active"} 1203
    mf_events_total 48812
    mf_retrievals_total 9120
    mf_writes_total 1311
    mf_actions_total{tool="open_valve",allowed="false"} 3
    mf_refusals_total{reason="blocked_lifecycle"} 17
    mf_withdrawals_total{to="quarantined"} 4
    mf_operations_total{kind="memory_versioned"} 12
"""

from __future__ import annotations

__stability__ = "beta"

import threading
from collections import Counter
from typing import TYPE_CHECKING, Any, Iterable, Mapping

if TYPE_CHECKING:  # pragma: no cover
    from ..fabric import MemoryFabric

def _operations() -> dict[Any, str]:
    from ..events import EventType as E
    return {E.MEMORY_VERSIONED: "memory_versioned", E.SUPPORT_RECOMPUTED: "support_recomputed",
            E.RETRACTION_APPLIED: "retraction_applied", E.INCIDENT_OPENED: "incident_opened",
            E.INCIDENT_CHANGED: "incident_changed", E.GRANT_ISSUED: "grant_issued",
            E.AUTHORITY_ELEVATED: "authority_elevated", E.SOURCE_DISCREDITED: "source_discredited",
            E.CONTENT_ERASED: "content_erased"}


CONTENT_TYPE = "text/plain; version=0.0.4; charset=utf-8"


_OPERATIONS: dict[Any, str] = {}


class StoreMetrics:
    def __init__(self) -> None:
        self._seq = 0
        self._lock = threading.Lock()
        self.retrievals = 0
        self.writes = 0
        self.actions: Counter[tuple[str, str]] = Counter()
        self.refusals: Counter[str] = Counter()
        self.withdrawals: Counter[str] = Counter()
        self.operations: Counter[str] = Counter()

    def _fold(self, fabric: "MemoryFabric") -> None:
        from ..events import EventType

        if not _OPERATIONS:
            _OPERATIONS.update(_operations())
        for e in fabric.log.read(since_seq=self._seq):
            if e.seq is not None:
                self._seq = max(self._seq, e.seq)
            p = e.payload
            if e.type == EventType.RETRIEVAL_PERFORMED:
                self.retrievals += 1
            elif e.type == EventType.MEMORY_CREATED:
                self.writes += 1
            elif e.type == EventType.ACTION_GATED:
                self.actions[(str(p.get("tool")), str(bool(p.get("allowed"))).lower())] += 1
            elif e.type == EventType.ACCESS_DENIED:
                self.refusals[str(p.get("reason_code"))] += 1
            elif e.type in _OPERATIONS:
                self.operations[_OPERATIONS[e.type]] += 1
            elif e.type == EventType.LIFECYCLE_CHANGED and p.get("to") in (
                    "quarantined", "deprecated", "contested", "deleted"):
                self.withdrawals[str(p.get("to"))] += 1

    def render(self, fabric: "MemoryFabric") -> str:
        with self._lock:
            self._fold(fabric)
            states = Counter(m.lifecycle_state.value for m in fabric.state.memories.values())
            lines = [
                "# HELP mf_memories Memories by lifecycle state.",
                "# TYPE mf_memories gauge",
                *(f'mf_memories{{state="{_esc(s)}"}} {n}' for s, n in sorted(states.items())),
                "# HELP mf_events_total Events in the log.",
                "# TYPE mf_events_total counter",
                f"mf_events_total {fabric.log.head_seq or 0}",
                "# TYPE mf_retrievals_total counter",
                f"mf_retrievals_total {self.retrievals}",
                "# TYPE mf_writes_total counter",
                f"mf_writes_total {self.writes}",
                "# HELP mf_actions_total Gate decisions on protected tools.",
                "# TYPE mf_actions_total counter",
                *(f'mf_actions_total{{tool="{_esc(t)}",allowed="{a}"}} {n}'
                  for (t, a), n in sorted(self.actions.items())),
                "# HELP mf_refusals_total Memories refused to an agent, by reason.",
                "# TYPE mf_refusals_total counter",
                *(f'mf_refusals_total{{reason="{_esc(r)}"}} {n}'
                  for r, n in sorted(self.refusals.items())),
                "# HELP mf_operations_total Governance operations by kind: corrections of a"
                " memory, support recomputations, incidents, grants, elevations, discredits.",
                "# TYPE mf_operations_total counter",
                *(f'mf_operations_total{{kind="{_esc(k)}"}} {n}'
                  for k, n in sorted(self.operations.items())),
                "# TYPE mf_withdrawals_total counter",
                *(f'mf_withdrawals_total{{to="{_esc(t)}"}} {n}'
                  for t, n in sorted(self.withdrawals.items())),
            ]
            return "\n".join(lines) + "\n"


def _esc(value: str) -> str:
    return value.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n")


LATENCY_BUCKETS = (0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0)
OUTCOMES = ("ok", "refused", "error")


class RequestLatency:
    """Request counts and a latency histogram per operation, for one agent-facing surface.

    Labels are the surface (``agent_api``, ``mcp``), the operation and an
    outcome from a fixed set (``ok``, ``refused``, ``error``). Operation names
    outside ``operations`` fold into ``unknown`` so a caller cannot grow the
    label set. Nothing about the request body, the memory or the agent is
    kept: no content, no ids, no credential.

        mf_agent_requests_total{surface="agent_api",op="recall",outcome="ok"} 12
        mf_agent_request_seconds_bucket{surface="agent_api",op="recall",le="0.05"} 11
    """

    def __init__(self, surface: str, operations: Iterable[str],
                 buckets: tuple[float, ...] = LATENCY_BUCKETS) -> None:
        self.surface = surface
        self.operations = frozenset(operations)
        self.buckets = tuple(sorted(buckets))
        self._lock = threading.Lock()
        self.requests: Counter[tuple[str, str]] = Counter()
        self._hist: dict[str, list[int]] = {}
        self._sum: dict[str, float] = {}
        self._count: Counter[str] = Counter()
        self._max: dict[str, float] = {}

    def record(self, op: str, outcome: str, seconds: float) -> None:
        label = op if op in self.operations else "unknown"
        result = outcome if outcome in OUTCOMES else "error"
        seconds = max(0.0, float(seconds))
        with self._lock:
            self.requests[(label, result)] += 1
            hist = self._hist.setdefault(label, [0] * len(self.buckets))
            for i, bound in enumerate(self.buckets):
                if seconds <= bound:
                    hist[i] += 1
            self._sum[label] = self._sum.get(label, 0.0) + seconds
            self._count[label] += 1
            self._max[label] = max(self._max.get(label, 0.0), seconds)

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            return {
                "surface": self.surface,
                "requests": [{"op": o, "outcome": r, "count": n}
                             for (o, r), n in sorted(self.requests.items())],
                "latency": {op: {"count": self._count[op],
                                 "sum_seconds": round(self._sum[op], 6),
                                 "max_seconds": round(self._max[op], 6),
                                 "buckets": dict(zip((str(b) for b in self.buckets),
                                                     self._hist[op]))}
                            for op in sorted(self._count)},
            }

    def render(self) -> str:
        """Prometheus text exposition of `snapshot`."""
        m = self.snapshot()
        s = _esc(self.surface)
        lines = ["# HELP mf_agent_requests_total Agent-facing requests by operation and outcome.",
                 "# TYPE mf_agent_requests_total counter"]
        lines += [f'mf_agent_requests_total{{surface="{s}",op="{_esc(r["op"])}",'
                  f'outcome="{r["outcome"]}"}} {r["count"]}' for r in m["requests"]]
        lines += ["# HELP mf_agent_request_seconds Agent-facing request latency.",
                  "# TYPE mf_agent_request_seconds histogram"]
        for op, h in m["latency"].items():
            o = _esc(op)
            lines += [f'mf_agent_request_seconds_bucket{{surface="{s}",op="{o}",le="{le}"}} {n}'
                      for le, n in h["buckets"].items()]
            lines += [f'mf_agent_request_seconds_bucket{{surface="{s}",op="{o}",le="+Inf"}} '
                      f'{h["count"]}',
                      f'mf_agent_request_seconds_sum{{surface="{s}",op="{o}"}} {h["sum_seconds"]}',
                      f'mf_agent_request_seconds_count{{surface="{s}",op="{o}"}} {h["count"]}']
        return "\n".join(lines) + "\n"


_META_RULES = ("MF-COV-001", "MF-COV-002", "MF-COV-003")


def scanner_coverage(reports: Iterable[Any]) -> dict[str, Any]:
    """What the scanner has covered, from its reports: stores scanned, checks run, last run.

    Takes `ScanReport` objects or their `to_json()` dicts. Exports counts by
    provider kind, status, rule and finding kind only: no instance or file
    names, no record ids, no content, no finding text. A check counts as run
    for a scan that read records (``complete`` or ``partial``) and the source
    could support it; one the source cannot support counts as not
    applicable; a scan that read nothing ran no checks.
    """
    from ..scanner.detectors import RULES

    checks = [r.id for r in RULES if r.id not in _META_RULES]
    ran: Counter[str] = Counter()
    not_applicable: Counter[str] = Counter()
    not_run: Counter[str] = Counter()
    status: Counter[str] = Counter()
    providers: Counter[str] = Counter()
    findings: Counter[str] = Counter()
    stores: set[tuple[str, str]] = set()
    records = malformed = scans = 0
    last: int | None = None
    for report in reports:
        r = report.to_json() if hasattr(report, "to_json") else dict(report)
        scans += 1
        source, done = r.get("source", {}), r.get("completeness", {})
        provider = str(source.get("provider", "unknown"))
        providers[provider] += 1
        stores.add((provider, str(source.get("instance", ""))))
        status[str(done.get("status", "unknown"))] += 1
        records += int(done.get("records_read") or 0)
        malformed += int(done.get("malformed") or 0)
        now = (r.get("settings") or {}).get("now_ms")
        if isinstance(now, int) and not isinstance(now, bool):
            last = now if last is None else max(last, now)
        for kind, by_severity in (r.get("counts") or {}).items():
            findings[str(kind)] += sum(int(n) for n in by_severity.values())
        skipped = {str(e.get("detail")) for f in r.get("findings", ())
                   if f.get("rule") == "MF-COV-001" for e in f.get("evidence", ())}
        read = done.get("status") in ("complete", "partial") and int(done.get("records_read") or 0) > 0
        for rule in checks:
            if rule in skipped:
                not_applicable[rule] += 1
            elif read:
                ran[rule] += 1
            else:
                not_run[rule] += 1
    return {
        "scans": scans,
        "stores_scanned": len(stores),
        "scans_by_provider": dict(sorted(providers.items())),
        "scans_by_status": dict(sorted(status.items())),
        "records_read": records,
        "malformed_rows": malformed,
        "last_scan_ms": last,
        "checks": {rule: {"ran": ran[rule], "not_applicable": not_applicable[rule],
                          "not_run": not_run[rule]} for rule in checks},
        "findings_by_kind": dict(sorted(findings.items())),
    }


def render_scanner_coverage(c: Mapping[str, Any]) -> str:
    """The `scanner_coverage` summary as Prometheus text exposition."""
    lines = ["# HELP mf_scanner_stores_scanned Distinct stores scanned.",
             "# TYPE mf_scanner_stores_scanned gauge",
             f"mf_scanner_stores_scanned {c['stores_scanned']}",
             "# TYPE mf_scanner_scans_total counter",
             *(f'mf_scanner_scans_total{{status="{_esc(k)}"}} {v}'
               for k, v in c["scans_by_status"].items()),
             "# TYPE mf_scanner_records_read_total counter",
             f"mf_scanner_records_read_total {c['records_read']}",
             "# HELP mf_scanner_checks_total Scans per rule by whether the rule ran.",
             "# TYPE mf_scanner_checks_total counter"]
    for rule, n in c["checks"].items():
        lines += [f'mf_scanner_checks_total{{rule="{_esc(rule)}",result="{k}"}} {v}'
                  for k, v in n.items()]
    lines += ["# TYPE mf_scanner_findings_total counter",
              *(f'mf_scanner_findings_total{{kind="{_esc(k)}"}} {v}'
                for k, v in c["findings_by_kind"].items())]
    if c.get("last_scan_ms") is not None:
        lines += ["# HELP mf_scanner_last_scan_seconds Reference time of the latest scan.",
                  "# TYPE mf_scanner_last_scan_seconds gauge",
                  f"mf_scanner_last_scan_seconds {c['last_scan_ms'] / 1000:.3f}"]
    return "\n".join(lines) + "\n"
