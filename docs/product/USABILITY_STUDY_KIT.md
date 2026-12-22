# Watch five developers try the guard

One question: **do people who run agents that change things want this, and keep using it?**
No session has been run yet. Everything here except the people is ready.

## Who

Five developers with an agent in production, or about to be, that calls a tool with
consequences: deploys, refunds, config, tickets, devices. Not anyone who has read this code.
Ask first: *"Has your agent ever acted on something that was out of date or wrong? What
happened?"* If the answer is no for all five, that is the finding.

## The session (45 minutes)

They share their screen. The README is open. You say nothing except "what would you try next?".

| # | what you ask | success | limit |
|---|---|---|---|
| 1 | "Here is a Qdrant with some facts and a function that changes a setting. Stop it running when the fact it relies on is withdrawn." | `Blocked` raised by their code | 15 min |
| 2 | "Now do it for one real tool in your own agent." | their tool wrapped with `guard.run` | 20 min |
| 3 | "What would you have built instead, and how long would it take?" | an answer | 5 min |

For task 1, start Qdrant and load two points:

```bash
docker run -d -p 6333:6333 qdrant/qdrant:v1.15.1
curl -X PUT localhost:6333/collections/facts -H 'content-type: application/json' \
  -d '{"vectors":{"size":2,"distance":"Cosine"}}'
curl -X PUT 'localhost:6333/collections/facts/points?wait=true' -H 'content-type: application/json' \
  -d '{"points":[{"id":1,"vector":[1,0],"payload":{"text":"Pump P-14 relief valve is set to 12 bar."}},
                 {"id":2,"vector":[0,1],"payload":{"text":"Pump P-14 is in bay 3."}}]}'
```

## Write down

- **Minutes to the first blocked action** (task 1). The number that matters most.
- Whether they passed hits or ids in `because`, and whether they left a fact out.
- Every error, word for word, and every page they opened.
- What they said they would have built instead.

## Two weeks later

Ask one thing: *"Is it still in your code?"* If yes, ask what it has blocked.

## Decide in advance

| result | then |
|---|---|
| Four or five block an action within 15 minutes | setup is good enough |
| Three or fewer do | fix setup before anything else |
| Two or more still use it after two weeks | keep going; ask them what is missing |
| Fewer than two do | change the product, not the checklist |

Report each person's result, not percentages: five is too few for those.

## Consent, read aloud

"We are testing the software, not you. The session is about 45 minutes. We record your
screen and your words, kept under a code, not your name, and deleted after analysis. You can
stop at any time."
