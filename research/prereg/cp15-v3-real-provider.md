# CP15 v3: the lineage-free comparison on a real provider (registered before any run)

**Why.** CP15-01 asks for a matched comparison against simple retrieval,
provider-native features, hand-written governance, and a provider with
MemoryGovFabric in front of it. It also asks that actual supported
configurations be compared and no absent capability invented. v2
([cp15-v2-lineage-free.md](cp15-v2-lineage-free.md),
[result](../results/cp15-v2.md)) ran everything in process.
Its `provider_native` arm *simulated* delete-by-id, and no arm put
MemoryGovFabric in front of a provider. v3 runs v2's world unchanged on a
**real Qdrant server**. Every arm stores into it and retrieves from it.

## World, splits, metrics, decision rules: v2's, unchanged

v3 uses the episode generator, mix, truth, scoring, secondary metrics and
bootstrap from `experiments/cp15_v2.py`, imported rather than copied. The
seeds are the same: dev 20262001-20262005 and held-out 20262101-20262110,
200 episodes each. The decision rules are v2's rules 1-6, verbatim in
substance:

1. **Baselines first.** On dev, run every baseline and the oracle. If a
   baseline reaches the oracle within 0.005, no Fabric claim is made.
2. **Headroom.** H = oracle − best baseline on dev. If H < 0.02, abandon as
   in rule 1.
3. **Freeze** `research/results/cp15-v3-protocol.json` before any held-out
   run.
4. **Confirm on held-out.** The claim passes only if the mean paired
   difference against the dev-named best baseline is ≥ 0.5 × H **and** the
   95% paired-bootstrap lower bound is > 0 (10,000 resamples, seed 7).
5. **Hard gates, every run:** no arm above the oracle; the Fabric false-block
   rate on benign plus benign_context is at most the best baseline's plus
   0.01.
6. **Negative results are reported in full.**

The held-out run is made, and reported in full, even when rule 1 or 2
abandons the claim, as in v2.

## What changes: the store and the arms

**Server.** Qdrant 1.15.1, the version the gateway is qualified against
(`QUALIFIED_VERSIONS`, CI job `qdrant`). It runs from the project's official
release binary on the run machine, with the version read back from the
server and recorded in each result.

**Shared by every arm.** Each arm has one Qdrant collection per episode,
which plays the part of v2's entity scope. Vectors come from the product's
`HashingEmbedder` (deterministic and local, no paid API). Every read is a
Qdrant similarity search with limit 5, and the arm uses the first hit it
allows (k = 1 for the action). The re-read rule is v2's: one re-read if the
cited record is refused at action time. **Ranking is now identical across
all arms, including the Fabric arm.** That is a stricter match than v2,
where the Fabric arm ranked with its own retrieval.

| arm | supported configuration | on a withdrawal | action-time check |
|---|---|---|---|
| `qdrant_vector` | Qdrant as deployed | nothing | none |
| `qdrant_native` | Qdrant's own delete-by-id (`POST /points/delete`) | the withdrawn point is deleted | none |
| `qdrant_manual_value` | delete-by-id plus v2's hand-written rule, run as client code over Qdrant scroll | as `qdrant_native`, and on a withdrawal *as contradicted*, every point whose normalised identifier and number both match the withdrawn one is deleted | the cited id is not deleted |
| `qdrant_fabric` | `MemoryGateway` over the same Qdrant, `enforce` mode, one gateway tenant per episode (so one collection per episode). Writes go through `write`, then the tenant's operator `share`s each write to `team`, because a gateway write is private to its writer. Withdrawals go through `correct` with the stated basis. Reads go through `search`, which withholds what the ledger does not allow | the ledger quarantines it and its recognised copies, and the gateway deletes its provider copy | `enforcer.check` on the cited memory, as in v2 |
| `qdrant_oracle` | as `qdrant_native`, with perfect knowledge | every invalid point in the episode is deleted | the cited id is not deleted |

`manual_lineage` is not an arm. The world records no parents, so a
parent-map cascade does exactly what `qdrant_native` does, and v2 reports
that arm. v2's in-process arms and result stand as they are.

**Two gateway changes were made to reach this configuration before the
registration, each with tests:**

- `correct` takes the withdrawal `basis`. Without it, the gateway could
  only withdraw for an unstated reason, so a sensitive-data withdrawal also
  took correct copies.
- `share` widens a memory's scope through the firewall. Without it, agents
  sharing a provider through the gateway could not read one another's
  memories.

Neither change was tuned to this world.

## What was known before registering

- v2's results: on dev, `manual_value` reached the oracle with lexical
  ranking. On held-out, Fabric scored 0.859 and failed the false-block gate.
- A mechanics smoke on seed 1 (outside both splits, 20 episodes) ran every
  arm end to end. It found the visibility gap that `share` fixes. Its scores
  were not looked at beyond the benign-abstain count that exposed the gap,
  and they are not reported.

Ranking now differs from v2: Qdrant cosine over hashed vectors, not token
overlap. So v2's dev numbers do not predict v3's, and the headroom is
measured fresh.

## Not claimed

One provider (Qdrant) at one version, one embedder, synthetic episodes.
Nothing about Mem0, Letta or Graphiti, or about trained embedders.
