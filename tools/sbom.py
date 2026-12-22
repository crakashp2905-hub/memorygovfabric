"""Software bill of materials and build provenance, from the lock file.

    python tools/sbom.py [--out sbom.cdx.json] [--wheel dist/*.whl] [--provenance prov.json]

The SBOM is CycloneDX 1.5 and is built from `uv.lock`, so every component
carries the *resolved* version, a `pkg:pypi` purl and the lock's sha256 of its
source distribution, not the version range written in `pyproject.toml`. The
core has no runtime dependencies (`dependencies = []`); every component is
`optional` and names the extras that pull it in, transitively. Development
groups are not shipped and are not listed.

The provenance is an in-toto v1 statement with a SLSA v1 build predicate,
naming each wheel by sha256, the exact commit and whether the tree was clean.
This tool writes it unsigned; it records what was built from what. The CI job
`signed-artifacts` then signs it, with the wheel, sdist and SBOM, using
Sigstore keyless signing, which is what binds it to who built it (SECURITY.md,
"Verifying a signed artifact").
"""

from __future__ import annotations

import argparse
import hashlib
import json
import platform
import subprocess
import sys
import time
import tomllib
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]


def _norm(name: str) -> str:
    return name.lower().replace("_", "-").replace(".", "-")


def _load_lock(path: Path) -> dict[str, dict[str, Any]]:
    lock = tomllib.loads(path.read_text(encoding="utf-8"))
    return {_norm(pkg["name"]): pkg for pkg in lock.get("package", [])}


def _closure(packages: dict[str, dict[str, Any]], roots: list[dict[str, Any]]) -> set[str]:
    """Every package reachable from `roots` (dicts with name and optional extra list)."""
    seen: set[str] = set()
    stack = [(_norm(r["name"]), tuple(r.get("extra", ()))) for r in roots]
    visited: set[tuple[str, tuple[str, ...]]] = set()
    while stack:
        name, extras = stack.pop()
        if (name, extras) in visited or name not in packages:
            continue
        visited.add((name, extras))
        seen.add(name)
        pkg = packages[name]
        children = list(pkg.get("dependencies", []))
        for extra in extras:
            children += pkg.get("optional-dependencies", {}).get(extra, [])
        stack.extend((_norm(c["name"]), tuple(c.get("extra", ()))) for c in children)
    return seen


def sbom(lock_path: Path | None = None, pyproject: Path | None = None, *,
         wheels: list[Path] | None = None, timestamp: str | None = None) -> dict[str, Any]:
    packages = _load_lock(lock_path or ROOT / "uv.lock")
    project = tomllib.loads((pyproject or ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]
    root = packages[_norm(project["name"])]
    if root.get("version") != project["version"]:
        raise SystemExit(f"uv.lock has {project['name']} {root.get('version')}, "
                         f"pyproject.toml has {project['version']}: the lock is stale")
    required = _closure(packages, list(root.get("dependencies", [])))
    by_extra: dict[str, set[str]] = {}
    for extra, roots in sorted(root.get("optional-dependencies", {}).items()):
        if extra == "test":
            continue  # test tooling, not a runtime extra
        by_extra[extra] = _closure(packages, roots)
    names = sorted(required | set().union(*by_extra.values()) if by_extra else required)
    components = []
    for name in names:
        pkg = packages[name]
        hashes = []
        sdist_hash = (pkg.get("sdist") or {}).get("hash", "")
        if sdist_hash.startswith("sha256:"):
            hashes.append({"alg": "SHA-256", "content": sdist_hash.split(":", 1)[1]})
        extras = sorted(e for e, members in by_extra.items() if name in members)
        components.append({
            "type": "library", "bom-ref": f"pkg:pypi/{name}@{pkg['version']}",
            "name": name, "version": pkg["version"], "purl": f"pkg:pypi/{name}@{pkg['version']}",
            "scope": "required" if name in required else "optional",
            "hashes": hashes,
            "properties": [{"name": "memorygovfabric:extra", "value": e} for e in extras]
            + [{"name": "memorygovfabric:locked-wheels",
                "value": str(len(pkg.get("wheels", [])))}],
        })
    main_component: dict[str, Any] = {
        "type": "library", "bom-ref": f"pkg:pypi/{_norm(project['name'])}@{project['version']}",
        "name": project["name"], "version": project["version"],
        "purl": f"pkg:pypi/{_norm(project['name'])}@{project['version']}"}
    if wheels:
        main_component["hashes"] = [{"alg": "SHA-256", "content": _sha256(w)} for w in wheels]
    return {"bomFormat": "CycloneDX", "specVersion": "1.5", "version": 1,
            "metadata": {"timestamp": timestamp or time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                         "component": main_component,
                         "properties": [{"name": "memorygovfabric:source", "value": "uv.lock"}]},
            "components": components}


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def _git(*args: str) -> str:
    return subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True,
                          check=True).stdout.strip()


def provenance(wheels: list[Path], *, command: str, commit: str | None = None,
               dirty: bool | None = None, started: str | None = None) -> dict[str, Any]:
    commit = commit or _git("rev-parse", "HEAD")
    dirty = bool(_git("status", "--porcelain", "--untracked-files=no")) if dirty is None else dirty
    return {
        "_type": "https://in-toto.io/Statement/v1",
        "subject": [{"name": w.name, "digest": {"sha256": _sha256(w)}} for w in wheels],
        "predicateType": "https://slsa.dev/provenance/v1",
        "predicate": {
            "buildDefinition": {
                "buildType": "https://github.com/crakashp2905-hub/memorygovfabric/tools/sbom.py@v1",
                "externalParameters": {"command": command},
                "internalParameters": {"python": platform.python_version(),
                                       "platform": platform.platform()},
                "resolvedDependencies": [{"uri": "git+repository", "digest": {"gitCommit": commit}},
                                         {"uri": "uv.lock",
                                          "digest": {"sha256": _sha256(ROOT / "uv.lock")}}],
            },
            "runDetails": {"builder": {"id": "unsigned-local-or-ci"},
                           "metadata": {"startedOn": started or time.strftime(
                               "%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                                        "memorygovfabric:tree-dirty": dirty,
                                        "memorygovfabric:signed": False}},
        },
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--out", type=Path, default=None)
    parser.add_argument("--wheel", type=Path, nargs="*", default=[])
    parser.add_argument("--provenance", type=Path, default=None)
    args = parser.parse_args(argv)
    bom = sbom(wheels=args.wheel)
    text = json.dumps(bom, indent=2) + "\n"
    if args.out:
        args.out.write_text(text, encoding="utf-8")
    else:
        sys.stdout.write(text)
    if args.provenance:
        if not args.wheel:
            parser.error("--provenance needs --wheel")
        args.provenance.write_text(json.dumps(provenance(
            args.wheel, command="python -m build --wheel"), indent=2) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
