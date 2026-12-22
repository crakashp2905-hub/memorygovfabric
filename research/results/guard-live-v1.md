# Guard with a real model on real edits: four gates pass, one fails

Registration: [guard-live-v1](../prereg/guard-live-v1.md). Run once on held-out, from commit
`59b921ff302e0eb44e9a0c1a5161bee1128ecc86`, seeds 20263101 to 20263105. Rows:
[guard-live-v1.json](guard-live-v1.json). Harness: `experiments/guard_live.py`.

200 episodes: real Wikipedia edits (VitaminC), a real Qdrant 1.15.1, a trained embedder and
Qwen2.5-3B-Instruct. 192 are judged. In 7 the model chose not to publish, and in 1 the
supporting fact was not retrieved.

| check before acting | acted on a stale fact | range over seeds | blocked for no reason | right decisions |
|---|---|---|---|---|
| none | 1.000 | 1.000 to 1.000 | 0.000 | 0.412 |
| cited points still exist | 0.664 | 0.636 to 0.682 | 0.038 | 0.594 |
| and their text is unchanged | 0.346 | 0.333 to 0.364 | 0.038 | 0.781 |
| and repeats nothing withdrawn (hand-written) | 0.019 | 0.000 to 0.048 | 0.038 | 0.974 |
| **guard, facts the model cited** | 0.019 | 0.000 to 0.048 | 0.038 | 0.974 |
| **guard, all five hits** | 0.000 | 0.000 to 0.000 | 0.518 | 0.786 |
| oracle | 0.000 | 0.000 to 0.000 | 0.000 | 1.000 |

| gate | limit | result | |
|---|---|---|---|
| G1 all hits, stale actions | 0 | 0 of 113 | pass |
| G2 cited facts, stale actions | ≤ 0.05 | 0.019 | pass |
| **G3 cited facts, false blocks** | ≤ 0.02 | **0.038** | **fail** |
| G4 no arm beats the oracle | | none did | pass |
| G5 median time added | ≤ 50 ms | 6.1 ms | pass |

## What it says

- **The guard is not more accurate than a careful hand-written rule.** The two made the same
  decision in all 192 episodes, as the registration expected.
- **Every error with cited facts came from the citation.** Both stale actions happened because
  the model did not name the supporting fact. All three false blocks happened because it also
  named the fact that had been withdrawn.
- **Passing every hit removed stale actions and blocked about half of the actions that were
  fine.** In all 41 of those, one of the five hits really had been withdrawn; it was not the one
  that mattered. By design, half of the should-run episodes withdraw such a neighbour, so 0.518
  describes this test and not a rate to expect in use.
- **Checking that the points exist is not enough.** It missed every edit and every re-import.

## What it does not say

- One small model, one task and one prompt. The prompt was changed once, on dev: the first
  wording missed the supporting fact in 7 of 39 judged episodes of the first dev seed. How well
  a model cites depends heavily on how it is asked, so measure it on your own agent.
- The events are staged. The edits are real, but the timing and the re-imports are ours.
- The claim's wording comes from the data set and is close to the old sentence, so retrieval
  is easier than in most systems.
- The same author wrote the guard, the hand-written rule and the harness.
