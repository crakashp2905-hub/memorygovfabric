# CP18-04: the standing rules, and what holds each one

The rule (CHECKLIST.md §18): *"Do not bypass tests, lower preregistered
thresholds after seeing results, fake real-provider calls, or remove security
checks for benchmark speed."* A rule held only by good intent is not evidence.
Each clause below names the check that fails CI when the rule is broken.

| clause | held by | fails when |
|---|---|---|
| do not bypass tests | CI collects the whole `tests/` tree with pinned pytest (`tests/test_suite_hygiene.py`); every skip must name its condition (`tests/test_standing_rules.py::NoTestIsSkippedUnconditionally`) | a job stops collecting the full tree; a test is skipped with no condition |
| do not lower preregistered thresholds after seeing results | `tools/prereg_lock.py`: every registration a result cites is sha256-locked in `research/prereg/LOCKED.json` (`tests/test_prereg_lock.py`); results themselves are frozen by `tools/frozen_results.py` (`tests/test_release_guards.py`) | a cited registration changes or is deleted; a result is cited without its registration being locked. `--write` never re-hashes a changed registration: the remedy is to restore it and register the change as a new file |
| do not fake real-provider calls | the `qdrant`, `mem0`, `graphiti` and `letta` jobs run against real servers or libraries and fail on any skipped test; the Qdrant job's image must be a qualified version (`tests/test_standing_rules.py::RealProviderJobsCannotSkip`). Results from a real provider record the version the server itself reported (CP15 v3) | a provider job loses its no-skip guard; the Qdrant image leaves the qualified versions |
| do not remove security checks | Trivy gate on CRITICAL with exit 1, pip-audit, bandit at medium/medium, the secret scan and CodeQL for Python on `main` and release branches (`tests/test_standing_rules.py::SecurityChecksStay`) | any of these steps is removed or weakened in the workflow |

## The history, before the lock existed

A lock protects the future. For the past,
`python tools/prereg_lock.py --audit-history` takes each of the 97 cited
registrations as it stood at the commit where a result first cited it, and
compares the numbers in it with the numbers now. The project's three
renames and the moves of documents under `docs/` are normalised out. A
threshold cannot change without a number changing.

Run at the commit that adds this file: **3 of 97** registrations differ.
**In all three, numbers were only added and none removed.** Each is a
disclosed amendment, read by hand:

| registration | commit | what changed |
|---|---|---|
| `research/prereg/heldout-agent-qualification-v1.md` | `af46030e` "Freeze held-out qualification thresholds" | appended a pointer to the machine-readable threshold registry and the sentence "No replacement seed set is permitted under v1": a tightening |
| `research/prereg/matched-agent-arms-v1.md` | `8e2ee46c` "Define outcome hierarchy for agent comparisons" | an outcome hierarchy for **future** replications, which states that it was written after the v1 outcomes had been seen, and so downgrades the v1 report to exploratory |
| `research/prereg/phase-a-real-agent-benchmark.md` | `29355537` "The oracle was not a ceiling: correct it, and void two criteria of the run" | a dated amendment voiding two criteria after an arm beat the oracle: the incident AGENTS.md 8b records |

No registration had a number removed after it was cited.
