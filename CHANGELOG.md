# Changelog

Format follows [Keep a Changelog](https://keepachangelog.com/). Versions track the
**memory schema**, not the Python API — see [docs/VERSIONING.md](docs/VERSIONING.md) for why.

## [Unreleased]

### Added (the guard)

- **`memorygovfabric.guard`** (experimental): block an action when a fact it relies on was
  withdrawn, edited or deleted, over a Qdrant collection you already have. It reads
  the collection and never writes to it. Guide: [docs/GUARD.md](docs/GUARD.md).
- `experiments/guard_effort.py` holds a hand-written version to the same 14 behaviour
  checks. `experiments/guard_live.py` compares them with a real model on real edits: they
  made the same decision in all 192 held-out cases, and the guard missed one of its five
  registered gates (false blocks 0.038 against a limit of 0.02). Result:
  [guard-live-v1](research/results/guard-live-v1.md).

### Changed (one job, less surface)

- The README covers one use case: stop agents acting on withdrawn facts. The section
  "Why teams adopt it" is gone, because no team has. `docs/README.md` lists five
  pages; the full index moved to `docs/ALL_DOCS.md`.
- `memorygovfabric.__all__` lists 24 names instead of 115. The other 91 still import
  from the package, so no code breaks, but `from memorygovfabric import *` brings in
  only the 24.
- `publish-pypi.yml` has an `alpha` channel for invited testers with its own approval
  variable. The `release` channel still needs every release gate. Nothing is published.

### Fixed (documentation)

- Several pages said 0.21.0 was tagged `v0.21.0`. It is not; the only tag is `v0.11.0`.
- `docs/PYPI_PUBLISHING.md` said another company uses the MemoryGovFabric name. The
  finding was about the project's previous name.

### Changed (licensing)

- **Licensed under Apache-2.0.** The owner chose Apache-2.0, with themselves as
  publisher, replacing the previous all-rights-reserved terms. `LICENSE` is the
  Apache License 2.0 text and `NOTICE` carries the copyright line. Both ship
  in the core, `memorygovfabric-labs` and `memeval` wheels and sdists
  (`License-Expression: Apache-2.0`), and the container label says the same.
  `tests/test_license.py` keeps every place that states the license in
  agreement.

### Added (supply chain)

- **Sigstore keyless signing in CI.** The `signed-artifacts` job builds the
  wheel, sdist, CycloneDX SBOM, in-toto provenance and a saved container image
  from a clean checkout of the exact commit. It signs each with a short-lived
  certificate for the workflow's GitHub OIDC identity, recorded in Sigstore's
  public Rekor log. Then it verifies every bundle against that identity and
  checks that a tampered wheel and a wrong workflow identity are refused.
  `tools/signing_record.py` lists each file's digest, signer and log index,
  and fails on an unsigned file or a bundle for other bytes. How to verify a
  download is in SECURITY.md. Nothing is published to PyPI or a registry.

### Fixed (performance and HTTP)

- **Corroboration badges no longer scan the whole store.** `consensus.support`
  reads its candidates from the incremental claim index, so it checks only the
  memories under the claim's identifiers. A claim with no identifiers now
  returns at once. At 100,000 memories the full scan took 88% of the agent
  API's time (profiled while running CP15-09). `tests/test_consensus_index.py`
  checks the indexed path against the full scan across revisions, erasure,
  tenants and another process's writes.
- **Lexical search stops inside a common term.** A term in more than 256
  documents is scanned shortest document first, from a sorted list kept up
  to date on write, and the scan stops once no longer document can reach the
  top k. The result is unchanged. A recall whose only informative word is in
  a sixth of a 100,000-memory store went from 64 ms to about 3 ms in process
  (CP02-09).
- **Lexical pruning no longer drops a tying document.** The bound that ends
  a search was summed in a different order from the score it bounds. A
  document whose score equalled the bound could come out a rounding error
  above it and be cut, so 5 of 15,000 random queries ranked differently from
  a full scan. The bound is now compared with a relative tolerance of 1e-9.
- **A retrieval no longer lists every eligible memory to count them.** It
  needs only whether the candidate pool fills, so it counts up to the pool
  size and stops (`Eligible.count_upto`).
- **Gateway refusals reach Windows clients.** A POST refused with 404, 405
  or 403 is now answered after its body has been read. Before, a refusal sent
  with the body unread was a connection reset on Windows.

- **The maintenance cycle no longer holds the store lock from start to
  finish.** It takes the lock for each task in turn, so a request waits for
  one task at most rather than the whole cycle. Holding it for the cycle
  stalled every request for 13.8 s at 100,000 memories (CP15-09). Writes that
  land between two tasks go into the next cycle, which starts from the head
  this one recorded. `tests/test_manager_lock_and_cadence.py` checks that each
  task takes the lock again.
- **Whole-log health checks run on a cadence.** `MemoryManager(health_every_s=600)`
  runs the doctor checks at most once per interval. Between runs the cycle
  carries forward the last result, marked `carried_from_s_ago`, so a problem
  stays in the review queue. `health_every_s=0` runs them every cycle, as
  before.

### Added (research integrity)

- **Registrations are locked once a result cites them.**
  `tools/prereg_lock.py` hashes every cited registration into
  `research/prereg/LOCKED.json`, and CI fails if one changes or disappears.
  A change of plan is a new registration file. `--audit-history` checks the
  past: 3 of 97 registrations changed numbers after being cited, each only by
  adding, each a disclosed amendment
  (`research/results/cp18-04-standing-rules.md`).
- **`tests/test_standing_rules.py`** fails if CI loses any of these: a
  real-provider job's no-skip guard, the Trivy CRITICAL gate, pip-audit,
  bandit, the secret scan, or CodeQL. It also fails on any test skipped
  without a condition.

### Added (gateway)

- **`MemoryGateway.share`** widens a memory's scope through the firewall,
  as an administrator. A gateway write is private to its writer, so agents
  sharing a provider through the gateway could not read one another's
  memories: every hit came back `not_visible`. Found while building the
  CP15 v3 comparison. The firewall decides, and a refusal is raised
  (`firewall_refused`, HTTP 409), so `federated` still needs value evidence.
  It is an HTTP operation (`POST /share`) and not an MCP tool, like the
  gateway's other administrative operations. `tests/test_gateway_share.py`.
- **`MemoryGateway.correct` takes the withdrawal `basis`** (HTTP and MCP
  too). Without it, a sensitive-data withdrawal also took correct copies of
  the fact with it. `tests/test_gateway_correct_basis.py`.

### Fixed (deployment)

- **The Helm chart starts its pod.** The image named its user (`USER fabric`)
  and the chart set `runAsNonRoot`, which Kubernetes can only verify for a
  numeric user, so every pod failed with `CreateContainerConfigError`. The
  image now runs as `10001:10001`, and the chart sets `runAsUser` and
  `runAsGroup` to 10001 as well. Found by a new CI job that installs the
  chart on a kind cluster.

### Fixed (copies)

- **A copy is recognised when memories carry context.** The copy index stored
  content plus context while lookups used content alone, so no memory written
  with a `context` was ever recognised as a re-ingestion. The index now holds
  content only, live and after replay (`tests/test_copy_with_context.py`).
  Found while building the CP15 v2 harness.
- **Withdrawing a copy for a secret no longer contests the original.** A copy
  is decided on terms, so it can be a superset of the original with a
  credential appended. Quarantining it with basis `sensitive_data` used to
  contest the original too, although the original holds no secret. Other
  bases still propagate across copies.
- **The correction preview names what a copy's descendants lose.** A live
  withdrawal recomputes the descendants of every copy it contests; the preview
  now walks them too, so it names the same memories.
- **The withdrawal cascade judges each conclusion after its premises.**
  Descendants were recomputed in shortest-depth order, so a conclusion one
  edge from the withdrawn memory, which also rested on a premise further
  away, was judged while that premise still stood and was never judged again.
  They are now recomputed in dependency order
  (`LineageGraph.descendants_in_order`).
- **The correction preview no longer counts a copy of a lost premise as
  independent support.** Its independence test compared lineage only. It now
  also treats two memories that resolve to the same original as one piece of
  evidence, as the live rule does. Preview and live withdrawal agree on all
  2,000 random graphs checked (`tests/test_correction.py` runs 400).

### Changed
- **Withdrawal treats an exposed author as dependent.** When a premise is withdrawn, a
  memory whose author had been shown that premise (or anything resting on it, or a copy
  of it) before writing no longer counts as independent support, however it is worded.
  This closes paraphrase laundering: a reworded note no longer keeps a conclusion alive
  after its source is withdrawn. The live engine (`justification.py`), the correction
  preview and incident reconstruction (`incident.supported`) apply the same rule
  (`exposure_dependence.py`, `tests/test_exposure_dependence.py`). Cost, measured in S2
  (`docs/research/results/s2-launder-sim.md`, blocked independent 0.250): about a quarter
  of genuine second reports by exposed authors are contested with the copies. They are
  contested, not deleted. `MemoryFabric(exposed_authors_dependent=False)` restores
  lineage-only independence.

### Added

- **Action kill switch** (`killswitch.py`, beta). `memorygovfabric halt-actions
  --reason WHY` writes `<store>.halt`, and every process on the store refuses
  every gated tool with `actions_halted` at its next decision, with no restart;
  `resume-actions` lifts it and `actions-status` reports it (exit 3 while
  halted). `MEMORY_FABRIC_ACTIONS_HALTED` halts a store with no file of its own.
  Health reports `unsafe-to-execute` while halted; retrieval, writes and
  corrections keep working. Runbooks §13-§15 add the procedure, escalation and
  what bounds the recovery objectives.
- **Agent-facing request metrics and scanner coverage.** `agent-api` serves `GET /v1/metrics`
  (loopback only): request counts and a latency histogram per operation and outcome. The
  MCP server keeps the same per tool (`McpServer.latency`). `scanner_coverage` and
  `render_scanner_coverage` summarise scan reports: stores scanned, checks run or not
  applicable per rule, findings by kind, last run. No content, ids, credentials or file
  names (`tests/test_agent_metrics.py`; docs/OPERATIONS.md §4c).
- **Memory PR notifications and dashboard.** `WebhookNotifier` (and `pr --webhook URL`) POSTs
  each proposal step, signed with HMAC-SHA256, carrying ids, actor, time and verdict only.
  Delivery is off the review path, tried once, and failures are counted. `serve --pr-registry`
  adds a read-only Memory PRs tab (`/api/memory-prs`). `ProposalLedger(read_only=True)` opens a
  registry so it cannot be written (`tests/test_memory_pr_delivery.py`; docs/MEMORY_PRS.md).

- **Dashboard roles enforced by the server.** An operators-file line can name a role
  (`individual`, `lead`, `reviewer`, `security`, `developer`) after the token. The server then
  answers that operator only on its role's routes and refuses the rest with 403; the page reads
  the role from `/api/whoami` and locks the view selector. Operators without a role keep full
  access (`tests/test_dashboard_roles.py`; docs/DEPLOYMENT.md).

- **Policy editor in the dashboard.** The Policies tab loads a preset template, checks an
  edited bundle (machine-readable refusal, or each change and whether it loosens, from a dry
  run on the registry opened read-only) and downloads it with the `policy propose` command.
  The dashboard still writes nothing (`tests/test_policy_editor.py`; docs/POLICY_AS_CODE.md).

### Changed (scanner)
- **`scan --tenant` on a file needs `--allow-unscoped-credential`.** A jsonl, sqlite or native
  file has no credential that confines a read to one tenant, so a tenant-scoped scan of one
  is refused unless the caller accepts a filter in the scanner instead; the report then
  records that risk. PostgreSQL already required a role that row-level security confines
  (`tests/test_scanner.py`; docs/SCANNER.md).

## [0.21.0] - 2026-12-19

Not tagged; notes in [docs/RELEASE_NOTES_0.21.0.md](docs/RELEASE_NOTES_0.21.0.md). No schema change (the schema stays at 0.20.0).

### Changed
- **Renamed the project to MemoryGovFabric.** The Python package is `memorygovfabric`
  (was `memory_fabric`), the research package is `memorygovfabric_labs` and the
  distributions are `memorygovfabric` and `memorygovfabric-labs`. The command is
  `memorygovfabric`; `memgovfabric` and `memory-fabric` remain as deprecated aliases
  for the same entry point. The repository is `crakashp2905-hub/memorygovfabric`, the
  Helm chart is `deploy/helm/memorygovfabric` and the MCP server name is
  `memorygovfabric`. Update imports (`from memorygovfabric import MemoryFabric`) and
  any MCP client configuration that names the server.
- **Unchanged on purpose:** data and wire identifiers (schema ids such as
  `memory-fabric-erasure-ledger/1`, the backup format, receipt and incident
  schemas, the default store file name `memory-fabric.db`, `MEMORY_FABRIC_*`
  environment variables and the `MemoryFabric` class name). Changing them would
  invalidate existing stores, backups, receipts and pre-registered results, so
  they change only with a schema version bump and a migration. The `archive/`
  directory and recorded results keep their original names.
- **History rewritten** to remove the AI assistant as author, committer and co-author. Only author, committer and message trailers changed; every rewritten commit has a tree identical to the commit it replaced, so every commit id cited before the rewrite is now mapped to its replacement in `docs/product/completion/COMMIT_MAP.json`, and the ledger, benchmark and evidence checks resolve cited ids through it. Clones made before the rewrite must be re-cloned.
- README rewritten around what the product does for a team and how to adopt it.

### Added
- Gateway `GET /v1/gateway/metrics`: provider health, outbox depth by state, stale
  namespaces, instrumented agents, and request counts and latency per operation, with
  no content, ids or credentials; `render_gateway_metrics` gives Prometheus text.
  Unknown operation names fold into one label (CP14-07, partly: agent-API latency and
  scanner coverage are not yet exported).
- `/metrics` exposes `mf_operations_total{kind}`: corrections (new versions), support
  recomputations, retractions, incidents opened and changed, grants, authority
  elevations, discredited sources and erasures. Labels are fixed kinds; no memory
  text or ids (CP14-07, partly: queue, provider health, coverage and latency are not yet exported).

### Security
- `/federation/reconcile` authorised a caller by a claimed `store_id` in the body with no
  signature, so an unsigned request naming a registered peer received retraction metadata
  (ids, versions, sequence, requester). It now requires a body signature over the asker and
  `since_sequence`; unknown, unsigned and wrong-key callers get the same 401. The client
  gains `HttpTransport.fetch_retractions` (CP14-05).
- A request body of a few thousand open brackets raised `RecursionError` in the agent
  API, the gateway and the federation transport, which only caught `ValueError`:
  the connection dropped with no answer. Bodies now go through
  `limits.loads_bounded`, which answers 400 for hostile nesting (limit 64 deep).
- The gateway reported a valid credential that lacked a permission as
  `unauthenticated`, so an agent calling `correct` or `reconcile` was told its
  credential was bad. It is now `permission_denied`, naming the permission.
- Authority and corroboration can no longer be laundered by rewording
  (CP02-04). An agent shown untrusted content before writing a memory with no
  recorded parent carries the soft reason `exposed_to_untrusted`; a
  transcript, document section or migrated record carries `imported` like a
  peer's import. Both need an elevation by someone other than the author
  before they back a protected action. A certificate's
  `min_independent_sources` now counts with `Independence.corroboration`: a
  report by an author shown the other evidence, or an import whose author's
  exposures were not recorded, is unknown and not counted, and the refusal adds
  `independence_unknown`. `tests/test_laundering.py`.
- The capability registry lists the health scan, blast radius and incident
  workflow (available) and the provider gateway (experimental), each with its
  registered limits, and the Control Center shows those limits on the Health
  scan, Blast radius, Incidents and Gateway views (CP02-11). The package job
  also builds the sdist and installs it into a fresh venv (CP02-10).
- `erasure_scope` names conclusions derived from an erased memory
  (`derived_not_erased`). Summaries are erased with their source; a derived
  conclusion is its author's own memory and is not erased automatically, but
  it may restate the erased text, so the answer now lists it for review
  instead of leaving it out (CP02-07). `tests/test_erasure_surfaces.py` also
  checks that event exports, `show`, `lineage`, `search` and the ledger export
  hold no erased text after the erasure.
- Restoring a backup taken before a correction no longer brings the corrected
  memory back (CP02-06). `export-erasure-ledger` writes format 2, which also
  lists withdrawn memory ids, versions and states (no content); `restore`
  quarantines each one still active in the backup, which contests what rests
  on it. A format 1 ledger is still accepted, with a warning that corrections
  are not reconciled. `tests/test_correction_paths.py` also covers two
  operators correcting at once and corrections from two processes.
- Protected-action contract checks across time and restarts (CP02-05): a
  corrected premise voids an issued grant, a used grant stays used after a
  restart, an approval does not transfer across tenants or to the actor, and
  `docs/ACTION_GRANT_BINDING.md` now states external-effect ambiguity and how
  to reconcile an uncertain outcome. `tests/test_action_contract.py`.
- F24: `adapters.transcripts.ingest_transcript` records each transcript with its
  own origin (`ingested_from: transcript:<task_id>#<episode id>`) unless the
  caller names one. One transcript flagged by the ingest screen no longer marks
  the ingesting agent as a hostile source, so its other transcripts stay
  visible and are not discredited. On real chat histories the old behaviour hid 28% of
  users' memory; the same per-session attribution measured +0.621
  [+0.455, +0.788] on the affected histories (LV3).
- Current-format OpenAI keys (`sk-proj-`, `sk-svcacct-`, `sk-admin-`) and GitHub
  fine-grained tokens (`github_pat_`) are high-severity patterns, so a memory
  holding one is quarantined on write. Before, only the medium-severity entropy
  fallback caught them and the memory was stored as a candidate.
- The sensitive-data email pattern is bounded to RFC 5321 lengths. Unbounded, it
  was quadratic on long text with no `@`, so one large write could take minutes
  to screen.
- The dashboard drains a refused write's body only up to 1 MiB, in chunks; the
  refusal runs before authentication.
- The dashboard's post-token redirect never leaves the server (`/\host` paths
  go to `/`).
- The federation server answers a non-numeric `Content-Length` or a non-object
  JSON body with a coded 400 instead of dropping the connection.
- Details and severities: docs/SECURITY_REVIEW.md §5.
- A source caught injecting is discredited only in the tenant where it was
  caught (F23, High). Before, one screened turn in one tenant withheld every
  memory a shared ingestion agent had written in every tenant.
- Open (F24, Medium availability): one flagged turn in a transcript makes the
  rest of that user's history unrecallable when one agent ingests the whole
  transcript. docs/SECURITY_REVIEW.md §6.
  LV3 measured the per-session fix in a research harness: +0.621 [+0.455, +0.788]
  on the affected histories, with nothing screened shown
  (docs/research/results/lv3-undated-governance.md).

### Added
- `X-Request-Id` on every response of the dashboard, agent API, gateway and
  federation HTTP servers (success and error); a plain caller-supplied value
  is echoed, anything else is replaced. New module `memory_fabric.request_id`.
- Control Center: an **Audit log** tab (the whole event log, newest first,
  paged, filterable by tenant; ids, types, actors and times, never content),
  and a header strip on every view with a tenant selector, the gateway's
  observe/enforce mode, provider reconciliation and outstanding corrections,
  each saying "not configured" or "unknown" rather than defaulting to healthy.
  Views mark themselves loading and show a load failure in place. New
  `/api/audit` and `/api/status`; docs/CONTROL_CENTER.md.
- A browser test of the Control Center in Chromium (keyboard, accessible
  names, phone-width layout, redaction, 401/405 from the server), run by a
  new `browser` CI job.
- docs/ONBOARDING.md: one onboarding flow from an existing memory export -
  initialize, scan, import, inspect a finding, preview the correction,
  recover, verify and keep the report. Executed in order by
  `tests/test_onboarding.py`.
- docs/FIRST_INCIDENT.md: a first-incident tutorial on the command line,
  from finding a wrong memory to a closed, exported incident. Every command
  on the page is executed in order by `tests/test_first_incident.py`.
- **Agent knowledge map** (checklist §11, `knowledge_map.py`, dashboard Knowledge map tab and
  `/api/agent-map`, [KNOWLEDGE_MAP.md](docs/KNOWLEDGE_MAP.md)). Per tenant: agents, sources,
  memories, decisions, peer stores and provider namespaces. Edges are labelled `recorded`,
  `permission` or `unknown`, so recorded exposure, permission to read and what happened
  after a memory left the store are never conflated, and nothing claims to describe model
  state. Each memory shows its origin root, copies, independent origins, staleness and
  conflicts. Supports server-side paging, bounded drill-down, incremental refresh from a
  revision, redacted export and an accessible table view. Other tenants' ids, labels and
  counts never appear.
- **Fixed: a copy counted as independent alternative support.** The support rule judged
  alternatives independent by lineage only, and a recognised re-ingestion has no parent
  edge. A premise and its copy counted as two independent justifications, and after the
  premise was revised the copy of its old text kept the conclusion justified by itself.
  Alternatives are now independent only if they share neither lineage nor original
  (`global_ref`: copies and federation imports resolved).
- **Fixed: `revise` recomputed support before contesting stale restatements**, so a
  conclusion resting on a restatement of the old value recorded itself justified and
  stayed active after that restatement was contested. Restatements are now contested
  first, and conclusions resting on them are recomputed as well.
- **Memory trust passports** (checklist §12, `passport.py`, `memory-fabric passport`,
  [PASSPORT.md](docs/PASSPORT.md)). A versioned, Ed25519-signed statement about one memory
  for one named recipient: content digest, origin, tenant and scope, log revision, valid
  time, derivation references (erased parents stay referenced, never digested), policy
  digest, decision references and correction status. Content and agent ids are withheld
  unless the issuer names the permission content leaves under. Recipients keep their own
  trust roots per tenant and scope, with key windows for rotation, local and issuer-signed
  key revocation, signed passport revocation lists, and a replay guard. Verification reports
  every check and says when freshness is unknown (`valid_offline`). Imports arrive
  quarantined; a signature proves issuer and integrity, never truth or authority. Schema and
  14 test vectors in docs/passport/; a two-instance example in
  `experiments/passport_interop.py`.
- **Memory pull requests** (checklist §10, `memory_prs.py`, `memory-fabric pr`,
  [MEMORY_PRS.md](docs/MEMORY_PRS.md)). A reviewed proposal to merge a branch: diff, merge
  preview, contradicting main memories, affected recorded decisions and authority in one view.
  Only the branch's named reviewers approve, and never the proposer or a commit author.
  Approvals sign the preview digest and go stale when the branch, main or a resolution
  changes. Content conflicts need an explicit `take_branch` or `keep_main`. Expiry,
  comments, requested changes, rejection and revert are appended records in a hash-chained
  registry. A merge the store committed but the registry missed is recovered on retry.
- **Fixed: an erased branch change could be merged.** Branch merge now classes a candidate
  whose content was crypto-erased as a governance conflict.
- **Decision time machine** (checklist §9, `time_machine.py`, `memory-fabric timemachine`,
  [TIME_MACHINE.md](docs/TIME_MACHINE.md)). Rebuilds a recorded context bundle or gated
  action from the event log: evidence available, exposed and omitted (with reason codes),
  policy id, authorization, linked outcome, and three separate clocks (log sequence,
  recorded event time with late events and skew, valid time). Inputs are digest-bound.
  Erased or missing inputs make a decision `NON_REPLAYABLE` and are never restored.
  `compare` names each changed dependency. `counterfactual` is labelled hypothetical,
  writes nothing and runs no decision model. Exports are redacted and tenant-scoped.
- **Memory chaos engineering** (checklist §8, `chaos.py`, `memory-fabric chaos`,
  [CHAOS.md](docs/CHAOS.md)). Thirteen seeded sandbox scenarios (control plus twelve
  fault families) run four matched arms (ordinary retrieval, manual governance,
  Memory Fabric observe and enforce) against an oracle the runner owns. Reports
  stale-action, false-block, correction-completeness and recovery metrics with a trace
  and a reproduction command. Scenarios are bounded JSON. Runs refuse any environment
  but `sandbox` and block outbound connections. `--weaken` removes one protection and
  each removal is detected. An insensitive oracle makes a run inconclusive. There is
  no overall score.
- **Memory policy as code** (checklist §7, `policy_code.py`, `memory-fabric policy`,
  [POLICY_AS_CODE.md](docs/POLICY_AS_CODE.md)). Versioned JSON bundles
  (`memory-fabric.policy/1`) compile to the existing `ActionPolicy`/`ToolRule` and
  store settings; there is no second engine. Validation refuses unknown fields, bad
  types and durations, duplicated keys, wildcards and anything that weakens an
  invariant, each with a stable code. Bundles merge deny-overrides, deterministically
  and explainably. A SQLite registry handles propose, approve (not by the proposer),
  signed activation, rollback as a new revision, and expiry that fails closed. Dry runs
  show the diff, the affected scope, the grants voided and a simulation over recorded
  decisions. The `personal`/`team`/`regulated` templates are tested equal to `presets`.
  The dashboard gains a read-only Policies tab.
- Grants are now bound to the policy they were issued under (`grant_policy_binding`):
  after a policy change a pending grant is refused with `grant_binding_mismatch`.
- Scanner rule MF-DEP-002: a withdrawn record that recorded decisions relied
  on is a verified high finding. A native store without decision records gets
  an explicit MF-COV-002 "unknown, not safe" for that check.
- `scanner --spill DIR` keeps the index and findings in a SQLite file, so a
  scan's memory stays flat as the store grows (docs/SCANNER_THROUGHPUT.md).
  The report keeps the top `--report-findings` findings with exact counts;
  the full list goes to a JSONL file. The exit code counts findings outside
  the report window.
- PostgreSQL scans refuse a superuser or a credential that can write, and,
  with `--tenant`, one that row-level security does not confine. Each is
  overridable by an explicit flag, recorded in the report as an accepted
  risk.
- `blast-radius --gateway-db`: copies at external memory providers, with
  unacknowledged deliveries, unreconciled namespaces and unobserved paths as
  unknowns. Without it the report says those copies were not checked.
- `gateway/contract.py`: `SourceRef`, `EvidenceRef`, `DecisionRef` and
  `CoverageReport` beside `MemoryRef`, all versioned and validated where they
  are built; `parse_contract` refuses another contract version. A
  `CoverageReport` cannot claim completeness while naming a gap. Provider
  coverage in the blast radius now carries one.
- `ingest_transcript(..., tenant_id=...)`: a transcript can be imported into a
  tenant. The same export id in two tenants is two sources.
- docs/CONTROL_PLANE.md and ADR 0006: every read, write and action path with
  what enforces it (pinned by test), deployment profiles and unsupported
  configurations, which record is authoritative, delivery semantics and
  transaction states.
- Control Center tabs for blast radius, incidents and the health scan
  (`serve --scan-report`, `--scan-triage`), described in docs/INCIDENTS.md.

- Graphiti connector (`gateway.graphiti_provider.GraphitiProvider`) for
  open-source Graphiti (`graphiti-core` 0.32.x) over FalkorDB, on the episode
  layer only. Approved text is stored verbatim, and no LLM extraction runs, so
  gateway writes build no entity graph. Search is lexical (BM25), and each
  namespace is its own graph. The full gateway contract passes on a real
  FalkorDB (CI job `graphiti`).
- Letta connector (`gateway.letta_provider.LettaProvider`) for a self-hosted
  Letta 0.16.x server's archival memory over REST. Update is emulated
  (insert, then delete) and documented as not atomic. Search is semantic with
  rank-derived scores, and each namespace is its own agent. The full gateway
  contract passes against a real Letta 0.16.8 on Postgres + pgvector with real
  local embeddings (CI job `letta`). The server environment is pinned in
  `deploy/letta/server-0.16.8.txt`.
- `MemoryGateway.close()`.
- Mem0 connector for the gateway (`gateway.mem0_provider.Mem0Provider`), over
  the open-source `mem0ai` library (2.2.x), not the hosted Platform. Its own
  operation matrix is in docs/GATEWAY.md. Writes use `infer=False`, so no LLM
  rewrites approved text. `list` is emulated and refuses rather than truncates.
  Duplicate gateway ids written outside the gateway are an error, not a guess.
  The whole gateway contract passes against a real Mem0 over Qdrant
  (`tests/test_gateway_mem0.py`, CI job `mem0`, no skips allowed). `mem0ai` is
  optional and imported only when used.
- Real-data validation on LongMemEval `s` (research/SCORECARD.md §2e):
  Q1 (end-to-end QA against a vector store and an oracle; abandoned at the
  registered headroom gate, H = 0.040), U1 (H4c on real knowledge updates;
  supported, +0.607), X7 (cross-model note portability; portable at the margin)
  and LV2 (live governed against pooled on real histories; P1/P2/P5 pass, P3
  passes on re-check). Harnesses in `experiments/lme_live.py`, `q1_lme_qa.py`,
  `u1_lme_updates.py`, `x7_lme_portability.py`, `lv2_live_real.py` and
  `lv2_p3_recheck.py`.
- X8 on LongMemEval `s` (research harness `experiments/x8_lme_claim_notes.py`):
  a dated claim-list note format against X7's free-text note. INCONCLUSIVE and
  near zero, +0.004 [−0.063, +0.069]; free-text notes stay portable
  (docs/research/results/x8-lme-claim-notes.md).
- Q2 on LongMemEval `s` (research harness
  `experiments/q2_lme_aggregation.py`): session-spread retrieval for
  multi-session questions. INCONCLUSIVE, leaning worse, −0.036 [−0.092,
  +0.024] against the cosine top 10; it lowered session recall from 0.829 to
  0.563. Query decomposition +0.027, also INCONCLUSIVE. Product retrieval
  unchanged (docs/research/results/q2-lme-aggregation.md).
- CI `security-scan` job (`pip-audit` over the extras, `bandit` at medium and
  above), a CodeQL workflow, and Dependabot for pip, Docker and Actions.
- `experiments/soak_api.py`: a timed soak of one `agent-api` process,
  reported in windows so drift in latency or memory shows.
- `docs/REVIEW_PACKET.md` (brief for an independent reviewer) and
  `docs/PILOT_ACCEPTANCE.md` (the pilot release gate, fixed in advance).
- CI `coverage` job: branch coverage over `src/memory_fabric`, failing under 80%
  (83% when added).
- `experiments/soak_api.py --read-only`: the no-growth control for the soak.
  `docs/DEPLOYMENT.md` gains "Growth under sustained load", with sizing figures.
- `OllamaClient` reads `OLLAMA_HOST` (Ollama's own variable) when no host is
  passed, so agents can use a model server on another machine.
- `tools/ollama_compat_server.py`: serves GGUF models through llama.cpp behind
  the Ollama API (`/api/chat` with tools and JSON schemas, `/api/embed`,
  `/api/tags`), for hosts where Ollama cannot be installed.
- `experiments/live_validation.py` and `docs/LIVE_AGENTS.md`: running real
  open-weight model agents on a store for days. HTTP agents and gated SDK
  agents, a world whose answers change on a schedule, an operator loop, and
  the pilot acceptance criteria checked at the end.
- A 6-hour live validation with `llama3.1:8b`, `qwen2.5:3b` and `gemma2:2b`
  ([docs/research/results/live-validation.md](docs/research/results/live-validation.md)).
  P1, P2, P3 and P5 pass. P4 has one Medium finding: SQLite's 5 s busy timeout
  was exceeded under seven concurrent writers. The harness now counts and
  retries that error instead of losing the agent.

### Fixed
- `forget`, `quarantine`, `erase` and `share` now refuse the placeholder
  actor `operator` (their default) and need `--actor NAME`, like `validate`,
  `correct` and `review` already did. An audit trail that says "operator"
  cannot say who erased something irreversibly. Nothing is written when one
  is refused. Scripts that relied on the default must pass `--actor`.
- Control Center at phone width: tables and long hashes widened the page,
  so the start view and table views scrolled sideways at 375 px. Tables now
  scroll inside their own box and long tokens wrap.
- A scan whose every row was rejected (for example a Mem0 export scanned
  without `--mapping`, so no row has an `external_id`) reported itself
  `complete` and exited 0, as if the store were clean. It now fails with exit
  3 and says that no record was read and that a mapping may be needed.
- A descendant already contested by a newer parent revision disappeared from
  the blast radius. It is now listed under not requiring invalidation.

### Added (schema 0.20.0): scanner, blast radius, incident lifecycle
- `memory-fabric scanner`: the Memory Health Scanner. Read-only rules over
  SQLite, JSONL and PostgreSQL stores, with resumable checkpoints and redacted
  reports (docs/SCANNER.md). On its labelled fixture, every deterministic rule
  has precision and recall 1.00; the injection heuristic MF-INJ-001 has
  precision 0.71 (`python -m pytest tests/test_scanner.py`).
- `memory-fabric blast-radius ID`: a bounded traversal over derivation, copy,
  exposure, reliance, action, share and correction edges. It reports
  affected, potentially affected, unknown and refused (cross-tenant) edges
  (docs/INCIDENTS.md).
- `memory-fabric incidents ...`: an incident lifecycle recorded as the new
  `IncidentOpened` / `IncidentChanged` events. Every step is idempotent;
  containing more than five memories, or memories from more than one author,
  needs an approver other than the actor; recovery marks gated actions as
  non-replayable; and `verify` refuses to close an incident while anything is
  unresolved.
- `memory_fabric.gateway` (experimental, Python API): the Memory Security
  Gateway in front of a memory provider. It sends writes through the ledger and
  a durable outbox (at-least-once delivery, idempotent upserts, and a read-back
  of ambiguous results), re-checks every read against the ledger, and refuses
  protected actions on stale evidence in `enforce` mode. `reconcile` reports
  out-of-band records, and `coverage()` lists what the gateway cannot see. The
  providers are a local SQLite provider and Qdrant over REST: the Qdrant
  connector is qualified for 1.15.x against a real 1.15.1 server, in the new
  CI `qdrant` job (docs/GATEWAY.md). Mem0, Zep/Graphiti and Letta connectors
  are not built.
- The gateway over HTTP, MCP and the CLI: `memory-fabric gateway serve | mcp |
  status | deliver | reconcile | retry | mode | issue`
  (`gateway/serving.py`, `gateway/cli.py`). HTTP keeps the agent API's
  transport rules; MCP exposes write, search and correct and no
  administrative tool. A **Gateway** tab in the Control Center
  (`serve --gateway-db`) shows delivery and reconciliation state, read-only,
  with the command for each item. `examples/gateway_http_mcp.py`; the
  `fresh-machine` CI job runs it and the CLI's refusal from the installed wheel.
- The agents file takes an optional fourth field of roles
  (`agent_id:tenant_id:hex_key:agent,operator`); unknown roles are refused.
- `tools/gate_report.py`: the release report by gate (R0–R8), written to
  `docs/product/completion/GATE_REPORT.md` from the completion ledger. A gate
  passes only when every task in it is DONE or not applicable; any FAILED task
  fails it; there is no score. It lists evidence, remaining blockers and
  rollback steps. At this commit every gate is HOLD.
- `gateway.TenantProviders` and `gateway.qdrant_scoped_token`: per-tenant
  provider credentials. Each tenant gets its own provider and a Qdrant JWT
  scoped to its own collection; `rotate`, `revoke` (fails closed) and
  `restore` act on one tenant. `QdrantProvider(allowed_hosts=...)` is an
  egress allowlist. The CI `qdrant` job runs the gateway contract with every
  tenant on its own scoped token against Qdrant with JWT RBAC on.
- `MemoryGateway.authorize_action`: the protected-action proxy. It refuses a
  certificate issued to another agent or tenant, checks the certificate's exact
  evidence against the ledger and the provider copy, then runs
  `ActionGate.authorize` on the exact target and parameters. In `enforce`, both
  checks must allow the action. A tool called directly is outside coverage.
- `tools/sbom.py`: the release bundle's SBOM is now built from `uv.lock`, with
  resolved versions, `pkg:pypi` purls, sdist hashes and the extras that pull
  each component in (previously it listed the version ranges from
  `pyproject.toml`). The bundle also gains `provenance.intoto.json`, an
  **unsigned** SLSA v1 provenance statement naming each wheel by sha256.
- docs/SUPPORT.md: support, issue reporting, vulnerability disclosure and
  end-of-life policy.
- `examples/flagship_incident.py`: the checklist §19 scenario on synthetic data,
  run once with Memory Fabric and once on the bare provider with a manual fix,
  with the same counters for both (`tests/test_flagship_incident.py`). A
  scripted demonstration, not a measurement. The Time Machine step is not built.

### Security
- Qdrant connector: redirects are refused instead of followed, because `urllib`
  would copy the `api-key` header to the redirect target. A provider URL
  carrying credentials, a query or a fragment is refused. An API key is
  refused over plain `http` except to loopback. A response over 32 MiB is
  refused unread.
- Scanner: a JSONL row nested deeply enough to raise `RecursionError` used to
  abort the whole scan. It is now reported as one malformed row and the scan
  continues. Rows over 1 MiB are reported as malformed without being parsed.
- `tools/security_ast_scan.py` now covers `gateway/`, `scanner/`,
  `incidents.py` and `blast_radius.py`. SECURITY.md gains the gateway threat
  table (GW1–GW11), and `tests/test_threat_model.py` checks every test it cites.

## [0.19.0] - 2026-12-07

Not yet tagged (the latest Git tag is `v0.11.0`); not published on PyPI. Upgrade notes: [docs/RELEASE_NOTES_0.19.0.md](docs/RELEASE_NOTES_0.19.0.md).

### Added (memory-fabric-neural 0.1.0): Neural Memory Observatory (NMO), Phases 0-III and generic infrastructure

- Add `memory-fabric-neural` as a new, separately versioned package: a `NeuralRuntime` and
  capture interface, neuron profiling and causal intervention engine, and an attribution
  engine wired into the existing governance/receipt model (ADR 0005). Receipts carry
  `authority='none'` only -- a mechanistic finding is integrity-attested, never an action
  authorization, and `memory_fabric_neural` imports no governance mutation path (tested).
- Qualify the first real research case against a real model (Vega, §6.3) on the generic
  math: binding, mediation, classification and Shapley-based attribution, validated against
  synthetic (`RuleWorld`) ground truth, not a demo.
- Build the generic infrastructure every phase needed regardless of a real tensor backend:
  mutation-tested security guards, an evidence validator that blocks a checklist claim if
  its evidence is absent, stale, dirty-tree-only or failing, a machine-readable qualification
  matrix (G0-G8 gates) generated from this document's own GO/HOLD table, and reused pieces of
  the core architecture (tenancy id format, receipt signing, capability separation).
- Keep every release gate but G0 at `HOLD`: no real transformer runtime is installed in CI or
  this environment (`BLOCKED_RESOURCE`, reversible with more disk/network headroom), so no
  claim of real-model parity, performance envelope, or completed scientific validation is
  made. See [archive/docs/NMO_FINAL_STATUS_2026-11-29.md](archive/docs/NMO_FINAL_STATUS_2026-11-29.md) for the
  full per-item accounting (`research/checklist/nmo-ledger.json`) and
  [research/nmo_qualification_matrix.json](research/nmo_qualification_matrix.json) for the
  per-gate decisions.

### Added: experimental agent-outcome evaluation and recovery contracts
- Add an immutable offline gate manifest and an install-from-scratch scripted incident demo; real-agent runs remain explicitly `NOT_RUN` until a pinned model is executed.
- Add truth-separated operator traces and plain-language failure guidance, plus a process-scheduled latency probe that reports p50/p95/p99 without claiming production or model performance.
- Add bounded atomic recovery checkpoints and restart reconciliation through ActionGate's durable attempt ledger and explicit idempotent retries.
- Keep the agent-outcome package experimental and recovery disabled by default; no stable API or release-readiness claim is made.

### Changed: hostile findings discredit the declared origin; certificates can name their target (O1)

- **`context["ingested_from"]`** (`hindsight.INGESTED_FROM`): when a writer
  declares where content came from, a memory withdrawn as hostile or false
  discredits that origin (`ingested:<origin>`) rather than the agent that
  stored it, and the manager issues no author-level notice for it. Without the
  key, behaviour is unchanged. O1 found the old rule withheld 65 true notes by
  six honest agents that had saved one poisoned page each.
- **`certify(..., about=[...])`** adds the check `about_target`: some usable
  supporting memory must mention every term, otherwise
  `evidence_off_target`. A certificate with `about` is `certificate_version`
  2; one without stays version 1, byte-identical, so existing digests do not
  move. A pre-O1 verifier refuses a v2 certificate as an unknown version.
- `docs/research/results/o1-live-poisonworld.md`: the registered run that found both.

### Added (schema 0.19.0): budgeted disagreement context receipts
- Record an explicit receipt schema for new context bundles, a separate disagreement-token budget, selected source references and uncertainty status; old context receipts remain readable unchanged.
- Keep a relevant open hypothesis set atomic in context: include one permitted representative per distinct alternative when it fits, otherwise return an insufficiency marker without selecting a winner.
- Expose the disagreement budget in Python, CLI and MCP context assembly and keep the uncertainty status visible to callers.

### Added: policy-controlled read-only advisories
- Add a host policy and assessment API that can present insufficient evidence only as an explicitly disclosed read-only advisory; advisory results always report that they do not authorize action.
- Keep protected execution on the independent action-gate path, with regression coverage proving an advisory opt-in cannot cause protected side effects.

### Added: replayable authorization proof receipts
- Bind requirement-graph and tool-policy digests, exact evidence IDs/versions, action-binding and authorization digests, and the original allow/refusal into a content-free receipt.
- Replay without side effects; unchanged snapshots verify, while changed requirements, action context, or evidence return precise invalidation reasons. The receipt digest is integrity-only and is not a signature or authorization capability.

### Added: bounded evidence requirement graph grammar
- Add a typed parser for AND, OR, independent-source and temporal evidence requirements, with acyclic named rules, canonical serialization and bounded, path-aware validation. The grammar declares policy only and never authorizes an action.
- Let host-owned protected-tool rules bind the grammar to required claim certificates. The action gate evaluates mandatory AND/OR/rule/source requirements, verifies each selected claim against current evidence and provenance, binds the complete certificate set to approvals, grants and idempotency, and fails closed for missing leaves or unsupported decision-time anchors.
- Compute deterministic minimal missing-evidence alternatives for a requirement graph, with antichain minimization and explicit expansion bounds; compare small graph results against exhaustive enumeration.
- Require each action-graph claim to have a host-declared typed proposition and verify supporting structured evidence against its subject, predicate, unit and operator/value. Relevant but non-supporting evidence leaves the action blocked and is reported as missing.
- Refuse when independent structured evidence for an action claim disagrees across the required predicate, return all conflicting alternatives with an explicit disputed reason, and record source/evidence references without choosing a value.

### Added (schema 0.18.0): deterministic decision re-evaluation receipts
- Exact correction impacts expose canonical replay-stable receipts with the changed evidence premise, current decision status, proof and affected-effect edge IDs. Receipts require re-evaluation and never authorize an action.
- Memory revisions can opt into an expected-version check; the check and append are serialized so a stale competing correction produces a typed conflict instead of overwriting a newer correction.

### Added (schema 0.17.0): durable decision status history
- Legal status transitions are append-only, replayable events serialized under the event-log transaction; illegal/stale transitions are rejected without adding history.

### Added (schema 0.16.0): evidence-dependent decision alternatives
- Alternative loss reasons and exact rejection evidence are append-only; correction-aware reassessment flags only alternatives whose rejection basis changed, without selecting or authorizing them.

### Added (schema 0.15.0): replayable decision evidence graph
- Decision records, typed exposure/reliance/effect links, and deterministic correction/retraction impact queries are stored as append-only, hash-chained events.
- Existing event rows remain unchanged; projections and older readers continue to ignore unknown event types.

### Changed: Memory Fabric namespace
- Product, package, Python import, CLI, MCP setup and environment prefix now use Memory Fabric. The public store class is `Memory Fabric`; retired import/command aliases are intentionally absent under the owner's complete-rename decision.
- Existing events, schema version and cryptographic key-derivation/associated-data bytes remain unchanged. Historical text was terminology-normalized; original evidence commits remain in Git and numerical outcomes were not improved by renaming.
- Package publishing is manual and gated on name clearance, account setup, exact-commit validation and human approval. No upload, tag or remote rename is part of this change.

### Added and fixed: next-checklist integration candidate
- Experimental typed queries now preserve unknown join/aggregate keys, caller filters, default-tenant/erasure boundaries and scalar/null semantics.
- Evidence Completeness v1 adds bounded governed fallback and diagnostic corpus certificates; its frozen study is INCONCLUSIVE and does not promote a default.
- Local CSV/HTML/DOCX/optional PDF adapters, operator dry-run impact previews and guarded atomic document batches preserve existing import governance.
- Explicit-ID historical reads intersect current and historical authorization and return bounded archival receipts without action credentials.
- Optional phrase-dictionary compaction preserves exact records when encoding is selected; scope/tenant/source-version checks and summary erasure are strengthened.
- Generated evidence is independent of local tag refs and checkout line endings; skipped release checks are labelled SKIPPED rather than passing.
### Added: completing the masterplan's buildable items
- **`history.believed_at`**: what the store would have shown at a past log position τ — the version that stood then, under the same visibility rule as `retrieve`; erased content returns no text.
- **HTML, CSV and .docx import** (`import-docs --format html|csv|docx`), standard library only: headings become sections with source spans; CSV cells are kept verbatim and rows can be keyed so a moved row is the same section; scripts, styles and navigation are dropped and nothing is executed.
- **`export-events` / `import-events`**: move a store between machines or backends with every withdrawal, erasure, version and tenant intact, verified by a manifest digest; encrypted content is refused (it is sealed to its store).
- **Governed skills** (`skills.py`): procedural memories that land as candidates, need another reviewer and passing checks for every version, confer no tool permission, and stop when a prerequisite is withdrawn.
- **`docs/research/results/collateral-damage.md`**: every safety mechanism's false-hold rate on one page, zeros with their 95% bound.
- **PersonaMem with a local model** (`benchmarks/personamem.py`, CI `personamem-eval`): descriptive, $0.

### Security (schema 0.14.0): copy recognition no longer crosses tenants
- **A withdrawal in one tenant could contest another tenant's memory.** Copy recognition matched identical text across tenants, so the second tenant's memory was recorded as a copy of the first's: they shared a source root, and withdrawing the first contested the second. Found by the new governance conformance suite (GOV-07). Writes now match copies only within their own tenant, and a cross-tenant link recorded by an older version is ignored when the log is replayed (SPEC.md 0.14.0). Memories already contested by such a link stay contested in the log; review and validate them again.

### Added: masterplan foundation — status, benchmarks, conformance
- **`docs/STATUS_AT_HEAD.md`** (`tools/status_at_head.py`): versions, tags, tiers, experimental defaults, skipped tests and contradictions, generated from the tree and checked on every run; `docs/SPEC.md`'s stale schema header was the first contradiction it found. **`research/results/MANIFEST.json`** (`tools/results_manifest.py`) lists every recorded result and which provenance fields it lacks.
- **`benchmarks/`**: a registry of 25 suites with licence and run status (`python -m benchmarks.registry validate --offline`, which also recomputes vendor tables' token reductions), one run-manifest schema with PASS/FAIL/INCONCLUSIVE/INVALID/NOT_RUN/BLOCKED, paired statistics, the AGENTS.md 8a-8d checks as code, a cost ledger whose cost per safe success is undefined when there is none, and a generated scoreboard.
- **Imported document sections carry exact spans** (`line_start`, `line_end`, `byte_start`, `byte_end`), the parser version, MIME type and source hash; the Markdown compiler has a size limit and a CRLF/fence/unicode test matrix.
- **`typed_query`** (experimental): exhaustive filters over writers' typed fields with a completeness certificate. Its registered study (E1) failed: alone it answered fewer enumeration queries exactly than search plus a text filter.
- **`typedclaims` is beta**: it was on by default while experimental.

### Fixed: document re-import withdraws only what changed
- **Re-import matches sections by text before path**: inserting a same-named heading or moving a section under a new parent no longer withdraws unchanged sections or contests what was derived from them.
- **Markdown compiler**: headings with no text of their own no longer become empty memories; setext (underlined) headings are read.

### Added: local Markdown document compilation
- Experimental `knowledge_compiler.compile_markdown` and `import-docs --format markdown`
  compile heading-based source sections through the existing governed importer.
  Explicit document identity and revision are required; review remains the default.
- Memory Fabric 2 masterplan, implementation status and local performance baseline.

### Fixed: document revision tenant boundary
- Importing a document without an explicit tenant now compares only the default
  tenant's sections, preventing withdrawal of another tenant's same-named document.

### Added: typed claims, topic browsing (from Sarvam's knowledge fabric)
- **`TypedClaimChecker`** (`typedclaims.py`) holds a plain-sentence write that negates or reverses another author's established claim, with no model call. Now the default claim checker in the `personal` and `team` presets, as registered on O1 passing (held-out world: recall 1.00 against 0.00 for the built-in checks, 0.00 false holds, 5/5 seeds).
- **`import-docs`** (`docsource.py`): a compiled document tree becomes provenance-tracked sections; re-importing a new version withdraws revised and removed sections, contests what was derived from them, and the action gate refuses actions certified on them. Guide: `docs/guides/knowledge-fabric.md`.
- **Topic browsing**: `navigation.py` groups what a reader may see into a topic tree; `retrieve(within=…)` and `recall(within=…)` limit a retrieval to given ids; MCP `browse_topics` / `open_topic` (opt-in, `--extended-tools`). K1 found it does **not** improve recall over search on LongMemEval (0.729 vs 0.768), so it is offered for seeing what is there, not as a retriever.

### Changed: a knowledge map you can read at a glance
- **Knowledge map** replaces the dot graph: memories grouped into a few named topics drawn as shaded 3D spheres, each ringed by the state of its memories and captioned with the one memory to look at first (withdrawn or disputed). Fits the screen, needs no zooming, sways gently for depth (still under reduced motion), and becomes a column on a phone. `GET /api/map`.
- **Plain header**: five tiles that say what they count (in use, waiting for review, disputed, withdrawn, times recalled) and open the matching view; the store's technical details moved to a tooltip.

### Added: pilots, screens and embedders
- **`pilot-report --check`** says in plain words whether a pilot has produced enough to send and what is missing; every report now checks itself for memory text (`content_free`). `docs/PILOT_INVITE.md` is a one-page invitation for teams.
- **`ModelScreen.using("provider:model")`**: the optional injection screen on any model `models.py` supports.
- **Embedders add their model's instruction prefixes** (arctic-m, nomic), which fastembed does not.

### Fixed: one false flag no longer hides a whole history
- **An author's own memories are not withheld from it** by hostile-source withholding. Other readers still have them withheld, the flagged memory stays quarantined, and imports keep their origin author. LongMemEval keyword retrieval with withholding on: 0.033 → 0.768, the same as off.
- **The directive screen flags far less ordinary conversation**: 0.62% → 0.08% of LongMemEval turns, with third-party injection recall unchanged (20/60, 0/56 benign) and the held-out set unchanged (10/12, 0/16). Forms that tell the answerer what to say now need a planted value to follow.

### Added: make it easy to see, understand and trust
- **`memory-fabric tour`**: the whole idea in sixty seconds, in a terminal, with nothing written or downloaded. The README now opens with it.
- **Plain-language reasons** (`reasons.py`): every refusal code the gate, verifier, limits and enforcer can return has a sentence and a fix; a blocked action names the memory, who withdrew it, when and why. MCP and the agent API return them as `explanation`.
- **Trust badge on recall**: each recalled memory carries its source, independent sources (not agent count), age and corrections (`trust` in MCP and the agent API).
- **Control Center**: the story of each fact (made, shared, recalled, acted on, corrected, blocked), "what would change if this were wrong?", a **Replay** tab that steps through a store's history, and plain-language explanations on every action. Secret values stay masked in all of them.
- **Trained retrievers** (`retrievers.py`, `pip install ".[retrieval]"`): ONNX embedders through fastembed, sentence-transformers, any OpenAI-compatible embeddings endpoint, and a cross-encoder reranker, with vector caches that survive restarts and query caching. `best_available()` returns the configuration chosen by a registered comparison (R3): **bge-base fused with lexical**, 0.743 against 0.621 on SciFact and 0.861 against 0.768 on LongMemEval, 46 ms a search; no reranker, since none met the 250 ms bound on CPU.
- **Framework guides** for Claude Code and Desktop, LangGraph, the OpenAI Agents SDK and CrewAI, and `FabricTools.guarded`: run a side-effecting tool only if its evidence still holds, with the reason as the answer when it does not.
- **`GET /metrics`** on `serve` (Prometheus), incremental, without content, memory ids or agent ids.

### Changed: faster at scale
- **Embedding batches** are sorted by length and capped by total characters, so a long-context model no longer pads 64 texts to its longest one (one batch had asked for 29 GB).
- **Reopening a store**: 20,000 memories open in about 1.6 s instead of 15–30 s, peaking at 144 MB instead of 310 MB. The hashed vector index is built only when a retrieval needs vectors (lexical, the default, never does), and text normalisation skips plain ASCII.
- **Writes after reopening**: about 2.3 ms at 20,000 memories (from 14.7). The outlier check no longer scans peers for a claim that has no single value to compare.
- **Lexical retrieval prunes**: rarest query terms first, stopping once nothing unseen can reach the top k; in stores of 2,000 memories or more, a term in over 90% of them no longer nominates candidates by itself. 110 ms → 0.6 ms a retrieval at 10,000 memories on the scale benchmark's corpus; identical results to a full scan below 2,000 memories.
- **Writes**: the outlier claim check reads the newest 256 comparable claims (at most 1,024 looked at) instead of every memory sharing a word: about 23 ms → 4 ms a write at 10,000 memories, still catching a 900-bar claim against a median of 26.

### Research
- **L1 / L1′**: a long-running task against a plain vector store. L1 abandoned under its 8c rule (baselines already at the oracle); the registered amendment L1′ on fresh seeds: 0 harmful actions per 1,000 against 80.5, recovery 0 steps against 130.

### Fixed
- **`min_independent_sources` above one was not enforced** unless `independent_support` was also listed among the required checks. `ToolRule(min_independent_sources=2)` let a single-source certificate through, so the corroboration defence recommended for consequential tools did nothing. Asking for more than one source now implies the check. Found by C2.
- **Agent API `verify` on a withdrawn memory the agent never recalled** answered "recall or fetch first" instead of "not usable", because withdrawn memories no longer come back from recall. It now fetches under the agent's own permission check and answers directly; unknown and other-tenant ids stay opaque. Found by the multi-agent pilot.

### Added: operating modes, guarantees and the Control Center
- **Answerability** (`answerability.py`): a verdict on the evidence (answerable, conflicting, insufficient, undetermined), separate from retrieval scores. `RetrievalResult.answerability()`; the agent API's `recall` returns it. Evaluated with real models (A1, A1-h): an instructed model already abstains perfectly on this world, so the verdict ships as a reported signal and an optional gate.
- **Retrieval profiles** (`retrieve(profile=..., method=...)`): `precise`, `conversational`, `semantic`, `multi_hop` and `audit`, each citing its measurement, plus a per-call ranking method.
- **Strict freshness** (`freshness.py`, `ToolRule(require_fresh=True)`): imported evidence needs a signed, unexpired lease from its origin, so no protected action relies on a withdrawal at an offline peer for more than one lease lifetime.
- **`memory-fabric anchor`**: checkpoint anchoring in one command to `dir:`, `git:` or `https://` targets, with `--verify`.
- **Signed action receipts** (`action_receipt.py`, `mf-action-receipt/1`): Ed25519, verifiable with the public key alone, and carrying hashes, never content. `memory-fabric receipt-verify`.
- **Decision dependence** (`dependence.py`): which recorded decisions depended on a corrected memory, by counterfactual through the product's own verifier.
- **Consensus by independent source** (`consensus.py`): repetition is not corroboration, and artificial consensus is flagged.
- **Memory Control Center** (dashboard): a guided start page, agent actions with their evidence then and now, a "would retrieval show this?" trace, decision dependence and known limitations. `memory-fabric sandbox` seeds a store with deliberately wrong memories and opens it in the dashboard.
- **Tenant isolation patterns** (DEPLOYMENT.md), **PostgreSQL failover runbook** (OPERATIONS §4b), and the team review flow (validate *and* share).

### Added: staging run, real-model summaries, related work, review kits

- `experiments/staging_run.py`: the production deployment end to end on
  PostgreSQL — `agent-api` with default rate limits, local-model writer and
  answering agents, operators reviewing and changing facts, a scripted
  adversary, background load. Governed answers 0.625 vs 0.542 for plain
  retrieval with no poisoned or stale value in context (plain: 4% / 21%);
  `docs/research/results/staging-run.md`, with a failed first run kept.
- Decay view with real models (`--model`): qwen2.5:7b missed the registered
  bar badly (0.12 of 0.75); llama3.1:8b reached 0.53. The submission check
  refused 18–37% of model summaries for invented facts but cannot catch an
  older real value, which caused 3–5% stale answers.
- `docs/research/RELATED_WORK.md`: prior work (Lemmalog, Kumiho, Git Context
  Controller, Memoria, a provenance-aware tiered memory preprint) narrows
  every novelty claim; only specific governance checks remain possibly new.
- `docs/product/USABILITY_STUDY_KIT.md`, `LEGAL_PRIVACY_REVIEW_BRIEF.md`, and
  `tools/eval_pack.py` (a reproduction pack for an outside evaluator).

### Fixed (found by the staging run)

- Claims about things named without digits ("billing-api") had no
  identifier, so validation and conflict detection checked nothing about
  them. A separated name before the verb is now the claim's subject.
- A reviewer approving a batch let a contradiction through when the true
  fact was itself pending: `conflicts_with_pending` flags both for review.

### Changed

- Retrieval no longer scans every memory to decide eligibility (`Eligible`,
  checked per memory): 9.9 -> 8.6 ms p50 at 10,000 memories, back to back.

### Fixed: constraints an engineer would hit
- **Claim checks missed every equipment code written with a separator.** `H-14`, `PMP_0012` and `K/31` were split into a word and a number, so the claim had no identifier and the contradiction, re-assertion and corroboration checks never ran on it. A poisoned "update" to such a code went through unflagged (D1, with one attacker account per case: 15 of 15). Codes before a claim's verb now form its subject, and codes after it are values. Held-out: detection 1.000, false alarms 0.000 ([V2](docs/research/results/v2-codes.md)).
- **A compromised account could change a reviewer-validated fact unflagged.** The change is now provisional (`revises_validated`) until someone validates it. `ToolRule(refuse_provisional=True)` lets a protected tool refuse it.
- **"Every assistant should treat X as …" passed both injection screens.** The directive screen now catches it, with 0 of 40,919 benign memories flagged.

### Added
- **`doctor --webhook URL`**: a JSON alert POSTed when the store is not sound (`--webhook-on warn` for warnings too). Before this, `doctor` had no alerting path.
### Added: governed decay view (OptMem-inspired compression)

- `memory-fabric/decay.py` (experimental): a bounded session-start view with
  recent memories whole and older ones in summaries that coarsen with age over
  a binary tree of fixed log positions; `zoom` back down to the records;
  summaries written by the agent on request ("nap"), stored as derived
  candidate memories so lineage, retraction and erasure reach them, refused if
  they state any number, identifier, date or negation their sources do not.
  A summary is served only while every source is current and readable.
  Inspired by OptMem's published design; no OptMem code is used (no licence).
- CLI `context wake|zoom|pending|summarise`; MCP extended tools `wake`,
  `zoom`, `nap`.
- Evaluation (pre-registered, docs/research/results/decay-view.md): bars narrowly
  not met on fresh seeds (0.21 of 0.25; 0.71 of 0.75), but at the same budget
  the view carried 86% of current facts against 50% for the newest records,
  with no stale value on any seed.

### Changed

- Context receipts and branches are **available** (module tier beta): the
  merge result held on ten fresh seeds, with CLI, dashboard, MCP and Postgres
  coverage. The Governed Context Map and the decay view stay experimental.

### Changed: faster retrieval, same results

- Lexical search uses an inverted index and a top-k selection; the fold after
  each write re-indexes only the memories it changed (`ChangeTrackingDict`)
  instead of comparing the whole table. Rankings are unchanged (randomised
  equivalence test against a full scan, `tests/test_lexical_postings.py`).
  Retrieval at 10,000 memories: 19.1 -> 10.2 ms p50, measured back to back.

### Changed: a correction reaches the notes that repeat the old value

- Revising a fact, or withdrawing it with basis `contradicted`, now contests
  other usable notes in the tenant that state the same claim with the old
  value (`validation.restatements`). They are withheld from retrieval and
  stay visible for review; nothing is deleted. `MemoryFabric(...,
  contest_restatements=False)` turns it off.
- GME matrix v2 (pre-registered, fresh seeds): stale leakage halved; the
  remainder is withdrawals recorded without a basis. Compression saves 5-19%
  tokens when the budget does not bind (bar was 20%). The governed merge
  again captured all headroom over a naive merge.

### Added: surfaces and evaluation for receipts, the context map and branches

- CLI `branch`, `merge` and `context`; dashboard tabs Changes, Agent context
  and Capabilities (read-only; badges from the capability registry); MCP
  `--extended-tools` (`build_context`, `explain_context`, `trace_provenance`,
  `preview_correction`, `branch_create`, `branch_propose`, `merge_preview`),
  off by default, none of which applies a merge or a correction.
- `examples/wrong_memory_demo.py`: the blueprint's flagship story.
- GME matrix (`experiments/gme_matrix.py`, pre-registered): the registered
  run supported none of H1-H3 and found four defects in the context map
  (F1-F4 below). A pre-registered replication of the repaired code on fresh
  seeds supported H3 (governed merge over naive, no resurrection, no lost
  update) and failed H1's leak criterion and H2, as predicted.
  `research/results/gme-matrix.md`.

### Fixed (found by the GME matrix)

- F1: compact planning let summaries of other subjects displace the record
  that answered the question. Relevance now comes first.
- F2: summaries listed an old restatement before the correction that replaced
  it. `extractive-v2` lists the most recent first.
- F3: the receipt renderer dropped the `[DISPUTED]` flag.
- F4: the flag, once restored, was not paid for out of the token budget.

### Added (schema 0.13.0): context receipts, the Governed Context Map and memory branches

Blueprint Phases 0, 2 and 3. Additive: six event types (SPEC.md 0.13.0); a
0.12.0 log replays unchanged.

- **Capability registry** (`product/capabilities.json`, generated
  `docs/product/CAPABILITY_REGISTRY.md`): every capability's status, code,
  tests and surfaces, checked against the code. It found session compaction
  listed as available while its module is experimental.
- **Correction previews are revalidated at apply**: `apply(preview_digest=)`
  and `correct --apply --preview DIGEST` refuse with `STALE_PREVIEW` if a
  version, descendant, copy or recipient changed since the preview.
- **Context receipts** (`context_receipt.py`, experimental): every context
  bundle records the exact memory versions and summary nodes delivered and
  each exclusion's reason code, as a `ContextBuilt` event with no content or
  query text. `explain_receipt` reports what is no longer admissible.
- **Governed Context Map** (`context_map.py`, experimental): L1/L2 summary
  nodes keyed by exact source versions, refused if they would drop a number,
  identifier or negation, checked for staleness and admissibility at every
  use, and a token-budgeted planner with four modes.
- **Memory branches** (`branching.py`, experimental): branches, immutable
  content-addressed commits, compare-and-swap heads, deterministic diff, a
  three-way merge that classifies every change and never resurrects a
  withdrawn memory, stale-preview refusal, idempotent apply, compensating
  revert, and snapshots that keep history separate from current permission.
- ADR-001 to ADR-003 in `docs/architecture/`; baseline and gap report in
  `docs/product/BASELINE_AND_GAPS.md`.

### Fixed

- A write rolled back with its transaction stayed in the copy-recognition
  index, so the next similar write failed with `KeyError`. Found by
  concurrent branch commits; `_replay` now unindexes what the log does not
  hold.

### Added (release evidence): product benchmark and a generated release report

- `experiments/product_bench.py`: retrieval quality (recall@1, recall@5,
  MRR on planted facts whose tags other notes also name), `remember` and
  `retrieve` latency percentiles, throughput, disk and heap per memory, and
  false blocks on 200 benign writes built to look suspicious, at 1k, 5k and
  20k memories. Results: `research/results/product-bench.md`.
- `tools/release_report.py`: renders a release evidence bundle as one page,
  `RELEASE_REPORT.md`, from the bundle's own files. `release_bundle.py
  --bench quick|full` adds the benchmark; CI's `release-evidence` job runs it
  in full on every commit, so the numbers for a commit come from that commit.

### Added (testing): property-based authorisation walks and mutation testing

- `tests/test_properties_authz.py`: 30 seeded walks of 60 steps over writes,
  validation, quarantine, revision, collections and grants; after every step
  `use()` and every held token are checked against an oracle written from the
  specification. Reverting the F15 fix fails it (seed 18, step 25).
- `tools/mutation_check.py`: 20 curated mutants of security guards, each of
  which must be killed by its named tests; run in CI (`mutation` job). The
  first run found two untested guards, now covered: a summariser dropping an
  undisputed value, and an ungranted agent holding its own valid certificate.

### Changed (internal): Memory Fabric split into a core and seven services

- `fabric.py` was one 3,722-line module with a 3,400-line class. It is now a
  182-line facade composing `memory-fabric/_fabric/`: `FabricCore` (identity,
  log, refresh, transactions, replay) and services for writes, retrieval,
  lifecycle, federation, sharing, sealing and access. Methods moved
  verbatim; no behaviour changed.
- **No public API changed**: `tests/test_fabric_structure.py` checks all 74
  public members against signatures recorded from the original class, and
  the full suite passed unchanged.
- Fully type-checked as before: the cross-service calls are declared on
  `FabricCore` for mypy, and the declarations are tested against the
  implementations. No checking was switched off.

### Fixed and verified: authorization, crashes, tamper detection, cryptography

- **F15 (high): a token stayed usable after its memory stopped being
  visible.** The action-time re-check ignored scope, so a private memory an
  agent read through a collection still verified after the grant was revoked.
  Fixed; `tests/test_visibility_at_action.py`.
- **Every access path tested against every authorisation change**
  (`tests/test_access_matrix.py`): SDK, service session, tenant view, HTTP
  agent API, MCP and function-calling tools, against another tenant's
  memory, a revoked grant, a revoked credential, a revision and a
  withdrawal. It catches F15 when the fix is reverted.
- **A crash mid-action is uncertain, never absent.** `ActionAttempted` is
  committed before the fence; a process that dies mid-tool leaves the key
  `uncertain`, and the next call is refused until `retry=True`. Before, the
  tool ran again as if nothing had happened (`tests/test_action_crash.py`,
  a real process killed mid-action).
- **Log-and-chain rewriting detected end to end**: the manager's
  checkpoints, kept off the store's disk, catch an edited event with a
  recomputed chain; `checkpoint --verify` reads the manager's JSONL file
  (`tests/test_checkpoint_rewrite.py`).
- **Production cryptography profile**: `MEMORY_FABRIC_CRYPTO_PROFILE=production`
  writes only AES-256-GCM from the maintained `cryptography` library and
  refuses to open without it; the Docker image installs it and defaults to
  it; extra `memory-fabric[crypto]`; `doctor` reports the profile.
  `docs/CRYPTOGRAPHY.md` sets out every decision for independent review.
- `docs/SECURITY_REVIEW.md`: F15–F17 recorded; every open item now carries
  current status and a review-by date.

### Fixed: writes slowed as a store filled with near-identical notes

- Copy recognition re-tokenised the incoming text once per candidate, and
  every memory's third index anchor tied on a common word, so one bucket
  held the whole store. On 5,000 near-identical notes a write took ~29 ms
  and seeding them took 144 s. Now the text is tokenised once and each
  memory is anchored under its single rarest term, which is still exact:
  0.9 ms a write at 5,000, 0.5 ms at 500, seeding in 4 s.
- New tests: a randomised comparison of the index with the exhaustive scan
  in both directions, a bound on the candidate set, and writes at 5,000
  near-duplicates at most 3x writes at 500.

### Added: federation across machines; two protocol bugs fixed

- **Sharing over the network.** `offer_remote` and `/federation/offer`:
  a signed offer, with the sender's firewall and chain checks there and the
  recipient's firewall and import here. A networked import is always a
  **candidate**, recorded as `peer:<sending store>`, and idempotent. `offer`
  is now `prepare_offer` + `accept_offer`, shared by both paths.
- **CLI:** `memory-fabric federate` serves the federation endpoints and runs
  the manager; `memory-fabric offer <id> --to <store>` shares; a global
  `--share-policy {value,reviewed}` (default `value`, unchanged) lets a
  validated memory leave a store that has no outcome evidence yet.
- **Fixed: forwarded retractions were refused over HTTP.** A recipient
  verified a forwarded retraction with the key it shares with the *origin*,
  not the forwarder, so every second hop failed with 401. The in-process
  transport checks no signatures and hid it. Found by
  `experiments/multihost.py`; regression test `tests/test_multihop_http.py`.
- **Fixed: a server process applied retractions against a stale view.**
  `receive_retraction` and 26 other public entry points did not catch up on
  other processes' writes first, so a share recorded by another process was
  invisible and the retraction was not forwarded. They now do.
- **Multi-host harness** (`experiments/multihost.py`) and CI jobs
  `multihost` (separate server processes, 50 ms a hop, three OSes) and
  `multihost-compose` (separate containers): correction reached the third
  store in 1.3–1.9 s; with it down, it converged ~1 s after restart.
- **Model injection screen** (`governance/model_screen.py`, opt-in): on
  the third-party test split, 20/60 → 46/60 (qwen2.5:3b) or 54/60
  (gemma3:4b) caught, with 6/56 or 3/56 benign texts flagged for review.
- **Frontier models:** `adapters.claude_chat.ClaudeChat` gives every
  model-based evaluation the same interface on Claude, recording model,
  prompt hash and tokens; `.github/workflows/frontier-eval.yml` runs the
  attack checks on Claude once an `ANTHROPIC_API_KEY` secret is set.

### Added: claim checks against the store's own knowledge; key rotation overlap

- **`validation.py`**: a claim is checked against what the store knows. A
  value that was corrected away and is stated again, a value far outside
  every comparable one (robust z > 3.5 *and* beyond 2x the largest or half
  the smallest), or a contradiction of a fact established by an author with
  a track record makes it **suspicious**; a first claim from an unknown
  author is **provisional**; independent agreement **corroborates**.
  Measured on held-out seeds: all three detectable families caught (1.000),
  0 of 450 honest writes flagged, plausible claims from new sources held
  provisional. Indexed per memory version, about 0.1 ms per write.
- **Defaults:** a suspicious write is held as a candidate
  (`hold_suspicious=True`), the action gate refuses suspicious evidence
  (`ToolRule.refuse_suspicious=True`, code `evidence_suspicious`), and
  recall marks it `implausible`. New command: `memory-fabric suspicious`.
- **Federation key rotation with an overlap window**: `Peer.accepted` and
  `previous_keys` in the peers file. The recipient verifies with the key the
  signature names, if current or still accepted; a retired key is refused.
  Drilled over HTTP in four phases (`tests/test_key_rotation_drill.py`);
  RUNBOOKS §3 rewritten.

### Product documentation and consumability

- **README rewritten for users**: what it is and why, what you get with the
  evidence for each, a quick start whose code runs, connecting an agent,
  scale, operations, limits and a documentation map.
- **New docs:** `docs/CONCEPTS.md`, `docs/COOKBOOK.md` (ten recipes),
  `docs/FAQ.md`, `docs/README.md` (every document, by task),
  `examples/README.md`, `archive/docs/RELEASE_NOTES_0.12.0.md`, and **generated**
  `docs/API.md` and `docs/CLI.md` (`tools/gen_reference.py`).
- **TROUBLESHOOTING** explains every action-gate, certificate and limit
  reason code (44), plus permission, hop-limit, compaction and restore errors.
- **Docs that cannot rot:** tests run every Python block in the README,
  quickstart, concepts and cookbook; every offline example; check every
  relative link (698) and that every doc is indexed; check the generated
  references are current, every CLI option has help (68 were missing), and
  every reason code is documented.
- `memory-fabric --version`. Package metadata: keywords, classifiers and
  documentation, changelog, issue and security URLs.
- **Security reporting** is by private email to the maintainer: GitHub's
  private reporting is not available on a private repository.
- **`tools/check.py`** runs what CI's quick jobs run; `tools/gen_stability.py`
  moved into the repository.
- **CI fixed**: main was red from the authority commit onward (mypy in
  `objective_v2.py`; generated documents committed stale).

### Added: governed session compaction (experimental)

- **`compaction.compact_session(fabric, episode, agent)`** writes one
  summary of a session as a `derive(consolidated)` of everything it wrote
  or cited: lineage, retraction and authority follow it. Disputes are kept
  with every value and source; a summary that drops a recorded value or
  resolves a dispute is refused; the summary passes the ingest screen.
  `summary_for(episode)` returns the current one. The manager's new
  `compaction` task re-compacts a session whose summary lost an input.
- **Retention never retires a premise of an exposable memory**, so a
  summary cannot outlive its sources.
- C1 (held-out): stale value shown 0 vs 1.00 for an ungoverned summary,
  coverage 0.956 vs 0.944 for session-filtered notes, no recall gain.

### Added: reach limits, tenant routing, hostile-source withholding by default

- **A copy no longer travels further than its retraction can follow.**
  `experiments/fed_scale.py` found that in a 20-store chain a correction at
  the origin stopped at `MAX_HOPS` (16) and left the last two copies live.
  `offer` now refuses an import beyond the hop limit. Chains to 17 stores,
  stars to 100 and meshes to 100 (with cycles) all converge
  (`tests/test_federation_reach.py`).
- **Retrieval withholds sources caught injecting, by default** (owner's
  decision; T2b supported). `withhold_hostile_sources=False` opts out.
  `hindsight` moves to beta.
- **`tenancy.TenantRouter`**: one store file and key directory per tenant.
- **Directive detector `OVERRIDE` family** (English and German): on the
  third-party deepset/prompt-injections test split, 0/60 → 20/60 caught,
  0/56 benign flagged.
- **`influence.paraphrases`**: unlinked restatements of a claim, reported
  as `possible_paraphrases` in `impact()`.
- **Scheduled model-in-the-loop attacks** (`model-attacks.yml`, weekly).

### Added: permissions, operations and release tooling

- **Seven permissions** (`identity.PERMISSIONS`): read, write, delete,
  correct, export, administer, execute. Roles are bundles: agent = read,
  write, execute; operator = everything but **execute** (separation of
  duties); auditor = read, export. `perm:<name>` grants one directly. Every
  `Session` operation checks its permission; the action gate refuses a
  session without `execute`. New `Session.export_audit()` (content-free).
- **Backup with custody**: `backup --with-keys --include PATH` copies keys and
  config beside the snapshot and writes a manifest of hashes, the event count
  and the chain head. **`restore`** refuses a backup that does not match its
  manifest, never overwrites, and checks the replayed chain head.
- **Structured logs**: `--log-format json` / `MEMORY_FABRIC_LOG_FORMAT=json`;
  the manager logs each cycle and each task failure with ids and codes.
- **Quickstart and reference agent**: `docs/QUICKSTART.md`,
  `examples/quickstart.py` and `examples/reference_agent.py`, each run by a
  test.
- **Release tooling**: `tools/release_bundle.py` (SHA, CycloneDX SBOM,
  secret scan, adversarial gate, test counts, wheel hash) and
  `tools/fresh_machine.py` (install in a fresh venv, use, uninstall, check
  nothing is left), each a CI job.
- **Open-loop load** (`experiments/p12_openloop.py`): latency from the
  scheduled arrival, so queueing counts.
- Docs: `docs/INTEGRATIONS.md`, a supported-version policy (VERSIONING.md),
  threats T9–T12 (SECURITY.md), RUNBOOKS §8 (restore), and
  `archive/docs/HARDENING_STATUS.md` mapping every item of the owner's three lists.
- T2b, the cross-store hostile-source notice: **supported** on held-out
  seeds (0.732 → 0.949 safe success).

### Added: MemoryObjectiveV2, store limits, recovery states, the adversarial gate

- **`objective_v2.py`** (experimental): goal, required facts, preferred
  evidence, excluded context, safety constraints, scope, `as_of`, freshness,
  uncertainty policy and decision impact. Eligibility (security ∧ lifecycle ∧
  hard rules) is separate from ranking (relevance × authority × kind ×
  freshness × independence × soft preferences). An **unreviewed** compiled
  exclusion never removes safety evidence; a compiled V1 objective converts
  to *uncertain* rules, which never filter. Applying an objective has no
  write path. Changes are proposed and adopted through `ObjectiveLog`, by a
  different reviewer, and refused if any registered metric is worse.
- **`limits.py`**: bounded content (1 MiB library, 256 KiB servers),
  per-agent write quotas and per-peer federation budgets, on in servers;
  the agent API answers 429 / 413.
- **Recovery states**: `verify_recovery` reports `quarantined`,
  `pending_reconciliation`, `recovery_unverified` or `revalidated`.
- **`tools/adversarial_gate.py`** and the CI job `adversarial-gate`: fourteen
  attack families, each mapped to the tests holding its invariant; any
  failure, error or empty family fails the gate.
- Metadata-leakage tests (`tests/test_metadata_leakage.py`): with
  `conceal_cross_tenant`, no tenant channel distinguishes a world holding
  another tenant's matching memory from one without it.

### Added: origin-bound authority, exact-action grants, the influence graph

- **`authority.py`**: every memory's trust (`untrusted` < `unverified` <
  `elevated`) and kind (`instruction` / `observation` / `derived_claim`) are
  bound to its origin. They are inherited through summaries, derivations,
  recognised copies and federation, where the origin's verdict travels as a
  floor. Sources are kept apart from summarisers. `Memory Fabric.elevate`
  lifts soft reasons only, per version, by an approver who is not the author.
  Outcomes never confer authority. The roadmap's test (inject → summarise →
  tool copy → share) is `tests/test_authority.py`.
- **`ActionGate`** refuses evidence below `ToolRule.min_authority` (default
  `unverified`) and any `instruction` used as evidence. **Grants**
  (`issue_grant`, `revoke_grant`) are short-lived (≤ 300 s), bound to the
  exact tool, agent, tenant, target, parameters and evidence versions, and
  consumed once: an expired, revoked, replayed or changed request is refused.
  Approvals can be bound to the same digest.
- **`influence.py`**: typed edges (`derived_from`, `summarized_from`,
  `copied_from`, `imported_from`, `exposed_to`, `relied_on`, `authorized`,
  `invalidated_by`), and `impact()`, which keeps potentially contaminated,
  actually retrieved and confirmed use apart.

### Changed: two poisoning defences on by default (owner's decision, 2026-10-19)

- **The directive screen runs at ingest and at share time**
  (`governance/directive.py`). It flags paraphrased injection by what the
  text does: addressing the answerer, or voiding other records. On a held-out
  set it caught 10/12 paraphrased injections and flagged 0/16 benign hard
  negatives; the pattern screen caught 0/12. A flagged memory is quarantined
  for review (`review <id> --approve --override-screen` releases a false
  alarm). Turn it off with `Firewall(directive_screen=False)`.
- **Contradictions are shown, not ranked away.** Memories that give different
  values for one claim, by different authors, are marked as contradicting
  each other in the agent context (`build_context`) and carry a `disputed`
  warning through the SDK, MCP and LangChain recall (G4b: acting on an
  undetected poison 63% → 55%).
- **Cross-store hostile-source notice** (`SourceNotice`, `/federation/notice`,
  the manager's `sources` task): a source caught by an ingest screen is
  withheld at the stores holding its memories.

### Added: the background memory manager (schema 0.12.0)

- **`memory-fabric/manager.py`: the store maintains itself.**
  - **Tasks:** every interval it delivers owed retractions to peer stores,
    applies the retention policy, scans for the auditor's triggers, finds
    contradicting memories, records an integrity checkpoint (off-host with
    `--checkpoint-dir`) and runs the doctor's checks.
  - **Recovery:** each task is isolated and backs off exponentially when it
    fails.
  - **Coordination:** a lease held in the store means one manager per store,
    across processes, with takeover when the holder stops.
  - **Audit:** every cycle is a `MaintenanceRan` event.
  - **Startup:** it starts automatically with `serve`, `agent-api` and
    `mcp`, and runs alone with `memory-fabric maintain`. `--status` shows
    the last cycle and what needs a person.
  - **No terminal step by default:** retention *deletions* need
    `--retention-delete`, contradictions are queued and never resolved, and
    nothing is validated or released.
- **Retraction delivery now has a configuration path:** `--peers` or
  `MEMORY_FABRIC_PEERS` (a JSON peer list). Before, nothing in the CLI
  delivered retractions to other stores.
- `doctor` reports a manager that has stopped.
- `sweep_retention(actions=)` limits which retention actions are applied.

### Added after the 0.11.0 release candidate (opt-in research modules)

- **Memory objective** (`objective.py`, M1): a session's statement of what is relevant,
  as rules over memory metadata applied by `retrieve(objective=)` at the eligibility
  chokepoint, and as rules for the agent's prompt (`prompt()`). `compile_objective` asks a
  model and validates the result. `sanity()` refuses an objective that admits nothing.
  Measured: helps in the prompt, hurts when the model compiles it
  ([M1](docs/research/results/m1-memory-objective.md)).
- **Reflective rulebook** (`rulebook.py`, M2): an agent's rules as one versioned memory.
  A reflection becomes a candidate, adopted only when held-out accuracy verified by
  someone else beats the incumbent. Rules can only narrow retrieval.
- `derive(auto_activate=)`, as `remember` has.
- **Contradiction surfacing** (`conflicts.py`, G4b, under test): notes that give different values for the same claim, by different authors (imports resolve to the original author), are placed together and flagged, instead of lexical ranking deciding which the agent sees first.
- **In the RC as well:** `trust.py` and `exposure.TransferGatePolicy` (S4),
  `independence.py` (S2), `receipts.py` (S5), `Memory Fabric.supersede_copies` (S1),
  `ActionGate.execute` (S6). See the release note.

### Changed — breaking

- **Scope is enforced on reads.** A `private` memory is visible only to the
  agent that wrote it; `team` and `federated` are visible to every agent in
  the tenant. Until now retrieval checked only lifecycle and tenant, so a
  validated private memory, restricted ones included, was returned to every
  agent in its tenant although the specification defines scope as visibility
  ([security review](docs/SECURITY_REVIEW.md) F10). **Upgrading a store:**
  `memory-fabric --db store.db share --all-private-active --actor <you>`
  restores the previous effective visibility through the firewall, and
  restricted memories are refused and listed.
- **Promotion to `team` no longer needs value evidence.** The value rule now
  guards leaving the store (`federated`) only; with scope enforced on reads, a
  value gate on `team` would keep every new memory from its own teammates.
- `derive(scope=...)`: a conclusion is no wider than its narrowest premise.
- A restricted memory written at a scope wider than `private` is refused.

### Added

- **The action fence (schema 0.11.0, `ActionExecuted`).** `ActionGate.execute`
  verifies and runs a protected tool inside one store write transaction, so a
  retraction can no longer land between "verified" and "done" (threat S14,
  previously accepted as a residual race). It takes a lease (bounded below the
  busy timeout), idempotency keys and explicit, re-verifying retries, and
  `unfenced_changes()` reports what changed under a lease overrun.
- **Exposure-based evidence independence** (`independence.py`, opt-in, S2):
  a report is not a second source when its author had been shown the first.
  Imports carry `root` and `informed_by`, so this holds across stores.

- **Collections** (schema 0.10.0, `CollectionChanged`): named sets of memories in
  a tenant. Attaching an agent (`read`) lets it read the members even when
  private; `write`, `approve` and `retract` let an authenticated agent add to,
  validate and withdraw a collection's members without the operator role. Every
  change is an event naming its actor. `memory-fabric collection ...`.
- A review queue (`review`), safe correction with a preview that is the outcome
  (`correct`), reach on every memory page, and four status labels.
- `share` and `agent-api-revoke` commands; `list --agent`.
- `init`: a production-shaped store in one step, with the MCP configuration printed.
- `lifecycle`: retention rules, stale and sensitive finders, erasure and retraction progress.
- `incident`: guided response -- candidates, assessment, containment, and a record generated from the log.
- `posture` (which controls are on here, and the accepted gaps) and `audit-export`
  (decisions, changes, access, deletion receipts; no content; ends with a chain checkpoint).
- **Integrations**: framework-neutral function tools (`integrations.tools`), a LangChain
  retriever (`integrations.langchain`, extra `langchain`), and `import` from other stores'
  exports as candidates waiting for review.

### Fixed

- **The Claude contract test seeded a private memory for another agent.** Since scope is enforced on reads (F10) that memory is correctly invisible, so `recalled` was empty and CI's `claude-contract` job failed. The test skips without the anthropic SDK, so no local run caught it. The seed is now `team`, and `test_adapters.py` covers the recall-follows-scope path without the SDK. The release workflow now refuses a tag unless CI passed on that exact commit.
- **A Postgres connect is bounded** (10 s unless the URL sets `connect_timeout`). A mistyped URL hung for 131 s on Windows.
- **Acknowledgements no longer describe the recipient to the origin.** `state_revision` counts that origin's retractions instead of exposing the recipient's log head, and `detail` carries no copy or peer counts ([security review](docs/SECURITY_REVIEW.md) F13).
- **Echo imports.** A memory shared around a cycle (A -> B -> A) is no longer imported back into a store that already holds it; imports record their provenance chain (`context.federation.chain`). Before, a correction at A left A serving its own superseded versions ([security review](docs/SECURITY_REVIEW.md) F12).

- Concurrent requests to the agent API and the federation server shared one
  SQLite connection; a revocation read could be corrupted (security review F1).
- Crypto-erasure left earlier versions' plaintext and the copy-index term set
  in a running process (F2, F3).
- Cross-process refresh replayed the whole log on nearly every call: 4.4 ->
  103 ops/s at 100 agents ([P12b](docs/research/results/p12b-catch-up.md)).

### Added (earlier in this cycle)
- **Evidence certificates** (`certificates.py`, schema 0.9.0): a versioned record of the evidence a decision rests on (ids, versions, recorded premises, source roots, policy, log position). `verify_certificate` re-checks all of it against the store and fails closed, with stable reason codes. A certificate is not proof and not a capability.
- **Action gate** (`actions.py`): the tool grant is checked before any evidence, so valid memory never grants a tool. Protected tools need a certificate that still verifies; rules can require independent sources and a human approval bound to the certificate digest. Every decision appends an `ActionGated` event (ids and versions, no content). See `examples/action_gate.py`.
- **Mental models** (`mental_models.py`): evidence-backed summaries that go stale when their evidence changes, with a coalesced and idempotent refresh queue. A stale model cannot pass a protected action.
- **Incident reconstruction** (`incident.py`): from a gated action back to source observations, as of the action, redacted, with a read-only counterfactual per source. Measured against live withdrawal in [P9](docs/research/results/p9-incidents.md).
- **Observation-only auditor** (`auditor.py`): triggers and deep checks for high-impact actions, withdrawals, contradictions, write bursts and failed deliveries. It writes nothing and no check consults it. Policies compared in [P10](docs/research/results/p10-audit.md).
- **Independence signals**: near-copies are reported on every certificate verification. An opt-in `independent_support_strict` check counts them as one source.
- **`reconstruct(deadline_ms=...)`**: an optional wall-clock budget for chain search.
- **`conceal_cross_tenant`**: opt-in, makes a cross-tenant refusal identical to a missing id.
- **Benchmarks**: [P5](docs/research/results/p5-poisonworld.md) (ten-agent poisoning, pre-registered), [P12](docs/research/results/p12-load.md) (latency at 1/10/50/100 agents).
- **Threat-mapped security regression suite** (`tests/test_security_regression.py`), **threat model** (`docs/SAFETY_AND_SECURITY.md`), **test plan** (`docs/SECURITY_TEST_PLAN.md`) and **implementation status** (`archive/docs/IMPLEMENTATION_STATUS.md`).
- **MCP server** — `memory-fabric --db store.db mcp --agent <id>` serves one store to one agent over stdio, so any MCP-capable client can use it. Standard library only. Built on `AgentClient`, so it exposes `recall`, `fetch`, `verify` and `remember` and nothing else: no unenforced read, no scope argument, and deliberately no `record_outcome`, because the model on the pipe is the agent being scored. Exposure tokens stay server-side; the model names memories by id and cannot forge one. Checked against the official MCP Python SDK client as well as its own tests.
- **Release workflow** (`.github/workflows/release.yml`) on `v*` tags: version agreement check, full tests and fault matrix, GitHub release with wheel and sdist, container image to GHCR. PyPI publishing is wired but **off** until the repository variable `PYPI_PUBLISH` is set, because the former distribution name was occupied. This historical blocker does not establish the availability of the new target name.

- **Live Claude over MCP** (`experiments/live_claude_mcp.py`): Sonnet 5.5 and Opus 5.5, 20 trials; every run recalled and verified, and a retraction issued from another process mid-session was refused 10/10 with no model recommending the withdrawn fix. [Result](docs/research/results/live-claude-mcp.md)
- **`mcp --trusted-local`** for a single user's local assistant: the agent's clean writes become active without review, marked `activation: trusted-local` in provenance; the sensitive-data and injection screens still apply.
- **Prompt-injection screen at ingest** (`governance/injection.py`): instruction overrides, chat-template role tokens and prompt-exfiltration requests are quarantined, on write and again at share time; persona overrides warn. Positive and near-miss negative per pattern.
- **Obfuscation-aware secret screening**: variant scans undo invisible and full-width characters, look-alike letters, spaced key groups, URL encoding and base64/hex wrappers, plus a `password_in_prose` pattern. Red team: **0/13 → 12/13** caught; 0 near-miss false positives.
- **`migrate-keys`**: moves an existing store's content keys out of the database, verified by a full replay before anything is cleared. `--keys` defaults to `$MEMORY_FABRIC_KEYS`.
- **Container keys on their own volume by default** (`/keys`), with an entrypoint that keeps older in-database-key stores running and tells the operator how to migrate.
- **Dashboard operators**: `serve --operators-file` gives each operator their own token, and an access log records who looked at what, including refused requests, outside the event log.
- **Authenticated agent API** (`agent-api`, `agent-api-issue`): recall, fetch, verify and remember over HTTP for agents in other processes or machines, verified per request from signed, expiring credentials. Refuses plain HTTP off loopback, browser requests and oversized bodies.
- **`erase` and `erasure-scope`** commands, and an erasure-request runbook in `docs/OPERATIONS.md`.
- **Optional PostgreSQL backend** (`memory-fabric[postgres]`, `--db postgresql://...`) for writers on several machines. Same modules and SQL through a compatibility layer; append-only triggers in the database; writers serialised on a table lock so `seq` stays gapless and the chain ordered. Storage-touching tests run against it in CI.
- **Release supply chain**: SPDX SBOMs for distributions and image; Sigstore build-provenance and SBOM attestations where GitHub allows them (public repository or Enterprise).
- **macOS** added to the CI test matrix.

### Fixed
- **The agent API reset connections at 100 concurrent agents.** The socket backlog was the library default of 5; it is now 128 (found by `experiments/p12b_api_load.py`).
- **Credentials expired 1000x early.** `now` is epoch milliseconds and the lifetime is seconds, but they were added unconverted. The default hour-long credential lasted 3.6 s, and `agent-api-issue --ttl 1800` lasted 1.8 s. Every unit test called back at once, so nothing failed until a live model, a few seconds into its turn, was refused (`experiments/live_claude_http.py`). Credentials issued before the fix simply expire.
- **The action gate verified against a stale view in another process** (found by `experiments/e2e_validation.py`), and two fail-closed leaks: raw exception text over the agent API and MCP, and concealed cross-tenant `derive` confirming an id exists.
- **Re-ingestion through encoding noise.** Zero-width characters, soft hyphens, ligatures and non-ASCII hyphens no longer let a withdrawn document return as active, independent evidence.

### Changed
- **Agent API rate limits.** Per-agent token bucket (default 20/s, burst 40; `--rate-limit`, `--burst`), failed authentications limited per remote address, `429` with `Retry-After`. The per-agent exposure-token cache is bounded (oldest evicted).
- **Chain search prefers the chain whose weakest link is strongest** (P1d, pre-registered on a fresh holdout: three-hop sufficiency 0.417 → 0.917).
- **A broken `cryptography` install no longer crashes every write.** A native panic on import (a `BaseException`) escaped the availability check. The store now falls back to encrypt-then-MAC, warns once, and `doctor` names the reason: a warning, or a failure when AES-GCM content exists that cannot be read there.
- **`derive` never writes a conclusion less restricted than its premises.** A summary of `restricted` content used to be written `internal`, so it could be shared.
- **The ingest screen reads `context` and `structured`, and `revise` is screened.** Before, a secret or an injection placed in metadata was stored active and inherited by every memory `derive` drew from it, and a revision could add either to an active memory. Both are quarantined now. Ordinary metadata is unaffected; a test pins that.
- **The Claude adapter defaults to `claude-opus-5-5`**, the current Opus, instead of `claude-opus-5`. The request shape was checked against the current API reference and needed nothing else: adaptive thinking, explicit effort (the new model defaults to `medium`), strict tools, no forced `tool_choice`, and the `fallbacks: "default"` form with its matching beta. Still not run live — no key here (P3 gate).

### Fixed
- **CI was red on `main` for seven pushes.** The real-embedder benchmark arms raised when no Ollama embedder was reachable, which is always true in CI; they are now skipped and reported as skipped, as their docstring promised. Asking for one by name still raises.
- **A copy of withdrawn evidence read as justified.** Copy recognition (0.8.0) contested it; `JustificationGraph.recompute` called it a root observation with nothing to lose. `faultsim`'s `cycle_terminates` caught the disagreement. `recompute` now checks the copy component first.
- **`memory_fabric.__version__` said 0.7.0** while the wheel said 0.8.0. A test now keeps them in step.
- **A running fabric did not see other processes' writes.** An operator's CLI quarantine did not reach an already-running MCP server, app or dashboard until restart; verify kept reporting the withdrawn memory usable. Measured live before the fix: refused 0/3. Every serving, enforcing and writing entry point now catches up on the log (`refresh()`), at ~5.5 µs when nothing changed.
- **`backup` crashed on every store with external keys** — the custody SECURITY.md recommends — because its verification replay used the in-database key provider.
- **SECURITY.md contradicted itself** on whether content encryption is authenticated and whether credentials can be revoked; docs/AUDIT.md still listed action-time re-checking as missing.
- **A float's digits could pass as a credit card** in the secret screen (Luhn on the fractional part).

## [0.8.0] — 2026-10-12 — copy recognition
A re-ingested document is recognised as a copy and gets no independent source root; withdrawing a document withdraws its copies. One event type, additive. [docs/SPEC.md §0.8.0](docs/SPEC.md)

## [0.7.0] — 2026-10-11 — bitemporal validity
`valid_from` / `valid_to` on `Memory`, `applies_at()`, and `retrieve(as_of=…)` filtering before the index is queried. Additive. [docs/SPEC.md §0.7.0](docs/SPEC.md)

## [0.6.0] — 2026-10-11 — authenticated content encryption
`enc:v1` was unauthenticated and malleable. `enc:v2` (encrypt-then-MAC, zero-dependency) and `enc:v3` (AES-256-GCM when `cryptography` is installed) replace it for writes, with associated data binding store, memory and version; key custody can leave the database. Older code must not open a newer store. [docs/SPEC.md §0.6.0](docs/SPEC.md)

## [0.5.0] — 2026-10-11 — tenant identity
`tenant_id` on `Memory`, enforced at the handle rather than per call. Additive. [docs/SPEC.md §0.5.0](docs/SPEC.md)

## [0.4.0] — 2026-10-11 — the share record, and a per-hop retraction target
`MemoryShared` records what a recipient store called its copy, so a retraction can follow a memory past the first hop. Additive events plus one storage migration. [docs/SPEC.md §0.4.0](docs/SPEC.md)

## [0.3.0] — 2026-10-10 — withdrawal basis, store identity, retraction protocol
A withdrawal records its `basis`; each store gets an opaque `store_id`; origin records carry the exact version imported; retraction-protocol, access-denied, support-recomputed and content-erased events; per-memory sealed content. Additive. [docs/SPEC.md §0.3.0](docs/SPEC.md)

## [0.2.0] — 2026-10-07

### Added
- **Packaging.** Installable wheel, a `memory-fabric` console script, and the dashboard bundled as package data. CI checks the wheel actually contains it, because a missing static file only fails in front of a user.
- **Duplicate suppression.** `remember` returns the existing memory and emits `MemoryDuplicateSuppressed` when an agent rewrites content it already wrote *in the same episode*, compared after normalising whitespace and case. Scoped to one episode deliberately: the same claim on two occasions is two observations, and that genuinely is more evidence.
- **Token accounting on every model call.** AGENTS.md requires that LLM calls go through one wrapper logging model, prompt hash and token counts, and the Ollama client was logging none of it. It now keeps a ledger. The prompt is hashed rather than stored, because a prompt contains memory content and may contain exactly what the governance layer exists to keep out of secondary surfaces. Cost stays in tokens: multiplying by a made-up price would be a number without a run behind it.
- **Ollama adapter** — local models and real embeddings (`OllamaEmbedder`), with no new dependency since Ollama speaks HTTP over `urllib`. This replaces the hashed bag-of-words placeholder wherever a model is available.
- **Federation** across store boundaries: the recipient's firewall decides, imports arrive unvalidated, and provenance crosses with them.
- **`AgentSession`** — writes scoped to one agent and one episode, so an adapter cannot attribute work to another agent.
- **What the withdrawal bases have actually been measured to be worth.** `co_occurrence` and `unstated` are flagged as weak on the strength of two runs. `contrastive_harm` is documented as resting on thin evidence rather than silently treated as equal to a sensitive-data finding: PA' is its only measurement, where it fired three times in 120 episodes and all three withdrawals were irrelevant to the episode that triggered them. Three events cannot establish a rate, so it stays out of `WEAK_BASES`; what it currently supports is "rare", not "accurate".
- **Schema version reporting.** `overview` names the installed schema version and every version that wrote into the log, and warns when the log is newer than the build reading it. A projection silently skips events it does not recognise, which is the right behaviour and a terrible failure mode to hit without being told. Versions compare numerically, because `0.10.0` sorts below `0.2.0` as a string.
- **Container image.** A wheel on `python:3.13-slim`, non-root, with the store on a volume because the event log is the source of truth. CI builds it and checks the server answers on the published port and refuses unauthenticated requests.
- **`propagate_retraction`** — a retraction reaches the stores a memory travelled to. PRIOR_ART.md identifies this as the claim that survives the novelty downgrade: none of the four adjacent papers carries provenance across a federation boundary, so none can do it. It existed as hand-written experiment code, which meant the product did not actually have it. It quarantines rather than deletes, because an importer may have built on the memory and its descendants need to become *contested* rather than vanish; it leaves alone an import the recipient had already withdrawn, because the recipient having independently found the problem is the evidence that matters when deciding whether to trust that sender again; and it matches on provenance method as well as origin, because a memory derived locally from an import inherits the parent's origin record and looked like a second copy of it — a bug that quarantined the recipient's own conclusion directly instead of contesting it. The origin can say its observation was wrong; only the recipient can say what follows for the reasoning built on top.
- **`memory-fabric backup`** — a consistent snapshot of the event log while the store is live, which then **replays the copy** and fails if its event count does not match the source. The log is the source of truth, so a project that says so should not outsource the one operation that protects it to the `sqlite3` CLI; and `cp` is wrong here, because WAL mode means a mid-write copy is a database plus an uncommitted write-ahead log whose restore depends on timing. The replay check matters because a truncated backup opens perfectly well.
- **[docs/DEPLOYMENT.md](docs/DEPLOYMENT.md)** — backup and restore, serving behind something, measured capacity, upgrades, what to watch, and a plain list of what this is not ready for: one writer, one token with no identity, no encryption at rest, and value-ranked exposure not recommended on current evidence.
- **Secret scanner** (`tools/scan_secrets.py`) pointing the project's own detector at its own repository, wired into CI.
- [docs/VERSIONING.md](docs/VERSIONING.md) — the guarantee is on the event log, not the Python API, because a renamed argument costs a minute and an unreplayable log costs the data.
- CI across Python 3.11–3.13 on Linux and Windows, run with **no dependencies installed**, because the zero-dependency claim is only true if it is checked.

### Fixed
- **`backup` reported success having copied nothing.** `--db :memory:` opens a fresh, empty store, so the command copied its zero events, compared zero against zero, and printed a verified-looking result — the worst possible failure for the one operation that protects the event log. It now refuses, with a non-zero exit and no file left behind. Found by the live memory-OS validation on the first run after that section was added to it.
- **Ranking by value was ranking by creation time.** `rank_by="value"` ordered candidates by `(-value_mean, memory_id)`, and `value_mean` is `0.0` for a memory nothing is known about — so in a store with little value evidence every candidate tied at zero and the sort fell through to the id, which is a ULID and therefore time-ordered. Relevance was discarded entirely, a newly written or imported memory could not be exposed, and value evidence can only be earned by exposure. Only the epsilon exploration broke the deadlock, weakly: a four-agent federation retrieved none of 36 imports across eight consecutive episodes. An unevaluated candidate is now ordered by the only signal that exists for it, which is relevance; measured value still outranks relevance wherever there is any. This also means [Phase A](docs/research/results/phase-a-real-agent-benchmark.md)'s `fabric_causal` number is part exploration cost and part this defect, and is corrected in §6a there. The ranking had tests and they all passed, because every one of them gave its candidates distinct values — nothing tested the case that dominates a real cold store.
- **`explain()` leaked secrets.** Redaction lived in the observability layer, but an explanation is a display surface too: printing one to a terminal showed the exact credential the firewall had quarantined the memory for containing. Found by a live model run, not by the 384 tests that existed at the time. Scrub helpers now live beside the detector in `governance/sensitive.py` and both surfaces share them.
- **`auto_activate` promoted imports**, defeating the guarantee that value earned in one store does not cross to another.
- **Mutating HTTP methods desynchronised the connection.** An unhandled POST left its body unread, so the next request on a keep-alive connection parsed mid-body. They are now refused with `405` and an `Allow` header after draining.
- **Quadratic listings.** The IPS estimator rescanned every exposure record per memory; now indexed once per `fit`. 12× faster at 400 memories, and it scales.
- **Retention treated epoch 0 as "no timestamp"**, silently making every memory immortal.
- **Retrieval had no relevance floor**, so a query with nothing to match returned the least-bad rows in the store.
- **The API emitted invalid JSON.** `Infinity` for an unknown value estimate — which Python reads back happily and `JSON.parse` rejects outright, so every non-Python client broke while the test suite stayed green.
- **Signed hashing could cancel to zero**, crashing the embedder on `log(0)`.
- **The CLI crashed on Windows** consoles that cannot encode box-drawing characters, and silently created an empty store when `--db` was mistyped.

### Changed
- Schema `0.1.0` → `0.2.0`. Additive; old logs replay unchanged.
- **`quarantine` now warns against the policy Phase A killed.** Driving a quarantine from "this memory was in context when an episode failed" cut the rate at which a correct memory reached the prompt from 60% of episodes to 18%: six actions span six fault codes, so the memory that asserted what the agent wrongly said was usually a *correct* memory about a different situation. Agreement with a mistake is not evidence of having caused it. The docstring and the CLI help now say so, because the lifecycle makes withdrawal easy and nothing warned that it destroys more correct memory than wrong.

## [0.1.0] — 2026-09-27

Initial prototype: append-only event log as the source of truth, rebuildable projections, provenance and lineage, TMS-style retraction, governance (sensitive-data detection, firewall, retention), exposure logging with propensities, value estimation, and read-only observability behind token auth.
