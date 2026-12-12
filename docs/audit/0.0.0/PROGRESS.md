# Operon 0.0.0 — Phase C progress

Updated: 2026-12-12 (Asia/Shanghai). Source of tasks: `docs/audit/0.0.0/PHASE-C.md` (FROZEN).
Rule: a task is done only when its acceptance command passes and evidence is recorded here.

## Build 30 — Studio Slots page (2026-12-12)
- Artifacts: `.release/operon-0.0.0-30.zip` (451 files, sha256
  `78265998e149e94c1954c4a7ae002fef1129b692737ef20860009024b10181dc`),
  `.release/studio-0.0.0-30.zip` (3 files, 7767 bytes, sha256
  `27ab870228c35cfaad8a17c02fb83ffce7a393f55f89a795268a0a9bf99e264c`).
- Studio: nav "Slots" + `#/slots` (list/build/uninstall, ticket input for
  uninstall, refresh, detail). Build uses `slot-build.build` via `/api/execute`
  (`source` required, `out` optional); uninstall takes the one-shot ticket.
- API test: `tests/test_web_v0.py::test_slot_list_through_execute` installs a
  slot package under `<data>/slots` with the product API, then
  `/api/execute slot-installer.list` returns it (24 web tests passed).
- Focused gate: `python scripts/run_focused_tests.py --e2e` (3 batches, 21
  suites + E2E 55 checks).

## Build 29 — Studio Plans page (2026-12-12)
- Artifacts: `.release/operon-0.0.0-29.zip` (451 files, sha256
  `377df8eb2f9f125c8ad0950f3f49a46c8aa36c465f089da05d2053336e8d5b7d`),
  `.release/studio-0.0.0-29.zip` (3 files, 7055 bytes, sha256
  `50f61cc12f6301c556442210b54965bfdebeba5d9057a5b03513596b9857e870`).
- API: `GET /api/plans` (list), `GET /api/plans/{name}` (document + digest),
  `DELETE /api/plans/{name}` (204); unknown plan 404, invalid name 400,
  anonymous 401. Plans are files under `<data>/workspaces/<account>/plans/`
  written by `POST /api/plans`; nothing new is stored or invented.
- Studio: nav "Plans" + `#/plans` page (list/view/delete, refresh, detail);
  `tests/test_web_v0.py` covers upload→list→show→delete→empty (23 passed).
- Focused gate: `python scripts/run_focused_tests.py --e2e` (3 batches, 21
  suites + E2E 55 checks).

## Build 28 — Studio Capsules page and installed capsule flow (2026-12-12)
- Artifacts: `.release/operon-0.0.0-28.zip` (451 files, sha256
  `9a6296a0e86342be7bc934089d9e198ad640b8b581a5e3206a238664895df14f`),
  `.release/studio-0.0.0-28.zip` (3 files, 6558 bytes, sha256
  `9193648b6ed704f0889d484b3ba3b5a1f3642cfe62576dad09bc86efa4fda944`).
- Studio: Capsules page (`/v0/studio/#/capsules`) lists capsules and verifies
  one; `/api/plans` returns 201; the HTTP bridge unwraps the mailbox result
  document so `/api/execute` returns the command payload for every command.
- Command surface: `capsule.export` / `capsule.verify` take `--id` and their
  module manifest marks it required (catalog drift test green).
- Installed `/tmp/op-i28`: `graph save --file` → `capsule build --graph demo` →
  `capsule verify --id` all green; `version` reports build 28, 18 protocols,
  `data/1`.
- Fixed: bootstrap passwords use a shell-safe alphabet, so a generated
  password survives `cmd.exe` / PowerShell when passed on the command line
  (use `--password-stdin` for anything else).
- Gate: `python scripts/run_focused_tests.py --e2e` → 93 + 80 + 80 passed
  (2 skipped), E2E rc 0.
- Remaining: C1.6 legacy studio rewrite, C1.8 live UI, C1.12 Chinese
  quickstart/desktop installer; CLI parameter P2 drift and module-family CLI
  output shape are documented in `PHASE-D-GAPS.md`.

## Build 26 — release closing (2026-12-12)
- Build 26 root zip sha256 `16a59ac9…249d` (451 files), studio `0c0c4bde…580a`, seed wheel `e4511a1e…3738`.
- Fixes: `operator list` / `library list` now read `<data>`; library uninstall is refused with `library_in_use` while a capsule references it.
- Installed walkthrough (29 steps, `/tmp/op-i26`) green, including the expected `library_in_use` refusal.
- Remaining: desktop shell/install.ps1 and Chinese quickstart are Phase D follow-ups; CLI parameter P2 drift documented in CLI-RECHECK.
## Build 24 — installed walkthrough green (2026-12-12)

- Artifacts: `.release/operon-0.0.0-24.zip` (451 files, sha256
  `9792ed0d7bad3a38026748b500ca0a9fc324095c499c1ea686de46e41967b0ac`),
  `.release/studio-0.0.0-24.zip` (3 files, `0c0c4bde…580a`),
  `.release/operon_library-operon-seed-0.0.0-py3-none-any.whl` (`e4511a1e…3738`).
- Installed walkthrough (`/tmp/op-i23`, 29 steps): bootstrap → login →
  profile/account list → account create → elevated ticket → slot
  build/install/list/uninstall → library build/install/list → operator list →
  graph save/show → capsule build → mailbox put/ls → receipt ls → root backup
  → root audit --verify → mcp-token issue → host status. All pass.
- Fixes landed: slots/libraries/modules under `<data>` (model §4.1, paths +
  tests); capsule default resolver reads installed library; `mailbox put
  --module/--version` optional (derived from `plan_type`); `account create NAME`
  positional, `login --user`; tickets only on
  `root.backup/restore/uninstall` and `slot/library-installer
  install|uninstall`.
- Gate: `python scripts/run_focused_tests.py --e2e` (21 focused suites in three
  batches + 55-check E2E).

## Done

### C1.1 Protocols and errors
- `operon/protocols.py`: single registry of the 18 namespaced protocol ids (AC1).
- `operon/error_codes.py`: consolidated code table (66 codes at time of writing).
- Evidence: `tests/test_protocols.py` — 7 passed (2026-12-12 15:05).

### C1.3 Grant mechanism removal (D20)
- `operon/root_grants.py` deleted; `Grants`/`GrantsError` gone from the repository.
- `operon/root_cli.py` 2118 -> 1915 lines: `grant add/list/revoke` commands, parsers,
  `_remote_grant_*` handlers and grant error mapping removed; `grant_required` mapped to
  `bad_request` + `EXIT_USAGE`. `_remote_mailbox_put` now requires only an active local
  account; origin still records root/account/remote/channel/capsule_id.
- `operon/root_loop.py` 371 lines: `_check_origin_grant` and its call removed.
- `operon/authorization.py`: `remote.grant` capability and CLI mappings removed.
- `operon/mcp_server.py` / `operon/entry.py`: wording only, no `grant` nouns remain.
- Tests: `tests/test_root_remote.py` rewritten (629 -> 446 lines, 10 passed);
  `tests/test_authorization.py` updated; focused group (root_loop, mailbox, module_mcp,
  root_cli, root_cli_update, cli_http_parity) was 72 passed / 1 skipped / 4 failed at the
  time of the run; the two mailbox failures were real bugs, fixed below, and the two
  module_mcp failures are a count that changes when the command catalog lands (C1.2).
- Grep: no `grant` nouns left in `operon/`; remaining hits are engine lease states and
  English prose. `frontend/src/studio/access.tsx` still renders a grants page — removed in C1.8.

### Mailbox defects found by C1.3 tests (fixed)
- `operon/mailbox.py` `_atomic_write` opened files with `os.open` without `O_BINARY`,
  so Windows translated `\n` to `\r\n` in console files (truncation marker was 65 bytes
  instead of 64). Fixed with `getattr(os, "O_BINARY", 0)`.
- Concurrent `claim()` raised `envelope_corrupt ... [Errno 13] Permission denied` when
  reading `running/*.json` (Windows sharing violation). Fixed by serializing `claim`
  under the mailbox `RLock`; cross-process atomicity still relies on `os.replace`.
- Evidence: `tests/test_mailbox.py` — 30 passed, 1 skipped.


### C1.4 credentials (2026-12-12)
- `operon/accounts.py` rewritten: no plaintext fallback constant or fallback files, no
  `recovery_login`; random admin password, `recovery_sha256` digest only,
  `bootstrap(username, token_file, recovery_secret)` consumes `<data>/root/bootstrap-token`
  (32 random bytes, 0600, 24 h), `mint_bootstrap_token()`, `set_recovery()`, `recover()` with
  lockout accounting; the session payload keeps the `recovery` flag that `_check_token` verifies.
- CLI (`operon/root_cli.py`): `account bootstrap --token-file`, `account bootstrap-token`,
  `account recover --set|--secret-file`; login is password-only (fallback login removed).
- `src/web/ui_auth.py`: `ensure_desktop_account` refuses an empty store with
  `bootstrap_required`; no auto-admin session.
- Redaction (`operon/mailbox.py`): `bst1_`/`ses1_`/`rec1_`/`mcp1_` tokens redacted in
  consoles and receipts.
- Legacy plaintext password scrubbed from 10 docs (15 occurrences, now
  `[legacy fallback password]`); repo-wide grep zero excluding `__pycache__`.
- Tests: `test_accounts.py` 15, `test_ui_auth.py` 16, `test_root_loop.py` 6,
  `test_mailbox.py` 30 (+1 skipped), `test_module_mcp.py` 10 (26 manifest commands).
- Test fixtures (`test_root_cli.py`, `test_authorization.py`, `test_root_remote.py`,
  `test_module_cli.py`) now mint a one-shot token before `account bootstrap`; 41 tests green.
- Deferred: the installer mints the first token (C1.10/AC16); the legacy `/api/bootstrap`
  studio token and the desktop auto-session belong to C1.8.

### C1.2 Unified command catalog (D14) - done 2026-12-12
- `operon/builtin.json` 74 commands (48 root + 26 module); `operon/command_catalog.py`
  loads builtin + 9 module manifests and enforces owner/prefix coverage.
- `scripts/gen_command_catalog.py` now fails when a manifest command is missing from the
  catalog or the catalog lists an unbacked module command; `docs/design/COMMAND-CATALOG.md`
  regenerated (239 lines) and `--check` clean.
- Module manifests were rebuilt from the catalog (`operon/module_manifests/<m>/1/module.json`,
  9 modules, 26 commands): short command names, catalog `file_flag`/`file_required`, and
  mailbox plan types (asset-add/remove/resolve, capsule-build/export/import, env-resolve,
  graph-list, library-query, run-cancel, slot-query). `slot-pack` removed as an external
  module (folded into `slot-build`); `slot-run` stays process-only.
- `operon/module_cli.py`: manifest kinds are now plan-type tokens (`^[a-z][a-z0-9-]{0,63}$`),
  `file_flag` may be null for `--file`-free plans, and `--requirements`/`--lock` are accepted
  file flags. `operon/module_mcp.py` builds tool schemas from the nullable file parameter.
- `operon/root_modules.py`/`root_cli.py`: plan-type dispatch covers the new types and routes
  `slot-pack` to the internal `slot-build` handler.
- Evidence: `pytest tests/test_module_cli.py tests/test_catalog_drift.py tests/test_module_mcp.py -q`
  -> 32 passed; broader focused suite 101 passed / 14 failed, all 14 were bootstrap-token test
  fixtures fixed above (41 passed after the fix).
### 2026-12-12 · first green end-to-end journey

`scripts/e2e_0_0_0.py` now runs the full 0.0.0 journey on two temporary roots and
reports **55 checks passed**: bootstrap token → owner login → accounts
(create/enable/disable/reset) → slot build/install/list/uninstall → library
build/install/list/operator list → mailbox put/list → receipts → audit →
backup/restore → restored-root login → loopback remote (login/connect/mailbox
put) → MCP token issue/list/revoke → host status/one round → uninstall
`--keep-data`.

Two product fixes came out of it: `root restore` now clears signed-session state
that the backup cannot re-establish (`sessions_cleared`), and `root_cli` drops
an unverifiable stored session instead of refusing to log in; plan-scoped
tickets (`mailbox.put`) are accepted by the gate and consumed by the command.

## In progress

### C1.5 Root CLI conformance - done 2026-12-12 17:35
- Every catalog command is reachable (48/48); built-in families `account/auth/root/host/
  elevated/remote/receipt/mailbox/module/mcp-token/operator` and the execution families
  (`asset/graph/capsule/run/env/slot-build/slot-installer/library-build/library-installer`)
  run through catalog-driven dispatch.
- Roles are `owner|admin|agent` (legacy `user` maps to `agent`); anonymous gate allows only
  catalog `anonymous` rows; `mcp-token.*` is no longer anonymous-reachable (P0-01).
- Tickets: every catalog row with `ticket: "command"` consumes a human ticket
  (`--ticket` or `OPERON_TICKET`) through `accounts.consume_elevated`; `mailbox.put` consumes
  the plan ticket; wrong/duplicate use maps to `ticket_*` codes.
- Receipts: mutating catalog commands write `receipt/1`; denials now write a `denied` receipt
  before the error (P0-03). `root status` redacts anonymous callers (P1-3).
- `remote login NAME --password-stdin` issues revocable `rses1_` sessions; `mailbox.put` over a
  remote channel requires it.
- Evidence at time of writing: `tests/test_root_cli.py` + `test_authorization.py` +
  `test_receipts.py` + `test_module_cli.py` + `test_host.py` + `test_module_mcp.py`
  -> 71 passed, 2 failed (both mcp-token legacy assertions, fixed after that run);
  `tests/test_mcp_v0.py` etc. 30 passed; `tests/test_slots_v0.py` 10; `tests/test_libraries_v0.py` 29;
  `tests/test_host_service.py` 11.
- Remaining P2: parameter-name/flag mismatches recorded in `CLI-RECHECK.md`.

### Landed from the wave
- `slots-1` -> `operon/slots/{manifest,package,installer}.py` + `slot-build`/`slot-installer` CLI
  (C1.10, deterministic `.opslot`, protocol-major resolve, journal `slot_in_use`).
- `libraries-1` -> `operon/libraries/{manifest,package,installer}.py` + `library-build`/
  `library-installer` CLI (C1.11 library half; 29 tests).
- `mcp-1` -> `operon/mcp_server.py` rewritten catalog-driven (41 tools, token/scope/ticket),
  `operon/module_mcp.py` thin adapter (C1.7).
- `http-1` -> `src/web/v0/{app,commands,auth,status,receipts,errors}.py`, `scripts/host_http.py`,
  `tests/test_web_v0.py` (C1.6 partial).
- `ui-1` -> `frontend/src/v0/*` pages + forms, `npm`-free build verified (C1.8 partial).
- `pkg-1` -> `operon/release_update.py`, `scripts/host_entry.py`, `install.ps1`,
  `scripts/package_release.py`, `scripts/install_server.py` (C1.12 installer half).
- `host-1` -> `operon/host_service.py` + `host.service` wiring (AC22).
- `receipts-1` -> `operon/receipts.py` receipt/1 chain.

## Pending (order)
1. C1.8: switch the live Studio shell to the v0 API (or remove it), catalog-driven pages,
   delete the legacy grants page; `/api/bootstrap` legacy token removal.
2. C1.9: `operon/paths.py`, absolute-path sweep, `OPERON_DATA`/XDG.
3. C1.12: E2E E1-E8 headless script, `docs/user/TRIAL-GUIDE-0.0.0.md` walkthrough, release notes.
4. L-01: seed library -> `operator-sdk/1` library manifest; asset executor-side assembly.
5. Re-run CLI/UI/MCP/journeys audits; full `pytest tests/`; release gate.

## Release candidate (build 3)

- Studio packaged as a product: `scripts/package_studio.py` writes deterministic
  `dist/studio-0.0.0-3.zip` (6 files, sha256 1ac37a27...ac7a) + `studio-release/1`
  metadata; `tests/test_studio_package.py` 16 green; installer wiring still open.
- Built `.release/operon-0.0.0-3.zip` (447 members, sha256 `b5a93b43...4360`,
  build 3); `package_release.py --check` clean; installed into a temp prefix and
  verified (`build = 3`, `version --json` and `root status` report build 3).
- Repair found by the two-root journey: `root restore` accepts a data directory
  that only holds the auto-created `root/root.json` schema marker.
- `scripts/e2e_0_0_0.py` re-run on the checkout: **55 checks passed**.
- Regression batches: G1 44 passed, G2 29 passed 1 skipped, G3 48 + 16 passed,
  G4 123 passed 1 skipped (two stale graph-path assertions repaired), G5
  libraries + seed green.
- Build 3 includes graph/capsule `graph/1` + `capsule/1` commands and the seed
  `library/seed/library.json` (1079 operators).
- Seed library artifact: `operon_library-operon-seed-0.0.0-py3-none-any.whl`
  (13.6 MB, sha256 `e4511a1e…3738`) built from `library/seed`; installed into a
  scratch root with an admin ticket and `operator list` reports 1079 operators.
- G5: `test_libraries_v0.py` + `test_seed_library.py` **33 passed in 252.51s**.
- `docs/RELEASE-NOTES-0.0.0.md` records what ships and what is deferred (C1.6
  legacy studio, C1.8 full UI, L-02 executor asset assembly, Chinese quickstart).
- Trial guide documents installing a build (`docs/user/TRIAL-GUIDE-0.0.0.md`).

## Environment notes
- Windows host: `python3` resolves to the WindowsApps stub (exit 9009); use
  `python` (Python 3.12.10). `node`/`vite`/`vitest` are available; `npm` fails under
  the UNC working directory, so call executables directly.
- `ops_write_file`/`ops_edit_file`/`ops_read_files` are rejected in this session
  (`PUBLICATION_GRANT_UNAVAILABLE`); use `write`/`read`/`grep` and `python` scripts.

## Wave status (2026-12-12 17:35)
- All wave agents finished: slots-1, libraries-1, mcp-1, http-1, ui-1, pkg-1, host-1, receipts-1, cli-recheck.
- No background agents are running; the lead integrates and gates.
- Open: C1.6 legacy studio, C1.8 live UI, C1.9 paths, C1.12 E2E + trial guide, L-01 seed library.

## Release candidate (build 8)

- Artifacts: `.release/operon-0.0.0-8.zip` (447 files, sha256
  `caabb5cc83b47805ad66c2c103a22aae34dde7b3f7d5f9a00e1d20ff75451452`),
  `studio-0.0.0-8.zip` (`1ac37a27…ac7a`), seed library wheel
  (`e4511a1e…3738`) plus `SHA256SUMS`, `release.json`, `studio-8.json`,
  `library-8.json`.
- Installer fixes: `data/1` marker + `<data>/root_id` (replacing the legacy
  `root/root.json` marker), `host_entry` exports `OPERON_ROOT`/`OPERON_DATA`/
  `OPERON_SECRETS` from `installation.json`, Windows launcher `bin/operon.cmd`.
- CLI fixes: `--version` routes to the root shell anywhere in argv;
  `slot-build build --out <dir>` writes `<name>-<version>.opslot` into the
  directory; `mailbox ls` works without `--module`/`--version`.
- Installed-build walkthrough: 28 steps all pass against `/tmp/op-i8`
  (bootstrap, login, profile, accounts, tickets, slot build/install/list/
  uninstall, graph save/list, capsule build, mailbox, receipts, audit verify,
  host status, backup verify, mcp-token issue/list).
- Library wheel verified: install -> `operator list` 1079 operators -> uninstall.
- Still open: C1.6 legacy Studio routes, C1.8 live UI rewrite, Chinese
  quickstart, desktop installer (`install.ps1`) clean-Windows verification,
  CLI P2 argument drift (cosmetic), zero-step capsule accepted.

## Round 3 (build 8 delivery follow-up, 2026-12-12)

- Rewrote `README.md` / `README.zh.md` for 0.0.0 and added the validated Chinese
  quick start `QUICKSTART.zh.md`; English `QUICKSTART.md` is now a pointer to
  the trial guide.
- Documentation index `docs/README.md` now lists only 0.0.0 material.
- Added `scripts/run_focused_tests.py`: the authoritative 25-file focused
  regression in three batches (a single pytest process over all suites hangs)
  plus optional `--e2e`.
- Wrote `docs/audit/0.0.0/PHASE-D-GAPS.md` (delivered vs deferred, risks,
  release gate) and linked it from the documentation index and release notes.
  The report records that `test_parity_control_plane.py`,
  `test_mcp_adapter_gaps.py`, `test_mcp_agent_contracts.py` and
  `test_result_viewers.py` are 6.0-era tests of the removed MCP surface and
  are excluded from the gate; `test_module_cli.py`'s subprocess test now
  asserts the slot-installer family routes through the catalog gate.
- Remaining: C1.6 legacy cleanup; C1.8 desktop shell; CLI parameter drift (P2).

## Round 4 (2026-12-12)

- Removed the 4.x module fallback from `operon/entry.py`: the launcher now only
  delegates to `operon.root_cli`, unknown first words fail with
  `unknown_command` (exit 4), and `operon mcp serve` is reachable again
  (`mcp_token_required` without a token).
- Focused regression after the change: 24 files, three batches, all green;
  `tests/test_root_cli.py::test_help_and_usage_errors` now asserts exit 4.
- Remaining: C1.6 residual (`root_loop.py`, `module_cli` dispatch, old
  `operon/cli.py`), C1.8 desktop shell, CLI parameter drift (P2).

## Round 5 (2026-12-12)

- Repackaged build 9 (operon zip `6449f902…`, studio `1ac37a27…`, library wheel
  `e4511a1e…`), installed it from the zip into a fresh root and exercised the
  slot chain end to end on the installed launcher: `slot-build build` →
  elevated ticket → `slot-installer install` → `list` → `uninstall`, plus
  bootstrap/login, account create, MCP token issue, graph save/list, capsule
  build (`--graph`), mailbox put/ls, receipts, audit verify and host status.
- Confirmed guide fidelity: the slot manifest shape documented in the trial
  guide is the one the validator accepts (object `sdk`/`entry`, limits keys
  `max_seconds` / `max_memory_mb` / `max_output_mb`).
- Wrote `docs/user/RELEASE-NOTES-0.0.0.md` (build 9 artifacts + verification +
  known gaps). Remaining: C1.6 residual, C1.8 desktop shell, CLI P2 drift.

## Round 6 (2026-12-12)

- Studio v0 shell: `src/web/v0/studio/{index.html,style.css,app.js}` mounted at
  `/` by the v0 API; login/bootstrap, status, catalog with typed argument
  forms, execution through the same CLI bridge as MCP, receipt list/detail.
  `scripts/package_studio.py` now packages that shell (3 files).
- Fixed the `version.version` HTTP path: `family_and_verb` special-cases the
  verb-less root command and the bridge no longer passes a bogus `version`
  subcommand; `/api/execute` returns the version envelope.
- Tests: `tests/test_web_v0.py` 17 passed (shell served, version execute).
- Repackaged build 10: operon zip `60eeb5ea…`, studio `fc9523d6…`, library
  wheel unchanged `e4511a1e…`; release notes updated.
- Remaining: C1.6 legacy residual (`root_loop.py`, `module_cli` dispatch, old
  `operon/cli.py`), desktop wrapper around Studio v0, CLI P2 drift.

### Round 6 addendum (build 13)

- Packaging gap found during installed smoke: `scripts/package_release.py` only
  shipped `host_entry.py`/`install_server.py`/`package_release.py`, so the
  guide's `python scripts/host_http.py` did not exist on an installed root.
  `host_http.py` is now part of the payload (451 files, operon zip
  `109b2ee9…`).
- `/api/status` now serves the catalog-sanctioned anonymous projection
  (`authenticated: false`, `root_id` hidden) instead of 401, so the shell can
  render the login/bootstrap screen; `tests/test_web_v0.py` is 18 tests.
- Installed build 13 smoke: `/`, `/app.js` and `/api/status` serve correctly
  from `<install>/releases/13` under an ASCII path.


### Round 9 addendum (build 32)

- Studio gains three account-level pages driven entirely by the catalog and the
  existing `/api/execute` bridge: **Accounts** (`account.list` plus
  `account.create` with a one-shot ticket), **Tokens** (`mcp-token.issue`,
  `mcp-token.list`, `mcp-token.revoke`; the "show revoked" toggle passes the
  new `mcp-token.list --all`), and **Root** (`root.status` detail plus
  `root.audit` with `--limit`/`--verify`). Every page renders the real CLI
  result, including one-time secrets that are shown exactly once.
- Catalog adds `mcp-token.list --all`; `COMMAND-CATALOG.md` is 247 lines /
  76 commands and `tests/test_catalog_drift.py` is 7 passed. Web tests are
  26 passed (`tests/test_web_v0.py`).
- Repackaged build 32: operon zip sha256 `5acd40de…5e48` (451 files), studio
  zip sha256 `02d4c454…e0fe7f` (3 files, 9073 bytes); `SHA256SUMS` covers
  operon, studio and the library wheel (all verified with `sha256sum -c`).
- Remaining: declarative `ui/1` module pages, desktop wrapper installing the
  Studio product, library wheels for other seeds, CLI argument drift (P2).

### Round 10 addendum (build 32)

- Installed-shell gap found: the Studio shell is mounted at `/` (not
  `/v0/studio/`), and `src/web/v0/status.py` reported `product.build = 0`
  because it read the legacy `operon.build_info` instead of
  `operon.version.build_int()`. Both are fixed; the shell test now asserts the
  Accounts/Tokens/Root navigation and the `show revoked` toggle.
- Repackaged build 32: operon zip sha256 `5acd40de…5e48` (451 files), studio
  zip unchanged `02d4c454…e0fe7f` (3 files, 9073 bytes). `README`,
  `docs/user/QUICKSTART.md` and the guide now reference the shell at `/`.

### Build 32 verification

- `python scripts/run_focused_tests.py --e2e`: batch1 93 passed, batch2 84
  passed, batch3 80 passed / 2 skipped, E2E 55 checks `rc=0` — `PASS`.
- Installed `/tmp/op-i32`: `operon version --json` reports `build 32`,
  `data_schema data/1`, 18 protocol namespaces; `/api/status` reports
  `product.build = 32`; `/` serves the Studio shell with Accounts/Tokens/Root
  navigation and `/app.js` carries the token revocation filter.
- `.release/SHA256SUMS` lists the build-32 root zip, studio zip and the library
  wheel; `sha256sum -c` passes.

## Build 33 — 声明式模块页面进 Studio

- 新增 `module.pages` 命令（catalog 77 条，module/1 的 ui 由清单 `ui` 字段声明）；
  平台 `operon/module_pages.py` 校验 `ui/1`（面板/列/动作/命令引用/角色过滤/顺序），
  七个模块挂出页面（graph/capsule/slot/library/account/mailbox/receipt）。
- Studio 新增 Modules 页（导航第 3 项）：表格/键值/状态面板渲染，动作只暴露
  `ticket: none` 的命令并做 `{{row.field}}` 模板替换；shell 共 12 个路由。
- 测试：`tests/test_module_pages.py` 14 项（含坏文档需显式 `module.pages` 暴露、
  相对路径逃逸拒绝、排序、角色过滤）；web 套件 24 项。
- 发行物 build 33（根 456 files / 77 commands；studio 10758 bytes；库 wheel 同
  build 32 内容，sha256 `e4511a1e…`）。

## Build 34 — 安装器分发 Studio 产品（C1.12 可安装部分）

- `scripts/install_server.py`：`install|update --studio <studio-0.0.0-<N>.zip>` 校验
  `studio-install/1`（成员固定 index.html/app.js/style.css），解到 `<install>/studio/`，
  写 `studio.json`（sha256/entry/installed_at），`status` 报告 studio build，
  `uninstall` 清理；`install.ps1` 时代的说明从指南移除。
- 测试：`tests/test_installer.py` 新增 install/update/reject 三个用例，11 passed / 1 skipped
  （WSL 下 Windows ACL 警告跳过）。
- 发行 build 34：`operon-0.0.0-34.zip` 456 files sha256
  `e51d75f55d2e07b29d7abcd478fa757e3fce6aa87387a5c5bfaa7ffd2e886e5c`；
  `studio-0.0.0-34.zip` 10758 bytes sha256 `007db289…a769`；库 wheel 同 build 33。
  安装 `/tmp/op-i34`（带 --studio）后 `status` 显示 studio build 34。
- 门禁：`python scripts/run_focused_tests.py --e2e` → batch1 93 passed，batch2 85 passed，
  batch3 82 passed / 2 skipped，E2E 55 checks rc=0 — `PASS`。

## 发布状态

- 三产品可安装可用：根（install_server，含 `--studio`）、Studio（studio-install/1）、
  库 wheel（`operator list` 1079 算子）；槽经 `slot-build`/`slot-installer` 独立安装。
- 试用指南 `docs/user/TRIAL-GUIDE-0.0.0.md` 与安装版 walkthrough 29 步在 build 34 口径下保持通过。
- 仍有记录的延期项：C1.6 遗留清理、C1.8 桌面壳、C# `installer/`（6.0 时代）、
  CLI 参数级漂移（P2）与模块命令输出形状（P2），见 `docs/audit/0.0.0/PHASE-D-GAPS.md`。

### build 34 安装版冒烟（--studio 路径）

- 全新根 `/tmp/op-i34c`：`install_server.py install --studio` → `version --json` build 34、
  data/1、18 协议；`account bootstrap`（plain 输出 `One-time password:`/`Recovery secret:`）
  → `auth login --password-stdin` → `account create bob --ticket`（elevated issue）→
  `slot-build build --out <file>.opslot` → `slot-installer install --file ... --ticket` →
  `slot-installer list`（align 1.0.0）→ `graph save --file` → `capsule build --graph demo`
  → `root audit --verify` 全 rc 0。Studio 包解到 `<install>/studio/`（index.html/app.js/style.css）。
- 结论：`--studio` 安装路径与运行路径在 build 34 上通过；指南 §1 的安装命令与 §2–§8 的
  命令形状不再需要手工绕过。

### 验收判定（AC1–AC22，Round 13）

- 新增 `docs/audit/0.0.0/ACCEPTANCE.md`：22 条 AC 逐条给 Status/Evidence/Notes，
  build 34 口径 17 MET、4 PARTIAL（AC4 执行运行时、AC7 ssh/https 通道、
  AC9 UI action manifest v1、AC11 cancel/resume）、1 DEFERRED（AC6 资产解析器）。
- 新增 `tests/test_ac5_slot_protocols.py`：同名 slot 1.0.0/2.0.0 共存、按协议
  resolve、卸载 2.0.0 后报 `slot_protocol_unavailable`（alternatives 列出已装协议）。
- 验收证据复跑：`python scripts/run_focused_tests.py`（93+85+82=260 通过，2 平台跳过）、
  `python scripts/e2e_0_0_0.py`（55 检查 rc 0）、安装版 `/tmp/walk_full.py` 28 步 ALL OK。
- 上述 PARTIAL/DEFERRED 均映射到 `docs/audit/0.0.0/PHASE-D-GAPS.md`，与
  `docs/RELEASE-NOTES-0.0.0.md` 的边界声明一致。

### Round 14（AC6 资产解析，build 35）

- 新增 `operon/assets/resolver.py`：按模型 §5.3 实现 `asset resolve`——sha256 先查
  `<data>/assets/blobs/<sha256>` 再查 workspace；`path_hint` 只允许
  `<data>/workspaces/<actor>` 内（realpath 逃逸 → `asset_path_denied`）；required
  未匹配进 `plan.unresolved`，命令退出 3，计划仍可 `--save`；`asp1_<32hex>` 由
  requirements_sha256 + entries + unresolved 内容寻址，重复解析同输入同 id。
- `operon/root_modules.py` 新增 `("asset", "resolve")` handler（直接 requirements
  文档或 `--capsule` 读 capsule header 的 `requirements.assets`）；`module_cli`
  对 `asset_unresolved` 返回 3（模型 §5.3 的 target 类退出）。
- 新增 `tests/test_assets_resolve.py`（8 个）：workspace/store 命中、确定性 plan_id、
  未匹配 unresolved、`../` 逃逸 denied、`max_bytes` 超限、mount 冲突、`save_plan`
  规范化、root_modules handler 成功/asset_unresolved。
- 证据：`test_assets_resolve + module_cli + root_cli + catalog_drift` 54 passed；
  e2e 55 checks rc 0；build 35 安装根 `/tmp/op-i35` 冒烟：`version --json` build 35，
  `asset resolve --save`（asp1_4562…，plans=1）、`../escape.csv` → rc 3
  `asset_path_denied`。
- 验收表更新：AC6 DEFERRED → PARTIAL（resolve/bind 完成，运行时物化与
  `produced_by` 溯源仍待）；PARTIAL 现为 AC4/AC6/AC7/AC9/AC11，无 DEFERRED。

## Round 15 — AC9 step-up tickets in the Studio (build 36, 2026-12-13)

- `POST /api/elevated` (`src/web/v0/app.py`): re-verifies the password with
  `accounts.verify_password`, issues one `elevated` ticket (`operon/accounts.py::issue_elevated`,
  ≤10 minutes, single use) and returns `{schema: "ticket/1", ticket, purpose, expires_at}`
  without persisting it.
- Studio (`src/web/v0/studio/app.js`): module actions with `ticket != "none"` are no
  longer filtered out; they open `requestTicket()` (password dialog) and then submit
  `/api/execute` with the ticket. `tests/test_web_v0.py` grows to 28 tests: wrong
  password 401, missing ticket `ticket_required`, replay refused, agent role 403.
- Evidence: `pytest tests/test_web_v0.py` 28 passed; live HTTP smoke on `/tmp/op-i36`
  (login → no-ticket refusal → `/api/elevated` → `account.create` ok → `account.list`
  shows `eve`); build 36 root `operon-0.0.0-36.zip` sha256
  `2e1683a1…a022c` (457 files) and `studio-0.0.0-36.zip` `d0e2b731…5f6a` (10,872 bytes).
- Acceptance: AC9 evidence updated (still PARTIAL: the ticket binds the command but no
  argv hash, and non-module pages keep a manual ticket field).

### Round 17 — 目标运行时 v0（AC4）+ build 37

- `operon/run_service.py`（v0 运行引擎，约 23 KB）：预检胶囊步骤的槽协议/
  operator 能力/资产计划绑定 → 逐步调用 `slot-interpreter/1` stdio 适配器
  （请求 `{"schema":"slot-interpreter/1","run_id","step","operator","params",
  "assets","context":{"capsule_id","prior_outputs"},"limits"}`，响应 `status:"ok"`
  + `outputs` 或 `status:"failed"`），每步写 `journal/<run_id>.jsonl`（`at/step/
  event/state/detail`，fsync，链式 sha256），产物落 `runs/<run_id>/artifacts/`
  与 `console.log`；实现 `run status|journal|cancel|resume`（cancel=关 stdin+TERM+
  5s+KILL；resume 跳过已成功步骤、参数与步骤定义做 sha256 比对）。
- CLI 接线：`root_cli._run_v0_family` 拦截 `run.*`（catalog 79 条），
  `_run_family` 透传 `--json`；`asset resolve` 处理器接受 plan 文档（file_flag）
  或内联 requirements，缺失回落到 capsule；`asset.show` 可读保存的资产计划。
- 验证：`tests/test_run_service.py` 9 项（预检/执行/取消/恢复/日志链/产物与
  计划绑定/形状校验），`tests/test_slots_v0.py` 与 `test_catalog_drift.py` 回归
  通过；CLI 冒烟（临时根）与**已安装 build 37**（`/tmp/op-i37`，干净安装）
  走通：库 wheel → 槽包安装 → 图保存 → 胶囊构建 → 资产解析 `asp1_…` →
  `run run` succeeded（事件 start/start/finish/finish）→ status/journal。
- 槽能力语义修正：`capabilities` 必须列 operator id（库名允许连字符），
  `CAPABILITY_RE` 放宽；`slot_operator_unavailable` 预检生效。
- 发行：`.release/operon-0.0.0-37.zip` sha256 `adb7ac4f…183b`（458 files）、
  `studio-0.0.0-37.zip` `d0e2b731…5f6a`（10,872 bytes）、库 wheel 不变
  `e4511a1e…3738`。
- Acceptance：AC4 → MET（执行运行时、库/槽/资产预检、取消/恢复、日志链）。
- 用户追加门（写入 goal 与 PHASE-C）：UI E2E 必须全程录屏（Windows/Linux 安装包
  下载、SSH 服务器干净根安装）；UI/CLI/MCP 三接口分开 E2E；两侧从零干净部署。
