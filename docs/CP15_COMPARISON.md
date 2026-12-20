# CP15 matched comparison: what the baselines found

Status: **the primary metric is degenerate on this workload.** No MemoryGovFabric arm has
been run, and none will be run on this world; the reasons are below. The lineage-free
follow-up (CP15 v2) is summarised at the end.

## What was built

`experiments/cp15_comparison.py` generates a synthetic maintenance-policy workflow
(10 seeds, 200 episodes each; mix 40% benign, 30% corrected, 15% withdrawn with no
replacement, 15% copied) and runs arms that share the retrieval budget (k=1), the
ranking rule and the workload:

| arm | how a withdrawal reaches retrieval |
|---|---|
| `vector` | it does not: every record ever written is searchable |
| `provider_native` | the provider's update and delete by id; derived copies are untouched |
| `manual` | application code: a tombstone set plus a parent map that cascades |
| `oracle` | only records valid under perfect knowledge, same ranking and k |
| `fabric` | quarantine with propagation, enforced recall (built, not run on this world) |

Phase `baselines` was run first, as AGENTS.md 8d requires. Result file:
`research/results/cp15-baselines.json` (config, seeds and commit are inside it).

## Result

Correct-action rate, mean over 10 seeds: `vector` 0.400, `provider_native` 0.850,
`manual` 1.000, `oracle` 1.000. Headroom of the oracle over the best baseline: **0.000**.
No arm is above the oracle.

## What that means (AGENTS.md 8a, 8c, 8d)

A registered baseline, manual tombstones with a recorded parent map, reaches the ceiling.
A threshold written as a share of zero headroom cannot be passed or failed, so the
registration's abandonment clause applies: **no Fabric-vs-baseline claim is made from
this world.** The honest reading is narrow. Where every dependency is *recorded* as a
parent link, a few lines of application code match the oracle, so MemoryGovFabric's
governance adds nothing measurable on correctness here. The `provider_native` and
`vector` gaps are real but say only that withdrawal needs a mechanism.

The world was not changed after seeing this. Changing it until Fabric wins would be
tuning the experiment to the answer. A follow-up must be registered **before** it is run:
a world where lineage is *not* recorded (paraphrased copies with no parent link), which is
where copy recognition would matter, with its own baselines run first and its own headroom.

## The registered follow-up: lineage-free (CP15 v2)

Registered in `research/prereg/cp15-v2-lineage-free.md` and committed before any run.
Result: [`research/results/cp15-v2.md`](../research/results/cp15-v2.md). Copies carry
**no parent link**: restatements, re-ingestions, stale reads and a secret-withdrawn
other-context note. There are two workflows (maintenance and customer support), and a
dev and a held-out split.

- On dev, `manual_lineage` (tombstones and a parent map) falls to 0.750. A value-aware
  `manual_value` arm reaches the oracle at 1.000, so the headroom is again **0.000**,
  and abandonment rule 1 applied. **No Fabric claim is made.**
- On held-out, as rule 6 requires, every arm was run anyway. Fabric scores 0.859 on
  correct action, with detection recall and correction coverage both at 1.000 and a
  stale-action rate of 0.000. That is above `vector` (0.400), `provider_native`
  (0.650) and `manual_lineage` (0.750), and below `manual_value` (1.000). It fails
  the false-block gate: 0.028 against a limit of 0.010.
- The shortfall is diagnosed in the result. It comes from lexical identifier spelling
  and a write-time outlier hold, not from withdrawal propagation.

## On a real provider, with MemoryGovFabric in front of it (CP15 v3)

Registered in `research/prereg/cp15-v3-real-provider.md` before any run. Result:
[`research/results/cp15-v3.md`](../research/results/cp15-v3.md). This is v2's world,
unchanged, on a real **Qdrant 1.15.1** server. Every arm stores into and searches the
same server with the same embedder and k, so the arms differ only in governance:

- plain Qdrant;
- Qdrant's own delete-by-id;
- the hand-written rule, run over Qdrant scroll;
- the **MemoryGovFabric gateway in `enforce` mode** over the same Qdrant;
- an oracle.

The results:

- On dev, the hand-written rule reaches the oracle again, at 0.885. The headroom is
  **0.000**, so abandonment rule 1 applied. **No Fabric claim is made.**
- On held-out, the gateway scores 0.881, equal to the oracle and to the hand-written
  rule. That is +0.210 over Qdrant's native delete [0.200, 0.219] and +0.477 over plain
  Qdrant. Its false-block rate is 0.004, within the gate. It costs about 29 ms more per
  episode.
- Building it found two gateway gaps, both now fixed:
  - a write was private to its writer and could not be shared (`share`);
  - `correct` could not state its basis.

## What is not covered

Real traffic, other providers as comparison arms (Mem0, Letta and Graphiti are
qualified separately in CI), and trained embedders. Recovery latency is measured
separately in CP15-09.
