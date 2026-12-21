# Operon 1.0.0 — Frozen Model

Status: **frozen for the 1.0.0 epoch** (Phase B gate artifact). Date: 2026-12-12.
Authority: `docs/design/OPERON-1.0.0-GOALS.md` (D1–D27, AC1–AC22),
`docs/audit/1.0.0/GAPS.md` (P0-1…P0-22) and this file. Where this file and an
audit artifact disagree, this file wins for 1.0.0; where this file and the
goals document disagree, the goals document wins.

This file replaces the 6.0.0 model document for all current work. Nothing in
this file is inherited by accident: every section states the contract, the data
layout and the operations, and every claim about already-delivered behaviour
carries a `path:line` citation. Work that is not yet in the tree is marked
**`1.0.0 target`**. A reader with this file and the repository needs no other
design document.

Reading conventions:

| Marker | Meaning |
| --- | --- |
| A bare contract statement | Normative for 1.0.0; tests must enforce it |
| `1.0.0 target` | Not implemented yet; the owning C-phase must land it |
| `path:line` | Evidence of today's behaviour in the tree (baseline for the fix) |
| Schema id like `capsule/1` | The only legal way to name a protocol family in this epoch |

Terminology used throughout: *root* (the installation and its data directory),
*account* (a named principal), *actor* (the authenticated account on whose
behalf a request runs), *slot* (an installed interpreter package), *library*
(an installed wheel of operators), *graph* (a saved operator document),
*capsule* (a frozen graph with pinned steps), *asset* (declared input material),
*plan/envelope* (the frozen command submission), *receipt* (the execution
record), *ticket* (single-use elevation; human-signed except the server-issued MCP admin/owner session tickets in §2.5), *token* (a signed,
scoped MCP credential), *profile* (a peer-root connection record), *channel*
(loopback / https / vpn / ssh), *target* (`local` or `remote:<profile>`).

---

## 1. Identity and versions

### 1.1 Three products, one epoch

| Product | Version | Identity | Installed at | Delivered as |
| --- | --- | --- | --- | --- |
| root | `1.0.0` | `root_id` = 32 random bytes, base64url | `<install>/releases/<build>/` + `<data>/` | platform installer |
| slot | own semver, `1.0.0`, `1.1.0`, `2.0.0`, … | `(name, version)` | `<data>/slots/<name>/<version>/` | slot package (zip) |
| library | own semver, part of the build | `(name, version)` + operator ids | `<data>/libraries/<name>/<version>/` | deterministic wheel |

Rules:

1. The three product versions are `1.0.0` everywhere a product version is
   expected; Windows resources and any four-part field use `1.0.0.0`
   (D1). No code path compares product versions for compatibility.
2. `build` is a monotonically increasing integer written into
   `<data>/root/root.json` and into every installer manifest. It is never
   derived from a product version and never parsed out of one.
3. A slot package carries its **own** semantic version, independent of the
   1.0.0 product epoch, and `protocol == major(version)` (D24). Product 1.0.0
   does not pin slot protocol numbers.
4. `operon version --json` emits `{product:"1.0.0", build:<int>,
   protocols:{...}, data_schema:"data/1"}`; the same document is
   embedded in the install manifest and the release manifest.
5. Data-directory schema is `data/1`; a root refuses to open a data
   directory whose schema it does not know (`data_schema_unsupported`).

### 1.2 Protocol registry (frozen for this epoch)

A protocol id is `family/integer`. `/1` means the first and only revision of
that family in this epoch; a breaking change means a new family id with `/2`,
never an edit of `/1`. Constants live in one registry module and every other
file imports them (D2).

| Protocol id | Owner | Contract |
| --- | --- | --- |
| `operator-sdk/1` | library | operator declaration, parameter schema, entry point |
| `slot-interpreter/1` | slot | per-operator request/response over stdio |
| `slot-manifest/1` | slot | installed slot manifest (name, version, protocol, entry, sdk, capabilities, stateful) |
| `capsule/1` | root | frozen capsule manifest |
| `asset-requirements/1` | root | declarative requirement vocabulary |
| `asset-plan/1` | root | resolved asset plan (entries, digests) |
| `asset-store/1` | root | asset library index and blobs |
| `envelope/1` | root | submission envelope around a frozen command |
| `receipt/1` | root | execution receipt |
| `remote-handshake/1` | root | four-channel handshake, caller key and session token |
| `mcp-token/1` | root | signed MCP credential |
| `ui/1` | root | declarative module page descriptor |
| `module/1` | root | module manifest and command schema |
| `graph/1` | root | saved graph document |
| `env-lock/1` | root | environment lock document (referenced by hash) |
| `builtin/1` | root | built-in command catalog |
| `release/1` | root | installer release manifest |
| `data/1` | root | on-disk data directory schema |

`envelope/1` supersedes the separately named plan and mailbox documents: the
envelope *is* the frozen submission, and it carries the frozen command payload.
`env-lock/1` is referenced from the capsule header by hash and shipped beside
the capsule when a run needs it.

### 1.3 Identifiers

| Identifier | Form | Where minted |
| --- | --- | --- |
| `root_id` | `b64u(32 random bytes)`, 43 chars | install |
| `account` | `^[a-z][a-z0-9_-]{2,31}$` | account create |
| `plan_id` | `pln1_<32 hex>` | envelope freeze |
| `run_id` | `run1_<32 hex>` | run command |
| `capsule_id` | `cap1_<64 hex>` (sha256 of the canonical manifest without the id) | capsule build/import |
| `graph_id` | `gr1_<32 hex>` | graph save |
| `asset_plan_id` | `asp1_<32 hex>` | asset resolve |
| `ticket_id` | `tkt1_<32 hex>` | elevated issue |
| `mcp key_id` | `mcp1_<32 hex>` | mcp-token issue |
| `session_id` | `ses1_<32 hex>` | login / handshake |
| `remote_session` | `rses1_<64 hex>` | `remote login` (11.4) |
| `slot package` | `(name, semver)`; directory `<name>/<semver>` | slot build |
| `profile` | `^[a-z][a-z0-9_-]{1,31}$` | remote add |

Canonical JSON: UTF-8, sorted keys, no insignificant whitespace, integers only
for numbers that are integers, ISO-8601 UTC with `Z` for timestamps. Every
`*_sha256` field is lowercase hex over the canonical bytes of the named object.

### 1.4 Current state vs 1.0.0

| Area | Today | Evidence |
| --- | --- | --- |
| Product version | reports a six-series product version | `operon/version.py:12,16` |
| Protocol constants | scattered literals in several modules | `operon/root_remote.py:17`, `operon/root_modules.py:52,112` |
| Version command | no `version` subcommand; `--version` prints a banner | `operon/root_cli.py:495-497` |
| Data schema | no data-directory schema marker | `1.0.0 target` |

---

## 2. Root

### 2.1 What a root is

A root is one installation plus one user data directory, owned by one OS user.
It has exactly one `root_id`, one account store, one module set, one slot set,
one library set, one mailbox and one audit log. Two roots never share a data
directory; two data directories never share a `root_id`.

| Location | Default | Contents | Permissions |
| --- | --- | --- | --- |
| `<install>` | Windows `%LOCALAPPDATA%\Programs\Operon`; macOS `~/Applications/Operon`; Linux `~/.local/opt/operon` | `releases/<build>/`, `current.json`, `bin/` | user read/execute |
| `<data>` | Windows `%LOCALAPPDATA%\Operon\data`; macOS `~/Library/Application Support/Operon`; Linux `~/.local/share/operon` | mutable state (below) | 0700 |
| `<secrets>` | `<data>/../secrets` (sibling, never inside `<data>`) | signing keys, TLS keys, remote session tokens | 0700, files 0600 |

`<data>` layout (all paths relative to `<data>`):

| Path | Contents |
| --- | --- |
| `data.json` | `{schema:"data/1", build, created_at}` |
| `root/root.json` | `root_id`, build, mode, tls_ca_sha256, created_at |
| `root/bootstrap-token` | one-time install token, 0600, 24 h TTL, deleted on use |
| `root/sessions/<session_id>.json` | CLI/API session records (hash of secret, account, expiry) |
| `root/tickets/<ticket_id>.json` | issued tickets (hash of secret, claims, used_at) |
| `root/mcp/<key_id>.json` | MCP key ledger rows (claims hash, revoked_at) |
| `root/tls/` | CA and leaf certificates (private keys live in `<secrets>/tls/`) |
| `root/mode.json` | `loopback` \| `public` |
| `root/revocations.json` | jti list for revoked sessions and tokens |
| `accounts/accounts.json` | account records (see 2.3) |
| `graphs/<graph_id>/<rev>.json` | graph documents + `index.json` |
| `capsules/<capsule_id>.json` | capsule manifests |
| `assets/plans/<asset_plan_id>.json` | asset plans |
| `assets/store.json` | `asset-store/1` index |
| `assets/blobs/<sha256>` | uploaded bytes, content-addressed |
| `workspaces/<account>/` | the only legal home of local asset references (D22) |
| `slots/<name>/<version>/` | installed slot packages |
| `libraries/<name>/<version>/` | installed library wheels |
| `modules/` | installed module manifests (built-ins ship with the root) |
| `mailbox/<module>/<version>/inbox|archive/` | envelopes before/after execution |
| `receipts/<plan_id>.json` + `receipts/index.jsonl` | receipts |
| `journal/<run_id>.jsonl` | per-step run journal for crash recovery |
| `runs/<run_id>/` | run artifacts and console logs (8.5) |
| `backup/` | pre-upgrade and manual backup snapshots (10.3) |
| `remotes/<profile>.json` | peer profiles (no credentials) |
| `logs/root.log`, `logs/audit.jsonl` | operational log, append-only audit chain |
| `tmp/` | `TMP`/`TEMP` redirect for the root and everything it spawns |

`<secrets>` layout: `tls/{ca.key,leaf.key}`, `root/{signing.key,verify.key}`,
`remote/<profile>.token`, `sessions/` (optional mirror), `mcp/` (never; only
hashes live in `<data>`). Backup excludes `<secrets>` by default and says so.

### 2.2 Process model and execution arrival

Three kinds of process exist:

1. **Root API host** — the desktop application or the headless service. It
   serves the local HTTP API to the UI, the CLI and the MCP bridge, and it is
   the only writer of the local inbox.
2. **Command clients** — `operon` CLI, the MCP stdio bridge, and the UI. They
   authenticate, validate, freeze and submit; they never edit state files.
3. **Slot interpreters** — child processes spawned per step by the executor,
   one at a time per run step, under the same OS user (see 3.5).

Host lifecycle: the root API host is either the desktop application or a
headless service. `host.service install|uninstall|start|stop` (owner, ticket,
receipt) manages the OS service; `host.status` reports whether a host is
running; `host.run` runs the executor in the foreground for debugging. The CLI
attaches to a running host on its first command and starts the installed
service when it is not running. `host.service` and `host.run` are local
process commands executed by the CLI, never dispatched through the API host (a
host cannot install itself); they still emit receipts and audit lines.

Arrival semantics (D-execution, this epoch):

- A command is executed **when it arrives**, in the root API host, before the
  caller's request returns. There is no scheduler, no polling interval, no
  idle scan. The caller blocks until the receipt exists (with a documented
  timeout for long runs).
- The executor writes the envelope to `inbox/`, takes the per-module-version
  executor lock, runs the handler, writes the receipt, moves the envelope to
  `archive/`. A crash leaves the lock and the journal behind; recovery is
  explicit (`run resume`, `root status --json` reporting `interrupted`) and
  never a background loop.
- Module commands from CLI/UI/MCP all take this path. Root built-ins (accounts,
  root settings, tokens, tickets, remote profiles) take the *builtin path*:
  authorize → consume ticket if dangerous → execute → audit, with no mailbox
  record with a receipt. Every mutating built-in produces a receipt;
  read commands write only an audit line.
- Remote commands are the same path on the peer root: the peer's API host
  receives a signed request, executes synchronously, and returns the receipt.

### 2.3 Accounts, roles, permissions

An account record (in `accounts/accounts.json`) carries:
`username, role, status(active|disabled), created_at, updated_at,
password{scheme:"scrypt", n,r,p, salt, hash}, recovery_sha256?, failed_attempts,
locked_until, last_login_at, password_changed_at`. Passwords are never stored
or transported in clear; MCP keys and sessions store hashes only.

| Role | Definition | Writes |
| --- | --- | --- |
| `owner` | exactly one per root; created by bootstrap; cannot be deleted or disabled | all, including owner-only rows in §13 |
| `admin` | full operator | all except owner-only rows |
| `agent` | machine principal bound through an MCP token | reads every domain object; submits run plans (`mailbox.put`, `run.run`); resumes/cancels its own runs; reads receipts and console; never writes graphs, capsules, accounts, root settings, slots, libraries or settings |
| `anonymous` | not authenticated | `auth.login` and the public fields of `root.status` only; every other catalog command requires a session |

Rules:

1. The first account exists only through the bootstrap token (D19): the
   installer writes `<data>/root/bootstrap-token` (0600, 24 h), prints its
   path only, and `account bootstrap --token-file` consumes it once, deleting
   the file. The UI shows a paste-token form only while `account.list` is
   empty. Silent/headless installs use the same token.
2. Lockout: five consecutive failures lock the account for 15 minutes
   (`LOCKOUT_FAILURES=5`, `LOCKOUT_SECONDS=900` today: `operon/accounts.py`).
   Recovery-secret attempts count against the same counter (D23).
3. Recovery: the admin sets a recovery secret at creation or with
   `account recover --set`; only `sha256(secret)` is stored, in the account
   row. A matching secret at the login screen unlocks a forced password reset
   and is audited. There is no built-in default, no plaintext constant and no
   alternate login function.
4. Role changes, disable/enable and delete revoke all sessions and MCP keys of
   that account in the same transaction.
5. Passwords never appear on argv; prompts are replaced by
   `--password-stdin` and `--yes`; a non-TTY command with missing input exits 2
   with a JSON error on stderr.

### 2.4 Authentication and sessions

- Password verification: scrypt (`n=2^14, r=8, p=1`) with per-account salt;
  the scheme and parameters are stored per row so they can be upgraded.
- A successful login mints `ses1_<32 hex>`; the secret is shown once, the
  server stores `sha256(secret)` in `root/sessions/<session_id>.json`.
- TTL: idle 24 h, absolute 7 days; logout deletes the row; password change,
  disable or delete revokes every row for that account.
- Surfaces: CLI uses the session file for the current OS user; the UI uses an
  HttpOnly cookie carrying the same session id; MCP uses a token, never a
  session (2.6).
- Every request resolves an **actor** from the session and writes it into the
  audit record; the process-wide placeholder actor is gone.

Current state: the local CLI accepts mutating commands with no session at all
(`operon/root_cli.py:836-837` returns before the session check, `:838` then loads it); the web layer
uses one process-wide actor and hardcodes the identity response to `owner`
(`operon/bridge.py:80-81`; `src/web/studio_api.py:773`; `src/web/ui_auth.py:114-116`).

### 2.5 Tickets (human-signed elevation)

A ticket is a single-use, short-lived proof that a human confirmed one exact
operation.

- Commands: `elevated issue/list/revoke`; issuing requires a fresh password
  entry (step-up) in the same request, never a stored password.
- TTL ≤ 10 minutes; single use; recorded in `root/tickets/` as a hash plus
  claims; every consumption writes an audit line.
- Two binding shapes:
  - **Built-in binding**: `{command, argv_hash, account, expiry, nonce}` —
    consumed by the executing process for account create/reset/delete/role,
    root mode, root update/restore/uninstall, slot/library install/uninstall,
    TLS rotation.
  - **Envelope binding**: `{plan_id, plan_sha256, account, command, expiry,
    nonce}` — consumed at inbox write, so the frozen plan cannot change after
    signing.
- A ticket that is expired (`ticket_expired`), already used (`ticket_consumed`),
  bound elsewhere (`ticket_binding_mismatch`) or unknown (`ticket_unknown`)
  fails closed.

**Amendment 2026-12-21 — server-issued tickets for active root admin/owner MCP sessions (recorded lead context: user m10400, m10490, m10491, m10527).** The general single-use, short-lived, human-signed rule above has one narrow MCP exception. For an active root admin or owner MCP session (the verified token account is active and passes `authorization.is_admin(account)`, and the token scope and effective role allow the command), dispatch issues a fresh server-side one-shot command ticket for a catalog command whose ticket mode is `command`, except the read-only `root.update` check branch. Issuance happens only after token, scope, role, unknown-argument and schema/argument validation succeed, through `accounts.issue_elevated(username, purpose=command.id)`; the ticket is passed only in the internal CLI argv and is single-use under the existing command/argv binding. In the active admin/owner tool view `ticket` is optional for those commands; a client-supplied ticket is ignored and left unconsumed. Each eligible call receives its own new ticket. The ticket token is never returned, logged, audited or placed in an error. The MCP audit record says `authorization: "mcp_admin_session"` and records `ticket_id`, not the token. Non-admin MCP sessions still receive `ticket_required`; `ticket: "none"` and plan-ticket commands (including `mailbox.put` for admin/owner) are unchanged. Read-only `root.update` checks neither issue nor consume a ticket; mutating `root.update` forms (apply/rollback) are eligible. CLI ticket consumption is untouched. This server-issued ticket is the only exception for admin/owner MCP sessions; human-signed tickets remain the rule everywhere else.

### 2.6 Logging and audit

- `logs/root.log`: human log, size-rotated (5 × 10 MB), no secrets, no
  passwords, no full token values.
- `logs/audit.jsonl`: append-only hash chain: each line carries
  `{seq, at, actor, command, target, effect, prev_sha256, sha256}`. It is
  never editable or deletable from inside the application; `root audit`
  verifies the chain and reports the first broken line.
- Support bundle (`root audit --bundle`): logs, manifests, versions, receipts
  index, redacted configuration; secrets excluded.

### 2.7 Root risks stated plainly

| Risk | Statement |
| --- | --- |
| Code execution | Installing a slot or library runs third-party code as the OS user; the UI and guide say so |
| Remote authority | A peer holding a valid account password/token acts as that account until the password changes or the account is disabled |
| Token files | MCP tokens sit in local files (0600); anyone who can read them acts as the signing account until expiry/revocation |
| Recovery digest | A permanent SHA-256 digest; whoever learns the plaintext keeps that access until the digest rotates |
| Unsigned builds | Development installers are unsigned; the guide says so |
| Root admin | A root admin can do anything inside the root by design |
| SSH host keys | The ssh channel trusts the local `ssh` configuration and host keys; mismatches fail the channel |
| Third-party modules | 1.0.0 installs only first-party modules shipped with the release; a manifest found in the data directory is refused `module_unsupported` |

### 2.8 Root operations

| Command | Effect | Ticket |
| --- | --- | --- |
| `root status [--json]` | root_id, build, mode, data dir, protocols, TLS fingerprint, account count | no |
| `root mode loopback\|public [--confirm-external]` | local-only or externally reachable API | yes |
| `root audit [--limit] [--verify] [--bundle]` | read/verify audit chain | no (read) |
| `root update [--check\|--apply --installer P] [--status]` | staged install from a verified package | yes |
| `root backup --out DIR [--verify]` | consistent snapshot excluding secrets | yes |
| `root restore --from DIR [--adopt-identity]` | restore into an empty data dir | yes |
| `root uninstall [--keep-data\|--purge-data] [--yes]` | logical removal; data kept by default | yes |
| `root tls rotate` | new CA + leaf; peers must re-pin | yes |
| `root gc [--retention]` | prune artifact bytes and console logs by retention policy | no |
| `root shared-mount add PATH --name N \| list \| remove NAME` | declare, list or remove a shared mount | yes (whole command) |
| `elevated issue/list/revoke` | ticket lifecycle | step-up password |

### 2.9 Current state vs target

| Area | Today | Evidence |
| --- | --- | --- |
| Session requirement | mutating CLI commands run without a session | `operon/root_cli.py:836-837` (returns when no session), `:838` |
| Bootstrap | `account bootstrap` creates the admin with no token; hard-fails once any account exists | `operon/root_cli.py:886` |
| Recovery | plaintext fallback constant plus per-user fallback files | `operon/accounts.py:69` (`FALLBACK_PASSWORD`) |
| Roles | only `admin`/`user` exist | `operon/accounts.py:70` |
| Backup/restore/uninstall | absent | `operon/root_cli.py:570-591` |
| Update | applies a caller-supplied installer without publisher verification | `operon/updates.py:456`, `:552-553` |
| Execution | mailbox drained by a polling loop | `operon/root_loop.py:6-7`, `:146-151` |
| Actor | process-wide `"user"` | `operon/bridge.py:80-81` |
| MCP key primitives | issue/verify/revoke exist but have no callers and no scopes | `operon/accounts.py:1025`, `:1061`, `:1105` |
| Elevated primitives | single-use purpose tokens exist; not bound to plans or argv | `operon/accounts.py:1105`, `:1144` |

---

## 3. Slots

### 3.1 What a slot is

A slot is an installed interpreter package: it receives one operator step at a
time from the root and returns outputs, artifacts and console through
`slot-interpreter/1`. A slot owns no operators (operators come from libraries)
and a graph or capsule never owns a slot: capsules pin `{slot name, protocol}`
per step and require a protocol union; the executing root resolves those pins
against its own installed slots (D3, D7, D24, D26).

### 3.2 Package layout

`<data>/slots/<name>/<version>/`

| Path | Contents |
| --- | --- |
| `slot-manifest.json` | `slot-manifest/1` document |
| `payload/` | interpreter code and data |
| `package.sha256` | digest of the payload tree, canonical order |

- `(name, version)` is unique; installing the same pair again fails
  `slot_exists` unless `--replace` is given (admin ticket).
- Several versions of one name coexist; `protocol == major(version)` means
  `1.x` declares protocol 1, `2.x` declares protocol 2.
- Install is atomic: unpack to `slots/.staging/<uuid>/`, validate, rename into
  place, update the slot index; a failed install leaves no directory behind.

### 3.3 Slot manifest (`slot-manifest/1`)

| Field | Type | Rule |
| --- | --- | --- |
| `schema` | string | `"slot-manifest/1"` |
| `name` | string | matches the directory name |
| `version` | string | semver; `protocol == major(version)` |
| `protocol` | integer | ≥ 1; compared against capsule pins |
| `sdk` | object | `{required:"operator-sdk/1"}` |
| `entry` | object | `{command:["python","-m","slot_main"], mode:"stdio"}`; relative to `payload/` |
| `capabilities` | array | operator ids this slot can host, or `["*"]` + `adapter` |
| `stateful` | boolean | default `false`; `true` forbids reusing one interpreter process for consecutive steps |
| `limits` | object | `{max_seconds, max_memory_mb, max_output_mb}` defaults |
| `created_at` | string | ISO-8601 Z |
| `built_by` | string | tool name + version |

Validation on install: schema id; semver; protocol/major agreement; the entry
command exists and is executable; `sdk.required` is a known protocol id;
limits are within the root's ceilings. Failures are `slot_manifest_invalid`
with the failing field.

### 3.4 Protocol pinning and preflight

- A capsule step pins `slot: {name, protocol}`.
- The capsule header carries `slot_protocols`: the sorted, de-duplicated
  `{name, protocol}` union over steps.
- Preflight on the executing root:
  1. every pinned `(name, protocol)` exists → else
     `slot_protocol_unavailable` with the installed alternatives for that
     name;
  2. the step's operator id is declared by the slot's `capabilities` (or by an
     installed library that the slot can host), else `slot_operator_unavailable`;
  3. the slot sdk requirement is satisfied, else `slot_sdk_unavailable`.
- A capsule whose protocol union is not fully installed never transfers: the
  peer root refuses before the capsule bytes move.

### 3.5 The interpreter contract (`slot-interpreter/1`)

Transport: the root spawns `entry.command` with `payload/` as cwd, request on
stdin, response on stdout, one JSON document per line (LF), UTF-8, no other
output on stdout. Diagnostics go to stderr. The root sends exactly one request
per step and reads exactly one line.

Request:

```json
{"schema":"slot-interpreter/1","request_id":"req1_<hex>","op":"operator",
 "operator":{"library":"demo","name":"count_rows","version":"1.0.0"},
 "params":{},
 "assets":[{"id":"in1","kind":"file","path":"/abs/path","sha256":"...","size":123,"mount":"in1.csv"}],
 "context":{"prior_outputs":{}},
 "limits":{"seconds":600,"memory_mb":2048},
 "env":{"tmp":"<data>/tmp/run1_<hex>"}}
```

Response (one of):

```json
{"schema":"slot-interpreter/1","request_id":"req1_<hex>","status":"ok",
 "outputs":{"rows":42},"artifacts":[{"path":"out.csv","sha256":"...","size":10}],
 "console":{"stdout":"...","stderr":"..."}}
{"schema":"slot-interpreter/1","request_id":"req1_<hex>","status":"error",
 "error":{"code":"operator_failed","message":"...","detail":{}},"console":{"stdout":"","stderr":"..."}}
```

Lifecycle rules:

1. Exactly one step per interpreter process request; the root may reuse a
   process for consecutive steps only if the manifest declares `stateful:false`
   and the interpreter answers `op:"ping"`; default is one process per step.
2. Cancel = close stdin, `SIGTERM` to the process group, 5 s grace, then
   `SIGKILL` to the tree. The receipt records `cancelled`.
3. A step that exceeds `limits.seconds` is cancelled the same way; a response
   that exceeds `max_output_mb` is truncated with `output_truncated`.
4. The interpreter never receives account, session or token material; it gets
   only the step, resolved asset paths, limits and an isolated tmp directory.
5. Interpreter failure never crashes the root: the step fails, the run fails,
   the journal records the step error and the process tree is reaped.
6. Root-emitted limits: a slot's declared limits cap the root's ceilings; a
   slot cannot raise them.

### 3.6 Building and installing

| Command | Behaviour |
| --- | --- |
| `slot build --source DIR [--out FILE]` | validates the source manifest, packs a deterministic package, prints the digest |
| `slot install --file PKG [--replace]` | validates, stages, checks `(name,version)`, installs under `<data>/slots/` (ticket) |
| `slot uninstall NAME VERSION` | refuses when a running journal references the package; ticket |
| `slot list [--json]` | name, versions, protocol, sdk, capability summary, digest |
| `slot pack --source DIR` | internal packing step of `slot build`; not a catalog command |

### 3.7 Current state vs target

| Area | Today | Evidence |
| --- | --- | --- |
| Slots as a product | no slot noun; slots are owned by execution trees | `operon/module_manifests/` (nine module dirs, none named slot) |
| Slot interpreter | module declared but empty and marked not implemented | `operon/root_modules.py:54` |
| Slot list/install surface | installer handlers exist; no `slot` CLI parser and no list command | `operon/root_modules.py:887-901`, `operon/module_manifests/slot-installer/1/module.json` |
| Protocol rule | absent | `1.0.0 target` |

---

## 4. Libraries

### 4.1 What a library is

A library is an installed wheel that contains operator declarations and their
implementations. It is an independent product with its own semantic version,
installed under `<data>/libraries/<name>/<version>/`, and it is never executed
inside the root process: the root hands steps to a slot interpreter, and the
interpreter loads the library code (3.5).

A capsule pins each step to `operator.library + operator.name + operator.version`;
the executing root must have that exact `(library, version)` installed, or
preflight fails `library_unavailable` with the installed alternatives.

### 4.2 Wheel contract

| Property | Rule |
| --- | --- |
| File name | `operon_library-<name>-<version>-py3-none-any.whl` |
| Determinism | members sorted; fixed 1980-01-01 timestamps; mode 0644; canonical JSON inside |
| Payload | `operon_library/<name>/` (code) and `operon_library/<name>/library.json` |
| Vendoring | every third-party dependency is vendored under `operon_library/<name>/vendor/`; install never touches the network |
| Digest | `package_sha256` over the canonical payload tree, stored in `library.json` and the installed index |

### 4.3 `library.json` (operator declaration document)

Schema id: `operator-sdk/1`. Top-level fields:

| Field | Type | Rule |
| --- | --- | --- |
| `schema` | string | `"operator-sdk/1"` |
| `library` | object | `{name, version}` matching the wheel name |
| `operators` | array | each `{id, title, entry, params_schema, outputs, artifacts, runtime}` |
| `vendor` | array | `{name, version}` for each vendored dependency |
| `requires` | object | `{python: ">=3.10", sdk: "operator-sdk/1"}` |

`runtime` may declare `{slot: {name, protocol}}`: the slot a builder should pin
for this operator. When absent, capsule build requires an explicit
`--slot name=protocol` pin for that operator.

Validation on install: schema id; wheel/library name and version agreement;
each operator id unique and namespaced to the library; `params_schema` is a
valid JSON Schema; `entry` is a dotted importable path inside the payload;
every vendored dependency present; digest matches.

### 4.4 Operations

| Command | Behaviour |
| --- | --- |
| `library build --source DIR [--out FILE]` | validates, packs a deterministic wheel, prints the digest (`1.0.0 target`) |
| `library install --file WHEEL` | validates, stages, checks `(name,version)`, installs, updates the index (admin ticket) |
| `library uninstall NAME VERSION` | refuses when a capsule on disk, a journal, or a slot capability reference needs it; ticket |
| `library list [--json]` | name, versions, operator ids, digest, dependency summary |
| `operator list/show` | read-only views derived from installed libraries |

`library install` of an already-installed pair fails `library_exists` unless
`--replace`; replacement does not mutate the old directory (atomic rename).

### 4.5 Current state vs target

| Area | Today | Evidence |
| --- | --- | --- |
| Wheel builder | deterministic wheel builder exists; its local manifest format is internal and outside the epoch registry | `operon/library_wheel.py` |
| Installer | install/uninstall plans only; no list | `operon/module_manifests/library-installer/1/module.json` |
| Build command | no CLI surface | `1.0.0 target` |
| Operator declaration | operators declared inside seed catalog, not per-library documents | `library/seed/` (operator JSON) |

---

## 5. Assets

### 5.1 Three documents, one pipeline

1. **Requirements** — `asset-requirements/1`: what the capsule needs, declared
   by the graph/capsule author, no paths.
2. **Plan** — `asset-plan/1`: requirement → concrete binding (workspace path,
   store blob, generated artifact), with digests.
3. **Store** — `asset-store/1`: the content-addressed asset library under
   `<data>/assets/`.

Resolution is deterministic: the same requirements and the same store state
produce the same plan id.

### 5.2 Requirement vocabulary (`asset-requirements/1`)

| Field | Type | Rule |
| --- | --- | --- |
| `schema` | string | `"asset-requirements/1"` |
| `requirements` | array | each: `{id, kind, mount, required, selector}` |
| `id` | string | `^[a-z][a-z0-9_]{1,31}$`, unique |
| `kind` | enum | `file`, `directory`, `dataset` |
| `mount` | string | basename exposed to the operator; no `/`, no `..` |
| `required` | bool | a missing required asset fails preflight |
| `selector` | object | `{path_hint?, format?, sha256?, media_type?, min_bytes?, max_bytes?}` |

### 5.3 Resolution and binding

`asset resolve --requirements FILE` or `--capsule CAPSULE_ID` builds the plan:

1. A selector with `sha256` binds the matching store blob or workspace file;
   more than one match is `asset_ambiguous`.
2. `path_hint` is resolved under `<data>/workspaces/<actor account>/` only.
3. A requirement produced by an earlier step binds `{produced_by: step_index}`
   and is materialized from that step's declared artifact at run time.
4. Nothing matched and `required` → the plan carries `unresolved` and the
   command exits 3; the plan can still be saved and shown in the UI.

At run time the executor materializes bindings: store blobs into the run tmp
directory, workspace references as their canonical realpath, generated
artifacts from the producing step. Digests are verified before every step;
mismatch is `asset_digest_mismatch` and the run fails before the operator runs.

### 5.4 Local references (D22)

- The only legal home of a local reference is
  `<data>/workspaces/<account>/`; the path is canonicalized with
  `realpath` and must neither equal nor descend into `<install>`,
  `releases/`, `<data>` (outside `workspaces/`), `<secrets>`, `logs/`, `tmp/`
  or the store's own internals.
- Symbolic links are resolved before the check; a link that escapes the
  workspace fails `asset_path_denied`.
- Local references are **not copied**: the plan stores the realpath and a
  digest snapshot. Changing the file after plan creation is detected at run
  time by digest, and the run fails rather than silently using new bytes.
- Origin-scoped: a local reference is available only on the root that owns the
  workspace. A capsule that references it refuses to transfer
  (`asset_unavailable_on_target`), before the capsule moves, unless the plan
  marks the entry `share:"shared"` and the target root has a declared shared
  mount with the identical canonical path. An admin declares one with
  `root.shared-mount add PATH --name N`, `root.shared-mount list`, or
  `root.shared-mount remove NAME`; every invocation consumes a one-shot ticket.
  Nothing else qualifies as shared.

### 5.5 `asset-plan/1`

| Field | Type | Rule |
| --- | --- | --- |
| `schema` | string | `"asset-plan/1"` |
| `asset_plan_id` | string | `asp1_<32 hex>` |
| `requirements_sha256` | string | hash of the requirements document |
| `entries` | array | `{requirement_id, kind, origin, path, realpath, mount, sha256, size, media_type, mode, share, produced_by?}` |
| `origin` | enum | `store`, `workspace`, `generated` |
| `unresolved` | array | `{requirement_id, reason}` |
| `created_at`, `created_by` | string / object | actor + root_id |
| `capsule_id` | string? | present when resolved from a capsule |

### 5.6 Asset store

`assets/store.json` (`asset-store/1`): `{schema, assets:[{sha256, size,
media_type, added_at, origin_note, ref_count}]}`; bytes live at
`assets/blobs/<sha256>`. `asset add --file P` is the only way to make material
relocatable; it copies into the store and records provenance. `asset remove
SHA256` refuses while a plan or capsule references the digest; GC is explicit.

### 5.7 Operations and current state

| Command | Behaviour |
| --- | --- |
| `asset status` | store size, blob count, unresolved plans, workspace usage |
| `asset list` | store rows and plans |
| `asset add --file P [--media-type T]` | copy into the store, verify digest |
| `asset remove SHA256 [--force]` | GC one blob (ticket when `--force`) |
| `asset resolve --requirements F \| --capsule ID [--save]` | build and optionally save a plan |
| `library-installer deploy-assets [--library L] [--version V] [--plan F] [--store DIR] [--mode auto\|link\|copy] [--max-bytes N] [--budget-bytes N] [--force] [--dry-run] [--allow-unverified] [--fetched-dir DIR]` | materialise a library plan (or `--plan`) into the store; a plan may declare remote sources only — `sha256` and `size` are optional, and every declared source is probed so the first reachable (fastest first) is used with fallback to the rest; the digest actually received is recorded per entry (`installed[].sha256`) and the payload reports `unverified: true` when any entry was recorded rather than verified ; `--fetched-dir DIR` materialises files already fetched into `DIR` (plan sources replaced by local links, digests still recorded)

Today: asset plans carry an `asset_stash` pointer and the run module copies a
plan beside the capsule; there is no workspace reference model, no resolver at
run time and no `asset add` (`operon/assets/plan.py`). All of the above is the 1.0.0 target,
except the plan document itself, which exists and is reused.

---

## 6. Graphs and capsules

### 6.1 Graph documents

A graph is the editable document: operator nodes, parameter values, edges that
move outputs to inputs, asset requirements and declared resources. Stored as
`graph_id` + immutable revision under `graphs/<graph_id>/<rev>.json`, schema
`graph/1` (internal), with `index.json` tracking revisions. Saving
creates a new revision; there is no in-place mutation. The canonical digest of
a revision is `graph_sha256`.

An optional `layout` object records canvas positions:
`{"nodes": {"<node id>": {"x": number, "y": number}}}`. It is validated against
the node ids and covered by `graph_sha256`, so reopening a saved graph restores
the editor layout exactly.

Graph rules: every node references an installed `(library, version, operator)`;
edges cannot create cycles (topological order must exist); parameter values are
validated against the operator's `params_schema` at save time and again at
capsule build time; missing required parameters block the build.

### 6.2 How a capsule is built from a graph

`capsule build --graph GRAPH_ID[@REV] [--slot NAME=PROTOCOL]...`:

1. Resolve the graph revision and its `graph_sha256`.
2. Order nodes topologically; each node becomes one step.
3. Pin the operator's exact library version and operator id.
4. Pin the slot: `runtime.slot` from the library declaration, else the
   matching `--slot` argument, else fail `slot_pin_required`.
5. Copy parameter values (already validated) into the step.
6. Convert graph asset requirements into `asset-requirements/1` and keep them
   in the header; no asset plan is embedded.
7. Compute `slot_protocols` = sorted union of `{name, protocol}` over steps.
8. Attach the environment lock hash supplied by `env.resolve --lock FILE`
   (`env` has no `lock` command).
9. Canonicalize, compute `capsule_id`, and save under `capsules/`.

The capsule is immutable once written; re-building a changed graph produces a
new `capsule_id`.

### 6.3 `capsule/1` manifest

| Field | Type | Rule |
| --- | --- | --- |
| `schema` | string | `"capsule/1"` |
| `capsule_id` | string | `cap1_<sha256 of document without id>` |
| `graph` | object | `{name, graph_sha256, revision}` |
| `steps` | array | ordered; see below |
| `slot_protocols` | array | sorted unique `{name, protocol}` union |
| `sdk` | object | `{required:"operator-sdk/1"}` |
| `environment` | object | `{lock_sha256, tool_version}` |
| `requirements` | object | `{assets: <asset-requirements/1 document>}` |
| `resources` | object | `{cpu?, gpu?, memory_mb, disk_mb, network:bool}` |
| `created_at`, `created_by` | string / object | ISO-8601 Z; `{root_id, account}` |
| `tool_version` | string | `"1.0.0"` |

Step fields: `{index, id, operator:{library,name,version}, slot:{name,protocol},
params, inputs:[{from:"step:N"|"asset:ID", to:"param"}], outputs:[{name,
media_type}], limits:{seconds,memory_mb}}`.

### 6.4 Validation rules (enforced on build, import and preflight)

1. Schema id accepted, all fields present and typed.
2. `capsule_id` recomputes exactly.
3. `graph_sha256` present; graph revision not required to exist on the target.
4. Steps ordered by index with a total topological order of `inputs`.
5. Every step's slot protocol equals the major of an installed slot version
   name on the executing root, or preflight fails `slot_protocol_unavailable`.
6. `slot_protocols` equals the union over steps exactly.
7. Operator references resolve to installed libraries and declared operator
   ids; unknown → `operator_unavailable`.
8. Parameters validate against the operator schema.
9. Requirements validate against `asset-requirements/1`.
10. `resources` are within the root's ceilings → else `resource_exceeded`.
11. Environment lock digest is a valid `env-lock/1` document when its bytes
    are supplied (`capsule import --with-lock`); a run that needs the lock and
    lacks it fails `environment_lock_missing`.
12. No step may declare a slot pin with a protocol the root does not support
    *and* a slot version offering it; alternatives are listed in the error.

Import never executes anything: it validates and stores; running is a separate
command.

### 6.5 Operations

| Command | Behaviour |
| --- | --- |
| `capsule build --graph ID[@REV] [--slot NAME=PROTOCOL]...` | build from graph, print `capsule_id` |
| `capsule import --file F [--with-lock F]` | validate and store; never execute |
| `capsule export CAPSULE_ID --out F` | write the canonical manifest |
| `capsule verify CAPSULE_ID \| --file F` | structural validation + local capability preflight |
| `capsule list [--json]` | id, graph, step count, protocols, created_at |

### 6.6 Current state vs target

| Area | Today | Evidence |
| --- | --- | --- |
| Capsule builder | hashes a plan and embeds an asset-plan pointer; ids are not canonical manifest hashes | `operon/capsule/build.py`, `operon/capsule/service.py` |
| Protocol pins | absent; steps carry library/operator only | `1.0.0 target` |
| Asset requirements | embedded pointer, not declarative requirements | `operon/assets/plan.py` |
| Export/import/verify/list | absent | `operon/root_modules.py:887-901` |
| Graph revisions | saved as engine state documents | `operon/engine/state.py` |

---

## 7. Mailbox, modules and the command catalog

### 7.1 One catalog generates three surfaces

Every operation is a command descriptor. Built-ins ship in
`operon/builtin.json` (`builtin/1`); each module ships
`module.json` (`module/1`). The root merges them into one catalog at startup
and rejects duplicate ids. The CLI parser, the MCP tool list and the UI action
list are generated from it; no surface hand-writes a second copy (D27).

Descriptor:

| Field | Rule |
| --- | --- |
| `id` | `<module>.<command>`; built-ins use `module:"root"` |
| `kind` | `query` (no side effects) or `invoke` |
| `capability` | dotted capability checked against the actor's role |
| `dangerous` | true → requires a ticket with the matching binding shape |
| `args` | ordered list `{name, flag, type, required, enum?, default?, description}` |
| `target` | `local` only, or `local \| remote:<profile>` for run/remote commands |
| `output` | JSON schema of the result document |
| `ui` | optional hint for the generic renderer |
| `mcp` | bool; dangerous built-ins are never exposed |

### 7.2 Module package (`module/1`)

`<data>/modules/<name>/<version>/module.json`:

| Field | Rule |
| --- | --- |
| `schema` | `"module/1"` |
| `module` | `{name, version:"1.0.0"}` for core modules |
| `commands` | array of descriptors |
| `requires` | `{root_build_min, protocols:[...]}` |
| `ui` | optional path to `ui.json` (`ui/1`) |

Core modules shipped in this epoch: `graph`, `capsule`, `asset`, `env`,
`slot-installer`, `slot-build`, `slot-run`, `library-installer`,
`library-build`, `run`.

Command ownership (the catalog merges both halves; D27):

| Owner | Command families |
| --- | --- |
| root built-ins (`module:"root"`) | `auth.*`, `account.*`, `root.*`, `host.*`, `elevated.*`, `remote.*`, `receipt.*`, `mailbox.*`, `operator.*`, `mcp.*` |
| modules | `asset.*`, `graph.*`, `capsule.*`, `env.*`, `run.*`, `slot-installer.*`, `slot-build.*`, `slot-run.*`, `library-installer.*`, `library-build.*` |

Notes: `host.status` (read), `host.run` (foreground executor, CLI local
process) and `host.service install|uninstall|start|stop` (ticket, receipt) are
built-ins; `account.unlock NAME` and `mailbox.put --file` are built-ins (an
agent may submit only `kind:"run"` plans); `operator.list/show` reads the
installed libraries; `mcp.serve` is a local process entry (`operon mcp serve`),
not an executable operation command, while `mcp.token.*` is built-in;
`slot-pack` is not a command: packing is an internal step of
`slot-build.build`.

Third-party module installation is **out of scope for 1.0.0**: the catalog
only loads modules shipped with the root, and a manifest found in a data
directory is refused `module_unsupported`.

### 7.3 Submission envelope (`envelope/1`)

```json
{"schema":"envelope/1",
 "plan":{"command":"run.run","module":"run","module_version":"1.0.0",
         "target":"local","args":{},"capsule_id":"cap1_..."},
 "plan_id":"pln1_<32 hex>","plan_sha256":"<sha256 of canonical plan>",
 "actor":{"account":"alice","role":"owner","root_id":"..."},
 "ticket":{"id":"tkt1_...","command":"run.run","expires_at":"..."},
 "nonce":"<32 hex>","created_at":"2026-12-12T...Z"}
```

Rules: `plan_id` is derived from `plan_sha256` (first 16 bytes of the digest);
the ticket is excluded from the hashed plan and is verified separately; the
ticket's `plan_id` and `plan_sha256` must match, so a plan cannot be edited
after the human signed it. Writing the same envelope twice is idempotent; two
envelopes with the same `plan_id` but different bytes are `plan_conflict`.

### 7.4 Mailbox and synchronous execution

| Directory | Meaning |
| --- | --- |
| `mailbox/<module>/<version>/inbox/<plan_id>.json` | accepted, not yet started |
| `mailbox/<module>/<version>/archive/<plan_id>.json` | finished (success or failure) |
| `journal/<run_id>.jsonl` | per-step progress for resumable commands |

Order of operations on arrival: authorize → validate → freeze plan → verify
ticket → write inbox → acquire executor lock `<module>/<version>` → execute →
write receipt → move envelope to archive. The lock is taken with an exclusive
file create; a stale lock whose owner process is gone blocks execution until
`root status` reports it, and recovery decides: `run resume` for run commands,
or `mailbox.ls --failed` plus an explicit retry. No mailbox timer thread
exists; the only timer the model allows is the service-declared `root.gc`
timer (12.3).

Built-ins bypass the mailbox: authorize → ticket → execute → write receipt →
audit. Their idempotency key is `(command, argv_hash, nonce)`; a repeated
nonce within the ticket TTL returns the original receipt.

### 7.5 MCP bridge

- The stdio process (`operon mcp serve`) and the Studio-hosted Streamable HTTP
  endpoint share the same catalog-backed MCP server. Every catalog command is
  exposed as a tool; there is no second, smaller MCP-only allowlist.
- The effective bearer token is verified on every `tools/list` and `tools/call`:
  signature, root, ledger row, expiry/revocation, active account, token scope,
  and the command's catalog roles. `tools/list` is computed dynamically for the
  current token account and scope, so it is exactly the set of commands that
  caller may execute. Role changes, expiry and revocation take effect on the
  next request without restarting the server.
- Argument objects are derived from the catalog descriptor, and tool names are
  the catalog id with `.` replaced by `__`. The CLI, HTTP API, Studio and MCP
  all use the same command catalog and authorization policy; none has a
  separate query-only or hard-coded exception list. The only documented
  exception is the server-issued admin/owner MCP-session ticket in the
  2026-12-21 §2.5 amendment; it does not alter the catalog-driven tool set.
- Dangerous commands remain gated: a human-signed one-shot ticket is consumed
  by the root as part of the same command envelope. MCP callers receive
  `ticket_required` until they supply a ticket minted for that exact command.
  Exception (2026-12-21 §2.5 amendment): active root admin/owner MCP sessions
  instead receive a fresh server-issued ticket for eligible `command`-mode
  writes; `ticket` is optional in their schema and client-supplied tickets are
  ignored and left unconsumed. Non-admin sessions and plan-ticket tools such as
  `mailbox.put` keep the rule above.
- Token lifecycle is catalog-driven: `mcp-token.issue` returns the raw bearer
  `key` and a ready-to-copy `mcp_config` (`mcpServers.operon`, Streamable HTTP
  URL and Authorization header) once only; `mcp-token list` never returns raw
  keys; `mcp-token revoke KEY_ID` revokes. Owner/admin/agent permissions are
  whatever the command catalog roles declare for the caller.
- The Studio-selected service token is the gateway's effective token. Changing
  it changes the MCP capability list and permissions on the next request.

### 7.6 Error codes (stable, machine-readable)

| Code | HTTP/stdio class | Meaning |
| --- | --- | --- |
| `bad_request` | 400 | malformed JSON, missing field or unknown flag |
| `schema_invalid` | 422 | document schema id or fields wrong |
| `unknown_command` | 404 | not in catalog |
| `module_unknown_command` | 404 | a manifest names a command the catalog lacks |
| `permission_denied` | 403 | the actor's role does not hold the capability |
| `forbidden` | 403 | target/argument policy forbids the request |
| `auth_required` | 401 | no session or token |
| `session_expired` | 401 | session idle/absolute expiry |
| `invalid_credentials` | 401 | wrong password or recovery secret |
| `account_locked` | 423 | lockout in effect |
| `account_disabled` | 403 | account exists but is disabled |
| `account_busy` | 409 | account owns a running run |
| `not_initialized` | 409 | no account exists yet |
| `already_initialized` | 409 | an account already exists |
| `bootstrap_token_invalid` | 401 | bootstrap token missing, expired or used |
| `clock_skew` | 401 | signed timestamp outside ±300 s |
| `data_unwritable` | 507 | data directory full or read-only |
| `audit_unwritable` | 507 | audit chain cannot be appended |
| `data_schema_unsupported` | 409 | data dir from a newer schema |
| `secrets_permissions` | 500 | secrets directory mode is not 0700 |
| `ticket_required` | 428 | dangerous command without ticket |
| `ticket_expired` | 403 | ticket past `expires_at` |
| `ticket_consumed` | 403 | ticket already consumed |
| `ticket_unknown` | 403 | ticket id unknown or revoked |
| `ticket_binding_mismatch` | 403 | ticket claims do not match command/argv |
| `ticket_plan_mismatch` | 403 | ticket was signed for another plan |
| `ticket_scope_mismatch` | 403 | an agent session presented a ticket |
| `token_invalid`, `token_expired`, `token_revoked`, `token_scope_denied` | 401/403 | MCP token |
| `root_unavailable` | 503 | API host not reachable |
| `plan_invalid` | 422 | frozen plan fails validation |
| `plan_conflict` | 409 | same plan id, different bytes |
| `plan_stale` | 409 | plan references state that changed before execution |
| `slot_protocol_unavailable`, `slot_operator_unavailable`, `slot_manifest_invalid`, `slot_exists` | 409/422 | slot pinning/install |
| `slot_sdk_unavailable`, `operator_unavailable`, `library_unavailable`, `library_exists` | 409 | library resolution |
| `slot_pin_required`, `capsule_invalid`, `capsule_exists`, `environment_lock_missing`, `env_lock_invalid` | 409/422 | capsule build/import |
| `asset_invalid`, `asset_ambiguous`, `asset_missing`, `asset_digest_mismatch`, `asset_path_denied`, `asset_unavailable_on_target` | 409/422 | assets |
| `resource_exceeded` | 409 | declared resources above ceiling |
| `run_not_found`, `run_not_resumable`, `run_cancelled` | 404/409 | run state |
| `receipt_not_found` | 404 | receipt id unknown |
| `remote_channel_invalid`, `remote_unsupported_channel`, `remote_unauthorized`, `remote_identity_mismatch`, `root_identity_mismatch`, `root_identity_conflict`, `tls_pin_mismatch`, `nonce_replay`, `protocol_mismatch`, `protocol_unsupported`, `ssh_host_key_changed` | 4xx | remote |
| `ui_schema_invalid` | 422 | `ui.json` fails validation; the page falls back to a generic form |
| `module_unsupported` | 422 | a module is unsupported by this build or protocol |
| `backup_invalid` | 422 | backup document invalid or wrong schema |
| `restore_blocked` | 409 | restore while runs are active |
| `uninstall_blocked` | 409 | uninstall while the host is running |
| `library_missing` | 409 | a graph references a library that is not installed on the executing root |
| `graph_invalid` | 422 | graph document fails validation |
| `update_downgrade` | 409 | update target build is not newer than the installed one |
| `output_truncated` | 413 | a declared output stream exceeded its byte cap and was cut |
| `internal_error` | 500 | unexpected; details in log only |

### 7.7 Invariants for modules and commands

- A command id exists once; adding a duplicate is a startup failure.
- A surface (CLI/MCP/UI) never names a command the catalog does not contain.
- A descriptor's `args` are the only accepted arguments; unknown flags fail
  `bad_request`.
- A module never writes root state outside its own mailbox and receipts; it
  returns a result document, and the root records it.
- A failed command writes a receipt with `state:"failed"`; it never leaves an
  envelope in `inbox/`.

---

## 8. Runs and receipts

### 8.1 One run command, two targets

`run.run` is the only way to execute operators. Its `target` is `local` or
`remote:<profile>`; everything else — preflight, step scheduling, journals,
receipts, cancellation — is identical, and the difference is only which root
hosts the executor and where the receipt lives.

```json
{"command":"run.run","target":"local",
 "args":{"capsule":"cap1_...","asset_plan":"asp1_...","concurrency":1}}
```

Preflight always runs on the **executing** root: slots, libraries, assets,
resources and environment lock are checked there, never on the submitting side
alone. A remote run transfers the capsule first and then fails preflight on the
peer; the transfer is refused earlier when `slot_protocols` or
`asset_unavailable_on_target` already prove it cannot run.

### 8.2 States

| State | Meaning | Transitions |
| --- | --- | --- |
| `queued` | envelope accepted, waiting for the executor slot | → `running`, `cancelled` |
| `running` | a step is executing | → `succeeded`, `failed`, `cancelled`, `interrupted` |
| `succeeded` | every step finished with a receipt | terminal |
| `failed` | a step returned an error | terminal (resumable) |
| `cancelled` | cancellation observed between steps or by signal | terminal |
| `interrupted` | the executor died mid-step | terminal until `run resume` |

The default concurrency is 1 run per root; `concurrency` may raise it only up
to the root ceiling, and concurrent runs never share a slot interpreter
process.

### 8.3 Cancellation and resume

- `run cancel --run RUN_ID`: sets the cancellation marker, closes stdin of the
  active interpreter, terminates its process tree (SIGTERM, 5 s, SIGKILL),
  writes `cancelled` into the journal, and returns the receipt. Cancelling an
  already-terminal run is a no-op with `run_not_resumable` only when a resume
  is attempted.
- `run resume --run RUN_ID`: only for `failed` or `interrupted`; replays the
  journal up to the last finished step, re-preflights the remaining steps, and
  refuses if the capsule digest, plan digest, slot protocol, library version
  or environment lock changed since the journal was written
  (`run_not_resumable`, with the changed field named); a same-protocol slot
  upgrade (1.0.0 → 1.1.0) is allowed and recorded, a protocol change is not.

### 8.4 Receipt (`receipt/1`)

| Field | Type | Rule |
| --- | --- | --- |
| `schema` | string | `"receipt/1"` |
| `receipt_id` | string | `rcp1_<32 hex>` |
| `plan_id`, `plan_sha256` | string | the accepted submission |
| `run_id` | string? | present for run commands |
| `command` | string | catalog id |
| `target` | string | `local` or `remote:<profile>` |
| `state` | enum | 8.2 |
| `steps` | array | `{index, id, operator, slot, state, started_at, finished_at, error?, artifacts:[...], console_bytes}` |
| `artifacts` | array | `{step, name, path, sha256, size, media_type}` |
| `console` | object | `{path, bytes, truncated:bool, tail_sha256}` |
| `error` | object? | `{code, message, detail}` when the command failed outside a step |
| `executor` | object | `{root_id, account, build}` |
| `started_at`, `finished_at` | string | ISO-8601 Z |
| `seq`, `prev_sha256`, `sha256` | integer/string | per-root receipt chain |

Rules: every mutating invocation produces exactly one receipt, including
built-in failures caused after authorization; read commands write only an audit
line; receipts are never rewritten; a receipt is written before the envelope
moves to `archive/`; receipts are the only source for `receipt.ls/show/wait`.

### 8.5 Artifacts, console and retention

- Run outputs live under `<data>/runs/<run_id>/`: `artifacts/` (declared
  outputs) and `console.log` (merged stdout/stderr tail, capped per step).
- Artifact digests are recorded in the receipt; the file is the source of
  truth and the digest is verified when a downstream step consumes it.
- Retention: receipts and journals are kept forever; artifact bytes and
  console logs are kept 30 days or until 2 GB per root, whichever comes first.
  `root.gc [--retention]` prunes them explicitly (receipt + audit); a service
  installation may declare one periodic timer that runs `root.gc`, and that is
  the only timer the model allows (12.3).

### 8.6 Journal

`journal/<run_id>.jsonl`, one line per event: `{at, step, event:"start"|
"finish"|"fail", state, detail}`. It is appended with `fsync` before a step
starts, so a crash leaves an `interrupted` step rather than an unknown one.
`run resume` reads it; `root status --json` lists interrupted runs.

### 8.7 Current state vs target

| Area | Today | Evidence |
| --- | --- | --- |
| Run command | `run` has `run`, `remote`, `resume` subcommands | `operon/module_manifests/run/1/module.json` |
| Remote as a run subcommand | `run-remote` maps to the `run` module | `operon/root_modules.py:162` |
| Target field | absent; remote chosen by subcommand | `1.0.0 target` |
| Cancel | absent | `1.0.0 target` |
| Journal/resume from journal | resume exists, journal replay is not step-durable | `operon/root_modules.py:896-897` (`run`/`resume` handlers) |
| Receipt chain | receipts exist per command, no `seq/prev_sha256` chain | `operon/mailbox.py` receipt writes |

---

## 9. User interface

### 9.1 Three layers

1. **Fixed shell** — a thin desktop window (or browser tab) that hosts the
   React application, owns the local session cookie, and is the only UI
   surface. Its navigation, tables, forms, file pickers and confirmation
   dialogs are generic components.
2. **Core pages** — built-in editors for the objects every root has: graphs,
   capsules, runs/receipts, assets, slots, libraries, remote profiles,
   accounts, tokens, root settings, modules, logs. These pages are part of the
   root release; they change with the root build.
3. **Module pages** — declarative documents (`ui/1`) installed with a module,
   rendered by the generic renderer. No per-module JavaScript, no iframes, no
   remote code in the UI process.

### 9.2 Pages

| Route | Purpose | Commands |
| --- | --- | --- |
| `#/login` | sign in, bootstrap paste, recovery | `auth.login`, `account.bootstrap`, `account.recover` |
| `#/overview` | health, recent runs, alerts | `root.status`, `receipt.ls`, `run.run` |
| `#/graphs` | graph editor (nodes, params, assets) | `graph.list/save/delete`, `capsule.build` |
| `#/capsules` | capsule list, build, import, export, verify | `capsule.list/build/import/export/verify`, `asset.resolve` |
| `#/runs` | runs, receipts, console, artifacts, cancel/resume | `run.run/resume/cancel`, `receipt.ls/show/wait` |
| `#/assets` | store, workspace references, plans | `asset.list/status/add/remove/resolve` |
| `#/slots` | installed slots, build, install | `slot-installer.list/install/uninstall`, `slot-build.build` |
| `#/libraries` | installed libraries, operators, build | `library-installer.list/install/uninstall`, `library-build.build` |
| `#/remote` | profiles, channels, connect, sign in | `remote.add/list/show/remove/connect/login` |
| `#/accounts` | accounts, roles, lockout, recovery | `account.*`, `auth.logout`, `auth.profile` |
| `#/tokens` | MCP tokens and tickets | `mcp-token.*`, `elevated.*` |
| `#/root` | mode, update, backup, restore, uninstall, TLS | `root.*` |
| `#/logs` | audit chain, root log, mailbox | `root.audit`, `mailbox.ls`, `receipt.ls` |
| `#/modules` | installed modules and their pages | `module.list/help/describe` |
| `#/help` | guide, diagnostics, support bundle | `root.audit --bundle` |

### 9.3 `ui/1` module page contract

```json
{"schema":"ui/1",
 "page":{"id":"clock","title":"Clock","order":40,
   "layout":[{"panel":"main","span":12}],
   "panels":{
     "main":{"kind":"key-value","source":{"command":"clock.now","refresh_seconds":5}},
     "runs":{"kind":"table","source":{"command":"clock.list"},
             "columns":[{"field":"id","label":"ID"},{"field":"state","label":"State"}],
             "actions":[{"command":"clock.stop","args":{"id":"{{row.id}}"},
                         "label":"Stop","confirm":"Stop this clock?"}]}}}}
```

| Panel kind | Data shape | Renders |
| --- | --- | --- |
| `table` | array of objects + `columns` | sortable, paginated table |
| `form` | command `args` schema | generated inputs with validation |
| `key-value` | object | label/value grid |
| `timeline` | array `{at, title, detail}` | vertical timeline |
| `log` | text/NDJSON path or command result | tail with follow toggle |
| `code` | string | read-only code block |
| `image` | `{url|path, width?, height?}` | inline preview |
| `status` | `{state, label, detail}` | badge |
| `actions` | array of action descriptors | buttons |

Rules:

1. Every panel names a catalog command; the renderer resolves the descriptor
   and rejects unknown commands at install time.
2. `refresh_seconds` is the only polling mechanism in the UI, and only for
   `query` commands; invoke commands never poll.
3. Templating is restricted to `{{row.field}}`, `{{page.param}}` and literal
   values; no expressions, no evaluation.
4. `ui.json` is validated when a module is installed or reloaded; an invalid
   document marks the module "page unavailable" with the first error, but does
   not disable the module's commands.
5. A page is shown only when the actor holds at least one of its commands'
   capabilities; otherwise the route is hidden.

### 9.4 Action to command, without exceptions

1. A button press builds the command argument object from the form state,
   validates against the descriptor, and submits it through the API with the
   session cookie.
2. Dangerous commands open the step-up dialog, which sends the password and
   the exact command+arguments to `elevated.issue`, receives a ticket, and
   submits the command with that ticket in the same flow. The password is
   never stored, never kept in React state after the request, and never put in
   localStorage.
3. The UI never writes files, never edits data directories, and never calls
   module code directly; the API is the only path.
4. Errors render from the error code table (7.6) with the command id and a
   "copy diagnostics" action; no stack traces in the UI.

### 9.5 Permission-driven rendering

| Role | UI behaviour |
| --- | --- |
| `owner` | full navigation; owner-only rows visible |
| `admin` | full navigation except owner-only rows (role change, delete account, uninstall, restore, TLS rotation) |
| `agent` | read-only pages plus run submission: may submit run plans (`mailbox.put`, `run.run`) and resume/cancel its own runs; no write buttons for graphs, capsules, accounts, root settings, slots, libraries or settings; a banner states the agent session |
| `anonymous` | login/bootstrap/recovery pages only |

### 9.6 Security requirements for the UI

- Loopback origin only (`127.0.0.1` or the OS local socket); the API sets
  `SameSite=Strict`, `HttpOnly` cookies and validates a CSRF token on every
  mutating request.
- CSP: `default-src 'self'`; no inline scripts; no remote fonts; no third-party
  analytics.
- No secrets in URLs, logs, or DOM attributes; token secrets are shown once in
  a modal with an explicit "I have copied it" gate.
- File pickers return canonical paths; a chosen path is validated against the
  workspace rule (5.4) before it enters a plan.

### 9.7 Current state vs target

| Area | Today | Evidence |
| --- | --- | --- |
| `ui/1` renderer | absent; one hardcoded page switch | `frontend/src/StudioConsole.tsx:41-65`, `frontend/src/studio/shared.tsx:12-38` |
| Ticket dialog | absent; only `window.confirm` (`frontend/src/studio/PlansPage.tsx:120`, `:154`), and no `ticket`/`elevated` call exists anywhere in `frontend/src` | `1.0.0 target` |
| Direct writes | plan, plugin, control APIs write data files directly | `src/web/studio_api.py:488-511`, `:574-608`, `:701-721` |
| Owner identity | `{"role":"owner"}` for any session | `src/web/studio_api.py:773`; `src/web/ui_auth.py:114-116` |
| Password material | a desktop account path stores a plaintext password and has no callers | `src/web/ui_auth.py:149-154` |
| Slot page | absent | no route/component in `frontend/src` |
| Run target | only per-node environment kind `local`/`ssh`; no `remote:<profile>` command target and no target on the capsule page | `frontend/src/ExecutionSettings.tsx:19-21`, `frontend/src/studio/CapsulesPage.tsx:81` |

The shell itself is usable today (React 19 + Vite + Vitest, 135 source files
under `frontend/src`, plus a C# desktop host under `desktop/`); the 1.0.0 work
is to make it generic and command-driven, not to rebuild it.

---

## 10. Install, upgrade, uninstall, backup and restore

### 10.1 Release artifact and manifest

An installer package contains the root release plus an internal manifest
(`release/1`): `{product:"1.0.0", build, protocols:{...},
data_schema:"data/1", files:[{path, sha256, mode}], signature?}`.
Development builds are unsigned and the installer and UI say so; production
builds sign the manifest with the release key and the root refuses a package
whose signature does not verify unless `--allow-unsigned` is passed by an
admin (audited).

### 10.2 Fresh install

1. Choose `<install>` and `<data>` (defaults in 2.1); both are user-writable.
2. Extract the release into `<install>/releases/<build>/`; write
   `current.json` pointing at it; create `bin/operon` launchers.
3. Generate `<secrets>/root/{signing,verify}.key`, `<secrets>/tls/{ca,leaf}.key`,
   the TLS chain, and `root/root.json` with `root_id` and `build`.
4. Create `<data>/root/bootstrap-token` with 32 random bytes (0600, 24 h) and
   print only its path.
5. Start the desktop app, or for a headless install run `host.service install`
   and `host.service start`; otherwise print next steps (including those two
   commands) and exit 0.

Silent mode: `installer --silent --bootstrap-token-out PATH`; exit codes
0 ok, 1 generic, 2 invalid options, 3 directory not writable, 4 port in use.

### 10.3 Upgrade

`root update --check` reads the manifest of a package; `--apply --installer P`:

| Step | Behaviour |
| --- | --- |
| verify | digest and (when signed) signature; refuse mismatch |
| download/stage | copy into `<install>/.staging/<build>/` |
| migrate | back up the data directory to `<data>/backup/pre-<build>/`, apply data migrations within the same schema |
| switch | atomically replace `current.json`; restart the API host |
| rollback | any failure after switch restores the previous `current.json` and the pre-upgrade data backup |
| keep | the previous release directory is kept; older ones are removed |

Rules: build numbers compare numerically; product versions are all `1.0.0`
and never compared; a package with a lower build is refused
(`update_downgrade`); an interrupted update is detected on next start by the
`.staging` marker and offered as rollback (`root update --status`).
Ticket: admin. Two-phase UI: "check" then "apply", each with its own
confirmation.

### 10.4 Uninstall

`root uninstall [--keep-data|--purge-data] [--yes]` (owner, ticket):

1. Stop the API host and every interpreter process tree owned by this root.
2. Remove release directories and launchers under `<install>`; leave
   `<data>` and `<secrets>` untouched by default (`--keep-data`).
3. `--purge-data` deletes `<data>` and `<secrets>` after a second typed
   confirmation; the command refuses while a run is active.
4. The platform uninstaller passes the same flags; it never deletes user data
   silently.

### 10.5 Backup and restore

- `root backup --out DIR`: copies `<data>` with a consistent snapshot (fails
  when a run is active unless `--allow-running`), excludes `<secrets>` by
  default, writes `backup.json` with schema, build, root_id and a digest per
  file; `--verify` re-reads the copy.
- `root restore --from DIR [--adopt-identity]`: requires an empty data
  directory and a matching `data/1` schema; restores files, verifies
  every digest, and starts with a fresh bootstrap token if the account store
  was not included. Root identity is adopted only with `--adopt-identity`;
  otherwise a new `root_id` is minted and all remote profiles must be
  re-established (`remote login`).
- Secrets are never included by default; including them is an explicit
  `--include-secrets` with a warning, and the backup directory then inherits
  the secret permissions.

### 10.6 Current state vs target

| Area | Exists today | Evidence |
| --- | --- | --- |
| Installers | Windows/macOS/Linux packaging and a release script | `installer/`, `scripts/` |
| Update | downloads and executes a caller-supplied installer; no signature | `operon/updates.py:456`, `:552-553` |
| Backup/restore/uninstall | absent as CLI commands | `operon/root_cli.py:570-591` |
| Data migration | no data-schema marker or migration step | `1.0.0 target` |

---

## 11. Remote execution is run-only

Policy status: amended 2026-12-17. This chapter supersedes the earlier
cross-root management design. The short normative boundary is
`docs/design/REMOTE-EXECUTION-MODEL-1.0.0.md`.

### 11.1 One local administrator per root

Each root owns and locally administers its accounts, pools, asset plans,
graphs, capsules, slot installers, libraries, mailboxes and receipts. No
account on one root can enumerate or administer another root's pools, change
its target account, install a slot or library there, or upload an asset plan.
All management pages are scoped to the local root. Choosing a compute target
for a run selects an execution location; it does not change management scope.

### 11.2 The only cross-root operation is compute execution

The initiator alone packs the capsule and transfers the executable request to
the target. The target makes only a bounded compatibility decision, runs the
supplied capsule when it is ready, and returns a receipt. It never exposes its
inventory, asset plans, graphs, capsule pool or files. A missing requirement
is an honest preflight outcome in the receipt, not a request to install or
deploy anything on the target. A local administrator of the target may repair
its own root out of band and then the initiator may retry.

A saved remote profile/sign-in identifies a peer and is local connection
state. `remote.run` is the sole remote-area verb that crosses a root boundary;
the catalog's `remote.add`, `remote.connect`, `remote.list`, `remote.login`,
`remote.use`, `remote.remove` and `remote.show` verbs manage or select those
local profiles/sign-ins. There is no cross-root inventory, plan pool, mailbox
submission, asset-plan completion, or remote install/deploy operation.

### 11.3 One run, native records on each participating root

With an explicit target the initiator validates and preassembles the capsule
for that root. Without one, it may select a ready compatible compute target.
The run and its receipt begin on the initiating root; the executing root keeps
its own native execution record. Both may be linked by the shared
`delegation_id` without relinquishing local ownership or visibility rules.
Receipts are operation logs, not only success markers: denied and unavailable
outcomes cite their actual error code, and missing target requirements remain
visible rather than being repaired implicitly.

The `origin_root_id` in the operation log is caller-flow context bound to the
account and capsule. A remote receiver cannot independently authenticate an
arbitrary origin root ID: this field is not cryptographic proof of origin and
must not be presented as independently authenticated identity.

## 12. Invariants (the model must not violate these)

1. **One catalog.** Every operation is a descriptor; CLI, MCP and UI are
   generated from it and cannot name a command the catalog lacks.
2. **Frozen before execution.** A plan's hash is fixed before any side
   effect; a ticket that names a plan hash cannot be used for another plan.
3. **Arrival executes.** A command runs when it arrives, synchronously; no
   timer loop decides when work happens. The only allowed periodic activity is
   a timer a service installation declares explicitly to run one command such
   as `root.gc`.
4. **A receipt for everything that mutates.** Every mutating invocation ends
   in a receipt with a terminal state; read commands write an audit line;
   silence is a bug.
5. **Account is authority.** Permissions come from the authenticated account
   and its role; no process-wide owner, no ambient authority, no default
   password path.
6. **Human signature for danger.** Account create/reset/delete/role, root
   mode/update/restore/uninstall, slot/library install/uninstall, TLS rotation
   and recovery-reset need a ticket; tickets are single-use and expire ≤10 min
   (see the 2026-12-21 §2.5 amendment for the server-issued ticket exception
   for active root admin/owner MCP sessions).
7. **Pins are promises.** A capsule pins library versions and slot protocols;
   the executing root checks them before receiving bytes.
8. **Interpreters execute operators.** Slots run operators via
   `slot-interpreter/1`; the root process never imports operator code.
9. **Workspace-local assets.** Local references live under
   `workspaces/<account>/`, are never copied, and fail loudly when unavailable
   on a target.
10. **One remote protocol.** Four channels share one handshake, one signature
    scheme and one root identity check; transport choice never changes
    semantics.
11. **Verify, do not assume.** Signatures, digests, fingerprints, schemas and
    root ids are verified; a mismatch fails closed.
12. **Data and secrets are separate.** Backups exclude secrets by default;
    secrets are never logged and never written into `<data>`.
13. **Frozen ids.** A protocol id is never edited in place; a breaking change
    is a new id, and a root refuses data from a schema it does not know.

---

## 13. Management operations (complete matrix)

Legend: O=owner, A=admin, M=agent (read-only), R=anonymous. "Ticket" = an
elevated ticket from `elevated.issue`; "Receipt" = a `receipt/1` row; read
commands return their result and are written to the audit log but do not
create receipts.
Every row is a `1.0.0 target`. The default for every row is **allow** when the
actor holds one of the listed roles and **deny** otherwise; no profile,
module or peer may widen a role, only narrow it. A ticket is always required
where the column says `yes`, even for the owner.

**Amendment 2026-12-21:** an eligible active root admin/owner MCP session
receives the server-issued one-shot ticket described in the §2.5 amendment,
so for that session `ticket` is optional in the served schema even where the
Ticket column says `yes`. All other actors and plan-ticket tools keep the
rule above, including the owner outside that MCP session path.

### 13.1 Accounts, sessions, bootstrap and recovery

| Operation | Catalog id | Roles | Ticket | Receipt |
| --- | --- | --- | --- | --- |
| bootstrap the first owner | `account.bootstrap --token-file` | R, O (unused) | no (one-time token) | yes |
| create account | `account.create NAME --role owner\|admin\|agent` | O | yes | yes |
| disable account | `account.disable NAME` | O | yes | yes |
| enable account | `account.enable NAME` | O | yes | yes |
| reset password to random | `account.reset NAME` | O | yes | yes |
| unlock account | `account.unlock NAME` | O/A | no | yes |
| change own password | `account.password --old --new` | O/A/M | no (password step-up) | yes |
| delete account | `account.delete NAME` | O only | yes | yes |
| set/rotate recovery secret | `account.recover --set --secret-file F` | O/A (or self with old password) | no | yes |
| recover access (consume secret) | `account.recover --secret-file F` | R | rate limited | yes |
| list accounts | `account.list --json` | O | no | read |
| log in | `auth.login` | R | no | yes |
| log out | `auth.logout` | O/A/M | no | yes |
| current session | `auth.profile --json` | O/A/M | no | read |

Rules: password change and recovery revoke every session and remote token of
that account; recovery attempts use the same lockout counter as logins; the
bootstrap token is consumed and deleted in the same transaction that creates
the owner, and the command fails `already_initialized` once any account
exists.

### 13.2 Root

| Operation | Catalog id | Roles | Ticket | Receipt |
| --- | --- | --- | --- | --- |
| status | `root.status [--json]` | O/A/M, anonymous for `public:true` fields | no | read |
| version | `version.version [--json]` | O/A/M, anonymous | no | read |
| mode | `root.mode loopback\|public --confirm-external` | O only | yes | yes |
| audit read/verify | `root.audit [--limit] [--verify] [--bundle]` | O/A | no | read |
| update check | `root.update --check` | O/A | no | read |
| update apply | `root.update --apply --installer P` | O only | yes | yes |
| backup | `root.backup --out DIR [--verify]` | O only | yes | yes |
| restore | `root.restore --from DIR [--adopt-identity]` | O only | yes | yes |
| uninstall (logical) | `root.uninstall [--keep-data\|--purge-data] [--yes]` | O only | yes | yes |
| TLS rotation | `root.tls rotate` | O only | yes | yes |
| garbage-collect artifacts | `root.gc [--retention]` | O/A | no | yes |
| declare/list/remove shared mounts | `root.shared-mount add PATH --name N \| list \| remove NAME` | O/A | yes (whole command) | yes |
| host status | `host.status --json` | O/A/M | no | read |
| host foreground executor | `host.run` | O only | no | yes |
| host service lifecycle | `host.service install\|uninstall\|start\|stop` | O only | yes | yes |
| issue ticket | `elevated.issue` (internal; only via password step-up) | O/A | password | yes |
| list tickets | `elevated.list` | O | no | read |
| revoke ticket | `elevated.revoke TICKET_ID` | O | no | yes |

### 13.3 Remote profiles and sessions

| Operation | Catalog id | Roles | Ticket | Receipt |
| --- | --- | --- | --- | --- |
| add profile | `remote.add NAME --channel C --host H --port P [--fingerprint F]` | O/A | no | yes |
| list profiles | `remote.list --json` | O/A/M | no | read |
| show profile | `remote.show NAME [--fingerprint]` | O/A/M | no | read |
| remove profile | `remote.remove NAME` | O/A | no | yes |
| peer identity handshake | `remote.connect NAME` | O/A | no | yes |
| remote sign-in | `remote.login NAME` (password on stdin) | O/A/M | no | yes |
| switch signed-in remote account | `remote.use NAME --account ACCOUNT` | O/A/M | no | yes |
| run a capsule on the peer | `remote.run NAME --capsule CAPSULE` | O/A/M | no | yes |
| fetch peer receipt | `receipt.show ID [--remote NAME]` | O/A/M | no | read |

Remote sign-in is scoped to the currently signed-in local account: each local account
has its own bucket of peer sessions, and switching accounts on a remote never changes
another local account's active session. Every local role (`O/A/M`) may sign in to or
switch among peer accounts it has authenticated, and use the remote operations its
role already permits. Adding/removing profiles and connecting remain O/A.
The cross-root transport is run-only: it runs a capsule supplied by the
initiating root and never administers the peer or exposes its inventories,
plans, graphs or capsules. The peer is managed only through a local session
(see `docs/design/REMOTE-EXECUTION-MODEL-1.0.0.md`).

### 13.4 Slots

| Operation | Catalog id | Roles | Ticket | Receipt |
| --- | --- | --- | --- | --- |
| list installed | `slot-installer.list --json` | O/A/M | no | read |
| build a slot package | `slot-build.build --source DIR [--out FILE]` | O/A | no | yes |
| install a slot | `slot-installer.install --file F [--replace]` | O/A | yes | yes |
| uninstall a slot | `slot-installer.uninstall NAME VERSION` | O/A | yes | yes |

### 13.5 Libraries and operators

| Operation | Catalog id | Roles | Ticket | Receipt |
| --- | --- | --- | --- | --- |
| list installed | `library-installer.list --json` | O/A/M | no | read |
| build a library | `library-build.build --source DIR [--out FILE]` | O/A | no | yes |
| install a library | `library-installer.install --file F [--replace]` | O/A | yes | yes |
| deploy a library's assets | `library-installer.deploy-assets [--library L] [--version V] [--plan F] [--max-bytes N] [--dry-run] [--allow-unverified]` | O/A | yes | yes |
| uninstall a library | `library-installer.uninstall NAME VERSION` | O/A | yes | yes |
| list operators | `operator.list --library L` | O/A/M | no | read |
| show operator | `operator.show LIB OPERATOR` | O/A/M | no | read |

### 13.6 Assets

| Operation | Catalog id | Roles | Ticket | Receipt |
| --- | --- | --- | --- | --- |
| status | `asset.status --json` | O/A/M | no | read |
| list plans/store | `asset.list [--plans] [--json]` | O/A/M | no | read |
| add to store | `asset.add --file P [--media-type T]` | O/A | no | yes |
| remove blob | `asset.remove SHA256 [--force]` | O/A | yes | yes |
| resolve requirements | `asset.resolve --requirements F \| --capsule ID [--save]` | O/A/M | no | yes |

### 13.7 Graphs and capsules

| Operation | Catalog id | Roles | Ticket | Receipt |
| --- | --- | --- | --- | --- |
| list graphs | `graph.list --json` | O/A/M | no | read |
| save graph | `graph.save --file G` | O/A | no | yes |
| delete graph | `graph.delete GRAPH_ID` | O/A | no | yes |
| build capsule | `capsule.build --graph ID[@REV] [--slot NAME=PROTOCOL]...` | O/A/M | no | yes |
| list capsules | `capsule.list --json` | O/A/M | no | read |
| import capsule | `capsule.import --file F [--with-lock F]` | O/A | no | yes |
| export capsule | `capsule.export ID --out F` | O/A/M | no | yes |
| verify capsule | `capsule.verify ID \| --file F` | O/A/M | no | read |

### 13.8 Runs and receipts

| Operation | Catalog id | Roles | Ticket | Receipt |
| --- | --- | --- | --- | --- |
| run | `run.run --capsule ID --asset-plan ID [--target remote:NAME]` | O/A/M | no | yes |
| resume | `run.resume --run RUN_ID` | O/A/M | no | yes |
| cancel | `run.cancel --run RUN_ID` | O/A/M | no | yes |
| list receipts | `receipt.ls [--json]` | O/A/M | no | read |
| submit a plan | `mailbox.put --file F` | O/A/M (agent: `kind:"run"` only) | no | yes |
| list mailbox | `mailbox.ls [--json]` | O/A/M | no | read |
| show receipt | `receipt.show ID [--remote NAME]` | O/A/M | no | read |
| wait for receipt | `receipt.wait PLAN_ID --timeout S` | O/A/M | no | read |

### 13.9 Modules, environments and MCP tokens

| Operation | Catalog id | Roles | Ticket | Receipt |
| --- | --- | --- | --- | --- |
| list modules | `module.list --json` | O/A/M | no | read |
| list module pages | `module.pages --json` | O/A/M | no | read |
| module help | `module.help MODULE` | O/A/M | no | read |
| module describe | `module.describe MODULE [--json]` | O/A/M | no | read |
| environment status | `env.status --json` | O/A/M | no | read |
| resolve environment lock | `env.resolve --lock FILE [--save]` | O/A/M | no | yes |
| issue MCP token | `mcp-token.issue --account A --scope S --expires 7d` | O/A | no | yes |
| list MCP tokens | `mcp-token.list --json` | O | no | read |
| revoke MCP token | `mcp-token.revoke KEY_ID` | O | no | yes |

Rules that apply to every row: (1) the command id is the same string in the
CLI, the MCP tool name and the UI action; (2) a role without the capability
gets `permission_denied` before any side effect and a receipt is still
written; (3) `agent` never receives a ticket, and any ticket presented by an
agent session is rejected `ticket_scope_mismatch`; (4) every ticket is bound
to the exact plan hash or command+argv hash, expires in ≤10 minutes, and is
consumed exactly once (second use: `ticket_consumed`).

---

## 14. UI action catalog

Columns: Page | Object | Action | Command | Roles | Default. Every row is a
`1.0.0 target`. "Default" records whether the action is allowed by default for
the least-privileged listed role; actions not in this table do not exist in the
UI.

| Page | Object | Action | Command | Roles | Default |
| --- | --- | --- | --- | --- | --- |
| Login | session | sign in | `auth.login` | R | allowed |
| Login | account | bootstrap owner | `account.bootstrap` | R (zero accounts) | allowed once |
| Login | account | recover access | `account.recover` | R | allowed, rate limited |
| Shell | session | sign out | `auth.logout` | O/A/M | allowed |
| Shell | account | change own password | `account.password` | O/A/M | allowed |
| Overview | root | view health | `root.status` | O/A/M | allowed |
| Overview | run | recent runs | `receipt.ls` | O/A/M | allowed |
| Overview | run | run a capsule | `run.run` | O/A/M | allowed |
| Graphs | graph | list | `graph.list` | O/A/M | allowed |
| Graphs | graph | save | `graph.save` | O/A | allowed |
| Graphs | graph | delete | `graph.delete` | O/A | allowed |
| Graphs | capsule | build from graph | `capsule.build` | O/A/M | allowed |
| Capsules | capsule | list | `capsule.list` | O/A/M | allowed |
| Capsules | capsule | build | `capsule.build` | O/A/M | allowed |
| Capsules | capsule | import | `capsule.import` | O/A | allowed |
| Capsules | capsule | export | `capsule.export` | O/A/M | allowed |
| Capsules | capsule | verify | `capsule.verify` | O/A/M | allowed |
| Capsules | capsule | run | `run.run` | O/A/M | allowed |
| Runs | run | list receipts | `receipt.ls` | O/A/M | allowed |
| Runs | receipt | show | `receipt.show` | O/A/M | allowed |
| Runs | run | wait | `receipt.wait` | O/A/M | allowed |
| Runs | run | cancel | `run.cancel` | O/A/M | allowed |
| Runs | run | resume | `run.resume` | O/A/M | allowed |
| Assets | store | status | `asset.status` | O/A/M | allowed |
| Assets | store | add file | `asset.add` | O/A | allowed |
| Assets | store | remove blob | `asset.remove` | O/A | ticket |
| Assets | plan | list | `asset.list` | O/A/M | allowed |
| Assets | plan | resolve requirements | `asset.resolve` | O/A/M | allowed |
| Assets | workspace | pick local reference | `asset.resolve` | O/A | workspace only |
| Slots | slot | list | `slot-installer.list` | O/A/M | allowed |
| Slots | slot | build | `slot-build.build` | O/A | allowed |
| Slots | slot | install | `slot-installer.install` | O/A | ticket |
| Slots | slot | uninstall | `slot-installer.uninstall` | O/A | ticket |
| Libraries | library | list | `library-installer.list` | O/A/M | allowed |
| Libraries | library | build | `library-build.build` | O/A | allowed |
| Libraries | library | install | `library-installer.install` | O/A | ticket |
| Libraries | library | deploy assets | `library-installer.deploy-assets` | O/A | ticket |
| Libraries | library | uninstall | `library-installer.uninstall` | O/A | ticket |
| Libraries | operator | list/show | `operator.list`/`operator.show` | O/A/M | allowed |
| Remote | profile | add | `remote.add` | O/A | allowed |
| Remote | profile | list/show | `remote.list`/`remote.show` | O/A/M | allowed |
| Remote | profile | connect | `remote.connect` | O/A | allowed |
| Remote | profile | sign in | `remote.login` | O/A/M | password dialog |
| Remote | profile | switch account | `remote.use` | O/A/M | allowed |
| Remote | profile | remove | `remote.remove` | O/A | allowed |
| Remote | run | run on peer | `remote.run` | O/A/M | allowed |
| Accounts | account | list | `account.list` | O | allowed |
| Accounts | account | create | `account.create` | O | ticket |
| Accounts | account | disable/enable | `account.disable`/`enable` | O | ticket |
| Accounts | account | reset password | `account.reset` | O | ticket |
| Accounts | account | delete | `account.delete` | O | ticket |
| Accounts | account | unlock | `account.unlock` | O/A | ticket |
| Accounts | account | set recovery | `account.recover --set` | O/A | allowed |
| Tokens | MCP token | issue | `mcp-token.issue` | O/A | allowed |
| Tokens | MCP token | list | `mcp-token.list` | O | allowed |
| Tokens | MCP token | revoke | `mcp-token.revoke` | O | allowed |
| Tokens | ticket | list | `elevated.list` | O | allowed |
| Tokens | ticket | revoke | `elevated.revoke` | O | allowed |
| Root | root | mode | `root.mode` | O | ticket |
| Root | root | update check | `root.update --check` | O/A | allowed |
| Root | root | update apply | `root.update --apply` | O | ticket |
| Root | root | backup | `root.backup` | O | ticket |
| Root | root | restore | `root.restore` | O | ticket |
| Root | root | uninstall | `root.uninstall` | O | ticket |
| Root | root | TLS rotate | `root.tls rotate` | O | ticket |
| Root | root | audit read | `root.audit` | O/A | allowed |
| Logs | audit | verify chain | `root.audit --verify` | O/A | allowed |
| Logs | mailbox | list | `mailbox.ls` | O/A/M | allowed |
| Modules | module | list | `module.list` | O/A/M | allowed |
| Modules | module | describe/help | `module.describe`/`module.help` | O/A/M | allowed |
| Help | diagnostics | bundle | `root.audit --bundle` | O/A | allowed |
| Root | root | garbage collect | `root.gc` | O/A | allowed |
| Root | root | shared mounts | `root.shared-mount` | O/A | ticket |

Rules: (1) any action not in this table does not exist in the UI; a module
page adds rows only through its `ui/1` document, and only for commands it
declares; (2) `agent` sees read rows plus run submission and resume/cancel of
its own runs; other write buttons are absent, not disabled, and a direct
request still returns `permission_denied`; (3)
destructive rows always show a typed confirmation (the object id) in addition
to the ticket; (4) file pickers on `Assets` and `Capsules` return canonical
paths and reject anything outside the workspace rule before building a plan.
---

## 15. Boundary cases and how they end

Every row states what is observed (Detection) and the required outcome
(Handling). No case may panic, hang, partially apply, or leak a secret; the
receipt records the terminal state and the error code.

| # | Situation | Detection | Handling |
| --- | --- | --- | --- |
| X01 | First command runs before any account exists | account store empty, no bootstrap token | commands other than `account.bootstrap` return `not_initialized`; the UI shows the bootstrap paste page |
| X02 | Bootstrap token expired or deleted | token file missing or past `expires_at` | `bootstrap_token_invalid`; the installer can be asked to mint a new one only while the store is empty |
| X03 | Two bootstrap attempts race | first locks the store and consumes the token | second sees `already_initialized`; no account is created twice |
| X04 | Two roots clock differs by more than 5 minutes | `ts` outside ±300 s on a signed request | `clock_skew` with both timestamps; the caller reboots the handshake |
| X05 | Wrong password reaches the lockout threshold | 5 failures in 15 minutes | `account_locked` for 15 minutes; recovery stays rate-limited and audited |
| X06 | Account disabled between plan and execution | session resolves, account status is `disabled` | `account_disabled`; the envelope is archived with a failure receipt and never executed |
| X07 | Deleting an account that owns a running run | run journal references the account | delete is refused `account_busy`; the run must finish or be cancelled first |
| X08 | Restore while a run is active | executor lock and journal present | `restore_blocked` unless `--allow-running`, which truncates the journal explicitly |
| X09 | Uninstall while the API host is running | host PID answers `root status` | `uninstall_blocked`; stop the host first (`root uninstall` does it with `--yes`) |
| X10 | Data directory full or read-only | write probe before mutating | `data_unwritable` before any side effect; the caller may choose another data dir in the installer |
| X11 | Secrets directory world-readable | effective mode not 0700 | the root refuses to start (`secrets_permissions`) and prints the exact `chmod`/ACL fix |
| X12 | A root is cloned (VM copy) so two hosts share `root_id` | peer sees a different public key for the same `root_id` | `root_identity_conflict`; the new host must run `root tls rotate` and re-mint identity |
| X13 | Capsule pins a library version that was uninstalled after the run started | journal step record vs registry | the run stops at that step with `library_missing`, resumes after the library returns |
| X14 | Capsule requires slot protocol 2 while only protocol 1 is installed | preflight on the executing root | `slot_protocol_unavailable` with the missing protocol and the nearest installed version |
| X15 | Capsule document has a schema from a newer epoch | `schema` not `capsule/1` | `schema_invalid`; the capsule is never stored |
| X16 | Graph contains two steps with identical operator and parameters | canonical step ids equal | `graph_invalid` at build time; graphs require unique step ids |
| X17 | A local reference resolves outside the workspace through a symlink | `realpath` after resolution | `asset_path_denied`; nothing is copied or read |
| X18 | A local reference target is moved or deleted before the run | `realpath` missing or digest mismatch | `asset_unavailable_on_target`; the plan is rejected before the first step |
| X19 | A store blob is corrupt | digest read during bind | `asset_digest_mismatch`; the blob is quarantined and the plan refuses to run |
| X20 | The peer root was reinstalled and has a new `root_id` | `GET /api/root-id` differs from the profile | `root_identity_mismatch`; the profile must be re-added (`remote add`) with the new fingerprint |
| X21 | The remote session token is revoked mid-run | 401 on the next request | the run stops with `token_revoked`, the peer receipt records the partial steps, resume requires a new `remote login` |
| X22 | A nonce is replayed | nonce cache hit for that session | `nonce_replay`; the request is not executed; the session is not revoked on the first offense |
| X23 | The CA is rotated while a request is in flight | signature verifies against the old pin | the in-flight request completes against the old leaf; new requests fail `tls_pin_mismatch` until the peer re-pins |
| X24 | ssh channel host key changed | system `ssh` rejects the host key | `ssh_host_key_changed`; the profile is not used until the key is accepted out of band |
| X25 | The VPN interface goes down during a handshake | connect timeout on the bound address | `root_unavailable`; nothing is written on the peer |
| X26 | Cancel races with the step completing | cancellation marker observed after step finish | the run ends `cancelled` with the finished step's artifacts recorded; no rollback of completed artifacts |
| X27 | Cancel arrives while an interpreter writes an artifact | interpreter terminates | partial artifact files are removed by the executor; the receipt lists no artifact for that step |
| X28 | Resume after a same-protocol slot upgrade (1.0.0 → 1.1.0) | journal slot `{name, protocol}` still matches | resume proceeds and records the new slot version in the receipt |
| X29 | Crash between receipt write and envelope archive | orphan envelope in `inbox/` with a receipt in `receipts/` | on start, the executor archives it without re-running; `root status --json` lists it as `recovered` |
| X30 | Audit disk full | audit append fails | the command fails `audit_unwritable` and does not execute; the audit chain is never truncated |
| X31 | MCP bridge stdin closes | EOF on stdin | the bridge exits 0 after releasing its session; no orphan call is executed |
| X32 | MCP token expires between plan and ticket use | token check at submit | `token_expired`; the plan stays in `inbox/` with a failure receipt; the agent must re-issue a token |
| X33 | A ticket for plan A is presented for plan B | ticket claims name plan A's hash | `ticket_plan_mismatch`; the ticket is not consumed, the attempt is audited |
| X34 | `ui.json` is replaced while the page is open | page reload fetches the new document | the new page renders after reload; an invalid document switches to the "page unavailable" panel with the first validation error |
| X35 | A module page references a command the actor lacks | capability check at render and at submit | the row is hidden; a direct submit returns `permission_denied` |
| X36 | Names with spaces, unicode, or long paths | canonical validation on every name | names are trimmed, NFC-normalized, and limited to 1–64 characters; a path is rejected when any component exceeds the platform limit |

---

## 16. Performance budgets

Measured on a mid-range 2020 laptop with a warm start; p95 unless stated.
Budgets are contracts for the tests in Phase C, not aspirations.

| Operation | Budget | Measurement point | Alarm |
| --- | --- | --- | --- |
| `root status --json` | 150 ms | CLI end to end, local | >300 ms for 3 runs |
| local login | 400 ms | password verify + session issue | >800 ms |
| graph save (100 nodes) | 200 ms | API handler, fsync included | >400 ms |
| capsule build (1 000 steps) | 2 s | CLI end to end | >4 s |
| capsule build (10 000 steps) | 20 s | CLI end to end | >40 s |
| asset resolve (100 requirements) | 1 s | API handler | >2 s |
| run preflight | 300 ms | before the first step, warm caches | >600 ms |
| executor per-step overhead | 150 ms | envelope lock + journal + receipt lines, excluding operator time | >300 ms |
| slot interpreter start | 300 ms | spawn to first request on stdio | >600 ms |
| receipt write | 30 ms | fsync included | >60 ms |
| local mailbox round trip | 30 ms | submit to receipt available | >60 ms |
| loopback remote round trip | 5 ms | `root.status` through a loopback profile | >15 ms |
| https handshake to a peer on the LAN | 400 ms | TCP + TLS + handshake | >1 s |
| UI first paint (shell) | 1.5 s | desktop launch to interactive | >3 s |
| UI page switch | 200 ms | click to rendered table (1 000 rows) | >500 ms |
| module page render | 500 ms | `ui/1` document to rendered panels | >1 s |
| audit append | 5 ms | 10 000-entry chain | >15 ms |
| mailbox listing (10 000 envelopes) | 300 ms | API handler | >1 s |
| idle root memory | 200 MB | RSS after 10 minutes idle | >400 MB |
| idle CPU | 0.1 % | 10-minute average, no runs | >1 % |

---

## 17. Compatibility, data and migration

- **Product versions** are all `1.0.0` (`1.0.0.0` where four parts are
  required); comparisons use the integer `build`. No reader may branch on a
  product version string.
- **Protocol ids** (1.2) are frozen for the epoch. A breaking change requires a
  new id, and a root refuses data or peers whose id it does not implement.
- **Data schema** is `data/1` (`data.json`). A root that opens a data
  directory with another schema refuses to start (`data_schema_unsupported`).
- **Pre-1.0.0 data is not migrated.** This epoch is a deliberate break: the
  installer leaves an existing data directory untouched and starts a new one
  beside it; users copy what they need by hand. `root restore` refuses a
  backup whose schema is not `data/1`.
- **Downgrades** are refused by `root update`; rollback inside one apply is
  allowed and restores the prior release plus the pre-upgrade data backup.
- **Runtime floor**: Python 3.10+ inside the bundled runtime, Windows 10+,
  macOS 13+, glibc 2.28+; the bundled interpreter and wheel set are the
  supported combination, a system interpreter is never used for operators.

---

## 18. Open-source plan

- **License**: Apache-2.0 for the application, the SDK, the slot manifest
  schema and the built-in modules; `library/seed/` keeps its existing
  per-operator licenses as declared in each entry.
- **Repository layout** (this repository): `operon/` (root, SDK, built-ins),
  `src/web/` (API host), `frontend/` (React UI), `desktop/` (C# host),
  `library/seed/` (operator library), `installer/`, `tests/`, `docs/`.
- **Contributions**: DCO sign-off, no secrets in history, protocol changes
  require a model-doc change and an ADR, operator additions require a sidecar
  plus a golden test, dependency additions require a license check.
- **Security**: private disclosure address documented in `SECURITY.md`; signed
  release manifests; an SBOM attached to each release; no telemetry by
  default.
- **Not open**: release signing keys, user data, trial licenses.

---

## 19. Language and style

- **Language**: English in code, identifiers, protocol documents, CLI help,
  error strings and this document. The UI ships English strings in this epoch
  and reads translated strings from locale files keyed by catalog id; audits
  may stay in the language they were written in.
- **Names**: catalog ids are lower-case dotted (`slot-installer.install`),
  JSON keys are snake_case, Python identifiers are snake_case, TypeScript
  identifiers are camelCase, file names are lower-case with hyphens except
  Python modules which are snake_case.
- **Values**: dates ISO-8601 UTC with `Z`; digests lower-case hex; byte counts
  are integers; durations are integers in seconds unless a field name says
  otherwise; versions are strings.
- **Errors**: one stable code plus one short English sentence plus optional
  detail; no stack traces, no secrets, no absolute home paths in user-facing
  messages (logs may contain them behind a flag).
- **Documents**: tables over prose, assertions that can be checked, current
  behavior marked with `file:line`, target behavior marked `1.0.0 target`.

---

## Appendix A. Acceptance criteria mapped to this model

The goals document defines AC1–AC22; each row below names where the model
satisfies it and what the test must observe.

| AC | Model sections | Test must observe |
| --- | --- | --- |
| AC1 | 1.1, 1.2, 1.3 | `operon version --json` and every manifest report `1.0.0` and the registry ids |
| AC2 | 2.4, 2.9 | repo-wide grep finds no plaintext recovery value; only the digest path exists |
| AC3 | 2.3, 2.4, 13.1 | fresh data dir: bootstrap, login, second account, disable, enable, reset, delete |
| AC4 | 6.5, 8.1 | CLI: graph → capsule → local run → receipt with console and artifacts |
| AC5 | 3.1–3.6 | install 1.0.0 and 2.0.0 of one slot, force the 2.0.0 path, run both |
| AC6 | 5.2–5.6 | capsule carries requirement ids only; resolve assembles the plan; workspace refs rejected outside |
| AC7 | 11.2–11.6 | loopback and ssh run the same plan; https/vpn share handshake and signature |
| AC8 | 7.5, 13.9 | issue scoped token (7-day default), call, revoke, next call fails, audit line present |
| AC9 | 9.3, 9.4, 14 | every action row in 14 maps to a catalog command; no direct file write |
| AC10 | 2.5, 13 | dangerous ops need a ticket; reuse and wrong-plan tickets are refused |
| AC11 | 8.2–8.6 | receipts complete, cancel terminal, resume only for the same capsule digest |
| AC12 | — (test plan) | E2E suite green, no skipped test without a written reason |
| AC13 | 10.1 | release manifest lists every artifact with sha256 |
| AC14 | — (guide) | novice trial guide covers every operation of every product, step by step |
| AC15 | — (guide) | a reader who never used Operon reaches a first successful run from the guide alone |
| AC16 | 2.1, 13.1 | fresh install writes the bootstrap token once; a second `account bootstrap` fails; UI paste box appears only with zero accounts |
| AC17 | 2.2, 11.4 | `remote add` stores only the session token; the password is absent from every file and receipt; revoke fails with `remote_unauthorized` |
| AC18 | 2.4, 2.9 | recovery uses only the per-account sha256 digest; attempts count against the lockout; audit line and guide entry exist |
| AC19 | 2.5, 13.9 | built-in ticket binds command, argv hash, nonce and expiry; replay, wrong-argv and expired tickets are rejected |
| AC20 | 10.3–10.5, 13.2 | backup → restore → uninstall round trip; `--keep-data` keeps, `--purge-data` removes; reinstall finds the restored data |
| AC21 | 3.6, 4.4, 10.3 | same source tree → byte-identical slot/library packages and digests; `list` shows them; build-number upgrade comparison and in-apply rollback restore the prior release and data backup |
| AC22 | 2.2, 10.2, 13.2 | `host.service install/start/stop/uninstall` headless; CLI first command attaches to the running host; bootstrap completes under the service; stop leaves no orphan |

AC12, AC14 and AC15 are process criteria owned by Phases C–D; AC16–AC22 are
behaviors added by the D19–D27 amendments (AC20–AC22 by the Phase B closure
review); this model only fixes the behavior they test.

## Appendix B. Open conflicts and corrections

| # | Conflict | Handling |
| --- | --- | --- |
| B-01 | `docs/audit/1.0.0/GAPS.md` cites a contract of AC1–AC19 (AC18/AC19 for recovery), but `docs/design/OPERON-1.0.0-GOALS.md` stopped short of that contract | **Resolved.** GOALS now defines AC16–AC22; AC18 covers the recovery digest cited by P0-2 and P0-21, AC20–AC22 cover backup/slot-build/service, and Appendix A maps every row. |
| B-02 | `AGENTS.md` stated “SDK protocol v3”, while this epoch freezes `operator-sdk/1` | **Resolved.** `AGENTS.md` now states `operator-sdk/1`; the freeze is consistent across governance and design documents. |
| B-03 | GAPS P0-2 cites fallback internals at `operon/accounts.py:305-315`, `:911-960`; re-verified anchors are `operon/accounts.py:58` (`FALLBACK_SCHEMA`), `:69` (`FALLBACK_PASSWORD`), `:194` (reserved-password refusal), `:309` (`fallback_dir`), `:427-430` (`_fallback_path`, `_write_fallback`) | Correction recorded; §2.9 cites only the verified anchors. |
| B-04 | GAPS P0-11 says dangerous actions use “only `window.confirm`”; the exact anchors are `frontend/src/studio/PlansPage.tsx:120`, `:154` and no `ticket`/`elevated` call exists anywhere in `frontend/src` | Correction recorded in §9.7. |
| B-05 | GAPS P0-6 cites `frontend/src/ExecutionSettings.tsx:19-21` as evidence that runs lack a target, but that file shows a per-node `local`/`ssh` environment selector; the accurate gaps are no `remote:<profile>` command target and no target on `frontend/src/studio/CapsulesPage.tsx:81` | Correction recorded in §9.7. |
| B-06 | The audits are written in Chinese while this model doc is English | Accepted by scope: audits remain as authored; this document and all future protocol docs are English. |
| B-07 | The repository still contains previous-epoch literals in code (`operon/version.py`, `operon/root_remote.py`) and the previous model document | Intentional at this phase; Phase C removes them. This doc mentions the previous document once, in the opening note. |
| `library-installer fetch-assets [--library L] [--version V] [--plan F] [--dest D] [--concurrency N] [--no-resume] [--only ID] [--max-entries N] [--dry-run]` | download every file an asset plan declares (library plans list files, not mirrors): `.part` resume, state file `<dest>/.fetch-state.json`, per-file digest, source rotation on failure, disk guard |
| `library-installer verify-assets [--library L] [--version V] [--plan F] [--dest D] [--digest-limit N]` | check every fetched file against the plan offline: `ok`, `missing`, `size_mismatch`, `digest_mismatch` when a sha256 is declared, `no_source` for entries without a source; hashes at most N declared digests (all when omitted) |
| `library-installer fetch-status [--library L] [--version V] [--plan F] [--dest D]` | offline summary of a fetch loop: `<dest>/.fetch-state.json` gives files done/partial/failed, bytes on disk, plan-declared total and remaining bytes; progress samples yield `bytes_per_second` and `eta_seconds` |
