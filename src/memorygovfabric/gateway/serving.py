"""The gateway over HTTP and MCP, and the read-only reconciliation snapshot.

Three surfaces over one `MemoryGateway`:

* **HTTP** (`GatewayApi`, `build_gateway_server`): ``POST /v1/gateway/<op>``
  with ``Authorization: Bearer <credential>``. Every request is authenticated
  by the gateway itself, so the tenant always comes from the verified
  credential. The transport rules are the agent API's: no plain HTTP off
  loopback unless TLS terminates in front, any ``Origin`` header refused,
  bodies capped, and one 401 for every authentication failure.
* **MCP** (`build_gateway_mcp`): one process bound to one credential, over
  stdio, with three tools: ``gateway_write``, ``gateway_search`` and
  ``gateway_correct``. Administrative operations are not tools: a model is not
  the operator.
* **Reconciliation snapshot** (`snapshot`): what an operator needs to decide
  on reconciliation, read from the gateway's own database **read-only** and
  without calling the provider. The Control Center shows it; the actions it
  suggests are CLI commands that need an administrator credential.

Failures are typed. A refusal returns its stable code, a detail and a remedy;
a provider failure returns ``provider_<kind>`` and whether the effect is known.
Neither leaks a credential: the provider's repr and instance id never hold one.
"""

from __future__ import annotations

__stability__ = "experimental"

import json
import sqlite3
import threading
import time
from collections import Counter
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Iterable, Mapping

from .. import request_id
from ..identity import IdentityError
from ..limits import loads_bounded
from .contract import CONTRACT_VERSION, CoverageReport, GatewayRefused, ProviderError
from .gateway import MemoryGateway, Mode

MAX_BODY = 64 * 1024
"""Largest request body accepted, in bytes."""

POST_OPS = ("write", "update", "correct", "share", "search", "reconcile", "retry", "mode")
GET_OPS = ("coverage", "outbox", "metrics")

_REFUSAL_STATUS = {
    "unauthenticated": HTTPStatus.UNAUTHORIZED,
    "permission_denied": HTTPStatus.FORBIDDEN,
    "version_conflict": HTTPStatus.CONFLICT,
    "not_dead_letter": HTTPStatus.CONFLICT,
    "not_found": HTTPStatus.NOT_FOUND,
    "invalid_basis": HTTPStatus.BAD_REQUEST,
    "invalid_scope": HTTPStatus.BAD_REQUEST,
    "firewall_refused": HTTPStatus.CONFLICT,
}


class RequestError(Exception):
    def __init__(self, status: HTTPStatus, payload: dict[str, Any]) -> None:
        super().__init__(payload.get("error", ""))
        self.status = status
        self.payload = payload


def _bad(detail: str) -> RequestError:
    return RequestError(HTTPStatus.BAD_REQUEST,
                        {"contract": CONTRACT_VERSION, "error": "bad_request", "detail": detail})


def _text(body: Mapping[str, Any], key: str, *, required: bool = True) -> str:
    value = body.get(key)
    if value is None and not required:
        return ""
    if not isinstance(value, str) or not value.strip():
        raise _bad(f"'{key}' must be a non-empty string")
    return value


def _int(body: Mapping[str, Any], key: str, default: int | None = None) -> int:
    value = body.get(key, default)
    if isinstance(value, bool) or not isinstance(value, int):
        raise _bad(f"'{key}' must be an integer")
    return value


class RequestStats:
    """Request counts and latency per operation. Holds no content, id or credential.

    Operation names outside the served set are folded into ``unknown`` so a
    caller cannot grow the label set.
    """

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self.requests: Counter[tuple[str, int]] = Counter()
        self.seconds_sum: dict[str, float] = {}
        self.seconds_max: dict[str, float] = {}

    def record(self, op: str, status: int, seconds: float) -> None:
        label = op if op in POST_OPS + GET_OPS else "unknown"
        with self._lock:
            self.requests[(label, int(status))] += 1
            self.seconds_sum[label] = self.seconds_sum.get(label, 0.0) + seconds
            self.seconds_max[label] = max(self.seconds_max.get(label, 0.0), seconds)

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            return {
                "requests": [{"op": o, "status": s, "count": n}
                             for (o, s), n in sorted(self.requests.items())],
                "latency_seconds_sum": {k: round(v, 6) for k, v in sorted(self.seconds_sum.items())},
                "latency_seconds_max": {k: round(v, 6) for k, v in sorted(self.seconds_max.items())},
            }


class GatewayApi:
    """Maps one authenticated request to one gateway operation."""

    def __init__(self, gateway: MemoryGateway) -> None:
        self.gateway = gateway
        self.stats = RequestStats()

    def handle(self, op: str, bearer: str | None,
               body: Mapping[str, Any]) -> tuple[HTTPStatus, dict[str, Any]]:
        from ..agent_api import decode_credential

        started = time.perf_counter()
        try:
            if not bearer:
                raise IdentityError("no credential")
            credential = decode_credential(bearer)
        except IdentityError:
            self.stats.record(op, int(HTTPStatus.UNAUTHORIZED), time.perf_counter() - started)
            return HTTPStatus.UNAUTHORIZED, _unauthenticated()
        return self.call(op, credential, body)

    def call(self, op: str, credential: Any,
             body: Mapping[str, Any]) -> tuple[HTTPStatus, dict[str, Any]]:
        """`handle` for a caller that already holds a decoded credential."""
        started = time.perf_counter()
        status, payload = self._call(op, credential, body)
        self.stats.record(op, int(status), time.perf_counter() - started)
        return status, payload

    def _call(self, op: str, credential: Any,
              body: Mapping[str, Any]) -> tuple[HTTPStatus, dict[str, Any]]:
        try:
            return HTTPStatus.OK, self._dispatch(op, credential, body)
        except IdentityError:
            return HTTPStatus.UNAUTHORIZED, _unauthenticated()
        except GatewayRefused as refused:
            code = refused.refusal.code
            if code == "unauthenticated":
                return HTTPStatus.UNAUTHORIZED, _unauthenticated()
            return (_REFUSAL_STATUS.get(code, HTTPStatus.FORBIDDEN),
                    {**refused.refusal.to_json(), "error": code})
        except ProviderError as exc:
            return HTTPStatus.BAD_GATEWAY, {
                "contract": CONTRACT_VERSION, "error": f"provider_{exc.kind}",
                "detail": str(exc),
                "applied": {True: "yes", False: "no", None: "unknown"}[exc.applied],
                "remedy": "retry later; an unknown effect is settled by the next delivery"}
        except RequestError as exc:
            return exc.status, exc.payload
        except ValueError as exc:
            return HTTPStatus.BAD_REQUEST, {"contract": CONTRACT_VERSION,
                                            "error": "bad_request", "detail": str(exc)}

    def _dispatch(self, op: str, credential: Any, body: Mapping[str, Any]) -> dict[str, Any]:
        g = self.gateway
        request = body.get("request")
        if request is not None and not isinstance(request, dict):
            raise _bad("'request' must be an object")
        if op == "write":
            return g.write(credential, _text(body, "content"),
                           idempotency_key=_text(body, "idempotency_key"),
                           request=request).to_json()
        if op == "update":
            return g.update(credential, _text(body, "memory_id"), _text(body, "content"),
                            expected_version=_int(body, "expected_version"),
                            reason=_text(body, "reason"), request=request).to_json()
        if op == "correct":
            basis = body.get("basis")
            if basis is not None and not isinstance(basis, str):
                raise _bad("'basis' must be a string")
            return g.correct(credential, _text(body, "memory_id"),
                             reason=_text(body, "reason"), basis=basis).to_json()
        if op == "search":
            limit = _int(body, "limit", 5)
            if not 1 <= limit <= 50:
                raise _bad("'limit' must be between 1 and 50")
            return g.search(credential, _text(body, "query"), limit=limit).to_json()
        if op == "reconcile":
            repair = body.get("repair")
            if repair is not None and not isinstance(repair, bool):
                raise _bad("'repair' must be true or false")
            return g.reconcile(credential, repair=repair).to_json()
        if op == "retry":
            return g.retry_dead_letter(credential, _int(body, "row")).to_json()
        if op == "share":
            return g.share(credential, _text(body, "memory_id"), _text(body, "scope"),
                           reason=_text(body, "reason"))
        if op == "mode":
            return {"contract": CONTRACT_VERSION,
                    "mode": g.set_mode(credential, Mode(_text(body, "mode")),
                                       _text(body, "reason")).value}
        if op == "coverage":
            g.authenticate(credential, "read")
            return g.coverage()
        if op == "metrics":
            g.authenticate(credential, "read")
            return gateway_metrics(g, self.stats)
        if op == "outbox":
            g.authenticate(credential, "administer")
            return {"contract": CONTRACT_VERSION, "rows": g.outbox()}
        raise RequestError(HTTPStatus.NOT_FOUND, {"contract": CONTRACT_VERSION,
                                                  "error": "unknown_operation", "detail": op})


def gateway_metrics(gateway: MemoryGateway, stats: RequestStats) -> dict[str, Any]:
    """Queue depth, provider health, coverage and request latency; no content or ids."""
    cov = gateway.coverage()
    return {
        "contract": CONTRACT_VERSION,
        "mode": cov["mode"],
        "provider_healthy": bool(cov["provider_healthy"]),
        "outbox_depth": {k: int(v) for k, v in sorted(cov["outbox"].items())},
        "instrumented_agents": len(cov["instrumented_agents"]),
        "never_synced": bool(cov["never_synced"]),
        "stale_namespaces": sum(1 for v in cov["stale"].values() if v),
        "unknown_external_records": sum(cov["unknown_external_records"].values()),
        **stats.snapshot(),
    }


def render_gateway_metrics(m: Mapping[str, Any]) -> str:
    """The `gateway_metrics` snapshot as Prometheus text exposition."""
    lines = [
        "# TYPE mf_gateway_provider_healthy gauge",
        f"mf_gateway_provider_healthy {1 if m['provider_healthy'] else 0}",
        "# HELP mf_gateway_outbox_depth Provider deliveries by state.",
        "# TYPE mf_gateway_outbox_depth gauge",
        *(f'mf_gateway_outbox_depth{{state="{k}"}} {v}' for k, v in m["outbox_depth"].items()),
        "# TYPE mf_gateway_stale_namespaces gauge",
        f"mf_gateway_stale_namespaces {m['stale_namespaces']}",
        "# TYPE mf_gateway_instrumented_agents gauge",
        f"mf_gateway_instrumented_agents {m['instrumented_agents']}",
        "# TYPE mf_gateway_requests_total counter",
        *(f'mf_gateway_requests_total{{op="{r["op"]}",status="{r["status"]}"}} {r["count"]}'
          for r in m["requests"]),
        "# TYPE mf_gateway_request_seconds_sum counter",
        *(f'mf_gateway_request_seconds_sum{{op="{k}"}} {v}'
          for k, v in m["latency_seconds_sum"].items()),
        "# TYPE mf_gateway_request_seconds_max gauge",
        *(f'mf_gateway_request_seconds_max{{op="{k}"}} {v}'
          for k, v in m["latency_seconds_max"].items()),
    ]
    return "\n".join(lines) + "\n"


def _unauthenticated() -> dict[str, Any]:
    # One answer for every authentication failure, so a caller cannot tell an
    # unknown agent from an expired or revoked credential.
    return {"contract": CONTRACT_VERSION, "error": "unauthenticated",
            "detail": "credential missing, invalid, expired or revoked",
            "remedy": "issue a fresh credential with `memorygovfabric gateway issue`"}


def build_gateway_server(api: GatewayApi, host: str = "127.0.0.1", port: int = 8767, *,
                         behind_tls: bool = False) -> ThreadingHTTPServer:
    """An HTTP server for `api`. Refuses plain HTTP off loopback unless `behind_tls`."""
    from ..agent_api import check_bind

    check_bind(host, behind_tls)

    class Handler(BaseHTTPRequestHandler):
        server_version = "memory-fabric-gateway"
        sys_version = ""

        def log_message(self, *args: Any) -> None:  # never log headers or bodies
            return

        def _reply(self, status: HTTPStatus, payload: Mapping[str, Any]) -> None:
            data = json.dumps(payload, sort_keys=True, default=str).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.send_header(request_id.HEADER, request_id.request_id_from(self.headers.get(request_id.HEADER)))
            self.end_headers()
            self.wfile.write(data)

        def _route(self) -> str | None:
            if self.headers.get("Origin") is not None:
                self._reply(HTTPStatus.FORBIDDEN, {
                    "contract": CONTRACT_VERSION, "error": "browser_origin_refused",
                    "detail": "requests carrying an Origin header are refused"})
                return None
            parts = self.path.split("?", 1)[0].strip("/").split("/")
            if len(parts) != 3 or parts[:2] != ["v1", "gateway"]:
                self._reply(HTTPStatus.NOT_FOUND, {"contract": CONTRACT_VERSION,
                                                   "error": "not_found", "detail": self.path})
                return None
            return parts[2]

        def _bearer(self) -> str | None:
            header = self.headers.get("Authorization", "")
            return header[7:].strip() if header.startswith("Bearer ") else None

        def do_GET(self) -> None:  # noqa: N802
            op = self._route()
            if op is None:
                return
            if op not in GET_OPS:
                self._reply(HTTPStatus.METHOD_NOT_ALLOWED, {
                    "contract": CONTRACT_VERSION, "error": "method_not_allowed",
                    "detail": f"GET serves {list(GET_OPS)}"})
                return
            self._reply(*api.handle(op, self._bearer(), {}))

        def do_POST(self) -> None:  # noqa: N802
            # Read the body before any reply. A refusal sent with the body still
            # unread, then the socket closed, is a reset on Windows, and the
            # client sees a connection abort instead of the refusal.
            try:
                length = int(self.headers.get("Content-Length", "0"))
            except ValueError:
                length = -1
            raw = self.rfile.read(length) if 0 <= length <= MAX_BODY else None
            if raw is None:  # an unread body must not be parsed as the next request
                self.close_connection = True
            op = self._route()
            if op is None:
                return
            if op not in POST_OPS:
                self._reply(HTTPStatus.METHOD_NOT_ALLOWED, {
                    "contract": CONTRACT_VERSION, "error": "method_not_allowed",
                    "detail": f"POST serves {list(POST_OPS)}"})
                return
            if raw is None:
                self._reply(HTTPStatus.REQUEST_ENTITY_TOO_LARGE, {
                    "contract": CONTRACT_VERSION, "error": "body_too_large",
                    "detail": f"bodies are limited to {MAX_BODY} bytes"})
                return
            try:
                body = loads_bounded(raw or b"{}")
            except ValueError:
                body = None
            if not isinstance(body, dict):
                self._reply(HTTPStatus.BAD_REQUEST, {"contract": CONTRACT_VERSION,
                                                     "error": "bad_request",
                                                     "detail": "body must be a JSON object"})
                return
            self._reply(*api.handle(op, self._bearer(), body))

    server = ThreadingHTTPServer((host, port), Handler)
    server.daemon_threads = True
    return server


# --- MCP ---------------------------------------------------------------------

GATEWAY_TOOLS: list[dict[str, Any]] = [
    {"name": "gateway_write",
     "description": "Store a memory through the gateway. It is screened and recorded with "
                    "provenance before the provider receives a copy.",
     "inputSchema": {"type": "object", "additionalProperties": False,
                     "required": ["content", "idempotency_key"],
                     "properties": {"content": {"type": "string", "minLength": 1,
                                                "maxLength": 16000},
                                    "idempotency_key": {"type": "string", "minLength": 1,
                                                        "maxLength": 128}}}},
    {"name": "gateway_search",
     "description": "Search the provider through the gateway. Every hit is checked against "
                    "the ledger; withheld results are listed with the reason.",
     "inputSchema": {"type": "object", "additionalProperties": False, "required": ["query"],
                     "properties": {"query": {"type": "string", "minLength": 1,
                                              "maxLength": 2000},
                                    "limit": {"type": "integer", "minimum": 1,
                                              "maximum": 20}}}},
    {"name": "gateway_correct",
     "description": "Withdraw a memory of your tenant and delete its provider copy. Needs a "
                    "credential whose role grants 'correct' (operator); an agent is refused.",
     "inputSchema": {"type": "object", "additionalProperties": False,
                     "required": ["memory_id", "reason"],
                     "properties": {"memory_id": {"type": "string", "minLength": 1,
                                                  "maxLength": 128},
                                    "reason": {"type": "string", "minLength": 1,
                                               "maxLength": 2000},
                                    "basis": {"type": "string",
                                              "enum": ["sensitive_data", "contradicted",
                                                       "contrastive_harm", "retracted_at_origin",
                                                       "operator_judgement", "co_occurrence",
                                                       "unstated"]}}}},
]


def build_gateway_mcp(gateway: MemoryGateway, credential: Any) -> Any:
    """An MCP server bound to one credential, with the three gateway tools."""
    from ..mcp.tools import _tool_result, _validate
    from ..mcp.wire import INVALID_PARAMS, Cache, Handled, McpError, Server

    api = GatewayApi(gateway)
    by_name = {t["name"]: t for t in GATEWAY_TOOLS}
    server = Server(name="memory-fabric-gateway", version=CONTRACT_VERSION,
                    capabilities={"tools": {"listChanged": False}},
                    instructions="Reads and writes go through the Memory Security Gateway. "
                                 "Withheld search results are not usable evidence.")

    def tools_list(params: Mapping[str, Any], ctx: Any) -> Any:
        return Handled({"tools": GATEWAY_TOOLS}, Cache(ttl_ms=60_000, scope="public"))

    def tools_call(params: Mapping[str, Any], ctx: Any) -> Any:
        name = params.get("name")
        tool = by_name.get(name) if isinstance(name, str) else None
        if tool is None:
            raise McpError(INVALID_PARAMS, f"unknown tool: {name!r}")
        arguments = params.get("arguments") or {}
        _validate(arguments, tool["inputSchema"])
        op = str(name).removeprefix("gateway_")
        status, payload = api.call(op, credential, arguments)
        if status != HTTPStatus.OK:
            text = f"{payload.get('error')}: {payload.get('detail', '')}"
            if payload.get("remedy"):
                text += f" ({payload['remedy']})"
            return Handled(_tool_result(text, payload, ctx, is_error=True))
        return Handled(_tool_result(json.dumps(payload, sort_keys=True, default=str),
                                    payload, ctx))

    server.methods["tools/list"] = tools_list
    server.methods["tools/call"] = tools_call
    server.methods["server/discover"] = lambda params, ctx: Handled(server.discover())
    return server



# --- read-only reconciliation snapshot ----------------------------------------

UNOBSERVED_PATHS = (
    "clients that call the provider directly, bypassing the gateway",
    "copies, caches or replicas the provider or its clients make on their own",
    "tool calls an agent makes without routing them through the gateway",
)


def provider_coverage(path: str | Path, memory_ids: Iterable[str]) -> dict[str, Any]:
    """What the gateway knows about these memories' copies at its provider, read-only.

    For the blast radius: which copies the provider acknowledged (the memory is
    there, and anything reading the provider may have seen it), which deliveries
    are unresolved, and what the last reconcile of each namespace found for them.
    It does not call the provider, so it describes the provider as of the last
    acknowledgement and reconcile, and lists what the gateway cannot see at all.
    """
    path = Path(path)
    if not path.exists():
        raise FileNotFoundError(f"no gateway database at {path}")
    ids = sorted(set(memory_ids))
    db = sqlite3.connect(f"file:{path.as_posix()}?mode=ro", uri=True)
    try:
        rows: list[dict[str, Any]] = []
        for i in range(0, len(ids), 500):
            chunk = ids[i:i + 500]
            marks = ",".join("?" * len(chunk))
            rows += [{"row": r[0], "op": r[1], "memory_id": r[2], "version": r[3],
                      "tenant": r[4], "namespace": r[5], "state": r[6]}
                     for r in db.execute(
                         "SELECT id, op, memory_id, version, tenant, namespace, state "  # nosec B608
                         f"FROM gw_outbox WHERE memory_id IN ({marks}) ORDER BY id", chunk)]
        meta = dict(db.execute("SELECT key, value FROM gw_meta"))
    finally:
        db.close()
    by_memory: dict[str, list[dict[str, Any]]] = {}
    for row in rows:
        by_memory.setdefault(row["memory_id"], []).append(row)  # oldest first
    copies, unresolved = [], []
    for mid, history in sorted(by_memory.items()):
        # The provider holds what the last acknowledged operation left there: a put
        # leaves a copy (of that version), a delete removes it.
        acked = [r for r in history if r["state"] == "acknowledged"]
        if acked and acked[-1]["op"] == "put":
            last = acked[-1]
            copies.append({"memory_id": mid, "version": last["version"],
                           "namespace": last["namespace"], "tenant": last["tenant"]})
        for r in history:
            if r["state"] not in ("acknowledged", "superseded"):
                unresolved.append({"memory_id": mid, "op": r["op"], "state": r["state"],
                                   "version": r["version"], "namespace": r["namespace"],
                                   "row": r["row"]})
    reconciled: dict[str, Any] = {}
    for namespace in sorted({r["namespace"] for r in rows}):
        raw = meta.get(f"last_reconcile:{namespace}")
        if raw is None:
            reconciled[namespace] = {"reconciled": False}
            continue
        report = json.loads(raw)
        flagged = {k: sorted(set(report.get(k, [])) & set(ids)) for k in (
            "stale_copies", "missing", "withdrawn_present", "modified_out_of_band")}
        reconciled[namespace] = {"reconciled": True, "complete": report.get("complete", False),
                                 "flagged": {k: v for k, v in flagged.items() if v}}
    unknowns = [f"{u['memory_id']} {u['op']} is {u['state']}" for u in unresolved]
    for namespace, r in reconciled.items():
        if not r["reconciled"]:
            unknowns.append(f"namespace {namespace} never reconciled")
        elif not r["complete"] or r["flagged"]:
            unknowns.append(f"namespace {namespace} last reconcile incomplete or flagged")
    coverage = CoverageReport(f"provider copies of {len(ids)} memories",
                              tuple(n for n, r in reconciled.items() if r["reconciled"]),
                              tuple(UNOBSERVED_PATHS), tuple(unknowns))
    return {"provider_copies": copies, "unresolved_deliveries": unresolved,
            "reconcile": reconciled, "not_delivered": sorted(set(ids) - set(by_memory)),
            "mode": meta.get("mode", "observe"), "unobserved_paths": list(UNOBSERVED_PATHS),
            "coverage": coverage.to_json()}


def snapshot(path: str | Path, *, audit_tail: int = 50) -> dict[str, Any]:
    """What reconciliation needs an operator for, read without the provider.

    Opens the gateway database read-only (SQLite ``mode=ro``), so a dashboard
    showing it cannot change delivery state. Provider health is not checked
    here: that needs the provider and a credential, and the snapshot says so.
    """
    path = Path(path)
    if not path.exists():
        raise FileNotFoundError(f"no gateway database at {path}")
    db = sqlite3.connect(f"file:{path.as_posix()}?mode=ro", uri=True)
    try:
        meta = dict(db.execute("SELECT key, value FROM gw_meta").fetchall())
        states = dict(db.execute("SELECT state, COUNT(*) FROM gw_outbox GROUP BY state"))
        attention = [
            {"row": r[0], "op": r[1], "memory_id": r[2], "version": r[3], "tenant": r[4],
             "state": r[5], "attempts": r[6], "last_error": r[7] or "",
             "action": (f"memorygovfabric gateway retry --row {r[0]}" if r[5] == "dead_letter"
                        else "memorygovfabric gateway deliver")}
            for r in db.execute(
                "SELECT id, op, memory_id, version, tenant, state, attempts, last_error"
                " FROM gw_outbox WHERE state IN ('dead_letter', 'ambiguous', 'pending')"
                " ORDER BY CASE state WHEN 'dead_letter' THEN 0 WHEN 'ambiguous' THEN 1"
                " ELSE 2 END, id LIMIT 200")]
        namespaces = []
        for key, value in sorted(meta.items()):
            if not key.startswith("last_reconcile:"):
                continue
            namespace = key.split(":", 1)[1]
            report = json.loads(value)
            findings = {k: report.get(k, []) for k in (
                "stale_copies", "missing", "withdrawn_present", "modified_out_of_band",
                "unknown_records")}
            namespaces.append({
                "namespace": namespace,
                "last_successful_sync_ms": int(meta[f"last_sync_ms:{namespace}"])
                if f"last_sync_ms:{namespace}" in meta else None,
                "complete": report.get("complete", False), "error": report.get("error", ""),
                "in_sync": report.get("in_sync", 0),
                "repairs_enqueued": report.get("repairs_enqueued", 0),
                "counts": {k: len(v) for k, v in findings.items()},
                "findings": {k: v[:50] for k, v in findings.items()},
                "action": "memorygovfabric gateway reconcile --repair",
            })
        audit = [{"seq": r[0], "ts": r[1], "kind": r[2], "actor": r[3],
                  "detail": json.loads(r[4])}
                 for r in db.execute("SELECT seq, ts, kind, actor, detail FROM gw_audit"
                                     " ORDER BY seq DESC LIMIT ?", (audit_tail,))]
        ops = [{"op": r[0], "agent_id": r[1], "count": r[2]}
               for r in db.execute("SELECT op, agent_id, n FROM gw_ops ORDER BY op, agent_id")]
    finally:
        db.close()
    return {
        "contract": CONTRACT_VERSION,
        "read_only": True,
        "mode": meta.get("mode", "observe"),
        "outbox": states,
        "needs_attention": attention,
        "namespaces": namespaces,
        "never_reconciled": not namespaces,
        "observed_operations": ops,
        "audit": audit,
        "not_checked_here": [
            "provider health (needs the provider: `memorygovfabric gateway status`)",
            "records written to the provider since the last reconcile",
        ],
        "unobserved_paths": list(UNOBSERVED_PATHS),
    }
