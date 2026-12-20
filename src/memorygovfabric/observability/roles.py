"""Dashboard roles, enforced by the server.

The dashboard's view selector only arranges tabs; it unlocks nothing. A named
operator can instead be given a role in the operators file, as a third
colon-separated field after the name and the token. The server then answers that operator's API requests
only on the routes the role's tabs use, and refuses the rest with 403, so a
role is a restriction the server holds, not a preference the browser keeps.

An operator with no role, the shared token, and ``--no-auth`` on loopback keep
full access, as before. ``developer`` is full access by name.

The route sets are the union of what each role's dashboard tabs call
(``ROLE_TABS``; `tests/test_dashboard_roles.py` derives them from the page
itself and fails if a tab would call a route its role is refused) plus the
routes every view needs (``COMMON``): health, status, enums, capability and
limitation lists, the memory and event detail drawers, and search from the
command palette. Those drawers show one memory or event to an operator who can
already see it in a list; they are not a way around a role.
"""

from __future__ import annotations

__stability__ = "beta"

ROLES = ("individual", "lead", "reviewer", "security", "developer")

ROLE_TABS: dict[str, tuple[str, ...]] = {
    "individual": ("value", "start", "notifications", "memories", "graph", "agents", "studio",
                   "replay", "context", "compare", "quality", "proof", "howto"),
    "lead": ("value", "notifications", "attention", "review", "memories", "graph", "agents",
             "replay", "actions", "incidents", "context", "episodes", "quality", "compare",
             "proof", "howto"),
    "reviewer": ("value", "notifications", "attention", "review", "memories", "search", "replay",
                 "actions", "lifecycle", "changes", "memory-prs", "quality", "proof", "howto"),
    "security": ("value", "notifications", "attention", "actions", "replay", "lifecycle",
                 "posture", "gateway", "policies", "scan", "blast", "incidents", "capabilities",
                 "compare", "quality", "proof", "howto"),
}
"""Tabs each role sees. Must match ``ROLE_TABS`` in dashboard.html (tested)."""

TAB_ROUTES: dict[str, frozenset[str]] = {
    "value": frozenset({"actions", "agents", "attention", "capabilities", "overview", "receipts",
                        "review", "status"}),
    "start": frozenset({"actions", "agents", "attention", "capabilities", "overview", "review",
                        "status"}),
    "notifications": frozenset({"attention", "capabilities", "review", "status"}),
    "attention": frozenset({"attention"}),
    "review": frozenset({"review"}),
    "memories": frozenset({"memories"}),
    "episodes": frozenset({"episodes"}),
    "search": frozenset({"search"}),
    "lifecycle": frozenset({"lifecycle"}),
    "posture": frozenset({"posture"}),
    "gateway": frozenset({"gateway"}),
    "policies": frozenset({"policies"}),
    "memory-prs": frozenset({"memory-prs"}),
    "scan": frozenset({"scan"}),
    "blast": frozenset({"blast", "memories"}),
    "incidents": frozenset({"incidents"}),
    "changes": frozenset({"branches"}),
    "context": frozenset({"receipts"}),
    "replay": frozenset({"story"}),
    "actions": frozenset({"action-reconciliation", "actions", "incidents"}),
    "capabilities": frozenset({"capabilities", "limitations"}),
    "proof": frozenset({"capabilities", "limitations"}),
    "graph": frozenset({"map", "agent-map"}),
    "agents": frozenset({"agents"}),
    "studio": frozenset({"user-catalog"}),
    "compare": frozenset({"actions", "receipts"}),
    "quality": frozenset({"actions", "attention", "capabilities", "overview", "receipts", "review",
                          "status"}),
    "howto": frozenset(),
    "audit": frozenset({"audit"}),
}
"""API route heads (``/api/<head>/...``) each tab calls. Tested against the page."""

COMMON = frozenset({"health", "status", "overview", "enums", "capabilities", "limitations",
                    "slo", "memories", "events", "search", "whoami"})


def allowed_routes(role: str) -> frozenset[str] | None:
    """Route heads a role may call; None means every route (no restriction)."""
    if role == "developer":
        return None
    if role not in ROLE_TABS:
        raise ValueError(f"unknown role {role!r}; one of {', '.join(ROLES)}")
    out = set(COMMON)
    for tab in ROLE_TABS[role]:
        out |= TAB_ROUTES[tab]
    return frozenset(out)


def permits(role: str | None, path: str) -> bool:
    """Whether an operator with `role` may GET `path` (an ``/api/...`` or ``/metrics`` path)."""
    if role is None:
        return True
    routes = allowed_routes(role)
    if routes is None:
        return True
    if path == "/metrics":
        return role == "security"
    parts = [p for p in path.split("/") if p]
    if len(parts) < 2 or parts[0] != "api":
        return True  # static assets and the page itself carry no store data
    return parts[1] in routes
