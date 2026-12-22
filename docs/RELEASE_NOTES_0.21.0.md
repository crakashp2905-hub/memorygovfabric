# MemoryGovFabric 0.21.0 — release notes

**Not yet tagged** and **not on PyPI**. It is **alpha**: the gates in
[MEMORY_FABRIC_RELEASE_CHECKLIST.md](MEMORY_FABRIC_RELEASE_CHECKLIST.md)
(independent review, a real pilot and clearance of the name) are still open.
The only tag is `v0.11.0`.

## Upgrading from 0.20.0

1. **Take a backup first**: `memorygovfabric --db <store> backup <file>
   --with-keys`.
2. **No data change.** The store schema stays at `0.20.0`. A store written by
   0.20.0 opens unchanged, and a 0.20.0 reader can read what 0.21.0 writes.
3. **The name changed.** The Python package is `memorygovfabric` (it was
   `memory_fabric`, then `memgovfabric` in unreleased source), the research package
   is `memorygovfabric_labs`, and the Helm chart is `deploy/helm/memorygovfabric`.
   The console script is `memorygovfabric`; `memgovfabric` and `memory-fabric`
   remain as deprecated aliases for the same command.
4. **Kept on purpose, so existing deployments and records still work:** the
   `MemoryFabric` class name, the `MEMORY_FABRIC_*` environment variables, the
   default store file `memory-fabric.db`, data and wire schema identifiers, and
   every recorded result and registration.
5. Run `memorygovfabric --db <store> doctor` before production use.

## What changed since 0.20.0

- **Rename and product README.** The repository, packages, CLI and documents use
  one name, and the README now leads with what the product does for a team
  ([README.md](../README.md)).
- **Federation reconcile is authenticated.** `/federation/reconcile` used to trust
  a claimed store id and could disclose retraction metadata to an unknown caller.
  It now requires a signature from the asking store, and an unknown, unsigned or
  wrong-key caller gets the same refusal. See [PROTOCOL.md](PROTOCOL.md) and
  `tests/test_federation_reconcile_auth.py`.
- **MCP identity cannot be overridden by arguments.** A grid test over eight
  identity-shaped arguments (`agent_id`, `tenant_id`, `actor`, `scope`, `token`,
  `authorization`, `as_agent`, `principal`) shows none of them changes who a call
  acts as (`tests/test_mcp_identity_grid.py`).
- **Retrieval benchmark on BRIGHT-Pro runs in CI** (descriptive, no model, no
  registered threshold). Fabric's default lexical retrieval trails BM25 on every
  domain on that benchmark; it is a measured gap, not a claim of parity
  ([LIMITATIONS.md](LIMITATIONS.md)).
- **Contributor history was rewritten** so that the repository's contributors are its
  author only. Commit hashes changed, and the old-to-new map is in
  `docs/product/completion/COMMIT_MAP.json`.

## Not in this release

Nothing here is a new schema, a new public API, or a publication to PyPI. The
open items, and why each is open, are in
[docs/product/completion/CHECKLIST.md](product/completion/CHECKLIST.md).
