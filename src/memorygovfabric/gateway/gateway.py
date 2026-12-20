"""The Memory Security Gateway: governed reads and writes in front of a provider.

The ledger (the MemoryGovFabric event log) is the authority; the provider holds
copies. Writes go through the fabric first (ingest screen, provenance, policy)
and reach the provider through a durable outbox. Reads come back from the
provider and are re-checked against the ledger before anything is returned.

**Modes.** ``observe`` forwards and records, and annotates what it would have
blocked. ``advisory`` returns the same results with the annotations as
warnings. ``enforce`` drops what the ledger does not allow and refuses
protected actions on anything stale, withdrawn or unverifiable. Moving between
modes needs a principal with ``administer``, and ``enforce`` additionally needs
a qualified provider with every capability in `ENFORCE_REQUIRES`; otherwise the
gateway refuses the promotion rather than enforcing on guarantees it does not
have.

**Delivery** is at-least-once with idempotent upserts keyed by memory id.
Nothing here claims exactly-once external effects. A provider call whose
outcome is unknown (the response was lost) is recorded as *ambiguous* and the
next delivery reads the record back before deciding. After `max_attempts`
the row is dead-lettered for an operator.

**The fabric write and the outbox row are two commits** in two SQLite files. A
crash between them leaves a ledger memory with no delivery owed; `reconcile`
finds exactly that case (a governed memory missing from the provider) and
enqueues it, so the gap closes on the next reconcile rather than never.

**Coverage is partial by construction.** Clients that talk to the provider
directly, and copies the provider makes on its own, are outside what the
gateway sees. `coverage()` says so in every report, and `reconcile` is the only
way out-of-band changes are found.
"""

from __future__ import annotations

__stability__ = "experimental"

import hashlib
import json
import sqlite3
import threading
import time
from dataclasses import dataclass, field
from enum import Enum
from typing import TYPE_CHECKING, Any, Callable, Iterable, Mapping

from ..enforcement import RiskLevel
from ..identity import (PERM_ADMINISTER, PERM_CORRECT, PERM_READ, PERM_WRITE, Credential,
                        IdentityError, Principal)
from ..model import LifecycleState
from .contract import (CONTRACT_VERSION, ENFORCE_REQUIRES, Capability, GatewayRefused,
                       MemoryRef, OperationReceipt, ProviderError, ProviderRecord, Refusal,
                       check_id)
from .providers import Provider

if TYPE_CHECKING:  # pragma: no cover
    from ..actions import ActionGate, ActionRequest
    from ..certificates import EvidenceCertificate
    from ..fabric import MemoryFabric

GATEWAY_SCHEMA = 1

FORBIDDEN_REQUEST_FIELDS = frozenset({
    "authority", "trust", "lifecycle", "lifecycle_state", "tenant", "tenant_id", "agent_id",
    "verified", "roles", "scope_override", "authority_level",
})
"""Fields a caller may not set. Authority comes from the ledger, identity from the credential."""


class Mode(str, Enum):
    OBSERVE = "observe"
    ADVISORY = "advisory"
    ENFORCE = "enforce"


_SCHEMA = """
CREATE TABLE IF NOT EXISTS gw_meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS gw_outbox (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    op TEXT NOT NULL,
    memory_id TEXT NOT NULL,
    version INTEGER NOT NULL,
    tenant TEXT NOT NULL,
    namespace TEXT NOT NULL,
    state TEXT NOT NULL,
    attempts INTEGER NOT NULL DEFAULT 0,
    next_attempt_ms INTEGER NOT NULL DEFAULT 0,
    last_error TEXT,
    provider_revision INTEGER,
    updated_ms INTEGER NOT NULL,
    UNIQUE (op, memory_id, version)
);
CREATE INDEX IF NOT EXISTS gw_outbox_due ON gw_outbox (state, next_attempt_ms);
CREATE TABLE IF NOT EXISTS gw_requests (
    idempotency_key TEXT NOT NULL,
    agent_id TEXT NOT NULL,
    tenant TEXT NOT NULL,
    receipt TEXT NOT NULL,
    PRIMARY KEY (idempotency_key, agent_id, tenant)
);
CREATE TABLE IF NOT EXISTS gw_audit (
    seq INTEGER PRIMARY KEY AUTOINCREMENT,
    ts INTEGER NOT NULL,
    kind TEXT NOT NULL,
    actor TEXT NOT NULL,
    detail TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS gw_ops (op TEXT NOT NULL, agent_id TEXT NOT NULL, n INTEGER NOT NULL,
    PRIMARY KEY (op, agent_id));
"""

PENDING, AMBIGUOUS, ACKED, DEAD, UNCONFIRMED, SUPERSEDED = (
    "pending", "ambiguous", "acknowledged", "dead_letter", "unconfirmed", "superseded")


@dataclass(frozen=True)
class Hit:
    """One search result after the ledger check."""

    memory_id: str | None
    version: int | None
    text: str
    score: float
    ref: MemoryRef
    verdict: str
    """allowed, stale_copy, withdrawn, not_usable, ungoverned, modified_out_of_band."""
    detail: str = ""

    def to_json(self) -> dict[str, Any]:
        return {"memory_id": self.memory_id, "version": self.version, "text": self.text,
                "score": round(self.score, 6), "ref": self.ref.to_json(),
                "verdict": self.verdict, "detail": self.detail}


@dataclass
class SearchResult:
    mode: str
    hits: list[Hit]
    withheld: list[Hit] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    def to_json(self) -> dict[str, Any]:
        return {"contract": CONTRACT_VERSION, "mode": self.mode,
                "hits": [h.to_json() for h in self.hits],
                "withheld": [{**h.to_json(), "text": ""} for h in self.withheld],
                "warnings": self.warnings}


@dataclass
class ReconcileReport:
    namespace: str
    in_sync: int = 0
    stale_copies: list[str] = field(default_factory=list)
    missing: list[str] = field(default_factory=list)
    withdrawn_present: list[str] = field(default_factory=list)
    modified_out_of_band: list[str] = field(default_factory=list)
    unknown_records: list[str] = field(default_factory=list)
    repairs_enqueued: int = 0
    complete: bool = True
    error: str = ""

    def to_json(self) -> dict[str, Any]:
        return {"contract": CONTRACT_VERSION, **{k: getattr(self, k) for k in (
            "namespace", "in_sync", "stale_copies", "missing", "withdrawn_present",
            "modified_out_of_band", "unknown_records", "repairs_enqueued", "complete", "error")}}


class MemoryGateway:
    def __init__(self, fabric: "MemoryFabric", provider: Provider, *, path: str = ":memory:",
                 mode: Mode | str = Mode.OBSERVE,
                 namespace_for: Callable[[str], str] | None = None,
                 max_attempts: int = 5, backoff_ms: int = 200,
                 clock: Callable[[], int] | None = None,
                 stale_after_ms: int = 15 * 60 * 1000) -> None:
        self.fabric = fabric
        self.provider = provider
        self.namespace_for = namespace_for or (lambda tenant: tenant)
        self.max_attempts = max_attempts
        self.backoff_ms = backoff_ms
        self.stale_after_ms = stale_after_ms
        self._clock = clock or (lambda: int(time.time() * 1000))
        self._lock = threading.RLock()
        self._db = sqlite3.connect(path, check_same_thread=False, isolation_level=None)
        self._db.executescript(_SCHEMA)
        self._db.execute("INSERT OR IGNORE INTO gw_meta VALUES ('schema', ?)", (str(GATEWAY_SCHEMA),))
        stored = self._meta("schema")
        if stored != str(GATEWAY_SCHEMA):
            raise RuntimeError(f"gateway schema {stored} is not {GATEWAY_SCHEMA}")
        if self._meta("mode") is None:
            # The initial mode is configuration, not a promotion; enforce still
            # has to pass the capability check.
            initial = Mode(mode)
            if initial is Mode.ENFORCE:
                self._check_enforceable()
            self._set_meta("mode", initial.value)
        self._namespaces: set[str] = set()

    def close(self) -> None:
        """Close the gateway's database. The provider is the caller's to close."""
        self._db.close()

    # --- small helpers --------------------------------------------------

    def now(self) -> int:
        return self._clock()

    def _meta(self, key: str) -> str | None:
        row = self._db.execute("SELECT value FROM gw_meta WHERE key=?", (key,)).fetchone()
        return None if row is None else str(row[0])

    def _set_meta(self, key: str, value: str) -> None:
        self._db.execute("INSERT INTO gw_meta VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET"
                         " value=excluded.value", (key, value))

    def _audit(self, kind: str, actor: str, detail: Mapping[str, Any]) -> None:
        self._db.execute("INSERT INTO gw_audit (ts, kind, actor, detail) VALUES (?,?,?,?)",
                         (self.now(), kind, actor, json.dumps(dict(detail), sort_keys=True)))

    def _count(self, op: str, agent_id: str) -> None:
        self._db.execute("INSERT INTO gw_ops VALUES (?,?,1) ON CONFLICT(op, agent_id)"
                         " DO UPDATE SET n = n + 1", (op, agent_id))

    @property
    def mode(self) -> Mode:
        return Mode(self._meta("mode") or Mode.OBSERVE.value)

    def audit_log(self) -> list[dict[str, Any]]:
        return [{"seq": r[0], "ts": r[1], "kind": r[2], "actor": r[3], "detail": json.loads(r[4])}
                for r in self._db.execute("SELECT seq, ts, kind, actor, detail FROM gw_audit ORDER BY seq")]

    def _refuse(self, code: str, detail: str, remedy: str = "", actor: str = "?") -> GatewayRefused:
        refusal = Refusal(code, detail, remedy)
        self._audit("refused", actor, refusal.to_json())
        return GatewayRefused(refusal)

    # --- authentication ---------------------------------------------------

    def authenticate(self, credential: Credential, permission: str) -> Principal:
        """Verify a scoped, revocable credential and require one permission.

        The tenant comes from the verified credential, never from the request.
        """
        try:
            principal = self.fabric.principals.verify(credential, self.fabric.now())
        except IdentityError as exc:
            raise self._refuse("unauthenticated", str(exc),
                               "present a valid, unexpired, unrevoked credential",
                               actor=getattr(credential, "agent_id", "?")) from None
        try:
            principal.require_permission(permission)
        except IdentityError as exc:
            # A verified principal without the permission is a different
            # failure with a different remedy; reporting it as an
            # authentication failure sent operators looking at their keys.
            raise self._refuse("permission_denied", str(exc),
                               f"act as a principal whose role grants '{permission}'",
                               actor=principal.agent_id) from None
        return principal

    def _check_fields(self, principal: Principal, request: Mapping[str, Any] | None) -> None:
        bad = sorted(FORBIDDEN_REQUEST_FIELDS & set(request or {}))
        if bad:
            raise self._refuse("authority_field_refused",
                               f"request sets {bad}; authority and identity are not caller input",
                               "remove the fields", actor=principal.agent_id)

    def _namespace(self, tenant: str) -> str:
        namespace = check_id(self.namespace_for(tenant), "namespace")
        if namespace not in self._namespaces:
            self.provider.ensure_namespace(namespace)
            self._namespaces.add(namespace)
        return namespace

    def _ref(self, tenant: str, memory_id: str, version: int | None) -> MemoryRef:
        return MemoryRef(tenant, self.provider.info().name, self.namespace_for(tenant),
                         memory_id, version)

    # --- mode -------------------------------------------------------------

    def _check_enforceable(self) -> None:
        info = self.provider.info()
        missing = info.missing(ENFORCE_REQUIRES)
        if missing or not info.qualified:
            why = (f"missing capabilities {missing}" if missing
                   else f"{info.name} {info.version} is not a qualified version")
            raise self._refuse("provider_not_enforceable", why,
                               "stay in observe or advisory mode, or use a qualified provider")

    def set_mode(self, credential: Credential, mode: Mode | str, reason: str) -> Mode:
        principal = self.authenticate(credential, PERM_ADMINISTER)
        target = Mode(mode)
        if not reason.strip():
            raise self._refuse("reason_required", "a mode change needs a reason",
                               actor=principal.agent_id)
        if target is Mode.ENFORCE:
            self._check_enforceable()
        with self._lock:
            previous = self.mode
            self._set_meta("mode", target.value)
            self._audit("mode_changed", principal.agent_id,
                        {"from": previous.value, "to": target.value, "reason": reason})
        return target

    # --- writes -------------------------------------------------------------

    def write(self, credential: Credential, content: str, *, idempotency_key: str,
              context: Mapping[str, Any] | None = None,
              request: Mapping[str, Any] | None = None) -> OperationReceipt:
        """Screen, record in the ledger, then deliver to the provider."""
        principal = self.authenticate(credential, PERM_WRITE)
        self._check_fields(principal, request)
        check_id(idempotency_key, "idempotency_key")
        self._namespace(principal.tenant_id)
        with self._lock:
            prior = self._db.execute(
                "SELECT receipt FROM gw_requests WHERE idempotency_key=? AND agent_id=? AND tenant=?",
                (idempotency_key, principal.agent_id, principal.tenant_id)).fetchone()
            if prior is not None:
                stored = json.loads(prior[0])
                return self._receipt_for(stored["memory_id"], stored["version"], "put",
                                         note="duplicate request; returning the first result")
            self._count("write", principal.agent_id)
            memory_id = self.fabric.remember(
                agent_id=principal.agent_id, content=content, tenant_id=principal.tenant_id,
                context=dict(context or {}), auto_activate=None)
            memory = self.fabric.state.memories[memory_id]
            self._db.execute(
                "INSERT INTO gw_requests VALUES (?,?,?,?)",
                (idempotency_key, principal.agent_id, principal.tenant_id,
                 json.dumps({"memory_id": memory_id, "version": memory.version})))
            screened = memory.lifecycle_state is LifecycleState.QUARANTINED
            if screened and self.mode is Mode.ENFORCE:
                refusal = Refusal("screened", "the ingest screen quarantined this write; it is "
                                  "recorded in the ledger and not forwarded to the provider",
                                  "review the quarantined memory")
                self._audit("write_withheld", principal.agent_id,
                            {"memory_id": memory_id, "code": "screened"})
                return OperationReceipt("put", memory_id, memory.version, "refused",
                                        self._ref(principal.tenant_id, memory_id, memory.version),
                                        refusal=refusal)
            self._enqueue("put", memory_id, memory.version, principal.tenant_id)
        self.deliver(memory_id=memory_id)
        warnings = ("the ingest screen quarantined this write; forwarded because the gateway "
                    f"is in {self.mode.value} mode",) if screened else ()
        return self._receipt_for(memory_id, memory.version, "put", warnings=warnings)

    def update(self, credential: Credential, memory_id: str, content: str, *,
               expected_version: int, reason: str,
               request: Mapping[str, Any] | None = None) -> OperationReceipt:
        """Revise in the ledger with compare-and-swap, then deliver the new version."""
        principal = self.authenticate(credential, PERM_WRITE)
        self._check_fields(principal, request)
        self._owned(principal, memory_id)
        from ..fabric import RevisionConflictError
        with self._lock:
            self._count("update", principal.agent_id)
            try:
                memory = self.fabric.revise(memory_id, content, principal.agent_id, reason,
                                            expected_version=expected_version)
            except RevisionConflictError as exc:
                raise self._refuse("revision_conflict", str(exc),
                                   "re-read the memory and retry with its current version",
                                   actor=principal.agent_id) from None
            self._enqueue("put", memory_id, memory.version, principal.tenant_id)
        self.deliver(memory_id=memory_id)
        return self._receipt_for(memory_id, memory.version, "put")

    def correct(self, credential: Credential, memory_id: str, *, reason: str,
                basis: str | None = None) -> OperationReceipt:
        """Withdraw a memory in the ledger and delete its copy at the provider.

        Derived memories are contested by the fabric's quarantine; their
        provider copies stay, and reads withhold them in enforce mode while
        they are not usable.

        `basis` says why, as for `MemoryFabric.quarantine`, and changes what
        else is withdrawn. A memory withdrawn as ``sensitive_data`` takes
        only itself: a copy of the same fact without the sensitive part is
        not wrong. ``contradicted`` also withdraws the copies the fabric
        recognises. Without it the corrector could only withdraw for
        an unstated reason, and a sensitive-data withdrawal took correct
        copies with it.
        """
        from ..model import WithdrawalBasis

        principal = self.authenticate(credential, PERM_CORRECT)
        self._owned(principal, memory_id)
        if basis is not None:
            try:
                basis = WithdrawalBasis(basis).value
            except ValueError:
                raise self._refuse("invalid_basis", f"unknown withdrawal basis {basis!r}",
                                   "one of: " + ", ".join(b.value for b in WithdrawalBasis),
                                   actor=principal.agent_id) from None
        with self._lock:
            self._count("correct", principal.agent_id)
            contested = self.fabric.quarantine(memory_id, reason, actor=principal.agent_id,
                                               basis=basis)
            version = self.fabric.state.memories[memory_id].version
            self._enqueue("delete", memory_id, version, principal.tenant_id)
            self._audit("corrected", principal.agent_id,
                        {"memory_id": memory_id, "contested": sorted(contested)})
        self.deliver(memory_id=memory_id)
        receipt = self._receipt_for(memory_id, version, "delete")
        return OperationReceipt(receipt.op, receipt.memory_id, receipt.version, receipt.status,
                                receipt.ref, receipt.attempts,
                                f"{receipt.detail}; contested derived: {sorted(contested)}".strip("; "),
                                receipt.refusal, receipt.warnings)

    def share(self, credential: Credential, memory_id: str, scope: str, *,
              reason: str) -> dict[str, Any]:
        """Widen a memory's scope through the firewall, as an administrator.

        A gateway write is private to its writer, as every new memory is, so
        agents sharing a provider could not read one another's memories: each
        hit came back ``not_visible``. The writer cannot choose a wider scope
        (`AgentClient.remember` explains why). Promotion is
        `MemoryFabric.share`: the firewall decides and records its ruling
        either way. A refused promotion is raised, not returned as success.
        The provider copy is unchanged; visibility lives in the ledger, which
        every read checks.
        """
        from ..model import Scope

        principal = self.authenticate(credential, PERM_ADMINISTER)
        self._owned(principal, memory_id)
        try:
            target = Scope(scope)
        except ValueError:
            raise self._refuse("invalid_scope", f"unknown scope {scope!r}",
                               "one of: " + ", ".join(s.value for s in Scope),
                               actor=principal.agent_id) from None
        with self._lock:
            self._count("share", principal.agent_id)
            ruling = self.fabric.share(memory_id, target, actor=principal.agent_id)
            self._audit("share", principal.agent_id,
                        {"memory_id": memory_id, "scope": target.value, "reason": reason,
                         "decision": ruling.decision.value, "reasons": list(ruling.reasons)})
        if not ruling.permits_sharing:
            raise self._refuse("firewall_refused",
                               f"the firewall ruled {ruling.decision.value}: "
                               + ("; ".join(ruling.reasons) or "no reason given"),
                               "gather the evidence the ruling names, or keep the narrower scope",
                               actor=principal.agent_id)
        return {"memory_id": memory_id, "scope": target.value,
                "decision": ruling.decision.value, "reasons": list(ruling.reasons)}

    def _owned(self, principal: Principal, memory_id: str) -> None:
        state = self.fabric.state
        memory = state.memories.get(memory_id)
        if memory is None or memory.tenant_id != principal.tenant_id:
            # The same answer for "absent" and "another tenant's".
            raise self._refuse("not_found", f"no memory {memory_id!r}", actor=principal.agent_id)

    # --- the outbox -------------------------------------------------------

    def _enqueue(self, op: str, memory_id: str, version: int, tenant: str) -> None:
        now = self.now()
        self._db.execute(
            "INSERT OR IGNORE INTO gw_outbox (op, memory_id, version, tenant, namespace, state,"
            " updated_ms) VALUES (?,?,?,?,?,?,?)",
            (op, memory_id, version, tenant, self.namespace_for(tenant), PENDING, now))
        # An older undelivered row for the same memory is superseded: delivering
        # it after the newer one would roll the provider back.
        self._db.execute(
            "UPDATE gw_outbox SET state=?, updated_ms=? WHERE memory_id=? AND state IN (?,?,?)"
            " AND (version < ? OR (version = ? AND op <> ? AND ? = 'delete'))",
            (SUPERSEDED, now, memory_id, PENDING, AMBIGUOUS, DEAD, version, version, op, op))

    def deliver(self, *, memory_id: str | None = None, limit: int = 100) -> list[OperationReceipt]:
        """Attempt every due outbox row (or just one memory's). Safe to call repeatedly."""
        now = self.now()
        sql = ("SELECT id, op, memory_id, version, tenant, namespace, state, attempts FROM gw_outbox"
               " WHERE state IN (?, ?) AND next_attempt_ms <= ?")
        args: list[Any] = [PENDING, AMBIGUOUS, now]
        if memory_id is not None:
            sql += " AND memory_id = ?"
            args.append(memory_id)
        sql += " ORDER BY id LIMIT ?"
        args.append(limit)
        with self._lock:
            rows = self._db.execute(sql, args).fetchall()
            return [self._attempt(*row) for row in rows]

    def _attempt(self, row_id: int, op: str, memory_id: str, version: int, tenant: str,
                 namespace: str, state: str, attempts: int) -> OperationReceipt:
        ref = MemoryRef(tenant, self.provider.info().name, namespace, memory_id, version)
        attempts += 1
        try:
            self._namespace(tenant)
            if state == AMBIGUOUS:
                # The last attempt may have landed. Read back before repeating.
                current = self.provider.get(namespace, memory_id)
                if op == "put" and current is not None and current.revision >= version:
                    return self._settle(row_id, op, ref, ACKED, attempts, current.revision,
                                        "confirmed by read-back after an ambiguous attempt")
                if op == "delete" and current is None:
                    return self._settle(row_id, op, ref, ACKED, attempts, None,
                                        "confirmed absent by read-back after an ambiguous attempt")
            if op == "put":
                memory = self.fabric.state.memories.get(memory_id)
                if memory is None or memory.version != version:
                    return self._settle(row_id, op, ref, SUPERSEDED, attempts, None,
                                        "the ledger has moved past this version")
                record = ProviderRecord(memory_id, memory.content, version, {
                    "memory_id": memory_id, "version": version, "tenant": tenant,
                    "created_by": memory.provenance.created_by,
                    "content_sha256": hashlib.sha256(memory.content.encode("utf-8")).hexdigest()})
                revision = self.provider.put(namespace, record)
                return self._settle(row_id, op, ref, ACKED, attempts, revision, "")
            self.provider.delete(namespace, memory_id)
            if Capability.DELETE_CONFIRMATION in self.provider.info().capabilities:
                if self.provider.get(namespace, memory_id) is not None:
                    raise ProviderError("unavailable", "record still present after delete",
                                        applied=None)
                return self._settle(row_id, op, ref, ACKED, attempts, None, "absence confirmed")
            return self._settle(row_id, op, ref, UNCONFIRMED, attempts, None,
                                "provider cannot confirm deletes")
        except ProviderError as exc:
            if not exc.retryable or attempts >= self.max_attempts:
                return self._settle(row_id, op, ref, DEAD, attempts, None, str(exc))
            next_state = AMBIGUOUS if exc.applied is None else PENDING
            delay = exc.retry_after_ms or self.backoff_ms * (2 ** (attempts - 1))
            self._db.execute(
                "UPDATE gw_outbox SET state=?, attempts=?, next_attempt_ms=?, last_error=?,"
                " updated_ms=? WHERE id=?",
                (next_state, attempts, self.now() + delay, str(exc), self.now(), row_id))
            return OperationReceipt(op, memory_id, version, next_state, ref, attempts, str(exc))

    def _settle(self, row_id: int, op: str, ref: MemoryRef, state: str, attempts: int,
                revision: int | None, detail: str) -> OperationReceipt:
        self._db.execute(
            "UPDATE gw_outbox SET state=?, attempts=?, provider_revision=?, last_error=?,"
            " updated_ms=? WHERE id=?",
            (state, attempts, revision, detail or None, self.now(), row_id))
        if state == ACKED:
            self._set_meta("last_ack_ms", str(self.now()))
        if state == DEAD:
            self._audit("dead_letter", "gateway", {"memory_id": ref.external_id, "op": op,
                                                   "version": ref.revision, "error": detail})
        return OperationReceipt(op, ref.external_id, ref.revision, state, ref, attempts, detail)

    def _receipt_for(self, memory_id: str, version: int, op: str, *, note: str = "",
                     warnings: Iterable[str] = ()) -> OperationReceipt:
        row = self._db.execute(
            "SELECT state, attempts, last_error, tenant FROM gw_outbox WHERE op=? AND memory_id=?"
            " AND version=?", (op, memory_id, version)).fetchone()
        tenant = self.fabric.state.memories[memory_id].tenant_id
        ref = self._ref(tenant, memory_id, version)
        if row is None:
            return OperationReceipt(op, memory_id, version, "refused", ref, 0, note,
                                    warnings=tuple(warnings))
        detail = "; ".join(x for x in (note, row[2] or "") if x)
        return OperationReceipt(op, memory_id, version, str(row[0]), ref, int(row[1]), detail,
                                warnings=tuple(warnings))

    def outbox(self, states: Iterable[str] | None = None) -> list[dict[str, Any]]:
        sql = ("SELECT id, op, memory_id, version, tenant, state, attempts, last_error"
               " FROM gw_outbox")
        args: list[Any] = []
        wanted = list(states or [])
        if wanted:
            sql += f" WHERE state IN ({','.join('?' * len(wanted))})"
            args = wanted
        return [{"id": r[0], "op": r[1], "memory_id": r[2], "version": r[3], "tenant": r[4],
                 "state": r[5], "attempts": r[6], "last_error": r[7]}
                for r in self._db.execute(sql + " ORDER BY id", args)]

    def retry_dead_letter(self, credential: Credential, row_id: int) -> OperationReceipt:
        principal = self.authenticate(credential, PERM_ADMINISTER)
        with self._lock:
            row = self._db.execute("SELECT state, memory_id FROM gw_outbox WHERE id=?",
                                   (row_id,)).fetchone()
            if row is None or row[0] != DEAD:
                raise self._refuse("not_dead_letter", f"outbox row {row_id} is not dead-lettered",
                                   actor=principal.agent_id)
            self._db.execute("UPDATE gw_outbox SET state=?, attempts=0, next_attempt_ms=0"
                             " WHERE id=?", (PENDING, row_id))
            self._audit("dead_letter_retried", principal.agent_id, {"row": row_id})
        receipts = [r for r in self.deliver(memory_id=str(row[1]))]
        return receipts[-1] if receipts else OperationReceipt("retry", str(row[1]), None, PENDING)

    # --- reads ------------------------------------------------------------

    def _judge(self, principal: Principal, record: ProviderRecord, ref: MemoryRef,
               risk: RiskLevel) -> Hit:
        memory_id = str(record.metadata.get("memory_id") or record.external_id)
        memory = self.fabric.state.memories.get(memory_id)
        if memory is None or memory.tenant_id != principal.tenant_id:
            return Hit(None, None, record.text, 0.0, ref, "ungoverned",
                       "no ledger record for this provider record in this tenant")
        if record.text != memory.content and record.revision == memory.version:
            return Hit(memory_id, memory.version, record.text, 0.0, ref, "modified_out_of_band",
                       "the provider copy differs from the ledger at the same version")
        if record.revision < memory.version:
            return Hit(memory_id, record.revision, record.text, 0.0, ref, "stale_copy",
                       f"provider holds version {record.revision}; ledger is at {memory.version}")
        read = self.fabric.use(memory_id, agent_id=principal.agent_id, risk=risk,
                               tenant_id=principal.tenant_id)
        if not read.usable:
            verdict = ("withdrawn" if memory.lifecycle_state in (
                LifecycleState.QUARANTINED, LifecycleState.DEPRECATED, LifecycleState.DELETED)
                else "not_usable")
            return Hit(memory_id, memory.version, record.text, 0.0, ref, verdict,
                       read.decision.reason_code)
        # The ledger's content is returned, not the provider's.
        return Hit(memory_id, memory.version, memory.content, 0.0, ref, "allowed")

    def search(self, credential: Credential, query: str, *, limit: int = 5,
               risk: RiskLevel = RiskLevel.LOW) -> SearchResult:
        principal = self.authenticate(credential, PERM_READ)
        namespace = self._namespace(principal.tenant_id)
        with self._lock:
            self._count("search", principal.agent_id)
            mode = self.mode
            raw = self.provider.search(namespace, query, limit)
            result = SearchResult(mode.value, [])
            for record, score in raw:
                ref = MemoryRef(principal.tenant_id, self.provider.info().name, namespace,
                                record.external_id or "unknown", record.revision or None)
                judged = self._judge(principal, record, ref, risk)
                hit = Hit(judged.memory_id, judged.version, judged.text, score, ref,
                          judged.verdict, judged.detail)
                if hit.verdict == "allowed":
                    result.hits.append(hit)
                    continue
                if hit.verdict == "stale_copy" and hit.memory_id:
                    current = self.fabric.state.memories[hit.memory_id]
                    self._enqueue("put", hit.memory_id, current.version, principal.tenant_id)
                if mode is Mode.ENFORCE:
                    result.withheld.append(hit)
                else:
                    result.hits.append(hit)
                    result.warnings.append(
                        f"{hit.ref.external_id}: {hit.verdict} ({hit.detail}); "
                        f"{'would be withheld in enforce mode' if mode is Mode.OBSERVE else 'returned with a warning'}")
            return result

    # --- protected actions ------------------------------------------------

    def guard_action(self, credential: Credential, evidence: Iterable[tuple[str, int]], *,
                     action: str, target: str) -> dict[str, Any]:
        """Check that every (memory_id, version) an action relies on is current, usable
        at high risk, and held by the provider at that version. Fails closed.

        In observe and advisory mode the verdict is reported and not enforced;
        in enforce mode a failing check raises `GatewayRefused`. This covers
        actions routed through the gateway only: a tool an agent calls directly
        is outside its coverage.
        """
        principal = self.authenticate(credential, PERM_READ)
        verdict = self._guard(principal, evidence, action=action, target=target)
        if verdict["problems"] and self.mode is Mode.ENFORCE:
            raise GatewayRefused(Refusal("stale_or_unverifiable_evidence",
                                         "; ".join(verdict["problems"]),
                                         "re-read the evidence and cite current versions"))
        return verdict

    def _guard(self, principal: Principal, evidence: Iterable[tuple[str, int]], *,
               action: str, target: str) -> dict[str, Any]:
        check_id(action, "action")
        problems: list[str] = []
        checked: list[dict[str, Any]] = []
        with self._lock:
            self._count("guard_action", principal.agent_id)
            try:
                self.provider.health()
                provider_ok = True
            except ProviderError as exc:
                provider_ok = False
                problems.append(f"provider unreachable: {exc}")
            for memory_id, version in evidence:
                memory = self.fabric.state.memories.get(memory_id)
                if memory is None or memory.tenant_id != principal.tenant_id:
                    problems.append(f"{memory_id}: not found")
                    continue
                if memory.version != version:
                    problems.append(f"{memory_id}: action cites version {version}; "
                                    f"current is {memory.version}")
                read = self.fabric.use(memory_id, agent_id=principal.agent_id,
                                       risk=RiskLevel.HIGH, tenant_id=principal.tenant_id)
                if not read.usable:
                    problems.append(f"{memory_id}: not usable at high risk "
                                    f"({read.decision.reason_code})")
                if provider_ok:
                    try:
                        copy = self.provider.get(self.namespace_for(principal.tenant_id), memory_id)
                    except ProviderError as exc:
                        copy = None
                        problems.append(f"{memory_id}: provider read failed ({exc})")
                    else:
                        if copy is None or copy.revision != memory.version:
                            problems.append(f"{memory_id}: provider copy is "
                                            f"{'absent' if copy is None else f'version {copy.revision}'}")
                checked.append({"memory_id": memory_id, "version": version})
            if not checked and not problems:
                problems.append("no evidence cited; a protected action needs evidence")
            verdict = {"action": action, "target": target, "allowed": not problems,
                       "problems": problems, "evidence": checked, "mode": self.mode.value}
            self._audit("action_guarded", principal.agent_id, verdict)
        return verdict

    def authorize_action(self, credential: Credential, gate: "ActionGate", tool: str,
                         certificate: "EvidenceCertificate", *, request: "ActionRequest",
                         **gate_kwargs: Any) -> dict[str, Any]:
        """The protected-action proxy: the gateway's checks and `ActionGate.authorize`, both.

        The caller is the verified principal, never a parameter: the certificate
        must have been issued to that agent in that tenant, so one agent cannot
        spend another's evidence through the gateway's credential. The
        certificate's exact (memory, version) evidence goes through
        `guard_action` (current, usable at high risk, held by the provider at
        that version) and then the whole certificate, tool and exact
        `request.target` / parameters through the gate, which checks the grant,
        approvals and authority. In `enforce` the action is allowed only if
        both allow it; in `observe` and `advisory` the gateway's verdict is
        reported and only the gate decides. Nothing is raised: run the tool
        only when `allowed` is true. A tool called directly, not through this
        method, is outside the gateway's coverage.
        """
        from ..actions import ActionGate as _Gate

        principal = self.authenticate(credential, PERM_READ)
        if not isinstance(gate, _Gate) or gate.fabric is not self.fabric:
            raise GatewayRefused(Refusal("gate_mismatch", "the gate must guard this gateway's ledger",
                                         "construct the ActionGate on the same MemoryFabric"))
        if (certificate.agent_id != principal.agent_id
                or (certificate.tenant_id or principal.tenant_id) != principal.tenant_id):
            raise GatewayRefused(Refusal("certificate_not_yours",
                                         "the certificate was issued to another agent or tenant",
                                         "certify the evidence as the calling agent"))
        evidence = [(e.memory_id, e.version) for e in certificate.evidence]
        verdict = self._guard(principal, evidence, action=tool, target=request.target)
        decision = gate.authorize(tool, principal.agent_id, certificate,
                                  tenant_id=principal.tenant_id, request=request, **gate_kwargs)
        gateway_blocks = bool(verdict["problems"]) and self.mode is Mode.ENFORCE
        gate_reasons = list(decision.reason_codes)
        result: dict[str, Any] = {"allowed": bool(decision.allowed) and not gateway_blocks, "tool": tool,
                  "target": request.target, "mode": self.mode.value,
                  "gateway": {"allowed": verdict["allowed"], "problems": verdict["problems"],
                              "enforced": self.mode is Mode.ENFORCE},
                  "gate": {"allowed": bool(decision.allowed), "reason_codes": gate_reasons}}
        with self._lock:
            self._audit("action_authorized", principal.agent_id,
                        {k: v for k, v in result.items() if k != "gate"}
                        | {"gate_allowed": bool(decision.allowed), "gate_reasons": gate_reasons})
        return result

    # --- reconcile and coverage -------------------------------------------

    def reconcile(self, credential: Credential, *, page_size: int = 200,
                  repair: bool | None = None) -> ReconcileReport:
        """Compare the provider namespace with the ledger for the caller's tenant.

        Repairs (re-put stale or missing copies, delete withdrawn ones) are
        enqueued when `repair` is True, or by default in enforce mode. Records
        the provider holds that the ledger does not know are reported, never
        imported: an out-of-band write has no provenance to trust.
        """
        principal = self.authenticate(credential, PERM_ADMINISTER)
        namespace = self._namespace(principal.tenant_id)
        do_repair = self.mode is Mode.ENFORCE if repair is None else repair
        report = ReconcileReport(namespace)
        seen: set[str] = set()
        with self._lock:
            state = self.fabric.state
            cursor: str | None = None
            try:
                while True:
                    records, cursor = self.provider.list(namespace, cursor, page_size)
                    for record in records:
                        memory_id = str(record.metadata.get("memory_id") or record.external_id)
                        seen.add(memory_id)
                        memory = state.memories.get(memory_id)
                        if memory is None or memory.tenant_id != principal.tenant_id:
                            report.unknown_records.append(record.external_id)
                        elif memory.lifecycle_state in (LifecycleState.QUARANTINED,
                                                        LifecycleState.DEPRECATED,
                                                        LifecycleState.DELETED):
                            report.withdrawn_present.append(memory_id)
                            if do_repair:
                                self._enqueue("delete", memory_id, memory.version, memory.tenant_id)
                                report.repairs_enqueued += 1
                        elif record.revision < memory.version:
                            report.stale_copies.append(memory_id)
                            if do_repair:
                                self._enqueue("put", memory_id, memory.version, memory.tenant_id)
                                report.repairs_enqueued += 1
                        elif record.text != memory.content:
                            report.modified_out_of_band.append(memory_id)
                            if do_repair:
                                self._db.execute("DELETE FROM gw_outbox WHERE op='put' AND"
                                                 " memory_id=? AND version=?",
                                                 (memory_id, memory.version))
                                self._enqueue("put", memory_id, memory.version, memory.tenant_id)
                                report.repairs_enqueued += 1
                        else:
                            report.in_sync += 1
                    if cursor is None:
                        break
            except ProviderError as exc:
                report.complete = False
                report.error = str(exc)
            if report.complete:
                for memory_id, memory in state.memories.items():
                    if (memory.tenant_id != principal.tenant_id or memory_id in seen
                            or memory.lifecycle_state in (LifecycleState.QUARANTINED,
                                                          LifecycleState.DEPRECATED,
                                                          LifecycleState.DELETED)):
                        continue
                    governed = self._db.execute(
                        "SELECT 1 FROM gw_outbox WHERE memory_id=? LIMIT 1", (memory_id,)).fetchone()
                    if governed is None and not self._via_gateway_tenant(principal.tenant_id):
                        continue
                    report.missing.append(memory_id)
                    if do_repair:
                        self._enqueue("put", memory_id, memory.version, memory.tenant_id)
                        report.repairs_enqueued += 1
                self._set_meta(f"last_sync_ms:{namespace}", str(self.now()))
            self._set_meta(f"last_reconcile:{namespace}", json.dumps(report.to_json()))
            self._audit("reconciled", principal.agent_id, {
                "namespace": namespace, "complete": report.complete,
                "unknown": len(report.unknown_records), "stale": len(report.stale_copies),
                "missing": len(report.missing), "withdrawn_present": len(report.withdrawn_present),
                "modified": len(report.modified_out_of_band)})
        if do_repair:
            self.deliver()
        return report

    def _via_gateway_tenant(self, tenant: str) -> bool:
        """Every memory of a tenant the gateway fronts is owed a provider copy."""
        return self._db.execute("SELECT 1 FROM gw_outbox WHERE tenant=? LIMIT 1",
                                (tenant,)).fetchone() is not None

    def coverage(self) -> dict[str, Any]:
        info = self.provider.info()
        now = self.now()
        ops = [{"op": r[0], "agent_id": r[1], "count": r[2]}
               for r in self._db.execute("SELECT op, agent_id, n FROM gw_ops ORDER BY op, agent_id")]
        states = dict(self._db.execute("SELECT state, COUNT(*) FROM gw_outbox GROUP BY state").fetchall())
        syncs = {k.split(":", 1)[1]: int(v) for k, v in self._db.execute(
            "SELECT key, value FROM gw_meta WHERE key LIKE 'last_sync_ms:%'")}
        reconciles = {k.split(":", 1)[1]: json.loads(v) for k, v in self._db.execute(
            "SELECT key, value FROM gw_meta WHERE key LIKE 'last_reconcile:%'")}
        try:
            self.provider.health()
            healthy, health_error = True, ""
        except ProviderError as exc:
            healthy, health_error = False, str(exc)
        stale = {ns: (now - t) > self.stale_after_ms for ns, t in syncs.items()}
        return {
            "contract": CONTRACT_VERSION,
            "mode": self.mode.value,
            "provider": info.to_json(),
            "provider_healthy": healthy,
            "provider_error": health_error,
            "enforce_blockers": info.missing(ENFORCE_REQUIRES) + (
                [] if info.qualified else ["unqualified provider version"]),
            "observed_operations": ops,
            "instrumented_agents": sorted({o["agent_id"] for o in ops}),
            "outbox": states,
            "last_successful_sync_ms": syncs,
            "never_synced": not syncs,
            "stale": stale,
            "unknown_external_records": {ns: len(r.get("unknown_records", []))
                                         for ns, r in reconciles.items()},
            "unobserved_paths": [
                "clients that call the provider directly, bypassing the gateway",
                "copies, caches or replicas the provider or its clients make on their own",
                "tool calls an agent makes without routing them through guard_action",
            ],
            "statement": ("Coverage is limited to operations routed through this gateway. "
                          "Out-of-band changes are found only by reconcile, and only in "
                          "namespaces it has listed."),
        }
