# Local incident runbook drills

Run all local drills and write the machine-readable report:

```powershell
python tools/runbook_drill.py --drill all
```

Or run one with `--drill outage`, `key-loss`, `corrupt-db`, or
`mass-retraction`. The drills cover a temporarily unavailable federation
recipient, a missing external key store, a tampered event chain, and a
100-descendant correction/retraction cascade. They use local fixtures and
never contact a remote peer or external service.

The default report is `research/results/p3-10-runbook-drills.json`. The outage
and corruption drills simulate failure modes in-process; they are not physical
network or arbitrary storage-failure exercises. Tests verify every selector
and check the 100-descendant result.

If a store is irrecoverable, stop writes and preserve the original database and
key material for investigation. Restore only from a separately verified backup
and matching keys; if the required key is permanently lost, encrypted content
cannot be recovered. Do not claim successful recovery from metadata-only checks.

## Drills on a deployed cluster (CI `helm-install` job)

Every CI run also deploys the shipped Helm chart, with the image built from
that commit, onto a fresh single-node Kubernetes cluster (kind), and drills
the runbooks against the running deployment:

| drill | runbook | what is checked |
|---|---|---|
| install | `docs/DEPLOYMENT.md` | the pod becomes ready; the dashboard answers through the service and refuses a request without the token |
| pod loss | `docs/DEPLOYMENT.md` | the pod is deleted; the replacement serves the same store (same memory count) |
| kill switch | `docs/RUNBOOKS.md` §13 | `halt-actions` makes `actions-status` exit 3 and `/api/health` report `actions_halted` with actions not allowed; `resume-actions` clears both |
| backup and restore | `docs/RUNBOOKS.md` §8 | `backup --with-keys`, `export-erasure-ledger` and `restore` run inside the pod; the restored store passes `doctor` and holds the same memory count |

What this is not: an operator-run staging environment with production-like
data, traffic, storage classes or networking. The cluster is ephemeral and
local to the CI runner, created and destroyed by each run. It is real
Kubernetes running the chart and image as shipped, which is what a chart
or image defect needs (the first run of this job found the pod could never
start: see CHANGELOG, "The Helm chart starts its pod").
