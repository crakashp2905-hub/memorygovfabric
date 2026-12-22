"""What it takes to write `memorygovfabric.guard` yourself.

`HandGuard` is a serious hand-written version: one SQLite file, no dependency. Both it
and `Guard` are held to `CHECKS`, the same list of behaviours. The output is which
checks each passes and how many lines of code the application then owns.

    python -m experiments.guard_effort

Both versions have the same author, so the line count is an estimate of one competent
attempt, not a measurement of developers. Watching real developers do it is the job of
docs/product/USABILITY_STUDY_KIT.md.
"""

from __future__ import annotations

import inspect
import io
import json
import sqlite3
import tempfile
import threading
import tokenize
from pathlib import Path
from typing import Any, Callable, Mapping, Sequence

from memorygovfabric.guard import Guard


class Facts:
    """A stand-in for a vector store: id -> text."""

    name = "facts"

    def __init__(self) -> None:
        self.rows: dict[Any, str] = {}
        self.down = False

    def read(self, ids: Sequence[Any]) -> dict[Any, str]:
        if self.down:
            raise ConnectionError("store is down")
        return {i: self.rows[i] for i in ids if i in self.rows}

    def text_of(self, payload: Mapping[str, Any]) -> str:
        return str(payload["text"])

    def hit(self, i: Any) -> dict[str, Any]:
        return {"id": i, "payload": {"text": self.rows[i]}}


class HandGuard:
    def __init__(self, source: Any, path: Any) -> None:
        self.source = source
        self.lock = threading.RLock()
        self.db = sqlite3.connect(path, isolation_level=None, check_same_thread=False, timeout=5)
        self.db.executescript("""
            CREATE TABLE IF NOT EXISTS withdrawn(text TEXT PRIMARY KEY, reason TEXT, who TEXT);
            CREATE TABLE IF NOT EXISTS conclusion(id INTEGER PRIMARY KEY, text TEXT, because TEXT);
            CREATE TABLE IF NOT EXISTS ran(key TEXT PRIMARY KEY);""")

    def close(self) -> None:
        self.db.close()

    def _facts(self, because: Sequence[Any]) -> list[tuple[Any, str | None]]:
        """(point id, text as read) for every fact underneath `because`."""
        out: list[tuple[Any, str | None]] = []
        for item in because:
            if isinstance(item, str) and item.startswith("conclusion:"):
                row = self.db.execute("SELECT because FROM conclusion WHERE id=?",
                                      (int(item.split(":")[1]),)).fetchone()
                out += [(i, t) for i, t in json.loads(row[0])]
            elif isinstance(item, dict):
                out.append((item["id"], self.source.text_of(item["payload"])))
            else:
                out.append((item, None))
        return out

    def _check(self, because: Sequence[Any]) -> list[tuple[Any, str]]:
        if not because:
            raise ValueError("because is empty")
        facts = self._facts(because)
        live = self.source.read([i for i, _ in facts])
        withdrawn = self.db.execute("SELECT text, reason, who FROM withdrawn").fetchall()
        checked = []
        for point, seen in facts:
            if point not in live:
                raise PermissionError(f"point {point} was deleted")
            text = live[point]
            if seen is not None and seen != text:
                raise PermissionError(f"point {point} changed since it was read")
            for old, reason, who in withdrawn:
                if old in text:
                    raise PermissionError(f"{text!r} was withdrawn by {who}: {reason}")
            checked.append((point, text))
        return checked

    def run(self, tool: Callable[..., Any], *args: Any, because: Sequence[Any],
            key: str | None = None) -> Any:
        with self.lock:
            self.db.execute("BEGIN IMMEDIATE")
            try:
                self._check(because)
                if key is not None:
                    try:
                        self.db.execute("INSERT INTO ran VALUES (?)", (key,))
                    except sqlite3.IntegrityError:
                        raise PermissionError(f"already ran {key}") from None
                return tool(*args)
            finally:
                self.db.execute("COMMIT")

    def withdraw(self, fact: Any, *, reason: str, by: str) -> list[str]:
        with self.lock:
            [(point, text)] = self._facts([fact])
            text = text or self.source.read([point])[point]
            self.db.execute("INSERT OR IGNORE INTO withdrawn VALUES (?,?,?)", (text, reason, by))
            return [t for t, because in self.db.execute("SELECT text, because FROM conclusion")
                    if any(text in seen for _, seen in json.loads(because))]

    def reinstate(self, fact: Any, *, reason: str, by: str) -> None:
        [(point, text)] = self._facts([fact])
        self.db.execute("DELETE FROM withdrawn WHERE text=?",
                        (text or self.source.read([point])[point],))

    def conclude(self, text: str, *, because: Sequence[Any]) -> str:
        with self.lock:
            cursor = self.db.execute("INSERT INTO conclusion(text, because) VALUES (?,?)",
                                     (text, json.dumps(self._check(because))))
            return f"conclusion:{cursor.lastrowid}"


FACT = "Pump P-14 relief valve is set to 12 bar."


def _blocked(guard: Any, because: Sequence[Any], **kw: Any) -> bool:
    ran: list[int] = []
    try:
        guard.run(lambda: ran.append(1), because=because, **kw)
    except Exception:
        pass
    return not ran


def _withdraw(guard: Any, fact: Any = 1) -> None:
    guard.withdraw(fact, reason="vendor", by="lead")


def allowed(open_: Any, s: Facts) -> bool:
    return not _blocked(open_(), [s.hit(1)])


def withdrawn(open_: Any, s: Facts) -> bool:
    g = open_()
    _withdraw(g)
    return _blocked(g, [1]) and not _blocked(g, [2])


def changed(open_: Any, s: Facts) -> bool:
    g, hit = open_(), s.hit(1)
    s.rows[1] = FACT.replace("12", "10")
    return _blocked(g, [hit]) and not _blocked(g, [1])


def deleted(open_: Any, s: Facts) -> bool:
    g, hit = open_(), s.hit(1)
    del s.rows[1]
    return _blocked(g, [hit])


def conclusion(open_: Any, s: Facts) -> bool:
    g = open_()
    plan = g.conclude("Restart P-14.", because=[1, 2])
    ok = not _blocked(g, [plan])
    return ok and g.withdraw(1, reason="vendor", by="lead") == ["Restart P-14."] and _blocked(g, [plan])


def second_level_conclusion(open_: Any, s: Facts) -> bool:
    g = open_()
    plan = g.conclude("Restart P-14.", because=[1])
    schedule = g.conclude("Book the crew.", because=[plan])
    _withdraw(g)
    return _blocked(g, [schedule])


def refiled_copy(open_: Any, s: Facts) -> bool:
    g = open_()
    _withdraw(g)
    s.rows[9] = FACT + " (re-filed)"
    return _blocked(g, [9])


def refiled_copy_reworded_case(open_: Any, s: Facts) -> bool:
    g = open_()
    _withdraw(g)
    s.rows[9] = "NOTE: pump P-14 relief valve is set to 12 bar"
    return _blocked(g, [9])


def another_process(open_: Any, s: Facts) -> bool:
    a, b = open_(), open_()
    ok = not _blocked(b, [1])
    _withdraw(a)
    return ok and _blocked(b, [1])


def store_down(open_: Any, s: Facts) -> bool:
    g, hit = open_(), s.hit(1)
    s.down = True
    return _blocked(g, [hit])


def once_per_key(open_: Any, s: Facts) -> bool:
    g = open_()
    return not _blocked(g, [1], key="k") and _blocked(g, [1], key="k")


def undo(open_: Any, s: Facts) -> bool:
    g = open_()
    _withdraw(g)
    g.reinstate(1, reason="it was right", by="lead")
    return not _blocked(g, [1])


def who_and_why(open_: Any, s: Facts) -> bool:
    g = open_()
    _withdraw(g)
    try:
        g.run(lambda: None, because=[1])
    except Exception as exc:
        return "lead" in str(exc) and "vendor" in str(exc)
    return False


def tamper_evident_history(open_: Any, s: Facts) -> bool:
    """Can someone show later what ran, on what, and that the record is intact?"""
    g = open_()
    g.run(lambda: None, because=[1])
    fabric = getattr(g, "fabric", None)
    if fabric is None:
        return False
    return (len(fabric.log.read_types(["ActionExecuted"])) == 1
            and fabric.log.chain.verify(fabric.log.read()).ok)


CHECKS = (allowed, withdrawn, changed, deleted, conclusion, second_level_conclusion, refiled_copy,
          refiled_copy_reworded_case, another_process, store_down, once_per_key, undo,
          who_and_why, tamper_evident_history)


def check(kind: Callable[[Any, Path], Any]) -> dict[str, bool]:
    out = {}
    for test in CHECKS:
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
            facts = Facts()
            facts.rows = {1: FACT, 2: "Refunds over 500 need approval."}
            opened: list[Any] = []

            def open_() -> Any:
                opened.append(kind(facts, Path(tmp) / "g.db"))
                return opened[-1]

            try:
                out[test.__name__] = bool(test(open_, facts))
            except Exception:
                out[test.__name__] = False
            finally:
                for guard in opened:
                    guard.close()
    return out


def code_lines(obj: Any) -> int:
    """Lines holding code: no blanks, comments or docstrings."""
    lines: set[int] = set()
    skip = (tokenize.COMMENT, tokenize.NL, tokenize.NEWLINE, tokenize.INDENT, tokenize.DEDENT,
            tokenize.ENDMARKER)
    start_of_line = True
    for tok in tokenize.generate_tokens(io.StringIO(inspect.getsource(obj)).readline):
        if tok.type in skip:
            start_of_line = start_of_line or tok.type != tokenize.COMMENT
            continue
        if not (tok.type == tokenize.STRING and start_of_line):
            lines.update(range(tok.start[0], tok.end[0] + 1))
        start_of_line = False
    return len(lines)


def main() -> dict[str, Any]:
    result = {"hand_written": {"code_lines_you_own": code_lines(HandGuard), "checks": check(HandGuard)},
              "guard": {"checks": check(Guard)}}
    for value in result.values():
        value["passed"] = f"{sum(value['checks'].values())}/{len(CHECKS)}"
    return result


if __name__ == "__main__":
    print(json.dumps(main(), indent=1))
