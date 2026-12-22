# Stability, compatibility and capacity

What you can rely on, and in what way. Every product module declares its tier
in code (`__stability__`). `tests/test_stability.py` fails if this document and
the code disagree.

## The three tiers

| tier | promise | may change |
|---|---|---|
| **stable** | Public functions, classes, CLI commands, signatures and meanings stay compatible within a minor series. Incompatible changes require deprecation plus a CHANGELOG migration note. **Events written by any released version replay on every later version** ([VERSIONING.md](VERSIONING.md)). The canonical symbols and signatures are in [API_INVENTORY.json](API_INVENTORY.json). | Internals, private names (`_x`), wording of messages |
| **beta** | Used in production paths and tested, but new. Names may change in a minor version, always with a CHANGELOG entry. Events they write are covered by the replay guarantee like any other. | Signatures, defaults, output shapes |
| **experimental** | New mechanisms. **All opt-in**: nothing in the default path calls them unless you turn it on. | Anything, or removal |

Promotion needs evidence that the change in default behaviour helps,
and the owner's decision (AGENTS.md principle 9).

## Stable (59)

- `memorygovfabric.__init__`
- `memorygovfabric._fabric.__init__`
- `memorygovfabric._fabric.access`
- `memorygovfabric._fabric.common`
- `memorygovfabric._fabric.core`
- `memorygovfabric._fabric.federation`
- `memorygovfabric._fabric.lifecycle`
- `memorygovfabric._fabric.retrieval`
- `memorygovfabric._fabric.sealing`
- `memorygovfabric._fabric.sharing`
- `memorygovfabric._fabric.writes`
- `memorygovfabric._labs_redirect`
- `memorygovfabric.adapters.__init__`
- `memorygovfabric.adapters.context`
- `memorygovfabric.adapters.mcp`
- `memorygovfabric.adapters.tracing`
- `memorygovfabric.adapters.transcripts`
- `memorygovfabric.certificates`
- `memorygovfabric.cli`
- `memorygovfabric.dbtypes`
- `memorygovfabric.demo`
- `memorygovfabric.dispatcher`
- `memorygovfabric.duplicates`
- `memorygovfabric.enforcement`
- `memorygovfabric.estimators`
- `memorygovfabric.eventlog`
- `memorygovfabric.events`
- `memorygovfabric.explain`
- `memorygovfabric.exposure`
- `memorygovfabric.fabric`
- `memorygovfabric.federation`
- `memorygovfabric.governance.__init__`
- `memorygovfabric.governance.cipher`
- `memorygovfabric.governance.erasure`
- `memorygovfabric.governance.firewall`
- `memorygovfabric.governance.injection`
- `memorygovfabric.governance.retention`
- `memorygovfabric.governance.sensitive`
- `memorygovfabric.identity`
- `memorygovfabric.ids`
- `memorygovfabric.integrity`
- `memorygovfabric.justification`
- `memorygovfabric.lineage`
- `memorygovfabric.model`
- `memorygovfabric.observability.__init__`
- `memorygovfabric.observability.auth`
- `memorygovfabric.observability.report`
- `memorygovfabric.outbox`
- `memorygovfabric.pgcompat`
- `memorygovfabric.projections`
- `memorygovfabric.protocol`
- `memorygovfabric.relevance`
- `memorygovfabric.requirement_graph`
- `memorygovfabric.sdk`
- `memorygovfabric.service`
- `memorygovfabric.session`
- `memorygovfabric.transport`
- `memorygovfabric.txn`
- `memorygovfabric.vectors`

## Beta (103)

- `memorygovfabric.action_receipt`
- `memorygovfabric.actions`
- `memorygovfabric.actions_typed`
- `memorygovfabric.adapters.claude`
- `memorygovfabric.adapters.claude_chat`
- `memorygovfabric.adapters.claude_chat_typed`
- `memorygovfabric.adapters.ollama`
- `memorygovfabric.adapters.ollama_typed`
- `memorygovfabric.advisory`
- `memorygovfabric.agent_api`
- `memorygovfabric.answerability`
- `memorygovfabric.auditor`
- `memorygovfabric.authority`
- `memorygovfabric.authorization_receipt`
- `memorygovfabric.blast_radius`
- `memorygovfabric.branching`
- `memorygovfabric.chains`
- `memorygovfabric.compaction`
- `memorygovfabric.conflicts`
- `memorygovfabric.connect`
- `memorygovfabric.consensus`
- `memorygovfabric.context_map`
- `memorygovfabric.context_receipt`
- `memorygovfabric.correction`
- `memorygovfabric.decay`
- `memorygovfabric.decision_records`
- `memorygovfabric.dependence`
- `memorygovfabric.docsource`
- `memorygovfabric.document_formats`
- `memorygovfabric.evidence_state`
- `memorygovfabric.evidence_status`
- `memorygovfabric.exposure_dependence`
- `memorygovfabric.extraction`
- `memorygovfabric.freshness`
- `memorygovfabric.governance.directive`
- `memorygovfabric.hindsight`
- `memorygovfabric.import_preview`
- `memorygovfabric.incident`
- `memorygovfabric.incidents`
- `memorygovfabric.incidents_cli`
- `memorygovfabric.independence`
- `memorygovfabric.influence`
- `memorygovfabric.integrations.__init__`
- `memorygovfabric.integrations.langchain`
- `memorygovfabric.integrations.tools`
- `memorygovfabric.killswitch`
- `memorygovfabric.knowledge_compiler`
- `memorygovfabric.lifecycle`
- `memorygovfabric.limits`
- `memorygovfabric.lossless_compaction`
- `memorygovfabric.manager`
- `memorygovfabric.mcp.__init__`
- `memorygovfabric.mcp.stdio`
- `memorygovfabric.mcp.tools`
- `memorygovfabric.mcp.wire`
- `memorygovfabric.migrate`
- `memorygovfabric.models`
- `memorygovfabric.navigation`
- `memorygovfabric.observability.control`
- `memorygovfabric.observability.health`
- `memorygovfabric.observability.incident_export`
- `memorygovfabric.observability.logs`
- `memorygovfabric.observability.metrics`
- `memorygovfabric.observability.outcomes`
- `memorygovfabric.observability.roles`
- `memorygovfabric.observability.server`
- `memorygovfabric.offline`
- `memorygovfabric.oidc`
- `memorygovfabric.pilot`
- `memorygovfabric.portable`
- `memorygovfabric.posture`
- `memorygovfabric.presets`
- `memorygovfabric.reach`
- `memorygovfabric.reasons`
- `memorygovfabric.relations`
- `memorygovfabric.request_id`
- `memorygovfabric.rerank`
- `memorygovfabric.response`
- `memorygovfabric.retrieval_profiles`
- `memorygovfabric.retrieval_routing`
- `memorygovfabric.retrievers`
- `memorygovfabric.review`
- `memorygovfabric.scanner.__init__`
- `memorygovfabric.scanner.adapters`
- `memorygovfabric.scanner.cli`
- `memorygovfabric.scanner.contract`
- `memorygovfabric.scanner.detectors`
- `memorygovfabric.scanner.findings`
- `memorygovfabric.scanner.fixtures`
- `memorygovfabric.scanner.report`
- `memorygovfabric.scanner.run`
- `memorygovfabric.scanner.triage`
- `memorygovfabric.stage_trace`
- `memorygovfabric.status`
- `memorygovfabric.summary_dependencies`
- `memorygovfabric.support_bundle`
- `memorygovfabric.tenancy`
- `memorygovfabric.tour`
- `memorygovfabric.typedclaims`
- `memorygovfabric.upgrade_preview`
- `memorygovfabric.urls`
- `memorygovfabric.user_catalog`
- `memorygovfabric.validation`

## Experimental (45)

- `memorygovfabric.chaos`
- `memorygovfabric.chaos_cli`
- `memorygovfabric.claimcheck`
- `memorygovfabric.decision_models`
- `memorygovfabric.decision_router`
- `memorygovfabric.evidence_completeness`
- `memorygovfabric.gateway.__init__`
- `memorygovfabric.gateway.cli`
- `memorygovfabric.gateway.contract`
- `memorygovfabric.gateway.gateway`
- `memorygovfabric.gateway.graphiti_provider`
- `memorygovfabric.gateway.letta_provider`
- `memorygovfabric.gateway.mem0_provider`
- `memorygovfabric.gateway.providers`
- `memorygovfabric.gateway.qdrant`
- `memorygovfabric.gateway.serving`
- `memorygovfabric.gateway.tenants`
- `memorygovfabric.governance.model_screen`
- `memorygovfabric.guard`
- `memorygovfabric.history`
- `memorygovfabric.history_query`
- `memorygovfabric.integrity_archive`
- `memorygovfabric.knowledge_map`
- `memorygovfabric.memory_prs`
- `memorygovfabric.memory_prs_cli`
- `memorygovfabric.mental_models`
- `memorygovfabric.objective`
- `memorygovfabric.objective_v2`
- `memorygovfabric.observability.incident_view`
- `memorygovfabric.observability.scan_view`
- `memorygovfabric.passport`
- `memorygovfabric.passport_cli`
- `memorygovfabric.policy_cli`
- `memorygovfabric.policy_code`
- `memorygovfabric.receipts`
- `memorygovfabric.rulebook`
- `memorygovfabric.skills`
- `memorygovfabric.storage.__init__`
- `memorygovfabric.storage.postgres`
- `memorygovfabric.time_machine`
- `memorygovfabric.time_machine_cli`
- `memorygovfabric.tombstones`
- `memorygovfabric.tool_protocol`
- `memorygovfabric.trust`
- `memorygovfabric.typed_query`

## Compatibility, as tested

These are what CI runs on every commit to `main`, and what the 0.11.0
release acceptance ran ([RELEASE_EVALUATION.md](RELEASE_EVALUATION.md)).
Anything else is untested, not unsupported.

| dimension | tested |
|---|---|
| Python | 3.11, 3.12, 3.13 |
| OS | Ubuntu, macOS, Windows (GitHub-hosted runners); Windows 11 locally |
| Storage | SQLite (stdlib, the default); PostgreSQL 16 (`postgresql://` URL, needs `psycopg>=3.1`) |
| Runtime dependencies | none for the core; optional extras for Postgres, the Claude adapter and the LangChain retriever |
| Container | the repository's `Dockerfile` (non-root, uid 10001), built and smoke-tested in CI |
| Store schema | every released schema opens on this version; a newer schema is refused by `doctor` (exit 5) rather than half-read |
| Federation protocol | version 1. Peers on different schema versions interoperate; an unsupported protocol version is refused |
| MCP | protocol versions 2025-06-18 and earlier negotiated versions (`tests/test_mcp.py`) |

## Capacity, as measured

From [DEPLOYMENT.md §3](DEPLOYMENT.md), measured on one machine:

- **About 100–135 operations a second per store**, whatever the shape.
- **p95 under 150 ms** up to about 10 agent processes per store, or 10 agents
  behind one `agent-api` process.
- **Past that, run one `agent-api` process** rather than giving every agent
  its own store handle.
- **The action fence makes writers wait** while a fenced action runs: up to
  about 2 s under continuous action, 12–16% fewer actions a second.

These are measurements, not limits the code enforces. Measure your own
workload before relying on them.
