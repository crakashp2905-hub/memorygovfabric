# MemoryGovFabric

### The memory layer your agents can be held accountable for.

MemoryGovFabric sits between your AI agents and what they remember. Every memory
carries its source. A wrong one is withdrawn everywhere it spread. And no agent
acts on evidence that stopped being true.

[![CI](https://github.com/crakashp2905-hub/memorygovfabric/actions/workflows/ci.yml/badge.svg)](https://github.com/crakashp2905-hub/memorygovfabric/actions/workflows/ci.yml)
![Python](https://img.shields.io/badge/python-3.11%20%7C%203.12%20%7C%203.13-blue)
![Dependencies](https://img.shields.io/badge/runtime%20dependencies-0-brightgreen)
![MCP](https://img.shields.io/badge/MCP-stdio%20server-purple)
![License](https://img.shields.io/badge/license-Apache--2.0-blue)

```bash
pip install . && memorygovfabric tour      # the whole idea in sixty seconds, nothing leaves your machine
```

[Quickstart](docs/QUICKSTART.md) · [Concepts](docs/CONCEPTS.md) · [Integrations](docs/INTEGRATIONS.md) · [Deployment](docs/DEPLOYMENT.md) · [Security](SECURITY.md) · [Limitations](docs/LIMITATIONS.md) · [All docs](docs/README.md)

**Why teams adopt it**

| You need to | MemoryGovFabric gives you |
|---|---|
| Trust what an agent remembers | Provenance on every memory: source, author, parents, lifecycle |
| Fix a mistake once | A withdrawal that reaches every store the memory travelled to, and re-checks every conclusion built on it |
| Stop unsafe actions | Protected tools that run only on evidence re-verified at the moment of the side effect |
| Pass an audit | An append-only, hash-chained log that replays every memory, exposure and action |
| Keep tenants apart | Seven separate permissions, or a physical store per tenant, with encrypted content |
| Adopt without a rewrite | Zero runtime dependencies, any MCP client, any model, any framework |

**Choose your path**

| I want to | Start here | Time |
|---|---|---|
| See the idea | `memorygovfabric tour` | one minute |
| Try it on my own agent | [Quickstart](docs/QUICKSTART.md), then `memorygovfabric connect <tool> --write` | ten minutes |
| Judge whether to trust it | [Limitations](docs/LIMITATIONS.md), [Security](SECURITY.md), [Stability](docs/STABILITY.md) | a short read |
| Run it for a team | [Deployment](docs/DEPLOYMENT.md), [Operations](docs/OPERATIONS.md), [Pilot kit](docs/PILOT_KIT.md) | an afternoon |

---

## The problem it solves

Giving an agent memory is easy. Any vector store will do it. Trouble starts
when that memory is **shared**, kept for **months**, and **acted on**:

- **A wrong fact spreads.** One agent writes it. Five others copy it, summarise
  it and plan on it. When someone notices, nobody can say where all the copies
  went.
- **Retrieved is not the same as true.** A summary of a summary of a scraped
  web page looks exactly like a fact. So does a prompt injection that was
  rewritten twice.
- **Agents act on stale knowledge.** The valve setting changed this morning.
  The agent still has the old value, and the tool call goes through.

Most memory systems are built to *find* things, not to answer for what they
found. MemoryGovFabric is the governance layer that answers for them.

## See it

```
3. An operations agent asks to act on it
   ALLOWED: set_relief_valve, on evidence checked against current records

4. The vendor says 12 bar was wrong
   shift-lead withdraws the fact, once, in one place
   recall now returns: nothing
   the plan built on it is now: contested

5. The same action, a minute later
   BLOCKED
   Blocked: "Pump P-14 relief valve is set to 12 bar." was withdrawn by shift-lead
   at 2026-10-25 15:08 UTC: vendor re-specified the setting as 10 bar.
   Re-certify with current evidence.
```

One fact, four agents, one correction, and the unsafe action stopped. Then open
the **Memory Control Center** and replay everything that happened:

```bash
memorygovfabric sandbox          # opens the dashboard on localhost
```

![The Memory Control Center](docs/images/control-center-home.png)

| the story of one fact | the knowledge map |
|---|---|
| ![The story of one fact](docs/images/control-center.png) | ![The knowledge map](docs/images/knowledge-map.png) |

## How a correction travels

```mermaid
sequenceDiagram
    participant A as Agent A
    participant F as MemoryGovFabric
    participant B as Agent B (another store)
    participant G as Action gate
    A->>F: remember(fact), with its source
    F-->>B: fact shared, provenance attached
    B->>F: derive(plan) from the fact
    Note over F: someone finds the fact was wrong
    F->>F: withdraw once, in the event log
    F-->>B: retraction reaches every copy
    F->>F: conclusions built on it are re-checked
    B->>G: act on the plan
    G-->>B: blocked: evidence withdrawn, with the reason
```

## Beside a plain vector store

| | A vector store alone | With MemoryGovFabric beside it |
|---|---|---|
| Find similar text | Yes | Yes, it does not replace your retriever |
| Say where a memory came from | Only if you built it | Every memory, and every conclusion's origins |
| Withdraw a wrong memory | Delete one row; copies and summaries remain | Withdrawn in every store it reached, dependants re-checked |
| Stop an action on stale evidence | No | Re-verified inside the action's transaction |
| Replay what an agent knew | No | The event log replays memories, exposures and actions |
| Rank answers by accuracy | Your retriever's job | Not its job: it governs, it does not out-retrieve ([limitations](docs/LIMITATIONS.md)) |

## Where it fits

- **Operations and field agents.** A shift lead corrects a pump setting once.
  Every agent that learned it stops using it, and the action gate blocks the
  stale instruction until someone re-certifies it.
- **Customer support and refunds.** Agents share policy knowledge. When a
  policy changes, the old version stays visible with its dates instead of being
  overwritten silently, and refunds cannot run on a withdrawn rule.
- **Research and coding teams.** Agents hand notes to each other. Every
  conclusion can be traced to the notes it came from, and a bad source is
  withheld wherever its notes travelled.
- **Regulated environments.** Show what an agent knew, where it came from and
  why it acted, from a log that cannot be edited without detection.
- **Long-lived assistants.** A user's facts change. Both "what did we believe
  on Tuesday" and "what is true now" are one query.

## Capabilities

**🧾 Provenance on everything.** Every memory knows its source, its author and
what it was derived from. Ask any conclusion where it came from and get an
answer.

**↩️ Corrections that travel.** Withdraw a memory once. It is withdrawn in
every store it reached, including stores that received it second-hand.
Conclusions built on it are re-checked, and ones with independent support
survive.

**🛡️ Actions gated on current evidence.** A protected tool needs a short-lived
grant for that exact action, and its evidence is re-verified in the same
transaction as the side effect. Withdrawn evidence, expired grants, replays and
changed targets are refused, with a sentence saying why.

**🧪 Poisoning and injection defences.** Injection and secret screens run on
write. Claims that contradict what the store knows are held for review. A
source caught injecting is withheld wherever its memories travelled.

**🕰️ Facts that change, kept straight.** Every version keeps its validity time,
so "what did we believe on Tuesday" and "what is true now" are both one
query.

**🔐 Built for real deployments.** Multi-tenant, with seven separate
permissions or a physical store per tenant. Content encrypted with AES-256-GCM.
Erasure that destroys content and keeps the audit trail. Backup,
restore and a `doctor` that tells you whether to trust an installation.

## Works with your stack

MemoryGovFabric is a governance layer. It sits beside your retriever and your
models; it does not replace them.

- **Any MCP client**: Claude Code, Claude Desktop, Cursor, Windsurf, VS Code,
  Cline, Gemini CLI, Zed, Codex and Continue. One command:
  `memorygovfabric connect <tool> --write`.
- **Any model**: Anthropic, OpenAI, Azure, Gemini, Groq, OpenRouter, and local
  models through Ollama, vLLM or any OpenAI-compatible server. Small open models
  on a laptop CPU work: [running live agents locally](docs/LIVE_AGENTS.md).
- **Your framework**: [LangGraph](docs/guides/langgraph.md),
  [OpenAI Agents SDK](docs/guides/openai-agents.md),
  [CrewAI](docs/guides/crewai.md), LangChain, plain Python, or HTTP from any
  language.
- **Your infrastructure**: pure Python with **zero runtime dependencies**.
  SQLite on a laptop, PostgreSQL for many writers, Docker and Helm for
  clusters.

## Get started in three steps

**1. Install and initialise**

```bash
git clone https://github.com/crakashp2905-hub/memorygovfabric.git
cd memorygovfabric
pip install .
memorygovfabric init ./memory        # a store, keys kept outside it, one agent, MCP config, health check
```

**2. Connect an agent.** Paste the MCP configuration that `init` printed, or run
`memorygovfabric connect <tool> --write`. The agent gets four tools: `recall`,
`fetch`, `verify` and `remember`. Each recalled memory comes with a one-line
trust summary. Its identity is fixed at launch, and it cannot read withdrawn
memories, widen who sees a memory, or grade its own work.

**3. Store, recall, trace, correct, verify** from Python:

```python
from memorygovfabric import MemoryFabric, correction
from memorygovfabric.response import verify_recovery

fabric = MemoryFabric("memory.db", auto_activate=True)

wrong = fabric.remember("field-tech", "Pump P1 purge time is 10 s.", scope="team")
plan = fabric.derive("planner", "Restart P1 with a 10 s purge.", parents=[wrong], scope="team")

print([m.content for m in fabric.retrieve("assistant", "P1 purge time").exposed])
print(fabric.authority(plan).origins)               # ('field-tech',): where the plan came from

correction.apply(fabric, wrong, reason="the manual says 30 s", actor="shift-lead")
fabric.remember("manual", "Pump P1 requires a 30 s purge.", scope="team")

print([m.content for m in fabric.retrieve("assistant", "P1 purge time").exposed])
print(verify_recovery(fabric, wrong)["status"])     # contained: the plan was withdrawn too
fabric.close()
```

Next: the [ten-minute quickstart](docs/QUICKSTART.md), the
[cookbook](docs/COOKBOOK.md), and [any agent, any model](docs/guides/any-agent-any-model.md).

## How it works

```
 agents ─► MCP / HTTP / SDK ─► identity + permissions ─► retrieval ─► action gate
                    │                                        │             │
                    ▼                                        ▼             ▼
          write path: injection and          exposure logged with   grant + evidence
          secret screens, firewall,          its probability        re-verified inside
          provenance, authority                     │               the transaction
                    │                               │                      │
                    └───────────►  append-only, hash-chained event log  ◄──┘
                                                │
              projections: memories, lineage, authority, influence graph
                                                │
           background manager: notices, retractions, retention, audit, checkpoints
                                                │
                       other stores (federation)  ·  CLI  ·  dashboard
```

The event log is the source of truth, and everything else can be rebuilt from
it. Memories have a lifecycle (candidate, active, contested, quarantined,
deprecated, deleted), and only active ones are shown by default. Outcomes are
scored by a third party, never by the agent itself. Ideas in one page:
[concepts](docs/CONCEPTS.md). The full design: [architecture](docs/ARCHITECTURE.md)
and [schema](docs/SPEC.md).

## Built to be trusted

- **Tested in the open.** **4852 tests** (see [the current baseline](docs/VALIDATION.md#current-baseline)),
  a multi-store fault matrix and an adversarial release gate run in CI on
  Linux, macOS and Windows, across Python 3.11 to 3.13.
- **Measured, not promised.** One store sustains **130 memory operations a
  second** (p99 91 ms). A correction reaches every copy across chains of up to
  16 hops, stars of 100 stores and meshes with cycles
  ([scale](docs/SCALE.md)).
- **Validated on real conversations.** Checked on a public benchmark of real
  multi-session chat histories with local open models, its governance
  guarantees held: no withdrawn memory was recalled and no action ran on
  withdrawn evidence.
- **Honest about its edges.** MemoryGovFabric governs what agents remember; it
  does not make a model answer more accurately than a good vector store.
  [What it does not do](docs/LIMITATIONS.md) is written down, starting with:
  - A plain false claim from a source with a clean record looks true until
    something contradicts it.
  - The injection screens are text screens, so the action gate is the
    backstop.
  - Tenancy inside one store is an authorisation boundary. Use a store per
    tenant when you need physical separation.
  - There has been no independent security review yet
    ([brief](docs/INDEPENDENT_EVALUATION.md)).

## Status

> **Alpha (source version 0.21.0), tagged `v0.21.0`: [release notes](docs/RELEASE_NOTES_0.21.0.md).** Not on PyPI.
> Publication waits on [the release checklist](docs/MEMORY_FABRIC_RELEASE_CHECKLIST.md):
> independent review, a real pilot and clearance of the MemoryGovFabric name. Which parts are
> stable and which are experimental: [stability](docs/STABILITY.md). Upgrading
> from v0.11.0: [migration](docs/MIGRATING_TO_MEMORY_FABRIC.md).

Interested in a pilot? Start with the [pilot kit](docs/PILOT_KIT.md).

## Run it in production

```bash
docker build -t memorygovfabric .
docker run -p 8765:8765 -v mf-data:/data -v mf-keys:/keys \
  -e MEMORY_FABRIC_TOKEN=<token> memorygovfabric
```

[Deployment](docs/DEPLOYMENT.md) · [operations](docs/OPERATIONS.md) ·
[runbooks](docs/RUNBOOKS.md) · [troubleshooting](docs/TROUBLESHOOTING.md) ·
[scale](docs/SCALE.md)

## Documentation

| | |
|---|---|
| **Start** | [Quickstart](docs/QUICKSTART.md) · [Concepts](docs/CONCEPTS.md) · [Cookbook](docs/COOKBOOK.md) · [FAQ](docs/FAQ.md) · [Examples](examples/README.md) |
| **Reference** | [Python API](docs/API.md) · [CLI](docs/CLI.md) · [Integrations](docs/INTEGRATIONS.md) · [Federation protocol](docs/PROTOCOL.md) · [Schema](docs/SPEC.md) |
| **Operate** | [Deployment](docs/DEPLOYMENT.md) · [Operations](docs/OPERATIONS.md) · [Runbooks](docs/RUNBOOKS.md) · [Migration](docs/MIGRATION.md) |
| **Trust** | [Security and threat model](SECURITY.md) · [Limitations](docs/LIMITATIONS.md) · [Stability](docs/STABILITY.md) |
| **Project** | [Changelog](CHANGELOG.md) · [Versioning](docs/VERSIONING.md) · [Contributing and repository layout](CONTRIBUTING.md) · [All docs](docs/README.md) |

## License

Copyright 2026 C R Akash Preetham. Licensed under the
[Apache License, Version 2.0](LICENSE); see also [NOTICE](NOTICE).
