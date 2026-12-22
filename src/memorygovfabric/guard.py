"""Block an action when a fact it relies on has been withdrawn.

The smallest way to use MemoryGovFabric, on top of a Qdrant collection you
already have. Nothing is migrated and nothing is written to Qdrant.

    from memorygovfabric.guard import Blocked, Guard

    guard = Guard.over_qdrant("http://localhost:6333", "facts", path="guard.db")

    hits = guard.keep(client.query_points("facts", query=vector).points)
    guard.run(set_relief_valve, "P-14", 12, because=hits[:1])

    guard.withdraw(hits[0].id, reason="vendor re-specified it", by="shift-lead")
    guard.run(set_relief_valve, "P-14", 12, because=hits[:1])   # raises Blocked

`run` calls the function only if every fact in `because` is still in Qdrant,
still says what the agent read, and has not been withdrawn. A conclusion
recorded with `conclude` is blocked when anything it was built on fails.

**What it does not do.** It checks the facts you name in `because`; it cannot
know about one you leave out. It does not judge whether a fact is true, only
whether someone withdrew it or it changed. Withdrawals are fenced: one made
through any process sharing `path` cannot land between the check and the first
two seconds of the call. An edit made directly in Qdrant is checked just
before the call, so one landing in that moment is missed.

`path` holds the audit log, including the text of every fact that was read or
cited, encrypted with a key kept in the same file unless you pass a `fabric`
configured otherwise.
"""

from __future__ import annotations

__stability__ = "experimental"

import inspect
import json
import threading
import urllib.parse
import uuid
from pathlib import Path
from typing import Any, Callable, Iterable, Mapping, Protocol, Sequence, TypeVar

from .actions import ALREADY_EXECUTED, TIMED_OUT, ActionGate, ActionPolicy, ToolRule
from .fabric import MemoryFabric
from .model import LifecycleState, Memory

T = TypeVar("T")
_CONTEXT = "guard"
_FENCE_S = 2.0


class Blocked(Exception):
    """The function was not called. `reason` is one of: withdrawn, changed,
    deleted, premise_failed, screened, unverifiable, already_run, refused."""

    def __init__(self, reason: str, message: str) -> None:
        super().__init__(message)
        self.reason = reason


class Source(Protocol):
    """Where facts live. `read` returns the current text per id; an id that no
    longer exists is left out. It raises if the store cannot be read."""

    name: str

    def read(self, ids: Sequence[Any]) -> Mapping[Any, str]: ...

    def text_of(self, payload: Mapping[str, Any]) -> str: ...


class QdrantSource:
    """Reads points by id from an existing collection, read-only."""

    def __init__(self, url: str, collection: str, *, text_field: str = "text",
                 api_key: str | None = None, timeout: float = 5.0) -> None:
        from .gateway.qdrant import QdrantProvider

        self._http = QdrantProvider(url, api_key=api_key, timeout=timeout)
        self._path = f"/collections/{urllib.parse.quote(collection, safe='')}/points"
        self.text_field = text_field
        self.name = f"qdrant:{collection}"

    def text_of(self, payload: Mapping[str, Any]) -> str:
        value: Any = payload
        for part in self.text_field.split("."):
            if not isinstance(value, Mapping) or part not in value:
                raise ValueError(f"no text at {self.text_field!r}; this point has "
                                 f"{sorted(payload)}. Pass text_field=...")
            value = value[part]
        return value if isinstance(value, str) else json.dumps(value, sort_keys=True)

    def read(self, ids: Sequence[Any]) -> dict[Any, str]:
        body = self._http._call("POST", self._path,
                                {"ids": list(ids), "with_payload": True, "with_vector": False})
        return {p["id"]: self.text_of(p.get("payload") or {}) for p in body["result"]}


def _quote(text: str) -> str:
    text = " ".join(text.split())
    return f'"{text[:99]}…"' if len(text) > 100 else f'"{text}"'


class Guard:
    """See the module docstring."""

    def __init__(self, source: Source, path: str | Path = "guard.db", *,
                 fabric: MemoryFabric | None = None) -> None:
        self.source = source
        # Only a person withdrawing a fact, or the fact changing, should block
        # an action here. The store's own opinions about plausibility and
        # about a source (here, the whole collection) are switched off.
        self.fabric = fabric or MemoryFabric(path, auto_activate=True, hold_suspicious=False,
                                             withhold_hostile_sources=False)

    @classmethod
    def over_qdrant(cls, url: str, collection: str, path: str | Path = "guard.db", *,
                    text_field: str = "text", api_key: str | None = None,
                    timeout: float = 5.0) -> "Guard":
        """Guard an existing collection. `text_field` is the payload key that
        holds the fact; dots reach into nested payloads."""
        return cls(QdrantSource(url, collection, text_field=text_field, api_key=api_key,
                                timeout=timeout), path)

    def close(self) -> None:
        self.fabric.close()

    def __enter__(self) -> "Guard":
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    # --- the four calls --------------------------------------------------

    def keep(self, hits: Iterable[T]) -> list[T]:
        """The hits an agent may still be shown: withdrawn facts are dropped."""
        self.fabric.refresh()
        return [hit for hit in hits if self._usable(self._memory(hit, {}))]

    def run(self, tool: Callable[..., T], /, *args: Any, because: Sequence[Any],
            by: str = "agent", key: str | None = None, **kwargs: Any) -> T:
        """Call `tool(*args, **kwargs)` if everything in `because` still holds.

        `because` takes search hits, point ids or `conclude` ids. Prefer hits:
        they carry the text the agent read, so an edit since then is caught.
        An exception from the tool is raised unchanged. `key` makes the call
        at-most-once: a second run with the same key is refused.
        """
        if inspect.iscoroutinefunction(tool):
            raise TypeError("pass a normal function: a coroutine would run after the check, not "
                            "inside it")
        evidence = self._evidence(because)
        name = getattr(tool, "__name__", type(tool).__name__)
        gate = ActionGate(self.fabric, ActionPolicy(
            tools={name: ToolRule(name, min_authority="untrusted", refuse_suspicious=False)},
            grants={by: frozenset({name})}))
        box: dict[str, Any] = {}
        done = threading.Event()

        def call(_key: str) -> None:
            try:
                box["result"] = tool(*args, **kwargs)
            except BaseException as exc:
                box["error"] = exc
                raise
            finally:
                done.set()

        execution = gate.execute(name, by, call, self.fabric.certify(name, evidence, by),
                                 key=key or uuid.uuid4().hex, lease_s=_FENCE_S)
        if execution.outcome == TIMED_OUT:
            done.wait()  # the fence was released; the call itself still finishes
        if not done.is_set():
            for memory_id in evidence:  # withdrawn between our check and the gate's
                self._require(memory_id)
            if execution.outcome == ALREADY_EXECUTED:
                raise Blocked("already_run", f"Blocked: {name} already ran with key {key!r}.")
            raise Blocked("refused", f"Blocked: {name} was not run "
                          f"({execution.error or ', '.join(execution.decision.reason_codes if execution.decision else [execution.outcome])}).")
        if "error" in box:
            raise box["error"]
        return box["result"]

    def withdraw(self, fact: Any, *, reason: str, by: str) -> list[str]:
        """Say a fact is wrong. Returns the text of every conclusion this blocks.

        Withdraws the text the point holds now (or the hit's text). Correct
        the point in Qdrant and the new text is usable straight away.
        """
        from . import correction

        self.fabric.refresh()
        targets = [self._memory(fact, self._live([fact]))]
        if targets == [None]:  # already deleted from Qdrant: withdraw what was read
            targets = [m.id for m in self.fabric.state.memories.values()
                       if not m.provenance.parents
                       and m.context.get(_CONTEXT) == self._mark(fact)]
            if not targets:
                raise KeyError(f"{fact!r} is not in {self.source.name} and was never read")
        before = self._active()
        for memory_id in targets:
            if memory_id in before:
                correction.apply(self.fabric, memory_id, reason=reason, actor=by)
        lost = before.keys() - self._active().keys() - set(targets)
        return [before[m].content for m in sorted(lost) if before[m].provenance.parents]

    def reinstate(self, fact: Any, *, reason: str, by: str) -> None:
        """Undo a withdrawal, or accept a fact the ingest screen held.

        Conclusions built on it stay blocked: work them out again.
        """
        self.fabric.refresh()
        memory_id = self._memory(fact, self._live([fact]))
        if memory_id is None:
            raise KeyError(f"{fact!r} is not in {self.source.name}")
        if not self._usable(memory_id):
            if self.fabric.state.memories[memory_id].lifecycle_state is LifecycleState.QUARANTINED:
                self.fabric.release(memory_id, reason=reason, actor=by)
            self.fabric.validate(memory_id, actor=by, reason=reason)

    def conclude(self, text: str, *, because: Sequence[Any], by: str = "agent") -> str:
        """Record something worked out from facts. Returns an id for `because`."""
        return self.fabric.derive(by, text, parents=self._evidence(because))

    # --- how it works ----------------------------------------------------

    def _evidence(self, because: Sequence[Any]) -> list[str]:
        """Memory ids for `because`, after checking each against Qdrant now."""
        if isinstance(because, (str, bytes)) or not because:
            raise ValueError("because needs a non-empty list of hits, point ids or conclusions")
        self.fabric.refresh()
        roots = [r for item in because for r in self._roots(item)]
        live = self._live([*(i for i in because if not self._is_conclusion(i)), *roots])
        out = []
        for item in because:
            memory_id = item if self._is_conclusion(item) else self._memory(item, live)
            if memory_id is None:
                raise Blocked("deleted", f"Blocked: point {self._id(item)} is no longer in "
                                         f"{self.source.name}.")
            self._require(memory_id)
            for checked in (self._roots(item) or [memory_id]):
                memory = self.fabric.state.memories[checked]
                now = live.get(memory.context[_CONTEXT]["id"])
                if now != memory.content:
                    what = ("is no longer in " + self.source.name if now is None
                            else "has changed since it was read")
                    raise Blocked("deleted" if now is None else "changed",
                                  f"Blocked: {self._show(checked)} {what}. Read it again.")
            out.append(memory_id)
        return list(dict.fromkeys(out))

    def _live(self, items: Iterable[Any]) -> Mapping[Any, str]:
        ids = list(dict.fromkeys(
            self.fabric.state.memories[i].context[_CONTEXT]["id"] if self._is_memory(i)
            else self._id(i) for i in items))
        if not ids:
            return {}
        try:
            return self.source.read(ids)
        except ValueError:
            raise
        except Exception as exc:
            raise Blocked("unverifiable", f"Blocked: {self.source.name} could not be read, so "
                                          f"nothing was allowed ({exc}).") from exc

    def _memory(self, item: Any, live: Mapping[Any, str]) -> str | None:
        """The memory for this point *with this text*, recorded on first sight."""
        from ._fabric.writes import _digest

        payload = item.get("payload") if isinstance(item, Mapping) else getattr(item, "payload", None)
        text = self.source.text_of(payload) if payload else live.get(self._id(item))
        if text is None:
            return None
        episode = f"{self.source.name}#{self._id(item)}"
        known = self.fabric.state.written.get((self.source.name, episode, _digest(text)))
        return known or self.fabric.remember(self.source.name, text, episode_id=episode,
                                             scope="team", context={_CONTEXT: self._mark(item)})

    def _mark(self, item: Any) -> dict[str, Any]:
        return {"source": self.source.name, "id": self._id(item)}

    @staticmethod
    def _id(item: Any) -> Any:
        if isinstance(item, Mapping):
            return item["id"]
        return getattr(item, "id", item)

    def _is_memory(self, item: Any) -> bool:
        return isinstance(item, str) and item in self.fabric.state.memories

    def _is_conclusion(self, item: Any) -> bool:
        return self._is_memory(item) and bool(self.fabric.state.memories[item].provenance.parents)

    def _roots(self, item: Any) -> list[str]:
        """The facts a conclusion rests on, at any depth."""
        if not self._is_conclusion(item):
            return []
        found: list[str] = []
        frontier, seen = [item], {item}
        while frontier:
            current = frontier.pop()
            parents = self.fabric.state.parents.get(current, ())
            if not parents:
                found.append(current)
            for parent in parents:
                if parent not in seen:
                    seen.add(parent)
                    frontier.append(parent)
        return sorted(found)

    def _active(self) -> dict[str, Memory]:
        return {m.id: m for m in self.fabric.state.memories.values() if self._usable(m.id)}

    def _usable(self, memory_id: str | None) -> bool:
        return memory_id is not None and (
            self.fabric.state.memories[memory_id].lifecycle_state is LifecycleState.ACTIVE)

    def _show(self, memory_id: str) -> str:
        """The text, with anything that looks like a secret masked."""
        from .governance.sensitive import scrub, secret_values

        text = self.fabric.state.memories[memory_id].content
        return _quote(scrub(text, secret_values(self.fabric.firewall.detector, text)))

    def _require(self, memory_id: str) -> None:
        """Raise `Blocked`, saying who withdrew what and why, unless usable."""
        if self._usable(memory_id):
            return
        from .reasons import withdrawal

        text = self._show(memory_id)
        for root in self._roots(memory_id):
            if not self._usable(root):
                who = withdrawal(self.fabric, root) or {}
                raise Blocked("premise_failed", f"Blocked: {text} was worked out from "
                              f"{self._show(root)}, which was "
                              f"withdrawn by {who.get('by')}: {who.get('reason')}.")
        who = withdrawal(self.fabric, memory_id) or {}
        original = self.fabric.state.copy_of.get(memory_id)
        if original is not None and not self._usable(original):
            who = withdrawal(self.fabric, original) or who
            raise Blocked("withdrawn", f"Blocked: {text} repeats a fact withdrawn by "
                                       f"{who.get('by')}: {who.get('reason')}.")
        if str(who.get("by")).startswith("firewall"):
            raise Blocked("screened", f"Blocked: {text} was held by the ingest screen: "
                          f"{str(who.get('reason')).split(';')[0]}. If it is fine, call "
                          "reinstate().")
        raise Blocked("withdrawn", f"Blocked: {text} was withdrawn by {who.get('by')}: "
                                   f"{who.get('reason')}.")
