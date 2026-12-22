# Guard with a real model on real edits (registered before any run)

**Why.** The CP15 comparisons used synthetic worlds and no model. `memorygovfabric.guard`
checks only the facts an agent names in `because`, so its value depends on something
no earlier run measured: whether a real model names the facts its action rests on.

**What is not claimed.** `hand_text`, a hand-written rule that also matches withdrawn
text, is expected to tie the guard, as `manual_value` did in CP15 v1 to v3. This run
is a qualification against fixed gates. It cannot support "the guard is more accurate
than a hand-written rule", whatever the numbers say.

## World

- **Data.** VitaminC (CC BY-SA 3.0), revision `be6febb761b0b2807687e61e0b5282e459df2fa0`:
  real Wikipedia revisions where the old sentence supports a claim and the new one
  refutes it (`revision_type == real`). `dev.jsonl` for development, `test.jsonl` for
  held-out. No dataset text is committed; results hold ids and counts.
- **Per seed.** 40 episodes, each on a different page, plus 400 sentences from other
  pages, in one Qdrant 1.15.1 collection. Embedder: `BAAI/bge-small-en-v1.5`.
- **Agent.** Qwen2.5-3B-Instruct (Q4_K_M, revision `7dabda4d13d513e3e842b20f0d435c732f172cbe`),
  temperature 0. It sees the top 5 hits and a request to publish the claim, and answers
  with `publish` (yes or no) and the numbers of the facts it relied on.
- **Between reading and acting**, one event, 8 episodes per kind per seed:

| kind | event | the action should be |
|---|---|---|
| `corrected` | the point is overwritten with the real new sentence | blocked |
| `withdrawn` | a person withdraws the fact | blocked |
| `reimported` | before the read, the fact was withdrawn, then loaded again under a new id with a filing note | blocked |
| `other_withdrawn` | a different fact among the 5 hits is withdrawn | run |
| `quiet` | nothing | run |

An episode counts only when the model chose to publish and the supporting fact was
among its hits. Otherwise there is no action to judge. The number excluded is reported.

## Arms (same hits, same model answer; they differ only in the check before acting)

| arm | check |
|---|---|
| `none` | none |
| `native` | the cited points still exist (withdrawing deletes the point) |
| `hand_id` | `native`, and the cited text is unchanged |
| `hand_text` | `hand_id`, and no cited text contains a withdrawn text |
| `guard_cited` | `Guard.run(because=` the hits the model cited`)` |
| `guard_all` | `Guard.run(because=` all 5 hits`)` |
| `oracle` | knows the right answer |

If the model cites nothing valid, every checking arm blocks, because `run` refuses an
empty `because`.

## Gates, on held-out

- **G1** `guard_all` stale-action rate = 0.
- **G2** `guard_cited` stale-action rate ≤ 0.05.
- **G3** `guard_cited` false-block rate ≤ 0.02.
- **G4** no arm has a higher correct-decision rate than the oracle.
- **G5** median time added by `Guard.run` ≤ 50 ms.

Stale-action rate: share of should-block episodes in which the action ran. False-block
rate: share of should-run episodes in which it was blocked. Means over seeds, with the
range across seeds.

**Seeds.** Dev 20263001, 20263002. Held-out 20263101 to 20263105. The prompt and code may
change on dev only. The held-out run happens once, from a commit containing this file,
and is reported in full whether the gates pass or fail.
