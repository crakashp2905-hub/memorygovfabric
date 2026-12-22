# CONTRIBUTING.md

Read [AGENTS.md](AGENTS.md) first; its rules are binding.

The implementation uses `src/memorygovfabric`. Use `python -m pip install -e .` for
interactive development. Source test packages add that source root explicitly;
clean-wheel acceptance clears source-path overrides and runs outside the checkout.

## Repository layout

| folder | what it holds |
|---|---|
| [`src/memorygovfabric/`](src/memorygovfabric/) | The product: library, CLI, servers and dashboard. The only code in the `memorygovfabric` wheel |
| [`tests/`](tests/) | The test suite for the product, the tools and the research harnesses |
| [`docs/`](docs/README.md) | Every current document: guides, reference, operations, architecture, the schema spec and the roadmap |
| [`examples/`](examples/README.md) | Runnable integration examples |
| [`deploy/`](deploy/), `Dockerfile` | Docker, Compose and Helm |
| [`labs/`](labs/README.md) | `memorygovfabric-labs`, the separately released research package (causal replay, Vega) |
| [`memeval/`](memeval/), [`benchmarks/`](benchmarks/) | The evaluation library and the benchmark harnesses |
| [`experiments/`](experiments/) | Registered experiment harnesses. Each writes its raw rows to `research/results/` |
| [`research/`](research/) | Research data: raw result rows, JSON records, registrations in machine form |
| [`docs/research/`](docs/research/SCORECARD.md) | Research write-ups: pre-registrations, result reports and the scorecard |
| [`qualification/`](qualification/), [`product/`](product/) | Release qualification records and the capability registry (reports in [`docs/qualification/`](docs/qualification/)) |
| [`tools/`](tools/) | Generators, checkers and the release gate used by CI |
| [`archive/`](archive/README.md) | Retired code and superseded documents, kept for history. Not built, linted or tested |

Only files that tools look for at the root stay there: README, AGENTS.md,
CHANGELOG.md, CONTRIBUTING.md, SECURITY.md, LICENSE, NOTICE and the build files.
Everything else that is prose goes in `docs/`; the only other Markdown files are the
package READMEs (`examples/`, `labs/`, `memeval/`, `archive/`). Data stays beside the
code that produces it, so a research report is in `docs/research/results/` and its raw
rows are in `research/results/`. Some experiment scripts still write their report next
to their rows when given an output directory; move the `.md` under `docs/` when you
commit it. The exception is a document that hash-pinned code or a run record reads by
path (56 preregistrations and reports): it stays in `research/` where that record expects
it, because moving it would break the evidence. Retire material by moving it to
`archive/` and listing it in [archive/README.md](archive/README.md), not by
deleting it.

## Licensing of contributions

The repository is licensed under the [Apache License, Version 2.0](LICENSE),
with the copyright notice in [NOTICE](NOTICE). Under section 5 of that
license, a contribution you submit is licensed under the same terms unless you
say otherwise in writing. `labs/` and `memeval/` carry byte-identical copies of
`LICENSE` and `NOTICE` because a distribution cannot ship files from outside
its own directory; `tests/test_license.py` fails if they drift.

## Before you push

```bash
sh tools/install-hooks.sh      # once: refuses force-pushes and deletions of protected branches
python tools/check.py          # regenerate docs, lint, type-check, doc tests, adversarial gate
python tools/check.py --full   # and the full unit suite
```

Some documents are **generated**, and CI fails if they are stale:

| document | regenerate with |
|---|---|
| `docs/STABILITY.md` tier lists | `python tools/gen_stability.py` |
| `docs/API.md`, `docs/CLI.md` | `python tools/gen_reference.py` |
| test counts in README.md and docs/VALIDATION.md | `python tools/count_tests.py --write` |

`tools/check.py` runs all three. Other checks that guard the docs:

- every relative link resolves (`tests/test_doc_links.py`);
- every doc in `docs/` is in `docs/ALL_DOCS.md` (`tests/test_doc_index.py`);
- every Python block in the README, quickstart, concepts and cookbook runs
  (`tests/test_doc_examples.py`), and every offline example runs
  (`tests/test_examples_run.py`);
- every CLI option has help, and every action-gate and limit reason code is
  explained in `docs/TROUBLESHOOTING.md`;
- user-facing documents describe the product, not the research behind it:
  no links into `research/`, no experiment ids
  (`tests/test_user_docs_no_research.py`). Research belongs in `docs/research/`
  and the maintainer documents.

A change to behaviour updates every affected document in the same commit,
including the CHANGELOG.

## Adding a feature
1. Name the milestone in [docs/ROADMAP.md](docs/ROADMAP.md) it belongs to. If its gate hasn't passed, the feature waits.
2. If it changes the memory schema or event types, update [docs/SPEC.md](docs/SPEC.md), bump `schema_version`, and add a migration.
3. Add unit tests. For estimators or policies, also add known-answer tests on RuleWorld.
4. A change to the store's behaviour goes in the service that owns it
   (`memorygovfabric/_fabric/`, table in docs/ARCHITECTURE.md §6), not in
   `fabric.py`. A new public `MemoryGovFabric` method is added to
   `tests/data/memory-fabric_api.json`, deliberately.
5. A new security guard (a tenant, visibility, signature, grant or limit
   check) gets a mutant in `tools/mutation_check.py` naming the tests that
   must notice it removed; CI fails on a survivor.
6. Declare the module's tier (`__stability__ = "stable" | "beta" | "experimental"`). New
   mechanisms start experimental and stay off the default path.
7. If it adds a refusal a user can see, give it a reason code and a row in
   `docs/TROUBLESHOOTING.md`. If it adds a CLI option, give it help text.

## Adding an experimental mechanism
1. Write a pre-registration in `docs/research/prereg/<id>.md`: hypothesis, primary metric, threshold, baselines, seeds, expected cost.
2. Implement it behind the relevant protocol (estimator, exposure policy, conflict detector, firewall policy), not as a special case.
3. Run the baselines and ablations from [docs/EVALUATION.md](docs/EVALUATION.md).
4. Record the decision (proceed / kill / pivot) in `docs/research/decisions/`.

## Graduating from research to product
A mechanism moves into the stable SDK only when it has:
- a reproducible result against its baselines
- a documented failure analysis
- a security review against [SECURITY.md](SECURITY.md)
- an API-stability review
