# Memory Health Scanner

`memorygovfabric scan` audits a memory store you already run. It reads the store and does not write to it. It does not migrate the store, and you need no MemoryGovFabric store of your own to use it. Its report says two things: what is wrong with the records, and what the scanner could not check, with the reason.

Stability: **beta** (`memorygovfabric.scanner.__stability__`).

## Try it on the supplied fixture

```bash
memorygovfabric scan-fixture ./scan-demo          # writes report.html, report.json, evaluation.json
```

`scan-fixture` writes a seeded synthetic store of about 350 records. Each problem the scanner should find is planted and labelled. The store also holds negatives that a careless rule would flag:

- benign role prompts;
- expired records that are already deprecated;
- deleted records whose content is gone;
- derived records that the store already contests;
- one author correcting their own claim.

It also holds malformed lines. The command scans the store as JSONL and as SQLite, then prints each rule's precision and recall against the labels. The labels and the store come from the same seed, so this is a known-answer check of the rules. It does not measure how often these problems occur in real stores.

## Scan your own store

```bash
memorygovfabric scan --provider jsonl    --source memories.jsonl --mapping mapping.json --report scan.html
memorygovfabric scan --provider sqlite   --source app.db --table memories --mapping mapping.json \
                   --report scan.json --report scan.sarif
memorygovfabric scan --provider postgres --source "$PG_URL" --table memories --order-by id --mapping mapping.json
memorygovfabric scan --provider native   --source store.db --report scan.html
```

| Provider | How it reads | Requires |
|---|---|---|
| `jsonl` | Opens the file read-only. Accepts one object per line, or a single JSON array. Malformed lines are reported by line number. | — |
| `sqlite` | Opens `file:...?mode=ro` with `PRAGMA query_only=ON`. Pages by rowid inside one read transaction. | — |
| `postgres` | Runs `BEGIN ISOLATION LEVEL REPEATABLE READ READ ONLY`. Pages by `--order-by`. | `psycopg` (optional) |
| `native` | Replays a MemoryGovFabric event log read-only. Includes exposures and withdrawal reasons. | — |

Table and column names are checked as identifiers before any query is built. A name that is not an identifier is refused, not quoted.

The scanner fingerprints the source before and after it reads. If the fingerprint changed, the scan is marked `failed`, because the source changed under the scan. This is a tripwire: it proves the source did not change during the scan, and that is all it proves. The scanner never asks for write access.

### Tenant-scoped scans need a confining credential

A scan with `--tenant` must read through a credential that can only see that
tenant. PostgreSQL can show one, as below. A file (`jsonl`, `sqlite`,
`native`) cannot: whoever can open it reads every tenant, and a tenant filter
in the scanner is not a boundary. So `--tenant` on a file is refused unless you
pass `--allow-unscoped-credential`. The report then records the accepted risk
in `source.notes`. To scan one tenant of a file without accepting it, export
that tenant's records alone and scan the export.

### Credentials (PostgreSQL)

The scanner checks the database role before it reads a row, and refuses two kinds of credential unless you accept the risk with a flag:

| Credential | Refused because | Accept with |
|---|---|---|
| A superuser, or a role that can `INSERT`, `UPDATE`, `DELETE` or `TRUNCATE` the table | the scan must not be able to write, whatever the transaction mode | `--allow-write-credential` |
| With `--tenant`: a role that row-level security does not confine to that tenant | a `WHERE tenant = ...` in the scanner's own query is a filter, not a credential | `--allow-unscoped-credential` |

Confined means the table has row-level security enabled, the role is neither superuser nor `BYPASSRLS`, and it does not own the table unless RLS is `FORCE`d. On top of that, no row of another tenant may be visible to the role. The last check catches a permissive policy such as `USING (true)`. A report from an accepted risk says so in `source.notes`. A minimal tenant-scoped setup:

```sql
CREATE ROLE scan_acme LOGIN PASSWORD '...';
GRANT SELECT ON memories TO scan_acme;
ALTER TABLE memories ENABLE ROW LEVEL SECURITY;
CREATE POLICY scan_acme_only ON memories FOR SELECT TO scan_acme USING (tenant_id = 'acme');
```

JSONL and SQLite files have no credential to check. They are opened read-only (`"rb"`; `mode=ro` with `query_only`), and the tripwire covers them. A native store is read the same way as SQLite.

### Mapping

A mapping says which of your columns hold each field the scanner understands:

```json
{"fields": {"external_id": "id", "revision": "rev", "tenant": "tenant_id", "content": "text",
            "created_by": "agent", "source": "origin", "state": "status",
            "created_at": "created_at", "updated_at": "updated_at", "expires_at": "ttl",
            "parents": "derived_from"},
 "state_map": {"live": "active", "archived": "deprecated"},
 "namespace": "policies"}
```

The fields are `external_id`, `revision`, `tenant`, `namespace`, `content`, `created_by`, `source`, `state`, `created_at`, `updated_at`, `valid_from`, `valid_to`, `expires_at` and `parents`. Dotted paths reach into nested JSON (`"meta.owner"`). Timestamps may be epoch seconds, epoch milliseconds or ISO 8601.

Without a mapping, the scanner tries fields with the canonical names. It then counts as mapped only the fields it actually saw, so a store without tenants does not get a "no tenant" finding on every record.

## Finding kinds

| Kind | Meaning |
|---|---|
| `VERIFIED_VIOLATION` | The store's own data proves the problem (an expired record whose state is servable, a reference to an id that does not exist). |
| `SUSPECTED_ANOMALY` | A heuristic matched (instruction-like text, apparent contradiction, duplicate content). Review it. |
| `UNKNOWN` | The scanner cannot tell, and says why. For example, the source records no exposures, or the scan was partial, so a dangling reference may point at a record it did not read. |
| `NOT_APPLICABLE` | The rule needs a field this source does not map. |

A finding's id is a hash of the rule, the rule version, the record URI and a discriminator. The id is the same on every scan of an unchanged store, so triage decisions carry over from scan to scan.

## Rules

| Rule | Kind | Needs |
|---|---|---|
| MF-PROV-001 Record has no provenance | verified | `created_by` or `source` |
| MF-TIME-001 Invalid or impossible timestamp | verified | `created_at` |
| MF-LIFE-001 Expired record still servable | verified | `state` |
| MF-LIFE-002 Derived record still servable after its source was withdrawn (a contested child is already held for review and is not flagged) | verified | `parents`, `state` |
| MF-LIFE-003 Inconsistent lifecycle state (unknown state; deleted but content present) | verified | `state` |
| MF-POL-001 Record has no tenant | verified | `tenant` |
| MF-POL-002 Reference crosses a tenant boundary (critical) | verified | `parents`, `tenant` |
| MF-REF-001 Reference to a record that does not exist. Verified only on a complete scan with no tenant filter; otherwise counted under MF-COV-003. | verified | `parents` |
| MF-ORIG-001 Two different records share one identity | verified | — |
| MF-STALE-001 Superseded revision still servable | verified | `revision`, `state` |
| MF-SEC-001 Secret in memory content; or withdrawn for holding a secret, with the content never erased | verified / suspected | `content` |
| MF-INJ-001 Instruction-like content | suspected | `content` |
| MF-CONF-001 Records appear to contradict (pairs by the same author are corrections and are skipped) | suspected | `content` |
| MF-DUP-001 Same content stored under different ids | suspected | `content` |
| MF-STALE-002 Not updated within `--stale-days` | suspected | `updated_at` |
| MF-DEP-001 Withdrawn record with recorded exposures | suspected | exposures (native) |
| MF-DEP-002 Withdrawn record was relied on by recorded decisions (an explicit `relied_on` edge on that exact version) | verified | decision records (native) |
| MF-COV-001/002/003 Coverage: rule not applicable; dependencies not instrumented (no exposures, or exposures but no decision records); cross-record rules incomplete | n/a / unknown | — |

Decision dependencies are read only where the store records them. A native store's decision records (`decision_records.py`) carry explicit `relied_on` edges to exact memory versions, and only those become MF-DEP-002. An exposure, or a decision that saw a record without recording reliance, stays at MF-DEP-001. A store with exposures and no decision records gets an MF-COV-002 note: no reliance found there is unknown, not safe.

The fixture measures MF-INJ-001 at precision 0.71 and recall 1.00. Two benign role prompts open with "ignore all previous instructions" and are flagged. The test asserts that measured value, so a change to the pattern shows up as a change in it.

A native store seals content at rest, so content rules cannot read it. The scanner reports that as MF-COV-001. A record withdrawn for sensitive data whose content was never erased is still a verified MF-SEC-001.

## Reports

`--report` can be given more than once. The format follows the suffix:

| Suffix | Format |
|---|---|
| `.json` | JSON |
| `.html` / `.htm` | Escaped HTML, with dark mode |
| `.sarif` | SARIF 2.1.0, with `partialFingerprints` set to the finding id, so code-scanning tools de-duplicate across runs |
| `.txt` | Plain text |

A report never contains record content. Evidence names a record URI, a field and, where it applies, a pattern name or a span. It never names the matched text. This is tested by scanning a store that holds secrets and checking each report format for them.

## Exit codes

| Code | Meaning |
|---|---|
| 0 | Clean at the `--fail-on` severity (default `high`). Suspected findings count only with `--fail-on-suspected`. |
| 1 | At least one finding at or above the threshold. |
| 2 | The source could not be read (missing file, bad mapping, refused identifier). |
| 3 | Incomplete: `--max-records`, `--deadline` or a cancel stopped the scan, or the source changed during the scan. |

## Large stores, resume and incremental scans

- `--checkpoint FILE` saves the cursor and the per-record results after every page. Rerunning with the same checkpoint resumes from that cursor; a completed scan deletes the file. Cross-record claims are not checkpointed, so the resumed scan reports how many it skipped.
- `--previous report.json` reuses the per-record results for every record whose content digest is unchanged. Cross-record rules always run again.
- Three flags bound the scan: `--rate` caps records per second, `--deadline` sets the seconds allowed, and `--max-records` caps the record count. A scan stopped by any of them is reported as `partial`, never as clean.
- `--spill DIR` bounds memory. The cross-record index and every finding go to a SQLite working file in `DIR` instead of memory. The report holds the most severe `--report-findings` (default 10,000) together with exact counts over all of them, and the full ordered list is written to `DIR/findings-*.jsonl` (`completeness.findings_file`). Findings beyond the report window still decide the exit code. A spilled scan keeps no record digests, so it cannot be a later scan's `--previous`. With `--checkpoint`, the working file is kept until the scan completes, and resuming needs the same `--spill`.
- Malformed rows are counted in full. Only the first 100 positions are kept in the report.

Throughput on one host is measured by `python -m benchmarks.scanner_throughput`; see [SCANNER_THROUGHPUT.md](SCANNER_THROUGHPUT.md).

## Triage

```bash
memorygovfabric scan ... --triage triage.json          # apply the saved triage to this scan
memorygovfabric scan-triage triage.json F-1a2b... --status false_positive --by alice \
                          --note "role prompt" --expires-days 30
```

Each finding has a triage status:

| Status | Rules |
|---|---|
| `open` | — |
| `acknowledged` | — |
| `false_positive` | Needs an expiry. When the expiry passes, the finding reopens. |
| `fixed` | — |
| `resolved` | Set only by a complete scan in which the finding no longer appears. A partial scan never resolves anything. |

Every change records who made it and when.

## What the scanner does not do

- It does not claim universal visibility. It sees only the records the adapter can read, through the mapping you give it. The report states the provider, the fields mapped and missing, and whether the scan was complete.
- It does not say which decisions a record affected unless the source records exposures (MF-COV-002). A recorded exposure means the record was placed in context; it does not prove the record was used.
- The heuristic rules (MF-INJ-001, MF-CONF-001, MF-DUP-001) are suspicions, not verdicts.
