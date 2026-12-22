# The guard: block actions that rely on a withdrawn fact

Five minutes, on top of a Qdrant collection you already have. The guard reads your
collection by point id. It never writes to it, and there is nothing to migrate.

```bash
pip install git+https://github.com/crakashp2905-hub/memorygovfabric.git
python examples/guard_quickstart.py        # the story below, offline, from a checkout
```

## 1. Open it

<!-- needs a server; tests/test_guard.py covers the same calls against a real Qdrant -->
```py
from memorygovfabric.guard import Blocked, Guard

guard = Guard.over_qdrant("http://localhost:6333", "facts", path="guard.db",
                          text_field="text",      # the payload key that holds the fact
                          api_key=None)
```

`text_field` can reach into nested payloads: `"metadata.body"`. LangChain writes
`page_content`. If the key is wrong, the error lists the keys the point has.

`guard.db` is a local file. Processes on one machine that share it see each other's
withdrawals at once.

## 2. Wrap the call that changes something

```py
hits = client.query_points("facts", query=vector, limit=5).points
guard.run(set_relief_valve, "P-14", 12, because=hits)
```

`run` returns what the function returns and raises what it raises. If a fact in `because` no
longer holds, the function isn't called and you get `Blocked`, with a `reason` and a
sentence you can hand back to the model.

**Which facts to pass?** All of the hits is safest: nothing slips through, but the action is also
blocked when a hit that didn't matter was withdrawn. Passing only what the model says it used
blocks less and misses more. For something you can't undo, pass all of them. When
that blocks, drop the withdrawn ones with `guard.keep(hits)` and ask the model again.

Prefer hits to bare ids. A hit carries the text the agent actually read, so an edit since
then is caught. A bare id means "whatever the point says now".

## 3. Withdraw a fact

```py
guard.withdraw(hit.id, reason="the vendor re-specified it", by="shift-lead")
```

It returns the text of every recorded conclusion that is now blocked. Correct the point in
Qdrant and the new text is usable straight away.

## The other three calls

| call | for |
|---|---|
| `guard.keep(hits)` | Drop withdrawn facts before you build the prompt |
| `guard.conclude(text, because=hits)` | Record a plan or summary. Use the returned id in `because`; it is blocked if anything under it fails |
| `guard.reinstate(fact, reason=, by=)` | Undo a withdrawal, or accept a fact the ingest screen held |

`run(..., key="order-81")` makes a call at-most-once: a second run with that key is refused,
even if the first one raised.

## Why an action was blocked

| `Blocked.reason` | meaning |
|---|---|
| `withdrawn` | Someone withdrew this fact, or one it repeats |
| `changed`, `deleted` | The point was edited or removed since it was read |
| `premise_failed` | A conclusion's underlying fact was withdrawn |
| `screened` | The text looks like a secret or an instruction to the model. `reinstate` it if it is fine |
| `unverifiable` | Qdrant could not be read, so nothing was allowed |
| `already_run`, `refused` | The key was used before, or the engine refused for the reason given |

## Another store

Anything with ids works. Pass an object with a `name`, `read(ids)` returning
`{id: current text}` without the missing ones, and `text_of(payload)`.
[examples/guard_quickstart.py](../examples/guard_quickstart.py) does it in ten lines.

## What it does not do

- **It cannot check a fact you don't name.** The [test below](#tested-with-a-real-model)
  shows what that costs.
- **It does not judge truth.** It acts on withdrawals and changes.
- **Edits made directly in Qdrant are checked just before the call**, so one landing in that
  moment is missed. Withdrawals through the guard are fenced: none can land between the
  check and the end of the call, or its first two seconds if it takes longer.
- **Other writers to `guard.db` wait** while a guarded call runs, for up to those two seconds.
- **`guard.db` keeps the text of facts you read or cite.** It is encrypted, with the key in the
  same file, so protect the file. Use a key kept elsewhere by passing your own `fabric`.
- **One machine per file.** For several, put the engine on PostgreSQL
  ([deployment](DEPLOYMENT.md)); the guard has not been tested that way.

## Guard, or your own code

We wrote the alternative ourselves, as well as we could, in
[`experiments/guard_effort.py`](../experiments/guard_effort.py): one SQLite file, no
dependency. It is 71 lines and passes 12 of the 14 behaviour checks; the guard passes all 14.

| | your own code | the guard |
|---|---|---|
| Withdrawn, edited, deleted, conclusions, undo, once-only, other processes | yes | yes |
| A withdrawn fact that comes back with different wording around it | only if it contains the exact old text | yes, when the old words are all there |
| A tamper-evident record of what ran on which facts | no | yes |
| Code you own and test | 71 lines | none |

If you need the first row only, writing it yourself is reasonable. Both versions have the same
author, so 71 is one attempt and not a measurement of developers.

## Tested with a real model

200 episodes on held-back data: real Wikipedia edits in a real Qdrant, with a small open model
(Qwen2.5-3B) choosing whether to act and naming its facts. 192 led to an action.

| check before acting | acted on a stale fact | blocked for no reason |
|---|---|---|
| none | 100% | 0% |
| the cited points still exist | 66% | 4% |
| a careful hand-written rule | 1.9% | 3.8% |
| the guard, given the facts the model cited | 1.9% | 3.8% |
| the guard, given all five hits | 0% | 52% |

The guard and the hand-written rule made the same decision every time. We set five targets
beforehand; the guard met four and **missed one**: false blocks had to be 2% or less. All of its
errors came from the model naming the wrong facts. The 52% is high because the test often
withdraws a neighbouring hit on purpose. Your agent will cite differently, so measure it.
[Rows and harness](../experiments/guard_live.py).
