"""`memorygovfabric pr`: memory pull requests over branches (WRITES except list/show)."""

from __future__ import annotations

__stability__ = "experimental"

import json
import os
from typing import Any

from .identity import DEFAULT_TENANT

ENV_REGISTRY = "MEMORY_FABRIC_PR_REGISTRY"
ENV_WEBHOOK_SECRET = "MEMORY_FABRIC_PR_WEBHOOK_SECRET"


def add_parsers(add: Any) -> None:
    p = add("pr", cmd_pr,
            "Memory pull requests: open, show, review, resolve, merge, close, revert, list "
            "(WRITES except list/show)")
    p.add_argument("action", choices=["open", "show", "review", "resolve", "merge", "close",
                                      "revert", "list"], help="what to do")
    p.add_argument("target", nargs="?", help="branch name for open; proposal id otherwise")
    p.add_argument("--registry",
                   help=f"proposal registry file (default ${ENV_REGISTRY} or <db>.prs)")
    p.add_argument("--tenant", default=DEFAULT_TENANT,
                   help=f"tenant (default {DEFAULT_TENANT})")
    p.add_argument("--actor", help="who is acting; recorded with every step")
    p.add_argument("--title", help="open: one-line title")
    p.add_argument("--evidence", nargs="*", default=[], help="open: memory ids cited as evidence")
    p.add_argument("--approvals", type=int, default=1, help="open: approvals required")
    p.add_argument("--ttl-hours", type=float, default=168.0, help="open: expiry in hours")
    p.add_argument("--verdict", choices=["approve", "reject", "comment", "request_changes"],
                   help="review: the verdict")
    p.add_argument("--comment", default="", help="review/close/revert: text recorded with it")
    p.add_argument("--resolve", nargs="*", default=[],
                   help="resolve: INDEX=take_branch|keep_main for each content conflict")
    p.add_argument("--key", help="merge: idempotency key")
    p.add_argument("--state", help="list: only proposals in this state")
    p.add_argument("--webhook", metavar="URL",
                   help="POST each step to this URL, signed with HMAC-SHA256 under "
                        f"${ENV_WEBHOOK_SECRET} (https, or http to this machine only)")


def _emit(obj: Any) -> None:
    print(json.dumps(obj, indent=2, sort_keys=True, default=str))


def _registry(fabric: Any, args: Any) -> str:
    if args.registry:
        return str(args.registry)
    if os.environ.get(ENV_REGISTRY):
        return os.environ[ENV_REGISTRY]
    db = getattr(args, "db", None) or "memory-fabric.db"
    return f"{db}.prs"


def cmd_pr(fabric: Any, args: Any) -> int:
    from .memory_prs import WebhookNotifier

    t = args.tenant
    notifier = None
    if getattr(args, "webhook", None):
        key_bytes = os.environ.get(ENV_WEBHOOK_SECRET, "").encode()
        try:
            notifier = WebhookNotifier(args.webhook, key_bytes)
        except ValueError as exc:
            _emit({"refused": {"code": "invalid",
                               "message": f"{exc} (the secret is read from ${ENV_WEBHOOK_SECRET})"}})
            return 2
    try:
        return _run(fabric, args, t, notifier)
    finally:
        if notifier is not None:
            notifier.close()
            if notifier.failed or notifier.dropped:
                import sys

                print(f"pr: {notifier.failed + notifier.dropped} webhook notification(s) "
                      "were not delivered; the registry still records the step",
                      file=sys.stderr)


def _run(fabric: Any, args: Any, t: str, notifier: Any) -> int:
    from .memory_prs import ProposalLedger, ProposalRefused

    with ProposalLedger(fabric, _registry(fabric, args), notify=notifier) as ledger:
        try:
            if args.action == "list":
                _emit([p.to_json() for p in ledger.proposals(t, args.state)])
                return 0
            if not args.target:
                raise ProposalRefused("invalid", "a branch or proposal id is required")
            if args.action == "show":
                _emit(ledger.view(args.target, args.actor or "", t))
                return 0
            if not args.actor:
                raise ProposalRefused("invalid", "--actor is required: every step is attributed")
            if args.action == "open":
                ttl = None if args.ttl_hours <= 0 else int(args.ttl_hours * 3600 * 1000)
                p = ledger.open(args.target, args.actor, args.title or "", tenant_id=t,
                                evidence=args.evidence, required_approvals=args.approvals,
                                ttl_ms=ttl)
                _emit(p.to_json())
            elif args.action == "review":
                if not args.verdict:
                    raise ProposalRefused("invalid", "--verdict is required")
                _emit(ledger.review(args.target, args.actor, args.verdict, args.comment,
                                    tenant_id=t).to_json())
            elif args.action == "resolve":
                pairs = {}
                for item in args.resolve:
                    index, _, choice = item.partition("=")
                    if not index.isdigit():
                        raise ProposalRefused("invalid", f"bad resolution {item!r}")
                    pairs[int(index)] = choice
                _emit(ledger.resolve(args.target, args.actor, pairs, tenant_id=t).to_json())
            elif args.action == "merge":
                if not args.key:
                    raise ProposalRefused("invalid", "--key is required so a retry is safe")
                _emit(ledger.merge(args.target, args.actor, args.key, tenant_id=t))
            elif args.action == "close":
                _emit(ledger.close_proposal(args.target, args.actor, args.comment,
                                            tenant_id=t).to_json())
            else:
                _emit(ledger.revert(args.target, args.actor, args.comment, tenant_id=t))
        except ProposalRefused as exc:
            _emit({"refused": {"code": exc.code, "message": exc.message}})
            return 2
    return 0
