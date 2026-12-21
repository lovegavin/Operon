# Operon 1.0.0 — Trial Guide

This guide walks a first-time user through Operon. Local sections describe the
local workflow. Earlier drafts called every step exercised by the legacy
55-check script; that claim is historical and is not a build102 test or
acceptance result. Candidate-specific checks are recorded in the release
notes.

> **Remote-execution amendment (2026-12-17).** The user's run-only remote
> policy supersedes the earlier cross-root management model. Each root is
> administered only by its own accounts; `remote.run` asks a peer to execute a
> capsule supplied by the initiator. Section 11 describes that boundary.
> Target inventories, asset plans, mailboxes, installs and deployments are
> not cross-root operations.

> Read this top to bottom once. Each section starts from "you are here" and
> tells you exactly what to type. If a command prints an error, jump to
> section 14 (Troubleshooting).

## 0. What you are running

Operon is a local root: one directory that holds accounts, receipts, installed
slots and libraries, and the settings that describe this machine. A fresh
directory is empty. Nothing runs until you create the first account in
section 2.

Two ways to invoke the same CLI:

- from a source checkout: `python -m operon.root_cli --root <ROOT> <noun> <verb>`
- from an installed build: `operon --root <ROOT> <noun> <verb>`

Both are interchangeable. The rest of this guide writes `operon ...` and
assumes you have set a short alias or use the module form.

## 1. Before you start

Both release installers bundle their own Python runtime (CPython 3.12): nothing
else has to be installed. The Linux x86_64 runtime requires glibc 2.17 or
newer (verified on CentOS 7.5; the build-76 runtime needed glibc 2.38). On Windows run the Setup executable, pick an install
folder (default `C:\\Operon`), and wait for `[setup] installed <folder>`. On
Linux extract `operon-1.0.0-<build>-linux-x86_64.tar.gz` and run
`operon-<build>/install.sh <install folder>` (the default is `/opt/operon`);
in a terminal it asks for the first administrator account.

You need:

1. Python 3.11 or newer (`python --version`) only when running from a source
   checkout; installed releases use their bundled runtime (the Linux tar no
   longer needs a system `python3`).
2. One terminal (PowerShell or Windows Terminal on Windows).
3. A directory to be the root. Examples use `C:\Operon` on Windows and
   `~/operon` elsewhere. Do not reuse one root for two machines.

### Installing a build instead of using the checkout

When you have a release archive (`operon-1.0.0-<build>.zip`), install it with the
installer from a source checkout instead of running from source:

```bash
python scripts/install_server.py install --source operon-1.0.0-<build>.zip --studio studio-1.0.0-<build>.zip --install-root <install> --data-root <ROOT> --bootstrap-token-out <ROOT>/bootstrap.token
python scripts/install_server.py status --install-root <install>
```

`--studio` is optional: it verifies the Studio bundle, extracts it to
`<install>/studio/` and writes `<install>/studio.json` (`studio-install/1`);
`status` then reports the Studio build. Serve that directory with any static
server as a read-only shell.

The installer keeps every build under `<install>/releases/<build>` and points
`<install>/current.json` at the active one. `update`, `rollback`, `uninstall`
and `list` are the other installer commands. After installation use the
generated launcher, which resolves `current.json` and works from any directory:

```bat
<install>\bin\operon.cmd --root <ROOT> root status --json
```

On Windows the launcher is `<install>\bin\operon.cmd`; on Linux it is
`<install>/bin/operon`. Both prefer the bundled `<install>/python`
runtime (the POSIX launcher falls back to system `python3` only if that
runtime is absent). The launcher
reads `<install>/current.json`, puts `<install>/releases/<build>` on the import
path and exports `OPERON_ROOT`/`OPERON_DATA`/`OPERON_SECRETS`, so you can also
run it with no options at all. Continue with section 2 — the steps are
identical.

`--root` is optional. When omitted, the CLI uses `OPERON_ROOT`, then
`~/.operon` (Windows: `%USERPROFILE%\.operon`). Pick one root and pass it
explicitly while you learn.

Rules that keep you out of trouble:

- Never copy `<ROOT>\secrets`. Sessions, tickets and MCP tokens are signed
  with the key in that directory; a copied secrets directory is a copied
  identity.
- Backups never include `secrets`, so a restored root asks you to sign in
  again (section 10).

## 2. First start, step by step

### 2.1 Create the root

```bat
mkdir C:\\Operon
operon --root C:\\Operon root status --json
```

Expected: JSON with `"version": "1.0.0"` and a `build` integer.

Check the product identity as well. This command needs no session and is the
first thing to paste into a bug report:

```bat
operon version --json
```

Expected keys: `product` (`1.0.0`), `build` (integer, `0` in a source
checkout), `protocols` (18 ids, all `1`) and `data_schema` (`data/1`).

### 2.2 Mint a bootstrap token

> The Windows setup package (build 63 and later) creates the owner account
> itself: it asks for the administrator id and a password you choose, and
> removes the bootstrap token. Use 2.2-2.3 only for a manual or source
> install, or when you want to add another account.

For a manual install the first account can only be created with a one-shot
bootstrap token. The token is written to a file, valid for 24 hours, and
deleted after use.

```bat
operon --root C:\\Operon account bootstrap-token --token-file C:\\Operon\\bootstrap.token
```

Expected: `bootstrap token written to ...`.

### 2.3 Create the owner account

```bat
operon --root C:\\Operon account bootstrap --user admin --token-file C:\\Operon\\bootstrap.token
```

Expected on stdout:

```text
Created administrator account 'admin'.
One-time password: <PASSWORD>
Recovery secret: <REC-1>
```

Write both down. The password is printed once; the recovery secret is the only
way back in if the password is lost. The token file is consumed. With `--json`
the same information arrives as JSON on stdout and the password line moves to
stderr; other accounts created later use the same shape.

### 2.4 Sign in

```bat
operon --root C:\\Operon login --user admin --password-stdin
```

Paste the password, press Enter. Expected: `signed in as 'admin' (owner)`.

### 2.5 Confirm

```bat
operon --root C:\\Operon auth profile --json
operon --root C:\\Operon root status --json
```

You are now the owner of this root. Every following section assumes this
session.

### Studio UI (v0)

The trial build also ships a small Studio web shell (protocol `ui/1`) that uses
the same command catalog and the same CLI bridge as the MCP server. Serve it
from the install directory:

```bat
python scripts/host_http.py --root C:\Operon --port 8765
```

Open `http://127.0.0.1:8765/`, sign in with the same account (the login form
offers the one-time password from section 2.3; a root that has no accounts yet
shows the bootstrap hint), then use **Catalog** to fill argument forms, run
commands and inspect receipts. Tokens live in `sessionStorage` only. When this Studio is served by the running host process, the host row reports that process as running with its PID and start time instead of warning that no host service is running.

In **My** (`我的`), an account whose role may issue tokens gets the raw token once from a successful issue. After a successful issue Studio shows a copyable Streamable HTTP client configuration for `mcpServers.operon` (`type: "http"`, the current `/mcp` endpoint, and an `Authorization: Bearer` header) with a copy button. The token list only identifies tokens; it does not show their raw values. Treat the configuration as a bearer credential: copy it to a trusted local client file and do not paste it into shared logs or screenshots. In build100 and later, a successful UI revocation hides and clears this one-time configuration and disables its copy button before the token list refreshes. A failed revocation is not presented as success.

## 3. Accounts

Roles: `owner` (exactly one), `admin`, `agent`. Only the owner may create,
reset, disable, delete or unlock accounts, and only with a ticket (section 4).

| Step | Command |
| --- | --- |
| list | `operon --root <ROOT> account list` |
| create | `account create <NAME> --role agent` (owner + ticket) |
| change own password | `account password --old --new` (prompts) |
| reset someone's password | `account reset <NAME>` (owner + ticket; prints one-time password) |
| disable / enable | `account disable <NAME>` / `account enable <NAME>` (owner + ticket) |
| delete | `account delete <NAME>` (owner + ticket) |
| unlock after 5 failures | `account unlock <NAME>` (owner + ticket) |
| recover | `account recover <NAME> --secret-file <FILE> --set` (rate limited) |

Agents are read-only for the root; they can submit plans to the mailbox (section
8). An agent cannot install slots or libraries.

## 4. Tickets

Dangerous commands require a one-shot ticket bound to one command. The ticket
is valid for 10 minutes, is bound to the command id, and cannot be reused.

```bat
operon --root C:\Operon elevated issue --purpose account.create --password-stdin
```

Copy the printed token and pass it as `--ticket` in the same command:

```bat
operon --root C:\Operon account create bob --role agent --ticket <TOKEN>
```

Tickets are needed for: `account.create/delete/disable/enable/reset/unlock`,
`slot-installer.install/uninstall`, `library-installer.install/uninstall`,
`root.mode`, `root.backup`, `root.restore`, `root.uninstall`,
`root.shared-mount`, `root.tls`. `mailbox.put` accepts an optional plan ticket.
Everything else does not accept a ticket (`ticket_not_required`).

## 5. Slots

A slot is an independently installed interpreter package that runs one or more
operators. A capsule never carries a slot; it declares requirements and the
executing root resolves them (section 13).

### 5.1 Build a slot package

Prepare a directory with `slot-manifest.json` and `payload/`:

```json
{"schema": "slot-manifest/1", "name": "align", "version": "1.0.0",
 "protocol": 1, "sdk": {"required": "operator-sdk/1"},
 "entry": {"command": ["python", "-m", "align_slot"], "mode": "stdio"},
 "capabilities": ["run"], "stateful": false,
 "limits": {"max_seconds": 60, "max_memory_mb": 256, "max_output_mb": 8}}
```

```bat
operon --root C:\Operon slot-build build --source C:\slots\align --out C:\slots\dist
```

### 5.2 Install, list, uninstall

```bat
operon --root C:\Operon elevated issue --purpose slot-installer.install --password-stdin
operon --root C:\Operon slot-installer install --file C:\slots\dist\align-1.0.0.opslot --ticket <TOKEN>
operon --root C:\Operon slot-installer list
operon --root C:\Operon slot-installer uninstall align 1.0.0 --ticket <TOKEN>
```

A slot that can host any operator declares `"capabilities": ["*"]` together
with an `"adapter"` module path; otherwise list the operator ids it hosts.

A slot version stays installed until you remove it; multiple versions coexist.
Uninstall refuses while a run journal references the slot (`slot_in_use`)
unless forced.

## 6. Libraries

A library is a separately installed operator package with an `operator-sdk/1`
manifest. It never executes inside the root; capsules pin `(library, version)`.

```bat
operon --root C:\Operon library-build build --source C:\libs\count --out C:\libs\dist
operon --root C:\Operon elevated issue --purpose library-installer.install --password-stdin
operon --root C:\Operon library-installer install --file C:\libs\dist\<wheel>.whl --ticket <TOKEN>
operon --root C:\Operon library-installer list
operon --root C:\Operon operator list
```

Uninstall with `library-installer uninstall <NAME> <VERSION> --ticket <TOKEN>`.
While a capsule (or a run journal) still references the library the
command is refused with `library_in_use`; delete or rebuild the capsule
first, then uninstall.
The seed library in the source tree now ships `library/seed/library.json`
(1079 operators); turn it into a wheel with
`library-build build --source library/seed --out <dir>`.

### 6.1 Deploying a library's asset plan (optional)

A library may ship an `asset-plan/1` (`library/seed/asset-plan.json`). After a
zero-install, materialise its assets into the store:

```bat
operon --root C:\Operon login --user admin --password-stdin
for /f "usebackq delims=" %T in (`operon --root C:\Operon --json elevated issue --purpose library-installer.deploy-assets --password-stdin ^| python -c "import json,sys;print(json.load(sys.stdin)['token'])"`) do set TICKET=%T
operon --root C:\Operon --ticket %TICKET% library-installer deploy-assets --library operon-seed
operon --root C:\Operon --json --ticket %TICKET% library-installer deploy-assets --library operon-seed --dry-run
```

Each plan entry only needs one or more download sources: `sha256` and `size`
are optional. The command probes every source and downloads from the first
reachable one (fastest first, falling back to the rest); the digest actually
received is recorded per entry in `installed[].sha256`. `--budget-bytes` limits
the total download of one invocation (entries with declared sizes go first);
`--dry-run` resolves sources and sizes without writing anything. A store copy
that was recorded rather than verified is reported as `unverified: true`.

In Studio, open **Assets**, pick the installed library, choose the mode and an
optional budget, then **Deploy assets**. Studio asks for your password once
(the command needs a ticket), runs the same `library-installer.deploy-assets`,
and prints the result document. The Dry run checkbox resolves sources without
downloading anything.

### 6.2 Downloading every file a library declares (optional)

Library asset plans list the files an operator needs (`kind: resource`,
425 GiB for the shipped seed plan).  The remote plan is refreshed weekly and
the files are fetched with resume support:

```powershell
operon --json library-installer fetch-assets --dry-run
operon library-installer fetch-assets --dest D:\OperonAssets --concurrency 8
```

`--dry-run` prints the pending file count and byte total.  The state file
`<dest>/.fetch-state.json` makes the command restartable: completed files are
skipped, interrupted `.part` files resume with a Range request, and a failing
source falls back to the next URL the plan lists for that file.  Re-running the
same command after an interruption continues where it stopped.  Mirror the
directory to a second disk if you need a backup.

## 7. Graphs and capsules

A graph is a JSON document you keep in your workspace. The shape below is the
trial minimal example; it saves and lists cleanly:

A real graph references operators from an installed library. After section 6
installed the seed library wheel, this document saves cleanly (nodes are
objects: `operator.library {name, version}` plus the namespaced operator id in
`operator.operator`, and parameters are validated against the operator's
schema at save time):

```json
{"graph_id": "demo",
 "nodes": [{"id": "n1",
            "operator": {"library": {"name": "operon-seed", "version": "1.0.0"},
                         "operator": "operon-seed.agglomerative"},
            "params": {}}],
 "edges": []}
```

Save it and list what you have:

```bat
operon --root C:\Operon graph save --file C:\work\graph.json
operon --root C:\Operon graph list
```

`graph` and `capsule` are module families: they return one JSON envelope with
`plan_id`, actor, `receipt.status` and the command result under
`receipt.detail`. Add `--json` and read `receipt.detail.graphs` (for
`graph list`) or `receipt.detail.path` (for `capsule build`).

Building a capsule also pins a slot for every step: pass
`capsule build --graph demo --slot <NAME>=<PROTOCOL>` (the slot from section 5,
for example `--slot align=1`), or declare `runtime.slot` in the operator's
library entry. A graph with no operator nodes still builds a zero-step capsule
(`cap1_<sha256>.json`) — useful as a smoke test, but it does nothing. The
1.0.0 `graph save/list/delete` and
`capsule build/list/verify/import/export` commands implement `graph/1` and
`capsule/1` (see `docs/design/OPERON-MODEL-1.0.0.md` section 6).

### 7.3 Editing a graph on the canvas

Studio's **Canvas** page is a node editor: operators from the installed library
are listed in the palette, dragging (or clicking) one adds a node, the orange
output port starts an edge and a blue input port ends it. Selecting a node opens
its parameter inspector; values are edited as JSON and validated against the
operator schema when you save. **Save revision** asks for a ticket, uploads the
document through `/api/plans` and calls `graph.save`, so every edit becomes an
immutable `graph/1` revision with a `graph_sha256`. **Open saved** loads the
latest revision of the graph named in the toolbar.

The canvas no longer exposes a slot chooser or slot version. The builder automatically pins a slot from the operator runtime declaration or an installed binding when the graph has no saved node slot; saved legacy graph-node slot fields are still accepted and honored. The collapsed **Advanced JSON** disclosure contains all node parameters and can be expanded to edit them directly.

The **Graphs** page keeps the raw JSON view for documents copied from a file.

## 8. Mailbox, receipts and audit

The mailbox is how work enters the local root. Every mutating command writes a
receipt. A mailbox and all its records belong to this root; a peer root is
never given mailbox access by a cross-root run.

```bat
operon --root C:\Operon mailbox put --file C:\work\install-plan.json
operon --root C:\Operon mailbox ls
operon --root C:\Operon receipt ls --json
operon --root C:\Operon receipt show <RECEIPT_ID> --json
operon --root C:\Operon root audit --limit 20 --json
```

`--module`, `--version` and `--kind` are optional: the mailbox derives
them from the plan document's `plan_type` (for example `slot-install`);
pass them only to override. `host run --once` drains one pending plan (section 9). Receipts record the
command, actor, origin, status and console digest; nothing is stored in the
plan that points at your secrets.

## 9. Running the host loop

```bat
operon --root C:\Operon host status --json
operon --root C:\Operon host run --once
operon --root C:\Operon host service install --ticket <TOKEN>
operon --root C:\Operon host service start
```

`host run` without `--once` keeps draining until stopped. `host service
install` registers a per-user service (Windows scheduled task / launchd agent /
systemd user unit); no administrator rights are required.

## 10. Audit, backup, restore, uninstall

```bat
operon --root C:\Operon root audit --limit 50 --verify --json
operon --root C:\Operon root audit --bundle C:\work\audit-bundle.zip
operon --root C:\Operon elevated issue --purpose root.backup --password-stdin
operon --root C:\Operon root backup --out C:\backup --verify --ticket <TOKEN>
operon --root <NEW_ROOT> root restore --from C:\backup
operon --root <NEW_ROOT> login --user admin --password-stdin
operon --root C:\Operon elevated issue --purpose root.uninstall --password-stdin
operon --root C:\Operon root uninstall --yes --keep-data --ticket <TOKEN>
```

`root audit --verify` checks the audit chain. `backup` never copies `secrets`
and refuses a live root unless `--allow-running`. `restore` requires an empty
target root, clears signed-session state that cannot be re-established, and
reports `sessions_cleared`; sign in again afterwards. `uninstall --keep-data`
leaves `<ROOT>\data` in place; `--purge-data` removes it.

The platform installers also ship a root-administrator-gated uninstaller.
Windows: `Operon-uninstall.exe` (dialog, or `--silent --username NAME
--password-stdin`). Linux: `<ROOT>/uninstall.sh`, or the top-level archive
wrapper `uninstall.sh <ROOT>`; both accept `--yes --username NAME
--password-stdin`. A missing login is rejected and the password is verified
against a root `owner`/`admin` account before anything is removed. The
direct `install_server.py uninstall` path enforces the same check. Program
files and the uninstaller are removed; `data/` is kept.

## 11. Remote execution is run-only

A root is administered only by its own accounts. Signing in to a saved peer
profile is local connection state for compute execution; it does not let that
account read or change the peer's accounts, pools or configuration.

```bat
operon --root C:\Operon-a remote add --name peer --channel loopback ^
  --exec "python -m operon.root_cli --root C:\Operon-b __remote-exec" ^
  --remote-root C:\Operon-b --account analyst
operon --root C:\Operon-a remote login peer --password-stdin
operon --root C:\Operon-a remote connect peer
operon --root C:\Operon-a remote run --name peer --capsule <CAPSULE>
```

The initiating root alone packs and uploads the capsule. The target root runs
that supplied capsule when compatible and returns an honest receipt. It never
exposes its inventories, asset plans, graphs or capsule pool. Missing target
requirements are shown in the receipt; only a local administrator of the
target root may repair them before a retry. There is no remote installer,
asset-plan upload/completion, remote inventory query or cross-root mailbox
submission. See `docs/design/REMOTE-EXECUTION-MODEL-1.0.0.md`.

## 12. MCP access

MCP tokens are scoped, signed, revocable, and never stored in plans. The MCP tool list is the same command catalog as Studio and is filtered per effective token by account role, scope, active status, expiry and revocation; no hard-coded MCP-only exception list exists. A role-permitted account can issue tokens, and owner-scoped accounts can list and revoke them via MCP.

`mcp-token issue --json` returns both the one-time bearer key and a copyable `mcp_config` object for `mcpServers.operon` (Streamable HTTP URL plus `Authorization: Bearer <key>`). The config is also shown in Studio after issuing a token; it is not retained in the token list.

```bat
operon --root C:\Operon mcp-token issue --account admin --scope "root.*" --expires 7d --json
operon --root C:\Operon mcp-token list --json
operon --root C:\Operon mcp-token revoke <KEY_ID>
```

Start the MCP server with `python -m operon.mcp_server --root C:\Operon` (stdio)
and give your client the token from `mcp-token issue`. Each tool call runs the
same CLI bridge as a human command, so permissions and receipts are unchanged.
Ticket handling has one narrow admin exception: for an active root admin or
owner MCP session, a write tool whose ticket mode is `command` (except the
read-only `root.update` check) receives a fresh server-issued one-shot ticket
after token, scope, role and argument validation. In that admin/owner tool view
`ticket` is optional, and a ticket the client supplies is ignored and left
unconsumed; the server-issued ticket is never returned or logged, and the audit
records `authorization: "mcp_admin_session"` plus `ticket_id`. Each call gets
its own ticket. Non-admin MCP sessions, `ticket: "none"` tools, plan-ticket
tools such as `mailbox.put` (also for admin/owner), and read-only `root.update`
checks are unchanged: an agent calling a dangerous tool still receives
`ticket_required` until it passes a human-minted ticket.

### 12.1 One process for Studio and MCP

```bat
operon --root C:\Operon host serve --port 8765 --mcp-token <key>
```

One process serves the Studio shell at `http://127.0.0.1:8765/`, the HTTP API
under `/api`, and the MCP endpoint at `/mcp` (Streamable HTTP). Use the `key`
field that `mcp-token issue --json` prints. Requests to `/mcp` without
`Authorization: Bearer <key>` are rejected with `401 mcp_token_required`; point
a Streamable HTTP MCP client at `http://127.0.0.1:8765/mcp` instead of starting
a stdio bridge.

In Studio, sign in as an account that can manage tokens and open **My** (`我的`). After a successful issue, copy the displayed client configuration, for example `{"mcpServers":{"operon":{"type":"http","url":"http://127.0.0.1:8765/mcp","headers":{"Authorization":"Bearer <token>"}}}}`. The raw token is returned only by that issue response and is not shown in the token list. The config card starts with `复制配置` / `Copy config` and reports `已复制` / `Copied` after copying.

## 13. Concepts in one page

- **Root**: one directory, one owner, one secrets key. `--root` selects it.
- **Slot**: installed interpreter package, versioned, `slot-manifest/1`.
- **Library**: installed operator package, versioned, `operator-sdk/1`.
- **Graph**: a workspace JSON document; saved through the catalog.
- **Capsule**: frozen requirements referencing graph, slots, libraries,
  assets. It never bundles a library or a slot.
- **Plan**: one command document submitted to the mailbox.
- **Receipt**: what happened, appended to `data/receipts`.
- **Ticket**: one-shot permission for one dangerous command, normally human-signed; eligible active root admin/owner MCP sessions receive server-issued tickets for `command`-mode writes (section 12).
- **Receipts/audit**: `data/receipts` and `data/audit/audit.jsonl`.

Files you will see under the root:

```text
<ROOT>\data\accounts\accounts.json     accounts (hashed secrets)
<ROOT>\data\accounts\sessions.json     signed sessions
<ROOT>\data\audit\audit.jsonl          append-only audit chain
<ROOT>\data\receipts\                 receipts per command
<ROOT>\data\root\bootstrap-token       one-shot token (deleted on use)
<ROOT>\secrets\session.key             signing key, never copied
<ROOT>\slots\<name>\<version>\         installed slots
<ROOT>\libraries\<name>\<version>\     installed libraries
```

## 14. Troubleshooting

| What you see | What it means | What to do |
| --- | --- | --- |
| `already_initialized` | accounts exist; bootstrap token refused | sign in instead (section 2.4) |
| `bootstrap_token_invalid` | token expired, used, or wrong root | mint a new token (2.2) |
| `not_logged_in` | no valid session | `login --user ... --password-stdin` |
| `invalid_token` | session signed by another key | sign in again |
| `ticket_required` | command needs a one-shot ticket | mint with `elevated issue` (4) |
| `ticket_consumed` / `ticket_expired` | ticket already used or older than 10 min | mint a fresh ticket |
| `ticket_binding_mismatch` | ticket was minted for another command | mint for the exact command id |
| `forbidden` | role is not allowed | use owner/admin account, or ask owner |
| `password_reserved` | password equals the internal reserved value | pick another password |
| `slot_manifest_invalid` | `slot-manifest.json` failed validation | fix the named field |
| `library_manifest_invalid` | `library.json` failed validation | fix the named field |
| `slot_in_use` | a run journal references the slot | finish/delete the run or pass force |
| `remote_session_invalid` | peer rejected the stored sign-in | `remote login <NAME>` again |
| `restore_target_not_empty` | restore target already has data | use a new root |
| `host_service_install_failed` | OS refused service registration | check the printed stderr (group policy) |

When in doubt, `operon <noun> <verb> --help` prints the exact flags, and
`root audit` shows what happened in order.

## 15. Security notes

- The one-time password and recovery secret are printed once. Store them in
  your password manager, not in a file next to the root.
- Tickets and MCP tokens are bearer credentials. Do not paste them into shared
  logs. They are short-lived and revocable.
- `secrets\session.key` is the root identity. Back it up separately if you
  insist on keeping sessions across machines; the supported path is to sign in
  again.
- Running the root as a different OS user is the isolation boundary. Do not
  share one root directory between OS users.

## 16. Build92 scope notes

- The earlier cross-root management design (peer inventories and asset-plan
  pools, remote mailbox/install/deploy work, and the former HTTP/VPN channel
  plan) is withdrawn. The active remote boundary is run-only; see section 11
  and `docs/design/REMOTE-EXECUTION-MODEL-1.0.0.md`.
- The desktop shell (`desktop/`, `installer/`) remains legacy and is not part
  of the Studio product. Studio ships as the separately packaged ui/1 web
  shell.
- This guide describes the local workflow and the run-only boundary. It does
  not claim browser, remote E2E, recording or video acceptance; the release
  notes record the candidate checks that actually ran.

### 6.3 Finding and selecting download sources

If a plan has no source, `library-installer search` looks one up in registries you
configure in `<root>/data/asset-registries.json` (`asset-registries/1`):

```json
{
  "schema": "asset-registries/1",
  "registries": [
    {"name": "lab-files", "manifest_url": "https://example.org/manifest.json",
     "base_url": "https://example.org/files"}
  ]
}
```

Each registry manifest is JSON with an `artifacts` array
(`{id, version, platform, url, size_bytes?, sha256?}`; relative `url` is joined
with `base_url`). The command is read-only:

```
operon --json library-installer search --query pfam --limit 5
operon --json library-installer search --id pfam --platform linux
```

`results[]` carries `registry, id, version, platform, url, size_bytes, sha256`
(unknown fields stay `null`); a registry that cannot be reached appears as
`{"registry": "...", "error": "..."}` and does not hide the others. Copy the
`url` you want into the plan entry's `sources`, then fetch and deploy as in 6.1/6.2.
