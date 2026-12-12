# Operon 0.0.0 — release notes (build 41)

Operon 0.0.0 is the rewrite epoch that replaces the 4.x / 6.0.0 line. Every
product reports version `0.0.0` plus a monotonic build integer; protocols are
namespaced and start at 1 (`operator-sdk/1`, `slot-manifest/1`,
`slot-interpreter/1`, `capsule/1`, `asset-plan/1`, `envelope/1`, `receipt/1`,
`remote-handshake/1`, `mcp-token/1`, `ui/1`, `module/1`, ...).

## What ships in build 41

- **Root** `.release/operon-0.0.0-41.zip` — 458 files, sha256
  `e416592013bd7c9a88e3adf2f5ae38a959c0b17a661455629dde848d8873ce44`;
  One command catalog (79 commands) drives CLI, MCP and HTTP; catalog-defined
  permissions, anonymous gate and one-shot tickets; every mutating command
  writes a `receipt/1` receipt; audit chain with `--verify`.
  `operon version --json` reports build, 18 protocol ids and the `data/1`
  schema; an unknown data schema is refused.
- **MCP adapter fix (build 41)**: the MCP server runs each tool by calling the
  same root CLI; a verbless family (`version.version`) is now invoked as
  `version` instead of `version version`, so the advertised
  `version__version` tool succeeds (`operon/mcp_server.py`, regression test
  `tests/test_mcp_v0.py::test_version_tool_reaches_a_verbless_family`).
- **Studio** `.release/studio-0.0.0-41.zip` — 3 members (`index.html`,
  `app.js`, `style.css`), 10872 bytes, deterministic, sha256
  `d0e2b7311bd8f9b8a6f4694151841b6163c5e9e7e27d1495dd83f19a389d5f6a`,
  metadata `studio-release/1` at `.release/studio-41.json` (build 41; the shell
  grew the step-up password dialog for dangerous commands, the API unwraps
  module results and Plans/Slots/Modules/Capsules pages are live). The Studio bundle is
  a standalone product (`scripts/package_studio.py`), and build 34 additionally
  ships it through the installer:
  `scripts/install_server.py install --source <root zip> --studio <studio zip>`
  extracts it to `<install>/studio/`, writes `studio.json` (`studio-install/1`)
  and reports it from `status`; the C# desktop setup under `installer/` is
  6.0-era and is not used by the 0.0.0 trial. The v0 static shell (status,
  catalog, Modules, Plans, Execute forms, Operators, Slots, Graphs, Capsules,
  receipts and audit) is served at `/` by the v0 API
  (`scripts/host_http.py`).
- **Installer** `install_server.py install ... --studio <studio zip>` installs
  the Studio bundle (`studio-install/1`, `<install>/studio`, `studio.json`);
  `update --studio` upgrades it and `uninstall` removes it.
- **Library** `.release/operon_library-operon-seed-0.0.0-py3-none-any.whl` —
  deterministic wheel, sha256
  `e4511a1ea72a0914e831e1f92abdaba372937ddf594f105e52196f222ba73738`,
  metadata `library-release/1` at `.release/library-33.json`; installing it and
  running `operator list` reports 1079 operators (verified).
- Slots and libraries are independently installed products:
  `slot-installer` / `slot-build`, `library-installer` / `library-build`,
  deterministic `.opslot` / wheel payloads, protocol-major pinning,
  `<data>/slots/<name>/<version>`, `<data>/libraries/<name>/<version>`.
- Graphs and capsules: `graph save/list/delete`, `capsule
  build/import/export/verify/list` (`graph/1`, `capsule/1`, content-addressed
  `cap1_<sha256>` documents).
- Assets (build 35): `asset resolve --requirements FILE [--capsule ID] [--save]`
  builds a deterministic `asset-plan/1` (`asp1_<32hex>`), resolving sha256 first
  in `<data>/assets/blobs` and then in the actor workspace; `path_hint` stays
  under `<data>/workspaces/<account>`; escape is `asset_path_denied`; duplicate
  mounts are `asset_mount_conflict`; unresolved required entries return exit 3
  with the plan saved for the UI.
- Step-up tickets (build 36): `POST /api/elevated` re-verifies the caller's
  password and returns one single-use 10-minute ticket (`ticket/1`), never
  persisted; Studio module actions with `ticket != "none"` open the password
  dialog and submit `/api/execute` with the ticket, and the API still refuses a
  dangerous command when no ticket is supplied.
- Credentials: one-shot bootstrap token, per-account sha256 recovery digest,
  roles `owner` / `admin` / `agent`, no plaintext fallback password.
- Remote roots: `remote add/login/connect` with revocable session tokens and a
  matching remote session required by `mailbox.put`.
- Operations: `root backup/restore/uninstall`, `root gc`, shared mounts, TLS
  pairing, `host run/service`, `mcp-token issue/revoke`, `elevated` tickets.
- Portability: `operon/paths.py` with `OPERON_ROOT` / `OPERON_DATA` /
  `OPERON_SECRETS`; no absolute home paths in shippable code.
- Installer: `scripts/install_server.py install|update|rollback|uninstall|
  status|list`; each build under `<install>/releases/<build>`, pointer in
  `<install>/current.json`, one data root per install (`data/1` marker plus
  `<data>/root_id`), launchers `<install>/bin/operon.cmd` (Windows) and
  `<install>/bin/operon` (needs `python3`).

## Fixes after build 8 (builds 9–36)

- Entry: the legacy routing fallback is gone — an unresolved command is
  `unknown_command` with exit code 4, and `mcp serve` fails closed without a
  token.
- Paths: slots/libraries/modules now live under `<data>/` (model §4.1) instead
  of the root top level; `paths.py`, installer tests and `tests/test_paths.py`
  agree.
- Studio Modules page: `module.pages` (`ui-pages/1`) exposes every installed
  module `ui/1` page with permission filtering, role filtering and validated
  command references; the shell renders tables, key-value panels and
  ticket-free actions. Graphs, Capsules, Slots and Libraries ship their pages
  in the module manifests.
- Capsule: the default operator resolver reads the installed library
  (`<data>/libraries`), so `capsule build --graph ... --slot NAME=PROTOCOL`
  works on an installed build.
- Command surface: `account create NAME` is positional, `login --user`, the
  operator family takes `--library/--operator`, `graph.show` exists, and
  `mailbox put --module/--version` is optional (derived from `plan_type`).
- Tickets: `root.backup/restore/uninstall`, `slot-installer` and
  `library-installer install|uninstall` consume one; `graph.save`,
  `capsule.build` and `mcp-token.issue` do not.
- Studio: `/api/plans` stores uploads under the workspace, the v0 shell renders
  Status/Catalog/Plans/Execute/Operators/Graphs/Receipts, and the packaged
  Studio artifact is the built shell (`scripts/package_studio.py`).

## Changes in build 29

- **Plans page.** Studio adds `#/plans` (nav "Plans"): lists the account's
  uploaded plans from `GET /api/plans`, views one with `GET /api/plans/{name}`
  (name, sha256, bytes, document) and deletes it with `DELETE /api/plans/{name}`
  (204). Plans remain files under `<data>/workspaces/<account>/plans/`, written
  by the existing `POST /api/plans`; the page makes the plan files reusable
  across Graphs, slot and capsule commands.
- No protocol or catalog change: the Plans page is a UI surface over the
  existing plan files.

## Changes in build 30

- **Slots page.** Studio adds `#/slots` (nav "Slots"): lists installed slots from
  `slot-installer.list` (name, version, protocol, sdk, path), builds a slot with
  `slot-build.build` (`source` required, `out` optional) and uninstalls with
  `slot-installer.uninstall` (`name`, optional `version`, one-shot `ticket`).
  The page is an editor over the existing commands; the slot product
  (`operon/slots/`) installs and lists the same tree the CLI uses.
- No protocol or catalog change.

## Verification performed

- Build 34 installed smoke on a fresh root (`install_server.py install --studio`,
  `/tmp/op-i34c`): version, bootstrap, login, account create with a ticket,
  slot build/install/list, graph save, capsule build, audit verify — all rc 0;
  the Studio bundle unpacked to `<install>/studio/` (`studio.json`, three assets).
- Focused suites green (21 files, run in three batches with
  `python scripts/run_focused_tests.py`): `test_root_cli.py`,
  `test_authorization.py`, `test_module_cli.py`, `test_host.py`,
  `test_receipts.py`, `test_root_remote.py`, `test_paths.py`,
  `test_catalog_drift.py`, `test_slots_v0.py`, `test_libraries_v0.py`,
  `test_mcp_v0.py`,
  `test_web_v0.py`, `test_graphs_v0.py`, `test_capsules_v0.py`,
  `test_packaging.py`, `test_installer.py`,
  `test_installation_maintenance.py`, `test_host_service.py`,
  `test_ui_auth.py`, `test_studio_package.py`, `test_seed_library.py`.
  `tests/test_parity_control_plane.py`, `test_mcp_adapter_gaps.py`,
  `test_mcp_agent_contracts.py` and `test_result_viewers.py` are 6.0-era
  tests of the removed MCP surface; they are not part of the 0.0.0 suite.
- Build 28 counts: 93 + 80 + 80 passed, 2 skipped; E2E rc 0.
- `scripts/e2e_0_0_0.py`: 55 checks over bootstrap, accounts, slots,
  libraries, graphs, mailbox, receipts, audit, backup/restore, two-root remote,
  MCP tokens, host, uninstall.
- Installed-build walkthrough (`TRIAL-GUIDE-0.0.0.md`, 29 steps) run against
  `/tmp/op-i26` built from build 26: bootstrap, login, profile, account
  list/create, elevated tickets, slot build/install/list/uninstall, graph
  save/list, capsule build, mailbox put/ls, receipt ls/show, audit verify,
  host status, backup verify, mcp-token issue/list — all pass. It found and
  fixed: library/slot/module roots outside `<data>`, the capsule default
  operator resolver, `operator list` / `library list` reading the root
  instead of `<data>`, `mailbox put --module` being mandatory, and a
  library uninstall while a capsule still references it.
- Library uninstall is refused with `library_in_use` while a capsule or
  run journal references the library (as required); delete the capsule or
  pass a force uninstall when it is genuinely stale.
- Library wheel end to end: installed into a scratch root,
  `operator list` -> 1079 operators, uninstall clean.

## Known gaps and accepted limits

- CLI parameter names/flags still drift from the catalog for some commands
  (documented in `docs/audit/0.0.0/CLI-RECHECK.md`, P2); commands are all
  reachable and the catalog remains the single source.
- A graph with no operator nodes builds a zero-step capsule (accepted model
  surface; it is a smoke test, not work).
- The desktop shell (`desktop/`, `install.ps1`) is not part of this build:
  Studio is a web bundle and the PowerShell installer has not been verified on
  a clean Windows machine.
- Accepted gaps are listed in `docs/audit/0.0.0/PHASE-D-GAPS.md`.
- The Chinese quickstart is `QUICKSTART.zh.md` with `README.zh.md`.
- `graph`/`capsule` module families return one JSON envelope; add `--json` and
  read `receipt.detail`.

## Artifacts

| file | bytes | sha256 |
| --- | --- | --- |
| `operon-0.0.0-26.zip` | 451 files | `16a59ac98cd2d51cddc5390123226898321dedb0c49eaa98dcf596119640249d` |
| `studio-0.0.0-26.zip` | 3 files | `0c0c4bde19a5651a154843751513209bdce2b757613ab7773808be992260580a` |
| `operon_library-operon-seed-0.0.0-py3-none-any.whl` | — | `e4511a1ea72a0914e831e1f92abdaba372937ddf594f105e52196f222ba73738` |

Checksums are also in `.release/SHA256SUMS`. Try it with
`docs/user/TRIAL-GUIDE-0.0.0.md`.

## Trial E2E (builds 38–41)

- **Plan-type registry fix (build 38)**: `mailbox.PLAN_TYPES` now accepts the
  `run-cancel` / `run-status` / `run-journal` plan kinds advertised by the run
  module manifest; `/api/plans` moved to `201`, module-family results are
  unwrapped for the HTTP bridge, and `capsule.verify`/`capsule.export` take
  `--id` on both the module manifest and the catalog.
- **Trial downloads (build 41)**: Studio serves `GET /api/downloads`,
  `GET /downloads` and `GET /downloads/<name>` for the two platform trial
  packages, filtered to the newest build. `scripts/build_platform_packages.py`
  produces `operon-0.0.0-41-windows-x86_64.zip`
  (`f61df9762709e38408deadeca4628a8b725221f823742ff2146da1cb0208677e`) and
  `operon-0.0.0-41-linux-x86_64.tar.gz`
  (`ffbababc28f991199492bfdd83a991eb7fdfa046be3ae46eb3cedfba7591f787`), each with
  a platform `install.cmd` / `install.sh` wrapper.
- **Recording tooling**: `scripts/record_screen.py` (frames + GIF + manifest)
  and `scripts/ui_e2e_cdp.py` (stdlib Edge DevTools client) drive the recorded
  trial round; `scripts/run_ui_e2e.py` orchestrates download → clean Windows
  install → SSH Linux install → Studio UI walkthrough. Round 1 evidence:
  `docs/audit/0.0.0/e2e-evidence/ui-round1/` (indexed in
  [E2E-TRIALS.md](audit/0.0.0/E2E-TRIALS.md)).
