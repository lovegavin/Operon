# Operon 0.0.0 — Release Plan

Status: draft (2026-12-12). Owner: root agent. This is the release gate for the
first 0.0.0 cut; a release is blocked while any P0 in `GAPS.md`/`CLOSURE.md`
remains open or any gate below fails.

## 1. Products

| Product | Artifact | Version | Notes |
| --- | --- | --- | --- |
| Root application | `dist/operon-0.0.0-<build>.zip` (+ `SHA256SUMS`, `release.json`) | 0.0.0 + build int | `operon/`, `scripts/host_entry.py`, `release.json` |
| Operator library (seed) | `dist/operon_library-<name>-<version>-py3-none-any.whl` | semver (starts 1.0.0) | installed by `library install`, never bundled in graphs/capsules |
| Slot (reference) | `dist/<slot>-<version>.opslot` | semver, `protocol == major` | reference interpreter used for trials and E2E |
| Studio | `dist/operon-studio-0.0.0-<build>.zip` (static web) + desktop shell | 0.0.0 + build int | serves `/api/v0` only |
| Protocol registry | part of root `release.json` | 18 namespace ids | `PROTOCOL-REGISTRY.md` |

## 2. Gates (all must pass)

1. **Docs**: GOALS AC1–AC22 met or explicitly deferred with user sign-off;
   MODEL 0.0.0 frozen; no stale `6.0.0`/`gavin118`/`operon.*` old-protocol
   strings in shipped code or user docs (`docs/audit` historical evidence is
   excluded but must be marked as such).
2. **Command catalog**: `python scripts/gen_command_catalog.py --check` green;
   CLI reachability 48/48 root commands + 26 module commands; every mutating
   command writes a `receipt/1`; read commands write audit only; every
   `ticket: command` refuses without a valid ticket.
3. **CLI matrix**: `docs/audit/0.0.0/CLI-RECHECK.md` shows 0 missing, 0
   non-conforming for 0.0.0 behavior (legacy aliases documented).
4. **Unit/integration tests**: focused suites green; `tests/test_web_v0.py`,
   `tests/test_slots_product.py`, `tests/test_libraries_product.py`,
   `tests/test_capsule_pins.py`, `tests/test_receipts.py`,
   `tests/test_mcp_v0.py`, `tests/test_packaging.py`, `tests/test_installer.py`
   green on Windows + Python 3.12.
5. **E2E (headless)**: install to temp dir → host start → bootstrap → login →
   slot install (reference slot) → library install (seed wheel) → graph save →
   capsule build → run → receipt show → backup → uninstall → reinstall →
   restore. Scripted, reproducible, no manual steps.
6. **Remote E2E**: two roots (A, B) via loopback: `remote add` → `remote login`
   → `mailbox.put` (allowed by B account role) → B executes → A `receipt wait`;
   session revoked → refused; capsule whose slot protocols are missing on B is
   refused before transfer.
7. **Studio E2E**: login/bootstrap pages; catalog-driven execute of a query and
   of one dangerous command with a ticket; receipt list/detail; no direct file
   API reachable; session token only in `sessionStorage`.
8. **MCP E2E**: stdio server with `--mcp-token` lists only catalog-exposed
   tools; `mailbox.put` without ticket fails `ticket_invalid`; with ticket
   succeeds.
9. **Upgrade/rollback**: build monotonicity, `update_downgrade`, rollback to
   previous release, uninstall keep/purge data.
10. **Trial guide**: `docs/user/TRIAL-GUIDE-0.0.0.md` walks a complete novice
    through install → bootstrap → first graph → capsule → run → receipts →
    backup → uninstall, with exact commands and expected output; covers Studio,
    CLI, MCP and remote.

## 3. Artifacts and publishing

- Build once from a clean tree; record `git` commit + `release.json` digests.
- Tag `root-v0.0.0-<build>`, `studio-v0.0.0-<build>`, `slot-v…`, `library-v…`.
- Publish locally under `dist/`; do not commit binaries.
- Provide `README` quickstart and the trial guide; all docs describe only what
  actually ships.

## 4. Known scope decisions for the first cut (from D1–D27)

- No slot-pack as a catalog command (internal step of `slot build`).
- `run.remote` is not a command: remote execution = `run` with `target:
  remote:<name>`.
- MCP exposure defaults follow §7.5; dangerous tools require tickets.
- Third-party modules are refused in 0.0.0 (`module_untrusted`).
- Recovery is per-account sha256 secret; no shipped default password.
- `host.service` install/start/uninstall is Windows task-scheduler based;
  daemon mode on POSIX uses systemd user unit.

## 5. Rollback / abort conditions

Abort the cut if any gate fails twice in a row, if a data-loss or credential
leak path is found, or if the E2E script needs manual steps. In that case fix,
re-run gates, and only then re-tag.
