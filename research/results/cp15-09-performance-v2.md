# CP15-09 performance exercise v2: re-run after the bottleneck fixes

Registered before the run in
[cp15-09-performance-v2.md](../prereg/cp15-09-performance-v2.md). The harness,
profile and budgets are v1's, unchanged. The harness is
`python -m experiments.cp15_09_perf --registration research/prereg/cp15-09-performance-v2.md
--out research/results/cp15-09-performance-v2.json` at commit `d2b33e08`, on the
registered profile `container-4cpu-16g`: Linux x86_64, 4 vCPU, 15.7 GiB RAM,
CPython 3.13.18, SQLite on local disk. Nothing else ran on the machine during
the run. The raw results are in
[cp15-09-performance-v2.json](cp15-09-performance-v2.json). The v1 result
([cp15-09-performance.md](cp15-09-performance.md)) is kept as history.

## Result

**Every cell and every size-level check passes, at 10k, 100k and 1M
records.** In v1, 100k failed at 50 clients and 1M failed every latency
budget and lost requests at 50 clients.

| records | clients | ops/s (mean of 3), v1 → v2 | recall p95 / p99 ms | remember p95 / p99 ms | fetch+verify p95 / p99 ms | lost | verdict (v1 → v2) |
|---|---|---|---|---|---|---|---|
| 10k | 1 | 258.0 → 266.9 | 8 / 9 | 2 / 4 | 2 / 2 | 0 | pass → pass |
| 10k | 10 | 222.8 → 320.4 | 42 / 45 | 38 / 43 | 67 / 73 | 0 | pass → pass |
| 10k | 50 | 170.0 → 193.9 | 1,153 / 1,445 | 1,116 / 1,423 | 220 / 225 | 0 | pass → pass |
| 100k | 1 | 32.7 → 414.1 | 3 / 4 | 3 / 4 | 2 / 2 | 0 | pass → pass |
| 100k | 10 | 28.8 → 490.7 | 23 / 27 | 24 / 29 | 41 / 49 | 0 | pass → pass |
| 100k | 50 | 26.8 → 193.2 | 1,225 / 1,442 | 1,115 / 1,450 | 184 / 1,300 | 0 | **fail → pass** |
| 1M | 1 | 1.1 → 202.8 | 7 / 15 | 8 / 9 | 4 / 6 | 0 | **fail → pass** |
| 1M | 10 | 1.1 → 297.8 | 39 / 46 | 40 / 48 | 65 / 76 | 0 | **fail → pass** |
| 1M | 50 | 1.1 → 188.4 | 1,202 / 1,450 | 1,092 / 1,480 | 210 / 1,265 | 0 | **fail → pass** |

| records | disk B/record | peak server RSS | share of RAM | recovery (start to first served recall) |
|---|---|---|---|---|
| 10k | 1,170 | 159 MiB | 1.0% | 1.1 s |
| 100k | 1,325 | 831 MiB | 5.2% | 7.5 s |
| 1M | 1,199 | 11,025 MiB | 68.5% | 209.7 s |

The budgets are v1's: p99 ≤ 500 / 2,000 / 5,000 ms and p95 ≤ 250 / 1,000 /
2,500 ms at 1 / 10 / 50 clients; no lost operations; at least 10 ops/s at 10
and 50 clients; RSS at most 80% of RAM; at most 4,096 bytes per record;
recovery within 10 s / 60 s / 600 s.

## What changed between v1 and v2

- **The manager cycle holds the store lock per task** (`e99eded9`). In v1
  it held the lock for the whole cycle, 13.8 s at 100k, and one 1M client
  saw a `remember` p99 of 99.9 s against a p95 of 7 ms. In v2 the worst 1M
  `remember` p99 at one client is 9 ms. Whole-log health checks now run at
  most every 600 s.
- **Lexical search scans large terms shortest first and stops early**
  (`59d8b7e8`). The results are the same. In process at 100k, a recall went
  from 64 ms to about 3 ms.

## What still limits it

- **One fabric lock per process.** Throughput no longer falls with store size
  (about 190 ops/s at 50 clients at every size), but it does not grow with
  clients past 10: 50 clients get less than 10 do. The 50-client p99 is
  about 1.45 s at every size, which is queueing behind the lock and the
  32-request admission limit. That is inside the 5,000 ms budget, not free.
- **Memory.** About 11 KB of server heap per record, so 1M uses 68.5% of this
  profile's RAM. That is inside the 80% budget, with no room for a second such
  process.
- **Recovery at 1M** takes 210 s, mostly replaying the log. That is inside
  the 600 s budget.

## Not claimed

As registered: one machine, one store, synthetic text, three trials per
cell. Nothing here describes another profile, PostgreSQL, or real agent
traffic.
