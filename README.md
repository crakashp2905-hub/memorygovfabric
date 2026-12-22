# MemoryGovFabric

**When a fact turns out to be wrong, stop your agents acting on it.**

Your agent looked something up, and is about to act on it. Meanwhile someone found out it
was wrong. Deleting it from the vector store doesn't help: the agent already read it, and a
plan may already be built on it. MemoryGovFabric checks the facts behind an action at the
moment it runs, and blocks it with a reason.

[![CI](https://github.com/crakashp2905-hub/memorygovfabric/actions/workflows/ci.yml/badge.svg)](https://github.com/crakashp2905-hub/memorygovfabric/actions/workflows/ci.yml)
![Python](https://img.shields.io/badge/python-3.11%20%7C%203.12%20%7C%203.13-blue)
![Dependencies](https://img.shields.io/badge/runtime%20dependencies-0-brightgreen)
![License](https://img.shields.io/badge/license-Apache--2.0-blue)

## Five minutes, on the Qdrant collection you already have

Nothing is migrated, and nothing is written to Qdrant.

```bash
pip install git+https://github.com/crakashp2905-hub/memorygovfabric.git
```

```python
from memorygovfabric.guard import Blocked, Guard

guard = Guard.over_qdrant("http://localhost:6333", "facts", text_field="text", path="guard.db")

def set_relief_valve(pump, bar):
    print(f"{pump} set to {bar} bar")

# 1. Name the points an action relies on. Search hits work too, and are better.
guard.run(set_relief_valve, "P-14", 12, because=[1])

# 2. Someone finds out the fact is wrong.
guard.withdraw(1, reason="the vendor re-specified it", by="shift-lead")

# 3. The same action is now blocked, in every process that shares guard.db.
try:
    guard.run(set_relief_valve, "P-14", 12, because=[1])
except Blocked as why:
    print(why)
```

```
P-14 set to 12 bar
Blocked: "Pump P-14 relief valve is set to 12 bar." was withdrawn by shift-lead: the vendor re-specified it.
```

No Qdrant to hand? `python examples/guard_quickstart.py` tells the same story offline. The
[five-minute guide](docs/GUARD.md) covers the rest of the API: six methods.

## What gets blocked

| Since the agent read the fact | The action |
|---|---|
| Someone withdrew it | Blocked, saying who and why |
| It was edited or deleted in Qdrant | Blocked: read it again |
| A conclusion was built on it (`guard.conclude`) | The conclusion is blocked too |
| It was withdrawn, then loaded again under a new id | Blocked: it repeats a withdrawn fact |
| Qdrant can't be reached | Blocked: nothing can be verified |
| Something unrelated changed | Runs |

## Should you use it, or write it yourself?

You can write a good version yourself. Ours took 71 lines and passes 12 of the 14 behaviour
checks we hold the guard to. In a test with a real
model, a careful hand-written rule made the same decision as the guard in all 192 cases. What you get here is not having to own that code, plus reworded copies and a
tamper-evident record of what ran on which facts. [The comparison](docs/GUARD.md#guard-or-your-own-code).

## Before you rely on it

- **It checks the facts you name.** If the agent leaves one out, nothing notices.
  Passing every search hit is safest but blocks more. [What we measured](docs/GUARD.md#tested-with-a-real-model).
- **It doesn't know what is true.** Someone, or something, has to withdraw the fact.
- **It is alpha.** Nobody outside the project has used it in production, and there has been
  no independent security review. [Limitations](docs/LIMITATIONS.md).

> **Alpha (source version 0.21.0), not tagged and not on PyPI: [release notes](docs/RELEASE_NOTES_0.21.0.md).**
> **4874 tests** (see [the current baseline](docs/VALIDATION.md#current-baseline)) run in CI
> on Linux, macOS and Windows.

**Run agents that change things? We'd like to watch you try it.** Open an issue and say what
your agents act on. [What a session looks like](docs/product/USABILITY_STUDY_KIT.md).

## The rest

The guard is a thin layer over a larger engine: a memory store with provenance, permissions,
an MCP server, federation and a dashboard. You don't need any of it to use the guard. If
you want it, start with the [quickstart](docs/QUICKSTART.md) or `memorygovfabric tour`.

[Five-minute guide](docs/GUARD.md) · [Quickstart](docs/QUICKSTART.md) · [Limitations](docs/LIMITATIONS.md) ·
[Security](SECURITY.md) · [Contributing](CONTRIBUTING.md) · [All docs](docs/README.md)

## License

Copyright 2026 C R Akash Preetham. Licensed under the
[Apache License, Version 2.0](LICENSE); see also [NOTICE](NOTICE).
