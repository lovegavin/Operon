# Operon

**Bioinformatics workflows that run where the data is — composable, auditable and agent-operable.**

Operon 0.0.0 is a full rewrite (the 4.x / 6.0.0 line is removed). It ships as
independently versioned products that all report `0.0.0` plus a build integer:

| Product | What it is |
| --- | --- |
| **Root** (`operon/`) | The local root you install: accounts, sessions, slots, libraries, graphs, capsules, mailbox, receipts, audit, remote roots, MCP and the HTTPS API. |
| **Slots** (`operon/slots/`) | Independently installed interpreter packages that execute graph steps. A capsule declares slot requirements; nothing inside a graph owns a slot. |
| **Libraries** (`operon/libraries/`) | Independently installed operator packages shipped as deterministic wheels (`operator-sdk/1` manifest). The seed library in `library/seed/` carries 1079 operators. |
| **Studio** (`frontend/`) | A standalone browser bundle; the desktop shell is not part of 0.0.0. |

Chinese: [README.zh.md](README.zh.md) · [快速开始](QUICKSTART.zh.md)

One command catalog (`operon/builtin.json`) drives CLI, MCP, HTTP and the UI:
same envelope, same permission checks, no surface-specific shortcuts.

## Quick start

```bat
:: from a source checkout
python -m operon.root_cli --root <ROOT> account bootstrap --user admin --token-file <ROOT>/data/root/bootstrap-token
python -m operon.root_cli --root <ROOT> login --user admin
python -m operon.root_cli --root <ROOT> account create bob --role agent
python -m operon.root_cli --root <ROOT> version --json
```

From an installed build use `<install>\bin\operon.cmd` (Windows) —
`scripts/install_server.py install --source operon-0.0.0-<build>.zip --install-root <install>`
puts every build under `<install>/releases/<build>` and writes
`<install>/current.json`. The full step-by-step tour is
[docs/user/TRIAL-GUIDE-0.0.0.md](docs/user/TRIAL-GUIDE-0.0.0.md).

## What this build does

- **Accounts and tickets.** One-shot bootstrap token, per-account sha256 recovery
  digest, roles `owner` / `admin` / `agent`; dangerous commands need a
  human-signed one-shot ticket bound to one command (10 minutes, no reuse).
- **Slots and libraries.** `slot-build`/`slot-installer` and
  `library-build`/`library-installer`, deterministic `.opslot` and wheel
  payloads, protocol-major pinning, `<data>/slots/<name>/<version>` and
  `<data>/libraries/<name>/<version>`.
- **Graphs and capsules.** `graph/1` and `capsule/1` (content-addressed
  `cap1_<sha256>`), preflight plus pinned steps, `asset-requirements/1` and
  `asset-plan/1` documents.
- **One envelope, every surface.** Mutating commands go through the mailbox and
  write a `receipt/1` receipt; receipts form a hash chain and `root audit
  --verify` checks it.
- **Remote roots.** `remote add/login/connect` with revocable session tokens;
  `mailbox.put` requires a matching remote session.
- **MCP.** Catalog-driven tools with scoped, revocable tokens; tickets are
  consumed once by the real gate.

## Documentation

- [docs/README.md](docs/README.md) — documentation index
- [docs/design/OPERON-0.0.0-GOALS.md](docs/design/OPERON-0.0.0-GOALS.md) — scope, D1–D27, AC1–AC22
- [docs/design/OPERON-MODEL-0.0.0.md](docs/design/OPERON-MODEL-0.0.0.md) — authoritative semantics
- [docs/audit/0.0.0/](docs/audit/0.0.0/) — audits, gaps, closure, phase plan
- [docs/RELEASE-NOTES-0.0.0.md](docs/RELEASE-NOTES-0.0.0.md) — what ships in build 8 and what is deferred

## Repository layout

```
operon/            root application (CLI, slots, libraries, assets, graphs, capsules, remote, MCP)
src/web/           HTTP API (v0) and legacy Studio server to be replaced
frontend/          Studio React UI
library/seed/      operator library source (packaged as a separate wheel)
scripts/           packaging, E2E, catalog generation
tests/             focused suites and the end-to-end script
docs/              design, audits, user guide, release notes
```

`scripts/e2e_0_0_0.py` runs the 55-check end-to-end pass; focused suites are
listed in the release notes. Python 3.10+ is required.
