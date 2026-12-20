"""Exposed authors are dependent on what they were shown (the S2 decision).

When a premise is withdrawn, a conclusion survives only on support that is
independent of it. Lineage and copy recognition catch a derivation and a
re-ingestion. They miss a paraphrase: an agent shown the premise that writes
the same claim in its own words, with no parent recorded, looks like a second
observer, and its note kept the conclusion alive after the premise was
withdrawn. That is exposure laundering.

The rule here closes it, by the test `independence.py` already uses for
certificates: **had the author been shown the lost premise, or anything resting
on it, before writing?** If so, that memory is not independent support for
anything the premise supported. The test is causal opportunity, not wording,
so rephrasing cannot evade it.

**What it costs, stated.** An exposed author who observed independently anyway
is indistinguishable from a copy, so their real second report stops carrying
the conclusion. S2 measured that at about a quarter of genuine second reports
(`docs/research/results/s2-launder-sim.md`). The project owner chose this cost
over the laundering hole. The conclusion is contested, not deleted: a reviewer
can resolve it, and nothing is lost.

**What it cannot see.** Influence outside the store (a conversation, a shared
document) leaves no exposure record, so it is not caught. An import counts
only the exposures its sender recorded (`context.federation.informed_by`); the
local rule here reads this store's exposure log.

Pure functions over a projection state, so the live engine
(`justification.JustificationGraph`) and the read-only preview
(`incident.supported`) apply the identical rule.
"""

from __future__ import annotations

__stability__ = "beta"

from typing import Any, Iterable


def _ancestors(state: Any, memory_id: str) -> set[str]:
    out: set[str] = set()
    frontier = list(state.parents.get(memory_id, ()))
    while frontier:
        m = frontier.pop()
        if m not in out:
            out.add(m)
            frontier.extend(state.parents.get(m, ()))
    return out


def _same_document(state: Any, memory_id: str) -> set[str]:
    """The memory and every recognised copy of it, in both directions."""
    out, frontier = {memory_id}, [memory_id]
    while frontier:
        m = frontier.pop()
        nxt = set(state.copies.get(m, ()))
        if m in state.copy_of:
            nxt.add(state.copy_of[m])
        for other in nxt - out:
            out.add(other)
            frontier.append(other)
    return out


def shown_before(state: Any, memory_id: str) -> set[str]:
    """Memories this memory's author had been shown before writing it."""
    memory = state.memories.get(memory_id)
    if memory is None:
        return set()
    author = memory.provenance.created_by
    created = state.created_seq.get(memory_id, 0)
    return {r.memory_id for r in state.exposures
            if r.exposed and r.agent_id == author and r.seq is not None
            and r.seq < created and r.memory_id != memory_id}


def exposed_to(state: Any, candidate: str, premises: Iterable[str]) -> bool:
    """Whether `candidate`'s author was shown any premise, a copy of one, or
    anything resting on one, before writing `candidate`."""
    targets: set[str] = set()
    for premise in premises:
        targets |= _same_document(state, premise)
    if not targets:
        return False
    for seen in shown_before(state, candidate):
        if seen in targets:
            return True
        lineage = _ancestors(state, seen) | {seen}
        for member in lineage:
            if _same_document(state, member) & targets:
                return True
    return False
