# Operon 1.0.0 — release notes (build 13)

A full rewrite of the previous 4.x/6.0.0 line. Every product reports version
`1.0.0` plus a monotonic build integer; protocols are namespaced and start at
`1` (`operator-sdk/1`, `slot-manifest/1`, `capsule/1`, `receipt/1`, …).

## Artifacts (build 13)

- `operon-1.0.0-13.zip` sha256 `109b2ee9b10957f043b458ed47b108cdc5f17b4b98f1f89f1effd4bfeb4df6c0`
  (451 files; `release.json` build 13). Install with
  `python scripts/install_server.py install --install-root <dir> --source <zip>`.
- `studio-1.0.0-10.zip` sha256 `fc9523d6c0846edb5df79623d5230d87c01a10347c67c48537f381e34936e2f3`
  — Studio v0 web shell (`index.html`, `style.css`, `app.js`), served by the
  v0 HTTP API (`python scripts/host_http.py --root <data-root> --port 8765`).
- `operon_library-operon-seed-1.0.0-py3-none-any.whl` sha256
  `e4511a1ea72a0914e831e1f92abdaba372937ddf594f105e52196f222ba73738`
  — the operator library seed (1079 operators) as a separately installable
  wheel; install it on a root with
  `library-installer install --file <wheel>`.
- `SHA256SUMS` and per-artifact manifests `operon-13.json` / `studio-10.json` /
  `library-10.json` (studio/library unchanged since build 10).

## Highlights

- One command catalog (`operon/builtin.json`, 75 commands) drives CLI, MCP,
  HTTP and the UI; `docs/design/COMMAND-CATALOG.md` is generated and
  drift-checked.
- Slots, libraries and the seed library are independently installed products;
  capsules declare requirements and never bundle them.
- One-shot human-signed tickets for dangerous commands; receipts (`receipt/1`)
  for every execution, including denials; chained audit log with `--verify`;
  backup/restore; install/update/rollback/uninstall per root.
- Modes (`loopback` / `public`) and TLS (`local` / `none`); remote roots
  exchange handshakes and mailbox plans; MCP tokens are signed, scoped and
  revocable.
- Studio v0 (ui/1): login/bootstrap, anonymous restricted status, catalog
  with typed argument forms,
  command execution through the same CLI bridge the MCP server uses, receipt
  list/detail. No password or token is persisted outside `sessionStorage`.
- `operon version --json` reports product, build, data schema and 18 protocol
  versions. Canary slice: version, bootstrap, slot install, run/receipt, mode
  refusal, backup/restore, audit verify, remote sync, capsule pin, MCP tokens.

## Verification

- Focused regression (`scripts/run_focused_tests.py`): 3 batches, 245 tests,
  all green (a single process over all suites hangs, so batches are
  authoritative); E2E `scripts/e2e_0_0_0.py` green (55 checks).
- Web v0: 18 HTTP/studio tests green, including the served shell,
  `version.version` execution through `/api/execute`, and the anonymous
  restricted `status` document (`root_id` hidden).
- Installed-build smoke on a freshly installed root: bootstrap/login, account
  create + ticket, MCP token issue, slot build → install → list → uninstall,
  graph save/list, capsule build, mailbox put/ls, receipts, audit verify,
  backup verify, host status.

## Known gaps

See `docs/audit/1.0.0/PHASE-D-GAPS.md`. Summary: C1.6 legacy residues
(`root_loop.py`, `module_cli` dispatch, old `operon/cli.py`), desktop shell
wrapper/installer beyond the v0 web shell, cosmetic CLI parameter drift (P2),
and zero-step capsules are accepted (a real capsule needs installed libraries).
Four 6.0-era MCP test modules are excluded from the focused gate.

## Try it

1. Install the root zip, open `<install>/bin/operon.cmd` (Windows) or
   `<install>/bin/operon` (POSIX), set `--root <data-root>`.
2. `account bootstrap --user admin --token-file <data>/root/bootstrap-token`,
   sign in with the printed one-time password.
3. Start Studio: `python scripts/host_http.py --root <data-root> --port 8765`
   and open `http://127.0.0.1:8765/`.
4. Follow `docs/user/TRIAL-GUIDE-1.0.0.md` (validated against the installed
   build); Chinese quick start: `QUICKSTART.zh.md`.
