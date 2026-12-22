"""The README's story, offline: a fact is withdrawn and the action is blocked.

    python examples/guard_quickstart.py

With your own Qdrant, replace `Guard(Facts(), ...)` with
`Guard.over_qdrant("http://localhost:6333", "your_collection", path="guard.db")`.
"""

from __future__ import annotations

from memorygovfabric.guard import Blocked, Guard


class Facts:
    """Any store works: give it a name, a `read` by id and a `text_of` a payload."""

    name = "demo-facts"
    rows = {1: "Pump P-14 relief valve is set to 12 bar.", 2: "Pump P-14 is in bay 3."}

    def read(self, ids):
        return {i: self.rows[i] for i in ids if i in self.rows}

    def text_of(self, payload):
        return payload["text"]


def set_relief_valve(pump: str, bar: int) -> None:
    print(f"   {pump} set to {bar} bar")


def main() -> int:
    print("DEMO ONLY: a dictionary stands in for the vector store; no model.")
    facts = Facts()
    with Guard(facts, ":memory:") as guard:
        print("1. The agent reads a fact, plans on it, and acts.")
        plan = guard.conclude("Restart P-14 at 12 bar.", because=[1, 2])
        guard.run(set_relief_valve, "P-14", 12, because=[1])

        print("2. The vendor says 12 bar was wrong. Withdrawing the fact also blocks:")
        for conclusion in guard.withdraw(1, reason="the vendor re-specified it", by="shift-lead"):
            print("  ", conclusion)

        print("3. The same action, and the plan, a minute later.")
        blocked = 0
        for because in ([1], [plan]):
            try:
                guard.run(set_relief_valve, "P-14", 12, because=because)
            except Blocked as why:
                blocked += 1
                print("  ", why)

        print("4. The point is corrected, and work goes on.")
        facts.rows = {**facts.rows, 1: "Pump P-14 relief valve is set to 10 bar."}
        guard.run(set_relief_valve, "P-14", 10, because=[1])
    return 0 if blocked == 2 else 1


if __name__ == "__main__":
    raise SystemExit(main())
