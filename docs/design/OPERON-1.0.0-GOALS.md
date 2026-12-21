# Operon 1.0.0 — Goals, Locked Design, Audit and Release Plan

Status: execution contract (rev 2) · Owner: lead · Date: 2026-12-12
Authority: this file plus `docs/design/OPERON-MODEL-1.0.0.md` for semantics not
changed here. Where the model document and this file disagree, this file wins
for 1.0.0. Every claim in audit artifacts must cite `file:line`; "UNVERIFIED" is
allowed but never counts as a pass.

> **Remote-execution amendment, 2026-12-17.** The user's run-only remote
> policy and active goal rev18 supersede build91 and the earlier cross-root
> management design. For the remote boundary,
> `docs/design/REMOTE-EXECUTION-MODEL-1.0.0.md` is normative and overrides
> conflicting clauses below, notably D8, D9, D14 and the remote phase notes:
> each root is administered only by its own accounts; remote profiles and
> sign-ins are local connection state; and the only capability that crosses a
> root boundary is `remote.run`, asking a peer to execute a capsule supplied
> by the initiator. There is no cross-root inventory, asset-plan upload or
> deployment, mailbox, slot/library install, or target-account administration.

Rev 2 change: the trial guide is a first-class deliverable written for a
complete novice — every operation, every product, every channel, step by step,
with what to click, what to type, what appears, and what to do when it fails
(D15, AC14, §10).

## 0. Why an epoch reset

The 6.0.0 line carried semantic versions (root 6.0.0, SDK protocol 2.5/3/4,
capsule `sbx1_*`, slot ABI 1, "grant" as a second door key). The design has
changed enough that version arithmetic is meaningless. 1.0.0 is a new epoch:
product versions restart at 1.0.0, protocol families restart at 1, and every
schema is rewritten as if nothing had shipped. The 6.0.0 artifacts stay frozen
on disk for reference but nothing consumes them.

Goal in one sentence: rebuild Operon as a three-product system (root, slot,
library) at 1.0.0 with one protocol family per contract, one command channel,
one run engine for local and remote, and a fixed UI shell whose domain editors
are built in and whose module pages are declarative (`ui/1`); audit the design
end to end with multiple agents, implement it, test it end to end, build every
product, hand the user a trial build, and ship a guide a novice can follow.

## 1. Versions and protocols

### 1.1 Products

| Product | Version | Notes |
| --- | --- | --- |
| root | 1.0.0 | Windows packaging version `1.0.0.0`; manifest carries `build` int |
| slot | 1.0.0 | one slot package per (name, version); manifests declare `protocol` |
| library | 1.0.0 | wheel `operon_library`-style, deterministic bytes |

- `operon version --json` reports product 1.0.0, protocol set, build number.
- No code path compares numeric product versions for compatibility. Compatibility
  is decided only by protocol ids in manifests and capsules.
- Build number (monotonic int per build) is separate from version. Nothing
  derives one from the other.

### 1.2 Protocol registry (frozen for this epoch unless explicitly revised)

| Protocol id | Owner | Purpose |
| --- | --- | --- |
| `operator-sdk/1` | library | operator declaration + entry contract |
| `slot-interpreter/1` | slot | per-operator request/response over stdio |
| `slot-manifest/1` | slot | installed slot manifest (name, version, protocol, entry, sdk, capabilities, stateful) |
| `capsule/1` | root | capsule manifest (steps, slot pins, requirements, sdk, env lock) |
| `asset-requirements/1` | root | capsule requirement vocabulary, resolved by the asset library |
| `asset-plan/1` | root | resolved asset plan; capsules no longer embed one |
| `asset-store/1` | root | content-addressed asset library and index |
| `envelope/1` | root | frozen submission envelope around a command |
| `receipt/1` | root | execution receipt |
| `remote-handshake/1` | root | four-channel handshake, signature, root-id discovery |
| `mcp-token/1` | root | signed MCP token (scopes, expiry, account, root_id) |
| `ui/1` | root | declarative module page descriptor |
| `module/1` | root | module manifest and command schema |
| `graph/1` | root | saved graph document |
| `env-lock/1` | root | environment lock, referenced by hash |
| `builtin/1` | root | built-in command catalog |
| `release/1` | root | installer release manifest |
| `data/1` | root | on-disk data directory schema |

Slot version rule (amended by D24): a slot package carries its own semantic
version, independent of the 1.0.0 product epoch — `1.0.0`, `1.1.0`, `2.0.0`, …
The slot manifest declares `protocol` with `protocol == major(version)`, so
protocol 1 and protocol 2 slots coexist. A capsule step pins
`slot: {name, protocol}`; a slot whose `protocol` differs is not eligible.
The 0.x product epoch does not pin the slot protocol.

## 2. Locked decisions

| Id | Decision | Consequence |
| --- | --- | --- |
| D1 | Product versions are all 1.0.0; packaging uses `1.0.0.0` where four parts are required; build number separate. | Version strings in installers, manifests, wheels, UI footer and tests all change; no leftover 6.0.0. |
| D2 | Protocols restart at 1 and are named with their family id (see 1.2). Protocol constants live in one registry module; docs repeat them from it. | No `2.5`, `3`, `4.0` protocol strings remain in code or docs. |
| D3 | Slots are an independent product installed at `<data>/slots/<name>/<version>/` with `slot-manifest.json`; trees no longer own or install slots. Multi-version coexistence; unique (name, version). | Remove tree slot inventory code paths; new slot installer, uninstaller, list; slot-build produces the package. |
| D4 | A capsule carries: graph hash, ordered steps (each with operator ref and pinned `slot {name, protocol}`), the sorted union of required slot protocols, `sdk {required: operator-sdk/1}`, environment lock hash/reference, and declarative requirements (asset IDs/specs, resources). It does not embed an asset plan. | Capsule manifest rewrite (`capsule/1`, id `cap1_<sha>`); build refuses operators without a slot declaration. |
| D5 | Requirements are declarative; the asset library resolves and assembles them into bindings at run time. Asset sources are entries; a local entry is a reference (path + realpath + snapshot digest), never a copy. A local reference must resolve inside `<data>/workspaces/<account>/`; it is rejected when its canonical path lands in `<root>`, `<data>/root`, `<data>/root/releases`, `<data>/root/cache` or `<secrets>`. Cross-root, an origin-local reference is unavailable unless explicitly shared, and failure is explicit. Upload is the only way to carry bytes to another root. | Asset plan gains `local-ref`; capsule stays plan-free; preflight reports `asset_unavailable_on_target` (new effect code) instead of silently copying. |
| D6 | One run engine; a run plan carries `target: local \| remote:<profile>`. Preflight always runs on the executing root. Capsule transfer/remote receipt is an adapter, not a separate engine. `run-remote` as a separate module is removed. | `run` module gains `run/resume/cancel` with a target argument; MCP tool surface mirrors it; UI run page gains target selector. |
| D7 | A slot is an interpreter: the root sends one step (operator ref, params, asset bindings, prior outputs, limits) and receives outputs/artifacts/console via `slot-interpreter/1` over stdio. The root orders steps, retries per step, enforces cancel (process-tree kill) and writes receipts. | New slot `serve` entry; root keeps orchestration; slot packages are small; no library ever runs inside the root process. |
| D8 | Four transports (loopback, https, vpn, ssh) share one HTTP API, one request signature, one `/root-id` discovery, one nonce cache. SSH is `ssh -L` local port forwarding to the remote API, not a second JSON protocol. The browser talks only to its local root. VPN is a bind/label of the same https server. | Remote transport code collapses; UI never contacts a remote root directly; one handshake test covers all four. |
| D9 | Remote auth is B's own account system: a root that holds a B account password is that account, with that account's authority. There is no grant gate; grants, grant errors and the grant CLI/MCP surface are removed. Password is never stored in a remote profile; audit records the caller's root_id; revocation is a password change or account disable. | Delete `root_grants` usage in the request path; remote profiles hold url/channel/identity only; docs explain the authority model plainly. |
| D10 | MCP authorization is a human-signed token (`mcp-token/1`): the user signs it in UI or CLI with account, scopes, expiry (default 7 days) and root_id; it is revocable and listed; the MCP config carries only the token. The server verifies signature, expiry, revocation, account status and scope on every call. Dangerous operations additionally require a human-signed, single-use, <=10 min elevated ticket bound to the frozen plan hash and consumed at mailbox write. | New CLI `mcp-token issue/list/revoke`; MCP server verifies token before capability check; no password in MCP config; tests cover revoke/scope/elevated. |
| D11 | Recovery is a per-account recovery secret set by the admin (at creation or via `account recover --set`), stored only as a SHA-256 digest; matching input unlocks a forced password reset. Attempts count against the normal lockout and are audited; there is no built-in default and no plaintext constant anywhere. | `account recover` plus “Recover access” on the login page; the guide documents where to type the secret but never a default value; AC2 becomes “zero plaintext recovery constants, digest in one module”. |
| D12 | UI is a fixed shell: window, login, top bar, side nav, receipts/log drawer; shared components = table, form renderer, file picker, confirm dialog, timeline. Core domain editors are built into the root UI (graph, capsule, run/receipt, accounts, remote, library/slot, logs, overview). Module pages come from `ui/1/ui.json` declarative panels (table, form, timeline, log, key/value, code, image), with actions bound to `{module, command}` and form fields. No sandboxed iframe renderers in 1.0.0. Every action goes through the command channel; UI never writes files or holds passwords. Dangerous actions require a human-signed ticket. | `ui/1` becomes a fourth product-facing protocol; installer validates `ui.json` against installed module commands/fields and degrades to a generic form when invalid. UI action manifest regenerated at 1.0.0. The command-channel server (`src/web/`, `operon/bridge.py`) is in scope for C8: routes derive from module manifests, carry the authenticated account actor, and the direct-write routes (uploads, compose, build, plugin install, publish) are removed. |
| D13 | Module manifests are the single source of truth for command names, argument schemas and capability: CLI parsers, MCP tool schemas and UI forms are generated/validated from them. | One catalog drives three surfaces; drift is a test failure; `module describe --json` is the UI's schema source. |
| D14 | CLI surface is complete: auth (login/logout/profile), account (bootstrap/list/create/disable/enable/delete/reset/unlock/password), module (list/help/describe), mailbox (put/ls), receipt (ls/show/wait), root (status/mode/audit/update/backup/restore/uninstall), remote (add/list/show/remove/connect), slot (build/install/uninstall/list), library (build/install/uninstall/list), asset (status/list/resolve), graph (save/delete/list), capsule (build/import/verify), run (run/resume/cancel with --target), mcp-token (issue/list/revoke), host (status/run/service install|uninstall|start|stop), mcp (serve). No password on argv; prompt or stdin only; every command has `--json` and documented exit codes. | `root uninstall/backup/restore` implemented; `grant` removed; all commands appear in help and in the action catalog. |
| D15 | Technical docs are English. The 1.0.0 model document is self-contained (a reader with the repo needs nothing from 6.0.0). The trial guide is bilingual (EN + zh), covers every operation of every product and every channel, and is written for a complete novice: numbered steps, exact clicks/keystrokes, expected screen/response after each step, one recovery path per failure mode, no assumed knowledge, glossary. | docs/design/OPERON-MODEL-1.0.0.md replaces the 6.0.0 model for current work; docs/trial/1.0.0.md + .zh.md; HANDOVER-1.0.0.md; QUICKSTART 1.0.0. |
| D16 | Tests: unit for protocol/locking/validation, integration for CLI+mailbox+modules, E2E with real subprocesses and isolated roots, installer acceptance on available platforms, security cases (revoked token, disabled account, lockout, path escape, digest gate). | `pytest` suites per area, `scripts/e2e_0_0_0.*`, acceptance scripts under `tests/installer/`. |
| D17 | Release builds all three products plus the root installers for Windows, macOS and Linux from the same source tree; `release-manifest.json` records 1.0.0, protocols, artifact paths and sha256. macOS packaging is external if no macOS build host is available; that is stated in the manifest, not hidden. | Dist artifacts under `dist/1.0.0/`; checksums file; `operon version` matches manifest; trial build installs cleanly. |
| D18 | Design closure is audited by four independent agents (UI, CLI, MCP, journeys) before implementation; each writes `docs/audit/1.0.0/<name>.md` with the required sections below; P0 gaps block Phase C. | Audit files become part of the contract; later phases cite gap ids. |

## 3. Module catalog for 1.0.0 (provisional; audits may refine names)

| Module | Commands | Notes |
| --- | --- | --- |
| `graph` | save, delete, list | graph documents, revisioned |
| `capsule` | build, import, verify | build emits `capsule/1`; import from file/url ref |
| `asset` | status, list, resolve | resolve turns `asset-requirements/1` into bindings; assembly for libraries |
| `env` | status, resolve | environment probe; `env.resolve --lock FILE` |
| `slot-installer` | install, uninstall, list | installs to `<data>/slots/<name>/<version>/` |
| `slot-build` | build | produces slot package (packing is an internal step); validates manifest/protocol |
| `slot-run` | serve | slot interpreter entry (`slot-interpreter/1`) |
| `library-installer` | install, uninstall, list | library wheels into `<data>/libraries` |
| `library-build` | build | deterministic wheel builder |
| `run` | run, resume, cancel | target local or remote profile |

`run-remote` is folded into `run` (D6); `slot-pack` folds into `slot-build`;
tree-installed slots are removed (D3).

## 4. Phases and gates

### Phase A — Design closure audit (now)
Deliverables: `docs/audit/1.0.0/{ui,cli,mcp,journeys}.md` plus a consolidated
gap register `docs/audit/1.0.0/GAPS.md` (lead writes it from the four files).
Gate A: no open P0; every D1–D18 has at least one audit statement or a test.

### Phase B — Spec freeze
Rewrite the model document as `docs/design/OPERON-MODEL-1.0.0.md`; publish the
protocol registry table; publish schemas in `operon_sdk/schemas/` (capsule,
slot, slot-interpreter, ui, mcp-token, asset-requirements, handshake); publish
`docs/design/ACTION-CATALOG-1.0.0.md` generated from module manifests; publish
`docs/design/UI-ACTION-MANIFEST-1.0.0.json`.
Gate B: a fresh reader can implement from the spec alone; schema round-trips
pass; no 6.0.0 protocol string remains in the spec.

### Phase C — Implementation (in dependency order)
C1 version/protocol reset + registry + cleanup of 6.0.0 strings and stray
`tmp_*.py` patches. C2 slot model: directory layout, manifest, installer,
build, list, ABI checks, slot `serve`. C3 capsule/asset: manifest rewrite,
requirements vocabulary, asset resolve/assembly, local-ref rules, capsule id,
capsule import/verify. C4 run engine: single engine with target, preflight on
executing root, per-step interpreter calls, receipts, cancel, resume. C5
transports and remote: one server, four bindings, handshake, `/root-id`,
nonce cache, ssh port forward, remote profile without password, account-based
authority. C6 MCP: token issue/list/revoke, verification, capability mapping,
elevated ticket, tool schemas from module manifests, no password path. C7
accounts and recovery: digest-only fallback, remove fallback files, lockout
kept (5 failures/15 min), scoped session keys, audit. C8 UI: shell, core
editors (graph first), `ui/1` renderer, command-channel client, delete grant
UI, add slot/mcp-token/target pages, action manifest regenerated; rewire `src/web/` and `operon/bridge.py` so Studio routes are module commands with the account actor and direct-write routes are gone. C9 CLI: full
D14 surface, `--json` everywhere, help texts, exit codes. C10 docs, novice
trial guide (EN + zh). Each Cx lands with its acceptance test and a note in the
gap register.

### Phase D — Tests
Unit: protocol parse/validate, canonical hashing, slot selection, asset
resolution rules, token verify, path escape. Integration: CLI→mailbox→module→
files; two roots over loopback and ssh; slot install/build; library
build/install; MCP token issue/use/revoke; recovery login. E2E: twelve user
journeys (below) executed by script with isolated `$DATA`/`$ROOT`, asserting
artifacts, receipts and exit codes. Installer acceptance: install, first run,
upgrade, uninstall, data preservation on the available platform(s). Guide
walkthrough: a scripted operator follows `docs/trial/1.0.0.md` verbatim on a
clean machine/prefix and every command output is compared with what the guide
promises.

### Phase E — Release
Build root (win/mac/linux), slot package, library wheels; compute sha256;
write `dist/1.0.0/release-manifest.json`; smoke-install the Windows build in a
temp prefix; run `operon version`, bootstrap, one local run. Trial guide and
handover published.

### Phase F — Handover
`docs/HANDOVER/HANDOVER-1.0.0.md`: what changed, how to install, first five
minutes, known limits (macOS external build, signing), how to file gaps.

## 5. Audit program (Phase A, mandatory)

Four agents run independently, each writes one file. Common rules:

- Audit the 1.0.0 design as the requirement, using the current 6.0.0 tree as
  the implementation baseline; label each item `PRESENT`, `NON-CONFORMING`,
  `MISSING` or `UNVERIFIED`.
- Every claim about current behavior cites `path:line`. No invented facts.
- Severity: P0 = design cannot close / trial blocked / security hole;
  P1 = missing or awkward capability that breaks convenience; P2 = polish.
- Output ends with a gap table: `id | severity | item | evidence | fix`.
- Do not modify `operon/`, `frontend/src/` or `tests/`; write only the audit
  file (create `docs/audit/1.0.0/` if absent).

Required content per audit:

1. `ui.md` — component call chain inventory. Start from
   `UI-ACTION-MANIFEST.json` and `frontend/src/App.tsx`; list the shell
   components, then for every user operation (from the action catalog) give the
   chain `component → client call → root command → module handler → files/state`.
   Note missing screens (slots, mcp tokens, run target), components to delete
   (grant), and where the UI bypasses the command channel. Also list the
   `ui/1` panel vocabulary mapping to existing React components.
2. `cli.md` — CLI implementation inventory for the D14 surface: for each
   command, argv shape, implementing function (`file:line`), module/handler it
   reaches, state files touched, exit codes, `--json` support. Mark missing
   (`root uninstall`, `root backup/restore`, `mcp-token`, `slot`,
   `asset resolve`, `run --target`) and non-conforming (`grant`).
3. `mcp.md` — MCP tool logic chains: enumerate tools from
   `operon/mcp_server.py` and the module manifests; for each tool give schema
   source, auth check (token/capability/elevated), handler, and whether it is a
   query (read path) or an invocation (mailbox write). Then specify the 1.0.0
   chain for every catalog command: `tool → token verify → capability →
   [elevated] → module describe → mailbox.put → receipt`. Identify missing
   tools and the removed grant tools.
4. `journeys.md` — simulate at least 24 user journeys (personas: first-time
   admin, returning user, agent via MCP, remote peer root, auditor) across
   install/first-run, account bootstrap/login/recovery/lockout, graph authoring,
   capsule build/import, local run, remote run (loopback and ssh), asset
   requirements with a local reference, slot install/build, library
   install/build, cancel/resume, disabled account, revoked token, wrong
   password, upgrade, backup/restore, uninstall. For each: actor,
   preconditions, steps, expected artifacts, failure modes, convenience notes,
   status PASS/FAIL/UNKNOWN. Flag contradictions with D1–D18 and dead ends.

## 6. Acceptance criteria (testable)

- AC1 `operon version --json` and every manifest report 1.0.0 and the 1.x
  protocol set; a consistency test fails on any 6.0.0/2.5/4.0 remnant.
- AC2 Repo-wide grep: the recovery plaintext appears nowhere; the digest
  exists in exactly one module; a gate test enforces this.
- AC3 Fresh data dir: bootstrap, login, create a second account, disable and
  re-enable it, lockout after 5 failures, unlock after 15 min (clock injectable).
- AC4 CLI path: save graph → build capsule → run locally → receipt and console
  artifacts exist; exit codes correct; same run works through MCP with a signed
  token; UI chain documented and exercised by the E2E harness.
- AC5 Slots: install slot versions 1.0.0 and 2.0.0 of one slot name (protocols
  1 and 2); a capsule requiring the union runs; a capsule missing protocol 2
  fails preflight with `slot_protocol_unavailable`; per-step dispatch reaches
  the right slot protocol; removing 2.0.0 makes the capsule unrunnable and the
  preflight detail lists installed alternatives.
- AC6 Assets: capsule carries requirement ids only; asset resolve assembles
  from an asset library; a local reference outside the root is used in place
  (inode unchanged); a local reference inside root dirs is rejected; the same
  reference on a remote target fails explicitly unless shared/uploaded.
- AC7 Remote: loopback and ssh channels run the same plan; https/vpn share the
  code path and differ only by binding/config; password never persisted; wrong
  account rejected; audit records root_id.
- AC8 MCP token: issue with scopes and 7-day default; call succeeds; revoke →
  rejected; out-of-scope → forbidden; elevated operation without ticket →
  rejected; ticket replay → rejected.
- AC9 UI: every action in the 1.0.0 action manifest maps to a module command;
  no UI path writes files directly; forms are schema-driven; invalid `ui.json`
  degrades to a generic form with a visible warning.
- AC10 Dangerous operations (account create/reset/delete, root update/uninstall,
  slot/library install, mode change) require a human-signed ticket; an agent
  token alone cannot perform them.
- AC11 Receipts are complete (state transitions, artifacts, console), cancel
  kills the process tree, resume continues after a simulated root crash.
- AC12 E2E suite green; no skipped test without a written reason.
- AC13 Release manifest lists all artifacts with sha256 and the available
  platform builds; a clean install of the Windows build passes smoke tests.
- AC14 The novice trial guide is complete: every operation of every product and
  every channel is covered, each step states the exact action and the expected
  result, every failure path has a recovery instruction, and a scripted
  walkthrough on a clean prefix reproduces the guide's promised outputs.
- AC15 A reader who has never used Operon, following only the guide, reaches
  install → account → graph → capsule → local run → receipt → remote run →
  MCP agent use → slot/library install → backup → uninstall without external
  help; the walkthrough log is attached as evidence.
- AC16 First administrator: a fresh install writes a single-use bootstrap
  token file (0600, digest stored); `account bootstrap --token-file` consumes
  it once; a second use is rejected; the UI shows the paste box only while the
  account store is empty; the headless install uses the same path.
- AC17 Remote credentials: `remote add` exchanges the peer account password
  for a revocable session token stored only under `<secrets>`; the password
  appears in no file, log, plan or receipt; revoking the token makes the next
  request fail with `remote_unauthorized`; the token expires.
- AC18 Recovery: the only recovery path is the administrator-set per-account
  recovery secret stored as a sha256 digest; attempts are counted by the same
  lockout as login, audited, and documented in the guide; no plaintext
  recovery constant exists anywhere in the tree.
- AC19 Built-in tickets: a ticket for a built-in command binds command, argv
  hash, nonce and expiry; a replayed ticket, a ticket for different argv, or
  an expired ticket is rejected; issuing requires a human confirmation page or
  `elevated issue --password-stdin`.
- AC20 Backup and recovery round trip: `root backup --out DIR` produces a
  consistent snapshot that excludes secrets; `root restore --from DIR` restores
  into an empty data dir and preserves accounts, graphs, capsules, assets and
  receipts; `root uninstall` follows the data policy (`--keep-data` leaves the
  data dir intact, `--purge-data` removes it after a typed confirmation); the
  sequence backup → restore → uninstall → reinstall is exercised end to end.
- AC21 Slot and library builds are reproducible: the same source tree produces
  byte-identical packages whose sha256 matches the recorded digest; installed
  products appear in `slot list` / `library list`; a build-number upgrade
  comparison and an in-apply rollback restore the prior release and its
  pre-upgrade data backup.
- AC22 Headless service lifecycle: `host.service install|start|stop|uninstall`
  works without the desktop app; the CLI attaches to the running host on its
  first command; `account bootstrap --token-file` completes under the service;
  stopping the service leaves no orphan process and `host.status` reports it.

## 7. Environment and constraints

- Development host is Windows with the repo on a WSL path; Linux-only packaging
  runs inside WSL, Windows packaging on the host.
- macOS packaging requires a macOS host; if unavailable, Phase E produces the
  sources and scripts and records "external" in the manifest.
- SSH tests need a local sshd or the loopback channel; if neither is available
  the ssh journey is `UNVERIFIED` and the release notes say so.
- No signing keys or notarization credentials are assumed; installers are
  unsigned development builds and the trial guide says so.

## 8. Deliverables list

- `docs/design/OPERON-1.0.0-GOALS.md` (this file).
- `docs/audit/1.0.0/{ui,cli,mcp,journeys}.md` and `GAPS.md`.
- `docs/design/OPERON-MODEL-1.0.0.md`, `ACTION-CATALOG-1.0.0.md`,
  `UI-ACTION-MANIFEST-1.0.0.json`, protocol schemas.
- Source changes across `operon/`, `operon_sdk/`, `src/web/`, `frontend/src/`, `desktop/`,
  `installer/`, `tests/`, `scripts/`.
- `dist/1.0.0/` with root installers, slot package, library wheels,
  `release-manifest.json`, `SHA256SUMS`.
- `docs/trial/1.0.0.md` and `docs/trial/1.0.0.zh.md` (novice, exhaustive,
  bilingual), `docs/HANDOVER/HANDOVER-1.0.0.md`.

## 9. Risks accepted by the user

- The recovery digest is permanent until the owner or an admin rotates it;
  anyone who learns the plaintext keeps that access until rotation. The digest
  is SHA-256; short or common phrases are crackable offline, so the guide tells
  admins to store a high-entropy secret offline and the build ships no default
  value.
- Remote authority equals the account password: a compromised peer root with a
  valid password has full account authority until the password changes.
- MCP tokens live in local config files (0600, 7 days, revocable). Anyone who
  can read that file can act as the signing user until expiry or revocation.
- macOS artifacts may be built externally; the trial build on Windows is the
  primary acceptance target.

## 10. Trial guide outline (novice, exhaustive; EN + zh)

The guide is organized so a reader can follow it linearly and also use it as a
reference. Every section uses the same shape: goal → prerequisites → numbered
steps with exact UI clicks and CLI commands → "what you should see" (copy of
the real output) → "if it fails" (symptom → cause → fix) → "what just happened"
(one paragraph of why, no jargon).

1. What Operon is (five minutes): three products, one root, local vs remote,
   what a slot, library, graph, capsule, asset, receipt is, with one diagram.
2. Before you start: OS support, disk, network, what a terminal is and how to
   open it on each platform, how to copy-paste paths, where the app installs
   on Windows/macOS/Linux, data dir locations, how to read a command exit code.
3. Install: per platform (Windows wizard step by step, macOS pkg, Linux
   installer), verify with `operon version --json` and expected output,
   uninstall, upgrade, repair; screenshots/ASCII sketches of each screen.
4. First run and sign-in: launch UI, create the admin account (password rules,
   what happens if it is weak), recovery path (without naming the mechanism),
   lockout behavior, change password, log out/in, multiple accounts, roles.
5. Graphs: create, add operators, wire ports, save, version, import/export,
   validation errors, where files live.
6. Capsules: what a capsule pins, build from a valid graph, required slot
   protocols view, environment lock, import a capsule from another root,
   verify integrity, expected failure messages.
7. Assets: asset library, requirements, add a local reference (allowed vs
   forbidden locations, why), upload for remote use, resolve a plan by hand,
   what the run preflight reports.
8. Libraries and slots: install a library wheel, install a slot package,
   install a second version, list, switch, build your own, the protocol rule,
   how `ui/1` pages appear and what a generic fallback page looks like.
9. Run locally: choose graph/capsule, preflight, start, watch console, cancel,
   resume after crash, read the receipt, open outputs, common errors
   (missing slot, missing asset, port conflict, permission).
10. Run remotely: what a remote root is, add a peer with each of the four
    channels (loopback, https, vpn, ssh) step by step, credentials, what is
    stored where, run a capsule on the peer, fetch the receipt, disconnect,
    remove the peer, failure modes per channel.
11. Agent via MCP: what MCP is in two sentences, sign a token in UI/CLI, put it
    in the MCP client config for each popular client, ask the agent to list
    modules and run a capsule, revoke the token, what happens after revocation,
    the elevated-ticket flow with exact prompts.
12. Backup, restore, uninstall: backup to a chosen folder, restore on a fresh
    install, uninstall with/without data, what survives.
13. Troubleshooting: port busy, certificate warning, ssh refused/timeout,
    "protocol mismatch" (what it means and the two fixes), "slot missing",
    "asset unavailable on target", "token expired/revoked", "account
    disabled", "data dir not writable", log locations, how to collect a
    support bundle.
14. Glossary and command cheat sheet: every CLI command with one example, every
    UI page with its purpose, protocol names in plain words.

## 2.1 Amendments after the Phase A audit (supersede conflicting cells above)

Phase A found six P0-level self-contradictions (see
`docs/audit/1.0.0/journeys.md` C01–C23 and `docs/audit/1.0.0/GAPS.md`). The
decisions below are final for 1.0.0; where a row above disagrees, this section
wins.

| Id | Decision |
| --- | --- |
| D19 | First admin: the installer writes a single-use bootstrap token to `<data>/root/bootstrap-token` (0600, 24 h TTL, deleted on first use) and prints only its path. `account bootstrap --token-file` consumes it; the UI shows a “paste your bootstrap token” form only while zero accounts exist. Silent and headless installs use the same token. No installer-generated password and no UI-only creation path. |
| D20 | Remote credential: `remote add` creates a profile (channel, host, port, identity; no password); `remote connect` verifies the peer identity (`/root-id`, fingerprint) and self-tests `root.status`; `remote login` prompts for B's account password (stdin only) and exchanges it for a signed, revocable session token bound to `{root_a_id, profile, b_account, scopes, issued_at, expires_at}`, stored at `<secrets>/remote/<profile>.token` (0600, excluded from backups); `remote login` re-issues after expiry or revocation; B revokes on password change or disable. The password is never stored. |
| D21 | Elevation: `elevated issue/list/revoke` (CLI) and a UI confirm page issue single-use tickets. Mailbox plans bind `{plan_id, plan_sha256, account, command, expiry<=10min, nonce}` and are consumed at inbox write. Root built-ins (account create/reset/delete, role change, root update/uninstall, mode change, slot/library install) bind `{command, argv_hash, account, expiry<=10min, nonce}` and are consumed by the executing process with an audit record. The bootstrap token is the only first-admin exception. |
| D22 | Asset local references: allowed only inside `<data>/workspaces/<account>/`; the canonical path must stay inside it and must not touch `<root>`, `<data>/root`, releases, cache or `<secrets>`. `asset add/remove/list/resolve` commands and an entry editor create and preview the reference; the same reference on another root fails `asset_unavailable_on_target` unless shared or uploaded. |
| D23 | Recovery: see D11. `account recover` and the login-page recovery form are rate-limited by the standard lockout and audited; nothing is hidden from the guide and no default secret exists. |
| D24 | Slot version axis: slot packages carry their own semver (1.0.0, 1.1.0, 2.0.0), `protocol == major(version)`, `(name, version)` unique; the product stays 1.0.0. §1.2 and AC5 are amended accordingly. |
| D25 | Transports: all four share the API (D8). https and vpn get a TLS bootstrap: root CA generated at install, leaf per root, `tls_ca_sha256` in `root status --json`, pinning via `--fingerprint`, `root tls rotate`; the handshake signs `(root_id, nonce, timestamp, body_sha256)` and returns the D20 session token; VPN is the https server bound to a configured interface plus a documented verification procedure (no extra cryptographic guarantee). |
| D26 | Capsule header freeze: steps carry `{operator, slot{name, protocol}}`; the header carries the sorted protocol union and no `slot_version`/reverse lookup. Preflight fails `slot_protocol_unavailable` and lists installed alternatives. |
| D27 | One command catalog drives CLI, MCP and UI: `builtin.json` (root built-ins, same schema as module manifests) merged with installed module manifests; `module describe --json` emits commands with args, flags, types, role and target. Built-ins are not exempt from drift tests. |

Sub-amendments: **D8** is detailed by D25. **D10** ticket binding is split by
D21. **D12**: `ui.json` is validated at module install or reload (not root
install); “never holds passwords” means never persists, transient form input is
zeroized; direct-write routes stay removed. **D13** is clarified by D27.
**D14**: see the D14 row in §2; that verb list is exhaustive and supersedes the older sentence that omitted `account unlock`, `mailbox put/ls` and `host service`.

**Amendments 2026-12-21 — server-issued tickets for active root admin/owner MCP sessions (recorded lead context: user m10400, m10490, m10491, m10527).** The D10 and D21 wording above remains the general rule outside one narrow MCP path. When an MCP token's verified account is an active root admin or owner (`authorization.is_admin(account)`), the token scope and effective role permit the command, the command declares `ticket: "command"`, and the call is not the read-only `root.update` check branch, dispatch issues a fresh server-side one-shot command ticket after token, scope, role and argument/schema validation succeed. It uses the existing `accounts.issue_elevated(username, purpose=command.id)` and passes the token only in the internal CLI argv; the ticket is single-use under the existing command/argv binding. In the active admin/owner tool view `ticket` is optional for those commands; a client-supplied ticket is ignored and left unconsumed. Each eligible call gets a new ticket. The token is never returned, logged, audited or placed in an error; the MCP audit record carries `authorization: "mcp_admin_session"` and `ticket_id`. Non-admin MCP sessions keep `ticket_required`; `ticket: "none"` and plan-ticket modes (including `mailbox.put` for admin/owner) are unchanged. The read-only `root.update` check neither issues nor consumes a ticket; mutating `root.update` forms (apply/rollback) are eligible. CLI ticket consumption is untouched. This server-issued admin-session ticket is the only addition to D21's ticket-binding rule; the bootstrap token remains the only first-admin exception.
