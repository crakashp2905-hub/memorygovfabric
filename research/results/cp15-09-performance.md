# CP15-09 performance exercise: 1/10/50 clients at 10k/100k/1M records

> **Re-run under a second registration:** [cp15-09-performance-v2.md](cp15-09-performance-v2.md).
> After the manager-lock and lexical-scan fixes, every cell passes at every size.
> This v1 report is kept unchanged below as history.

Registered before any run in
[cp15-09-performance-v1.md](../prereg/cp15-09-performance-v1.md); the budgets
below are the registered ones, unchanged. The harness is
`python -m experiments.cp15_09_perf` at commit `4f4f3979`, on the
registered profile `container-4cpu-16g`: Linux x86_64, 4 vCPU, 15.7 GiB RAM,
CPython 3.13.18, SQLite on local disk. The raw results are in
[cp15-09-performance.json](cp15-09-performance.json). Each cell has three
trials of about 300 requests; the percentiles are pooled over the trials.

## Result

**10k passes every budget. 100k passes at 1 and 10 clients and fails at 50.
1M fails every latency budget, even with one client, and loses requests at
50.** Disk, RSS and recovery pass at every size.

| records | clients | ops/s (mean of 3) | recall p95 / p99 ms | remember p95 / p99 ms | fetch+verify p95 / p99 ms | lost | verdict |
|---|---|---|---|---|---|---|---|
| 10k | 1 | 258.0 | 7 / 8 | 2 / 2 | 2 / 2 | 0 | pass |
| 10k | 10 | 222.8 | 59 / 65 | 53 / 58 | 98 / 102 | 0 | pass |
| 10k | 50 | 170.0 | 1,219 / 1,472 | 1,120 / 1,474 | 308 / 1,255 | 0 | pass |
| 100k | 1 | 32.7 | 71 / 78 | 4 / 5 | 3 / 3 | 0 | pass |
| 100k | 10 | 28.8 | 505 / 579 | 432 / 507 | 749 / 854 | 0 | pass |
| 100k | 50 | 26.8 | 7,464 / 8,513 | 1,729 / 8,340 | 2,749 / 7,575 | 0 | **fail** (p95/p99) |
| 1M | 1 | 1.1 | 858 / 897 | 7 / 99,921 | 3 / 3 | 0 | **fail** (recall p95/p99, remember p99) |
| 1M | 10 | 1.1 | 7,161 / 112,190 | 6,251 / 107,067 | 107,350 / 109,208 | 0 | **fail** (every latency, throughput) |
| 1M | 50 | 1.1 | 119,272 / 141,081 | 113,081 / 121,682 | 132,123 / 141,798 | 184 | **fail** (every latency, throughput, lost operations) |

| records | disk B/record | peak server RSS | share of RAM | recovery (start to first served recall) | build writes/s |
|---|---|---|---|---|---|
| 10k | 1,170 | 158 MiB | 1.0% | 1.8 s | 1,303 |
| 100k | 1,325 | 849 MiB | 5.3% | 7.1 s | 1,203 |
| 1M | 1,199 | 11,025 MiB | 68.5% | 213.1 s | 1,158 |

The budgets are p99 ≤ 500 / 2,000 / 5,000 ms and p95 ≤ 250 / 1,000 / 2,500 ms
at 1 / 10 / 50 clients, no lost operations, at least 10 ops/s at 10 and 50
clients, RSS at most 80% of RAM, at most 4,096 bytes per record, and recovery
within 10 s / 60 s / 600 s.

## What limits it

- **One fabric lock per process serialises requests.** Latency at 10 and
  50 clients is mostly queueing behind it. Throughput is flat across client
  counts at each size (258 → 170, 33 → 27, 1.1 → 1.1 ops/s), so added clients
  wait rather than run.
- **Lexical scoring is the remaining cost of a recall.** It scores every
  document that shares a query term. The generator puts "seal" and "site" in
  every record, so this is close to a worst case. A profile at 100k after the
  fixes below put most of a recall in `LexicalIndex.search` and `score`. A
  pruned or impact-ordered posting list is the open fix; it is not done.
- **At 1M, something stalls requests for about 100 s.** One client saw a
  `remember` p99 of 99.9 s while its p95 was 7 ms. That is a periodic stall,
  not queueing. The background manager runs every 60 s and holds the store's
  lock for its whole cycle (`manager.py`, `run_once`). Timed separately on
  stores built by the same generator (`MemoryManager.run_once`), one cycle
  took 0.78 s at 10k and 13.8 s at 100k. At 100k the parts were `health`
  6.2 s (the doctor's full replay 3.8 s and chain check 1.6 s), `conflicts`
  3.0 s, `audit` 3.0 s and `retention` 0.9 s. The cycle grows faster than the
  store, so at 1M it plausibly takes more than the observed stall. It was not
  timed at 1M itself. The open fix: run the full-store checks less often, or
  on their own read-only connection outside the lock. Either changes how
  fresh health reports are, so it is a design decision, not done here.
- **Memory.** About 11 KB of server heap per record (11 GiB at 1M). That is
  inside the RSS budget on this profile and leaves no room for two such
  processes.

## Fixes made during the exercise (each found by profiling these runs)

The registration fixed the budgets, not the code. Each fix below was
profiled, tested and committed before the next run, and the earlier runs are
kept as history.

| run | commit | what it measured | what it found |
|---|---|---|---|
| 0 | `3a1d8cf0` | 10k, and 100k recovery only ([log](cp15-09-performance-run0-3a1d8cf0.txt)); stopped | 88% of server time was `consensus.support` parsing every memory per badged result; the claim cache (32,768) was smaller than the store. Fixed: candidates come from the incremental claim index (`tests/test_consensus_index.py` checks it against the full scan) |
| 1 | `6aaf0eaa` | 10k and 100k ([json](cp15-09-performance-run1-6aaf0eaa.json)); stopped at 1M | the build hit the store's default 1,000,000-memory cap because the load had added records. Fixed in the harness: sizes are exact totals and the server's `--max-memories` sits above them |
| 2 | `bd078388` | 10k and 100k ([json](cp15-09-performance-run2-bd078388.json)); killed at 1M | `retrieve` listed every eligible memory only to count them (fixed: `Eligible.count_upto`). The harness kept the builder's ~8 GB heap beside the 1M server and was killed for lack of memory (fixed: each size is built in a child process) |
| 3 | `4f4f3979` | everything: this report | as above |

## Deviations from the registration

- The registration says the store grows with "the same generator (seed
  0)". From run 3, record *i* is drawn from `Random(i)` so that it does not
  depend on which process wrote it. The text templates and distribution are
  the same.
- The registration does not mention the store cap. The server runs with
  `--max-memories` 50,000 above each size, so the load's own writes are not
  refused at 1M. This is an operator setting, not a budget.
- Load writes count towards the next size, so each size is an exact total
  when its measurements start. Each size's load then added about 800 records.

## Not claimed

The run used one machine, one store and synthetic text. PostgreSQL was not
measured. It does not test a crash in the middle of a write; the chaos tests
cover that. There is one run of the registered configuration at its commit,
so the trial-to-trial spread is in the JSON (`ops_per_s_by_trial`), and
nothing here is an interval over machines.
