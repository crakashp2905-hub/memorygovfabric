# CP14-09 / CP16-03: signed artifacts (Sigstore keyless)

Run: CI job `signed-artifacts`, job id 157351503620, at commit
`b27c60b80919e1f07cb5e9db6d2a9c7773f0936d`. The record below is copied from that
job's log into `cp14-09-signing.json`.

The six artifacts were built from a clean checkout of that commit: the wheel,
the sdist, the CycloneDX SBOM, the in-toto provenance, a `docker save` of the
container image and the image id. Each was signed with Sigstore keyless signing
under the GitHub OIDC identity

    https://github.com/crakashp2905-hub/memorygovfabric/.github/workflows/ci.yml@refs/heads/claude/exposure-dependence-and-metrics

issued by `https://token.actions.githubusercontent.com`. `sigstore verify github`
(sigstore 4.6.0) then returned `OK` for all six, checking that identity,
repository, commit, trigger and ref.

| file | sha256 (prefix) | Rekor log index |
|---|---|---|
| memorygovfabric-0.21.0-py3-none-any.whl | d052607469af779c | 4538416830 |
| memorygovfabric-0.21.0.tar.gz | 1b1e26edeecb7e65 | 4538416914 |
| memorygovfabric-image.id | 221e375267e24f01 | 4538416870 |
| memorygovfabric-image.tar | 96277ccac6e46b15 | 4538416829 |
| memorygovfabric.cdx.json | 74207b875a2cae80 | 4538416825 |
| memorygovfabric.intoto.json | 1ea95ac674bc5367 | 4538416826 |

Negative checks in the same job:

- A copy of the wheel with one byte appended was refused with *Bundle message
  digest mismatch*.
- The real wheel, checked against the `release.yml` workflow identity, was
  refused with *Certificate's SANs do not match*.

What this does not show:

- The artifacts are CI-retained (14 days), not published. No PyPI upload, GitHub
  release or registry push happened, so CP16-05 and CP16-06 still apply.
- The image was signed as a saved archive, not as a registry digest
  (`cosign sign`). Pushing it to a registry is part of publication.
- A signature names the workflow and commit that built a file. It says nothing
  about whether the code is safe.
- Every push to a branch produces new signatures. This table records one run.
