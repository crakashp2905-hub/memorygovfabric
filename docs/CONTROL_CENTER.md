# Control Center

`memorygovfabric --db STORE serve` starts the Control Center: one read-only web
page over the store. It shows what the CLI and SDK do; it changes nothing.
Every view that would lead to a change prints the command that makes it,
which needs an operator credential.

## Where things are

| You want | Tab | Notes |
|---|---|---|
| Overview | Start here, Your impact | Setup progress, the guide, the frozen withholding reference (labelled as synthetic, not this store) |
| Findings | Health scan | A `memorygovfabric scan` report, with `serve --scan-report` |
| Incidents | Incidents, Blast radius | Lifecycle, waiting items, redacted export |
| Graph | Knowledge map | Lineage and the agent knowledge map |
| Decisions | Actions, Replay | Protected actions, receipts, reconciliation; decision replay |
| Policies | Policies | With `serve --policy-registry`; shows, does not edit |
| Providers | Gateway | With `serve --gateway-db`; delivery and reconciliation per namespace |
| Audit | Audit log | The whole event log, newest first, paged; no content or free-text reasons |
| What is supported | Capabilities & limits | Each capability's status and registered limits; research results are not offered as product features |

## The header strip

Shown on every view, and refreshed with it:

- **Tenant**: narrows the tenant-scoped views (Audit log, Policies, the
  agent knowledge map). "All tenants" is the default.
- **gateway**: the gateway's mode, `observe` or `enforce`, or "not
  configured" when the page was started without `--gateway-db`. An
  unconfigured gateway is never shown as healthy.
- **providers**: namespaces whose last reconciliation completed, out of all
  known, plus dead-lettered and ambiguous deliveries; "unknown (no gateway)"
  without one.
- **corrections**: retractions still owed to other stores, and how many no
  recipient has acknowledged.

Each view marks itself as loading while it fetches, and a view that fails to
load says so in place, with the error, instead of showing an empty page.

## Access

The server binds to loopback by default and needs a token even there; any
other address needs authentication. With `--operators-file`, each operator
has their own token and every request is attributable in the access log.
Every mutating HTTP method is refused with 405. An operator given a role in
the operators file is restricted by the server to the routes that role's tabs
use; anything else is a 403, whatever the page shows. The page reads the role
from `/api/whoami` and locks the "View as" selector to it. For an operator
without a role, the selector only changes which views are emphasised: it
unlocks nothing.

## Tested

- `tests/test_control_center_ui.py`: every tab has a section and a loader,
  the audit feed pages newest-first and carries no content, tenant
  filtering, the status strip's unknown states.
- `tests/test_control_center_browser.py`: Chromium through Playwright. No
  token and a wrong token get 401; POST/PUT/PATCH/DELETE get 405; every tab
  opens and finishes loading without an error; a planted credential appears
  nowhere in the page after every view has rendered; tabs open from the
  keyboard, every control has an accessible name, the skip link targets the
  main region, the command palette opens with Ctrl+K; the tenant selector
  filters the audit log; at 375 px wide no view scrolls sideways. It runs in
  the `browser` CI job and skips where Node or Playwright is missing.

Not tested: screen-reader output with a real assistive technology, and
browsers other than Chromium.
