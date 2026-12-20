"""Evidence independence from exposure: who could have copied whom.

Research direction S2 (`docs/research/prereg/s2-evidence-independence.md`).

## The gap

Corroboration needs independent sources. The store tells copies apart from
independent reports in two ways, and both look at what was *written*:

- **lineage** (`source_root`): a conclusion derived from a premise shares the
  premise's root;
- **content** (`duplicates`): a re-ingested document is a term subset of its
  original.

A paraphrase passes both. An agent that read report A and writes "the pump at
site 4 is failing" in its own words, with no parent recorded, is a second root
and a second vote. That is copy laundering. Run through a second store it
also loses its connection to A: the copy that arrives names only the store it
came through.

## What this adds

The store already logs every exposure, with its propensity, because causal
credit needs it (AGENTS.md principle 4). That record answers a different
question from wording: **had this memory's author been shown that evidence
before writing it?** If B's author was exposed to A, or to anything resting on
A's source, before B existed, then B is not independent of A, however B is
worded. The test is causal opportunity, not similarity, so a paraphrase cannot
evade it.

Across stores, an import carries the sources its author had been exposed to
(`context.federation.informed_by`, set by `federation.offer`), named by their
original store and id (`global_ref`). So the dependency survives the hop.

## What it cannot see, stated

- **Influence outside the store.** Two agents agreeing on a story over another
  channel leave no exposure, so the test cannot detect collusion. Nothing
  that reads only the store can.
- **An exposed author who observed independently anyway.** The test cannot
  tell that apart from a copy, so it errs toward "dependent". That costs
  corroboration that was real. S2 measures this cost as a family of its own
  rather than leaving it out.

## Where it is used

S2 did not support counting an exposed author's report as a copy: that
blocks a quarter of real second reports. So the action path uses
`Independence.corroboration`, which says neither: an exposed author's report,
or an import whose author's exposures were never recorded here, is *unknown*.
It is reported, and it never counts towards a certificate's
`min_independent_sources` (`certificates.py`, reason `independence_unknown`).
Retrieval and the firewall still do not call this.

Withdrawal goes further. When a premise is withdrawn, the project owner chose
to treat an exposed author as dependent, so a paraphrase written after being
shown the premise does not keep a conclusion alive (`exposure_dependence.py`,
used by `justification.py` and the read-only `incident.supported`). That
accepts the quarter of real second reports above as contested rather than
lost; `MemoryFabric(exposed_authors_dependent=False)` restores lineage-only
independence for withdrawal.
"""

from __future__ import annotations

__stability__ = "beta"  # promoted 2026-11-29: imported by `federation.py` (stable) and `consensus.py` (beta); see qualification/experimental-promotion-2026-11-29.json

from dataclasses import dataclass
from typing import TYPE_CHECKING, Iterable, Sequence

if TYPE_CHECKING:  # pragma: no cover
    from .fabric import MemoryFabric

Ref = tuple[str, str]
"""(store id, memory id) of an original observation, the same in every store."""

ORIGIN_KEY = "federation"

# Why a member's independence is unknown rather than established.
AUTHOR_EXPOSED = "author_exposed"
"""Its author had been shown another member's evidence first. It may be a
paraphrase or an independent observation; S2 showed the store cannot tell
which (docs/research/results/s2-launder-sim.md), so it says neither."""
EXPOSURE_UNOBSERVED = "exposure_unobserved"
"""An import whose author worked where this store keeps no exposure record (a
transcript, a document, a migrated record, a peer that sent no
`informed_by`). What it was written from is not known."""
SAME_ORIGIN = "same_origin"
"""A copy, a derivation or an import of another member's original."""


@dataclass(frozen=True)
class Corroboration:
    """How many independent sources a set of memories amounts to, and why.

    `independent` holds one member per original that counts. `dependent`
    holds members recognised as the same original as a counted one. `unknown`
    holds members whose independence the store cannot establish, with the
    reason: they are reported, and never counted as corroboration.
    """

    independent: tuple[str, ...]
    dependent: tuple[tuple[str, str], ...]
    unknown: tuple[tuple[str, str], ...]

    @property
    def count(self) -> int:
        """Independent sources, at least one whenever there is any evidence."""
        if self.independent:
            return len(self.independent)
        return 1 if self.unknown or self.dependent else 0

    def to_json(self) -> dict[str, object]:
        return {"count": self.count, "independent": list(self.independent),
                "dependent": [list(d) for d in self.dependent],
                "unknown": [list(u) for u in self.unknown]}


def global_ref(fabric: "MemoryFabric", memory_id: str) -> Ref:
    """The original observation this memory is evidence from, named portably.

    Its local source root (lineage and recognised copies resolved), and when
    that root is an import, the original store and id it was imported from.
    """
    root = fabric.source_root(memory_id)
    origin = fabric.state.memories[root].context.get(ORIGIN_KEY)
    if isinstance(origin, dict):
        named = origin.get("root")
        first: dict[str, object] = named if isinstance(named, dict) else origin
        store, original = first.get("store"), first.get("memory_id")
        if isinstance(store, str) and isinstance(original, str):
            return (store, original)
    return (fabric.store_id, root)


class Independence:
    """One store's view of which memories could have informed which.

    Built from the projection, without reading the log. Construct a fresh one
    after writes, because it does not follow the store.
    """

    def __init__(self, fabric: "MemoryFabric") -> None:
        self.fabric = fabric
        self._seen: dict[str, list[tuple[int, str]]] = {}
        for record in fabric.state.exposures:
            if record.exposed and record.agent_id is not None:
                self._seen.setdefault(record.agent_id, []).append((record.seq, record.memory_id))
        self._informed: dict[str, frozenset[Ref]] = {}

    def informed_by(self, memory_id: str) -> frozenset[Ref]:
        """The original observations this memory's author had been shown first.

        Transitive: an author who was shown P, which was itself written by
        someone shown A, was informed by A too.
        """
        if memory_id in self._informed:
            return self._informed[memory_id]
        self._informed[memory_id] = frozenset()  # a cycle resolves to what is known
        memory = self.fabric.state.memories[memory_id]
        out: set[Ref] = set()
        origin = memory.context.get(ORIGIN_KEY)
        if isinstance(origin, dict):
            # An import's author worked elsewhere, so only what it carried counts.
            for ref in origin.get("informed_by") or ():
                if isinstance(ref, (list, tuple)) and len(ref) == 2:
                    out.add((str(ref[0]), str(ref[1])))
        else:
            created = self.fabric.state.created_seq.get(memory_id, 0)
            for seq, seen in self._seen.get(memory.provenance.created_by, ()):
                if seq < created and seen != memory_id and seen in self.fabric.state.memories:
                    out.add(global_ref(self.fabric, seen))
                    out |= self.informed_by(seen)
        result = frozenset(out - {global_ref(self.fabric, memory_id)})
        self._informed[memory_id] = result
        return result

    def dependent(self, left: str, right: str) -> bool:
        """Whether either could have been written from the other's evidence."""
        a, b = global_ref(self.fabric, left), global_ref(self.fabric, right)
        if a == b:
            return True
        return a in self.informed_by(right) or b in self.informed_by(left)

    def observed(self, memory_id: str) -> bool:
        """Whether this store can see what the memory's author was shown."""
        from .model import ProvenanceMethod

        memory = self.fabric.state.memories[memory_id]
        origin = memory.context.get(ORIGIN_KEY)
        if isinstance(origin, dict):
            return "informed_by" in origin
        return memory.provenance.method is not ProvenanceMethod.IMPORTED

    def corroboration(self, memory_ids: Sequence[str]) -> Corroboration:
        """Classify each member: independent, dependent or unknown.

        Unlike `sources`, which counts an exposed author's report as a copy,
        this does not decide either way: an exposed author, or an author whose
        exposures were never recorded here, is `unknown`. Unknown members add
        nothing to the count, so a requirement of two independent sources is
        never met by a paraphrase, a summary or an import whose equivalence
        the store failed to recognise.
        """
        ids = list(dict.fromkeys(memory_ids))
        ordered = sorted(ids, key=lambda m: self.fabric.state.created_seq.get(m, 0))
        refs = {m: global_ref(self.fabric, m) for m in ids}
        independent: dict[Ref, str] = {}
        dependent: list[tuple[str, str]] = []
        unknown: list[tuple[str, str]] = []
        for m in ordered:
            if refs[m] in independent:
                dependent.append((m, SAME_ORIGIN))
                continue
            others = {refs[o] for o in ids if refs[o] != refs[m]}
            if self.informed_by(m) & others:
                unknown.append((m, AUTHOR_EXPOSED))
            elif not self.observed(m):
                unknown.append((m, EXPOSURE_UNOBSERVED))
            else:
                independent[refs[m]] = m
        # An unknown member that shares an original with a counted one is a
        # recognised copy after all.
        still: list[tuple[str, str]] = []
        for m, why in unknown:
            if refs[m] in independent:
                dependent.append((m, SAME_ORIGIN))
            else:
                still.append((m, why))
        return Corroboration(tuple(independent.values()), tuple(dependent), tuple(still))

    def sources(self, memory_ids: Sequence[str]) -> list[str]:
        """The members that count as independent sources, one per original.

        A member counts unless its author had been shown another member's
        evidence before writing it. Then it is one source deduplicated by
        original (`global_ref`). This is deliberately not "join everything
        dependent": one summary written from two independent reports depends
        on both, and joining through it would merge two real observers into
        one. The summary drops out, and the two reports still count.

        Never empty for a non-empty input. If every member was informed by
        another, which only an exposure cycle can produce, the earliest
        written stands for the set.
        """
        ids = list(dict.fromkeys(memory_ids))
        refs = {m: global_ref(self.fabric, m) for m in ids}
        kept: dict[Ref, str] = {}
        for m in ids:
            others = {refs[o] for o in ids if refs[o] != refs[m]}
            if not (self.informed_by(m) & others):
                kept.setdefault(refs[m], m)
        if not kept and ids:
            first = min(ids, key=lambda m: self.fabric.state.created_seq.get(m, 0))
            return [first]
        return list(kept.values())


def independent_sources(fabric: "MemoryFabric", memory_ids: Iterable[str]) -> int:
    """How many independent sources these memories amount to."""
    return len(Independence(fabric).sources(list(memory_ids)))
