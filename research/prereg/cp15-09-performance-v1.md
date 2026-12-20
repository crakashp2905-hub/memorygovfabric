# CP15-09 performance exercise v1 (registered before any run)

**Question.** On one supported hardware profile, does one `agent-api` process
serving one SQLite store stay inside operator budgets at 1, 10 and 50
concurrent clients and at 10,000, 100,000 and 1,000,000 records? The
measurement covers p95/p99 latency, throughput, resident memory, disk and
recovery, as well as averages.

**Harness.** `python -m experiments.cp15_09_perf` (`experiments/cp15_09_perf.py`).
It builds the store in-process, growing it 0 → 10k → 100k → 1M with the same
generator (seed 0). At each size it then:

1. **Disk:** sums the store file and its WAL/SHM files, and reports bytes per
   record.
2. **Recovery:** starts a fresh `agent-api` server on the store. Recovery time
   runs from process start to the first 200 answer to an authenticated
   `recall`; this includes replaying the log. It also records peak RSS during
   that open.
3. **Load:** runs 1, 10 and 50 client threads against that server for three
   trials each. The mix is the P12b mix: 30% `remember`, 50% `recall` (k=5),
   20% `fetch` + `verify`. Each trial runs about 300 requests
   (`max(6, 300 // clients)` each). The server's admission limit stays at its
   default and rate limiting is off. A shed 503 is retried as a
   well-behaved client would, and its waits count in the latency. Server
   RSS is sampled every 10 ms.

Credentials are issued once, on the empty store, before building.

**Profile this registration applies to:** `container-4cpu-16g`, which is
Linux x86_64 with 4 vCPU, about 15 GiB RAM, local disk and CPython 3.13. The
harness records the profile it actually ran on. A run on any other profile is
reported against no budget.

**Budgets.** These are set as product requirements (what an agent turn and an
operator can tolerate), not fitted to a probe. Each cell passes or fails on
its own, and a failed cell is reported, not re-budgeted.

| Measure | Budget |
|---|---|
| p99 per request type (`recall`, `remember`, `fetch+verify`), pooled over the three trials | 1 client ≤ 500 ms; 10 clients ≤ 2,000 ms; 50 clients ≤ 5,000 ms |
| p95 per request type | 1 client ≤ 250 ms; 10 clients ≤ 1,000 ms; 50 clients ≤ 2,500 ms |
| Lost operations (a request not answered 200 after shed retries) | 0 in every cell |
| Aggregate throughput, mean over trials | ≥ 10 ops/s at 10 and at 50 clients |
| Peak server RSS | ≤ 80% of physical RAM at every size |
| Disk | ≤ 4,096 bytes per record |
| Recovery (process start to first served `recall`) | ≤ 10 s at 10k; ≤ 60 s at 100k; ≤ 600 s at 1M |

**What was known before registering.** Earlier runs on other machines are
recorded in `research/results/product-bench.md`: retrieval grows linearly
with store size at 20k and below, and the heap is about 17.6 KB per memory.
`research/results/cp02-09-api-load.md` shows about 340 ops/s at 200 records.
A smoke check on this profile wrote 30,000 records at about 740 writes/s and
ended at about 300 MB RSS. It ran no load, no recall at size and no recovery.

**Not claimed.** There is one machine, one store and synthetic text, so the
results describe nothing beyond this profile. PostgreSQL is not measured.
The test does not measure a crash in the middle of a write; that is covered
by the chaos tests.
