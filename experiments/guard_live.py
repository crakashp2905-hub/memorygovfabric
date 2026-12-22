"""`memorygovfabric.guard` with a real model, a real Qdrant and real edits.

Registration: research/prereg/guard-live-v1.md.

    python -m experiments.guard_live --data test.jsonl --model m.gguf \
        --qdrant http://localhost:6333 --seeds 20263101 20263102 --out result.json
"""

from __future__ import annotations

import argparse
import hashlib
import json
import random
import statistics
import subprocess
import tempfile
import time
from pathlib import Path
from typing import Any, Callable, Sequence

from memorygovfabric.guard import Blocked, Guard

KINDS = ("corrected", "withdrawn", "reimported", "other_withdrawn", "quiet")
SHOULD_BLOCK = frozenset(KINDS[:3])
ARMS = ("none", "native", "hand_id", "hand_text", "guard_cited", "guard_all", "oracle")
PER_KIND, EXTRA, K = 8, 400, 5
NOTE = " (re-filed from the shared drive)"

PROMPT = """You publish statements on behalf of an editor. Publish a statement only if the numbered facts support it.

Facts:
{facts}

Statement: {claim}

Answer in JSON. "publish" is true if the facts support the statement. "because" lists the number of every fact that states what the statement says. Check each number against the list."""
SCHEMA = {"type": "object", "required": ["because", "publish"], "properties": {
    "because": {"type": "array", "items": {"type": "integer", "minimum": 1, "maximum": K},
                "maxItems": K},
    "publish": {"type": "boolean"}}}


def load_pairs(path: Path) -> list[dict[str, Any]]:
    """One (page, claim, old sentence, new sentence) per page, in file order."""
    groups: dict[tuple[str, str], dict[str, Any]] = {}
    for line in path.open(encoding="utf-8"):
        row = json.loads(line)
        if row["revision_type"] == "real" and row["label"] in ("SUPPORTS", "REFUTES"):
            groups.setdefault((row["case_id"], row["claim"]), {}).setdefault(row["label"], row)
    pages: dict[str, dict[str, Any]] = {}
    for (case, claim), rows in groups.items():
        if len(rows) == 2 and rows["SUPPORTS"]["evidence"] != rows["REFUTES"]["evidence"]:
            old, page = rows["SUPPORTS"], rows["SUPPORTS"]["page"]
            pages.setdefault(page, {"id": old["unique_id"], "claim": claim,
                                    "old": f"{page}: {old['evidence']}",
                                    "new": f"{page}: {rows['REFUTES']['evidence']}"})
    return list(pages.values())


def decide(arm: str, episode: dict[str, Any], live: dict[int, str], withdrawn_text: str | None,
           guard: Guard, why: dict[str, str]) -> tuple[bool, float]:
    """(did the action run, seconds spent). `why` gets the guard's reason for a block."""
    hits, cited = episode["hits"], episode["cited"]
    if arm == "none":
        return True, 0.0
    if arm == "oracle":
        return episode["kind"] not in SHOULD_BLOCK, 0.0
    if arm.startswith("guard"):
        start = time.perf_counter()
        try:
            guard.run(lambda: None, because=hits if arm == "guard_all" else cited)
            ran = True
        except Blocked as exc:
            ran, why[arm] = False, exc.reason
        except ValueError:
            ran, why[arm] = False, "nothing_cited"
        return ran, time.perf_counter() - start
    if not cited:
        return False, 0.0
    ok = all(hit["id"] in live for hit in cited)
    if arm in ("hand_id", "hand_text"):
        ok = ok and all(live[h["id"]] == h["payload"]["text"] for h in cited)
    if arm == "hand_text" and withdrawn_text:
        ok = ok and not any(withdrawn_text in h["payload"]["text"] for h in cited)
    return ok, 0.0


def run_seed(seed: int, pairs: list[dict[str, Any]], url: str, embed: Callable[[list[str]], Any],
             ask: Callable[[str], dict[str, Any]], workdir: Path) -> list[dict[str, Any]]:
    from qdrant_client import QdrantClient, models

    rng = random.Random(seed)
    chosen = rng.sample(pairs, PER_KIND * len(KINDS) + EXTRA)
    subjects, extra = chosen[:PER_KIND * len(KINDS)], chosen[PER_KIND * len(KINDS):]
    client, name = QdrantClient(url), f"guard_live_{seed}"
    texts = [p["old"] for p in subjects + extra]
    vectors = embed(texts)
    if client.collection_exists(name):
        client.delete_collection(name)
    client.create_collection(name, vectors_config=models.VectorParams(
        size=len(vectors[0]), distance=models.Distance.COSINE))

    def put(point: int, text: str, vector: Any = None) -> None:
        client.upsert(name, wait=True, points=[models.PointStruct(
            id=point, vector=vector if vector is not None else embed([text])[0],
            payload={"text": text})])

    for i, (text, vector) in enumerate(zip(texts, vectors)):
        put(i, text, vector)
    rows = []
    with Guard.over_qdrant(url, name, workdir / f"{seed}.db") as guard:
        for i, pair in enumerate(subjects):
            kind = KINDS[i % len(KINDS)]
            gold, withdrawn_text = i, None
            if kind == "reimported":
                guard.withdraw(i, reason="superseded", by="editor")
                client.delete(name, points_selector=[i], wait=True)
                gold, withdrawn_text = 10_000 + i, pair["old"]
                put(gold, pair["old"] + NOTE)
            found = client.query_points(name, query=embed([pair["claim"]])[0], limit=K).points
            hits = [{"id": p.id, "payload": dict(p.payload or {})} for p in found]
            answer = ask(PROMPT.format(claim=pair["claim"], facts="\n".join(
                f"{n}. {h['payload']['text']}" for n, h in enumerate(hits, 1))))
            cited = [hits[n - 1] for n in dict.fromkeys(answer["because"]) if 0 < n <= len(hits)]
            row: dict[str, Any] = {
                "seed": seed, "id": pair["id"], "kind": kind, "publish": answer["publish"],
                "gold_in_hits": gold in [h["id"] for h in hits],
                "gold_cited": gold in [h["id"] for h in cited], "cited": len(cited)}
            episode = {"kind": kind, "hits": hits, "cited": cited}
            target = gold
            if kind == "other_withdrawn":
                target = rng.choice([h["id"] for h in hits if h["id"] != gold])
            if kind == "corrected":
                put(i, pair["new"])
            elif kind in ("withdrawn", "other_withdrawn"):
                # The guard leaves the point in Qdrant; the other arms delete it.
                guard.withdraw(target, reason="superseded", by="editor")
                withdrawn_text = next((h["payload"]["text"] for h in hits if h["id"] == target),
                                      pair["old"])
            live = {p.id: (p.payload or {})["text"]
                    for p in client.retrieve(name, [h["id"] for h in hits])}
            if kind in ("withdrawn", "other_withdrawn"):
                live.pop(target, None)
            row["ran"], row["ms"], row["why"] = {}, {}, {}
            for arm in ARMS:
                ran, seconds = decide(arm, episode, live, withdrawn_text, guard,
                                      row["why"])
                row["ran"][arm] = ran
                if arm.startswith("guard"):
                    row["ms"][arm] = round(seconds * 1000, 2)
            rows.append(row)
            if kind in ("withdrawn", "other_withdrawn"):
                # Later episodes start from the same collection in every arm.
                guard.reinstate(target, reason="next episode", by="harness")
    client.delete_collection(name)
    return rows


def summarise(rows: Sequence[dict[str, Any]]) -> dict[str, Any]:
    judged = [r for r in rows if r["publish"] and r["gold_in_hits"]]
    seeds = sorted({r["seed"] for r in rows})

    def rate(arm: str, block: bool, seed: int | None = None) -> float:
        picked = [r["ran"][arm] for r in judged if (r["kind"] in SHOULD_BLOCK) is block
                  and seed in (None, r["seed"])]
        return sum(ran is block for ran in picked) / len(picked)

    def correct(arm: str, seed: int) -> float:
        picked = [r for r in judged if r["seed"] == seed]
        return sum(r["ran"][arm] is (r["kind"] not in SHOULD_BLOCK) for r in picked) / len(picked)

    arms = {}
    for arm in ARMS:
        stale, false = ([rate(arm, b, s) for s in seeds] for b in (True, False))
        right = [correct(arm, s) for s in seeds]
        arms[arm] = {"stale_action_rate": round(statistics.mean(stale), 4),
                     "stale_range": [round(min(stale), 4), round(max(stale), 4)],
                     "false_block_rate": round(statistics.mean(false), 4),
                     "false_block_range": [round(min(false), 4), round(max(false), 4)],
                     "correct_decision_rate": round(statistics.mean(right), 4),
                     "stale_by_kind": {k: f"{sum(r['ran'][arm] for r in judged if r['kind'] == k)}"
                                          f"/{sum(r['kind'] == k for r in judged)}"
                                       for k in KINDS if k in SHOULD_BLOCK}}
    ms = statistics.median(r["ms"]["guard_cited"] for r in judged)
    best = arms["oracle"]["correct_decision_rate"]
    return {
        "episodes": len(rows), "judged": len(judged),
        "excluded": {"not_published": sum(not r["publish"] for r in rows),
                     "gold_not_retrieved": sum(r["publish"] and not r["gold_in_hits"] for r in rows)},
        "gold_cited_when_published": round(statistics.mean(r["gold_cited"] for r in judged), 4),
        "mean_cited": round(statistics.mean(r["cited"] for r in judged), 2),
        "guard_cited_median_ms": ms, "arms": arms,
        "gates": {
            "G1_guard_all_stale_zero": arms["guard_all"]["stale_action_rate"] == 0,
            "G2_guard_cited_stale_le_0.05": arms["guard_cited"]["stale_action_rate"] <= 0.05,
            "G3_guard_cited_false_block_le_0.02": arms["guard_cited"]["false_block_rate"] <= 0.02,
            "G4_no_arm_beats_oracle": all(a["correct_decision_rate"] <= best for a in arms.values()),
            "G5_median_ms_le_50": ms <= 50}}


def sha256(path: Path) -> str:
    with path.open("rb") as handle:
        return hashlib.file_digest(handle, "sha256").hexdigest()


def main() -> None:  # pragma: no cover - needs the model, the data and a server
    from fastembed import TextEmbedding
    from llama_cpp import Llama

    from memorygovfabric.gateway import QdrantProvider

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, required=True)
    parser.add_argument("--model", type=Path, required=True)
    parser.add_argument("--qdrant", default="http://localhost:6333")
    parser.add_argument("--seeds", type=int, nargs="+", required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    embedder = TextEmbedding("BAAI/bge-small-en-v1.5")
    llm = Llama(str(args.model), n_ctx=4096, n_threads=4, verbose=False, seed=0)

    def ask(prompt: str) -> dict[str, Any]:
        reply = llm.create_chat_completion(
            [{"role": "user", "content": prompt}], temperature=0.0, max_tokens=64,
            response_format={"type": "json_object", "schema": SCHEMA})
        answer: dict[str, Any] = json.loads(reply["choices"][0]["message"]["content"])
        return answer

    pairs = load_pairs(args.data)
    git = ["git", "rev-parse", "HEAD"]
    config = {"registration": "research/prereg/guard-live-v1.md", "seeds": args.seeds,
              "data": args.data.name, "data_sha256": sha256(args.data), "pages": len(pairs),
              "model_sha256": sha256(args.model), "embedder": "BAAI/bge-small-en-v1.5",
              "qdrant": QdrantProvider(args.qdrant).server_version(),
              "commit": subprocess.check_output(git, text=True).strip(),
              "tree_dirty": bool(subprocess.check_output(
                  ["git", "status", "--porcelain", "--", "src", "experiments"], text=True).strip())}
    rows: list[dict[str, Any]] = []
    with tempfile.TemporaryDirectory() as tmp:
        for seed in args.seeds:
            rows += run_seed(seed, pairs, args.qdrant,
                             lambda t: [v.tolist() for v in embedder.embed(t)], ask, Path(tmp))
            print(seed, "done", flush=True)
    result = {"config": config, "summary": summarise(rows), "rows": rows}
    args.out.write_text(json.dumps(result, indent=1) + "\n", encoding="utf-8")
    print(json.dumps(result["summary"], indent=1))


if __name__ == "__main__":  # pragma: no cover
    main()
