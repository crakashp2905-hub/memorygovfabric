# Control plane architecture

How the Agent Memory Control Plane fits around the existing store: every path
that reads, writes or acts; the deployment profiles it supports; which record
is authoritative; the boundary contracts; delivery semantics; and where a
remote effect stops being known. Checklist §1 (CP01-04 to CP01-10).

```text
Agents / SDK / MCP / HTTP
           |
 authenticated gateway + deterministic policy + ActionGate
           |
 authoritative governance ledger ---- incident / graph / replay / audit
           |
 durable outbox + reconciler + provider capability adapters
           |
 native store | SQL | vector store | Mem0 | Zep | Letta

Read-only scanner --> findings --> review --> authorized incident workflow
Sandbox chaos runner --> resilience report (no production access)
```

## 0. What is active

| path | what | shipped | tested in CI |
|---|---|---|---|
| `src/memorygovfabric/` | the product: store, governance, scanner, blast radius, incidents, gateway, dashboard, CLI | yes, the `memorygovfabric` wheel | yes |
| `labs/` | `memorygovfabric_labs`: research modules the product does not import | separately, as `memorygovfabric-labs` | yes |
| `memeval/` | the evaluation harness | no | yes |
| `benchmarks/`, `experiments/`, `research/` | measurements and their results | no | the benchmarks' own tests |
| `archive/` | superseded documents and the Neural Memory Observatory (`memory-fabric-neural`) | no | no: nothing there is built or tested |

Active documentation (`docs/*.md` other than release notes) does not point
into `archive/`'s packages; release notes keep their history.

## 1. Every read, write and action path

`tests/test_control_plane_paths.py` checks that each entry point below exists
and that the enforcement named for it is the one the code applies. A path that
is not in this table is not supported.

| surface | entry point | reads | writes | actions | authenticated by | enforced by |
|---|---|---|---|---|---|---|
| SDK | `MemoryFabric` (`fabric.py`); `fabric.as_principal(...)` | `retrieve`, `use`, `history_query` | `remember`, `derive`, `revise`, `quarantine`, `erase`, `share` | `ActionGate.authorize` (`actions.py`) | the caller's process; a `PrincipalRegistry` credential when bound | ingest screen, lifecycle, tenant checks on every read, the gate |
| MCP (stdio) | `memorygovfabric mcp` (`mcp/stdio.py`, `mcp/tools.py`) | `memory_recall`, `memory_explain` | `memory_remember`, `memory_challenge`, `memory_retract` | none: MCP tools cannot execute protected actions | the stdio parent process | the same SDK calls |
| Agent HTTP API | `memorygovfabric agent-api` (`agent_api.py`) | `recall`, `fetch`, `verify` | `remember` | none | signed, expiring per-agent bearer credential; revocation checked under the store lock | rate limit, body budget, then the SDK |
| Gateway HTTP / MCP / CLI | `memorygovfabric gateway ...` (`gateway/serving.py`, `gateway/cli.py`) | `search`, `coverage`, `metrics`, `outbox` | `write`, `update`, `correct`, `share`, `reconcile`, `retry`, `mode` | Python API only: `MemoryGateway.guard_action`, `authorize_action`. The HTTP, MCP and CLI surfaces expose none | gateway credential with permissions (`correct`, `administer` for operators) | gateway modes, then the SDK and `ActionGate` |
| Dashboard | `memorygovfabric serve` (`observability/server.py`) | every `/api/*` view | none: `POST`/`PUT`/`PATCH`/`DELETE` answer 405 | none | shared token or per-operator tokens (`--operators-file`) | read-only by construction; access log |
| CLI | `memorygovfabric ...` (`cli.py`, `incidents_cli.py`) | `list`, `show`, `search`, `audit`, `lineage`, `scan`, `blast-radius` | `remember`, `correct`, `quarantine`, `erase`, `import`, `incidents ...` | none directly | local file access; operator actions name an `--actor` | the SDK; incidents check digests and approvals |
| Federation | `memorygovfabric federate` (`transport.py`, `federation.py`, `dispatcher.py`) | `/federation/health` | inbound `/federation/offer`, `/notice`, `/retraction`, `/reconcile` | none | peer registry with per-peer keys | firewall policy on export; imports enter as candidates |
| Imports | `import`, `import-docs`, `import-events`, `adapters/transcripts.py` | none | new memories with their own origin | none | local operator | ingest screen; per-transcript origin (F24) |
| Background workers | `Dispatcher.run_once` (outbox to peers), gateway delivery (`gateway/gateway.py`), `manager.run_once` (maintenance) | the outbox | provider copies, peer offers, lifecycle maintenance | none | the process that owns the store | idempotent delivery; supersession; dead-letter |
| Provider adapters | `gateway/providers.py`, `qdrant.py`, `mem0_provider.py`, `graphiti_provider.py`, `letta_provider.py` | provider search and list | provider upsert and delete | none | provider credentials per tenant (`gateway/tenants.py`) | the gateway; a provider never raises authority |
| Scanner | `memorygovfabric scan` (`scanner/`) | the source store, read-only | report, checkpoint and spill files only | none | read-only open modes; PostgreSQL credential checks | the fingerprint tripwire and credential refusals |

Not observed by any of these: a client that calls a provider directly, a
provider's own replicas and caches, and a tool call an agent makes without
going through `ActionGate` or the gateway's `authorize_action`. `coverage()`
and the blast radius name those as unknown (docs/GATEWAY.md, docs/INCIDENTS.md).

## 2. Deployment profiles

| profile | shape | supported | how |
|---|---|---|---|
| **Local single-user** | one process, SQLite file, SDK or CLI, dashboard on loopback | yes | `pip install memorygovfabric`; `memorygovfabric init`; `serve` refuses a non-loopback bind unless TLS terminates in front (`--behind-tls`) |
| **Supervised team** | one store, several agents over the agent API or gateway, named operators on the dashboard, optional PostgreSQL | yes | `agent-api` with an agents file; `serve --operators-file`; `[postgres]` extra for writers on several hosts |
| **Isolated multi-tenant** | tenants isolated by store, process or host (patterns B to D in docs/DEPLOYMENT.md §6) | yes, by pattern; pattern A (shared store) is for teams in one trust boundary | `tenancy.TenantRouter`, a process per tenant, or `deploy/multihost/` |
| **Federated** | stores on separate hosts exchanging validated memories | yes, between MemoryGovFabric stores, with a firewall policy | `federate` with a peer registry; retractions are owed and tracked |

Unsupported, stated so nobody assumes otherwise:

- Several writers in parallel: writers serialise on SQLite and on PostgreSQL.
- A shared store as the isolation boundary between mutually distrusting tenants.
- The dashboard as a multi-tenant authorisation front end: it has operator tokens, not roles or expiry.
- Atomic effects across a provider and the ledger, or across two providers.
- Federation with a store that is not MemoryGovFabric: providers are linked stores, not peers.
- Vega in any mode but shadow or off; CDM as anything but advisory; anything from the archived NMO package.
- The chaos runner against anything but an isolated sandbox.

## 3. Which record is authoritative

The MemoryGovFabric event log is the governance ledger. A memory's lifecycle,
provenance, authority, tenant and version come from it and nowhere else.

- A provider (Qdrant, Mem0, Graphiti, Letta, SQL, a vector index) holds a
  *projection* written by the gateway, or is a *linked external store* that
  the gateway reconciles. A provider's hit is re-checked against the ledger
  before it is returned, and the ledger's content is returned, not the
  provider's (`MemoryGateway.search`).
- A record the ledger does not know is `ungoverned`. It is reported and never
  imported, because an out-of-band write has no provenance.
- A provider's metadata cannot set an authority, identity or lifecycle field:
  the gateway refuses a write that tries.
- A federated import enters as a candidate with the origin store's authority
  floor; it never arrives more trusted than it left.

`tests/test_gateway.py` pins the re-check, the `ungoverned` report and the
refusal of authority fields.

## 4. Boundary contracts

Defined in `gateway/contract.py`, all at `CONTRACT_VERSION` and validated when
built or parsed (`parse_contract`), so a malformed object fails where it
enters:

| contract | fields | used at |
|---|---|---|
| `MemoryRef` | tenant, provider instance, namespace, external id, revision | gateway receipts, outbox rows, reconcile findings |
| `SourceRef` | kind (agent, tool, document, transcript, peer, external), id, tenant, optional observed-at | the origin of a memory or a scanner finding |
| `EvidenceRef` | memory id, version, tenant, optional `MemoryRef` | action certificates, decision records, blast-radius roots |
| `DecisionRef` | decision id, kind (action, decision, gate), tenant, optional sequence | blast-radius reliance edges, incident re-evaluation queues |
| `OperationReceipt` | op, memory id, version, status, `MemoryRef`, attempts, refusal, warnings | every gateway operation |
| `CoverageReport` | scope, observed, unobserved paths, unknowns, complete | gateway coverage, provider coverage in the blast radius |
| `Refusal` | stable code, detail, remedy | every refused gateway call |

A change to any of these bumps `CONTRACT_VERSION`, and `parse_contract`
refuses an object from another version rather than guessing.

## 5. Delivery semantics

| concern | what happens | where |
|---|---|---|
| Identity mapping | the provider's external id is the ledger memory id; each tenant maps to a namespace (`namespace_for`, by default the tenant id), and `TenantProviders` can give each namespace its own provider instance and credential | `gateway.py`, `gateway/tenants.py` |
| Idempotency | a write carries an idempotency key; a repeated key from the same agent and tenant returns the first receipt. Delivery is an idempotent upsert keyed by memory id | `MemoryGateway.write`, the outbox |
| Retries | exponential backoff for timeout, unavailable and rate limited (`Retry-After` honoured); other errors are not retried | `ProviderError.RETRYABLE` |
| Deadlines | `max_attempts`, then `dead_letter`; `retry_dead_letter` needs `administer` | the outbox |
| Revision and CAS | `update` takes `expected_version` and refuses a conflict; a provider with `CAS` enforces it too, one without is ordered by the gateway only | `Capability.CAS` |
| Tombstones | `correct` quarantines in the ledger (the record stays, with its history) and deletes at the provider, confirmed by read-back where supported | `Capability.DELETE_CONFIRMATION` |
| Ordering | per memory, a newer version supersedes an undelivered older one, which is never delivered | outbox `superseded` |
| Reconciliation | lists the namespace and compares it with the ledger: unknown, stale, missing, withdrawn, modified out of band; repairs only in `enforce` or with `repair=True` | `MemoryGateway.reconcile` |
| Errors | `ProviderError.kind`: timeout, unavailable, rate_limited, conflict, not_found, invalid, unsupported; refusals carry a `Refusal` code | `contract.py` |

## 6. Transaction boundaries

A remote effect is never reported as committed with the ledger write. Each
operation is in exactly one of these states, recorded in the outbox and on the
receipt:

| state | meaning |
|---|---|
| local commit | the ledger has it; nothing has been sent yet |
| `pending` | queued for the provider, or failed before the effect and will retry |
| `acknowledged` | the provider confirmed it (and, for a delete with read-back, confirmed absence) |
| `unconfirmed` | the provider reported success but cannot confirm (a delete without read-back) |
| `ambiguous` | the response was lost after the request may have landed; the next attempt reads back before writing |
| `dead_letter` | gave up; an operator decides |
| `superseded` | a newer version replaced it before delivery |
| `refused` | the gateway refused it; nothing was sent |

The ledger write and the outbox row are separate commits. A crash between them
leaves the memory `missing` at the provider, which `reconcile` reports and
enqueues. An executed external action (a refund, an email) is never reversed
by the store: the incident workflow lists it for a person to reconcile.

## 7. Decisions, migration and rollback

Recorded in [ADR 0006](adr/0006-control-plane.md):

- the ledger stays authoritative and providers are projections (§3);
- the gateway is opt-in and starts in `observe`; `enforce` needs a qualified
  provider with every capability in `ENFORCE_REQUIRES`;
- the scanner is read-only and the incident workflow is the only path that
  withdraws memories at scale, behind digests and a second approver;
- contracts are versioned and refused across versions (§4).

**Migration.** Nothing is migrated implicitly. Adding the gateway in `observe`
mode changes no stored data; `reconcile` reports what a provider already holds.
The incident events added in schema 0.20.0 are new event types: older stores
replay unchanged (docs/SPEC.md).

**Rollback.** Switch the gateway to `observe`, or remove it: the ledger and the
provider each keep their data and agents call the provider directly again.
Rolling back the package to 0.19.x leaves incident events unread by that
version, which ignores unknown event types (docs/EVENT_SCHEMA_COMPATIBILITY.md).

**First-release feature set.** The supported surface for the first control
plane release is what docs/STABILITY.md marks `stable` or `beta`, plus the
gateway (experimental) with the qualified providers in docs/GATEWAY.md. Vega,
CDM's non-advisory modes and NMO are excluded.
