"""Read-only adapters: JSON/JSONL files, SQLite and PostgreSQL tables, and a native store.

Every adapter opens its source in a mode that cannot write:

- files are opened `"rb"`;
- SQLite is opened through a `mode=ro` URI with `PRAGMA query_only=ON`, so
  even a bug that issues an INSERT is refused by SQLite itself;
- PostgreSQL runs every statement in a `READ ONLY` transaction at
  `REPEATABLE READ`, which also gives the scan one snapshot;
- a native MemoryGovFabric store is read the same way as SQLite, by replaying
  its event log into a projection in memory. The store's own `MemoryFabric`
  constructor is not used, because opening a store that way may run
  migrations and create files.

Third-party providers (Mem0, Zep, Letta) are not here. They come with the
gateway (§6) and their own version-pinned operation matrices.
"""

from __future__ import annotations

__stability__ = "beta"

import hashlib
import json
import os
import re
import sqlite3
from pathlib import Path
from typing import Any, Iterator, Mapping

from .contract import FIELDS, Mapping_, Page, ScanRecord, SourceError, SourceInfo, normalise

_HASH_LIMIT = 256 * 1024 * 1024
_IDENT = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


def _file_fingerprint(path: Path) -> str:
    """Content hash for files up to 256 MiB; size and mtime beyond that."""
    stat = path.stat()
    if stat.st_size > _HASH_LIMIT:
        return f"size:{stat.st_size}:mtime:{stat.st_mtime_ns}"
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return f"sha256:{digest.hexdigest()}"


def _tenant_ok(record: ScanRecord, tenant: str | None) -> bool:
    return tenant is None or record.ref.tenant == tenant


# --- JSON / JSONL -----------------------------------------------------------


MAX_ROW_BYTES = 1024 * 1024
"""Largest JSONL row parsed; a longer one is reported as malformed without being held."""


class JsonlAdapter:
    """A `.jsonl` file (one object per line) or a `.json` file (an array of objects).

    The cursor is the zero-based position of the next row. A row that is not a
    JSON object, or carries no external id, is reported as malformed by position
    and the scan continues.
    """

    def __init__(self, path: str | os.PathLike[str], mapping: Mapping_ | None = None, *,
                 tenant: str | None = None) -> None:
        self.path = Path(path)
        if not self.path.is_file():
            raise SourceError(f"no such file: {self.path}")
        self.mapping = mapping or Mapping_.from_json(None)
        self.tenant = tenant
        self._rows: list[Any] | None = None
        self._array = self.path.suffix.lower() == ".json"

    def info(self) -> SourceInfo:
        return SourceInfo(provider="jsonl", instance=self.path.name,
                          fields_mapped=tuple(f for f in FIELDS if f in self.mapping.fields),
                          snapshot=self.fingerprint(),
                          tenant_scope=self.tenant, consistent_snapshot=False,
                          tenant_filtered_at_source=False, dependencies_instrumented=False,
                          notes=["a file has no snapshot isolation; the tripwire compares "
                                 "its hash before and after the scan"])

    def _iter_rows(self, start: int) -> Iterator[tuple[int, Any]]:
        if self._array:
            if self._rows is None:
                with self.path.open("rb") as handle:
                    try:
                        data = json.loads(handle.read().decode("utf-8"))
                    except (ValueError, UnicodeDecodeError, RecursionError) as exc:
                        raise SourceError(f"{self.path} is not a JSON array: "
                                          f"{type(exc).__name__}") from None
                if not isinstance(data, list):
                    raise SourceError(f"{self.path} holds a JSON {type(data).__name__}, not an array")
                self._rows = data
            yield from ((i, self._rows[i]) for i in range(start, len(self._rows)))
            return
        with self.path.open("rb") as handle:
            index = -1
            while True:
                raw = handle.readline(MAX_ROW_BYTES + 1)
                if not raw:
                    return
                index += 1
                oversized = len(raw) > MAX_ROW_BYTES
                while oversized and not raw.endswith(b"\n"):
                    raw = handle.readline(MAX_ROW_BYTES + 1)   # discard the rest of the row
                    if not raw:
                        break
                if index < start:
                    continue
                if oversized:
                    yield index, _OVERSIZED
                    continue
                if not raw.strip():
                    yield index, None
                    continue
                try:
                    yield index, json.loads(raw.decode("utf-8"))
                except (ValueError, UnicodeDecodeError, RecursionError):
                    # A hostile row (deep nesting, bad encoding) is one malformed row,
                    # never the end of the scan.
                    yield index, _MALFORMED

    def page(self, cursor: str | None, limit: int) -> Page:
        start = int(cursor or 0)
        records: list[ScanRecord] = []
        malformed: list[str] = []
        for index, row in self._iter_rows(start):
            if len(records) + len(malformed) >= limit:
                return Page(records, str(index), malformed)
            if row is None:
                continue
            if row is _OVERSIZED:
                malformed.append(f"row {index}: longer than {MAX_ROW_BYTES} bytes")
                continue
            if row is _MALFORMED or not isinstance(row, Mapping):
                malformed.append(f"row {index}: not a JSON object")
                continue
            try:
                record = normalise(row, self.mapping, provider="jsonl", instance=self.path.name)
            except SourceError as exc:
                malformed.append(f"row {index}: {exc}")
                continue
            if _tenant_ok(record, self.tenant):
                records.append(record)
        return Page(records, None, malformed)

    def fingerprint(self) -> str:
        return _file_fingerprint(self.path)

    def close(self) -> None:
        self._rows = None


_MALFORMED = object()
_OVERSIZED = object()


# --- SQLite -----------------------------------------------------------------


def open_sqlite_readonly(path: Path) -> sqlite3.Connection:
    if not path.is_file():
        raise SourceError(f"no such database: {path}")
    conn = sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True,
                           isolation_level=None, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA query_only=ON")
    return conn


class SqliteAdapter:
    """One table of a SQLite database, paged by `rowid` (keyset, not OFFSET).

    The scan holds one read transaction open from the first page to `close()`,
    so in WAL mode every page sees the same snapshot.
    """

    def __init__(self, path: str | os.PathLike[str], table: str, mapping: Mapping_ | None = None,
                 *, tenant: str | None = None) -> None:
        if not _IDENT.match(table):
            raise SourceError(f"table name is not a plain identifier: {table!r}")
        self.path = Path(path)
        self.table = table
        self.mapping = mapping or Mapping_.from_json(None)
        self.columns = self.mapping.sql_columns()
        self.tenant = tenant
        self.conn = open_sqlite_readonly(self.path)
        try:
            present = {row["name"] for row in self.conn.execute(f"PRAGMA table_info({table})")}  # identifier checked above  # nosec B608
        except sqlite3.DatabaseError as exc:
            raise SourceError(f"{self.path} is not a readable SQLite database: {exc}") from exc
        if not present:
            raise SourceError(f"no table {table!r} in {self.path}")
        top = {c.split(".")[0] for c in self.columns.values()}
        unknown = sorted(top - present)
        if unknown:
            raise SourceError(f"mapped columns not in {table}: {unknown}")
        self._started = False

    def info(self) -> SourceInfo:
        return SourceInfo(provider="sqlite", instance=f"{self.path.name}:{self.table}",
                          fields_mapped=tuple(f for f in FIELDS if f in self.columns),
                          snapshot=self.fingerprint(),
                          tenant_scope=self.tenant, consistent_snapshot=True,
                          tenant_filtered_at_source=self.tenant is not None
                          and "tenant" in self.columns,
                          dependencies_instrumented=False)

    def page(self, cursor: str | None, limit: int) -> Page:
        if not self._started:
            self.conn.execute("BEGIN")
            self._started = True
        sql = f"SELECT rowid AS _mf_rowid, * FROM {self.table} WHERE rowid > ?"  # identifiers checked  # nosec B608
        params: list[Any] = [int(cursor or 0)]
        if self.tenant is not None and "tenant" in self.columns:
            sql += f" AND {self.columns['tenant']} = ?"  # identifier checked  # nosec B608
            params.append(self.tenant)
        sql += " ORDER BY rowid LIMIT ?"
        params.append(limit)
        rows = self.conn.execute(sql, params).fetchall()
        records: list[ScanRecord] = []
        malformed: list[str] = []
        for row in rows:
            data = {k: row[k] for k in row.keys() if k != "_mf_rowid"}
            for column in self.columns.values():
                if column in data and isinstance(data[column], str) \
                        and data[column][:1] in "[{":
                    try:
                        data[column] = json.loads(data[column])
                    except ValueError:
                        pass
            try:
                record = normalise(data, self.mapping, provider="sqlite",
                                   instance=f"{self.path.name}:{self.table}")
            except SourceError as exc:
                malformed.append(f"rowid {row['_mf_rowid']}: {exc}")
                continue
            if _tenant_ok(record, self.tenant):
                records.append(record)
        next_cursor = str(rows[-1]["_mf_rowid"]) if len(rows) == limit else None
        return Page(records, next_cursor, malformed)

    def fingerprint(self) -> str:
        return _file_fingerprint(self.path)

    def close(self) -> None:
        if self._started:
            self.conn.execute("ROLLBACK")
            self._started = False
        self.conn.close()


# --- PostgreSQL -------------------------------------------------------------


class PostgresAdapter:
    """One table of a PostgreSQL database, read in one REPEATABLE READ, READ ONLY transaction.

    Needs `psycopg` (`pip install 'memorygovfabric[postgres]'`) and a role that can
    SELECT the table and nothing else. `order_by` names the keyset column.

    The credential is checked before any row is read, and refused unless the
    caller explicitly accepts the risk:

    - a role that can INSERT, UPDATE, DELETE or TRUNCATE the table, or a
      superuser, is refused (`allow_write_credential=True` accepts it; the
      transaction is still READ ONLY);
    - with `tenant=`, a role that row-level security does not confine is
      refused (`allow_unscoped_credential=True` accepts it). Confined means
      the table has RLS enabled, the role is neither superuser nor BYPASSRLS,
      either it does not own the table or RLS is FORCEd, and no row of
      another tenant is visible to it. The scanner then also filters by
      tenant, but a filter in the query is not a credential.
    """

    def __init__(self, url: str, table: str, mapping: Mapping_ | None = None, *,
                 order_by: str | None = None, tenant: str | None = None,
                 allow_write_credential: bool = False,
                 allow_unscoped_credential: bool = False) -> None:
        try:
            import psycopg  # type: ignore[import-not-found]
            from psycopg.rows import dict_row  # type: ignore[import-not-found]
        except ImportError as exc:  # pragma: no cover - depends on the extra
            raise SourceError("PostgreSQL scanning needs psycopg: "
                              "pip install 'memorygovfabric[postgres]'") from exc
        if not _IDENT.match(table):
            raise SourceError(f"table name is not a plain identifier: {table!r}")
        self.table = table
        self.mapping = mapping or Mapping_.from_json(None)
        self.columns = self.mapping.sql_columns()
        self.order_by = order_by or self.columns["external_id"]
        if not _IDENT.match(self.order_by):
            raise SourceError(f"order_by is not a plain identifier: {self.order_by!r}")
        self.tenant = tenant
        self.conn = psycopg.connect(url, row_factory=dict_row, autocommit=True)
        try:
            self.credential = self._check_credential(allow_write_credential,
                                                     allow_unscoped_credential)
        except BaseException:
            self.conn.close()
            raise
        self.conn.execute("BEGIN ISOLATION LEVEL REPEATABLE READ READ ONLY")
        self._instance = f"{self.conn.info.dbname}:{table}"

    def _check_credential(self, allow_write: bool, allow_unscoped: bool) -> dict[str, Any]:
        row = self.conn.execute(
            "SELECT r.rolsuper AS super, r.rolbypassrls AS bypass, "
            "to_regclass(%s) IS NOT NULL AS exists FROM pg_roles r "
            "WHERE r.rolname = current_user", (self.table,)).fetchone()
        if row is None or not row["exists"]:
            raise SourceError(f"table {self.table!r} is not visible to this role")
        rel = self.conn.execute(
            "SELECT c.relrowsecurity AS rls, c.relforcerowsecurity AS forced, "
            "pg_has_role(current_user, c.relowner, 'USAGE') AS owner, "
            "has_table_privilege(current_user, c.oid, 'INSERT') AS ins, "
            "has_table_privilege(current_user, c.oid, 'UPDATE') AS upd, "
            "has_table_privilege(current_user, c.oid, 'DELETE') AS del, "
            "has_table_privilege(current_user, c.oid, 'TRUNCATE') AS trunc "
            "FROM pg_class c WHERE c.oid = to_regclass(%s)", (self.table,)).fetchone()
        assert rel is not None
        writes = [name for name, key in (("INSERT", "ins"), ("UPDATE", "upd"),
                                         ("DELETE", "del"), ("TRUNCATE", "trunc")) if rel[key]]
        writable = bool(writes) or bool(row["super"])
        confined = (bool(rel["rls"]) and not row["super"] and not row["bypass"]
                    and (not rel["owner"] or bool(rel["forced"])))
        leaks = False
        if self.tenant is not None and confined:
            # RLS on is not the same as confined: a permissive policy can still show
            # every tenant. Check that no other tenant's row is visible to this role.
            column = self.columns.get("tenant")
            if column is None:
                confined = False
            else:
                other = self.conn.execute(
                    f"SELECT 1 FROM {self.table} WHERE {column} IS DISTINCT FROM %s "  # nosec B608
                    "LIMIT 1", (self.tenant,)).fetchone()  # identifiers checked
                leaks = other is not None
                confined = not leaks
        if writable and not allow_write:
            what = "is a superuser" if row["super"] else f"can {', '.join(writes)}"
            raise SourceError(
                f"the database role {what} on {self.table}; scan with a role that can only "
                "SELECT it (or pass --allow-write-credential to accept the risk)")
        if self.tenant is not None and not confined and not allow_unscoped:
            raise SourceError(
                f"--tenant {self.tenant!r} needs a credential confined to that tenant by "
                f"row-level security on {self.table}, and this role is not (RLS "
                f"{'on' if rel['rls'] else 'off'}"
                + (", superuser" if row["super"] else "")
                + (", BYPASSRLS" if row["bypass"] else "")
                + (", owner without FORCE" if rel["owner"] and not rel["forced"] else "")
                + (", other tenants' rows visible" if leaks else "")
                + "); pass --allow-unscoped-credential to accept a query filter instead")
        return {"read_only": not writable, "tenant_confined": confined,
                "accepted_risk": [r for r, on in (("write", writable and allow_write),
                                                  ("unscoped", self.tenant is not None
                                                   and not confined and allow_unscoped)) if on]}

    def info(self) -> SourceInfo:
        return SourceInfo(provider="postgres", instance=self._instance,
                          fields_mapped=tuple(f for f in FIELDS if f in self.columns),
                          snapshot=self.fingerprint(),
                          tenant_scope=self.tenant, consistent_snapshot=True,
                          tenant_filtered_at_source=self.tenant is not None
                          and "tenant" in self.columns,
                          notes=[f"credential: read-only {self.credential['read_only']}, "
                                 f"confined by row-level security "
                                 f"{self.credential['tenant_confined']}"]
                          + [f"accepted risk: {r} credential"
                             for r in self.credential["accepted_risk"]])

    def page(self, cursor: str | None, limit: int) -> Page:
        # Keyset on (order_by as text, ctid). order_by need not be unique (an identity
        # collision is two rows with one id), so ctid breaks ties; it is stable for the
        # whole scan because every page reads inside one REPEATABLE READ snapshot.
        key = f"COALESCE({self.order_by}::text, '')"
        where: list[str] = []
        params: list[Any] = []
        if cursor is not None:
            last_key, last_ctid = json.loads(cursor)
            where.append(f"({key}, ctid) > (%s, %s::tid)")
            params += [last_key, last_ctid]
        if self.tenant is not None and "tenant" in self.columns:
            where.append(f"{self.columns['tenant']} = %s")
            params.append(self.tenant)
        sql = (f"SELECT {key} AS __mf_key, ctid::text AS __mf_ctid, * "  # identifiers checked
               f"FROM {self.table}")  # nosec B608
        if where:
            sql += " WHERE " + " AND ".join(where)
        sql += f" ORDER BY {key}, ctid LIMIT %s"
        params.append(limit)
        rows = self.conn.execute(sql, params).fetchall()
        records, malformed = [], []
        for raw in rows:
            row = {k: v for k, v in raw.items() if k not in ("__mf_key", "__mf_ctid")}
            try:
                record = normalise(row, self.mapping, provider="postgres", instance=self._instance)
            except SourceError as exc:
                malformed.append(f"row {row.get(self.order_by)!r}: {exc}")
                continue
            if _tenant_ok(record, self.tenant):
                records.append(record)
        next_cursor = (json.dumps([rows[-1]["__mf_key"], rows[-1]["__mf_ctid"]])
                       if len(rows) == limit else None)
        return Page(records, next_cursor, malformed)

    def fingerprint(self) -> str:
        row = self.conn.execute("SELECT txid_current_snapshot()::text AS s").fetchone()
        return f"snapshot:{row['s'] if row else '?'}"

    def close(self) -> None:
        self.conn.execute("ROLLBACK")
        self.conn.close()


# --- native MemoryGovFabric store ----------------------------------------------


class NativeAdapter:
    """A MemoryGovFabric SQLite store, replayed read-only from its event log.

    Content sealed with per-memory keys stays sealed: the adapter holds no key,
    so such records arrive with `content=None` and the secret and injection
    detectors report them as not applicable. Exposures come from the projected
    counters, so dependencies are instrumented here (as exposures, not proven
    use).
    """

    def __init__(self, path: str | os.PathLike[str], *, tenant: str | None = None) -> None:
        from ..eventlog import _row_to_event
        from ..projections import Projection

        self.path = Path(path)
        self.conn = open_sqlite_readonly(self.path)
        self.tenant = tenant
        self.decisions = 0
        self.relied_on: dict[tuple[str, int], set[str]] = {}
        try:
            self.conn.execute("BEGIN")
            projection = Projection()
            projection.apply_all(self._watch(_row_to_event(r)) for r in
                                 self.conn.execute("SELECT * FROM events ORDER BY seq"))
        except sqlite3.DatabaseError as exc:
            raise SourceError(f"{self.path} is not a MemoryGovFabric store: {exc}") from exc
        self.state = projection.state
        self.sealed = 0
        self._ids = sorted(self.state.memories)
        from ..governance.cipher import ETM_PREFIX, GCM_PREFIX, LEGACY_PREFIX

        self.sealed_total = sum(1 for m in self.state.memories.values()
                                if m.content.startswith((LEGACY_PREFIX, ETM_PREFIX, GCM_PREFIX)))

    def _watch(self, event: Any) -> Any:
        """Note decision records and reliance edges as the log streams past.

        Only explicit `relied_on` edges count, keyed by the exact memory version
        the decision named; a seen exposure is not reliance.
        """
        from ..events import EventType

        if event.type == EventType.DECISION_RECORDED:
            self.decisions += 1
        elif event.type == EventType.DECISION_EDGE_RECORDED:
            edge = event.payload.get("edge") or {}
            evidence = edge.get("evidence")
            if edge.get("relation") == "relied_on" and isinstance(evidence, dict):
                key = (str(evidence.get("memory_id")), int(evidence.get("version") or 0))
                self.relied_on.setdefault(key, set()).add(str(edge.get("decision_id")))
        return event

    def info(self) -> SourceInfo:
        return SourceInfo(provider="native", instance=self.path.name,
                          fields_mapped=tuple(f for f in FIELDS if f not in ("expires_at",
                                                                              "updated_at")),
                          snapshot=f"seq:{self.state.applied_seq}",
                          tenant_scope=self.tenant, consistent_snapshot=True,
                          tenant_filtered_at_source=self.tenant is not None,
                          dependencies_instrumented=True,
                          decisions_instrumented=self.decisions > 0,
                          content_readable=self.sealed_total < len(self._ids),
                          notes=["exposures are recorded placements in context, not proven use",
                                 f"{self.decisions} decision record(s) with "
                                 f"{sum(len(v) for v in self.relied_on.values())} reliance "
                                 "edge(s)"]
                          + ([f"{self.sealed_total} of {len(self._ids)} memories have sealed "
                              "content; content rules (secrets, injection, contradictions, "
                              "copies) see only the others"] if self.sealed_total else []))

    def page(self, cursor: str | None, limit: int) -> Page:
        from ..governance.cipher import ETM_PREFIX, GCM_PREFIX, LEGACY_PREFIX
        from ..governance.erasure import ERASED_MARKER

        start = int(cursor or 0)
        records: list[ScanRecord] = []
        chunk = self._ids[start:start + limit]
        for memory_id in chunk:
            memory = self.state.memories[memory_id]
            if self.tenant is not None and memory.tenant_id != self.tenant:
                continue
            content: str | None = memory.content
            if content is not None and content.startswith((LEGACY_PREFIX, ETM_PREFIX, GCM_PREFIX)):
                content, self.sealed = None, self.sealed + 1
            elif content == ERASED_MARKER:
                content = None
            stats = self.state.stats.get(memory_id)
            origin = memory.context.get("ingested_from") if memory.context else None
            records.append(ScanRecord(
                ref=_native_ref(self.path.name, memory),
                content=content, created_by=memory.provenance.created_by or None,
                source=str(origin) if origin else memory.provenance.created_by or None,
                raw_state=memory.lifecycle_state.value, state=memory.lifecycle_state.value,
                created_at=memory.created_at or None, valid_from=memory.valid_from,
                valid_to=memory.valid_to, parents=tuple(p for p, _ in memory.provenance.parents),
                present=frozenset({"external_id", "revision", "tenant", "state", "created_by",
                                   "created_at", "parents"} | ({"content"} if content else set())),
                extra={"exposures": stats.exposures if stats else 0,
                       "relied_on_by": tuple(sorted(self.relied_on.get(
                           (memory.id, memory.version), ()))),
                       "withdrawal_basis": self.state.withdrawal_basis.get(memory_id),
                       "erased": memory.content == ERASED_MARKER}))
        next_cursor = str(start + limit) if start + limit < len(self._ids) else None
        return Page(records, next_cursor)

    def fingerprint(self) -> str:
        row = self.conn.execute("SELECT COALESCE(MAX(seq), 0) AS s FROM events").fetchone()
        return f"seq:{row['s']}:{_file_fingerprint(self.path)}"

    def close(self) -> None:
        self.conn.execute("ROLLBACK")
        self.conn.close()


def _native_ref(instance: str, memory: Any) -> Any:
    from .contract import RecordRef

    return RecordRef(provider="native", instance=instance, namespace="memories",
                     tenant=memory.tenant_id, external_id=memory.id, revision=str(memory.version))


UNSCOPED_FILE_NOTE = ("accepted risk: unscoped credential (a file is read whole; --tenant "
                      "filters records in the scanner, it does not confine the read)")


class _AcceptedUnscoped:
    """A file adapter read with --tenant after the caller accepted an unscoped read.

    Forwards everything to the adapter and adds the accepted risk to its
    source notes, so the report says the tenant boundary was a filter.
    """

    def __init__(self, inner: Any) -> None:
        self._inner = inner

    def __getattr__(self, name: str) -> Any:
        return getattr(self._inner, name)

    def info(self) -> SourceInfo:
        from dataclasses import replace

        info = self._inner.info()
        return replace(info, notes=[*info.notes, UNSCOPED_FILE_NOTE])


def open_adapter(provider: str, source: str, *, mapping: Mapping[str, Any] | None = None,
                 table: str | None = None, tenant: str | None = None,
                 order_by: str | None = None, allow_write_credential: bool = False,
                 allow_unscoped_credential: bool = False) -> Any:
    """The adapter `memorygovfabric scan --provider` names.

    A tenant-scoped scan needs a credential confined to the tenant. Only
    PostgreSQL can show one (row-level security, checked before any row is
    read). A file (jsonl, sqlite, a native store) has no credential to confine:
    whoever can open it reads every tenant. So `tenant=` on a file is refused
    unless `allow_unscoped_credential=True` accepts a filter in the scanner
    instead, and the report then records that risk.
    """
    m = Mapping_.from_json(mapping)
    if tenant is not None and provider in ("jsonl", "sqlite", "native"):
        if not allow_unscoped_credential:
            raise SourceError(
                f"--tenant {tenant!r} needs a credential confined to that tenant, and a "
                f"{provider} file has none: anyone who can open it reads every tenant. Export "
                "that tenant's records alone, scan PostgreSQL with a role row-level security "
                "confines, or pass --allow-unscoped-credential to accept a filter instead")
        return _AcceptedUnscoped(_open_file(provider, source, m, table, tenant, mapping))
    if provider in ("jsonl", "sqlite", "native"):
        return _open_file(provider, source, m, table, tenant, mapping)
    if provider == "postgres":
        if not table:
            raise SourceError("--provider postgres needs --table")
        return PostgresAdapter(source, table, m, order_by=order_by, tenant=tenant,
                               allow_write_credential=allow_write_credential,
                               allow_unscoped_credential=allow_unscoped_credential)
    raise SourceError(f"unknown provider {provider!r}; one of jsonl, sqlite, postgres, native")


def _open_file(provider: str, source: str, m: Mapping_, table: str | None, tenant: str | None,
               mapping: Mapping[str, Any] | None) -> Any:
    if provider == "jsonl":
        return JsonlAdapter(source, m, tenant=tenant)
    if provider == "sqlite":
        if not table:
            raise SourceError("--provider sqlite needs --table")
        return SqliteAdapter(source, table, m, tenant=tenant)
    if mapping:
        raise SourceError("--provider native takes no --mapping: the schema is known")
    return NativeAdapter(source, tenant=tenant)
