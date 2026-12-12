# CLI Consistency Recheck — Operon 0.0.0 (C1.5)

Status: **read-only audit**, produced 2026-12-12 16:43 (Asia/Shanghai).
Scope: the 48 root commands of `operon/builtin.json` (26 module commands are out of scope; `operon/module_cli.py` is
consulted only where the root CLI delegates). No code was modified; the only file written is this report.

Code snapshot: `operon/root_cli.py` sha256 `d76c003903dd74399becbdb345fde046717fcb98ec70d50aa2e003a841442c15` (mtime `2026-12-12T16:42:39`). C1.5 is actively rewriting this file, so
re-hash before quoting line numbers after a new edit. Handler/parser evidence is `path:line` at that snapshot.

Frozen references: `docs/design/OPERON-0.0.0-GOALS.md` (D1–D27, AC1–AC22), `docs/design/OPERON-MODEL-0.0.0.md`
§2.2/§2.3/§2.5/§2.9/§7.4/§7.6/§13, `operon/builtin.json`, `docs/design/COMMAND-CATALOG.md`. Older
`docs/audit/0.0.0/cli.md` (G-01…G-30) is history only; line numbers there are stale and were not reused.

## 1. Verdict

| Metric | Count |
|---|---|
| Catalog root commands | 48 |
| Reachable (parser + dispatch handler) | 48/48 |
| Missing (parser or handler) | 0 |
| Conforming (args + roles + receipt + ticket) | 10/48 |
| Non-conforming | 38/48 |
| Argument drift — real (missing/extra/renamed/type) | 32 |
| Argument drift — `--json` only (global flag covers it) | 6 |
| Arguments clean | 10 |
| Mutating root commands | 30 |
| Mutating commands that write a `receipt/1` | **30/30** (inside `run()`, see P0-03 correction) |
| … that write a receipt when authorization denies | 0/30 |
| Commands declaring a `command` ticket | 13 |
| … of those actually ticketed | 3 strict (+1 conditional `root.restore`, +1 wrong ticket id `root.tls`) |
| Commands declaring a `plan` ticket | 1 (`mailbox.put`) |
| … of those actually ticketed | **0** |
| Restricted commands (roles exclude `agent`) | 29 |
| … with a capability check | 18 → 12 restricted commands unguarded |
| Role sets in catalog | anonymous, owner, owner/admin, owner/admin/agent, owner/admin/agent/anonymous, owner/admin/anonymous |

**Bottom line.** Every catalog command parses; 10 of 48 satisfy the frozen contract end to end (`auth.logout`, `auth.profile`, `root.gc`, `root.shared-mount`, `root.status`, `root.uninstall`, `host.status`, `remote.list`, `module.describe`, `module.list`).
The remaining failures split into three groups: (1) the ticket layer covers only 3 of 13 command-ticket
commands and no plan tickets at all (P0-04, P0-05); (2) the authorization layer has a deliberate no-session
bypass and does not enforce roles for 12 restricted commands, including `mcp-token.*`, which is an
unauthenticated privilege-escalation surface (P0-01, P0-02); (3) argument, role and error-code drift still
affects most mutating commands. Built-in receipts exist (14/48 mutating commands write one) but skip the
authorization-denial path and carry no argv hash or nonce.

## 2. Per-command matrix
`Args`: OK = no diff; `json*` = only `--json` diff (accepted via global flag, see §7); `DELTA: …` = real drift.
`Roles`: NO-CHECK = catalog restricts the command but the CLI has no capability/role check for it.
`Receipt`: `OK (run())` = the dispatch wrapper `run()` writes a `receipt/1` for every catalog command with `mutates=true`; `-` = read-only command.
`Receipt` was corrected after the first draft, which wrongly reported a missing writer (see the P0-03 correction in §3).
`Ticket`: OK / COND (restore only when an accounts file exists) / WRONG-ID (`root.tls` consumes `tls.rotate`) / MISSING / PLAN-MISSING.

| Command | Args | Roles | Receipt | Ticket | Verdict | Evidence |
|---|---|---|---|---|---|---|
| `account.bootstrap` | DELTA: extra parser option --user; extra parser option --recovery-file (+1) | OK | OK (run()) | - | NONCONF | root_cli.py:1285 (cmd_account_bootstrap) |
| `account.create` | DELTA: positional name named username in parser; arg --role optional in parser but required in catalog (+1) | OK | OK (run()) | MISSING | NONCONF | root_cli.py:1380 (cmd_account_create) |
| `account.delete` | DELTA: positional name named username in parser | OK | OK (run()) | MISSING | NONCONF | root_cli.py:1410 (cmd_account_delete) |
| `account.disable` | DELTA: positional name named username in parser | OK | OK (run()) | MISSING | NONCONF | root_cli.py:1404 (cmd_account_disable) |
| `account.enable` | DELTA: positional name named username in parser | OK | OK (run()) | MISSING | NONCONF | root_cli.py:1407 (cmd_account_enable) |
| `account.list` | json* | NO-CHECK | - | - | NONCONF | root_cli.py:1361 (cmd_account_list) |
| `account.password` | DELTA: arg --old missing in parser; arg --new missing in parser (+1) | OK | OK (run()) | - | NONCONF | root_cli.py:1455 (cmd_account_password) |
| `account.recover` | DELTA: extra parser option --new-password-stdin; extra positional username | NO-CHECK | OK (run()) | - | NONCONF | root_cli.py:1324 (cmd_account_recover) |
| `account.reset` | DELTA: positional name named username in parser | OK | OK (run()) | MISSING | NONCONF | root_cli.py:1417 (cmd_account_reset) |
| `account.unlock` | DELTA: positional name named username in parser | NO-CHECK | OK (run()) | - | NONCONF | root_cli.py:1444 (cmd_account_unlock) |
| `auth.login` | DELTA: extra parser option --user; extra parser option --password-stdin | OK | OK (run()) | - | NONCONF | root_cli.py:1555 (cmd_login) |
| `auth.logout` | OK | OK | OK (run()) | - | CONFORM | root_cli.py:1577 (cmd_logout) |
| `auth.profile` | json* | OK | - | - | CONFORM | root_cli.py:1590 (cmd_profile) |
| `root.audit` | DELTA: arg --limit missing in parser; arg --verify missing in parser (+1) | NO-CHECK | - | - | NONCONF | root_cli.py:2082 (cmd_root_audit) |
| `root.backup` | DELTA: extra parser option --allow-running | OK | OK (run()) | OK | NONCONF | root_cli.py:1041 (cmd_root_backup) |
| `root.gc` | OK | OK | OK (run()) | - | CONFORM | root_cli.py:1018 (cmd_root_gc) |
| `root.mode` | DELTA: positional mode named target in parser | OK | OK (run()) | MISSING | NONCONF | root_cli.py:2038 (cmd_root_mode) |
| `root.restore` | OK | OK | OK (run()) | COND | NONCONF | root_cli.py:1055 (cmd_root_restore) |
| `root.shared-mount` | OK | OK | OK (run()) | OK | CONFORM | root_cli.py:1088 (cmd_root_shared_mount) |
| `root.status` | json* | OK | - | - | CONFORM | root_cli.py:1933 (cmd_root_status) |
| `root.tls` | DELTA: positional action choices ['status', 'rotate'] != ['rotate'] | OK | OK (run()) | WRONG-ID | NONCONF | root_cli.py:1129 (cmd_root_tls) |
| `root.uninstall` | OK | OK | OK (run()) | OK | CONFORM | root_cli.py:1072 (cmd_root_uninstall) |
| `root.update` | DELTA: extra parser option --version; extra parser option --channel (+4) | OK | OK (run()) | MISSING | NONCONF | root_cli.py:1977 (cmd_root_update) |
| `host.run` | DELTA: extra parser option --interval; extra parser option --once | OK | OK (run()) | - | NONCONF | root_cli.py:1233 (cmd_host_run) |
| `host.service` | OK | OK | OK (run()) | MISSING | NONCONF | root_cli.py:1245 (cmd_host_service) |
| `host.status` | OK | OK | - | - | CONFORM | root_cli.py:1187 (cmd_host_status) |
| `elevated.issue` | DELTA: extra parser option --purpose | NO-CHECK | OK (run()) | - | NONCONF | root_cli.py:1483 (cmd_elevated_issue) |
| `elevated.list` | OK | NO-CHECK | - | - | NONCONF | root_cli.py:1500 (cmd_elevated_list) |
| `elevated.revoke` | OK | NO-CHECK | OK (run()) | - | NONCONF | root_cli.py:1511 (cmd_elevated_revoke) |
| `remote.add` | DELTA: positional name missing in parser; arg --host missing in parser (+10) | OK | OK (run()) | - | NONCONF | root_cli.py:2128 (cmd_remote_add) |
| `remote.connect` | DELTA: extra parser option --name | NO-CHECK | OK (run()) | - | NONCONF | root_cli.py:2235 (cmd_remote_connect) |
| `remote.list` | json* | OK | - | - | CONFORM | root_cli.py:2178 (cmd_remote_list) |
| `remote.login` | DELTA: extra parser option --password-stdin | NO-CHECK | OK (run()) | - | NONCONF | root_cli.py:2163 (cmd_remote_login) |
| `remote.remove` | DELTA: extra parser option --name | OK | OK (run()) | - | NONCONF | root_cli.py:2224 (cmd_remote_remove) |
| `remote.show` | DELTA: arg --fingerprint missing in parser; extra parser option --name | OK | - | - | NONCONF | root_cli.py:2201 (cmd_remote_show) |
| `receipt.ls` | DELTA: extra parser option --plan-id | OK | - | - | NONCONF | root_cli.py:1836 (cmd_receipt_ls) |
| `receipt.show` | DELTA: positional id named plan_id in parser; arg --remote missing in parser | OK | - | - | NONCONF | root_cli.py:1871 (cmd_receipt_show) |
| `receipt.wait` | DELTA: arg --timeout optional in parser but required in catalog; arg --timeout parser type float != integer | OK | - | - | NONCONF | root_cli.py:1894 (cmd_receipt_wait) |
| `mailbox.ls` | DELTA: extra parser option --module; extra parser option --version (+1) | OK | - | - | NONCONF | root_cli.py:1791 (cmd_mailbox_ls) |
| `mailbox.put` | DELTA: extra parser option --module; extra parser option --version (+2) | OK | OK (run()) | PLAN-MISSING | NONCONF | root_cli.py:1690 (cmd_mailbox_put) |
| `operator.list` | DELTA: arg --library missing in parser | OK | - | - | NONCONF | root_cli.py:1155 (cmd_operator_list) |
| `operator.show` | DELTA: positional library missing in parser; positional operator missing in parser | OK | - | - | NONCONF | root_cli.py:1176 (cmd_operator_show) |
| `module.describe` | json* | OK | - | - | CONFORM | root_cli.py:1670 (cmd_module_describe) |
| `module.help` | DELTA: extra parser option --version | OK | - | - | NONCONF | root_cli.py:1627 (cmd_module_help) |
| `module.list` | json* | OK | - | - | CONFORM | root_cli.py:1613 (cmd_module_list) |
| `mcp-token.issue` | DELTA: arg --account missing in parser; arg --scope missing in parser (+3) | NO-CHECK | OK (run()) | - | NONCONF | root_cli.py:1519 (cmd_mcp_token_issue) |
| `mcp-token.list` | DELTA: extra parser option --user; extra parser option --all | NO-CHECK | - | - | NONCONF | root_cli.py:1535 (cmd_mcp_token_list) |
| `mcp-token.revoke` | OK | NO-CHECK | OK (run()) | - | NONCONF | root_cli.py:1546 (cmd_mcp_token_revoke) |

## 3. P0 — release blockers (fix in C1.5 before freeze is lifted)

### P0-01 · `mcp-token.issue` is an unauthenticated privilege-escalation surface
Evidence: `operon/root_cli.py:1519` `cmd_mcp_token_issue` — no `require_session`, no capability check, no password
step-up; `target = args.user or caller` (`:1521`) and the key is issued for any account name
(`self.accounts.issue_mcp_key(target, ttl_days=args.days)`, `:1525`). `cmd_mcp_token_list` (`:1535`) and
`cmd_mcp_token_revoke` (`:1546`) are likewise open, so any local process can mint, enumerate and revoke agent
credentials for `owner`/`admin`.
Model requirement: MODEL §13.9 roles O/A for issue/list/revoke (MCP token is a machine principal credential),
§2.3 "every command except the anonymous set requires a session", and ticket rules for credential issuance.
Fix sketch: route all three through `authorize` with new capabilities (`("mcp-token","issue"/"list"/"revoke")`),
require a session for `list`, require owner-or-admin, add password step-up to `issue`, and emit `receipt/1` + audit.
Do not accept `--user` for an account other than the caller unless the caller is owner/admin.

### P0-02 · Authorization is skipped entirely when there is no session
Evidence: `operon/root_cli.py:969-1001` `_authorize_command`; the bypass is explicit:
```
979:        capability = cli_capability(getattr(args, "command", None), subcommand)
980:        if capability is None:
981:            return
...
985:        if self.load_session() is None:
986:            return
```
Any admin-only command in `_CLI_CAPABILITIES` therefore runs for an unauthenticated caller (fresh shell, no
`$DATA/sessions`). The comment admits the intent, but MODEL §2.3 grants anonymous only `auth.login` + public
`root.status` fields, and §13 requires authorization before the side effect.
Fix sketch: delete the sessionless return; give bootstrap its own explicit pre-session path (token-gated) and make
every other capability require a session; audit the 18 gated commands for reachability without a session.

### Correction to P0-03 (checked 16:52) — built-in receipts do exist
This section previously claimed that no built-in receipt writer exists. That was wrong. `run()` writes a
`receipt/1` for every catalog command whose `mutates` flag is true (`root_cli.py:2531-2592`), using
`_command_mutates` (`:2640-2650`, which loads `command_catalog.load_catalog()` and falls back to the
`_READ_ONLY_COMMANDS` frozenset at `:2586-2616`) and `_record_command_receipt` (`:2492-2529`), which calls
`self.receipts_store.write(command=…, target="local", state=…, plan_id="", plan_sha256="", steps=[], artifacts=[],
console=…, error=…, executor={root_id, account, build}, started_at, finished_at)`. Success, `CLIError`,
`AccountsError/MailboxError/RemoteError` and generic exceptions each record a receipt with state `succeeded` or
`failed` plus the error code. Receipt presence is therefore **30/30**, not 0/30.

What is still missing:
- (a) the authorization check runs before the `try` (`root_cli.py:2545-2546`), so a denied command writes no
  receipt even though MODEL §13 requires one — now tracked as P1-11;
- (b) the built-in receipt carries no argv hash, nonce or ticket id, so the §7.4/AC19 idempotency key remains
  unimplemented — folded into P0-04;
- (c) `_READ_ONLY_COMMANDS` must stay in sync with the catalog's `mutates` flags; any future command missing from
  both defaults to mutating (safe) but a wrong entry would silently drop a receipt.

### P0-04 · Ticket coverage is 3/13 and ticket binding is not per-argv
Evidence: only `cmd_root_backup` (`:1042`), `cmd_root_uninstall` (`:1073`) and `cmd_root_shared_mount`
(`:1101`/`:1116`) call `_require_ticket` (`:1030`) unconditionally; `cmd_root_restore` only when
`<data>/accounts/accounts.json` exists (`:1059`); `cmd_root_tls` passes `"tls.rotate"` instead of the catalog id
`root.tls` (`:1146`). No ticket at all for `account.create`, `account.delete`, `account.disable`, `account.enable`, `account.reset`, `root.mode`, `root.update`, `host.service`. Binding is purpose-only: `root_maintenance.require_ticket`
(`operon/root_maintenance.py:82-99`) → `accounts.consume_elevated(token, command_id)` (`operon/accounts.py:1274+`)
checks purpose/single-use/expiry but never the argv hash or nonce, so AC19 ("binds command, argv hash, nonce") is
not met. `elevated_used`/`elevated_expired` are not in `operon/error_codes.py`, and ticket failure maps to exit 4
(target) rather than the ticket error class.
Fix sketch: one `_ticket(args)` helper used by all 13 command-ticket commands plus `host.service`; ticket record
stores argv hash + nonce; `root.tls` uses the catalog id; register ticket error codes and exits; restore ticket
required always (fresh-install case, if it must stay, documented as an explicit exception in MODEL/GAPS first).

### P0-05 · `mailbox.put` accepts plans with no `plan` ticket
Evidence: `cmd_mailbox_put` (`root_cli.py:1690`, submit at `:1761`) calls `require_session` and then `mailbox.submit(...)` directly;
there is no capability check and no ticket validation even though `builtin.json` declares `ticket="plan"` and MODEL
§13.8 says the ticket is bound to the plan hash. The call is batched-execution's front door, so today a session can
inject arbitrary plans (including privileged module commands) without a human-signed ticket.
Fix sketch: validate the plan envelope, ticket purpose = plan hash, single-use, and enforce per-command tickets
inside the plan before submit.

### P0-06 · Role vocabulary makes MODEL §2.3 unimplementable
Evidence: catalog roles are `owner/admin/agent`; `cmd_account_create` (`:1380-1382`) passes `--role` with choices
`admin|user` (default `user`) from the parser (`root_cli.py:540`); `operon/module_cli.py:604/608` defaults to
`"user"` too. There is no `agent` principal, and a `user` role exists that the model does not define.
Model requirement: §2.3 four principals (owner, admin, agent, anonymous) and §13 matrices keyed on them.
Fix sketch: single role enum (`owner|admin|agent`), migrate the accounts store, drop `user` everywhere, require
`--role`; this unblocks the 12 unguarded commands in §6.

## 4. P1 — significant mismatches

1. **`remote.*` surface does not match the four-channel model** — parser uses `--name/--channel/--ssh-host/--ssh-user/--identity/--target/--account/--remote-root/--exec`
   (`root_cli.py:732-780`), catalog wants `NAME --channel --host --port --fingerprint`; `remote.show` has no
   `--fingerprint`. The command surface cannot express the frozen `remote-handshake/1` (four transports, fingerprint
   pinning) without flag aliases or a redesign. Evidence: argparse-introspection rows `remote.*` (see §7).
2. **12 restricted commands have no role check** — `account.list`, `account.recover`, `account.unlock`, `root.audit`, `elevated.issue`, `elevated.list`, `elevated.revoke`, `remote.connect`, `remote.login`, `mcp-token.issue`, `mcp-token.list`, `mcp-token.revoke`. Even with a session, an agent can
   read `root.audit`, list/unlock accounts, list/revoke elevated tickets, log into remotes and manage MCP tokens.
3. **`root.status` leaks root internals to anonymous callers** — `cmd_root_status` (`:1933`, payload `:1949-1950`) prints `data_root`,
   `secrets_root` and account counts; catalog roles include `anonymous`, MODEL §13.2 limits anonymous to
   `public:true` fields.
4. **`account.recover` shape is legacy** — positional `username`, extra `--new-password-stdin`, missing the
   `--set` semantics of the catalog; recovery by sha256 digest (D11) cannot be validated from the CLI surface.
5. **Error/exit-code registry drift** — `operon/error_codes.py` defines `ERROR_CODES` (50+ ids, duplicate
   `backup_invalid` key) and `EXIT_CODES` (0/2/3/4/5/6), but the CLI never consults it: 26 `CLIError` codes used in
   `root_cli.py` are absent from the registry (`forbidden`, `not_logged_in`, `invalid_plan`, `usage_error`, …), 50
   registry codes are never raised, and `forbidden` exits 3 while the registry maps `permission_denied` to 4.
   `EXIT_*` usage: OK 54, USAGE 45, TARGET 34, AUTH 14, UNIMPLEMENTED 2, REMOTE 2.
6. **Execution-family argument drift** — `receipt.show` lacks `--remote`; `receipt.wait --timeout` is an optional
   float (catalog: required integer); `mailbox.put` demands `--module/--version/--kind/--remote` (catalog: `--file`
   only); `mailbox.ls` has `--module/--version/--state` (catalog: `--json` only); `operator.list` lacks
   `--library`; `operator.show` takes one positional identifier (catalog: `LIBRARY OPERATOR`).
7. **Module family and built-ins have different anonymous semantics** — `module_cli.actor_from_session`
   (`operon/module_cli.py:593-614`) raises `not_logged_in` (exit 3) with no session, while built-ins fall through
   the P0-02 bypass; the same shell sees two different security models depending on command family.
8. **`elevated.issue` is not role-gated and its ticket is command-bound only** — `cmd_elevated_issue`
   (`:1483-1498`) requires a session + password but no capability, and tickets bind `purpose` only (P0-04).
9. **`root.audit` cannot verify or bundle** — parser (`:662`) has no `--limit/--verify/--bundle`; the model's
   audit-integrity path is unreachable from the CLI.
10. **`account.password` lost the step-up shape** — parser uses `--user` + interactive prompt instead of
    `--old/--new` (catalog), so scripted password rotation against the model contract is impossible.
11. **Permission-denied commands write no receipt** — `_authorize_command` raises before the `try` scope in
    `run()` (`root_cli.py:2545-2546`), so a `permission_denied` result never produces a `receipt/1`; MODEL §13
    requires the receipt even when the capability check fails. Fix sketch: run authorization inside the receipt
    scope and record state `denied` with the error code.

## 5. P2 — surface noise

- Positional renames: `username` vs `name` (accounts), `target` vs `mode` (`root.mode`), `plan_id` vs `id`
  (`receipt.show`), `identifier` vs `LIBRARY OPERATOR` (`operator.show`).
- Extra flags not in the catalog: `account.bootstrap --user/--recovery-file`; `root.backup --allow-running`;
  `root.update --version/--channel/--refresh/--offline/--close-jobs/--status`; `host.run --interval/--once`;
  `module.help --version`; `mcp-token.list --user/--all`; `elevated.issue --purpose`; `receipt.ls --plan-id`;
  `root.tls status` (catalog: rotate only).
- Extra commands outside the 48: `account.bootstrap-token` (parser `:518-524`, handler `:1312`), top-level
  aliases `login/logout/profile`, hidden `__remote-exec`.
- `--json` is global (`_split_globals`, `:366-397`) and therefore acceptable for the six `json*` rows; see §7.

## 6. Role enforcement matrix (48 root commands)

- Gated by `_CLI_CAPABILITIES` + `require_admin` (18): `account.bootstrap`, `account.create`, `account.delete`, `account.disable`, `account.enable`, `account.reset`, `root.backup`, `root.gc`, `root.mode`, `root.restore`, `root.shared-mount`, `root.tls`, `root.uninstall`, `root.update`, `host.run`, `host.service`, `remote.add`, `remote.remove`.
- Restricted by catalog but **ungated** (12): `account.list`, `account.recover`, `account.unlock`, `root.audit`, `elevated.issue`, `elevated.list`, `elevated.revoke`, `remote.connect`, `remote.login`, `mcp-token.issue`, `mcp-token.list`, `mcp-token.revoke`.
- Unrestricted by catalog (agent or anonymous allowed) and ungated: the remaining 18 commands — acceptable only
  after P0-02 is fixed (their handler still needs a session).
- `anonymous` is granted to: `account.bootstrap`, `root.status`, `auth.login`, `auth.profile` in the catalog;
  the CLI cannot distinguish them (no session check anywhere), so anonymous reachability equals "no session".

## 7. Method and caveats

- Evidence was produced by an argparse introspection pass over the current parser plus the frozen `builtin.json`,
  run ad hoc against the snapshot and not persisted: for every command it recorded present/handler, declared
  roles/ticket/receipt, and the diff list used in §2.
- The six `json*` rows are not drift: `_split_globals` strips `--json/--root/--token` before dispatch
  (`root_cli.py:366-397`), so `account list --json` succeeds today even though the sub-parser does not declare it.
  The honest fix is either to declare `--json` on every sub-parser or to keep the global flag and document it.
- A first pass grepped only `write_receipt|receipts.write|new_receipt` and missed
  `self.receipts_store.write`; receipts are written exclusively in `run()`. Lesson recorded: audit the
  dispatch wrapper (`run`/`main`), not only the per-command handlers.
- `operon/root_cli.py` was being rewritten during this audit (`mtime 2026-12-12T16:42:39`, sha `d76c003903dd74399becbdb345fde046717fcb98ec70d50aa2e003a841442c15`). Counts were
  recomputed at write time; if the file changes again, re-run that introspection before acting on line refs.
- `accounts.bootstrap` internals (whether a missing `--token-file` is rejected inside the store) were not executed
  — this audit is static and does not run privileged commands. The parser/catalog drift is nevertheless real: the
  catalog declares `--token-file` required, the parser makes it optional and adds `--user`.
