"""CP15-09: latency, throughput, memory, disk and recovery at 10k/100k/1M records.

Registered before running: research/prereg/cp15-09-performance-v1.md. One
`agent-api` process serves one SQLite store. At each size the store is grown
in-process with a seeded generator. A fresh server is then started, and its
start to first served recall is the recovery time. 1, 10 and 50 client
threads then run the P12b mix for three trials each. Every cell is judged
against the registered budget for the profile it ran on.

    python -m experiments.cp15_09_perf                       # the registered run
    python -m experiments.cp15_09_perf --sizes 2000 --trials 1 --quick   # smoke
"""

from __future__ import annotations

import argparse
import json
import os
import platform
import random
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request
from pathlib import Path
from typing import Any

from experiments.p12_load import _pct
from experiments.p12b_api_load import (
    CLI, ROOT, TOPICS, agent_loop, free_port, post, subprocess_env,
)

SIZES = (10_000, 100_000, 1_000_000)
CLIENTS = (1, 10, 50)
TRIALS = 3
REQUESTS_PER_TRIAL = 300
PROFILE = "container-4cpu-16g"

P99_BUDGET_MS = {1: 500.0, 10: 2000.0, 50: 5000.0}
P95_BUDGET_MS = {1: 250.0, 10: 1000.0, 50: 2500.0}
THROUGHPUT_BUDGET = 10.0            # ops/s, at 10 and 50 clients
RSS_SHARE_BUDGET = 0.80             # of physical RAM
DISK_BUDGET_BYTES = 4096            # per record
RECOVERY_BUDGET_S = {10_000: 10.0, 100_000: 60.0, 1_000_000: 600.0}
OPS = ("remember", "recall", "fetch+verify")


def machine_profile() -> dict[str, Any]:
    import psutil

    ram = psutil.virtual_memory().total
    cpus = os.cpu_count() or 0
    name = (PROFILE if platform.system() == "Linux" and platform.machine() == "x86_64"
            and cpus == 4 and 14 * 2**30 <= ram <= 17 * 2**30 else None)
    return {"profile": name, "system": platform.system(), "machine": platform.machine(),
            "cpus": cpus, "ram_bytes": ram, "python": platform.python_version()}


def record_text(rng: random.Random, i: int) -> str:
    topic = rng.choice(TOPICS)
    return (f"{topic} unit {rng.randrange(5000)} at site {i % 97}: the {topic} seal "
            f"was replaced on visit {i}; reading {rng.randrange(1000)}")


def grow(db: str, start: int, stop: int, rng: random.Random | None = None) -> dict[str, Any]:
    """Append records start..stop-1; report write rate and builder RSS.

    With no `rng`, record i is drawn from `Random(i)`, so the text does not
    depend on how the growth is split across processes.
    """
    import psutil

    from memorygovfabric import MemoryFabric

    from memorygovfabric.limits import Limits

    fabric = MemoryFabric(db, auto_activate=True, limits=Limits(max_memories=headroom(stop)))
    # Grow to an exact total: the load's own `remember`s count towards it.
    start = max(start, len(fabric.state.memories))
    began = time.perf_counter()
    for i in range(start, stop):
        fabric.remember(f"ag_seed{i % 13}",
                        record_text(rng if rng is not None else random.Random(i), i),
                        scope="team")
    took = time.perf_counter() - began
    rss = psutil.Process().memory_info().rss
    fabric.close()
    return {"records_written": stop - start, "seconds": took,
            "writes_per_s": (stop - start) / took if took else 0.0, "builder_rss_bytes": rss}


def grow_in_child(db: str, stop: int) -> dict[str, Any]:
    """`grow` in a child process, whose heap is freed when it exits.

    Growing in the harness's own process kept about 8 GB of heap after a 1M
    build. With the 1M server beside it, the kernel killed the harness for
    lack of memory (run 2, bd078388).
    """
    out = subprocess.run([sys.executable, "-m", "experiments.cp15_09_perf", "--grow", db,
                          str(stop)], capture_output=True, text=True, cwd=ROOT,
                         env=subprocess_env(), check=True)
    return json.loads(out.stdout.strip().splitlines()[-1])


def headroom(size: int) -> int:
    """The store cap for a size: above it, so the load's writes are not refused.

    The default cap is exactly 1,000,000 (`limits.py`), and the first registered
    run stopped there because the load phases had added records. The cap is an
    operator setting (`--max-memories`), not a budget.
    """
    return size + 50_000


def disk_bytes(db: str) -> int:
    return sum(os.path.getsize(p) for p in (db, db + "-wal", db + "-shm") if os.path.exists(p))


def issue(db: str, agents_file: str, clients: int) -> list[str]:
    bearers = []
    for n in range(clients):
        out = subprocess.run(CLI + ["--db", db, "agent-api-issue", "--agents-file", agents_file,
                                    "--agent", f"ag_{n}", "--ttl", str(7 * 86400)],
                             capture_output=True, text=True, cwd=ROOT, env=subprocess_env(),
                             timeout=120)
        lines = out.stdout.strip().splitlines()
        if out.returncode != 0 or not lines:
            raise RuntimeError(f"credential issuance failed: {out.stderr.strip()}")
        bearers.append(lines[-1])
    return bearers


class Server:
    """One agent-api process; start() measures recovery to the first served recall."""

    def __init__(self, db: str, agents_file: str, cap: int = 1_000_000) -> None:
        self.db, self.agents_file, self.port = db, agents_file, free_port()
        self.cap = cap
        self.proc: subprocess.Popen[bytes] | None = None
        self.samples: list[int] = []
        self._stop = threading.Event()

    def start(self, bearer: str, limit_s: float) -> dict[str, Any]:
        import psutil

        began = time.perf_counter()
        self.proc = subprocess.Popen(
            CLI + ["--db", self.db, "agent-api", "--agents-file", self.agents_file,
                   "--port", str(self.port), "--rate-limit", "0",
                   "--max-memories", str(self.cap)],
            cwd=ROOT, env=subprocess_env(), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        process = psutil.Process(self.proc.pid)

        def sample() -> None:
            while not self._stop.wait(0.01):
                try:
                    self.samples.append(process.memory_info().rss)
                except psutil.Error:
                    return

        threading.Thread(target=sample, daemon=True).start()
        deadline = began + limit_s
        while time.perf_counter() < deadline:
            if self.proc.poll() is not None:
                raise RuntimeError(f"server exited with {self.proc.returncode} while opening")
            try:
                urllib.request.urlopen(f"http://127.0.0.1:{self.port}/v1/health", timeout=1)
            except Exception:  # noqa: BLE001 - polling a server that is starting
                time.sleep(0.05)
                continue
            status, _ = post(self.port, "recall", {"query": "pump seal site", "k": 5}, bearer)
            if status == 200:
                return {"recovery_s": time.perf_counter() - began,
                        "rss_after_open_bytes": max(self.samples or [0])}
            time.sleep(0.05)
        return {"recovery_s": None, "timed_out_after_s": limit_s,
                "rss_after_open_bytes": max(self.samples or [0])}

    def peak_since(self, mark: int) -> int:
        return max(self.samples[mark:] or [0])

    def stop(self) -> None:
        self._stop.set()
        if self.proc is not None:
            self.proc.terminate()
            try:
                self.proc.wait(timeout=60)
            except subprocess.TimeoutExpired:
                self.proc.kill()


def load(server: Server, bearers: list[str], clients: int, trial: int) -> dict[str, Any]:
    per_client = max(6, REQUESTS_PER_TRIAL // clients)
    records: list[tuple[str, float, int]] = []
    shed: list[int] = []
    barrier = threading.Barrier(clients + 1)
    mark = len(server.samples)
    threads = [threading.Thread(target=agent_loop, args=(
        server.port, bearers[n], 1_000 * trial + n, barrier, records, per_client, shed))
        for n in range(clients)]
    for t in threads:
        t.start()
    barrier.wait()
    began = time.perf_counter()
    for t in threads:
        t.join()
    wall = time.perf_counter() - began
    ok = sum(1 for r in records if r[2] == 200)
    return {"clients": clients, "trial": trial, "requests": len(records), "ok": ok,
            "lost": len(records) - ok, "shed_retries": len(shed), "wall_s": wall,
            "ops_per_s": ok / wall if wall else 0.0, "server_rss_peak_bytes": server.peak_since(mark),
            "latencies_ms": {op: [r[1] for r in records if r[0] == op] for op in OPS}}


def judge(size: int, clients: int, trials: list[dict[str, Any]],
          budgeted: bool) -> dict[str, Any]:
    pooled = {op: [x for t in trials for x in t["latencies_ms"][op]] for op in OPS}
    lat = {op: {"n": len(v), "p50": _pct(v, 0.5), "p95": _pct(v, 0.95), "p99": _pct(v, 0.99),
                "mean": (sum(v) / len(v)) if v else None} for op, v in pooled.items()}
    throughput = sum(t["ops_per_s"] for t in trials) / len(trials)
    lost = sum(t["lost"] for t in trials)
    checks: dict[str, bool | None] = {}
    budgeted = budgeted and size in SIZES and clients in P99_BUDGET_MS
    if budgeted:
        for op in OPS:
            if lat[op]["n"]:
                checks[f"{op}_p99"] = lat[op]["p99"] <= P99_BUDGET_MS[clients]
                checks[f"{op}_p95"] = lat[op]["p95"] <= P95_BUDGET_MS[clients]
        checks["no_lost_operations"] = lost == 0
        if clients in (10, 50):
            checks["throughput"] = throughput >= THROUGHPUT_BUDGET
    return {"size": size, "clients": clients, "trials": len(trials),
            "requests": sum(t["requests"] for t in trials), "lost": lost,
            "shed_retries": sum(t["shed_retries"] for t in trials),
            "ops_per_s_mean": throughput,
            "ops_per_s_by_trial": [t["ops_per_s"] for t in trials],
            "server_rss_peak_bytes": max(t["server_rss_peak_bytes"] for t in trials),
            "latency_ms": lat, "checks": checks,
            "passed": all(checks.values()) if budgeted else None}


def run(sizes: tuple[int, ...], clients: tuple[int, ...], trials: int,
        checkpoint: Any = None,
        registration: str = "research/prereg/cp15-09-performance-v1.md") -> dict[str, Any]:
    import psutil

    machine = machine_profile()
    budgeted = machine["profile"] == PROFILE
    ram = machine["ram_bytes"]
    out: dict[str, Any] = {"registration": registration,
                           "machine": machine, "budgeted": budgeted, "sizes": []}
    with tempfile.TemporaryDirectory() as tmp:
        db = os.path.join(tmp, "perf.db")
        agents_file = os.path.join(tmp, "agents")
        with open(agents_file, "w") as fh:
            for n in range(max(clients)):
                fh.write(f"ag_{n}:tn_default:{os.urandom(32).hex()}\n")
        from memorygovfabric import MemoryFabric

        MemoryFabric(db, auto_activate=True).close()
        bearers = issue(db, agents_file, max(clients))
        for size in sizes:
            print(f"[cp15-09] growing to {size:,}", flush=True)
            built = grow_in_child(db, size)
            row: dict[str, Any] = {"size": size, "build": built, "disk_bytes": disk_bytes(db)}
            row["disk_bytes_per_record"] = row["disk_bytes"] / size
            server = Server(db, agents_file, headroom(size))
            try:
                limit = max(120.0, 3 * RECOVERY_BUDGET_S.get(size, 60.0))
                row["recovery"] = rec = server.start(bearers[0], limit)
                print(f"[cp15-09] {size:,}: recovered in {rec['recovery_s']}", flush=True)
                if rec["recovery_s"] is not None:
                    cells = []
                    for c in clients:
                        runs = [load(server, bearers, c, t) for t in range(trials)]
                        cell = judge(size, c, runs, budgeted)
                        cells.append(cell)
                        print(f"[cp15-09] {size:,} x {c}: {cell['ops_per_s_mean']:.1f} ops/s "
                              f"recall p99 {cell['latency_ms']['recall']['p99']:.0f} ms "
                              f"passed={cell['passed']}", flush=True)
                    row["cells"] = cells
            finally:
                server.stop()
            peak = max([row["recovery"]["rss_after_open_bytes"]]
                       + [c["server_rss_peak_bytes"] for c in row.get("cells", [])])
            row["server_rss_peak_bytes"] = peak
            row["server_rss_share_of_ram"] = peak / ram
            if budgeted and size in RECOVERY_BUDGET_S:
                rb = RECOVERY_BUDGET_S.get(size)
                rs = row["recovery"]["recovery_s"]
                row["checks"] = {
                    "rss": peak / ram <= RSS_SHARE_BUDGET,
                    "disk": row["disk_bytes_per_record"] <= DISK_BUDGET_BYTES,
                    "recovery": (rs is not None and rb is not None and rs <= rb),
                }
            # Load `remember`s add records after the size is reached; the next size
            # counts them towards its total.
            row["records_added_by_load"] = sum(
                c["latency_ms"]["remember"]["n"] for c in row.get("cells", []))
            out["sizes"].append(row)
            if checkpoint is not None:
                checkpoint(out)
        out["builder_rss_final_bytes"] = psutil.Process().memory_info().rss
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--sizes", type=int, nargs="+", default=list(SIZES))
    ap.add_argument("--clients", type=int, nargs="+", default=list(CLIENTS))
    ap.add_argument("--trials", type=int, default=TRIALS)
    ap.add_argument("--quick", action="store_true", help="print only; write nothing")
    ap.add_argument("--grow", nargs=2, metavar=("DB", "TOTAL"), help=argparse.SUPPRESS)
    ap.add_argument("--out", default=str(ROOT / "research/results/cp15-09-performance.json"))
    ap.add_argument("--registration", default="research/prereg/cp15-09-performance-v1.md")
    args = ap.parse_args(argv)
    if args.grow:
        print(json.dumps(grow(args.grow[0], 0, int(args.grow[1]))))
        return 0
    commit = subprocess.run(["git", "rev-parse", "HEAD"], capture_output=True, text=True,
                            cwd=ROOT).stdout.strip()

    def write(result: dict[str, Any], complete: bool = False) -> str:
        result["commit"] = commit
        result["complete"] = complete
        text = json.dumps(result, indent=2, sort_keys=True)
        if not args.quick:
            Path(args.out).write_text(text + "\n", encoding="utf-8")
        return text

    result = run(tuple(args.sizes), tuple(args.clients), args.trials, checkpoint=write,
                 registration=args.registration)
    text = write(result, complete=True)
    print(text if args.quick else f"wrote {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
