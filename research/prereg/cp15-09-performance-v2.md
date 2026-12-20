# CP15-09 performance exercise v2: re-run after the bottleneck fixes (registered before the run)

**Why a second registration.** v1
([cp15-09-performance-v1.md](cp15-09-performance-v1.md)) ran at `4f4f3979`
and its result is frozen in
[cp15-09-performance.md](../results/cp15-09-performance.md). All 10k cells
passed. At 100k, 1 and 10 clients passed and 50 clients failed. At 1M every
latency budget failed, and 50 clients lost requests. That run named three
bottlenecks. Two have since been changed:

- the background manager held the store lock for its whole cycle (13.8 s at
  100k). It now holds the lock per task, and the whole-log health checks run
  at most every 600 s (`e99eded9`);
- lexical scoring scored every document containing the query's informative
  term (64 ms per recall at 100k, in process). Large terms are now scanned
  shortest first and stop early, with the same results (`59d8b7e8`).

The third bottleneck is unchanged: one fabric lock per process serialises
requests.

**Harness, profile and budgets: unchanged from v1.** The command is
`python -m experiments.cp15_09_perf --registration
research/prereg/cp15-09-performance-v2.md --out
research/results/cp15-09-performance-v2.json`. Sizes are 10k, 100k and 1M;
clients are 1, 10 and 50; there are three trials per cell. The mix, the
generator (seed 0), shed retries and RSS sampling are all as in v1. The
profile is `container-4cpu-16g`. The budget table is v1's, copied here
without change:

| Measure | Budget |
|---|---|
| p99 per request type (`recall`, `remember`, `fetch+verify`), pooled over the three trials | 1 client ≤ 500 ms; 10 clients ≤ 2,000 ms; 50 clients ≤ 5,000 ms |
| p95 per request type | 1 client ≤ 250 ms; 10 clients ≤ 1,000 ms; 50 clients ≤ 2,500 ms |
| Lost operations (a request not answered 200 after shed retries) | 0 in every cell |
| Aggregate throughput, mean over trials | ≥ 10 ops/s at 10 and at 50 clients |
| Peak server RSS | ≤ 80% of physical RAM at every size |
| Disk | ≤ 4,096 bytes per record |
| Recovery (process start to first served `recall`) | ≤ 10 s at 10k; ≤ 60 s at 100k; ≤ 600 s at 1M |

Each cell passes or fails on its own. A failed cell is reported, not
re-budgeted, and the v1 result stays as history.

**Decision rule for the completion ledger, fixed now.** CP02-09 is marked
done only if **every** cell and every size-level check passes on the
registered profile. Otherwise it stays in progress, and its note names the
failing cells. Neither the rule nor the profile changes after the run.

**What was known before registering.** The v1 result above. There are also
in-process timings on a store built by the same generator at 100k: a recall
took 64 ms before the lexical change and about 3 ms after it (fabric only,
no HTTP, one thread). No load has been run since v1.

**Not claimed.** As v1: one machine, one store, synthetic text. PostgreSQL
is not measured.
