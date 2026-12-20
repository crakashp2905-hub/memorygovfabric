"""Memory pull requests: a reviewed proposal to merge a branch into main.

A **proposal** is a review layer over `branching`. The branch already gives
isolated candidates, immutable commits, a compare-and-swap head, a
three-way classification of every change and a digest-bound, idempotent
merge. A proposal adds what a review needs:

- **identity**: an id, the branch, its head commit and base revision when the
  proposal was opened, the tenant, the memory ids in scope, a title and the
  evidence the proposer cites;
- **a structured review view**: the diff, the merge preview with each
  change's class and decision, the contradicting main memories, the recorded
  decisions whose evidence the change touches, the authority of each proposed
  memory, and what blocks the merge;
- **scoped reviewers and separation of duties**: only the branch's named
  reviewers approve, and nobody who authored a commit on the branch can
  approve it. There is no self-certification;
- **explicit conflict resolution**: a change main has revised since the base
  (`content_conflict`) is never applied silently. A reviewer resolves it as
  `take_branch` or `keep_main`, and the resolution is part of what an
  approval signs;
- **approvals bound to a preview digest**: an approval records the digest of
  the preview it saw. If the branch, main or the resolutions change, the
  digest changes and the approval is stale; merge refuses it;
- **expiry, rejection, comments and history**: every step is an appended
  record. Nothing is deleted. A revert is a compensating merge.

Unapproved work never reaches retrieval. Branch changes are candidates, which
are not exposable, so a proposal cannot influence active memory or a protected
action until it is merged, and the merge goes through the store's normal
write path (`validate`, `revise`, `quarantine`).

Records live in a small append-only SQLite registry next to the store. It
holds ids, digests and review text only, never memory content.
"""

from __future__ import annotations

__stability__ = "experimental"

import hashlib
import json
import sqlite3
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any, Callable, Iterable

from .branching import (APPLIED, BranchError, Branches, Change, DefaultMergePolicy, MergePolicy,
                        StalePreview)
from .identity import DEFAULT_TENANT
from .ids import new_ulid

if TYPE_CHECKING:  # pragma: no cover
    from .fabric import MemoryFabric

SCHEMA = "memory-fabric.memory-pr/1"
OPEN, MERGED, REJECTED, CLOSED, EXPIRED, REVERTED = (
    "open", "merged", "rejected", "closed", "expired", "reverted")
VERDICTS = ("approve", "reject", "comment", "request_changes")
RESOLUTIONS = ("take_branch", "keep_main")

# Refusal codes, stable and machine-readable.
NOT_REVIEWER = "not_a_reviewer"
SELF_APPROVAL = "self_approval"
STALE_APPROVAL = "stale_approval"
NOT_ENOUGH_APPROVALS = "not_enough_approvals"
UNRESOLVED_CONFLICT = "unresolved_conflict"
GOVERNANCE_BLOCK = "governance_block"
CANNOT_DETERMINE = "cannot_determine"
NOT_OPEN = "not_open"
PROPOSAL_EXPIRED = "expired"
CHANGES_REQUESTED = "changes_requested"
NOT_PERMITTED = "not_permitted"
UNKNOWN_PROPOSAL = "unknown_proposal"
INVALID = "invalid"


class ProposalRefused(Exception):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(f"{code}: {message}")
        self.code = code
        self.message = message


def _digest(obj: Any) -> str:
    return hashlib.sha256(json.dumps(obj, sort_keys=True, separators=(",", ":"),
                                     default=str).encode("utf-8")).hexdigest()


class ResolvedPolicy:
    """The default merge policy, with reviewers' explicit resolutions of content conflicts."""

    def __init__(self, resolutions: dict[int, str], base: MergePolicy | None = None) -> None:
        self.base = base or DefaultMergePolicy()
        self.resolutions = dict(sorted(resolutions.items()))
        self.version = f"{self.base.version}+resolved:{_digest(self.resolutions)[:16]}"

    def decide(self, change: Change) -> tuple[str, str]:
        choice = self.resolutions.get(change.index)
        if change.klass == "content_conflict" and choice == "take_branch":
            return "allow", "resolved by review: the branch version is taken"
        if change.klass == "content_conflict" and choice == "keep_main":
            return "reject", "resolved by review: main is kept"
        return self.base.decide(change)


@dataclass
class Proposal:
    proposal_id: str
    tenant_id: str
    branch: str
    proposer: str
    title: str
    opened_head: str | None
    base_seq: int
    scope: tuple[str, ...]
    evidence: tuple[str, ...]
    required_approvals: int
    expires_at_ms: int | None
    state: str = OPEN
    resolutions: dict[int, str] = field(default_factory=dict)
    reviews: list[dict[str, Any]] = field(default_factory=list)
    merge: dict[str, Any] | None = None
    history: list[dict[str, Any]] = field(default_factory=list)

    def to_json(self) -> dict[str, Any]:
        return {"schema": SCHEMA, "proposal_id": self.proposal_id, "tenant_id": self.tenant_id,
                "branch": self.branch, "proposer": self.proposer, "title": self.title,
                "opened_head": self.opened_head, "base_seq": self.base_seq,
                "scope": list(self.scope), "evidence": list(self.evidence),
                "required_approvals": self.required_approvals,
                "expires_at_ms": self.expires_at_ms, "state": self.state,
                "resolutions": {str(k): v for k, v in self.resolutions.items()},
                "reviews": list(self.reviews), "merge": self.merge,
                "history": list(self.history)}


class ProposalLedger:
    """Proposals over one fabric's branches. Records append; state is folded on read."""

    def __init__(self, fabric: "MemoryFabric", path: str | Path, *,
                 notify: Callable[[dict[str, Any]], None] | None = None,
                 clock: Callable[[], int] | None = None,
                 read_only: bool = False) -> None:
        self.fabric = fabric
        self.path = str(path)
        self.notify = notify
        self.read_only = read_only
        self._clock = clock or (lambda: int(time.time() * 1000))
        # One connection shared by request threads, serialised by a lock.
        self._lock = threading.RLock()
        if read_only:
            # A viewer (the dashboard) opens the registry so that it cannot
            # write, and a missing file is an error rather than a new registry.
            uri = Path(self.path).resolve().as_uri() + "?mode=ro"
            self._db = sqlite3.connect(uri, uri=True, timeout=5.0, isolation_level=None,
                                       check_same_thread=False)
            self._db.execute("SELECT 1 FROM pr_records LIMIT 1").fetchall()
            return
        self._db = sqlite3.connect(self.path, timeout=5.0, isolation_level=None,
                                   check_same_thread=False)
        self._db.execute("CREATE TABLE IF NOT EXISTS pr_records ("
                         " seq INTEGER PRIMARY KEY AUTOINCREMENT,"
                         " proposal_id TEXT NOT NULL, kind TEXT NOT NULL, actor TEXT NOT NULL,"
                         " at_ms INTEGER NOT NULL, body TEXT NOT NULL, prev TEXT NOT NULL,"
                         " digest TEXT NOT NULL)")

    def close(self) -> None:
        self._db.close()

    def __enter__(self) -> "ProposalLedger":
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    # --- records ---------------------------------------------------------

    def _append(self, proposal_id: str, kind: str, actor: str, body: dict[str, Any]) -> dict[str, Any]:
        if self.read_only:
            raise ProposalRefused(NOT_PERMITTED, "this registry was opened read-only")
        at = self._clock()
        with self._lock:
            self._append_locked(proposal_id, kind, actor, at, body)
        record = {"proposal_id": proposal_id, "kind": kind, "actor": actor, "at_ms": at,
                  **body}
        if self.notify is not None:
            try:
                self.notify({"schema": SCHEMA, "event": kind, **record})
            except Exception:  # noqa: BLE001 - a failed notification never blocks the review
                pass
        return record

    def _append_locked(self, proposal_id: str, kind: str, actor: str, at: int,
                       body: dict[str, Any]) -> None:
        self._db.execute("BEGIN IMMEDIATE")
        try:
            row = self._db.execute("SELECT digest FROM pr_records ORDER BY seq DESC LIMIT 1"
                                   ).fetchone()
            prev = row[0] if row else "genesis"
            text = json.dumps(body, sort_keys=True, separators=(",", ":"), default=str)
            digest = _digest([prev, proposal_id, kind, actor, at, text])
            self._db.execute("INSERT INTO pr_records (proposal_id, kind, actor, at_ms, body, prev,"
                             " digest) VALUES (?, ?, ?, ?, ?, ?, ?)",
                             (proposal_id, kind, actor, at, text, prev, digest))
            self._db.execute("COMMIT")
        except BaseException:
            self._db.execute("ROLLBACK")
            raise

    def verify_chain(self) -> bool:
        prev = "genesis"
        for proposal_id, kind, actor, at, text, stored_prev, digest in self._db.execute(
                "SELECT proposal_id, kind, actor, at_ms, body, prev, digest FROM pr_records "
                "ORDER BY seq"):
            if stored_prev != prev or _digest([prev, proposal_id, kind, actor, at, text]) != digest:
                return False
            prev = digest
        return True

    def _rows(self, proposal_id: str | None = None) -> Iterable[tuple[str, str, str, int, str]]:
        with self._lock:
            return self._rows_locked(proposal_id)

    def _rows_locked(self, proposal_id: str | None) -> list[tuple[str, str, str, int, str]]:
        if proposal_id is None:
            return self._db.execute("SELECT proposal_id, kind, actor, at_ms, body FROM pr_records "
                                    "ORDER BY seq").fetchall()
        return self._db.execute("SELECT proposal_id, kind, actor, at_ms, body FROM pr_records "
                                "WHERE proposal_id = ? ORDER BY seq", (proposal_id,)).fetchall()

    def _fold(self, proposal_id: str | None = None) -> dict[str, Proposal]:
        out: dict[str, Proposal] = {}
        for pid, kind, actor, at, text in self._rows(proposal_id):
            body = json.loads(text)
            entry = {"kind": kind, "actor": actor, "at_ms": at, **body}
            if kind == "opened":
                out[pid] = Proposal(pid, body["tenant_id"], body["branch"], actor, body["title"],
                                    body.get("head"), int(body["base_seq"]),
                                    tuple(body.get("scope") or ()),
                                    tuple(body.get("evidence") or ()),
                                    int(body["required_approvals"]), body.get("expires_at_ms"))
            elif pid not in out:
                continue
            p = out[pid]
            p.history.append(entry)
            if kind == "reviewed":
                p.reviews.append(entry)
            elif kind == "resolved":
                p.resolutions = {int(k): v for k, v in body["resolutions"].items()}
            elif kind == "merged":
                p.state, p.merge = MERGED, body
            elif kind == "rejected":
                p.state = REJECTED
            elif kind == "closed":
                p.state = CLOSED
            elif kind == "reverted":
                p.state = REVERTED
        now = self._clock()
        for p in out.values():
            if p.state == OPEN and p.expires_at_ms is not None and now >= p.expires_at_ms:
                p.state = EXPIRED
        return out

    def get(self, proposal_id: str, tenant_id: str = DEFAULT_TENANT) -> Proposal:
        p = self._fold(proposal_id).get(proposal_id)
        if p is None or p.tenant_id != tenant_id:
            raise ProposalRefused(UNKNOWN_PROPOSAL, proposal_id)
        return p

    def proposals(self, tenant_id: str = DEFAULT_TENANT, state: str | None = None
                  ) -> list[Proposal]:
        return [p for p in self._fold().values()
                if p.tenant_id == tenant_id and (state is None or p.state == state)]

    # --- lifecycle -------------------------------------------------------

    def _branches(self, p: Proposal | None = None) -> Branches:
        return Branches(self.fabric, ResolvedPolicy(p.resolutions) if p else None)

    def open(self, branch: str, proposer: str, title: str, *,
             tenant_id: str = DEFAULT_TENANT, evidence: Iterable[str] = (),
             required_approvals: int = 1, ttl_ms: int | None = 7 * 24 * 3600 * 1000) -> Proposal:
        """Propose merging `branch`. The proposer must be able to write to it."""
        if not title.strip():
            raise ProposalRefused(INVALID, "a proposal needs a title")
        if required_approvals < 1:
            raise ProposalRefused(INVALID, "at least one approval is required")
        try:
            b = Branches(self.fabric).get(branch, tenant_id)
        except KeyError:
            raise ProposalRefused(UNKNOWN_PROPOSAL, f"no branch {branch}") from None
        if not b.may_write(proposer):
            raise ProposalRefused(NOT_PERMITTED, f"{proposer} cannot propose {branch}")
        if not b.commits:
            raise ProposalRefused(INVALID, f"{branch} has no commits")
        if len([r for r in b.reviewers if r not in self._authors(b)]) < required_approvals:
            raise ProposalRefused(NOT_PERMITTED,
                                  "the branch has fewer independent reviewers than approvals "
                                  "required")
        cited = [m for m in evidence]
        for m in cited:
            mem = self.fabric.state.memories.get(m)
            if mem is None or mem.tenant_id != tenant_id:
                raise ProposalRefused(INVALID, f"evidence {m} is not in this tenant")
        scope = sorted({x for c in b.changes for x in (c.get("memory_id"), c.get("candidate_id"))
                        if x})
        pid = "pr_" + new_ulid()
        self._append(pid, "opened", proposer, {
            "tenant_id": tenant_id, "branch": branch, "title": title, "head": b.head,
            "base_seq": b.base_seq, "scope": scope, "evidence": cited,
            "required_approvals": required_approvals,
            "expires_at_ms": None if ttl_ms is None else self._clock() + int(ttl_ms)})
        return self.get(pid, tenant_id)

    @staticmethod
    def _authors(branch: Any) -> set[str]:
        return {c.get("author") for c in branch.commits} | {branch.owner}

    def _require_open(self, p: Proposal) -> None:
        if p.state == EXPIRED:
            raise ProposalRefused(PROPOSAL_EXPIRED, f"{p.proposal_id} expired")
        if p.state != OPEN:
            raise ProposalRefused(NOT_OPEN, f"{p.proposal_id} is {p.state}")

    def view(self, proposal_id: str, viewer: str, tenant_id: str = DEFAULT_TENANT) -> dict[str, Any]:
        """Everything a reviewer needs, ids and digests only."""
        from . import authority
        from .conflicts import find_conflicts
        from .model import EXPOSABLE_STATES

        p = self.get(proposal_id, tenant_id)
        branches = self._branches(p)
        b = branches.get(p.branch, tenant_id)
        if not b.may_read(viewer):
            raise ProposalRefused(NOT_PERMITTED, f"{viewer} may not read {p.branch}")
        preview = None
        if not b.closed:
            preview = branches.preview_merge(p.branch, b.owner, tenant_id)
        state = self.fabric.state.memories
        main = [m for m in state.values() if m.tenant_id == tenant_id
                and m.lifecycle_state in EXPOSABLE_STATES]
        contradicting: dict[str, list[str]] = {}
        authorities: dict[str, dict[str, Any]] = {}
        for c in b.changes:
            cid = c.get("candidate_id")
            cand = state.get(cid) if cid else None
            if cid is None or cand is None:
                continue
            for group in find_conflicts([cand, *[m for m in main if m.id != cand.id]]):
                if cand in group:
                    contradicting[cid] = sorted(m.id for m in group if m.id != cid)
            a = authority.of(self.fabric, cid)
            authorities[cid] = {"trust": a.trust, "kind": a.kind, "reasons": list(a.reasons)}
        touched = {c["memory_id"] for c in b.changes if c.get("memory_id")}
        return {
            "proposal": p.to_json(),
            "branch": b.to_json(),
            "diff": branches.diff(p.branch, tenant_id),
            "preview": preview.to_json() if preview else None,
            "contradicting_main_memories": contradicting,
            "affected_decisions": affected_decisions(self.fabric, tenant_id, touched),
            "authority": authorities,
            "blocking": self._blocking(p, preview),
            "head_moved_since_open": b.head != p.opened_head,
        }

    def resolve(self, proposal_id: str, reviewer: str, resolutions: dict[int, str], *,
                tenant_id: str = DEFAULT_TENANT) -> Proposal:
        """Resolve content conflicts. Changes the preview digest, so earlier approvals go stale."""
        p = self.get(proposal_id, tenant_id)
        self._require_open(p)
        self._check_reviewer(p, reviewer)
        for k, v in resolutions.items():
            if v not in RESOLUTIONS:
                raise ProposalRefused(INVALID, f"resolution {v!r} is not one of {RESOLUTIONS}")
        merged = {**p.resolutions, **{int(k): v for k, v in resolutions.items()}}
        self._append(proposal_id, "resolved", reviewer,
                     {"resolutions": {str(k): v for k, v in sorted(merged.items())}})
        return self.get(proposal_id, tenant_id)

    def _check_reviewer(self, p: Proposal, reviewer: str) -> Any:
        b = Branches(self.fabric).get(p.branch, p.tenant_id)
        if reviewer not in b.reviewers:
            raise ProposalRefused(NOT_REVIEWER, f"{reviewer} is not a reviewer of {p.branch}")
        if reviewer == p.proposer or reviewer in self._authors(b):
            raise ProposalRefused(SELF_APPROVAL,
                                  f"{reviewer} proposed or wrote this change and cannot review it")
        return b

    def review(self, proposal_id: str, reviewer: str, verdict: str, comment: str = "", *,
               tenant_id: str = DEFAULT_TENANT) -> Proposal:
        """Approve, reject, comment or request changes. An approval signs the current preview."""
        if verdict not in VERDICTS:
            raise ProposalRefused(INVALID, f"verdict must be one of {VERDICTS}")
        p = self.get(proposal_id, tenant_id)
        self._require_open(p)
        if verdict == "comment":
            b = Branches(self.fabric).get(p.branch, tenant_id)
            if not b.may_read(reviewer):
                raise ProposalRefused(NOT_PERMITTED, f"{reviewer} may not read {p.branch}")
            self._append(proposal_id, "reviewed", reviewer,
                         {"verdict": verdict, "comment": comment})
            return self.get(proposal_id, tenant_id)
        b = self._check_reviewer(p, reviewer)
        preview = self._branches(p).preview_merge(p.branch, b.owner, tenant_id)
        self._append(proposal_id, "reviewed", reviewer,
                     {"verdict": verdict, "comment": comment, "preview_digest": preview.digest,
                      "branch_head": preview.branch_head})
        if verdict == "reject":
            self._append(proposal_id, "rejected", reviewer, {"reason": comment})
        return self.get(proposal_id, tenant_id)

    def _blocking(self, p: Proposal, preview: Any) -> list[dict[str, Any]]:
        if preview is None:
            return [{"code": NOT_OPEN, "detail": "the branch is closed"}]
        out = []
        for c in preview.changes:
            if c.klass == "governance_conflict":
                out.append({"code": GOVERNANCE_BLOCK, "index": c.index, "detail": c.reason})
            elif c.decision == "require_review":
                out.append({"code": UNRESOLVED_CONFLICT, "index": c.index, "detail": c.reason})
            elif c.decision == "cannot_determine":
                out.append({"code": CANNOT_DETERMINE, "index": c.index, "detail": c.reason})
        current = {r["actor"]: r for r in p.reviews if r["verdict"] != "comment"}
        if any(r["verdict"] == "request_changes" and r.get("preview_digest") == preview.digest
               for r in current.values()):
            out.append({"code": CHANGES_REQUESTED, "detail": "a reviewer requested changes"})
        fresh = [r for r in current.values()
                 if r["verdict"] == "approve" and r.get("preview_digest") == preview.digest]
        stale = [r for r in current.values()
                 if r["verdict"] == "approve" and r.get("preview_digest") != preview.digest]
        if len(fresh) < p.required_approvals:
            out.append({"code": STALE_APPROVAL if stale else NOT_ENOUGH_APPROVALS,
                        "detail": f"{len(fresh)} current approval(s) of {p.required_approvals}"
                                  + (f"; {len(stale)} approval(s) predate a change" if stale
                                     else "")})
        return out

    def merge(self, proposal_id: str, actor: str, idempotency_key: str, *,
              tenant_id: str = DEFAULT_TENANT) -> dict[str, Any]:
        """Merge through the branch's own digest-checked, idempotent merge."""
        p = self.get(proposal_id, tenant_id)
        if p.state == MERGED and p.merge and p.merge.get("idempotency_key") == idempotency_key:
            return {**p.merge, "replayed": True}
        self._require_open(p)
        branches = self._branches(p)
        b = branches.get(p.branch, tenant_id)
        if not b.may_merge(actor):
            raise ProposalRefused(NOT_PERMITTED, f"{actor} may not merge {p.branch}")
        with self._lock:
            return self._merge_locked(proposal_id, actor, idempotency_key, tenant_id,
                                      branches, b)

    def _merge_locked(self, proposal_id: str, actor: str, idempotency_key: str,
                      tenant_id: str, branches: Branches, b: Any) -> dict[str, Any]:
        # The registry record is written after the store commits: a record of a merge the
        # store did not make would be false. The opposite gap is recovered on retry.
        with self.fabric._transaction():
            p = self.get(proposal_id, tenant_id)
            self._require_open(p)
            # A merge the store committed but this registry did not record (a crash between
            # the two) is recovered from the store's own record, not applied twice.
            prior = next((m for m in branches._merges(b)
                          if m.get("idempotency_key") == idempotency_key), None)
            if prior is None:
                preview = branches.preview_merge(p.branch, actor, tenant_id)
                receipt = self._apply(p, branches, preview, actor, idempotency_key, tenant_id)
        if prior is not None:
            body = self._merged_body(p, prior, prior["preview_digest"], idempotency_key)
            self._append(proposal_id, "merged", actor, {**body, "recovered": True})
            return {**body, "replayed": True}
        body = self._merged_body(p, receipt, preview.digest, idempotency_key)
        self._append(proposal_id, "merged", actor, body)
        return body

    def _apply(self, p: Proposal, branches: Branches, preview: Any, actor: str,
               idempotency_key: str, tenant_id: str) -> dict[str, Any]:
        blocking = self._blocking(p, preview)
        if blocking:
            raise ProposalRefused(blocking[0]["code"],
                                  "; ".join(f"{x['code']}: {x['detail']}" for x in blocking))
        try:
            return branches.apply_merge(p.branch, actor, preview.digest, idempotency_key,
                                        tenant_id)
        except StalePreview as exc:
            raise ProposalRefused(STALE_APPROVAL, str(exc)) from None
        except BranchError as exc:
            raise ProposalRefused(INVALID, str(exc)) from None

    @staticmethod
    def _merged_body(p: Proposal, receipt: dict[str, Any], digest: str,
                     idempotency_key: str) -> dict[str, Any]:
        applied = [r["applied"] for r in receipt["results"]
                   if r.get("applied") and r["decision"] in APPLIED]
        return {"merge_id": receipt["merge_id"], "preview_digest": digest,
                "idempotency_key": idempotency_key, "applied": applied,
                "approvers": sorted({r["actor"] for r in p.reviews if r["verdict"] == "approve"
                                     and r.get("preview_digest") == digest})}

    def close_proposal(self, proposal_id: str, actor: str, reason: str = "", *,
                       tenant_id: str = DEFAULT_TENANT) -> Proposal:
        p = self.get(proposal_id, tenant_id)
        self._require_open(p)
        if actor != p.proposer:
            raise ProposalRefused(NOT_PERMITTED, "only the proposer withdraws a proposal")
        self._append(proposal_id, "closed", actor, {"reason": reason})
        return self.get(proposal_id, tenant_id)

    def revert(self, proposal_id: str, actor: str, reason: str, *,
               tenant_id: str = DEFAULT_TENANT) -> dict[str, Any]:
        """Compensate a merged proposal with new events. Audit history stays."""
        p = self.get(proposal_id, tenant_id)
        if p.state != MERGED or not p.merge:
            raise ProposalRefused(NOT_OPEN, f"{proposal_id} is {p.state}, not merged")
        b = Branches(self.fabric).get(p.branch, tenant_id)
        if actor not in b.reviewers or actor == p.proposer:
            raise ProposalRefused(NOT_PERMITTED, "a reviewer other than the proposer reverts")
        out = Branches(self.fabric).revert(p.merge["merge_id"], actor, tenant_id)
        self._append(proposal_id, "reverted", actor, {"reason": reason, "result": out})
        return out


def affected_decisions(fabric: "MemoryFabric", tenant_id: str,
                       memory_ids: Iterable[str]) -> list[dict[str, Any]]:
    """Recorded decisions whose exposed evidence includes any of these memories."""
    from . import time_machine as tm

    ids = set(memory_ids)
    if not ids:
        return []
    out = []
    for point in tm.decisions(fabric, tenant_id):
        event = tm._find(fabric, point.ref, tenant_id)
        hit = sorted({e["memory_id"] for e in tm._exposed(event)} & ids)
        if hit:
            out.append({**point.to_json(), "memories": hit})
    return out


__all__ = ["SCHEMA", "Proposal", "ProposalLedger", "ProposalRefused", "ResolvedPolicy",
           "affected_decisions", "VERDICTS", "RESOLUTIONS"]


def _approvals(p: Proposal) -> int:
    latest: dict[str, str] = {}
    for r in p.reviews:
        latest[str(r.get("actor"))] = str(r.get("verdict"))
    return sum(1 for v in latest.values() if v == "approve")


def snapshot(path: str | Path, tenant_id: str = DEFAULT_TENANT) -> dict[str, Any]:
    """The registry for a read-only viewer: proposals, their state and review counts.

    Opens the file read-only and never touches the store, so it carries ids,
    titles and counts, never memory content. Review comments are left out;
    `memorygovfabric pr show` gives the full review view to a named actor.
    """
    # Folding records needs no store; a read-only ledger never reaches it.
    with ProposalLedger(None, path, read_only=True) as ledger:  # type: ignore[arg-type]
        rows = sorted(ledger.proposals(tenant_id), key=lambda p: p.history[0]["at_ms"],
                      reverse=True)
        intact = ledger.verify_chain()
    states: dict[str, int] = {}
    out = []
    for p in rows:
        states[p.state] = states.get(p.state, 0) + 1
        out.append({"proposal_id": p.proposal_id, "branch": p.branch, "proposer": p.proposer,
                    "title": p.title, "state": p.state, "approvals": _approvals(p),
                    "required_approvals": p.required_approvals,
                    "reviews": len(p.reviews),
                    "opened_at_ms": p.history[0]["at_ms"], "last_at_ms": p.history[-1]["at_ms"],
                    "last_event": p.history[-1]["kind"], "expires_at_ms": p.expires_at_ms,
                    "scope": len(p.scope)})
    return {"tenant_id": tenant_id, "chain_intact": intact, "states": states,
            "proposals": out}


WEBHOOK_FIELDS = ("schema", "event", "proposal_id", "actor", "at_ms", "tenant_id", "branch",
                  "verdict", "required_approvals", "expires_at_ms")
SIGNATURE_HEADER = "X-MemoryGovFabric-Signature"
EVENT_HEADER = "X-MemoryGovFabric-Event"


class WebhookNotifier:
    """Posts each proposal event to a URL, signed, off the review path.

    Pass it as `ProposalLedger(notify=...)`. Each event becomes a small JSON
    body of allowlisted fields (`WEBHOOK_FIELDS`): the event, the proposal id,
    the actor, the time, the branch and a verdict. Titles, review comments,
    memory ids in scope and cited evidence are not sent. The body is signed
    with HMAC-SHA256 over its bytes under a shared secret, in
    ``X-MemoryGovFabric-Signature: sha256=<hex>``, so a receiver can reject a
    forged event.

    Delivery runs on a background thread with a bounded queue, so a slow or
    down receiver never blocks a review or a merge. Each event is tried once;
    a failure or a full queue is counted (`failed`, `dropped`), not retried,
    and the ledger stays the record. Plain http is accepted only to a loopback
    host.
    """

    def __init__(self, url: str, signing_key: bytes, *, timeout: float = 5.0,
                 max_queue: int = 1000,
                 opener: Callable[..., Any] | None = None) -> None:
        import queue
        import urllib.request
        from urllib.parse import urlsplit

        from .urls import require_http_url

        require_http_url(url, "webhook URL")
        parts = urlsplit(url)
        if parts.scheme == "http" and parts.hostname not in ("127.0.0.1", "localhost", "::1"):
            raise ValueError("a webhook off this machine must use https")
        if len(signing_key) < 16:
            raise ValueError("the webhook secret must be at least 16 bytes")
        self.url = url
        self._key = bytes(signing_key)
        self._timeout = timeout
        self._open = opener or urllib.request.urlopen
        self._queue: "queue.Queue[dict[str, Any] | None]" = queue.Queue(max_queue)
        self.delivered = 0
        self.failed = 0
        self.dropped = 0
        self._thread = threading.Thread(target=self._run, name="pr-webhook", daemon=True)
        self._thread.start()

    @staticmethod
    def payload(event: dict[str, Any]) -> dict[str, Any]:
        return {k: event[k] for k in WEBHOOK_FIELDS if k in event}

    def sign(self, body: bytes) -> str:
        import hmac

        return "sha256=" + hmac.new(self._key, body, hashlib.sha256).hexdigest()

    def __call__(self, event: dict[str, Any]) -> None:
        import queue

        try:
            self._queue.put_nowait(self.payload(event))
        except queue.Full:
            self.dropped += 1

    def _run(self) -> None:
        import urllib.request

        while True:
            item = self._queue.get()
            try:
                if item is None:
                    return
                body = json.dumps(item, sort_keys=True, separators=(",", ":")).encode()
                request = urllib.request.Request(
                    self.url, data=body, method="POST",
                    headers={"Content-Type": "application/json",
                             SIGNATURE_HEADER: self.sign(body),
                             EVENT_HEADER: str(item.get("event", ""))})
                try:
                    with self._open(request, timeout=self._timeout) as response:  # nosec B310 - scheme checked in __init__
                        ok = 200 <= int(getattr(response, "status", 200)) < 300
                except Exception:  # noqa: BLE001 - a receiver's failure is counted, never raised
                    ok = False
                if ok:
                    self.delivered += 1
                else:
                    self.failed += 1
            finally:
                self._queue.task_done()

    def flush(self, timeout: float = 10.0) -> bool:
        """Wait until queued events have been tried; False if `timeout` passed first."""
        deadline = time.monotonic() + timeout
        while self._queue.unfinished_tasks:
            if time.monotonic() >= deadline:
                return False
            time.sleep(0.01)
        return True

    def close(self, timeout: float = 10.0) -> None:
        self.flush(timeout)
        self._queue.put(None)
        self._thread.join(timeout)
