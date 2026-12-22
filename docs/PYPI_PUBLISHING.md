# MemoryGovFabric publishing

**NO-GO for publication.** Nothing has been uploaded, no release tag has been
created. The owner approved the GitHub rename to `crakashp2905-hub/memorygovfabric`;
that rename and the About update are complete. Index accounts remain unchanged.

## Name

`pip index versions memorygovfabric` finds no distribution (checked 22 December 2026).
That shows no visible project; it is not a reservation or trademark clearance. The
owner chose the name.

An earlier version of this page said an existing company uses the MemoryGovFabric name.
That was wrong: the finding was about the project's previous name, and the rename
rewrote the sentence. No search for other users of the present name is recorded here.

## Local preparation

```
python -m pip install build twine
python -m build
python -m twine check --strict dist/*
python tools/fresh_machine.py dist/memorygovfabric-0.21.0-py3-none-any.whl
```

Build wheel and sdist once from the approved clean commit. Inspect archive
members: only the canonical package, assets, typing marker and required legal/
packaging files should ship. Tests, datasets, databases, caches and credentials
must not ship. Install each independently outside the checkout. Save hashes,
test output and exact source SHA. The alpha status and the Apache-2.0 license are
unchanged; a renamed distribution is not a stability qualification.

## Owner-side setup

Resolve naming rights and package-index acceptance first. Configure distinct
`testpypi` and `pypi` GitHub environments with required human reviewers and
deployment restrictions to approved version tags. Verify those protections
exist; a workflow declaration does not create review rules.

The GitHub `testpypi` and `pypi` environments are now configured and were read
back on 30 October 2026. Both require review by `crakashp2905-hub` and accept only
`v*` tags. Owner self-review is allowed; this is a human release-approval gate,
not an independent security assessment. Both name-clearance and release-gate
variables are explicitly `false`. Index-side trusted publishers have not been
verified: the browser integration could not initialize to inspect those accounts.
No upload, tag or approved-SHA flag has been created. Do not enable approval
variables or create a tag during preparation: the separate release workflow also
reacts to tags.

On each index, configure a trusted publisher (or pending publisher) with:

- Project: `memorygovfabric`, only if accepted by the index.
- Owner: `crakashp2905-hub`.
- Repository: `memorygovfabric`.
- Workflow: `publish-pypi.yml`.
- Environment: `testpypi` or `pypi`, matching the corresponding index.

Follow [official trusted-publishing guidance](https://docs.pypi.org/trusted-publishers/using-a-publisher/).
No API token is stored here. The GitHub workflow cannot configure index accounts
or guarantee acceptance of a pending project.

## The alpha comes first

The first upload is an **alpha for a handful of invited developers**. It does not wait for
independent review or a pilot, because those need something people can install. The
owner approved this order on 22 December 2026. It changes nothing for a full release, whose
gates are below.

What the owner does, once:

1. On test.pypi.org and pypi.org, add the pending trusted publisher described above.
2. In the GitHub repository variables, set `MEMORY_FABRIC_NAME_CLEARED=true` and
   `MEMORY_FABRIC_ALPHA_APPROVED_SHA` to the exact commit. Leave
   `MEMORY_FABRIC_RELEASE_GATES_PASSED` at `false`: those gates have not passed.
3. Tag that commit: `git tag v0.21.0 <sha> && git push origin v0.21.0`. `release.yml` also
   sees the tag and does nothing, because its own gate is still closed.
4. Run *Publish approved MemoryGovFabric distributions* on the tag, channel `alpha`,
   index `testpypi`; install it in a clean environment; then the same with `pypi`.

The alpha channel still requires green CI on that commit, the full test suite, the package
audit and the reviewer on the environment. It refuses a version whose metadata is not
classified as alpha.

## Approval and upload of a full release

The workflow is manual-only, on an approved version tag. The owner must set
`MEMORY_FABRIC_NAME_CLEARED=true`, `MEMORY_FABRIC_RELEASE_GATES_PASSED=true` and
`MEMORY_FABRIC_APPROVED_SHA` to the exact approved commit. Leave these unset while
gates remain open. Qualification requires successful CI on that exact SHA,
matching versions, full tests, strict metadata checks and clean installations.
Only the publication job receives OIDC permission. It downloads the artifacts
built once by the qualification job and refuses duplicate uploads.

TestPyPI comes first. After a verified upload, install that exact version into
a clean environment with no source checkout on the import path:

```
python -m pip install --index-url https://test.pypi.org/simple/ --no-deps memorygovfabric==0.21.0
python -c "import memorygovfabric; print(memorygovfabric.__file__)"
memorygovfabric --help
```

The core has zero dependencies, so no extra index is needed for this smoke test.
Do not claim this command succeeded until the uploaded artifact is tested.
Production upload requires a separate human approval and protected environment.
Do not dispatch production while any required review/pilot/release gate is open.
