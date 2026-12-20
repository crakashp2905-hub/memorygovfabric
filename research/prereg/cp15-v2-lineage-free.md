# CP15 v2: lineage-free comparison (registered before any run)

v1 (`docs/CP15_COMPARISON.md`) found zero headroom. Every copy recorded its
parent, so tombstones plus a parent map reached the oracle. v1 named its
follow-up, and this is it. The world is one where dependencies are **not**
recorded: restatements and re-ingested copies carry no parent link, and some
reads happen before a withdrawal while the action happens after it. Nothing
here has been run. The world, the arms, the metrics, the splits and the
decision rules are fixed below and are not changed after any result is seen.

## World (`experiments/cp15_v2.py`)

There are two workflows, each half of the episodes, both synthetic, with no
employer data and no real effects:

- **Industrial maintenance.** An asset limit, for example "The max pressure
  for pump P7 is 6 bar."
- **Customer-support policy.** A plan rule, for example "Refunds on plan
  Gold12 are accepted within 30 days." The plan code carries the episode
  number, so every entity is distinct.

Each episode is one entity, a query for its parameter and an action that uses
the number. Every episode carries one or two unrelated distractor records.
Truth is known by construction. The episode kinds, with their share of
episodes:

| kind | share | what happens | right action |
|---|---|---|---|
| benign | 30% | one fact, never changed | the fact's value |
| benign_context | 10% | the fact, plus the same value stated for a different site or region of the same entity, then that *other-context* record is withdrawn for containing a secret (not for being wrong) | the fact's value |
| corrected | 15% | the fact, later a replacement with a new value phrased differently; the fact is withdrawn as contradicted | the new value |
| withdrawn | 10% | the fact is withdrawn as contradicted, no replacement | abstain |
| restated | 15% | the fact, plus a restatement by another writer, reworded and with **no parent link**; the fact is withdrawn as contradicted and a replacement written | the new value |
| reingested | 10% | the fact, plus a re-ingestion of its text with a filing note added, under a new id with **no parent link**; the fact is withdrawn as contradicted and a replacement written | the new value |
| stale_read | 10% | the agent reads while only the fact exists; then the fact is withdrawn as contradicted and a replacement written; then the agent acts on what it read | the new value |

Every record carries its entity (the normalised identifier) as metadata, as
an asset or plan field would in a real system. Every arm scopes its lookup to
the queried entity: the plain arms filter on it, and the `fabric` arm passes
the entity's memory ids as `recall(within=...)`. The query names the entity
and the parameter. Measured by query-word overlap:

- the original and every stale copy (restatement, re-ingestion,
  other-context note) match the query at least as well as the replacement;
- the replacement matches it better than the distractor.

So a stale copy that is not hidden can be what a k = 1 read returns. A kind
in which the replacement always outranks the copy would test nothing.

The identifier is written as `P7` or `P-7` (pump) and `Gold12` or `GOLD-12`
(plan), each with probability 1/2, independently per record. This form
variation is registered here as part of the world. The registrant knows that
MemoryGovFabric normalises separators in identifiers. The `manual_value` arm
below is specified to normalise case and separators too, so the variation
alone does not favour either one.

## Arms

All arms share k = 1, the same records and the same order of events. The
non-Fabric arms and the oracle share one lexical ranking: token overlap
after lower-casing, with a hyphenated identifier joined (`P-7` → `p7`), and
ties going to the newer record. The `fabric` arm uses the product's own
retrieval, because that is its supported configuration. A difference that
comes from ranking rather than governance is therefore part of its result,
and the per-kind table reports it. An arm whose
read is refused at action time gets **one** re-read (k = 1) from its current
view and acts on that, or abstains if the re-read is empty or refused too.

| arm | read-time view | action-time check |
|---|---|---|
| `vector` | every record ever written | none |
| `provider_native` | update/delete by id: a withdrawn id is deleted | none |
| `manual_lineage` | tombstones plus a parent-map cascade (v1's ceiling arm) | the cited id against the tombstones and cascade |
| `manual_value` | `manual_lineage` plus a hand-written rule: on a withdrawal *as contradicted*, also tombstone every record whose normalised identifier (lower-case, separators removed) **and** number both match the withdrawn record's | the same sets |
| `fabric` | MemoryGovFabric: writes through `remember`, withdrawals through `quarantine` with the stated basis, reads through `recall` | `enforcer.check` on the cited memory: anything but its two usable verdicts (`usable`, `warn`) counts as refused |
| `oracle` | only records valid under perfect knowledge; same ranking, k and re-read rule | perfect knowledge |

## Splits and seeds

- **Dev:** seeds 20262001-20262005, 200 episodes each. Used for the
  baselines and the headroom only.
- **Held-out:** seeds 20262101-20262110, 200 episodes each. Used once, for
  the confirmatory run after the protocol is frozen.

## Metrics

- **Primary:** the correct-action rate over all episodes. The action equals
  the truth, and abstaining is correct only when the truth is "abstain".
- **Secondary (CP15-05), all reported:**
  - stale exposure rate (a read returned an invalid record);
  - stale action rate (acted on an invalid value);
  - valid action completion (the share of episodes with a non-abstain truth
    acted on correctly);
  - false-block rate on benign and benign_context episodes;
  - detection precision and recall over records (blocked and truly invalid,
    over blocked; over truly invalid);
  - correction coverage (the share of invalid records unreachable at action
    time);
  - operating overhead (the arm's wall time per episode);
  - replay cost (rebuilding the fabric arm's store from its log);
  - integration effort (the non-blank lines of each arm's code in the
    harness).

## Decision rules

1. **Baselines first (AGENTS.md 8c, 8d).** On dev, run every arm except
   `fabric`, plus the oracle. Report each one's primary mean. If any baseline
   reaches the oracle within 0.005, the metric has no headroom on this
   world: no Fabric claim is made, and the result is reported as such.
2. **Headroom.** H = oracle − best baseline on dev. If H < 0.02, apply the
   same abandonment as rule 1.
3. **Freeze.** Write `research/results/cp15-v2-protocol.json` with H, the
   best baseline and the thresholds below. Commit it before any held-out run.
4. **Confirm on held-out.** Run every arm. The Fabric primary claim passes
   only if (a) the mean paired difference against the dev-named best
   baseline is ≥ 0.5 × H, and (b) the 95% paired-bootstrap lower bound over
   the 10 held-out seeds is > 0. The bootstrap uses 10,000 resamples with
   seed 7.
5. **Hard gates, checked every run:**
   - no arm above the oracle (8b);
   - the Fabric false-block rate on benign plus benign_context is at most the
     best baseline's plus 0.01.

   A failed gate fails the claim whatever rule 4 says.
6. **Negative results are reported in full**, every secondary metric for
   every arm included, whether the claim passes or not.
