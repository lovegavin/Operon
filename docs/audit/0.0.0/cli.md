# Operon 0.0.0 — CLI audit

Status: independent audit of the command-line surface against `docs/design/OPERON-0.0.0-GOALS.md`
(requirement) for a tree that still reports `6.0.0` (`operon/version.py:12`).
Auditor: audit-cli. Date: 2026-12-12. Tree under audit: cwd of the Operon monorepo.
Read-only audit: the only file created is this one.

Legend used throughout:

- **E-R** — root-command exit family `{0 ok, 2 usage, 3 auth, 4 target/state}` (`operon/root_cli.py:30-35`,
  documented at `operon/root_cli.py:474-476`). `root update` adds an undocumented `1`.
- **E-M** — module-command exit family `{0 ok, 2 usage, 3 not found, 4 invalid plan, 5 permission}`
  (`operon/module_cli.py:69-73`) — same numbers, different meanings than E-R.
- **Y\*** — `--json` is accepted only because it is stripped before argparse
  (`operon/root_cli.py:400-432`, declared once at `:493`); no subparser declares it.
- **J** — output is JSON unconditionally; `--json` is parsed (`operon/module_cli.py:415-417`) and ignored
  (`operon/module_cli.py:704-711`).
- State keys: **A** `data/accounts/accounts.json`, **S** `data/root/session.json`,
  **K** `secrets/session.key`, **AU** `data/accounts/audit/audit.jsonl`,
  **FB** `secrets/fallback/<user>.json`, **M** `data/root/mode.json`,
  **RM** `data/root/remotes/<name>.json`, **G** `data/root/grants.json`,
  **MB** `data/mailbox/<module>/<version>/{inbox,running,done}/`,
  **RC** `data/receipts/<kind>/<id>.json` + `data/receipts/index.json`.

## 0. Method and evidence boundary

Read in full: `operon/root_cli.py` (2118 lines), `operon/module_cli.py`, `operon/entry.py`,
`operon/version.py`, `operon/mailbox.py`, `operon/module_manifests/*/1/module.json` (all 9),
`operon/authorization.py` (relevant ranges), `operon/root_grants.py`, `operon/root_remote.py`,
`operon/updates.py` (relevant ranges), `operon/accounts.py` (relevant ranges).

Not executed: no `operon` command was run against a live root or a live remote. Exit codes and state
paths below are read from code paths, not observed behaviour. Anything not read is marked UNVERIFIED.

Routing fact that frames everything below (`operon/entry.py:56-81`, entry point `pyproject.toml:21`
`operon = "operon.entry:main"`): the binary hosts **three** parsers.

1. `ROOT_COMMANDS` (`operon/entry.py:16-19`) → `operon/root_cli.py:2067 main`
2. a module-manifest name → `operon/module_cli.py dispatch` (`operon/entry.py:74-78`)
3. `module-mcp` → `operon/module_cli.py` server path (`operon/entry.py:68-70`)
4. anything else → the legacy 4.x CLI `operon/cli.py` (`operon/entry.py:79-81`; 1368 lines, 56
   `add_parser` calls, `operon/cli.py:271`).

## 1. Current surface — `operon/root_cli.py`

`_build_parser` (`operon/root_cli.py:480-650`) yields 12 top-level parsers and 34 leaf commands:

| `operon …` | handler | json | exit | state written/read |
|---|---|---|---|---|
| `account bootstrap [--user NAME]` | `cmd_account_bootstrap` `:886` | Y\* | E-R | A, FB, AU |
| `account list` | `cmd_account_list` `:895` | Y\* | E-R | A (read) |
| `account create NAME [--role ROLE]` | `cmd_account_create` `:914` | Y\* | E-R | A, FB, AU |
| `account disable NAME` | `cmd_account_disable` `:938` → `_account_state_change` `:923` | Y\* | E-R | A, AU |
| `account enable NAME` | `cmd_account_enable` `:941` | Y\* | E-R | A, AU |
| `account delete NAME` | `cmd_account_delete` `:944` | Y\* | E-R | A, AU |
| `account reset NAME` | `cmd_account_reset` `:951` | Y\* | E-R | A, FB, S, AU |
| `account unlock NAME` | `cmd_account_unlock` `:978` | Y\* | E-R | A, AU |
| `account password [--user NAME]` | `cmd_account_password` `:989` | Y\* | E-R | A, S, AU |
| `login --user NAME [--password-stdin]` | `cmd_login` `:1016` | Y\* | E-R | K, S, A, AU |
| `logout` | `cmd_logout` `:1038` | Y\* | E-R | S (requires session, `:1052`) |
| `profile` | `cmd_profile` `:1051` | Y\* | E-R | A, S (requires session, `:1052`) |
| `module list` | `cmd_module_list` `:1074` | Y\* | E-R | manifests (read) |
| `module help [MODULE] [--version V]` | `cmd_module_help` `:1088` | Y\* | E-R | manifests + `module_cli` table |
| `module describe MODULE` | `cmd_module_describe` `:1131` | Y\* | E-R | manifests (read) |
| `mailbox put --module M --version V --file F [--kind K] [--remote R]` | `cmd_mailbox_put` `:1151` | Y\* | E-R | MB, RC, logs; requires session `:1152` |
| `mailbox ls --module M --version V [--state inbox\|running\|done]` | `cmd_mailbox_ls` `:1252` | Y\* | E-R | MB (read) |
| `receipt ls [--plan-id ID]` | `cmd_receipt_ls` `:1297` | Y\* | E-R | RC (read) |
| `receipt show PLAN_ID` | `cmd_receipt_show` `:1325` | Y\* | E-R | RC (read) |
| `receipt wait PLAN_ID [--timeout 60]` | `cmd_receipt_wait` `:1346` | Y\* | E-R | RC (poll) |
| `root status` | `cmd_root_status` `:1388` | Y\* | E-R | A, S, M (read) |
| `root mode [loopback\|public] [--confirm-external]` | `cmd_root_mode` `:1493` | Y\* | E-R | M |
| `root audit` | `cmd_root_audit` `:1537` | Y\* | E-R | AU (read) |
| `root update [--check] [--apply --installer P --version V] [--status] [--channel stable\|beta] [--refresh] [--offline] [--close-jobs]` | `cmd_root_update` `:1432` | Y\* | E-R + `1` | `updates.state_path` (install root, `operon/updates.py:166-178`) |
| `remote add --name N --channel ssh\|loopback\|https\|vpn [--ssh-host --ssh-user --identity --target --account --remote-root --exec]` | `cmd_remote_add` `:1583` | Y\* | E-R | RM |
| `remote list` | `cmd_remote_list` `:1618` | Y\* | E-R | RM (read) |
| `remote show [NAME] [--name N]` | `cmd_remote_show` `:1641` | Y\* | E-R | RM (read) |
| `remote remove [NAME]` | `cmd_remote_remove` `:1664` | Y\* | E-R | RM |
| `remote connect [NAME]` | `cmd_remote_connect` `:1675` | Y\* | E-R | RM (read) |
| `grant add --account ID --client-root-id ID [--capsule-id ID] [--ttl 3600] [--remote]` | `cmd_grant_add` `:1705` | Y\* | E-R | **G — to delete** |
| `grant list [--remote]` | `cmd_grant_list` `:1757` | Y\* | E-R | **G — to delete** |
| `grant revoke --grant-id ID [--remote]` | `cmd_grant_revoke` `:1789` | Y\* | E-R | **G — to delete** |
| `__remote-exec` (hidden, `--help` suppressed) | `cmd_remote_exec` `:1814` | n/a | **always 0** `:1873` | via `_remote_dispatch` `:1876` |
| `help` | `cmd_help` `:855` | Y\* | E-R | none |

Global flags: `--root DIR` (`:487`, default `~/.operon`, `:37`), `--json` (`:493`), `--token TOKEN`
(`:494`, `help=argparse.SUPPRESS`), `--version` (`:495-497`, prints `operon root {__version__}`).
`_split_globals` (`:400-432`) pulls `--root`, `--json`, `--token` out of argv before parsing, which is
why they work on every subcommand despite never being declared there.

Missing from `argparse` entirely: `auth`, `slot`, `library`, `asset`, `graph`, `capsule`, `run`,
`mcp-token`, and the `root` subcommands `backup`, `restore`, `uninstall`
(`operon/root_cli.py:570-591` has only `status`, `mode`, `audit`, `update`).

## 2. Current surface — `operon/module_cli.py` (manifest-driven)

14 commands across 9 module directories (a `slot-run` directory exists but declares
`"commands": []`, `operon/module_manifests/slot-run/1/module.json:5`). Every one of these writes a plan
into the mailbox; none executes locally.

| `operon <module> <cmd>` | plan kind | flag rule | planner (`operon/root_modules.py`) |
|---|---|---|---|
| `env status` | `env-status` | `--plan` (file_flag) | `_env_status` `:805` |
| `asset status` | `asset-query` | `--plan` | `_asset_status` `:418` |
| `capsule build` | `capsule-build` | — | `_capsule_build` `:438` |
| `graph save` | `graph` | `--plan` | `_graph_save` `:369` |
| `graph delete` | `graph-delete` | `--plan` | `_graph_delete` `:386` |
| `run run [--execute]` | `run` | `--execute` | `_run` `:493` |
| `run remote` | `run-remote` | — | none (6.0.0 runner keeps it; to delete) |
| `run resume` | `run-resume` | — | `_run_resume` `:522` |
| `slot-installer install ... --install-uuid U` | `slot-install` | — | `_slot_install` `:563` |
| `slot-installer uninstall` | `slot-uninstall` | — | `_slot_uninstall` `:616` |
| `slot-pack pack --plan` | `slot-pack` | `--plan` | `_slot_pack` `:850` |
| `library-installer install` | `library-install` | — | `_library_install` `:750` |
| `library-installer uninstall` | `library-uninstall` | — | `_library_uninstall` `:785` |

Dispatch: `operon/module_cli.py:658-711` (`_dispatch`) resolves the manifest, validates flags, builds
`PlanRequest`, submits through `operon/mailbox.py:286 submit`, prints the receipt, returns E-M.

## 3. D14 closure table (55 required commands)

Labels: **PRESENT** (shape and behaviour acceptable), **NON-CONFORMING** (exists, wrong noun/argv/semantics),
**MISSING** (no implementation), **DELETE** (extra surface the contract forbids).
Counts: PRESENT 22, NON-CONFORMING 17, MISSING 16, plus 4 DELETE (extra, not part of the 55).

### auth (3) — no `auth` noun; all three are top-level (NON-CONFORMING)

| D14 | implemented argv | impl | reaches | state | exit/json | label |
|---|---|---|---|---|---|---|
| login | `operon login --user NAME [--password-stdin]` — top-level, not `auth login` | `cmd_login` `:1016` | accounts login | S, K, A, AU | E-R / Y\* | **NON-CONFORMING** — wrong noun (D14 requires `operon auth login`) |
| logout | `operon logout` — top-level | `cmd_logout` `:1038` | session clear | S | E-R / Y\* | **NON-CONFORMING** — wrong noun |
| profile | `operon profile` — top-level | `cmd_profile` `:1051` | session + account row | A, S | E-R / Y\* | **NON-CONFORMING** — wrong noun |

`auth` as a noun does not exist (`operon/root_cli.py:498-529`). **NON-CONFORMING** for all three.

### account (9) — PRESENT, group exists (`:500-519`)

| D14 | argv | impl | reaches | state | exit/json |
|---|---|---|---|---|---|
| bootstrap | `account bootstrap [--user NAME]` (default `admin`) | `:886` | accounts bootstrap | A, FB, AU | E-R / Y\* |
| list | `account list` | `:895` | accounts list | A | E-R / Y\* |
| create | `account create NAME [--role ROLE]` | `:914` | accounts create | A, FB, AU | E-R / Y\* |
| disable | `account disable NAME` | `:938` (via `:923`) | account state | A, AU | E-R / Y\* |
| enable | `account enable NAME` | `:941` | account state | A, AU | E-R / Y\* |
| delete | `account delete NAME` | `:944` | account removal | A, AU | E-R / Y\* |
| reset | `account reset NAME` | `:951` | password reset + revoke sessions | A, FB, S, AU | E-R / Y\* |
| unlock | `account unlock NAME` | `:978` | lockout clear | A, AU | E-R / Y\* |
| password | `account password [--user NAME]` (default = session user) | `:989` | password change | A, S, AU | E-R / Y\* |

### module (3)

| D14 | argv | impl | reaches | state | exit/json | label |
|---|---|---|---|---|---|---|
| list | `module list` | `:1074` | manifests dir | read | E-R / Y\* | PRESENT |
| help | `module help [MODULE] [--version V]` | `:1088` | manifest + `module_cli` command table | read | E-R / Y\* | PRESENT |
| describe | `module describe MODULE` | `:1131` | manifest entry only | read | E-R / Y\* | **NON-CONFORMING** — returns catalog summary (`:1140-1148`), no command/arg/target schema (D13) |

### mailbox (2) — PRESENT

| D14 | argv | impl | reaches | state | exit/json |
|---|---|---|---|---|---|
| put | `mailbox put --module M --version V --file F [--kind K] [--remote R]` | `:1151` | `mailbox.submit` `operon/mailbox.py:286` | MB, RC, logs | E-R / Y\* |
| ls | `mailbox ls --module M --version V [--state …]` | `:1252` | `mailbox.list` `operon/mailbox.py:360` | MB | E-R / Y\* |

### receipt (3) — PRESENT

| D14 | argv | impl | reaches | state | exit/json |
|---|---|---|---|---|---|
| ls | `receipt ls [--plan-id ID]` | `:1297` | receipts + index | RC | E-R / Y\* |
| show | `receipt show PLAN_ID` | `:1325` | receipt doc | RC | E-R / Y\* |
| wait | `receipt wait PLAN_ID [--timeout 60]` | `:1346` | poll (`RECEIPT_POLL_SECONDS` `:41`) | RC | E-R / Y\* |

### root (7)

| D14 | argv | impl | reaches | state | exit/json | label |
|---|---|---|---|---|---|---|
| status | `root status` | `:1388` | store + session + mode | A, S, M | E-R / Y\* | PRESENT |
| mode | `root mode [loopback\|public] [--confirm-external]` | `:1493` | `data/root/mode.json` | M | E-R / Y\* | PRESENT |
| audit | `root audit [--limit N]` | `:1537` | audit log | AU | E-R / Y\* | PRESENT |
| update | `root update [--check\|--apply --installer P --version V\|--status]` | `:1432` | `updates.apply` `operon/updates.py:456` | updates state dir | E-R+1 / Y\* | **NON-CONFORMING** — updates the whole install tree; no per-module root-module version; raw exit 1 (`:1467,:1476,:1482`) |
| backup | `operon root backup` | MISSING | — | — | — | **MISSING** |
| restore | `operon root restore` | MISSING | — | — | — | **MISSING** |
| uninstall | `operon root uninstall` | MISSING (`operon/authorization.py:60` reserves the capability; `operon/installation_maintenance.py` has only busy guards) | — | — | — | **MISSING** |

### remote (5)

| D14 | argv | impl | reaches | state | exit/json | label |
|---|---|---|---|---|---|---|
| add | `remote add --name N --channel …` | `:1583` | profile doc + adapter probe | RM, grants sync | E-R / Y\* | **NON-CONFORMING** — `https`/`vpn` write the profile and print `probe: deferred (<channel> transport is not implemented)` (`:1608-1614`) |
| list | `remote list` | `:1618` | profiles | RM | E-R / Y\* | PRESENT |
| show | `remote show [NAME]` | `:1641` | one profile | RM | E-R / Y\* | PRESENT |
| remove | `remote remove [NAME]` | `:1664` | deletes profile | RM | E-R / Y\* | PRESENT |
| connect | `remote connect [NAME]` | `:1675` | prints connection/session hint only; no client | RM | E-R / Y\* | **NON-CONFORMING** — CLI-local echo; no remote session established |

### slot (4)

| D14 | argv | impl | reaches | state | label |
|---|---|---|---|---|---|
| build | `operon slot build` | MISSING (only `slot-pack pack`, `operon/module_manifests/slot-pack/1/module.json:9-12`) | — | — | **MISSING** |
| install | `operon slot-installer install --install-uuid U` | plan `slot-install` → `_slot_install` `:563` | MB, RC | **NON-CONFORMING** (installer plan, not a `slot` noun) |
| uninstall | `operon slot-installer uninstall` | `_slot_uninstall` `:616` | MB, RC | **NON-CONFORMING** |
| list | `operon slot list` | MISSING | — | **MISSING** |

### library (4)

| D14 | argv | impl | reaches | state | label |
|---|---|---|---|---|---|
| build | `operon library build` | MISSING | — | — | **MISSING** |
| install | `operon library-installer install` | `_library_install` `:750` | MB, RC | **NON-CONFORMING** |
| uninstall | `operon library-installer uninstall` | `_library_uninstall` `:785` | MB, RC | **NON-CONFORMING** |
| list | `operon library list` | MISSING — the bare noun `library` is the legacy 5.0.0 branch manager (`operon/cli.py:613`), a different object | — | **MISSING** |

### asset (3)

| D14 | argv | impl | reaches | state | label |
|---|---|---|---|---|---|
| status | `operon asset status --plan` | `_asset_status` `:418` via mailbox | MB, RC | **NON-CONFORMING** (requires a plan file; returns a queued plan, no direct status) |
| list | `operon asset list` | handler exists `_asset_list` `:428` but no manifest command (`operon/module_manifests/asset/1/module.json:9-12` declares only `status`) | unreachable | **MISSING** |
| resolve | `operon asset resolve` | MISSING | — | **MISSING** |

### graph (3)

| D14 | argv | impl | reaches | state | label |
|---|---|---|---|---|---|
| save | `operon graph save --plan` | `_graph_save` `:369` | MB, RC | **NON-CONFORMING** |
| delete | `operon graph delete --plan` | `_graph_delete` `:386` | MB, RC | **NON-CONFORMING** |
| list | `operon graph list` | handler `_graph_list` `:402` exists, manifest declares only `save`/`delete` although its summary promises "Store, remove or list" (`operon/module_manifests/graph/1/module.json:4`) | unreachable | **MISSING** |

### capsule (3)

| D14 | argv | impl | reaches | state | label |
|---|---|---|---|---|---|
| build | `operon capsule build` | `_capsule_build` `:438`, writes `data/capsules` (`:500`) | MB, RC | **NON-CONFORMING** |
| import | `operon capsule import` | MISSING | — | **MISSING** |
| verify | `operon capsule verify` | MISSING | — | **MISSING** |

### run (3)

| D14 | argv | impl | reaches | state | label |
|---|---|---|---|---|---|
| run | `operon run run [--execute]` | `_run` `:493` — reads only `capsule_id` and `execute`; **no `--target`** | MB, RC | **NON-CONFORMING** |
| resume | `operon run resume` | `_run_resume` `:522` | MB, RC | **NON-CONFORMING** |
| cancel | `operon run cancel` | MISSING | — | **MISSING** |

### mcp-token (3) — **MISSING entirely** (no string `mcp-token` in `operon/root_cli.py` or `operon/entry.py`)

| D14 | argv | impl | state | label |
|---|---|---|---|---|
| issue | `operon mcp-token issue` | MISSING; `Accounts.issue_mcp_key` (`operon/accounts.py:1025`) exists but has no CLI and no scope/root binding | — | **MISSING** |
| list | `operon mcp-token list` | MISSING | — | **MISSING** |
| revoke | `operon mcp-token revoke` | MISSING | — | **MISSING** |

### Extra surface — DELETE (4)

| argv | impl | why |
|---|---|---|
| `operon grant add …` | `:1705` | D9 forbids a second door key |
| `operon grant list` | `:1757` | same |
| `operon grant revoke` | `:1789` | same |
| `operon run remote` | kind `run-remote` (`operon/module_manifests/run/1/module.json:25-28`) | remote run belongs to `run --target`, not a separate command |

## 4. Command → handler → mailbox/local-state mapping

Every module command is a plan submission, never a local execution:

| plan kind | CLI entry | planner | persists |
|---|---|---|---|
| `env-status` | `operon env status` | `operon/root_modules.py:805` | MB inbox + RC |
| `asset-query` | `operon asset status` | `:418` | MB + RC |
| `asset-list` (no CLI) | — | `:428` | orphan |
| `capsule-build` | `operon capsule build` | `:438` | `data/capsules`, MB, RC |
| `graph` | `operon graph save` | `:369` | MB, RC |
| `graph-delete` | `operon graph delete` | `:386` | MB, RC |
| `graph-list` (no CLI) | — | `:402` | orphan |
| `run` | `operon run run` | `:493` | MB, RC |
| `run-resume` | `operon run resume` | `:522` | MB, RC |
| `run-remote` | `operon run remote` | none | to delete |
| `slot-install` | `operon slot-installer install` | `:563` | MB, RC |
| `slot-uninstall` | `operon slot-installer uninstall` | `:616` | MB, RC |
| `slot-pack` | `operon slot-pack pack` | `:850` | MB, RC |
| `library-install` | `operon library-installer install` | `:750` | MB, RC |
| `library-uninstall` | `operon library-installer uninstall` | `:785` | MB, RC |

Handler table: `operon/root_modules.py:887-901`; dispatcher `:905 handle`; unknown-but-declared kinds
return `failed` with "is not implemented in 6.0.0" (`:937`).

Root-CLI commands are CLI-local except three: `mailbox put` (writes MB/RC), `root update`
(writes updates state, `operon/updates.py:166-178`), and the grant/remote-grant paths (write G).

## 5. Design-closure findings

### 5.1 Authentication and authorization

- **F-01 (P0) Root mutations are unauthenticated.** `_authorize_command` only enforces a session for
  session-scoped commands: when no capability maps (`:833-834`) or no session file exists (`:838-839`,
  `if self.load_session() is None: return`) it returns without any check, and the dispatcher reaches it
  at `:2062`. `require_session()` appears only at `:840`, `:1052`, `:1152`.
  Consequently `account delete/reset/password`, `root mode` and `root update --apply` run with no
  credential when `data/root/session.json` is absent (`:944-949`, `:951-976`, `:989-1013`, `:1493-1520`,
  `:1432-1491`). A local unprivileged process that can reach the data directory can delete the admin
  account, reset its password, flip the root to `public`, or install a package.
- **F-04 (P0) No ticket gate and no scoped MCP keys.** Dangerous operations never consume a ticket:
  `operon/authorization.py:268 cli_capability` only maps `(command, subcommand)` to an admin capability
  (e.g. `:264 ("root","mode") → "service.port-change"`); nothing mints or redeems a one-shot ticket.
  `Accounts.issue_mcp_key` (`operon/accounts.py:1025`) takes `(username, ttl_days)` only — no scope, no
  root binding — and `issue_elevated` (`:1105`) binds a purpose string, not a plan hash. D6 requires
  scoped/target-bound keys and plan-hash-bound tickets.
- **F-17 (P1) Authorization is inconsistent across the same class of operation.** `mailbox put` requires
  a session (`:1152`) but module plan submission — the other mailbox writer — does not
  (`operon/module_cli.py:677` derives the actor from whatever session it was handed, `None` from the CLI), and `receipt ls/show/wait`, `account list`,
  `module list` are readable without any session.
- **F-18 (P1) `__remote-exec` always exits 0** (`:1873`) and reports failure only inside the JSON
  envelope, so a caller cannot distinguish success from a failed remote operation by exit status.

### 5.2 Password and recovery handling

- **F-02 (P0) A literal recovery password exists and is stored as a fallback credential.**
  `operon/accounts.py:69 FALLBACK_PASSWORD = "[legacy fallback password]"`; `login_with_fallback` (`operon/root_cli.py:132-142`)
  retries every failed login with it; `Accounts.recovery_login` (`operon/accounts.py:911-960`) compares it
  literally (`hmac.compare_digest`, ~926) and requires a fallback file whose hash is written at
  `:430-441` into `secrets/fallback/<user>.json` (`:15`, `:305-315`). `:194-196` merely refuses to *set*
  that string as a primary password. D11 explicitly forbids plaintext/constant recovery credentials.
- **F-11 (P1) Generated passwords are printed to stderr/stdout.** `_print_new_password` (`:868-884`)
  writes the one-time password to stderr in JSON mode (`:879`) and stdout otherwise (`:883`); called by
  `bootstrap` (`:892`) and `account create` (`:920`). `account reset` duplicates the same leak inline,
  declaring `"password_delivery": "stderr"` and printing via `_error` (`:964-975`). The delivery path
  therefore lands in terminal scrollback and, for the JSON branch, in client error channels.
- **F-19 (P2) `account password` requires three separate stdin lines** (`:998-1000`) and has no
  `--password-stdin` equivalent, so non-interactive use is possible but not uniform with `login`
  (`:523-527`).
- **F-28 (P2) Documentation contradicts the code**: `operon/accounts.py:20-21` claims no password is ever
  written in plaintext while `:69` defines one in source.

### 5.3 Exit codes

- **F-09 (P1)** Two exit-code legends disagree: `operon/root_cli.py:474-476` ("4 target/state or grant
  error, 5 remote transport or unimplemented channel") versus `operon/module_cli.py:69-73` (3 = not
  found, 5 = permission). `EXIT_UNIMPLEMENTED = 5` (`:34`) has zero references and collides with
  `EXIT_REMOTE = 5` (`:35`). `root update` returns raw `1` (`:1467`, `:1476`, `:1482`) which no legend
  documents. SIGINT maps to 130 (`:2109-2111`), EOF to 0 (`:2106-2108`), bare `operon` to 2 while
  printing the command tree to stdout (`:2078-2080`).
- **F-25 (P2)** `4` is documented as "grant error" — a to-delete meaning that will leave the legend
  stale once grants are removed (`:474-476`, `:167-178`).

### 5.4 `--json`

- **F-10 (P1) `--json` is not part of any command's contract.** It is a single global
  (`:493`) that happens to be stripped from argv before parsing (`:409-410`), so it never appears in
  `operon account list --help`, and no subcommand validates or documents it. Payload shapes are ad hoc
  per handler (e.g. `root update` returns the raw updates mapping, `:1487-1491`).
- **F-27 (P2) Module commands have no text mode at all** — `_dispatch` ends with `_print_json` regardless
  of `options["json"]` (`operon/module_cli.py:704-711`), so `--json` is a no-op and human output is JSON.
- **F-29 (P2) `--token` is a hidden global** (`:494`) that bypasses the session file
  (`load_session`, `:757-777`) with no documentation; `module_cli` parses `--token` and never forwards it
  (`operon/module_cli.py:415-417` versus `:690`).

### 5.5 Help and discoverability

- **F-14 (P1) Help does not describe the surface that actually exists.** `COMMAND_TREE` (`:435-477`)
  omits all 14 module commands, `help_manifest` (`operon/module_cli.py:784`) is not reachable from
  `operon help`, and `cmd_help` (`:855-865`) prints only the root tree. The hidden `__remote-exec`
  (`:645-647`) has no policy note.
- **F-13 (P1) `module describe` cannot drive a UI.** It returns the catalog summary
  (`:1140-1148`) — no command list, positional args, flag rules or target schema, which D13 requires as
  the single source for the assistant UI. The authoritative data (manifest `commands`, `kind`,
  `file_flag`) is only used internally by `operon/module_cli.py:392-433`.
- **F-20 (P2) There is no `version` command.** `--version` prints `operon root {__version__}`
  (`:495-497`), and `root status` carries `"version": str(__version__)` (`:1402`); the D18/AC1
  `operon version --json` does not exist.
- **F-23 (P2)** `graph` manifest summary promises a `list` it does not declare
  (`operon/module_manifests/graph/1/module.json:4` vs `:9-20`); **F-22** `asset list` has a handler
  (`operon/root_modules.py:428`) with no command entry; **F-21** `_KIND_ALIASES`
  (`operon/root_cli.py:226-237`) names `slot-pack`, `slot-install`, `library-install` kinds as if they
  were user-facing commands.

### 5.6 Missing 0.0.0 surface

- **F-05 (P0)** `root backup`, `root restore`, `root uninstall` do not exist (`:570-591`), although the
  capability names are reserved (`operon/authorization.py:60-61`) and `operon/installation_maintenance.py`
  only has busy guards. AC7's logical-deletion path therefore has no CLI.
- **F-08 (P0)** The `slot` and `library` nouns do not exist. Only installer *plans* are exposed
  (`operon/module_manifests/slot-installer/1`, `library-installer/1`); `slot build`, `slot list`,
  `library build`, `library list` are absent, and bare `library` resolves to the legacy 5.0.0 operator
  branch manager (`operon/cli.py:613`) — a different object with the same name.
- **F-06 (P0)** `run` has no `--target` (`operon/root_modules.py:493-520` reads only `capsule_id` and
  `execute`) and no `cancel`; the 6.0.0 `run remote` kind
  (`operon/module_manifests/run/1/module.json:25-28`) is the residue that must be replaced by
  `run --target remote:<name>`.
- **F-03 (P0)** Grants (`:630-643`, handlers `:1705-1811`, `:1694-1703`, `_grant_ttl`) still gate remote
  mailbox writes: `_remote_mailbox_put` raises `grant_required` (`:1916-1921`) and checks
  `operon/root_grants.py:172` at `:1947`. D9 requires deletion, not deprecation.

### 5.7 Version and protocol remnants

- **F-07 (P0)** `operon/version.py:12` `APP_VERSION = "6.0.0"`, `:16` `PROTOCOL_REVISION = "2.5"`, and
  `6.0.0` literals persist in `operon/root_remote.py:17`, `operon/remote_ops.py:726,781`,
  `operon/tree_registry.py:417`, `operon/mailbox.py:1`, `operon/root_modules.py:7,52,112,937`, the legacy
  `operon/cli.py:613` ("Operon 5.0.0"), and `operon/accounts.py:1` ("design 2.3-2.6"). AC1 cannot pass
  while any of these remain.
- **F-24 (P2)** `slot-run` is an empty 6.0.0 placeholder (`operon/module_manifests/slot-run/1/module.json:5`)
  listed in `NOT_IMPLEMENTED` (`operon/root_modules.py:52`, `:112`).

### 5.8 Parser split and remote surface

- **F-12 (P1)** Three parsers share one binary (`operon/entry.py:68-81`). Name collisions resolve by
  routing order, not by design: `graph`, `run`, `library`, `assets` exist both as module-manifest
  commands and as legacy parsers (`operon/cli.py:409`, `:423`, `:613`, `:508`), and `operon library`
  silently means the legacy 5.0.0 manager.
- **F-15 (P1)** `remote add --exec CMD` (`:604-606`, `:1608-1614`) plus the hidden `__remote-exec`
  (`:1814-1873`, `_remote_dispatch` `:1876-1901`) form an unauthenticated generic dispatcher that can
  reach `mailbox.put`, `receipt.get`, `module.list`, `root.info` and the grant paths.
- **F-16 (P1)** `root update --apply --installer PATH` executes a caller-supplied local binary
  (`operon/updates.py:456 apply`, `:620 subprocess.run`) after a sha256 self-comparison at `:552-553`
  against state the same caller controls; there is no signature or publisher check at the CLI boundary.
- **F-26 (P2)** `remote show` prints `exec:` only for loopback profiles (`:1660-1661`), so an ssh
  profile's dispatch hint is invisible.

## 6. To-delete inventory (grants)

| artifact | evidence |
|---|---|
| `Grants`, `GrantsError` import | `operon/root_cli.py:27` |
| `grant` parser group | `operon/root_cli.py:630-643` |
| TTL helper | `operon/root_cli.py:1694-1703` |
| handlers | `operon/root_cli.py:1705`, `:1757`, `:1789` |
| error mapping | `operon/root_cli.py:167-178` (`_map_grants_error`) |
| `grant_required` on remote mailbox put | `operon/root_cli.py:1916-1921`, check at `:1947` |
| remote grant handlers | `operon/root_cli.py:1992`, `:2010`, `:2016` |
| remote dispatch branch | `operon/root_cli.py:1876-1901` |
| `grants` in fallback module list | `operon/root_cli.py:79-84` |
| `grant` in help tree | `operon/root_cli.py:465-467` |
| `grants` module declaration | `operon/module_manifests/` has no `grants` dir (UNVERIFIED whether a manifest is shipped; `FALLBACK_MODULES` still advertises it) |
| storage | `operon/root_grants.py:172-177` (`data/root/grants.json`) |
| authorization capabilities | `operon/authorization.py:80-81` `remote.grant`/`remote.revoke`; `_CLI_CAPABILITIES` `:262-263` |

`4` is documented as "grant error" in `COMMAND_TREE` (`operon/root_cli.py:474-476`) and must be
re-worded in the same change.

## 7. Gap table

| id | severity | item | evidence | fix |
|---|---|---|---|---|
| G-01 | P0 | Root mutations run without a session; local process can delete/reset admin, flip mode, install | `operon/root_cli.py:833-834`, `:838-839`, `:2062`, `:944-949`, `:951-976`, `:989-1013`, `:1493-1520`, `:1432-1491` | Require a session or a consumed bootstrap token for every mutating command; allowlist read-only commands explicitly |
| G-02 | P0 | Constant plaintext recovery password plus per-user fallback hash files | `operon/accounts.py:69`, `:15`, `:194-196`, `:305-315`, `:430-441`, `:911-960`; `operon/root_cli.py:132-142` | Delete `FALLBACK_PASSWORD`, `secrets/fallback/`, `recovery_login`, `login_with_fallback`; keep at most one SHA-256 recovery digest if D11 permits |
| G-03 | P0 | Grant surface and grant gate on remote mailbox writes | `operon/root_cli.py:27`, `:630-643`, `:167-178`, `:1694-1811`, `:1916-1921`, `:1947`; `operon/root_grants.py:172-177` | Delete entirely; remote access flows through sessions and `run --target` |
| G-04 | P0 | No `mcp-token issue/list/revoke`; no ticket gate; keys lack scope/root binding; elevated not plan-hash bound | no `mcp-token` in `operon/root_cli.py`/`operon/entry.py`; `operon/accounts.py:1025`, `:1105`, `:82`; `operon/authorization.py:268` | Add the three commands; add `scope`/`root_id` to key records; bind tickets to `plan_id` + plan hash |
| G-05 | P0 | `root backup`/`restore`/`uninstall` missing | `operon/root_cli.py:570-591`; `operon/authorization.py:60-61`; `operon/installation_maintenance.py` (guards only) | Implement three subcommands with capability checks and an audit record; exercise AC7 logical deletion |
| G-06 | P0 | `run` has no `--target`, no `cancel`; `run remote` residue | `operon/root_modules.py:493-520`; `operon/module_manifests/run/1/module.json:9-43` | Add `--target local\|remote:<name>` to `run run`, add `run cancel`, delete `run remote` |
| G-07 | P0 | `6.0.0`, `2.5`, `5.0.0`, `4.0` remnants | `operon/version.py:12,16`; `operon/root_remote.py:17`; `operon/remote_ops.py:726,781`; `operon/tree_registry.py:417`; `operon/mailbox.py:1`; `operon/root_modules.py:7,52,112,937`; `operon/cli.py:613`; `operon/accounts.py:1` | Set `0.0.0` and protocol revision to the D18 value; replace literals with constants; keep legacy strings only where a frozen protocol file requires them |
| G-08 | P0 | `slot`/`library` nouns absent; only installer plans; bare `library` = legacy 5.0.0 branch manager | 9 manifests under `operon/module_manifests/`; `operon/cli.py:613` | Add `slot build/install/uninstall/list` and `library build/install/uninstall/list`; delete the legacy `library` parser |
| G-09 | P1 | Exit-code legends disagree; `EXIT_UNIMPLEMENTED` unused and collides with `EXIT_REMOTE`; `root update` returns 1 | `operon/root_cli.py:30-35`, `:474-476`, `:1467`, `:1476`, `:1482`, `:2109-2111`; `operon/module_cli.py:69-73` | Publish one exit-code table in a shared module; give update a documented code; remove the dead constant |
| G-10 | P1 | `--json` is pre-parse only, absent from every subparser's help | `operon/root_cli.py:400-432`, `:493`; zero `args.json` users | Declare `--json` per subparser (or via a parent parser) and handle text vs JSON explicitly |
| G-11 | P1 | One-time passwords printed to stderr/stdout | `operon/root_cli.py:868-884`, `:892`, `:920`, `:964-975` | Deliver the password only through an explicit read mechanism or one-time file with 0600; never to a stream |
| G-12 | P1 | Three parsers in one binary with colliding nouns | `operon/entry.py:68-81`; `operon/cli.py:409,423,508,613` | One parser generated from manifests; gate the legacy CLI behind an explicit `operon legacy` command and delete after the last 4.x migration |
| G-13 | P1 | `module describe` returns no command/arg/target schema | `operon/root_cli.py:1131-1148` | Emit `commands[]` with positional args, flags, `file_flag`, `kind`, target schema from the manifest |
| G-14 | P1 | Help omits the 14 module commands and the hidden endpoint's policy | `operon/root_cli.py:435-477`, `:855-865`; `operon/module_cli.py:784` | Build `COMMAND_TREE` from manifests; document or remove `__remote-exec` |
| G-15 | P1 | `remote add --exec` + `__remote-exec` = unauthenticated dispatcher | `operon/root_cli.py:604-606`, `:1608-1614`, `:1814-1873`, `:1876-1901` | Remove `--exec`; replace with the manifest transport; authenticate the endpoint |
| G-16 | P1 | `root update --apply` executes a caller-supplied installer with no publisher check | `operon/root_cli.py:1432-1491`; `operon/updates.py:456`, `:552-553`, `:620` | Verify a signature/publisher and pin a version from a channel before execution |
| G-17 | P1 | Same-class operations differ on auth (mailbox put requires session, module plan submit does not) | `operon/root_cli.py:1052`, `:1152`; `operon/module_cli.py:677` | One policy function for every write path |
| G-18 | P1 | `__remote-exec` always exits 0 | `operon/root_cli.py:1873` | Return the envelope's error code |
| G-19 | P2 | `account password` needs three prompt lines; no `--password-stdin` | `operon/root_cli.py:989-1013`, `:998-1000` | Accept `--password-stdin` and a single confirmation rule |
| G-20 | P2 | No `version` command; `--version` says "operon root 6.0.0" | `operon/root_cli.py:495-497`, `:1402` | Add `operon version [--json]` with app + protocol + module schema versions |
| G-21 | P2 | Kind aliases advertise commands that do not exist | `operon/root_cli.py:226-237` | Derive aliases from manifests only |
| G-22 | P2 | `_asset_list` handler is unreachable; `asset resolve` absent | `operon/root_modules.py:428`, `:894`; `operon/module_manifests/asset/1/module.json:9-12` | Declare `asset list`/`asset resolve` in the manifest or delete the handler |
| G-23 | P2 | `graph list` promised in summary, absent from commands | `operon/module_manifests/graph/1/module.json:4` vs `:9-20`; handler at `operon/root_modules.py:402` | Add the command or fix the summary |
| G-24 | P2 | `slot-run` is an empty 6.0.0 placeholder | `operon/module_manifests/slot-run/1/module.json:5`; `operon/root_modules.py:52`, `:112` | Delete the directory when `run --target` lands |
| G-25 | P2 | Bare `operon` prints the tree to stdout and exits 2 | `operon/root_cli.py:2078-2080` | Print usage to stderr, exit 2, or exit 0 for an explicit `help` |
| G-26 | P2 | `remote show` hides `--exec` for non-loopback profiles | `operon/root_cli.py:1660-1661` | Show the dispatch hint for every channel |
| G-27 | P2 | Module commands are JSON-only; `--json` is a no-op | `operon/module_cli.py:415-417`, `:704-711` | Honor `--json`; add a text renderer |
| G-28 | P2 | `accounts.py` docstring claims no plaintext password while one is defined | `operon/accounts.py:20-21` vs `:69` | Fix with G-02 |
| G-29 | P2 | `--token` is hidden, bypasses the session file, and is ignored by module_cli | `operon/root_cli.py:494`, `:757-777`; `operon/module_cli.py:415-417`, `:677` | Document as an explicit machine-auth mode, or remove and require a session |
| G-30 | P2 | `mailbox put --kind` accepts any kind string with no manifest validation | `operon/root_cli.py:1164`, `:240-241` | Validate the kind against installed manifests before submit |

## 8. Counts

Labels over the 55 required D14 commands: **PRESENT 22, NON-CONFORMING 17, MISSING 16**; extra
**DELETE 4** (grant add/list/revoke, `run remote`) plus grant remnants listed in §6.

By group: auth 0/3 present; account 9/9; module 2/3; mailbox 2/2; receipt 3/3; root 3/7; remote 3/5;
slot 0/4; library 0/4; asset 0/3; graph 0/3; capsule 0/3; run 0/3; mcp-token 0/3.

Severity: **P0 8, P1 10, P2 12** (30 rows).

Surface size today: `operon/root_cli.py` 34 leaf commands, `operon/module_cli.py` 14 manifest commands,
legacy `operon/cli.py` 56 parser registrations. 22 files under `tests/` reference `root_cli`; no test
covers any of the 16 MISSING commands because they do not exist.
