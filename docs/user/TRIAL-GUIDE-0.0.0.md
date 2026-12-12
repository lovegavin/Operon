# Operon 0.0.0 — Trial Guide

This guide walks a first-time user through everything that works in the
0.0.0 build. Every step below is exercised by `scripts/e2e_0_0_0.py`
(55 checks) on Windows; macOS and Linux use the same commands.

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

You need:

1. Python 3.10 or newer (`python --version`).
2. One terminal (PowerShell or Windows Terminal on Windows).
3. A directory to be the root. Examples use `C:\Operon` on Windows and
   `~/operon` elsewhere. Do not reuse one root for two machines.

### Installing a build instead of using the checkout

When you have a release archive (`operon-0.0.0-<build>.zip`), install it with the
installer from a source checkout instead of running from source:

```bash
python scripts/install_server.py install --source operon-0.0.0-<build>.zip --studio studio-0.0.0-<build>.zip --install-root <install> --data-root <ROOT> --bootstrap-token-out <ROOT>/bootstrap.token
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

On Windows the launcher is `<install>\bin\operon.cmd` (the POSIX `bin/operon`
wrapper needs `python3`, which is not the Windows interpreter). The launcher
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

Expected: JSON with `"version": "0.0.0"` and a `build` integer.

Check the product identity as well. This command needs no session and is the
first thing to paste into a bug report:

```bat
operon version --json
```

Expected keys: `product` (`0.0.0`), `build` (integer, `0` in a source
checkout), `protocols` (18 ids, all `1`) and `data_schema` (`data/1`).

### 2.2 Mint a bootstrap token

The first account can only be created with a one-shot bootstrap token. The
token is written to a file, valid for 24 hours, and deleted after use.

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
commands and inspect receipts. Tokens live in `sessionStorage` only.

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
            "operator": {"library": {"name": "operon-seed", "version": "0.0.0"},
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
0.0.0 `graph save/list/delete` and
`capsule build/list/verify/import/export` commands implement `graph/1` and
`capsule/1` (see `docs/design/OPERON-MODEL-0.0.0.md` section 6).

## 8. Mailbox, receipts and audit

The mailbox is how work enters the root. Every mutating command writes a
receipt; the mailbox carries plans submitted by agents and remote roots.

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

## 11. Remote roots

Two roots can talk over a loopback channel (useful for trying remote flows on
one machine) or SSH. The client root signs in on the peer with the peer account
password and stores a revocable remote session token.

```bat
operon --root C:\Operon-a account bootstrap-token --token-file C:\Operon-b\bootstrap.token
operon --root C:\Operon-a account bootstrap --user admin --token-file C:\Operon-b\bootstrap.token
operon --root C:\Operon-a remote add --name peer --channel loopback ^
  --exec "python -m operon.root_cli --root C:\Operon-b __remote-exec" ^
  --remote-root C:\Operon-b --account admin
operon --root C:\Operon-a remote login peer --password-stdin
operon --root C:\Operon-a remote connect peer
operon --root C:\Operon-a mailbox put --remote peer --module slot-installer --version 1 --kind slot-install --file C:\work\install-plan.json
```

For SSH use `--channel ssh --ssh-host HOST --ssh-user USER [--identity FILE]`.
HTTP and VPN channels are Phase D (section 16).

## 12. MCP access

MCP tokens are scoped, signed, revocable, and never stored in plans.

```bat
operon --root C:\Operon mcp-token issue --account admin --scope "root.*" --expires 7d --json
operon --root C:\Operon mcp-token list --json
operon --root C:\Operon mcp-token revoke <KEY_ID>
```

Start the MCP server with `python -m operon.mcp_server --root C:\Operon` (stdio)
and give your client the token from `mcp-token issue`. Each tool call runs the
same CLI bridge as a human command, so permissions, receipts and tickets apply
unchanged. Dangerous tools return `ticket_required` until you pass the ticket
that a human minted.

## 13. Concepts in one page

- **Root**: one directory, one owner, one secrets key. `--root` selects it.
- **Slot**: installed interpreter package, versioned, `slot-manifest/1`.
- **Library**: installed operator package, versioned, `operator-sdk/1`.
- **Graph**: a workspace JSON document; saved through the catalog.
- **Capsule**: frozen requirements referencing graph, slots, libraries,
  assets. It never bundles a library or a slot.
- **Plan**: one command document submitted to the mailbox.
- **Receipt**: what happened, appended to `data/receipts`.
- **Ticket**: human-signed one-shot permission for one dangerous command.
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
| `remote_session_invalid` | peer rejected the stored token | `remote login <NAME>` again |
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

## 16. What is not in this trial build yet (Phase D)

- Capsule execution against installed slots/libraries, executor-side asset
  assembly, and seed-library migration (gap L-01).
- Studio (desktop/UI) rewrite on top of the catalog: the ui/1 web shell ships
  as the `studio` product and is installed by the installer with `--studio`;
  the desktop shell (`desktop/`, `installer/`) remains legacy and is not part
  of this trial.
- HTTP and VPN remote channels; loopback and SSH are wired.
- `host service` on systems where user-level service managers are disabled.

Everything above is on the 0.0.0 checklist; the guide will grow one section per
closed item.
