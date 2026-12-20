# Memory policy as code

Status: **experimental** (`policy_code.py`, `policy_cli.py`; capability `policy.code`).

A policy bundle is a JSON document saying how memories may be trusted and acted
on. It compiles to the rules the action gate and the store already enforce:
`actions.ActionPolicy` / `ToolRule` and the `MemoryFabric` settings. There is
no second rule engine. A gate built from a compiled policy is the same gate,
and it checks in the same fail-closed order.

```
memorygovfabric policy template team --tool issue_refund --grant support-bot:issue_refund > team.json
memorygovfabric policy validate team.json                     # exit 0, or 2 with {"refused": {code, path, message}}
memorygovfabric policy diff team.json --registry pol.db --against store.db
memorygovfabric policy propose team.json --registry pol.db --actor ana
memorygovfabric policy approve team-preset 1 --registry pol.db --actor lead
memorygovfabric policy explain --registry pol.db --tool issue_refund
memorygovfabric policy rollback team-preset 1 --registry pol.db --actor ana   # a new revision; still needs approval
```

The registry commands read the signing key from `--key-file` or
`MEMORY_FABRIC_POLICY_KEY_FILE`. They read the approvers from `--approvers` or
`MEMORY_FABRIC_POLICY_APPROVERS`. Both are the host's configuration and never
come from a bundle. `serve --policy-registry pol.db` adds a read-only
**Policies** tab to the dashboard. The tab shows:

- the policy in force, or why there is none;
- which bundle decided each setting;
- each open proposal's change, including whether it loosens anything;
- the pending grants a change would void.

The tab also has an **editor** ("Draft a policy change"). It loads a preset
template (`GET /api/policies/template?mode=`), lets you edit the bundle, and
checks it (`GET /api/policies/draft?bundle=`): an invalid draft shows the same
machine-readable refusal code and path as `policy validate`, and a valid one
shows each setting it would change and whether it loosens anything, from a
dry run on the registry opened read-only. Nothing is proposed or stored from
the page. Download the bundle and propose it with the command shown, so the
proposer is a recorded identity. Drafts over 32 KiB are checked with
`policy validate` instead.

## Schema `memory-fabric.policy/1`

| Section | Field | Compiles to | Checklist concern |
|---|---|---|---|
| `tools.<tool>.evidence` | `min_independent_sources` (≥ 1) | `ToolRule.min_independent_sources` | independent origins |
| | `min_authority` (`unverified` / `elevated`) | `ToolRule.min_authority` | provenance, source trust |
| | `required_checks` (from `certificates.KNOWN_CHECKS`) | added to `ALWAYS` | provenance |
| | `refuse_provisional`, `require_fresh` | `ToolRule` | source trust, validity |
| `tools.<tool>.approval` | `required` | `requires_human_approval` | approvals |
| `tools.<tool>.grant` | `required` | `requires_grant` | approvals |
| `agents` | agent → tools | `ActionPolicy.grants` | scope |
| `approvers` | ids | `ActionPolicy.approvers` | approvals |
| `scope` | `"global"` or `{"tenants": [...]}` | which tenants the bundle applies to | scope |
| `store` | `review_new_memories`, `hold_suspicious`, `recognise_copies` | `auto_activate`, `hold_suspicious`, `recognise_copies` | conflict handling |
| | `contest_restatements` | `contest_restatements` | correction |
| | `encryption_profile` (`default` / `production`) | `crypto_profile` | |
| `retention` | `deprecated_grace`, `quarantine_grace`, `unused_candidate` (`"30d"`), `protected_tags` | `RetentionPolicy` | retention |
| | `expires_at` (`"2027-01-01T00:00:00Z"`) | the registry refuses an expired bundle | validity of the policy itself |

## Refused at validation

Every refusal carries a stable code and the path of the offending field.

| Code | Example |
|---|---|
| `malformed_policy` | not JSON, or not an object |
| `unknown_policy_schema` | `"schema": "memory-fabric.policy/9"` |
| `unknown_field` | `"priority": 1`, or `evidence.min_sources` |
| `missing_field` | no `name` |
| `invalid_type` | `true` or `"2"` where an integer is expected |
| `invalid_duration` | `"30 days"`, `30` |
| `invalid_value` | a wildcard tool name such as `refund*`, an unknown check, a date without `Z` |
| `ambiguous_precedence` | a JSON key given twice, or an agent or tool listed twice |
| `undefined_tool` | a grant to a tool no applicable bundle defines |
| `weakens_invariant` | `protected: false`, `min_authority: "untrusted"`, fewer than 1 source, `refuse_suspicious: false`, `withhold_hostile_sources: false`, a protected retention tag removed, a grace under one day |
| `self_approval` | an approver who also holds tool grants, in one bundle or across merged ones |

Tenant isolation, the action fence, erasure and the gate's check order are not
fields here at all. No bundle can turn them off.

A bundle is data. The loader is `json` with a duplicate-key check. Nothing in
a bundle is evaluated, imported or executed, and a test checks that the
module imports no `pickle`, `yaml` or `importlib` and calls no `eval`, `exec`
or `compile`.

## Precedence: deny-overrides

Several bundles can apply to one tenant: the global ones and the ones scoped to
that tenant. Their merge follows these rules:

- **Requirements:** for each one the strictest value wins. That means more
  sources, the higher authority floor, and any `true` among approval, grant,
  freshness and provisional refusal. Required checks are united.
- **Grants:** an agent's tools are the intersection across the bundles that
  mention that agent. A bundle that does not mention an agent leaves the
  agent as the other bundles say.
- **Approvers:** the intersection across the bundles that list approvers.
- **Store settings:** the stricter value wins. `production` encryption beats
  `default`.
- **Retention:** the longer grace wins, because deletion is the irreversible
  side, and protected tags are united.

There are no priorities. A setting stated twice inside one bundle is refused,
so no tie needs breaking. The merge depends only on the set of
`(bundle, revision)` pairs: the same set in any order gives the same policy,
digest and `policy_id`, and `test_policy_code.py` checks this. A tenant-scoped
bundle cannot loosen a global one.

## Lifecycle

`PolicyRegistry` keeps every revision in one SQLite file:

1. **propose:** validated first. An invalid bundle is never stored, so it can
   never become active.
2. **approve:** by a registered approver who is not the proposer. A
   revision that loosens the merged policy for any tenant it touches needs
   `acknowledge_loosening`. The previous active revision becomes
   `superseded`.
3. **rollback:** proposes an earlier revision's content as a new revision,
   which is approved like any other. History is never rewritten.

Each activation is signed with HMAC-SHA256 over (schema, name, revision,
digest) using the host's key. On every read the registry checks each active
revision. A revision fails the check when:

- its signature does not verify (another key, or a copied row:
  `policy_signature_invalid`);
- its content does not match the signed digest (edited in the file:
  `policy_signature_invalid`);
- its `expires_at` has passed (`policy_expired`).

In any of these cases `action_policy()` raises instead of returning anything
more permissive. With nothing active it raises `no_active_policy`.

## Binding and revalidation

`policy_id` is `pac/1:<name>@<revision>+…:<digest16>`. The gate records it on:

- every decision (`ActionGated.policy_id`);
- every execution receipt (`ActionAttempted` / `ActionExecuted.policy_version`);
- every grant it issues, where the stored grant binding is
  `sha256("grant/2|policy_id|binding")`.

A grant issued under one policy is therefore refused under another, with
`grant_binding_mismatch`. A policy change revalidates pending actions by
construction, and `preview` lists the unused, unexpired grants it voids.
Certificates are bound separately, to the store's exposure policy
(`policy_current`).

## Dry run, diff and simulation

`dry_run` / `policy diff` validate a bundle and merge it with the other active
bundles, then report:

- every changed setting and whether it **tightens** or **loosens**;
- the tools and agents affected;
- the pending grants the change voids;
- with `--against STORE`, a **simulation** that replays the store's recorded
  `ActionGated` decisions under the new policy.

The simulation re-checks evidence against the new authority floor and
independent-source count. It uses the functions the gate uses
(`authority.of`, `Independence.corroboration`) and reads the store as it is
now. A decision that would now need an approval or grant is reported apart
from one that would be refused: the record does not say whether one would
have been supplied. The simulation writes nothing.

## Templates and migration

`policy_code.template(mode)` produces the `personal` / `team` / `regulated`
presets as bundles. `test_policy_code.py::Equivalence` checks two things for
each mode:

- the compiled `ToolRule` equals `presets.tool_rule(mode, tool)`;
- the store settings equal `presets.store_settings(mode)`.

`from_action_policy(policy, name)` turns a hand-built `ActionPolicy` into a
bundle and back without change. It refuses what policy/1 cannot express
(requirement graphs, claim predicates) and what it may not express (for
example, untrusted evidence).

## Limits

- The dashboard edits and checks drafts but does not write: proposing, approving
  and rolling back are CLI or SDK operations, where proposer and approver
  identities are recorded.
- Requirement graphs and claim predicates (`ToolRule.requirement_graph`,
  `claim_predicates`) stay in code.
- One registry file per host. There is no replication, and the signing key is
  the host's to protect, like the store's keys.
