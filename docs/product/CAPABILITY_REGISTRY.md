# Capability registry

Generated from `product/capabilities.json` by `tools/gen_capabilities.py`; do not edit. Every module, test and surface named here is checked against the code by `tests/test_capability_registry.py`.

| status | meaning |
|---|---|
| **available** | implemented, tested, documented and supported (module tier stable or beta) |
| **experimental** | implemented behind an explicit flag or experimental API, with known limitations |
| **planned** | designed, not implemented |
| **unsupported** | out of scope or not guaranteed |

## Available

### Write a memory through the ingest screens

`memory.write.screened` — I need memories stored with provenance, and secrets or injections kept out.

- **Surfaces:** sdk: `MemoryFabric.remember`, mcp: `remember`
- **Code:** `src/memorygovfabric/_fabric/writes.py`, `src/memorygovfabric/governance/firewall.py`, `src/memorygovfabric/governance/sensitive.py`
- **Tests:** `tests/test_fabric.py`, `tests/test_governance.py`, `tests/test_sensitive_patterns.py`
- **Limitation:** Screens catch known patterns only; a novel injection can pass.
- **Limitation:** A plausible first claim about something the store has never seen cannot be checked (staging run).

### Retrieve with tenant, scope and lifecycle enforced

`memory.retrieve.governed` — An agent must only see memories it may use now.

- **Surfaces:** sdk: `MemoryFabric.retrieve`, mcp: `recall`, cli: `search`, dashboard: `search`
- **Code:** `src/memorygovfabric/_fabric/retrieval.py`, `src/memorygovfabric/model.py`
- **Tests:** `tests/test_scope_visibility.py`, `tests/test_access_matrix.py`, `tests/test_properties_authz.py`
- **Limitation:** Lexical ranking by default; recall@1 is low when many notes share a tag (research/results/product-bench.md).

### Explain where a memory came from

`memory.provenance.inspect` — I need to know why the system remembers this.

- **Surfaces:** sdk: `MemoryFabric.explain`, mcp: `trace_provenance`, cli: `show`, dashboard: `memories/{id}`
- **Code:** `src/memorygovfabric/explain.py`, `src/memorygovfabric/lineage.py`
- **Tests:** `tests/test_observability.py`, `tests/test_transitive_retraction.py`
- **Limitation:** Only provenance the system recorded can be shown.

### Lineage of ancestors and descendants

`memory.lineage.graph` — I need to see what was derived from a memory.

- **Surfaces:** sdk: `MemoryFabric.lineage`, cli: `lineage`, dashboard: `memories/{id}/lineage`
- **Code:** `src/memorygovfabric/lineage.py`, `src/memorygovfabric/observability/report.py`
- **Tests:** `tests/test_observability.py`
- **Limitation:** Depth-bounded; lineage recorded by callers through parents only.

### Version and event history of a memory

`memory.history.audit` — I need to see how a memory changed and who changed it.

- **Surfaces:** cli: `audit`, dashboard: `memories/{id}/audit`
- **Code:** `src/memorygovfabric/observability/report.py`, `src/memorygovfabric/eventlog.py`
- **Tests:** `tests/test_observability.py`, `tests/test_integrity_chain.py`

### Preview and apply a withdrawal, with stale-preview protection

`governance.correction.preview` — Before withdrawing a memory I need to see what it touches, and the preview must still hold when applied.

- **Surfaces:** sdk: `correction.preview`, mcp: `preview_correction`, cli: `correct`, dashboard: `memories/{id}/correction`
- **Code:** `src/memorygovfabric/correction.py`, `src/memorygovfabric/incident.py`
- **Tests:** `tests/test_correction.py`
- **Limitation:** Recipients outside this store report on themselves; delivery is verified only by their acknowledgement.

### Retraction propagates to descendants and peers

`governance.retraction.propagation` — A withdrawn memory must not survive in copies or conclusions.

- **Surfaces:** sdk: `MemoryFabric.request_retraction`, cli: `correct`, dashboard: `propagation`
- **Code:** `src/memorygovfabric/lineage.py`, `src/memorygovfabric/justification.py`, `src/memorygovfabric/outbox.py`, `src/memorygovfabric/transport.py`
- **Tests:** `tests/test_retraction.py`, `tests/test_transitive_retraction.py`, `tests/test_retraction_protocol.py`, `tests/test_multihop_http.py`, `tests/test_restatements.py`
- **Limitation:** A peer that never acknowledges stays pending; it is shown, not forced.
- **Limitation:** Restatements of a value (notes not linked by lineage) are contested only on a revision or a withdrawal recorded as contradicted.

### Status labels with stated limits

`governance.status.labels` — I need to know what the store has and has not established about a memory.

- **Surfaces:** sdk: `status.labels`, cli: `show`, dashboard: `memories/{id}`
- **Code:** `src/memorygovfabric/status.py`
- **Tests:** `tests/test_status.py`
- **Limitation:** No label says a memory is true.

### Contradictions kept as competing claims

`governance.conflicts.preserved` — When sources disagree I need both claims, not a silent overwrite.

- **Surfaces:** sdk: `adapters.context.build_context`, mcp: `recall`
- **Code:** `src/memorygovfabric/conflicts.py`, `src/memorygovfabric/adapters/context.py`
- **Tests:** `tests/test_conflicts.py`
- **Limitation:** Detected for structured claims and value statements; free-text disagreement can be missed.

### Action-time re-check of every memory an action relies on

`governance.action.fence` — A memory withdrawn after it was read must not drive an action.

- **Surfaces:** sdk: `actions.ActionGate`, mcp: `verify`
- **Code:** `src/memorygovfabric/actions.py`, `src/memorygovfabric/enforcement.py`, `src/memorygovfabric/certificates.py`
- **Tests:** `tests/test_action_fence.py`, `tests/test_visibility_at_action.py`, `tests/test_action_crash.py`
- **Limitation:** Covers tools run through the gate only.
- **Limitation:** A second source counts towards min_independent_sources only when its independence is established; a report by an author shown the other evidence, or an import with no exposure record, is unknown and not counted.

### Tenant isolation on every access path

`tenancy.isolation` — One tenant must never read or infer another's memories.

- **Surfaces:** sdk: `MemoryFabric.for_tenant`, cli: `tenants`
- **Code:** `src/memorygovfabric/tenancy.py`, `src/memorygovfabric/identity.py`
- **Tests:** `tests/test_tenancy.py`, `tests/test_access_matrix.py`, `tests/test_metadata_leakage.py`
- **Limitation:** Single store; tenants share a process and its keys.

### Read-only memory health scan of a store or a provider export

`health.scan.readonly` — Before trusting an existing memory store I need to know what in it is stale, duplicated, contradicted, secret-bearing or unattributed, without changing it.

- **Surfaces:** sdk: `scanner.run.scan`, cli: `scan`, dashboard: `scan`
- **Code:** `src/memorygovfabric/scanner/run.py`, `src/memorygovfabric/scanner/detectors.py`, `src/memorygovfabric/scanner/report.py`
- **Tests:** `tests/test_scanner.py`, `tests/test_scan_view.py`
- **Limitation:** Findings are suspected unless the source records what verifies them; the scanner never infers truth.
- **Limitation:** Detectors cover the documented finding kinds only; precision and recall are measured on fixtures, not on customer data.
- **Limitation:** The default mode holds the index in memory; use --spill for large exports (docs/SCANNER_THROUGHPUT.md).

### Blast radius of a memory: dependents, agents, decisions and provider copies

`incident.blast_radius` — When a memory turns out to be wrong I need to know what rests on it and who was shown it.

- **Surfaces:** sdk: `blast_radius.impact`, cli: `blast-radius`, dashboard: `blast`
- **Code:** `src/memorygovfabric/blast_radius.py`, `src/memorygovfabric/incidents_cli.py`
- **Tests:** `tests/test_blast_radius.py`, `tests/test_incident_view.py`
- **Limitation:** Only recorded paths: lineage, recognised copies, exposures, decisions and gateway deliveries. Unobserved paths are listed as unknown, never as clear.
- **Limitation:** Depth and node counts are bounded; a truncated result says so.

### Incident workflow: open, contain, correct, recover, verify

`incident.lifecycle` — I need to take a wrong memory out of circulation, fix what rested on it, and show what is and is not recovered.

- **Surfaces:** cli: `incidents`, dashboard: `incidents`
- **Code:** `src/memorygovfabric/incidents.py`, `src/memorygovfabric/incident.py`, `src/memorygovfabric/observability/incident_view.py`
- **Tests:** `tests/test_incidents.py`, `tests/test_incident_scenarios.py`, `tests/test_flagship_incident.py`
- **Limitation:** Recovery is verified only for covered dependencies; an offline peer stays pending until it acknowledges.
- **Limitation:** Valid actions resting on an untrusted or imported premise are refused until elevated (docs/INCIDENTS.md, measured scenario set).

### Context receipts: what an agent was given, and what was excluded and why

`context.receipt` — I need to reproduce and explain exactly what context an agent received.

- **Surfaces:** sdk: `context_receipt.build_context`, mcp: `build_context`, cli: `context`, dashboard: `receipts`
- **Code:** `src/memorygovfabric/context_receipt.py`
- **Tests:** `tests/test_cli_versioning.py`, `tests/test_context_map.py`, `tests/test_dashboard_versioning.py`, `tests/test_mcp_extended.py`
- **Limitation:** Token counts are estimates (characters / 4), not a tokenizer.
- **Limitation:** Exclusions list candidates retrieval returned; memories below the relevance floor are not listed.

### Branches, commits, diff and governance-aware merge

`versioning.branches` — I need to try memory changes in isolation and merge them with conflicts surfaced.

- **Surfaces:** sdk: `branching.Branches`, mcp: `branch_create`, cli: `branch`, dashboard: `branches`
- **Code:** `src/memorygovfabric/branching.py`
- **Tests:** `tests/test_branching.py`, `tests/test_cli_versioning.py`, `tests/test_dashboard_versioning.py`, `tests/test_mcp_extended.py`
- **Limitation:** No branch of a branch; merges go into main only.
- **Limitation:** Branch retrieval is the overlay view; it is not ranked by the store's retrieval arms.

### Signed federation between stores, with key rotation

`federation.signed` — Stores on different machines must share validated memories and retractions safely.

- **Surfaces:** sdk: `MemoryFabric.share`, cli: `federate`
- **Code:** `src/memorygovfabric/federation.py`, `src/memorygovfabric/transport.py`, `src/memorygovfabric/protocol.py`
- **Tests:** `tests/test_federation.py`, `tests/test_federation_transport.py`, `tests/test_remote_offer.py`, `tests/test_key_rotation_drill.py`
- **Limitation:** No consensus; each store decides for itself.

### Cryptographic erasure of content

`privacy.erasure` — Deleted personal data must not be recoverable from history.

- **Surfaces:** sdk: `MemoryFabric.erase_content`, cli: `erase`
- **Code:** `src/memorygovfabric/governance/erasure.py`, `src/memorygovfabric/governance/cipher.py`
- **Tests:** `tests/test_erasure.py`, `tests/test_erasure_residue.py`
- **Limitation:** Backups taken before erasure hold their own copy until they expire (docs/LIMITATIONS.md).

### Hash-chained log with checkpoints

`integrity.chain` — I need to detect a rewritten or truncated history.

- **Surfaces:** cli: `checkpoint`, dashboard: `posture`
- **Code:** `src/memorygovfabric/integrity.py`, `src/memorygovfabric/eventlog.py`
- **Tests:** `tests/test_integrity_chain.py`, `tests/test_checkpoint_rewrite.py`
- **Limitation:** Detects rewrites against a checkpoint held elsewhere; does not prevent them.

### Read-only operator dashboard

`operations.dashboard` — An operator needs to see the store without changing it.

- **Surfaces:** cli: `serve`, dashboard: `overview`
- **Code:** `src/memorygovfabric/observability/server.py`, `src/memorygovfabric/observability/report.py`
- **Tests:** `tests/test_observability.py`, `tests/test_auth.py`
- **Limitation:** Read-only by design; changes go through the CLI or SDK.

### Release evidence and product benchmark for the exact commit

`evaluation.release_evidence` — Release numbers must come from the commit being released.

- **Code:** `tools/release_bundle.py`, `tools/release_report.py`, `experiments/product_bench.py`
- **Tests:** `tests/test_release_report.py`
- **Limitation:** Synthetic corpus; one process.


## Experimental

### Session compaction into one governed summary

`context.compaction.session` — A later session cannot read every turn of an earlier one.

- **Surfaces:** sdk: `compaction.compact_session`
- **Code:** `src/memorygovfabric/compaction.py`
- **Tests:** `tests/test_compaction.py`, `tests/test_context_compact.py`
- **Limitation:** One summary per episode; no hierarchy.

### Governed Context Map: source-linked summaries, invalidation and a budgeted planner

`context.map` — Long histories must fit a token budget without losing their sources or using stale summaries.

- **Surfaces:** sdk: `context_map.ContextMap`
- **Code:** `src/memorygovfabric/context_map.py`
- **Tests:** `tests/test_context_map.py`
- **Limitation:** extractive-v1 keeps every distinct fact verbatim, so it saves tokens only on restatements and chatter.
- **Limitation:** Summary nodes live in process memory and are rebuilt per process.

### Governed decay view: recent memories whole, older ones summarised, agent-written summaries

`context.decay` — A session needs what is currently known within a fixed budget, without withdrawn or superseded values.

- **Surfaces:** sdk: `decay.DecayView`, mcp: `wake`, cli: `context`
- **Code:** `src/memorygovfabric/decay.py`
- **Tests:** `tests/test_decay.py`, `tests/test_mcp_extended.py`, `tests/test_cli_versioning.py`
- **Limitation:** Pre-registered bars narrowly not met (research/results/decay-view.md), though the view beat recency on every seed.
- **Limitation:** Inspired by OptMem's published design; no OptMem code is used (upstream has no licence).
- **Limitation:** With real local models the registered bar was missed (qwen2.5:7b 0.12, llama3.1:8b 0.53 of the headroom); model summaries can pick an older real value, which the check cannot catch.

### Memory security gateway in front of an external memory provider

`gateway.provider` — Agents already use a memory provider; I need writes screened, corrections delivered and reconciled, and protected actions checked against the ledger.

- **Surfaces:** cli: `gateway`, dashboard: `gateway`
- **Code:** `src/memorygovfabric/gateway/gateway.py`, `src/memorygovfabric/gateway/serving.py`, `src/memorygovfabric/gateway/contract.py`
- **Tests:** `tests/test_gateway.py`, `tests/test_gateway_serving.py`, `tests/test_gateway_qdrant.py`, `tests/test_contracts.py`
- **Limitation:** Writes that bypass the gateway are invisible until reconcile reports them as out of band; coverage() lists the unobserved paths.
- **Limitation:** enforce mode is refused unless the provider is qualified; see the provider compatibility table in docs/GATEWAY.md.

### Memory policy as code: versioned bundles compiled to the gate's rules

`policy.code` — I need the rules for trusting and acting on memory reviewed, versioned and rolled back like code, without a second rule engine that could disagree with the gate.

- **Surfaces:** sdk: `policy_code.PolicyRegistry`, cli: `policy`, dashboard: `policies`
- **Code:** `src/memorygovfabric/policy_code.py`, `src/memorygovfabric/policy_cli.py`
- **Tests:** `tests/test_policy_code.py`, `tests/test_policy_editor.py`
- **Limitation:** The dashboard drafts and checks bundles (a dry run on the registry opened read-only) but does not write; proposing, approving and rolling back are CLI/SDK operations.
- **Limitation:** Requirement graphs and claim predicates are not expressible in policy/1; tools that use them stay configured in code.
- **Limitation:** The registry is one SQLite file per host; there is no replication between hosts, and the signing key is the host's to protect.
- **Limitation:** Simulation replays recorded decisions against the store as it is now; it cannot know whether an approval or grant would have been supplied, and reports those cases separately.

### Seeded sandbox chaos scenarios with matched baseline arms and an independent oracle

`chaos.sandbox` — Before trusting memory governance I need to see it catch wrong, copied, late-corrected and compromised memory — and see the check fail when a protection is removed.

- **Surfaces:** sdk: `chaos.run`, cli: `chaos`
- **Code:** `src/memorygovfabric/chaos.py`, `src/memorygovfabric/chaos_cli.py`
- **Tests:** `tests/test_chaos.py`
- **Limitation:** One simulated world with a rule-based agent; no language model or real provider is exercised.
- **Limitation:** partition models a delayed correction, not two stores; storage_failure fails event writes in-process, not at the OS level.
- **Limitation:** There is no overall safety score; each invariant is judged on its own and does not generalise to a deployment.

### Reconstruct a recorded decision's evidence, omissions, policy and authorization from the log, and compare with now

`decision.time_machine` — After an agent acted, I need to see exactly what it was given, what was left out and why, what authorised it, and which recorded dependency has changed since.

- **Surfaces:** sdk: `time_machine.reconstruct`, cli: `timemachine`
- **Code:** `src/memorygovfabric/time_machine.py`, `src/memorygovfabric/time_machine_cli.py`
- **Tests:** `tests/test_time_machine.py`
- **Limitation:** The query is stored only as a digest, so why an available memory was not a candidate cannot be reconstructed.
- **Limitation:** The model's reasoning is never reconstructed; reports say so in `unknown`.
- **Limitation:** Replay walks the whole log for each decision; no index by decision yet.

### Reviewed proposals to merge a memory branch, with separation of duties and digest-bound approvals

`memory.pull_requests` — A correction to shared memory should be proposed, reviewed by someone other than its author, and merged only as reviewed, with a record of who approved what.

- **Surfaces:** sdk: `memory_prs.ProposalLedger`, cli: `pr`, dashboard: `memory-prs`
- **Code:** `src/memorygovfabric/memory_prs.py`, `src/memorygovfabric/memory_prs_cli.py`, `src/memorygovfabric/branching.py`
- **Tests:** `tests/test_branching.py`, `tests/test_memory_pr_delivery.py`, `tests/test_memory_prs.py`
- **Limitation:** The dashboard view is read-only and shows titles, states and approval counts, not review comments; reviewing and merging are CLI/SDK operations.
- **Limitation:** Webhook notifications are tried once each, off the review path; a failed or dropped delivery is counted, not retried, and email is not built in.
- **Limitation:** Proposal records live in a separate SQLite registry beside the store, not in the store's event log.
- **Limitation:** Only branches of main are supported, as in branching.

### Per-tenant map of recorded exposure, permission, provenance, decisions and what left the store

`knowledge.map` — I need to answer who was exposed to a memory, where it came from, which decisions used it, and what needs review, without guessing what a model knows.

- **Surfaces:** sdk: `knowledge_map.build`, dashboard: `agent-map`
- **Code:** `src/memorygovfabric/knowledge_map.py`, `src/memorygovfabric/observability/server.py`
- **Tests:** `tests/test_knowledge_map.py`
- **Limitation:** Exposure means placed in an agent's context; the map never describes what a model holds internally.
- **Limitation:** The map is rebuilt from the log on each request and paginated afterwards; very large stores pay the full build per request.
- **Limitation:** What happens after a memory leaves for a peer store or provider is not observed and is marked unknown.

### Signed, portable statements about one memory that another instance verifies with the issuer's public key

`memory.trust_passport` — An organisation receiving a memory from another needs to check who issued it, that it is unaltered, current and not revoked, without trusting the sender's store, and without the signature itself conferring authority.

- **Surfaces:** sdk: `passport.Issuer`, cli: `passport`
- **Code:** `src/memorygovfabric/passport.py`, `src/memorygovfabric/passport_cli.py`
- **Tests:** `tests/test_passport.py`
- **Limitation:** Interoperability is shown between two instances of this implementation only; external interoperability is unqualified until another implementation passes docs/passport/test-vectors.json.
- **Limitation:** Trust roots are a local JSON file the operator maintains; there is no key discovery or directory service.
- **Limitation:** Revocation freshness depends on the recipient obtaining the issuer's latest signed list; without it a passport is only valid_offline.
- **Limitation:** Imports arrive quarantined; activating one is the recipient's normal review, not part of the passport.


## Unsupported

### Compliance certification

`compliance.certification` — A regulator asks for a certificate.

- **Limitation:** No external audit has been done (docs/SECURITY_REVIEW.md O7). No legal review of deletion semantics.
