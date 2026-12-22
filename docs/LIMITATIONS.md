# Known limitations

What MemoryGovFabric does **not** do, or does only partly. Read this before
relying on it for something that matters. Anything fixed since is in the
[CHANGELOG](../CHANGELOG.md).

## The guard

| limitation | what to do |
|---|---|
| **It checks only the facts named in `because`.** An agent that acts on a fact it didn't name is not stopped. | Pass every search hit when the action can't be undone. It also blocks more good actions: 52% in [our test](GUARD.md#tested-with-a-real-model), against 3.8% when passing only what the model cited. |
| **It has been used by nobody outside this project.** | Try it on something reversible first. |

## Security

| limitation | what to do |
|---|---|
| **A plausible false claim about something the store has never seen, from a source with a clean record, looks like a true one.** Claims that restate a corrected value, are far out of range, or contradict an established fact *are* caught and held for review; a claim from a new source is marked provisional. | `memorygovfabric suspicious` lists held claims. Require independent sources for consequential actions (`ToolRule(min_independent_sources=2)`). |
| **Free-text claims are checked only for simple opposites.** The built-in checks read ids and values; `TypedClaimChecker` (default in `personal` and `team`, no model call) catches a plain sentence that negates or reverses another author's claim about the same subject ("the east wing is not safe" against "the east wing is safe"; in testing it caught every such pair and held nothing else). It does not understand paraphrase, quantities or implication. | For those, opt in to the model-backed check: `MemoryFabric(..., claim_checker=ModelClaimChecker("anthropic:claude-opus-5-5"))`; one model call per checked write, 6–7% false holds on templated claims. |
| **A compromised established account can change its own facts.** If a reviewer had validated the old value, the change is marked provisional (`revises_validated`) until someone validates it; a fact nobody else vouched for still changes freely, as an honest update would. | Set `ToolRule(refuse_provisional=True)` on tools a compromised account must not drive. Revoke the credential (RUNBOOKS §1); `incident` shows what it wrote. |
| **The injection screens are text screens.** They catch common injection patterns and instructions addressed to the reader, not every paraphrase: 20 of 60 in a third-party set. | Treat them as a filter, not a guarantee. For more, add a model behind them, opt-in: `Firewall(model_screen=ModelScreen.using("anthropic:<a Sonnet model>"))` caught 42 of 60 and flagged no ordinary conversation in testing; every new write then costs a model call. Review imports from untrusted sources (`review`). Untrusted content still cannot authorise an action at the gate. |
| **A source caught injecting is withheld everywhere its memories went**, which can also hide a correct note it wrote. Only an injection finding triggers it, never an ordinary correction. An author is never withheld from its own notes. The injection screen still flags about 0.08% of ordinary conversation turns, mostly pasted role prompts ("I want you to act as…"). | `MemoryFabric(withhold_hostile_sources=False)` to turn it off; review the source's other memories with `incident`. |
| **An offline peer serves withdrawn knowledge until it reconnects.** A store cannot see through a partition. | For consequential tools, `ToolRule(require_fresh=True)` with a `LeaseBook`: imported evidence needs a signed, unexpired lease from its origin, so no action relies on a withdrawal more than one lease lifetime old (`freshness.py`). Watch `doctor` and `maintain --status` for pending deliveries. |
| **Tenancy within one store is an authorisation boundary.** Someone holding the database file or the process can read every tenant. | Pick an isolation pattern (DEPLOYMENT.md, tenant isolation patterns): store, process or host per tenant. |
| **A database administrator can rewrite the log and its hash chain together.** Tampering is detected only against a checkpoint kept elsewhere. | Anchor checkpoints off the host: `memorygovfabric anchor --to git:... --to https://...` from cron, then `anchor --verify`. |
| **The action fence covers only tools run through `ActionGate.execute`.** `authorize` followed by acting separately leaves a window, and a crash mid-action records nothing. | Run protected tools through `execute`, and give them idempotency keys. |
| **Writers wait while a fenced action or a maintenance cycle holds the store**, up to about 2 seconds. | Keep tool calls short. Put agents behind one `agent-api` per store. |
| **When a premise is withdrawn, an author who had been shown it counts as dependent on it.** Their note, however worded, no longer keeps a conclusion alive, which closes paraphrase laundering. An exposed author who really did observe it independently is contested along with the copies; in testing that was about a quarter of genuine second reports. Influence outside the store leaves no exposure record and is not caught. | A contested conclusion is kept for review, not deleted: confirm it to restore it. `MemoryFabric(exposed_authors_dependent=False)` restores lineage-only independence for withdrawal. |
| **Strict evidence independence** blocks some genuinely independent evidence along with false corroboration. | Off by default; turn it on only where corroboration is the main risk. |
| **No independent security review** has taken place. | Treat security properties as tested, not certified. |

## Retrieval and memory quality

| limitation | what to do |
|---|---|
| **It does not make answers more accurate than a good retriever.** It governs what is remembered; finding the right memory is the retriever's job. | Use a trained retriever and reranker ([RETRIEVAL.md](RETRIEVAL.md)). |
| **It rarely says "I don't know".** If nothing relevant is stored, retrieval returns the closest memories. | Use `min_relevance`, or check the scores before acting. |
| **The built-in hashing embedder is weak on real text.** | `pip install ".[retrieval]"` and `MemoryFabric(..., **best_available())`, or any model through the `Embedder` protocol ([RETRIEVAL.md](RETRIEVAL.md)). |
| **Model-compiled objectives can drop alternatives** a session needed. | State the objective in the agent's prompt; use compiled filters only after review. |
| **A session summary larger than the context budget is skipped, not shortened.** | Give handoffs a budget of at least ~80 words, or retrieve the session's notes directly. |

## Scope

- **Tested on one machine** for every performance figure, on Linux, macOS
  and Windows in CI for correctness.
- **Small local models** for the model-in-the-loop checks so far. The same
  checks run on Claude (`.github/workflows/frontier-eval.yml`) once an
  `ANTHROPIC_API_KEY` repository secret is set; they have not run yet.
- **Several physical machines** have not been measured; separate processes
  and separate containers have.
- **Not on PyPI** yet. An alpha is prepared and waits on the owner's index account.
