# Phase D — gap report (build 34)

Status of the Phase D deliverable "document what actually ships, and what does
not". Every item below was observed in this workspace; nothing here is planned
as done.

## Delivered

- Root product installable through `scripts/install_server.py install|update|
  rollback|uninstall|status|list`; each build under `<install>/releases/<build>`,
  pointer in `<install>/current.json`, per-install data root with a `data/1`
  marker and `<data>/root_id`.
- `<install>/bin/operon.cmd` (Windows) and `<install>/bin/operon` (POSIX, needs
  `python3`) launch the root; `version --json` reports product, build, the 18
  protocol ids and the data schema.
- One command catalog (`operon/builtin.json`, 75 commands) drives CLI, MCP and
  HTTP; 48/48 root commands reachable; `python scripts/gen_command_catalog.py
  --check` is green and `docs/design/COMMAND-CATALOG.md` is generated.
- Studio v0 (ui/1): web shell served by the v0 HTTP API at `/`, using the
  same catalog + CLI bridge as MCP (`/api/execute`), receipts list/detail, and
  the Modules/Plans/Slots/Accounts/Tokens/Root/Operators/Graphs/Capsules pages.
  The Studio bundle is an installable product: `install_server.py install|update
  --studio <zip>` writes `<install>/studio/` and `studio.json` (`studio-install/1`).
  There is no native desktop wrapper yet.
- Accounts: one-shot bootstrap token, sha256 recovery digest, roles
  owner/admin/agent, no default password; tickets: human-signed, one command,
  10 minutes, single use, consumed by the real gate and audited; denial receipts.
- Slots and libraries as independently installed products (deterministic
  `.opslot` and wheel, protocol-major pinning, install/update/uninstall/list/
  resolve), wired into the CLI as `slot-build` / `slot-installer` /
  `library-build` / `library-installer`.
- Graphs and capsules: `graph save/list/delete`, `capsule build/import/export/
  verify/list`; `graph/1`, `capsule/1`, content-addressed `cap1_<sha256>`;
  `asset-requirements/1` documents; `asset resolve --requirements --save`
  builds deterministic `asset-plan/1` (`asp1_`) with workspace/store binding,
  `asset_path_denied`/`asset_mount_conflict`, and exit 3 on unresolved required
  assets; run-time materialization and `produced_by` provenance remain deferred.
- Mailbox and receipts: mutating commands execute through the mailbox and write
  `receipt/1` receipts (hash chain, `root audit --verify`); `mailbox put/ls`,
  `receipt ls/show`, `root audit`.
- Remote roots: `remote add/login/connect` with revocable session tokens;
  `mailbox.put` requires the matching remote session.
- MCP: catalog-driven tools, scoped revocable tokens, `--token` / `--ticket`
  passthrough, ticket consumption bound to the real command; `operon mcp serve`
  is the local entry and fails closed without a token.
- Operations: `root backup/restore/uninstall`, `root gc`, shared mounts, TLS
  pairing, `host run/service`.
- Studio: standalone deterministic bundle (`studio-0.0.0-8.zip`) built from
  `frontend/`; library: seed wheel with 1079 operators.
- Evidence: `scripts/e2e_0_0_0.py` 55 checks green; installed-build walkthrough
  (`docs/user/TRIAL-GUIDE-0.0.0.md`, 28 steps) green on build 8; focused
  regression `python scripts/run_focused_tests.py` (24 files, three batches).

## Deferred (accepted gaps)

| Gap | What is missing | Why it is deferred | Next step |
| --- | --- | --- | --- |
| C1.6 legacy cleanup | `operon/root_loop.py`, `operon/module_cli.py` dispatch and the old `operon/cli.py` still exist (the entry fallback was removed in Round 4); `tests/test_parity_control_plane.py` still imports the removed `mcp_server.create_server` | Scope cut for the first trial; the legacy path is not reachable for the documented catalog commands | delete the legacy dispatch after the remote/module E2E is broadened; remove or rewrite the 6.0-era tests |
| C1.8 desktop shell | `desktop/` shell, bundled CPython, WebView2 bootstrapper, `install.ps1` for end users | Studio ships as a web bundle; the desktop shell is a separate product slice | build the Tauri shell and verify on a clean Windows machine |
| UI ↔ root wiring | Studio bundle is standalone; the HTTP API (v0, 11 routes) is not what Studio calls yet | The v0 API is a compatibility surface for the legacy client | point Studio at the catalog-driven `/v1` API once the UI is rewritten |
| CLI parameter drift | A number of commands accept different flag names/shapes than the catalog says (28 commands, P2) | Commands are all reachable and the catalog is the single source; renaming is mechanical | align parser/handlers with the catalog and regenerate `COMMAND-CATALOG.md` |
| CLI module output shape | CLI module-family commands (`graph save`, `capsule build`, ...) print the mailbox result document; built-in commands print the command payload. The HTTP bridge already unwraps it | scripts and humans parsing CLI JSON see two shapes | unwrap in the CLI print path and update the installed walkthrough |
| Remote E2E breadth | Loopback + two-root remote are covered; HTTPS/VPN/SSH channels are not exercised end to end | Needs external endpoints and certificates | add channel-specific E2E fixtures |
| Old test tree | `pytest tests` has 6 collection errors and thousands of 6.0-era tests | They test the removed workflow engine | keep the focused runner as the gate; delete the legacy tree in C1.6 |
| Zero-step capsule | A graph without nodes builds a 0-step capsule | Accepted model surface, used as a smoke test | document in the graph editor once the UI lands |
| `--json` on graph/capsule | Those families print a single JSON envelope; no `--json` flag yet | Envelope is already machine-readable | add `--json` and read `receipt.detail` |
| Installer smoke on Windows | `install_server.py install|update --studio` verified locally (tests + `/tmp/op-i34`), but not on a clean Windows VM; the C# `installer/` setup is 6.0-era and unused by 0.0.0 | Dev machine has no clean Windows VM | run `install_server.py` once on a fresh VM before a public release; retire or rewrite `installer/` |

## Risks to a trial

1. The old `operon/cli.py` engine is still importable and some 6.0-era tests
   exercise it; it is not reachable from the documented CLI entry any more.
2. CLI flag drift may surprise a user who copies a catalog example verbatim;
   the trial guide uses only flags verified in the installed build.
3. Remote channels other than loopback are untested end to end; treat the trial
   as local-root + loopback only.
4. The desktop shell is not part of 0.0.0; trials use the installed CLI and the
   Studio bundle installed via `--studio` (served by any static server).

## Release gate

A build is releasable when: `scripts/run_focused_tests.py --e2e` is green, the
installed-build walkthrough passes for that build, and `.release/SHA256SUMS`
verifies. Build 8 meets all three.
