# Operon 0.0.0 — User journey audit

Status: Phase A design-closure audit (D18) · Auditor: `audit-journeys` · Date: 2026-12-12
Requirement: `docs/design/OPERON-0.0.0-GOALS.md` (rev 2), with
`docs/design/OPERON-MODEL-6.0.0.md` supplying semantics the goals do not restate
(goals §0, lines 4–7). Where the two disagree, the goals win for 0.0.0.
Tree under audit: current Working copy of the Operon monorepo (`git` main,
modified `README.md`/`frontend/*`/`docs/*`; `operon/root_cli.py` is an
in-progress 0.x root CLI on top of a 6.x tree).
Read-only audit: the only file created is this one. No source or test was
modified. No application was launched and no test was executed; every statement
about current code is a static read and is cited. Claims that depend on running
code or on a surface I could not inspect are marked **UNVERIFIED**.

This file answers the four questions the contract asks of the journeys audit:
whether 26+ user journeys close against the design (§3–§4), where the design
contradicts itself or omits a primitive (§5), whether the §10 trial-guide
outline covers every operation and is followable by a novice (§6), and a
severity-ranked gap table (§7).

---

## 0. Summary

| Metric | Value |
| --- | --- |
| Journeys simulated | **32** |
| `PASS` | **14** |
| `FAIL` | **14** |
| `UNKNOWN` | **4** |
| P0 gaps | **6** |
| P1 gaps | **13** |
| P2 gaps | **7** |

A `PASS` here means the *design* supplies a surface and a primitive for every
step and no contract text contradicts the journey; it does **not** claim the
current tree implements it. A `FAIL` means at least one required step has no
surface, or two contract clauses cannot both be true. `UNKNOWN` means the
design is silent on a load-bearing detail, or the only available
implementation cannot be verified; it is never counted as a pass.

### Top P0 blockers

1. **No single first-admin path** (`J-01`, journeys J01–J03). The installer is
   said to generate the admin (`OPERON-MODEL-6.0.0.md:91,232`), the CLI is told
   to expose `account bootstrap` (`GOALS.md:88`), and the guide is told to have
   the novice create the admin in the UI (`GOALS.md:313`). Three incompatible
   answers; the clean-install journey cannot say what the user sees.
2. **Remote authority has no exchangeable credential** (`J-02`, J21–J25).
   D9 removes grants and forbids storing the peer password (`GOALS.md:83`);
   D8 defines only a root-key request signature (`GOALS.md:82`); no 0.0.0 text
   defines the session/token a client root uses on the second and later
   requests. After `remote add`, the remote run cannot authenticate.
3. **Elevated tickets have no issuance surface and the wrong binding domain**
   (`J-03`, J04, J27, J31, J32). D10 says the user signs a ticket in UI or CLI
   and it is consumed at mailbox write (`GOALS.md:84`), but D14 has no
   `elevated`/ticket command (`GOALS.md:88`) and AC10 requires tickets for
   account creation, root update/uninstall and mode change (`GOALS.md:242-244`)
   — root built-ins that never enter a mailbox and have no plan hash.
4. **The allowed local asset reference has two mutually exclusive roots**
   (`J-04`, J19–J20). D5 says local references must resolve *outside* root
   data/root/release/cache/secrets and AC6 repeats “outside the root”
   (`GOALS.md:79,230-232`); the model says a local source must be normalized
   *inside* `$DATA/workspaces/<account>/` (`OPERON-MODEL-6.0.0.md:159`), which
   is inside data. A novice cannot know where to put the file.
5. **Recovery is simultaneously hidden and required teaching** (`J-05`, J06).
   D11 forbids docs from mentioning that a recovery password exists
   (`GOALS.md:85`), while D15/AC14/AC15 require the guide to cover every
   failure and a novice to recover unaided (`GOALS.md:89,250-257`), and §10.4
   asks the guide to include “recovery path (without naming the mechanism)”
   (`GOALS.md:314`). There is no recovery screen or command in D12/D14.

A sixth P0 is in the gap table: **two versions of one slot are impossible**
under D1/D3/§1.2 (`J-06`, J17) while AC5 and §10.8 require them. See §5 C09.

### How to read each journey

Each journey has: persona, preconditions, the design text it tests, a numbered
step table with the surface (`UI`, `CLI`, `MCP`, `installer`, `filesystem`),
the expected artifact or visible result, failure modes, convenience notes
(step count, ambiguity, dead ends), a status line with the decisive reason, and
the evidence used. `PRESENT`/`NON-CONFORMING`/`MISSING`/`UNVERIFIED` labels
follow the audit programme in `GOALS.md:173-181`.

---

## 1. Method, evidence boundary, and baseline

### 1.1 Read in full

- `docs/design/OPERON-0.0.0-GOALS.md` (345 lines).
- `docs/design/OPERON-MODEL-6.0.0.md` (278 lines).
- `docs/design/ACTION-CATALOG-2026-12-11.md` (208 lines) and the headings of
  `USER-ACTION-MATRIX-2026-12-11.md` / `USER-FLOW-SIMULATION-2026-12-11.md`
  (the prior matrices use J1–J12 and persona groups A–E; this audit uses a new
  J01–J32 set and does not silently inherit their verdicts).
- `operon/root_cli.py` (2,118 lines, parser and every `cmd_*` handler cited;
  in-progress 0.x root CLI).
- `operon/accounts.py` (1,188 lines, account/session/recovery/lockout paths).
- `operon/root_modules.py` (952 lines, module dispatch table and handlers).
- `operon/root_remote.py` (566 lines, channels and transport).
- `operon/mailbox.py` (plan-type list, mailbox layout, receipt kernel).
- `operon/capsule/service.py` (import/export/verify entry points, read by grep
  and surrounding ranges; the 0.0.0 root handlers do not expose them).
- `installer/` contents (`Program.cs`, `InstallEngine.cs`, `InstallFiles.cs`,
  `InstallUpgrade.cs`, `SetupInvocation.cs`, `OperonSetup.csproj`, manifest).
- `frontend/src/App.tsx` (1,992 lines), `frontend/src/Login.tsx`,
  `frontend/src/RemotePanel.tsx`, and the component inventory.
- `docs/audit/0.0.0/cli.md` was present when this audit started; it is a peer
  audit, not evidence for journey behaviour. Where it exposed a code path I
  had not opened (`root_cli.py` session bypass at `:833-834`), I re-read the
  code before citing it.

### 1.2 Not done

- No `operon` process was started; no UI was rendered; no MCP client was run;
  no installer was executed; no test suite was run. Installer, UI and remote
  behaviour that depends on execution is `UNVERIFIED` and is not used to mark
  a journey pass.
- macOS and Linux hosts were not available; the macOS packaging journey is
  design-only (`GOALS.md:264`).
- The 0.0.0 implementation does not exist yet (`docs/design/OPERON-MODEL-0.0.0.md`
  and `docs/trial/` are absent; `docs/audit/0.0.0/` was empty except for the
  peer `cli.md`). Current-code findings therefore describe the 6.x baseline
  and the partial 0.x `root_cli`, not a shipped 0.0.0.

### 1.3 Baseline state that affects every journey

| Area | Baseline | Evidence |
| --- | --- | --- |
| Version | 6.0.0; no 0.0.0 reset yet | `operon/version.py:12` (peer audit), `root_remote.py:17` |
| Root CLI | 12 top-level parsers, 34 leaf commands: accounts, login, module, mailbox, receipt, root status/mode/audit/update, remote, grant, help | `operon/root_cli.py:480-650` |
| Missing D14 nouns | no `slot`, `library` (native), `run`, `graph`, `capsule`, `asset`, `env`, `mcp-token`, `root backup/restore/uninstall` | `root_cli.py:498-650`; no such parser |
| Modules | 9 manifests: slot-installer, library-installer, asset, graph, capsule, run, env, slot-pack, slot-run | `operon/root_modules.py:58-125` |
| Slot install | handler installs a **tree** and returns `tree_fp`, not `<data>/slots/<name>/<version>` | `root_modules.py:544-615`; D3 `GOALS.md:77` |
| Run | `run` handler calls `CapsuleService.run`, but returns `executed=False`; **no cancel handler** | `root_modules.py:493-520,887-900` |
| Capsule | only `build` is dispatched; `capsule-import`/`capsule-export` are accepted plan types with no handler | `root_modules.py:887-900`; `mailbox.py:31-53` |
| Slots/run | `slot-run` is a declared non-implementation | `root_modules.py:54,112` |
| Accounts | bootstrap generates the first admin + one-time password + a per-user fallback file; lockout 5/15 min; `unlock` present | `accounts.py:674-691,69,796-810` |
| Recovery | `recovery_login` compares the literal fallback and clears lockout; **plaintext constant is in code** | `accounts.py:69,911-960` |
| Sessions | mutating root commands skip authentication when no session exists (“installation owner”) | `root_cli.py:820-850`; the peer CLI audit reaches the same conclusion |
| Remote | only `ssh` and `loopback` transports; `https`/`vpn` raise `remote_unsupported_channel`; profiles are 6.0.0, no password field | `root_remote.py:62-66,40,445,541`; `root_cli.py:599-607` |
| Grants | still present and required for remote mailbox writes | `root_grants.py`; `root_cli.py:1916-1921` |
| Installer | C# desktop setup only; no Inno `.iss` found; `scripts/install.ps1` exists but the model's `-Dir` wrapper contract is unverified; no `admin-password.txt` producer found | `installer/` listing; `scripts/install.ps1` path; targeted grep found no password-file string |
| UI | 6.x canvas studio shell; no 0.0.0 fixed-shell pages for accounts, slot installer, mcp-token or backup/restore; its remote/library panels are 6.x-specific | `frontend/src/App.tsx` imports and `SettingsPage.tsx` scan; `Login.tsx` has password only, no recovery |
| Trial docs | absent | `docs/trial/` does not exist |

---

## 2. Personas

| Id | Persona | What they know | What they must be able to do |
| --- | --- | --- | --- |
| P1 | **First-time admin** | Can install software and open a terminal if told how | Install, create the first account, author one graph, run locally, find the receipt |
| P2 | **Returning operator** | Used the product yesterday | Sign in, resume a run, read logs, change a password |
| P3 | **Second user** | Invited by the admin; no admin rights | Sign in, author/run own graphs, see own results only |
| P4 | **Agent operator** | Configures an MCP client | Issue a token, let an agent list modules and run a capsule, revoke |
| P5 | **Remote peer root** | Runs a second root and an account there | Add a peer over each channel, run remotely, fetch the receipt |
| P6 | **Auditor / support** | Reads logs and receipts, not the source | Follow a failed run to its cause; collect a support bundle |
| P7 | **Package author** | Writes operators/libraries/slots | Build a library wheel and a slot package, install both |

---

## 3. Journey matrix

Status key: `P` = PASS, `F` = FAIL, `U` = UNKNOWN. Gap ids point to §6.

| # | Journey | Persona | Surfaces | Status | Primary gap |
| --- | --- | --- | --- | --- | --- |
| J01 | Clean-machine install (Windows) | P1 | installer, CLI | F | J-01 |
| J02 | First launch and sign-in | P1 | UI | F | J-01 |
| J03 | Admin account creation | P1 | CLI, UI | F | J-01 |
| J04 | Second account and role | P1/P3 | CLI, UI | F | J-03 |
| J05 | Password change | P2 | CLI, UI | P | — |
| J06 | Recovery path | P2 | UI, CLI | F | J-05 |
| J07 | Lockout after 5 failures + unlock | P2/P1 | CLI | P | — |
| J08 | Graph authoring | P1 | UI, CLI | P | J-19 |
| J09 | Capsule build | P1 | CLI | P | — |
| J10 | Capsule import from another root | P5 | CLI | F | J-07 |
| J11 | Local run | P1 | CLI, UI | P | — |
| J12 | Preflight failure: missing slot | P1 | CLI, UI | P | J-20 |
| J13 | Preflight failure: missing asset | P1 | CLI, UI | P | — |
| J14 | Preflight failure: path escape | P1/P6 | CLI | P | — |
| J15 | Run cancel | P2 | CLI, UI | P | — |
| J16 | Resume after root crash | P2 | CLI | U | J-09 |
| J17 | Slot install, second version, uninstall | P7 | CLI | F | J-06 |
| J18 | Library build + install | P7 | CLI | P | — |
| J19 | Asset local reference (allowed) | P1 | CLI, UI | F | J-04 |
| J20 | Asset local reference (forbidden) + cross-root | P1/P5 | CLI | P | J-04 |
| J21 | Remote peer via loopback | P5 | CLI, UI | F | J-02 |
| J22 | Remote peer via ssh | P5 | CLI, UI | F | J-02 |
| J23 | Remote peer via https | P5 | CLI, UI | U | J-08 |
| J24 | Remote peer via vpn | P5 | CLI, UI | U | J-08 |
| J25 | Remote run + receipt fetch | P5 | CLI, UI | F | J-02 |
| J26 | MCP token issue → agent run → revoke → rejected | P4 | CLI, MCP | P | — |
| J27 | Elevated ticket for account creation | P4/P6 | UI, CLI, MCP | F | J-03 |
| J28 | Disabled account | P1/P6 | CLI, UI | P | — |
| J29 | Backup | P1 | CLI | P | J-21 |
| J30 | Restore on a fresh install | P1 | CLI, installer | U | J-11 |
| J31 | Upgrade | P1 | installer, CLI, UI | F | J-03 |
| J32 | Uninstall with/without data | P1 | installer, CLI | F | J-10 |

---

## 4. Journeys

### J01 — First install on a clean Windows machine

**Persona:** P1, first-time admin, no prior Operon data, no Python.
**Preconditions:** Windows 10/11 x64, user-level install allowed, no existing
`%LOCALAPPDATA%\Operon` or `ProgramData\Operon`, network for download.
**Design promise:** one payload, three wrapper installers; Windows is Inno
`OperonSetup-x64.exe`, user-level default, directory selectable, silent
`/VERYSILENT /DIR=...`; silent initialisation writes `admin-password.txt`
(current-user ACL) which is deleted at first successful login or password
change; download, verify `.sha256`, then install; corrupt package refused
(`OPERON-MODEL-6.0.0.md:229-237`); release manifest lists every artifact with
sha256 (`GOALS.md:249`).

| # | Surface | Step | Expected result / artifact |
| --- | --- | --- | --- |
| 1 | browser | Download `OperonSetup-x64.exe` and its `.sha256` from the release pointer | Two files; the guide must state the expected names and sizes |
| 2 | filesystem | Verify the checksum with the platform tool the guide names | Match; a mismatch stops the install |
| 3 | installer | Launch the wizard; choose the default user-level directory | Wizard pages with a directory field; no UAC for user-level |
| 4 | installer | Complete; launch once | `$ROOT` populated; `root-manifest.json` and `installation.json` report 0.0.0; data/secrets roots chosen |
| 5 | CLI | `operon version --json` | `0.0.0`, protocol set, build int; `GOALS.md:40` |
| 6 | filesystem | Locate the initial administrator credential | **Undefined by D14/§10.4:** either `admin-password.txt` (model §10.1) or a bootstrap prompt (D14) or a UI form (§10.4) |
| 7 | CLI | `operon root status --json` (diagnostic) | Root/data/secrets paths, account count, mailbox backlog; current handler `root_cli.py:1388` |

**Expected artifacts:** installed `$ROOT`; `root-manifest.json`;
`installation.json`; `admin-password.txt` only if the model path is chosen;
`operon version --json` output.

**Failure modes:** wrong architecture; blocked download; checksum mismatch
(refuse, no partial install); antivirus quarantine; non-writable chosen
directory; port already bound (loopback only, model §2.1); missing VC++
runtime (not specified); installer leaves a `C:` temp file (forbidden except
self-extract, model §10.1).

**Convenience notes:** roughly 7 steps plus download; the wizard is described
but no screenshot/ASCII is in the contract. Dead end at step 6: the design
never says where the first credential comes from, so the guide cannot write
“what you should see”. A second caveat: D17/§7 allow macOS to be built
externally when no host is available; the guide’s per-platform section must
then mark the macOS build as external (not locally tested), or the trial build
is Windows/Linux-only.

**Status:** `FAIL` — J-01: first-admin credential origin is contradictory
(D14 `bootstrap` vs model §2.3/§10.1 generated password vs §10.4 UI creation).
Installer design is otherwise coherent (D17, model §10.1) but the current tree
has no Inno `.iss` and no `admin-password.txt` producer found (`installer/` is C#
only; `scripts/install.ps1` exists but its wrapper contract is unverified; targeted
grep found no password-file string), so the baseline is `MISSING`/`NON-CONFORMING`.

**Evidence:** `GOALS.md:75` (D1), `:88` (D14), `:91` (D17), `:216-219` (AC1),
`:309-311` (§10.3); `OPERON-MODEL-6.0.0.md:229-237`; `installer/` listing;
`root_cli.py:1388` and `:30-35`.

---

### J02 — First launch and sign-in

**Persona:** P1 immediately after J01.
**Preconditions:** installed root; no session; the admin credential from J01.
**Design promise:** fixed shell with window, login, top bar, side nav and
receipts/log drawer (`GOALS.md:86`); login requires a password (`GOALS.md:104`);
sessions idle 24 h / absolute 7 d; disable/delete/reset/password change revoke
immediately (`OPERON-MODEL-6.0.0.md:104`); the guide must show the launch and
sign-in with exact clicks (`GOALS.md:313`).

| # | Surface | Step | Expected result / artifact |
| --- | --- | --- | --- |
| 1 | OS | Launch the installed app | Window or browser opens the local root; no remote origin |
| 2 | UI | See the login page | Username + password fields; current `Login.tsx` has exactly these and no recovery link |
| 3 | UI | Enter the admin username/password from J01 | Session cookie/token; top bar shows the account |
| 4 | CLI | Cross-check `operon profile --json` | Current session account/expiry; current handler `root_cli.py:1051` |
| 5 | UI | Close and reopen the app | Session restored until idle/absolute expiry; password not re-asked inside the window |
| 6 | UI | Log out, then sign in again | Logout clears the session; second login succeeds |

**Expected artifacts:** a signed session (token in the local session store);
`profile` output; no password in any file or log (`GOALS.md:86,104`).

**Failure modes:** no account exists (J03 path not completed); wrong password
(5 failures → J07); account disabled (J28); lockout; session store unwritable;
system clock skew; browser points at a remote root (D8 forbids; UI must not
offer it); stale session after upgrade.

**Convenience notes:** 6 steps. Ambiguity: the design does not say whether the
desktop shell injects the session (the current `Login.tsx` comment says the
desktop shell may re-inject it) or whether the browser is the only surface;
`GOALS.md:86` says “window” but §9 says “browser”. A novice on a headless
server has no first-run UI at all, yet §10.2 admits server installs.

**Status:** `FAIL` — J-01: if the installer generates the admin, step 2 can
work; if `bootstrap` is the only path, no account exists and the UI has no
bootstrap form. D12 lists an accounts editor but it presupposes an authenticated
admin. The login screen has no recovery affordance (J06).

**Evidence:** `GOALS.md:86,104,313`; `OPERON-MODEL-6.0.0.md:90-98,104`;
`frontend/src/Login.tsx:6-59`; `root_cli.py:1051`.

---

### J03 — Administrator account creation

**Persona:** P1, first run; later the same journey is used by an admin to
create a replacement administrator.
**Preconditions:** clean data dir (`bootstrap` requires zero accounts,
`accounts.py:674-681`) **or** installer-created account.
**Design promise:** D14 exposes `account bootstrap`; the first install
generates an administrator with a 16-character CSPRNG password shown once
(model §2.3); §10.4 tells the novice to create the admin account in the UI;
AC3 accepts a fresh data dir and requires bootstrap + login.

| # | Surface | Step | Expected result / artifact |
| --- | --- | --- | --- |
| 1 | UI | Open first run | **No defined state:** login form, “create admin” form, or a password file? |
| 2 | CLI | `operon account bootstrap --user admin` (alternative path) | One-time 16-char password printed once; admin account active; audit `bootstrap` |
| 3 | CLI | `operon login --user admin` (password prompt or stdin) | Session token; role admin |
| 4 | UI | Sign in as admin | Accounts editor reachable; top bar role |
| 5 | CLI | `operon account list --json` | Exactly one admin; no password/hash fields |
| 6 | filesystem | Check `$SECRETS` and logs | No plaintext password; fallback file only if the model path is retained (D11 forbids it) |

**Expected artifacts:** `accounts.json` with the admin record; one-time
password displayed once; audit entry; session.

**Failure modes:** installer already created an account → `bootstrap_exists`
(`accounts.py:680-683`); bootstrap race between two terminals; weak/blank
username; password policy rejection; `$SECRETS` not writable; audit chain
unwritable; user loses the one-time password before first login (no reset path
without a second admin).

**Convenience notes:** 3–6 steps depending on path. The dead end is structural:
the design promises three different first-admin origins. A novice cannot know
whether to open the app or a terminal. The current CLI prints the password to
the stream (`root_cli.py:868-884`), which is acceptable as “shown once” but
conflicts with D14's “no password on argv” only if the guide copies it;
`--password-stdin` exists for login (`root_cli.py:521-527`).

**Status:** `FAIL` — J-01: D14 vs model §2.3/§10.1 vs §10.4. Also `bootstrap`
is not in the §10.4 guide steps at all, so the CLI-only path is undocumented.

**Evidence:** `GOALS.md:88,313`; `OPERON-MODEL-6.0.0.md:91,232`;
`accounts.py:674-691`; `root_cli.py:886-893`; AC3 `GOALS.md:220-221`.



### J04 — Second account and role

**Persona:** P1 admin creates P3; P3 then tries an admin-only action.
**Preconditions:** admin signed in; zero or more existing accounts; `alice`
does not exist.
**Design promise:** roles are `admin` and `user` (`OPERON-MODEL-6.0.0.md:92`);
admins manage accounts, users cannot install slots/libraries or manage accounts
(`:93-94`); CLI has `account create` (`GOALS.md:88`); AC10 requires a
human-signed ticket for account creation (`GOALS.md:242-244`); D12 has a
built-in accounts editor (`GOALS.md:86`).

| # | Surface | Step | Expected result / artifact |
| --- | --- | --- | --- |
| 1 | CLI | Admin `operon account create alice --role user` | One-time password shown once; `alice` active with role `user`; audit `create`; current flag exists at `root_cli.py:508` |
| 2 | CLI | Ticket gate | AC10 requires a human-signed elevated ticket; **no command exists to issue one** (`J-03`) |
| 3 | CLI | `operon account list --json` | Two accounts; no hashes/passwords; role visible |
| 4 | UI | Open accounts page as admin | Table of accounts with create/disable/reset/delete actions; **page absent in the current shell** (`J-12`) |
| 5 | CLI | `operon login --user alice` with the one-time password | Session with role `user` |
| 6 | CLI | Alice tries `account list` / a slot install | `require_admin` denial with a stable code; current `_authorize_command` only enforces when a session exists (`root_cli.py:820-850`) |
| 7 | CLI | Admin promotes Alice to admin | **No `account role` command in D14 and no role field on `account create` in D14 text**; only `--role` at creation (current) |

**Expected artifacts:** second account record; one-time password; audit
entries; a role-scoped session. There is no role-change artifact.

**Failure modes:** duplicate username (`account_exists`); invalid role
(`role_invalid`); weak/generated password lost; ticket missing (design);
admin creates a second admin and loses track of which one holds recovery;
user tries an admin command through MCP without scope.

**Convenience notes:** 7 steps, but step 2 blocks the whole journey as
designed. Role *change* after creation is not in D14 at all, so a mistaken
`--role user` can only be fixed by delete/recreate (losing the account's data),
or by an undocumented direct edit. The current CLI also allows account
creation with **no session at all** when the local session file is absent
(`root_cli.py:820-850`), which is a local-security hole independent of the
design.

**Status:** `FAIL` — J-03: account creation is declared dangerous and
ticket-gated, but the ticket surface is missing; the role-change path is also
absent from D14. The role model itself is coherent.

**Evidence:** `GOALS.md:83,86,88,242-244`; `OPERON-MODEL-6.0.0.md:92-95`;
`root_cli.py:508,914-921,820-850`; `accounts.py:694-720`.

---

### J05 — Password change

**Persona:** P2 returning user (and P1 admin changing their own password).
**Preconditions:** signed-in account; knows the current password; the fallback
may still exist if no password was ever changed.
**Design promise:** `account password` (self, current password, audit); any
primary-password change deletes the fallback; sessions are revoked
(`OPERON-MODEL-6.0.0.md:96-97,104`); D14 lists `account password`
(`GOALS.md:88`); UI accounts editor (`GOALS.md:86`).

| # | Surface | Step | Expected result / artifact |
| --- | --- | --- | --- |
| 1 | CLI | `operon account password` | Prompts current, new, repeat; never takes the password on argv (`root_cli.py:989-1005`) |
| 2 | CLI | Enter a weak or mismatched new password | `password_mismatch` / policy error; nothing written |
| 3 | CLI | Enter a valid new password | `password_changed`, `sessions_revoked: true`; audit `password-change`; fallback deleted |
| 4 | CLI | Use the old password | `invalid_credentials`; a failed attempt increments the counter |
| 5 | CLI | Sign in with the new password | New session; old token rejected |
| 6 | UI | Change password from the accounts page | Same command through the command channel; **page absent in the current shell** |

**Expected artifacts:** updated password hash in `accounts.json`; deleted
`$SECRETS/fallback/<user>.json`; audit entry; revoked session records.

**Failure modes:** wrong current password; new password equals the fallback
(`password_reserved`, `accounts.py:194-196`); new password too short/weak;
session store not writable; change made while a run is in flight (sessions
revoked, but the run continues under the old actor — the design does not say
whether a run is cancelled); admin changes a *different* user's password via
`account reset`, which returns a new one-time password instead.

**Convenience notes:** 6 steps; three prompt lines is the current UX (peer CLI
audit G-19 asks for `--password-stdin`). No dead end in the design. A P2
ambiguity: D14 says every command has `--json`, but an interactive password
prompt plus `--json` is not defined; the current parser strips `--json` before
argparse.

**Status:** `PASS` — the design supplies the command, the session/revocation
rule and the fallback deletion rule; implementation is `PRESENT` in
`accounts.py` and `root_cli.py`, UI page `MISSING` (J-12, not a journey
blocker because CLI covers it).

**Evidence:** `GOALS.md:86,88`; `OPERON-MODEL-6.0.0.md:96-97,104`;
`accounts.py:820-829`; `root_cli.py:989-1013`.

---

### J06 — Recovery path

**Persona:** P2 who forgot the admin password, or P1 locked out of the only
admin account.
**Preconditions:** at least one admin account; the user cannot sign in; the
recovery mechanism is not documented.
**Design promise:** the recovery password is stored only as a SHA-256 digest
constant in the account module; matching input grants the recovery login; the
plaintext never appears in code comments, docs, tests, logs or chat; docs never
mention that a recovery password exists; the login writes an audit event
without revealing the mechanism (`GOALS.md:85`). The guide must nevertheless
include a “recovery path (without naming the mechanism)” (`GOALS.md:314`), and
AC14/AC15 require every failure path and a novice reaching account recovery
(`GOALS.md:250-257`).

| # | Surface | Step | Expected result / artifact |
| --- | --- | --- | --- |
| 1 | UI | On the login page, find the recovery affordance | **No affordance is specified in D12 or §10.4**; current `Login.tsx` has username/password only |
| 2 | CLI | Look for a recovery command | **No `recovery-login` in D14** (`GOALS.md:88`); only the embedded `Accounts.recovery_login` exists (`accounts.py:911`) |
| 3 | docs | Read the guide | D11 forbids the guide from saying recovery exists; §10.4 simultaneously requires it |
| 4 | UI/CLI | If the hidden mechanism is known, enter the recovery password | A recovery-flagged session; audit `recovery-login`; alert |
| 5 | CLI | After recovery, change the password | New password; fallback deleted; sessions revoked |
| 6 | CLI | Try recovery again after the password change | Must fail; reset must never recreate the fallback (`OPERON-MODEL-6.0.0.md:97`) |

**Expected artifacts:** a recovery session, an audit record and an alert; a
deleted fallback after the next password change. None of these is reachable
from a documented surface.

**Failure modes:** recovery password lost (no second path); digest rotation
requires a new build; the account was disabled (recovery_login rejects,
`accounts.py:922-925`); recovery bypasses lockout (the current
`recovery_login` clears `failures` and `locked_until`, `accounts.py:937-940`),
so an attacker who knows the recovery password defeats the 5-failure lockout;
the recovery digest is unsalted SHA-256 (risk accepted in `GOALS.md:285-288`).

**Convenience notes:** the journey is one step long only if the user already
knows the secret. For a novice it is impossible: the guide cannot name the
mechanism, the login page has no link, and the CLI has no verb. This is not a
“hidden convenience”; it is a dead end.

**Status:** `FAIL` — J-05: D11 (hide) is irreconcilable with D15/AC14/AC15 and
§10.4 (teach), and no UI/CLI surface exists for the recovery login. The current
implementation also violates D11's digest-only rule with a plaintext constant
(`accounts.py:69`) and a per-user fallback hash file (`accounts.py:430-439`).

**Evidence:** `GOALS.md:85,89,250-257,285-288,314`;
`OPERON-MODEL-6.0.0.md:97,98`; `accounts.py:69,430-439,911-960`;
`frontend/src/Login.tsx:6-59`.

---

### J07 — Lockout after 5 failures and unlock

**Persona:** P2 who mistypes the password five times; P1 admin who unlocks.
**Preconditions:** active account; known username; no session.
**Design promise:** five failures lock the account for 15 minutes; lockout is
per account + source with exponential backoff; an administrator clears it with
`account unlock` (CLI/OS access, audited); auto-unlock after 15 minutes; a
sole-admin lockout is accepted risk 11 (`OPERON-MODEL-6.0.0.md:98`); AC3
requires the lockout and a clock-injectable unlock (`GOALS.md:220-221`).

| # | Surface | Step | Expected result / artifact |
| --- | --- | --- | --- |
| 1 | CLI/UI | Enter a wrong password five times | First four: `invalid_credentials` with a retry hint; fifth: `account_locked` |
| 2 | CLI | Inspect the error | `locked_until`, `retry_after` (current `accounts.py:885-900`) |
| 3 | CLI | Sixth attempt before expiry | `account_locked`; no password verification |
| 4 | CLI | Admin `operon login`, then `operon account unlock alice` | Account unlocked; audit `unlock`; current handler `root_cli.py:978-986` |
| 5 | CLI | Alice logs in correctly | Success; failure counter cleared |
| 6 | CLI | Alternative: wait 15 minutes | Auto-unlock; login succeeds; no admin action |
| 7 | CLI | Check audit | Login failures, lock, unlock all recorded |

**Expected artifacts:** `locked_until` in `accounts.json`; audit entries;
successful session after unlock or expiry.

**Failure modes:** the only admin is locked (risk 11): `unlock` needs a CLI/OS
session; if the CLI also refuses because there is no session, the operator must
use the recovery password (J06) or wait 15 minutes. D14 does not say whether
`account unlock` is allowed before login; the current `_authorize_command`
allows it when no session exists (installation-owner rule). Clock skew changes
the window. A disabled account stays disabled after unlock.

**Convenience notes:** 7 steps; no dead end for a non-sole admin. For a sole
admin the design's only documented escape is 15 minutes of waiting or the
hidden recovery. The design does not put “unlock” in the UI (D12 accounts
editor would be the natural home), so a desktop-only admin needs a terminal.

**Status:** `PASS` — the design closes with a CLI command and an auto-unlock;
the sole-admin UX is P2 (J-23), and the recovery bypass is a P1 security
caveat noted in J06.

**Evidence:** `GOALS.md:220-221`; `OPERON-MODEL-6.0.0.md:98`;
`accounts.py:833-900,978-986`; `root_cli.py:978-986`.

---

### J08 — Graph authoring

**Persona:** P1; P7 later imports operators.
**Preconditions:** a library installed (operators visible); no graph yet;
signed-in user.
**Design promise:** built-in graph editor (`GOALS.md:86`); graph nodes store
only `{library, library_version, operator}`; the UI/CLI only lets the user pick
“library:version + operator”; the operator manifest's slot block is
authoritative; a graph with mixed slot versions is rejected at authoring
(`OPERON-MODEL-6.0.0.md:167-172`); save/update uses `expected_revision`
(`:174`); CLI has `graph save/delete/list` (`GOALS.md:88`); §10.5 promises
create, add operators, **wire ports**, save, version, import/export and
validation errors (`GOALS.md:315`).

| # | Surface | Step | Expected result / artifact |
| --- | --- | --- | --- |
| 1 | UI | Open the graph editor; create a graph | Empty canvas/document with a name and revision |
| 2 | UI | Add an operator from the installed library | Node carries library:version + operator; slot derived, not chosen |
| 3 | UI | Set literal parameter values | Values stored on the node; no variables or edges carrying data |
| 4 | UI | Add a second operator from a library whose operator declares a different slot protocol | Rejected at authoring with `mixed_slot_versions` (or `slot_invalid` if the declaration is missing) |
| 5 | UI/CLI | Save | Revision increment; a stale save returns a revision conflict, not last-write-wins |
| 6 | CLI | `operon graph list --json` | Graph id, name, revision, node count |
| 7 | CLI | `operon graph save --file graph.json --expected-revision N` | New revision or conflict |
| 8 | UI | “Wire ports” as §10.5 instructs | **Undefined:** the model says there is no inter-node data transfer; any edge would be decorative |
| 9 | UI/CLI | Import/export a graph as §10.5 promises | **No command in D14**; only save/delete/list |

**Expected artifacts:** a graph document under the data area with a revision,
node list and literal params; a conflict error on stale writes.

**Failure modes:** library not installed (`library_not_installed`); operator
manifest unreadable/without slot declaration (`slot_invalid`); mixed protocols
(`mixed_slot_versions`); stale revision; duplicate node ids; parameter type
mismatch; a graph saved with an operator that later disappears (the design
says the graph is static, but no “broken graph” state is defined).

**Convenience notes:** 9 steps. “Wire ports” is a novice trap: the graph is an
ordered step list, not a dataflow canvas. The guide must either drop that word
or show exactly what a port means. Import/export is promised by §10.5 but has
no CLI; a user must copy files by hand. The current UI is a 6.x canvas studio,
not the fixed 0.0.0 shell, so the editor is `NON-CONFORMING` as a baseline.

**Status:** `PASS` for authoring/save/list (design closes); P1 caveats J-19
(wire/no-dataflow contradiction and missing graph import/export).

**Evidence:** `GOALS.md:86,88,315`; `OPERON-MODEL-6.0.0.md:167-174`;
`root_modules.py:402-430` (graph handlers); `root_cli.py:234-236`.

---

### J09 — Capsule build

**Persona:** P1/P2 who authored J08.
**Preconditions:** saved graph; installed libraries for its operators; an
environment lock (or a way to create one).
**Design promise:** capsule carries graph hash, ordered steps (operator ref +
pinned slot `{name, protocol}`), the sorted union of required slot protocols,
`sdk {required: operator-sdk/1}`, environment lock hash/reference, declarative
requirements; it does **not** embed an asset plan; id `cap1_<sha>`; build
refuses an operator without a slot declaration (`GOALS.md:78`); `capsule
build` is a module command (`GOALS.md:99`); CLI `capsule build`
(`GOALS.md:88`); §10.6 asks for the required slot protocols view and the
environment lock (`GOALS.md:318`).

| # | Surface | Step | Expected result / artifact |
| --- | --- | --- | --- |
| 1 | CLI | `operon capsule build --graph <id>` | Capsule written under the capsule store; `capsule_id` printed |
| 2 | CLI | Inspect the header | graph hash, ordered steps, sorted slot protocol union, sdk, env-lock hash/ref, requirements; no asset plan |
| 3 | CLI | Try a graph with an operator whose manifest has no slot block | Build refuses (`slot_invalid` / equivalent) |
| 4 | CLI | Try a graph with mixed protocols | Build rechecks and refuses (`mixed_slot_versions`) |
| 5 | CLI | `operon capsule verify <id>` | Integrity check passes; tampered payload fails |
| 6 | CLI | `operon module describe capsule --json` | Command/argument schema (D13); current `module describe` lacks command schema (peer CLI G-13) |
| 7 | filesystem | Find the capsule artifact | Path is not stated in D14; the user must discover the store |

**Expected artifacts:** one capsule manifest with `capsule/1` and id
`cap1_<sha>`; a verify result; a receipt for the build.

**Failure modes:** graph unknown; graph revision not the one expected; operator
slot declaration missing; mixed protocols; environment lock missing (the
design does not say whether build creates it or requires it); asset
requirements unresolvable at build time (D4 says requirements are declarative,
so build should not resolve them); disk full.

**Convenience notes:** 7 steps. The environment-lock ordering is a P2
ambiguity: the catalog has `env lock` (`GOALS.md:101`) but D4 only says the
capsule *carries* a lock; a novice cannot tell whether to run `env lock` first
or whether `capsule build` does it. The artifact path is also unstated, which
matters for J10 (import/export) and for the guide's “where files live” promise
(§10.5).

**Status:** `PASS` — the design supplies build, the header fields, the refusal
rules and verify; env-lock ordering and artifact path are P2 documentation
gaps, not closure blockers.

**Evidence:** `GOALS.md:78,88,99,101,318`; `OPERON-MODEL-6.0.0.md:176-184`;
`root_modules.py:470-490` (capsule build); `mailbox.py:31-53` (plan type).

---

### J10 — Capsule import from another root

**Persona:** P5 who received a capsule from root A and wants to run it on B.
**Preconditions:** root B installed and signed in; a capsule file from A; B has
the required slot protocol(s) or will fail preflight.
**Design promise:** CLI `capsule import` (`GOALS.md:88`); the capsule is
`capsule/1` with `cap1_<sha>` (`GOALS.md:78`); cross-root transfer is an
adapter on the run engine (`GOALS.md:80`); §10.6 asks to import a capsule from
another root and verify integrity (`GOALS.md:318`).

| # | Surface | Step | Expected result / artifact |
| --- | --- | --- | --- |
| 1 | A CLI | Export or locate the capsule file | **No `capsule export`/`capsule list` in D14**; the build output path is unspecified (J09) |
| 2 | filesystem | Copy the file to B (USB/share) | One file; the guide must name it and show its hash |
| 3 | B CLI | `operon capsule import <file>` | Validate `capsule/1`, id, payload hash; store it; print the id |
| 4 | B CLI | `operon capsule verify <id>` | Integrity passes; a mutated file fails with a stable code |
| 5 | B CLI | Run it (J11/J25) | Preflight on B; missing slot protocol yields a specific error (J12) |
| 6 | B CLI | Import the same capsule twice | Idempotent by id, or an explicit `capsule_exists`; **policy undefined** |
| 7 | B CLI | Import a file claiming an origin/name that collides | Collision/origin policy undefined |

**Expected artifacts:** a capsule in B's store with the same id; a verify
result; a run/receipt after preflight.

**Failure modes:** file truncated; wrong schema; id/hash mismatch; unknown
origin; same id already present with different bytes (the design says id is a
hash, so this should be impossible unless the id field is forged — the design
does not say which id wins); missing slot protocol; B's data dir unwritable.

**Convenience notes:** 7 steps, but step 1 is a dead end: there is no export
command, no list command and no specified artifact path. A novice cannot get
the file out of A. Import destination, overwrite policy and origin handling are
also absent, so the guide cannot promise a result for step 6/7.

**Status:** `FAIL` — J-07: the import verb exists in D14/§10.6 but the export
path, artifact location and import collision policy do not. Current tree
accepts `capsule-import` as a plan type but has no handler
(`root_modules.py:887-900`).

**Evidence:** `GOALS.md:78,80,88,318`; `OPERON-MODEL-6.0.0.md:176-184`;
`mailbox.py:31-53`; `root_modules.py:887-900`;
`capsule/service.py:2108-2130,2874-2900` (service-level import/export exists
but is not wired to a root command).

### J11 — Local run and receipt

**Persona:** P1/P2 with a capsule.
**Preconditions:** capsule built; its slot protocol installed; assets
resolvable; environment startable; user signed in.
**Design promise:** one run engine with `target: local | remote:<profile>`
(`GOALS.md:80`); preflight on the executing root checks slot version, assets
and environment (`OPERON-MODEL-6.0.0.md:183`); run captures raw console, writes
results and a `receipt/1` (`:214-217`); results default owner+admin
(`:216`); CLI `run run|resume|cancel` (`GOALS.md:88`); UI run page with target
selector (`GOALS.md:80`); §10.9 requires choose → preflight → start → watch →
cancel/resume → receipt → outputs (`GOALS.md:327-328`).

| # | Surface | Step | Expected result / artifact |
| --- | --- | --- | --- |
| 1 | UI/CLI | Choose the capsule and `--target local` | Run page shows the capsule, target, preflight summary |
| 2 | CLI | `operon run run --capsule <id> --target local` | Preflight runs first; failures stop before any step |
| 3 | CLI | Start | `run_id`; step progress; console begins |
| 4 | UI | Watch the console/log drawer | Streaming stdout/stderr with redaction; no secrets in the text |
| 5 | CLI/UI | Wait for completion | `receipt/1` with status, actor, origin, plan_id, detail, created_at |
| 6 | CLI | `operon receipt show <id>` | Status, step transitions, artifact paths, console path |
| 7 | filesystem | Open `$DATA/runs/<run_id>/` | Outputs, artifacts, console; digest computed by executor |
| 8 | CLI | `operon receipt ls --json` | One receipt; no duplicate on retry |

**Expected artifacts:** `$DATA/runs/<run_id>/`, console log under
`$DATA/logs/<account>/<module>/<version>/<plan_id>/console.txt`, receipt under
`$DATA/receipts/<kind>/`, step results.

**Failure modes:** preflight failure (J12–J14); slot process exits non-zero
(failure must not be wrapped as success); console truncated at the 256 KiB
buffer; data dir full; permissions; port conflict (troubleshooting item);
library check disabled by design (capsule embeds source); user role lacks run
scope; a retry duplicates step side effects (the design says per-step retry,
but not whether a step must be idempotent).

**Convenience notes:** 8 steps; the only real ambiguity is “retry per step”
(`GOALS.md:81`) versus a step that is not idempotent. The current 0.x `run`
handler exists but always reports `executed=False` (`root_modules.py:493-520`),
so the baseline cannot complete the journey; the design still closes.
The UI target selector is required by D6 but absent from the current shell
(J-12).

**Status:** `PASS` — design supplies the engine, preflight, receipt, results
and CLI/UI surfaces; implementation is `NON-CONFORMING`/partial (no real
execution flag, no cancel).

**Evidence:** `GOALS.md:80-81,88,327-328`; `OPERON-MODEL-6.0.0.md:183,211-218`;
`root_modules.py:493-520`; `mailbox.py:400-470` (receipt write).

---

### J12 — Preflight failure: missing slot

**Persona:** P1 moving a capsule to a root that lacks the slot protocol.
**Preconditions:** capsule requires slot protocol P; the executing root has no
installed slot package with P; user starts a run.
**Design promise:** a capsule step pins `slot {name, protocol}` and the
capsule carries the sorted union of protocols (`GOALS.md:78`); a slot whose
protocol differs is not eligible (`GOALS.md:69`); preflight checks “slot
version exists and is startable” and shows the failure list without executing
or (cross-root) transferring the capsule (`OPERON-MODEL-6.0.0.md:183`); AC5
requires a “specific error” (`GOALS.md:225-227`); §10.9 lists “missing slot”
as a common error (`GOALS.md:328`).

| # | Surface | Step | Expected result / artifact |
| --- | --- | --- | --- |
| 1 | CLI | `operon run run --capsule <id> --target local` | Preflight runs before any step |
| 2 | CLI | Preflight reaches the slot check | Failure result naming the missing protocol/name |
| 3 | CLI | Inspect the error code and message | **No exact code is specified in the goals**; AC5 says only “specific error”; troubleshooting says “slot missing” |
| 4 | CLI | Check receipts/console | A failure receipt; no run/steps started; no capsule transferred on a remote target |
| 5 | CLI | Install the slot (J17) and retry | Run proceeds past preflight |
| 6 | CLI | Try a capsule with a different protocol than the installed slot | Rejected as ineligible, not silently dispatched |

**Expected artifacts:** a failed preflight result/receipt; an error code the
guide can copy; no run directory.

**Failure modes:** a slot with the right *name* but wrong protocol (must be
ineligible, `GOALS.md:69`); two versions installed and the wrong one selected;
slot directory present but manifest corrupt; slot entry missing; a capsule
header whose union and step pins disagree (the design does not say which wins).

**Convenience notes:** 6 steps. The design closes functionally, but the
absence of a named code/message is a P2 guide problem: §10.9 promises a
“specific error” and §13 promises “slot missing” troubleshooting, yet the
guide cannot show “what you should see”. Current `slot-run` is explicitly
`NOT_IMPLEMENTED` (`root_modules.py:54`), so the baseline cannot reach this
state.

**Status:** `PASS` — rejection is defined and explicit; exact error vocabulary
is a P2 gap (J-20).

**Evidence:** `GOALS.md:69,78,225-227,328`;
`OPERON-MODEL-6.0.0.md:183`; `root_modules.py:54`.

---

### J13 — Preflight failure: missing asset

**Persona:** P1/P5 moving a capsule whose asset is local to A.
**Preconditions:** capsule declares an asset requirement; the executing root
cannot resolve it (missing local path, unshared origin-local ref, upload not
done).
**Design promise:** requirements are declarative and resolved by the asset
library at run time (`GOALS.md:79`); a cross-root origin-local reference is
unavailable unless explicitly shared, and failure is explicit; the new code is
`asset_unavailable_on_target` (`GOALS.md:79`); preflight assembles assets as a
dry run without writing (`OPERON-MODEL-6.0.0.md:183`); AC6 requires the remote
failure to be explicit unless shared/uploaded (`GOALS.md:229-232`).

| # | Surface | Step | Expected result / artifact |
| --- | --- | --- | --- |
| 1 | CLI | `operon run run --capsule <id> --target local` with a missing asset | Preflight fails before step 1 |
| 2 | CLI | Inspect the error | `asset_unavailable_on_target` (or the local equivalent), naming the requirement/asset |
| 3 | CLI | Check the filesystem | No partial assembly; dry run wrote nothing |
| 4 | CLI | `operon asset resolve --capsule <id>` (if exposed) | Same resolution result without starting a run |
| 5 | local | Add/repair the path, or upload for remote | Retry preflight succeeds |
| 6 | remote | Run the same capsule on B without sharing | Explicit failure; no silent copy |

**Expected artifacts:** failed preflight receipt; no run; requirement id and
missing source in the detail.

**Failure modes:** path exists but digest changed (must fail, model §5);
symlink escape; permission denied; remote A-local path that looks identical on
B (must not be silently used); asset store index stale; requirement vocabulary
version mismatch.

**Convenience notes:** 6 steps; the code is named (good). The unresolved
question is where the user *creates* the requirement/local reference: D14's
asset surface is `status/list/resolve` only (`GOALS.md:88`), with no `asset
add`; §10.7 says “add a local reference” but no command or editor is specified.
That belongs to journey J19 / gap J-04.

**Status:** `PASS` — the failure semantics and code are explicit; the authoring
surface for the requirement is missing and is carried by gap J-04 / journey J19.

**Evidence:** `GOALS.md:79,88,229-232`; `OPERON-MODEL-6.0.0.md:155-161,183`.

---

### J14 — Preflight failure: path escape

**Persona:** P6 auditor, or an unlucky P1 whose asset path escapes.
**Preconditions:** an asset entry points at `../`, an absolute path outside
the allowed root, a symlink that resolves outside, or a protected root.
**Design promise:** local references must resolve outside root
data/root/release/cache/secrets trees (`GOALS.md:79`); the model additionally
rejects `..`, absolute escapes, out-of-bounds symlinks, `$DATA/{accounts,
remote,mailbox,receipts}`, `$SECRETS`, `$ROOT/releases`, `~/.ssh` and `/etc`
(`OPERON-MODEL-6.0.0.md:159`); http(s) rejects userinfo and fragment
(`:159`); AC6 requires the inside-root case to be rejected
(`GOALS.md:230-232`).

| # | Surface | Step | Expected result / artifact |
| --- | --- | --- | --- |
| 1 | filesystem | Craft an entry with `../../etc/passwd` | Rejected with a stable path/permission code |
| 2 | filesystem | Craft an absolute path outside the root | Rejected |
| 3 | filesystem | Craft a symlink that resolves outside | Rejected on realpath, before reading bytes |
| 4 | filesystem | Point at `$DATA/accounts` or `$SECRETS` | Rejected as protected |
| 5 | filesystem | Point at `~/.ssh` or `/etc` | Rejected |
| 6 | CLI | `operon asset resolve` / run preflight | Failure; no bytes copied or read into the store |
| 7 | CLI | Point at an `https` URL with userinfo/fragment | Rejected before fetch |

**Expected artifacts:** a validation error naming the rule; no read/copy; an
audit record if the attempt came through a signed surface.

**Failure modes:** TOCTOU between validation and read (symlink swapped);
Windows 8.3/UNC path normalization; case-insensitive path comparison; a
hardlink to a protected file; a path that is allowed on A but protected on B;
error message leaking the protected absolute path.

**Convenience notes:** 7 steps, all negative. The design closes on rejection
semantics. The contradiction is on the *allowed* side (J19), not here: every
text agrees that escapes/protected roots are rejected, but they disagree about
where the allowed root is.

**Status:** `PASS` — rejection rules are explicit and testable (AC6/N14);
the allowed-root contradiction is J-04.

**Evidence:** `GOALS.md:79,230-232`; `OPERON-MODEL-6.0.0.md:159`.

---

### J15 — Run cancel

**Persona:** P2 who started a long run and wants to stop it.
**Preconditions:** a run is in progress (local or remote target).
**Design promise:** the root enforces cancel by process-tree kill
(`GOALS.md:81`); `run cancel` is a CLI command (`GOALS.md:88`); cancel stops
the child and writes a cancel receipt (`OPERON-MODEL-6.0.0.md:218`); AC11
requires cancel to kill the process tree (`GOALS.md:246`); §10.9 requires
cancel and a receipt (`GOALS.md:328`).

| # | Surface | Step | Expected result / artifact |
| --- | --- | --- | --- |
| 1 | UI/CLI | Start a long run | `run_id` and console |
| 2 | CLI | `operon run cancel <run_id>` | Cancel accepted; running step receives termination |
| 3 | filesystem | Check the process tree | Child and grandchildren gone; no orphan interpreter |
| 4 | CLI | `operon receipt show <id>` | Status `cancelled`; timestamps; partial console retained |
| 5 | CLI | Try to resume after cancel | Resume is allowed only if the design defines it (J16); otherwise explicit refusal |
| 6 | remote | Cancel a remote run | The executing root kills; the client shows the remote receipt; **the design does not define the cancel RPC/adapter** |

**Expected artifacts:** cancel receipt; killed tree; partial console; no
half-written artifact treated as complete.

**Failure modes:** cancel after the step finished but before receipt (race);
Windows process-tree kill misses a detached child; slot spawns a new process
group; cancel of an already-finished run (idempotent?); remote cancel not
propagated; user lacks permission.

**Convenience notes:** 6 steps. Local cancel is coherent. Remote cancel is a
P2 hole: D6 says the remote path is an adapter, but no cancel message/endpoint
is specified. The current 0.x tree has **no cancel handler at all**
(`root_modules.py:887-900`; only `run` and `run-resume`).

**Status:** `PASS` (local) — D7 and AC11 define the kill and receipt; remote
cancel is unspecified (J-09/J-16 scope) but does not block the required
local-cancel journey.

**Evidence:** `GOALS.md:81,88,246,328`; `OPERON-MODEL-6.0.0.md:218`;
`root_modules.py:887-900` (no cancel).

---

### J16 — Resume after a root crash

**Persona:** P2 whose machine/root process crashed mid-run.
**Preconditions:** a run started; the root process died (not the slot child
necessarily); the user restarts the root.
**Design promise:** `run resume` is in D6/D14 (`GOALS.md:80,88`); AC11 requires
resume to continue after a simulated root crash (`GOALS.md:246`); the mailbox
is a durable record and crash recovery is a startup drain or explicit `drain`
(`OPERON-MODEL-6.0.0.md:200-202`); the run module orders steps and writes
receipts (`GOALS.md:81`).

| # | Surface | Step | Expected result / artifact |
| --- | --- | --- | --- |
| 1 | OS | Kill the root process mid-step (or power loss) | Run is interrupted; slot child state unknown |
| 2 | CLI | Restart the root | Startup recovery scans the mailbox/runs; no duplicate plan execution (plan_id dedupe) |
| 3 | CLI | `operon receipt ls` / `run` status | One interrupted run with a durable state, not a silently “done” receipt |
| 4 | CLI | `operon run resume <run_id>` | Resume from a defined point |
| 5 | CLI | Inspect outputs | Completed steps are not re-executed (or are explicitly idempotent); the receipt records the interruption |
| 6 | crash again | Repeat | Resume is itself restartable |

**Expected artifacts:** a run journal/checkpoint, an interrupted-state receipt,
and a resumed receipt.

**Failure modes:** the slot child survived the root (orphan) and must be
adopted/killed; the mailbox plan was already marked done before the crash (lost
work); a step wrote a partial artifact; resume after the slot package was
uninstalled (must fail explicitly); two roots resume the same run (no global
lock, model §2.1).

**Convenience notes:** 6 steps, but the design never defines the run journal or
checkpoint: `$DATA/runs/<run_id>/` exists (`OPERON-MODEL-6.0.0.md:216`) yet no
schema says which steps completed, what “resume” continues from, or whether a
step is retried from zero. The mailbox “one-shot” rule (`:200-202`) and the run
“retry per step” rule (`GOALS.md:81`) do not say how a crashed run is
reconstructed. The current 0.x `_run_resume` delegates to
`CapsuleService.resume` (`root_modules.py:522-541`), but its checkpoint
semantics were not verified and the service is 6.x; this is `UNVERIFIED`.

**Status:** `UNKNOWN` — J-09: no checkpoint/journal primitive or resume
semantics are specified; the journey cannot be written with a defined expected
result. Not counted as a pass.

**Evidence:** `GOALS.md:80-81,88,246`; `OPERON-MODEL-6.0.0.md:200-202,216-218`;
`root_modules.py:522-541`; `capsule/service.py` resume path (read by grep,
`UNVERIFIED`).

---

### J17 — Slot install, second version, uninstall

**Persona:** P7 package author / P1 admin.
**Preconditions:** a slot package with `slot-manifest.json`; a root with no
slot of that name; later a second version.
**Design promise:** slots are an independent product at
`<data>/slots/<name>/<version>/` with `slot-manifest.json`; multi-version
coexistence; unique `(name, version)` (`GOALS.md:77`); slot product version is
**0.0.0** (`GOALS.md:37`); the manifest `protocol` is pinned to **1** during
0.x with package version 0.0.0 (`GOALS.md:65-69`); CLI `slot
build/install/uninstall/list` (`GOALS.md:88`); AC5 requires installing **two
versions of one slot name with different protocol majors**, a union run, and a
missing-protocol failure (`GOALS.md:224-227`); §10.8 requires “install a second
version” (`GOALS.md:322`).

| # | Surface | Step | Expected result / artifact |
| --- | --- | --- | --- |
| 1 | CLI | `operon slot build <dir> --out dist/` | One package + `slot-manifest.json`; protocol validated |
| 2 | CLI | `operon slot install <pkg>` | Installed at `$DATA/slots/<name>/0.0.0/`; list shows it |
| 3 | CLI | Install a **second version** of the same name | **Impossible as specified:** the only allowed version is 0.0.0 (D1/§1.1), and `(name, version)` is unique (D3), so the second install collides |
| 4 | CLI | Install a package with protocol 2 | **Impossible:** 0.x pins protocol 1 (§1.2); AC5's “different protocol majors” cannot be produced |
| 5 | CLI | Build a capsule requiring the union of two protocols | **Impossible:** the union can only contain 1 |
| 6 | CLI | Uninstall one version | Refused while an active task references it, with the task listed; otherwise removed |
| 7 | CLI | Run an old capsule after uninstall | Explicit missing-slot error, not a silent fallback |

**Expected artifacts:** packages under `dist/`; installed directories; a list
showing name/version/protocol; uninstall registration.

**Failure modes:** `(name, version)` exists; manifest protocol != major
(except the 0.x exception); entry missing; absolute/`..` path in the package;
signature invalid; active task reference; uninstalling the last slot that
capsules need (allowed; old runs fail explicitly).

**Convenience notes:** 7 steps, but steps 3–5 are structurally impossible.
This is not a missing CLI verb; it is a version-arithmetic contradiction
between the epoch reset (all products 0.0.0, protocol pinned 1) and AC5's
multi-version/multi-major requirement. The current 0.x handler installs a
**tree** (`tree_fp`, `root_modules.py:544-615`) and has no
`<data>/slots/<name>/<version>` model, so the baseline is `NON-CONFORMING`
even for version one.

**Status:** `FAIL` — J-06 (P0): D1/§1.1 + D3 + §1.2 make a second version and a
second protocol major impossible, while AC5/§10.8 require both. The rest of
the slot lifecycle (install/list/uninstall, active-task refusal) is coherent
once versions exist.

**Evidence:** `GOALS.md:37,65-69,75,77,88,224-227,322`;
`OPERON-MODEL-6.0.0.md:143-146`; `root_modules.py:544-615,887-900`.

### J18 — Library build and install

**Persona:** P7 package author; P1 installs the wheel.
**Preconditions:** a library source directory with operator declarations and a
manifest; no installed library of that name/version.
**Design promise:** library product 0.0.0 (`GOALS.md:38`); `operon library
build <dir> --out dist/` produces a deterministic `py3-none-any.whl` (sorted,
fixed timestamps, same input → same sha256); validate manifest, SDK, operator
declarations, references and secrets (`OPERON-MODEL-6.0.0.md:150-153`); install
to `$DATA/libraries/<name>/<version>/`; multi-version, same version unique;
uninstall is refused while a graph references it, and lists the references
(`:151-153`); CLI `library build/install/uninstall/list` (`GOALS.md:88`).

| # | Surface | Step | Expected result / artifact |
| --- | --- | --- | --- |
| 1 | CLI | `operon library build <dir> --out dist/` | One wheel; manifest/SDK/operator checks pass |
| 2 | CLI | Rebuild the same source | Byte-identical wheel and sha256 |
| 3 | CLI | Inject a missing operator reference / a secret | Build fails with a stable code; no wheel |
| 4 | CLI | `operon library install dist/<wheel>` | Installed under `$DATA/libraries/<name>/<version>/`; list shows it |
| 5 | CLI | `operon library list --json` | Name, version, operators, path |
| 6 | UI/CLI | Add an operator from the library to a graph | Operator visible; slot declaration read |
| 7 | CLI | `operon library uninstall <name> <version>` while the graph references it | Refused; references listed |
| 8 | CLI | Delete the graph, then uninstall | Removed; capsule runs are unaffected (source embedded) |

**Expected artifacts:** wheel + sha256; installed library tree; operator
descriptors; refusal receipt on referenced uninstall.

**Failure modes:** non-deterministic build (timestamps, ordering, locale); SDK
version mismatch (`operator-sdk/1`); missing slot declaration in an operator;
same `(name, version)` already installed; wheel hash mismatch; uninstall while
a graph references; installed library missing when a graph is opened
(`library_not_installed`).

**Convenience notes:** 8 steps. The 0.0.0 product version is 0.0.0 while the
model says “multi-version coexistence”; a second library version is therefore
as undefined as a second slot version, but the required journey only needs one.
The current tree has a 6.x `library` parser and a `library-installer` module;
the 0.x native noun is absent (J-12). That is a baseline gap, not a design
contradiction for this journey.

**Status:** `PASS` — build/install/list/uninstall are defined and testable;
the single-version tension is noted as P2, not a blocker here.

**Evidence:** `GOALS.md:38,88,105-106`; `OPERON-MODEL-6.0.0.md:148-153`;
`root_modules.py:58-72` (library-installer); `root_cli.py:613` (6.x library
parser, different semantics).

---

### J19 — Asset local reference (allowed location)

**Persona:** P1 who needs a large local file used in place (no copy).
**Preconditions:** a local file outside the store; a capsule/graph that
declares an asset requirement for it; a command or editor to add the
requirement.
**Design promise:** an asset source may be `local`; a local entry is a
reference (path + realpath + snapshot digest), never a copy; local references
must resolve **outside** root data/root/release/cache/secrets trees; the asset
plan gains `local-ref` (`GOALS.md:79`); AC6 says a local reference **outside
the root** is used in place (inode unchanged) and one **inside root dirs** is
rejected (`GOALS.md:230-232`); §10.7 asks the guide to add a local reference
and explain allowed vs forbidden locations (`GOALS.md:321`).

| # | Surface | Step | Expected result / artifact |
| --- | --- | --- | --- |
| 1 | UI/CLI | Add a local reference / requirement | **No `asset add` or requirement editor in D14/D12.** `asset` has only status/list/resolve (`GOALS.md:88,100`); §10.7 assumes a surface that does not exist |
| 2 | filesystem | Put the file at the allowed location | **Contradiction:** D5/AC6 say outside root data; the model says inside `$DATA/workspaces/<account>/` (`OPERON-MODEL-6.0.0.md:159`), which is inside data |
| 3 | CLI | Resolve the requirement | Binding has path + realpath + snapshot digest; a `local-ref` entry in the plan |
| 4 | filesystem | Compare inode before/after | Unchanged: the file is used in place, not copied (AC6) |
| 5 | CLI | Build the capsule | Capsule carries the requirement id only; no asset plan embedded (`GOALS.md:78-79`) |
| 6 | CLI | Run | Preflight resolves the requirement; run binds the same file |
| 7 | filesystem | Change the file after the snapshot | Digest mismatch must fail explicitly (model §5) |

**Expected artifacts:** a requirement id; an asset plan entry with
`local-ref`; a binding with realpath and snapshot digest; unchanged inode.

**Failure modes:** the file is inside the store (must be rejected under D5, but
allowed under the model if under workspaces); path is a symlink; digest changes
between resolve and run; file is unreadable; the requirement has no source;
`asset resolve` is not exposed as a CLI command in the current baseline
(`root_modules.py:428,894`; peer CLI G-22).

**Convenience notes:** 7 steps, blocked at step 1 (no authoring surface) and
step 2 (two incompatible allowed roots). A second, quieter problem: D14's
`asset` surface has no `add`, so even if the location were unambiguous the
novice could not create the reference from the guide. This is the single most
likely place for the trial to fail on “what do I type?”.

**Status:** `FAIL` — J-04 (P0): D5/AC6 (“outside root”) and model §5 (“inside
`$DATA/workspaces`”) are mutually exclusive, and no add/reference command or
editor exists. Cannot close.

**Evidence:** `GOALS.md:78-79,88,100,230-232,321`;
`OPERON-MODEL-6.0.0.md:155-161`; `root_modules.py:428,894`;
`root_cli.py` (no `asset` parser).

---

### J20 — Asset local reference (forbidden location) and cross-root

**Persona:** P1/P5 testing the rejection boundary; P6 auditor.
**Preconditions:** same as J19, but the path points into a protected tree or
the capsule is run on another root.
**Design promise:** reject `..`, absolute escapes, out-of-bounds symlinks,
`$DATA/{accounts,remote,mailbox,receipts}`, `$SECRETS`, `$ROOT/releases`,
`~/.ssh`, `/etc` (`OPERON-MODEL-6.0.0.md:159`); cross-root an origin-local
reference is unavailable unless explicitly shared, failure explicit, code
`asset_unavailable_on_target` (`GOALS.md:79`); upload is the only way to carry
bytes (`GOALS.md:79`).

| # | Surface | Step | Expected result / artifact |
| --- | --- | --- | --- |
| 1 | filesystem | Point at `$DATA/accounts/accounts.json` | Rejected, stable code, no read |
| 2 | filesystem | Point at `$SECRETS/root-key` | Rejected |
| 3 | filesystem | Point at `$ROOT/releases/...` | Rejected |
| 4 | filesystem | Point at `~/.ssh/id_*` or `/etc/passwd` | Rejected |
| 5 | CLI | Run on B where the ref is local to A | Explicit `asset_unavailable_on_target`; capsule not transferred (preflight first) |
| 6 | CLI | Upload the bytes to B, declare the uploaded entry, retry | Resolves on B; A-local path is not silently used |
| 7 | CLI | Share the reference explicitly (if the design supports it) | Either a documented share flag or an explicit “not supported”; **no share surface is defined in D14** |

**Expected artifacts:** validation failures; a failed preflight receipt on B;
a successful uploaded run.

**Failure modes:** protected path reached through a symlink/hardlink; Windows
path normalization; the path is under a workspace (allowed by the model but
forbidden by D5 — J19); B has an identically named path (must not be used);
upload hash mismatch; requirement uses both local and uploaded entries.

**Convenience notes:** 7 steps. Step 7 is undefined: D5 says “unless explicitly
shared”, but no CLI/UI action shares a reference. The only defined cross-root
carrier is upload. For a novice, “shared” reads as a feature that does not
exist; the guide should say “upload, there is no share”.

**Status:** `PASS` — the forbidden/cross-root side is explicit and testable
(AC6/N14); the allowed side and the share verb are carried by J-04.

**Evidence:** `GOALS.md:79,230-232`; `OPERON-MODEL-6.0.0.md:155-161`.

---

### J21 — Remote peer via loopback

**Persona:** P5, two roots on one machine (A client, B server).
**Preconditions:** B root running, B account `bob` exists, loopback port known;
A root running with an admin/user who may connect.
**Design promise:** four transports share one HTTP API, one request signature,
one `/root-id` discovery, one nonce cache (`GOALS.md:82`); SSH is `ssh -L`,
not a second JSON protocol (`GOALS.md:82`); remote auth is B's account system;
the root holding B's password is that account; no grant gate; password never
stored in the profile; audit records caller root_id; revocation is a password
change or disable (`GOALS.md:83`); CLI `remote add/list/show/remove/connect`
(`GOALS.md:88`); four-channel step-by-step in §10.10 (`GOALS.md:330-332`).

| # | Surface | Step | Expected result / artifact |
| --- | --- | --- | --- |
| 1 | B CLI/UI | Confirm B is listening on loopback only; get its URL/port | `operon root status` shows mode/port; `/root-id` reachable |
| 2 | A CLI | `operon remote add --name b --channel loopback --target 127.0.0.1:<port> --account bob` | **Design order:** GET `/root-id`, show fingerprint, out-of-band confirm, then prompt for bob's password, pin fingerprint, create profile |
| 3 | A CLI | `operon remote show b --json` | url/channel/identity only; **no password**; root_id pinned; the credential A will use next is not defined |
| 4 | A CLI | `operon remote connect b` | Handshake succeeds as bob; audit on B records A's root_id |
| 5 | A CLI | Run a capsule with `--target remote:b` | Preflight on B; capsule transferred only after preflight; B executes |
| 6 | A CLI | Fetch the receipt/result | Receipt and outputs on A; a stable id |
| 7 | A CLI | `operon remote remove b` | Profile deleted; B sessions/keys unaffected |

**Expected artifacts:** a remote profile (url/channel/identity/root_id), pinned
fingerprint, B audit entry with A's root_id, remote receipt.

**Failure modes:** fingerprint mismatch (hard fail, no auto re-register);
wrong B password (B's lockout counts it); B account disabled; nonce replay;
port busy; B restarted with a new key (root_id changes → hard fail); A's
profile points at itself; loopback is reachable by another local user (same OS
user boundary, risk 12).

**Convenience notes:** 7 steps, but step 2/3 are the dead end: D9 forbids
storing the password, yet no session token, refresh token or per-profile
credential is defined. D8's “request signature” uses A's root key and proves
only which root is calling, not which B account it is. The current baseline is
worse: `remote add` has no password flag (`root_cli.py:599-607`), profiles
carry no password (`root_remote.py:17-30`), and transport is a stdio
`__remote-exec` call, not HTTP `/root-id` (`root_remote.py:40-66`); it also
still requires grants (`root_cli.py:1916-1921`), which D9 removes.

**Status:** `FAIL` — J-02 (P0): the post-`remote add` credential/session is
undefined. Loopback transport itself is otherwise coherent and is the easiest
channel to test.

**Evidence:** `GOALS.md:82-83,88,330-332`; `OPERON-MODEL-6.0.0.md:106-111`;
`root_remote.py:17-66,445,541`; `root_cli.py:599-607,1916-1921`;
`root_grants.py`.

---

### J22 — Remote peer via ssh

**Persona:** P5 with SSH access to a server root B.
**Preconditions:** B reachable over ssh; an SSH account; B root installed and
running; B Operon account `bob`.
**Design promise:** SSH is `ssh -L` local port forwarding to the remote API,
not a second JSON protocol (`GOALS.md:82`); one HTTP API/signature/`/root-id`/
nonce cache (`GOALS.md:82`); local root generates a per-profile key pair,
prints the public key, authorization is manual `authorized_keys` or
`remote add --install-key` with a one-time system ssh password that is never
stored; verify with `IdentitiesOnly=yes`/`BatchMode=yes`; per-profile
`known_hosts`; strict host/port/user whitelist; no `sshpass`
(`OPERON-MODEL-6.0.0.md:108`); CLI `remote add/list/show/remove/connect`
(`GOALS.md:88`).

| # | Surface | Step | Expected result / artifact |
| --- | --- | --- | --- |
| 1 | A CLI | `operon remote add --name b --channel ssh --ssh-host ... --ssh-user ... --account bob` | A generates a profile key; prints the public key; shows B's host key fingerprint for out-of-band confirmation |
| 2 | user | Append the public key to B's `~/.ssh/authorized_keys` (or use `--install-key`) | Key authorized once; no password stored |
| 3 | A CLI | Verify `ssh -i ... -o IdentitiesOnly=yes -o BatchMode=yes` | Non-interactive auth succeeds; per-profile known_hosts written |
| 4 | A CLI | `operon remote connect b` | Local port forward (`ssh -L`) established; HTTP `/root-id` through the tunnel; B account auth as bob |
| 5 | A CLI | Run a capsule `--target remote:b` | Preflight on B; transfer after success; B executes |
| 6 | A CLI | Fetch receipt; then remove the peer | Receipt on A; tunnel closed; key/profile removed |
| 7 | failure | Wrong host key / refused / timeout | Stable error; no profile marked connected; no fallback to password auth |

**Expected artifacts:** per-profile key pair and known_hosts; a local forwarded
port; B audit with A's root_id; remote receipt.

**Failure modes:** host key mismatch; key not authorized; sshd refuses
`BatchMode`; port forward collides; B's API only listens on 127.0.0.1 (the
forward must target that); `--install-key` password handling; host/user
whitelist rejects a legitimate name; a changed B root key (root_id) after
restore; network timeout.

**Convenience notes:** 7 steps; the key/authorization half is well specified
in the model, but D14 does not list `--install-key` or a key-print command, so
the CLI shape is incomplete. The same post-bind credential gap as J21 applies.
The current 0.x CLI accepts `--identity` but does **not** generate a profile
key (`root_cli.py:601-607`), and the transport is `ssh ... -- operon
__remote-exec`, not `ssh -L` (`root_remote.py:40-66`), so the baseline is
`NON-CONFORMING` on both the auth model and the transport.

**Status:** `FAIL` — J-02 (P0): account credential/session after the handshake
is undefined; plus the `ssh -L` transport and key-generation CLI are missing
from the 0.0.0 surface. A novice cannot complete step 4 from the design.

**Evidence:** `GOALS.md:82-83,88,330-332`; `OPERON-MODEL-6.0.0.md:108-111`;
`root_remote.py:40-66`; `root_cli.py:599-607`.

---

### J23 — Remote peer via https

**Persona:** P5 connecting two roots over a LAN/WAN with TLS.
**Preconditions:** B configured for non-loopback listening; a certificate or
the documented trust bootstrap; B account; network path.
**Design promise:** four transports share one HTTP API, one request signature,
one `/root-id`, one nonce cache; non-loopback listening requires explicit
confirmation and a warning; root-key signature is mandatory, mTLS optional;
VPN is only a label of the same https server (`GOALS.md:82`); §10.10 requires
step-by-step https setup and per-channel failure modes (`GOALS.md:330-332`);
AC7 requires https/vpn to share the code path and differ only by
binding/config (`GOALS.md:233-235`).

| # | Surface | Step | Expected result / artifact |
| --- | --- | --- | --- |
| 1 | B CLI | `operon root mode public --confirm-external` | Warning + explicit confirmation; API binds non-loopback; UI/static/cookie disabled |
| 2 | B CLI | Provide/obtain the TLS certificate and trust anchor | **No certificate generation, import, rotation or trust command is specified**; mTLS is “optional” but no CA flow |
| 3 | A CLI | `operon remote add --channel https --target https://... --account bob` | GET `/root-id` over TLS; show fingerprint; confirm; password once; pin |
| 4 | A CLI | `remote connect` | Signature + account auth succeed; nonce replay rejected |
| 5 | A CLI | Run + fetch receipt | Same engine as loopback/ssh |
| 6 | failure | Self-signed/expired/wrong-host certificate | A stable certificate error and a documented trust fix; **not defined** |

**Expected artifacts:** a public-mode root, a trusted TLS endpoint, a pinned
profile, a remote receipt.

**Failure modes:** certificate warning/self-signed; hostname mismatch; expired
cert; firewall/NAT; non-loopback exposure of a weak account; mTLS client cert
issuance; replay; downgrade to http; the browser accidentally talking to the
remote root (D8 forbids; B must not serve UI).

**Convenience notes:** 6 steps; step 2 is the blocker. The design says “TLS”
and “optional mTLS” but never says how a user gets a certificate, where it is
stored, how A pins it, or how rotation works. A novice cannot follow §10.10's
https section. The current tree accepts an https profile but raises
`remote_unsupported_channel` (`root_remote.py:62-66,445,541`), so the only
available evidence is negative.

**Status:** `UNKNOWN` — J-08: the transport is promised but the certificate/
trust setup is absent from the design and the current implementation refuses
the channel. Cannot be called a pass, and not a pure contradiction (the code
path could be specified later).

**Evidence:** `GOALS.md:82,233-235,330-332`; `OPERON-MODEL-6.0.0.md:105,111`;
`root_remote.py:62-66,445,541`.

---

### J24 — Remote peer via vpn

**Persona:** P5 connecting two roots over a VPN.
**Preconditions:** an OS/network VPN already up between A and B; B’s https
endpoint reachable inside the VPN; B account.
**Design promise:** VPN is a bind/label of the same https server; it is “only
an operator-declared network label, controls identical to https, does not
verify traffic really traverses the VPN” (`OPERON-MODEL-6.0.0.md:105`); D8
says VPN is a bind/label of the same https server (`GOALS.md:82`); §10.10 still
requires step-by-step VPN setup and per-channel failure modes
(`GOALS.md:330-332`); AC7 groups https/vpn (`GOALS.md:233-235`).

| # | Surface | Step | Expected result / artifact |
| --- | --- | --- | --- |
| 1 | OS/network | Establish the VPN (outside Operon) | Interface/route up; B reachable |
| 2 | B CLI | Enable public mode + TLS as in J23 | Same as https |
| 3 | A CLI | `operon remote add --channel vpn --target https://...` | Same `/root-id` + fingerprint + password + pin flow; profile label `vpn` |
| 4 | A CLI | Verify traffic actually goes through the VPN | **No product check:** the label is declarative; the guide must tell the user how to confirm with OS tools |
| 5 | A CLI | Run + receipt | Same as https |
| 6 | failure | VPN down / wrong route / DNS | A stable error; the guide must distinguish “VPN down” from “root down” |

**Expected artifacts:** a `vpn`-labelled profile; the same TLS endpoint and
receipt as https.

**Failure modes:** VPN not actually carrying traffic (the product cannot tell);
DNS leaking to the public path; split tunnel; B’s certificate not trusted; VPN
MTU/timeouts; the operator believes the label adds security it does not add.

**Convenience notes:** 6 steps. The product step is trivial (a label), but the
journey is mostly OS/network work the guide does not teach. A novice cannot
tell whether step 1 succeeded; §13 troubleshooting has no VPN section. The
current tree refuses the channel (`remote_unsupported_channel`). This is more
a documentation/verification gap than a protocol design gap.

**Status:** `UNKNOWN` — J-08: the label is defined, but the required https
substrate (J23) and a way to verify the VPN are not; current transport refuses
the channel.

**Evidence:** `GOALS.md:82,233-235,330-332`; `OPERON-MODEL-6.0.0.md:105,111`;
`root_remote.py:62-66,445,541`.

---

### J25 — Remote run and receipt fetch

**Persona:** P5 who added a peer in J21/J22.
**Preconditions:** a connected peer; a capsule whose slot protocol exists on B;
assets resolvable on B; A user authorised on B.
**Design promise:** one run engine; plan target `remote:<profile>`; preflight
always on the executing root; capsule transfer and remote receipt are an
adapter, not a separate engine; `run-remote` module removed
(`GOALS.md:80`); cross-root preflight runs on B, transfers the capsule only
after success, one hop (`OPERON-MODEL-6.0.0.md:182-184`); AC7 requires loopback
and ssh to run the same plan, password never persisted, audit root_id
(`GOALS.md:233-235`); §10.10 requires run on the peer, fetch the receipt,
disconnect and remove (`GOALS.md:330-332`).

| # | Surface | Step | Expected result / artifact |
| --- | --- | --- | --- |
| 1 | A CLI | `operon run run --capsule <id> --target remote:b` | A resolves the plan; sends slot protocol requirements + asset requirements to B |
| 2 | B | Preflight: slot, assets, environment | Failure returns a list to A; **no capsule transferred** |
| 3 | A→B | On success, transfer the capsule | Capsule id/hash verified on B; one hop; B rejects a nested remote target |
| 4 | B | Execute; write console/results/receipt | Receipt actor/origin; A's root_id in B's audit |
| 5 | A CLI | `operon receipt wait <plan_id>` / `receipt show` | Remote status in A's receipt index; console path; artifacts |
| 6 | A CLI | Open the outputs | Results are available on A (copied) or explicitly remote-only; **the design does not say which** |
| 7 | A CLI | Disconnect/remove the peer | No lingering tunnel/session; profile removed |

**Expected artifacts:** A-side receipt referencing B's execution; B-side
receipt; console; results; audit on both sides.

**Failure modes:** auth gap (J-02); B preflight fails (J12–J14); hash mismatch
after transfer; B's slot protocol missing; B's asset local ref unavailable;
receipt fetch timeout; A crashes after transfer (B continues; who owns the
receipt?); B returns a forged success (the design says failures are not wrapped
but A must verify); network loss mid-transfer; one-hop rejection.

**Convenience notes:** 7 steps. Steps 1–4 are well specified as a *sequence*,
but step 5/6 is not: there is no receipt-fetch RPC/schema, no statement whether
results are copied to A or left on B, and no resume/cancel semantics for a
remote run. The auth gap alone blocks the journey. The current baseline has no
`--target` on run (`root_modules.py:493-520`), no remote receipt adapter, and
`run-remote` still exists as a plan type (`mailbox.py:31-53`), contrary to D6.

**Status:** `FAIL` — J-02 (P0): the remote credential is undefined; the
receipt-fetch/result-return contract is also unspecified (P1, same gap row).

**Evidence:** `GOALS.md:80,88,233-235,330-332`;
`OPERON-MODEL-6.0.0.md:182-184,215-218`; `root_modules.py:493-520`;
`mailbox.py:31-53`.

### J26 — MCP token: issue → agent run → revoke → rejected

**Persona:** P4 agent operator, plus the human who signs the token.
**Preconditions:** a root account with `run` scope; an MCP client that supports
a bearer token in its config; a capsule to run; no password in the client
config.
**Design promise:** MCP authorization is a human-signed `mcp-token/1` with
account, scopes, expiry (default 7 days) and root_id; it is revocable and
listed; the MCP config carries only the token; the server verifies signature,
expiry, revocation, account status and scope on every call; CLI `mcp-token
issue/list/revoke`; no password in MCP config; AC8 covers issue, call, revoke,
out-of-scope, elevated-without-ticket and replay (`GOALS.md:84,236-239`);
§10.11 covers signing in UI/CLI, client configs, agent run, revoke and aftermath
(`GOALS.md:333-335`).

| # | Surface | Step | Expected result / artifact |
| --- | --- | --- | --- |
| 1 | CLI | `operon mcp-token issue --account alice --scope run --expiry 7d` | Prompts for alice's password (human signature); prints a signed token once; records id/account/scopes/expiry/root_id |
| 2 | CLI | `operon mcp-token list --json` | Token metadata, never the secret; revoked/expired state |
| 3 | MCP client | Put the token in the client config, no password | Config contains only the token (and server endpoint) |
| 4 | agent | Call `module list` / `module describe` | Success within scope; tool schemas from module manifests (D13) |
| 5 | agent | Submit a run through the mailbox / `run` tool | Plan accepted; receipt; no password prompt |
| 6 | human | `operon mcp-token revoke <id>` | Token marked revoked; list shows it |
| 7 | agent | Repeat the call | Rejected with a stable auth code; no mailbox write |
| 8 | clock | Advance past expiry, or disable the account | Rejected; scope check still runs before capability check |

**Expected artifacts:** signed token (shown once), token record, MCP call
receipts, revoked token state; audit entries for issue/revoke and rejected
calls.

**Failure modes:** token copied to a world-readable file; token stolen
(accepted risk, 7 days); revoked-token cache not invalidated; clock skew;
root_id mismatch after restore; account disabled; scope missing; replay of an
old token (signature/expiry only, no nonce specified for MCP); MCP client
sends the token to the wrong root; token signed by a non-admin for an admin
scope.

**Convenience notes:** 8 steps; the design closes. The UI signing page is not
in D12's built-in list but C8 says “add mcp-token page” (`GOALS.md:141-143`),
so the UI path is a schedule item, not a contradiction. The current baseline
has scoped MCP session keys (`accounts.py` `mcp_keys.json`, `:1025-1120`) and
no `mcp-token` CLI; the MCP server builds a `Client` with fixed scopes
(`mcp_server.py:1480-1489`), so the token format and revocation checks are
`MISSING`. That is an implementation gap (J-12), not a reason to fail the
design.

**Status:** `PASS` — D10/AC8 define the token, its checks and the CLI; the
journey closes. UI page timing and current implementation are P1.

**Evidence:** `GOALS.md:84,141-143,236-239,333-335`;
`OPERON-MODEL-6.0.0.md:109`; `accounts.py:1025-1120`;
`mcp_server.py:1480-1489`; `root_cli.py:498-650` (no mcp-token parser).

---

### J27 — Elevated ticket for account creation

**Persona:** P4 agent (or a human at the CLI) performing a dangerous operation.
**Preconditions:** a valid MCP token or signed-in human; an existing admin;
the operation is `account create` (also `root update/uninstall`, mode change,
slot/library install).
**Design promise:** dangerous operations require a human-signed, single-use,
≤10 min elevated ticket bound to the frozen plan hash and consumed at mailbox
write; an agent token alone cannot perform them (`GOALS.md:84`); AC10 lists
account create/reset/delete, root update/uninstall, slot/library install and
mode change as requiring a ticket (`GOALS.md:242-244`); the model says the
ticket is issued after the user types a password in UI/CLI
(`OPERON-MODEL-6.0.0.md:109`).

| # | Surface | Step | Expected result / artifact |
| --- | --- | --- | --- |
| 1 | agent | Call `account create bob` with a valid token but no ticket | Rejected: `elevated_required` (or equivalent) |
| 2 | human | Issue an elevated ticket for account creation | **No CLI command and no UI page exists**; D14 has only `mcp-token issue/list/revoke`; D12 has no ticket page |
| 3 | human | Bind the ticket to the frozen plan hash | **Impossible for account creation:** it is a root built-in, not a mailbox plan; there is no plan hash |
| 4 | agent | Retry with the ticket | Accepted once; consumed |
| 5 | agent | Replay the same ticket | Rejected |
| 6 | clock | Retry after 10 minutes | Rejected |
| 7 | human | Create the *first* admin at install time | **Exception undefined:** there is no account to sign a ticket, yet AC10 says account create needs one |

**Expected artifacts:** ticket id/signature, expiry, bound plan hash, one-time
consumption record, audit entry.

**Failure modes:** ticket stolen/replayed; ticket bound to a different plan;
ticket issued by a non-admin; ticket used after account disable; clock skew;
ticket for a root built-in that has no plan; first-admin bootstrap deadlock;
ticket issuance itself needs a password, which the UI is told never to hold
(`GOALS.md:86`).

**Convenience notes:** 7 steps, blocked at 2 and 3. This is not just a missing
CLI verb: the binding target (plan hash, consumed at mailbox write) does not
exist for the root built-ins AC10 lists. The only dangerous operations that
*do* fit the model are slot/library install (mailbox module plans). Account
create/reset/delete and root update/uninstall/mode change need either a
different ticket binding (e.g., command + argument hash) or a different control.

**Status:** `FAIL` — J-03 (P0): no issuance surface, and the plan-hash binding
cannot apply to the operations AC10 requires. Account creation is impossible
for an agent and undefined for the first admin.

**Evidence:** `GOALS.md:84,86,88,141-143,242-244`;
`OPERON-MODEL-6.0.0.md:109`; `root_cli.py:498-650`; `mailbox.py:31-53`;
`root_modules.py:887-900`.

---

### J28 — Disabled account

**Persona:** P1 admin disables P3; P3 tries every channel.
**Preconditions:** two accounts; P3 has a live session and possibly a remote
profile/MCP token.
**Design promise:** roles admin/user; `disable` immediately revokes sessions
(`OPERON-MODEL-6.0.0.md:94,104`); CLI `account disable/enable`
(`GOALS.md:88`); AC3 requires disable and re-enable on a fresh data dir
(`GOALS.md:220-221`); remote revocation is password change or account disable
(`GOALS.md:83`); MCP verifies account status every call (`GOALS.md:84`).

| # | Surface | Step | Expected result / artifact |
| --- | --- | --- | --- |
| 1 | CLI | Admin `operon account disable alice` | Account status disabled; P3's sessions revoked; audit `disable` |
| 2 | CLI | P3's existing session makes a call | Rejected; token invalid |
| 3 | CLI | P3 logs in | `account_disabled`; no session; failed attempt not counted as a password failure (or counted — undefined) |
| 4 | remote | P3's root profile runs against B | Rejected; B audit records the caller |
| 5 | MCP | P3's token calls a tool | Rejected on account status before capability |
| 6 | CLI | Admin `operon account enable alice` | Active again; old sessions/tokens stay revoked; P3 logs in with the same password |
| 7 | CLI | Admin disables the last admin / self | **Undefined:** no guard is specified; recovery may be the only way back |

**Expected artifacts:** status change; revocation records; audit; rejected
calls with stable codes.

**Failure modes:** disabling the last admin; disabling yourself (current CLI
clears the session only if the target is the session user,
`root_cli.py:923-936`); a remote profile caches a token that outlives the
disable (must be checked every call); a disabled account's one-time password
still works after enable; audit chain unavailable.

**Convenience notes:** 7 steps; design closes. Step 7 is a real safety hole:
`account disable` has no “last admin” guard in D14/model, and the recovery
password may be the only way back. The current CLI's `_authorize_command`
does not require a session for mutating commands when none exists
(`root_cli.py:820-850`), so a local caller can disable accounts without
authenticating; that is a P1 security gap (J-12/J-23), not a design
contradiction.

**Status:** `PASS` — disable/enable, revocation and per-call account-status
checks are defined; last-admin guard is a P1 safety gap.

**Evidence:** `GOALS.md:83-84,88,220-221`; `OPERON-MODEL-6.0.0.md:94,104`;
`root_cli.py:923-949,820-850`; `accounts.py:730-770`.

---

### J29 — Backup

**Persona:** P1 admin before an upgrade or machine move.
**Preconditions:** a root with data; a target folder with space; no requirement
to stop the root (undefined).
**Design promise:** `operon root backup --out FILE` backs up `$DATA` by
default, **excluding `$SECRETS` and `$DATA/remote/`**; `--include-secrets`
explicitly adds the root key etc. and warns; restore takes the file and the
flag (`OPERON-MODEL-6.0.0.md:247`); D14 lists `root backup/restore`
(`GOALS.md:88`); §10.12 asks for backup to a chosen folder and what survives
(`GOALS.md:337-338`).

| # | Surface | Step | Expected result / artifact |
| --- | --- | --- | --- |
| 1 | CLI | `operon root backup --out D:\\backup\\operon-2026-12-12.tar` | Archive created; returns path + sha256 + size; no secrets/remote |
| 2 | filesystem | Inspect the archive | `$DATA` contents; no `$SECRETS`; no `remote/`; no plaintext passwords |
| 3 | CLI | `--include-secrets` | Warning printed/confirmed; root key included; archive marked sensitive |
| 4 | filesystem | Copy the archive off-machine | One file; checksum recorded |
| 5 | CLI | Back up while a run is in flight | **Undefined:** no snapshot/quiesce rule; a torn `runs/` or mailbox is possible |
| 6 | CLI | Back up to a path inside `$DATA` | **Undefined:** recursive archive / self-inclusion; should be refused |
| 7 | CLI | Verify the archive | No `backup verify` command in D14; only restore can test it |

**Expected artifacts:** one archive + sha256; a manifest of what is included;
no secret material unless explicitly requested.

**Failure modes:** target unwritable/full; archive inside data; root running
(torn state); permissions on accounts/session files; Windows path length;
`--include-secrets` forgotten before a machine move (root_id changes on
restore); backup of a root whose data root is a symlink.

**Convenience notes:** 7 steps. The design closes for the happy path; the
in-flight consistency and “backup inside data” cases are P2 (J-21). There is no
UI backup page in D12, but CLI is sufficient for the journey. The current
`root` parser has status/mode/audit/update only (`root_cli.py:570-591`), so
`root backup` is `MISSING`; the design is unaffected.

**Status:** `PASS` — command, contents, secret exclusion and warning are
defined; consistency/edge cases are P2.

**Evidence:** `GOALS.md:88,337-338`; `OPERON-MODEL-6.0.0.md:247`;
`root_cli.py:570-591`; `accounts.py:305-315` (secrets layout).

---

### J30 — Restore on a fresh install

**Persona:** P1 moving to a new machine or recovering after disk loss.
**Preconditions:** a fresh 0.0.0 install; a backup file; optional
`--include-secrets`; no conflicting accounts.
**Design promise:** `operon root restore FILE [--include-secrets]`; with
secrets it keeps `root_id`, without secrets it creates a new `root_id` and old
remote profiles hard-fail (risk 16); backup excludes secrets/remote by default
(`OPERON-MODEL-6.0.0.md:247`); D14 lists `root restore` (`GOALS.md:88`);
§10.12 asks to restore on a fresh install and state what survives
(`GOALS.md:337-338`); AC15 includes restore (`GOALS.md:254-257`).

| # | Surface | Step | Expected result / artifact |
| --- | --- | --- | --- |
| 1 | installer | Install 0.0.0 on the new machine | Fresh `$ROOT`/`$DATA`/`$SECRETS`; possibly a new admin (J01) |
| 2 | CLI | `operon root restore backup.tar` | **Precondition undefined:** must the fresh install have an account? Must the root be stopped? Is a ticket required? |
| 3 | CLI | Check `root status --json` | Data restored; version/protocol validated? **No version check is specified** |
| 4 | CLI | Log in with the backed-up admin password | Success if accounts restored; the fresh install's generated admin may conflict |
| 5 | CLI | `root status` root_id | Old root_id if `--include-secrets`; new root_id otherwise |
| 6 | remote | Use an old remote profile | Hard fail on root_id mismatch when secrets were not restored; profile still listed but unusable |
| 7 | failure | Restore a backup from a different product/protocol version | **Undefined:** accept/migrate/refuse; no schema check stated |

**Expected artifacts:** restored `$DATA`; root_id per secrets choice; old
accounts/sessions; a migration/refusal report for incompatible backups.

**Failure modes:** restore over a running root; restore into a non-empty data
dir; backup truncated; secrets omitted (new root_id, old peers fail); backup
contains a different OS path layout; session keys missing (all sessions
invalid); file permissions after restore; the fresh admin account survives and
creates two admins.

**Convenience notes:** 7 steps; steps 2, 3 and 7 are unspecified. A novice
cannot know whether to create the admin before restoring or whether restore
replaces it. The model states the root_id consequence but not the operational
preconditions. This is a design-silence `UNKNOWN`, not a proven contradiction.

**Status:** `UNKNOWN` — J-11: restore preconditions (auth/ticket, stopped root,
empty data dir, version validation, conflict with the fresh admin) are not
defined; the journey’s expected result cannot be written.

**Evidence:** `GOALS.md:88,254-257,337-338`; `OPERON-MODEL-6.0.0.md:246-247`;
`root_cli.py:570-591` (no restore).

---

### J31 — Upgrade

**Persona:** P1 upgrading an installed root in place.
**Preconditions:** an installed root at build N; a newer signed package/build
N+1; a backup (J29).
**Design promise:** state machine `planned → downloaded → verified → applying →
switching → done`, `failed` + rollback per stage; journal
`$DATA/upgrade-journal.json`; verify sha256 + signature, extract
`releases/<version>/`, atomic `current` swap, snapshot before switch, restore
old current + snapshot on failure, keep one old version; user-level needs no
OS admin; update/reinstall preserves `root_id` (`$SECRETS/root-key`);
fresh/restore with secrets cleared creates a new `root_id`
(`OPERON-MODEL-6.0.0.md:239-247`); CLI `root update` (`GOALS.md:88`);
AC10 requires a ticket for root update (`GOALS.md:242-244`); §10.3 covers
upgrade/repair (`GOALS.md:311`).

| # | Surface | Step | Expected result / artifact |
| --- | --- | --- | --- |
| 1 | CLI | `operon root update --check` | Current build/version, available build, channel; no change |
| 2 | CLI | `operon root update --apply` (with a ticket per AC10) | **Blocked:** no ticket issuance (J-03); also root update is a built-in with no plan hash |
| 3 | CLI | Watch the journal | `downloaded → verified → applying → switching → done`; each with sha256/time |
| 4 | CLI | `operon version --json` | New build/version; protocol set; `root_id` unchanged |
| 5 | failure | Corrupt package / signature mismatch | `failed`; no switch; old current intact |
| 6 | failure | Switch fails | Rollback to old current + snapshot; one old release kept |
| 7 | CLI | Upgrade while a run is active | Undefined: is the run drained/cancelled, or does switch wait? |
| 8 | platform | macOS upgrade | External build (if no host); manifest must say so (`GOALS.md:264`); no local acceptance |

**Expected artifacts:** journal; new `releases/<build>/`; `current` symlink/
junction; retained old release; unchanged `root_id`; rollback receipt.

**Failure modes:** version identity is ambiguous — all products are 0.0.0 and
“nothing derives version from build” (`GOALS.md:42-44`), so “newer” is defined
by build number only; `root update` must compare builds, not versions, and the
design does not say so. No ticket; update runs an installer (current
`--installer` path) with no publisher check (peer CLI G-16); disk full;
antivirus locks the running exe; Windows file-in-use during switch; macOS
external package; journal unwritable.

**Convenience notes:** 8 steps; step 2 blocks. Step 3/7 are also underspecified
for a running system. The build-vs-version point is a P2 identity gap (J-26): AC1
reports both, but the upgrade decision rule is missing.

**Status:** `FAIL` — J-03 (P0, ticket) plus J-26 (build/version upgrade
identity, P2). The state machine itself is well designed.

**Evidence:** `GOALS.md:40-44,88,242-244,264,311`;
`OPERON-MODEL-6.0.0.md:239-247`; `root_cli.py:1432-1491` (current
`root update`, installer path).

---

### J32 — Uninstall with and without data

**Persona:** P1 removing the product, keeping or deleting data.
**Preconditions:** installed root; user-level or system-level; a decision about
`$DATA`/`$SECRETS`; no remote uninstall allowed.
**Design promise:** one user path: `operon root uninstall` delegates to the
local uninstaller, no separate logic; data default preserved with interactive
confirmation; no `--remote`; Windows GUI/`/UNINSTALL`, macOS pkg/pkgutil,
Linux `.run --uninstall`/package manager (`OPERON-MODEL-6.0.0.md:249-254`);
CLI `root uninstall` (`GOALS.md:88`); AC10 requires a ticket for root
uninstall (`GOALS.md:242-244`); §10.12 asks uninstall with/without data and
what survives (`GOALS.md:337-338`).

| # | Surface | Step | Expected result / artifact |
| --- | --- | --- | --- |
| 1 | CLI/UI | `operon root uninstall` | Confirmation describing exactly what is kept/deleted |
| 2 | CLI | Choose “keep data” | Program files removed; `$DATA`/`$SECRETS` remain; reinstall can reuse them |
| 3 | CLI | Choose “delete data” | Program + data + secrets removed; irreversible warning; audit before deletion |
| 4 | CLI | Add a ticket per AC10 | **No ticket surface** (J-03), and root uninstall has no plan hash |
| 5 | CLI | Run with `--json` / headless server | **Undefined:** the only described flow is interactive; `--json` + a confirm prompt has no contract; E2E operation 4 is a headless CLI uninstall |
| 6 | CLI | `operon root uninstall --remote` | Must be refused; no remote uninstall (`OPERON-MODEL-6.0.0.md:253`) |
| 7 | platform | Windows GUI vs macOS pkgutil vs Linux `.run` | Each delegates; the guide must show three different screens for the same command |

**Expected artifacts:** removed program tree; retained or deleted
`$DATA`/`$SECRETS`; an uninstall confirmation/audit; a reinstall that works
with retained data.

**Failure modes:** uninstall while the root is running; Windows file locks;
leftover services/scheduled tasks; data retained but secrets deleted (new
root_id on reinstall); deleting data without a backup; package manager vs
`root uninstall` double-removal; headless prompt hangs; ticket required but
unavailable.

**Convenience notes:** 7 steps; step 4 blocks the dangerous path and step 5
blocks the headless path. The “data default preserved” choice is only an
interactive prompt; there is no `--keep-data`/`--purge-data` in D14, so a
scripted uninstall cannot be written. A novice on Linux must know whether to
use the package manager or `operon root uninstall`; the model says “one user
path” but then lists three platform paths.

**Status:** `FAIL` — J-10 (P1): no non-interactive data-choice flags; AC10
ticket has no surface; interactive-only confirmation conflicts with the
`--json` promise. The delegation model itself is coherent.

**Evidence:** `GOALS.md:88,242-244,337-338`;
`OPERON-MODEL-6.0.0.md:249-254`; `root_cli.py:570-591` (no uninstall).

---

## 5. Contradiction register

Every entry is a place where at least one journey cannot close, or where two
contract clauses cannot both be true. “D” ids are the locked decisions in
`GOALS.md:75-92`; “model” means `OPERON-MODEL-6.0.0.md`; “AC” means the
acceptance criteria in `GOALS.md:216-257`.

| Id | Contradiction | Clauses | Journeys | Severity |
| --- | --- | --- | --- | --- |
| C01 | **Three first-admin origins.** The installer is said to generate the admin with a one-time password; the CLI is told to expose `account bootstrap`; the guide is told to have the novice create the admin in the UI. There is no rule for which one runs on a clean install, and `bootstrap` hard-fails once an account exists. | D14 (`GOALS.md:88`) vs model §2.3 (`:91`) and §10.1 (`:232`) vs §10.4 (`:313`) | J01–J03 | P0 |
| C02 | **Recovery is hidden and required.** D11 forbids every doc from mentioning that a recovery password exists; D15/AC14/AC15 require the guide to cover every failure and a novice to recover; §10.4 asks for a recovery path “without naming the mechanism”. No UI or CLI recovery surface is specified. | D11 (`:85`), D15 (`:89`), AC14/AC15 (`:250-257`), §10.4 (`:314`) | J06 | P0 |
| C03 | **Recovery bypasses lockout.** The recovery login clears the failure counter and lock; the lockout is the only online brute-force control. Neither D11 nor the guide says recovery is exempt or rate-limited. Current code confirms the bypass. | D11 (`:85`) vs model §2.3 (`:98`); `accounts.py:937-940` | J06, J07 | P1 |
| C04 | **No elevated-ticket issuance surface.** D10 says the user signs a ticket in UI or CLI; D14 has only `mcp-token issue/list/revoke`; D12 has no ticket page; the model says “type a password in UI/CLI” but names no control. An agent cannot perform AC10's dangerous operations, and a human cannot issue the ticket the agent needs. | D10 (`:84`), AC10 (`:242-244`), D14 (`:88`), D12 (`:86`), model `:109` | J04, J27, J31, J32 | P0 |
| C05 | **Ticket binding has no target for root built-ins.** The ticket is bound to the frozen plan hash and consumed at mailbox write; AC10 also requires tickets for account create/reset/delete, root update/uninstall and mode change — root built-ins that never enter a mailbox and have no plan hash. | D10 (`:84`), AC10 (`:242-244`), D6 (`:80`), model §7 (`:200-202`) | J04, J27, J31, J32 | P0 |
| C06 | **Remote authority has no exchangeable credential.** D9 makes B's account password the authority and forbids storing it; D8 defines only a root-key request signature; no token, session, refresh or re-prompt rule is defined for the second request. `remote add` has no password flag in D14. After the first handshake, a client root cannot authenticate a run. | D9 (`:83`), D8 (`:82`), D14 (`:88`), AC7 (`:233-235`) | J21, J22, J25 | P0 |
| C07 | **Grants removed but still in the model flow.** D9 deletes grants and the grant gate; model §2.4 still makes the first `remote add` depend on a B-side grant and a `grant_id`, and the current root CLI still requires an origin/grant object for a remote mailbox write. The 0.0.0 replacement flow is not written. | D9 (`:83`) vs model §2.4 (`:106`); `root_grants.py`; `root_cli.py:1916-1921` | J21–J25 | P1 |
| C08 | **Allowed local asset reference has two roots.** D5/AC6 require local references **outside** root data/root/release/cache/secrets; model §5 requires a local source to be normalized **inside** `$DATA/workspaces/<account>/`, which is inside data. The same file is both allowed and forbidden depending on which clause wins. | D5 (`:79`), AC6 (`:230-232`) vs model §5 (`:159`) | J19, J20 | P0 |
| C09 | **Two slot versions/majors are impossible.** All slot products are 0.0.0 and `(name, version)` is unique; the 0.x exception pins protocol 1 for version 0.0.0. AC5 requires two versions of one slot name with different protocol majors and §10.8 requires installing a second version. There is no version number left to distinguish them. | D1 (`:75`), §1.1 (`:37`), D3 (`:77`), §1.2 (`:65-69`) vs AC5 (`:224-227`), §10.8 (`:322`) | J17 | P0 |
| C10 | **Capsule import has no export or destination.** D14 adds `capsule import`; D4 only defines build; D14 has no `capsule export`/`list`, and the build artifact path is unstated. Import collision/overwrite/origin policy is undefined. | D14 (`:88`), D4 (`:78`), §10.6 (`:318`) | J10 | P1 |
| C11 | **Capsule slot model changed without rewriting the header.** D4 says steps pin `slot {name, protocol}` and the capsule carries the sorted union; model §6.2 says the header carries `slot_version` and **no** `slot_name`, with the slot name resolved by reverse lookup. Which field preflight/dispatch reads is ambiguous. | D4 (`:78`) vs model §6.2 (`:176-184`) | J09, J12, J17 | P1 |
| C12 | **Resume has no checkpoint.** D6/AC11 promise `run resume` after a root crash; the model's run directory has no journal schema and the mailbox is one-shot. Nothing says which steps completed, what a resumed step redoes, or how an orphan slot child is handled. | D6 (`:80`), AC11 (`:246`) vs model §7–8 (`:200-218`) | J16 | P1 |
| C13 | **Uninstall is interactive-only but `--json` is mandatory.** D14 says every command has `--json`; model §10.3 says data is preserved by default with an interactive confirmation and no flags. A headless uninstall (E2E operation 4) cannot answer the prompt, and AC10 wants a ticket for uninstall. | D14 (`:88`), AC10 (`:242-244`) vs model §10.3 (`:249-254`) | J32 | P1 |
| C14 | **Restore preconditions are unwritten.** D14 has `root restore`; the model only says secrets decide the root_id. It does not say whether the root must be stopped, whether a fresh admin must exist, whether an empty data dir is required, or whether version/protocol is validated. | D14 (`:88`), model §10.2 (`:246-247`) | J30 | P1 |
| C15 | **`ui/1` validation at install time is impossible.** D12 says the installer validates `ui.json` against installed module commands/fields; modules (slots/libraries) are installed after the root, so at install time there is nothing to validate. The degrade-to-generic rule has no defined trigger/owner. | D12 (`:86`) vs D3 (`:77`) | §10.8 (no direct journey; trial blocker) | P1 |
| C16 | **“Module manifests are the single source” excludes root built-ins.** D13 says CLI parsers/MCP schemas/UI forms are generated from module manifests; D14 also requires account, root, login and `mcp-token` commands, and D12 requires built-in editors — none are modules. The source of truth for those surfaces is unspecified. | D13 (`:87`), D14 (`:88`), D12 (`:86`) | J08, J09, J26 | P1 |
| C17 | **`--json` vs interactive prompts.** Login, password change, reset and uninstall prompt for input; D14 promises `--json` on every command and documented exit codes but defines no stdin/EOF/non-TTY contract. | D14 (`:88`) | J05, J32 | P1 |
| C18 | **“Wire ports” vs no dataflow.** §10.5 tells the novice to wire ports; the model says parameters are literal and there is no inter-node data transfer. Either the guide uses a word that has no operation, or the graph model is missing edges. | §10.5 (`:315`) vs model §6.1 (`:171`) | J08 | P1 |
| C19 | **https/vpn promised without a trust flow.** D8 says all four transports share one API; model §6.0.0 says only ssh/loopback are implemented and https/vpn fail with `remote_unsupported_channel`; no certificate generation/import/pinning/rotation or VPN verification is specified, yet §10.10 requires step-by-step setup. | D8 (`:82`) vs model `:111`; §10.10 (`:330-332`) | J23, J24 | P1 |
| C20 | **UI must never hold passwords, but must sign tokens/tickets.** D12 says the UI never holds passwords; D10 requires a human-signed token/ticket in UI or CLI, which needs the account password. “Transient form input” vs “hold” is not defined. | D12 (`:86`), D10 (`:84`) | J26, J27 | P2 |
| C21 | **Headless server has no first-run UI but §10.4 is UI-first.** §7 admits server installs after `ssh`; §10.4 tells the user to launch the UI and create the admin. `account bootstrap` is the only headless path and is absent from the guide outline. | §7 (`:264-265`), model §10.1 (`:238`), §10.4 (`:313`), D14 (`:88`) | J01–J03 | P1 |
| C22 | **“One user path” uninstall, three platform paths.** The model says only `operon root uninstall` delegates, then lists Windows GUI/`/UNINSTALL`, macOS pkgutil and Linux `.run`/package manager. The guide cannot show one screen for all three. | model §10.3 (`:249-254`) | J32 | P1 |
| C23 | **D14 command list is incomplete against D12/D15.** D12 promises accounts, remote, library/slot, mcp-token and backup/restore UI pages; D14 promises root backup/restore/uninstall, slot/library/run/graph/capsule/asset nouns and mcp-token. The current 0.x parser has none of the native nouns and no backup/restore/uninstall. | D12 (`:86`), D14 (`:88`), current `root_cli.py:498-650` | J01–J32 (baseline) | P1 |

---

## 6. §10 trial-guide coverage check

§10 defines a 14-section novice guide (`GOALS.md:296-345`). The table compares
the outline with the operations this audit exercised. “Covered” means the
outline names the operation; “missing” means the operation exists in D14/D12
but has no place in the outline, or the outline names it without the exact
action the novice needs.

| § | Section | Operations covered | Missing / under-specified | Novice risk |
| --- | --- | --- | --- | --- |
| 1 | What Operon is | Three products, root, local vs remote, slot, library, graph, capsule, asset, receipt, one diagram | Root/slot/library version axes; protocol vs product version; `root_id`; mailbox/plan; asset vs asset *plan* vs requirement; receipt vs run directory | High: the glossary is the only place these are defined, and it is §14, after the reader has already met them |
| 2 | Before you start | OS, disk, network, terminal per platform, copy-paste paths, install locations, data dirs, exit codes | PowerShell execution policy and unsigned-installer warning; WSL vs native path forms; per-mode exact paths (portable/user/system); meaning of exit `3` vs `4` vs `5`; how to read a *module* exit code vs a *root* exit code | High: a Windows novice will hit SmartScreen and a path with spaces before install |
| 3 | Install | Windows wizard, macOS pkg, Linux installer, `version --json`, uninstall, upgrade, repair, screenshots/ASCII | Actual screenshots/ASCII (the contract demands them); checksum tool per OS; silent `/VERYSILENT`; `admin-password.txt` location/lifetime; macOS external-build caveat; Linux distro matrix; what “repair” does | High: step 3 has no visual reference and no exact expected output for the version command |
| 4 | First run and sign-in | Launch, admin creation, password rules/weak behavior, recovery (unnamed), lockout, change password, logout/in, multiple accounts/roles | Which of the three admin origins happens (C01); `account bootstrap` command; recovery entry point (C02); unlock command for a sole admin; role change; account delete; accounts UI page; exact password policy | **Blocked:** the first sentence (“create the admin account”) has no defined surface |
| 5 | Graphs | Create, add operators, wire ports, save, version, import/export, validation errors, where files live | “Wire ports” meaning (C18); graph import/export commands (D14 has none); graph delete; exact revision-conflict message; graph file path; library-not-installed error | High: “wire ports” sends the reader to a non-existent operation |
| 6 | Capsules | What a capsule pins, build from a valid graph, required slot protocols view, environment lock, import from another root, verify, expected failures | Build artifact path; `env lock` ordering; capsule export (C10); import destination/overwrite; verify error codes; required-protocols *view* (no UI page); `slot_version` vs D4 union (C11) | High: the reader cannot find the artifact to import |
| 7 | Assets | Asset library, requirements, add a local reference (allowed vs forbidden, why), upload for remote use, resolve a plan by hand, preflight reports | `asset add`/requirement editor (D14 has only status/list/resolve); allowed-root contradiction (C08); upload command; `asset resolve` invocation; exact preflight output; share-vs-upload | **Blocked:** “add a local reference” has no command or screen |
| 8 | Libraries and slots | Install a wheel, install a slot, second version, list, switch, build your own, protocol rule, `ui/1` pages and generic fallback | Slot package authoring/`slot-manifest.json`; second version (C09 impossible); slot uninstall; library build/uninstall; switch semantics; `ui/1` validation timing (C15); fallback warning; protocol-mismatch example | **Blocked:** second version cannot be demonstrated |
| 9 | Run locally | Choose graph/capsule, preflight, start, watch console, cancel, resume after crash, receipt, outputs, common errors | Exact preflight/error codes; console path; how to open outputs; port/permission errors; resume semantics (C12); cancel flags; retry/idempotency; target selector for later remote use | High: “resume after crash” has no expected state |
| 10 | Run remotely | What a remote root is, add a peer with loopback/https/vpn/ssh, credentials, what is stored where, run, fetch receipt, disconnect, remove, failure modes | Post-bind credential/session (C06); https certificate/trust (C19); VPN verification; ssh key generation and `--install-key`; fingerprint confirmation UX; `remote show`; receipt-fetch RPC; result location; one-hop rejection; per-channel error codes | **Blocked:** after add, the guide cannot say what credential is reused |
| 11 | Agent via MCP | What MCP is, sign a token in UI/CLI, configs for popular clients, ask agent to list modules/run a capsule, revoke, aftermath, elevated-ticket flow | Exact `mcp-token issue` flags; UI token page; concrete client configs (Claude Desktop/Cursor/etc.); token expiry/rotation; elevated ticket issuance (C04) and prompts; revoked-cache timing; out-of-scope error | **Blocked at elevated:** the flow has no surface |
| 12 | Backup, restore, uninstall | Backup to a folder, restore on fresh install, uninstall with/without data, what survives | `--include-secrets` warning; backup consistency while running; restore preconditions (C14); uninstall `--keep-data/--purge-data` (C13); headless; platform delegation; what survives a reinstall | High: restore/uninstall steps cannot be written exactly |
| 13 | Troubleshooting | Port busy, certificate warning, ssh refused/timeout, protocol mismatch + two fixes, slot missing, asset unavailable on target, token expired/revoked, account disabled, data dir not writable, logs, support bundle | Exact error code → cause → fix mapping; log paths per OS; support-bundle command/surface; “protocol mismatch” two fixes are not enumerated; cert/ssh commands; VPN; last-admin locked; install rollback | High: a novice needs copy-paste diagnostics, not a topic list |
| 14 | Glossary and command cheat sheet | Every CLI command with one example, every UI page, protocols in plain words | D14 has ~50 commands but the guide outline gives one example each without argument details; missing pages (accounts/slot/mcp-token/backup) cannot be listed; protocol names vs product versions; exit-code table | High: “every command” is an enormous section with no generated source; it will drift from D13 |

### 6.1 Operations of a product/channel the outline does not cover

The following are reachable operations in D12/D14 or in the model, but have no
place in §10's 14 sections:

- **CLI, root built-ins:** `mailbox put`, `mailbox ls`, `module list`,
  `module help`, `module describe`, `receipt wait`, `root mode`, `root audit`,
  `account bootstrap`, `account delete`, `account reset`, `account unlock`.
- **CLI, business nouns:** `env lock`, `asset status`, `asset list`,
  `asset resolve`, `graph delete`, `capsule verify`, `slot build`,
  `slot uninstall`, `library build`, `library uninstall`, `remote show`,
  `remote connect`, `mcp-token list`, `run resume`, `run cancel`,
  `root backup`, `root restore`, `root uninstall`.
- **Graph/capsule:** export and import of a graph (D14 has no verbs), capsule
  export, capsule import destination, `env lock` acquisition order.
- **Assets:** creating a requirement, adding a local reference, uploading for a
  remote root, sharing a reference explicitly, resolving a plan by hand.
- **Remote channels:** HTTPS certificate/trust setup, VPN verification,
  SSH key generation/authorization and `--install-key`, fingerprint
  confirmation, receipt fetch, disconnect semantics, one-hop rejection.
- **MCP:** elevated-ticket issuance, token rotation, concrete client configs,
  revoked-token timing, out-of-scope behavior.
- **Installer:** silent install, repair, upgrade, uninstall data choice,
  checksum verification per OS, macOS external-build caveat.
- **Authoring:** slot package layout/`slot-manifest.json`, library wheel
  layout, `ui/1` page authoring and fallback.

### 6.2 Steps that would stump a complete novice

1. **“Create the admin account”** — no statement whether to use the UI (no
   form), the installer (where is the file?), or `account bootstrap` (not in
   the guide).
2. **“Recovery path (without naming the mechanism)”** — an instruction the
   guide is forbidden to explain (C02).
3. **“Wire ports”** — the graph has no inter-node data (C18).
4. **“Add a local reference”** — no add command/editor, and the allowed folder
   is contradictory (C08).
5. **“Install a second version”** — impossible under the version rules (C09).
6. **“Add a peer … https/vpn”** — no certificate/trust/VPN-verification steps
   (C19).
7. **“What is stored where”** — profiles hold url/channel/identity only, but
   the credential that makes the next request is never named (C06).
8. **“Sign a token in the UI”** — no token page in D12's list; only C8 says it
   will be added.
9. **“The elevated-ticket flow with exact prompts”** — no issuance surface
   (C04/C05).
10. **“Restore on a fresh install”** — no rule whether to create the admin
    first, stop the root, or empty the data dir (C14).
11. **“Uninstall with/without data”** — no flags; only an interactive prompt
    (C13).
12. **“Protocol mismatch — the two fixes”** — the two fixes are never
    enumerated.
13. **“Collect a support bundle”** — no command or UI action.
14. **“Every CLI command with one example”** — D14 is incomplete and the
    generated catalog does not exist yet (ACTION-CATALOG is 6.x).
15. **“What you should see”** for errors — no golden outputs or error-code
    table exists.

---

## 7. Gap table

Ids are local to this audit (`J-xx`) because the peer `cli.md` already uses
`G-xx`. Severity follows `GOALS.md:176-179`: **P0** = design cannot close /
trial blocked / security hole; **P1** = missing or awkward capability that
breaks the novice path; **P2** = polish/documentation.

| id | severity | journey | blocker | fix |
| --- | --- | --- | --- | --- |
| J-01 | P0 | J01, J02, J03 | Three first-admin origins: installer-generated password (model §2.3/§10.1), `account bootstrap` (D14), UI creation (§10.4); `bootstrap` hard-fails once an account exists; no rule for GUI vs silent vs headless | Choose one authoritative path and write it in D14/§10.4: e.g. installer creates the admin and shows a one-time secret (GUI) or writes a 0600 file (silent); `bootstrap` is allowed only when zero accounts and only on the CLI; the UI shows a “create first admin” form only when zero accounts and the installer did not create one. Delete the losing paths from the model |
| J-02 | P0 | J21, J22, J25 | After `remote add`, no credential/session exists: D9 forbids storing B's password, D8 only signs with A's root key, D14 has no password flag or token command; the second request cannot authenticate | Define a per-profile session credential: password submitted once at add (stdin prompt), exchanged for a signed, revocable, short-TTL session token stored like a secret (excluded from backup/export); define refresh/re-prompt, revocation (password change/disable), and audit fields. Or state that every remote run re-prompts, and add `--password-stdin` |
| J-03 | P0 | J04, J27, J31, J32 | AC10 requires human-signed elevated tickets for account create/reset/delete, root update/uninstall and mode change; D10 binds them to a frozen plan hash consumed at mailbox write; D14/D12 have no issuance command/page; root built-ins never enter the mailbox | Add `elevated issue/list/revoke` (CLI) and a UI confirm page; bind to `{command, argv/body hash, account, expiry}` for root built-ins and to `plan_id + plan_hash` for mailbox plans; define the first-admin bootstrap exception, single-use consumption, replay rejection and audit |
| J-04 | P0 | J19, J20 | D5/AC6 say local references must be outside root data/root/release/cache/secrets; model §5 says they must be inside `$DATA/workspaces/<account>/` (inside data); no `asset add`/editor exists to create the reference | Pick one rule. Recommended: allow only `$DATA/workspaces/<account>/` (inside data) and explicitly reject the other protected roots; update D5/AC6. Add `asset add` (or a graph/capsule asset editor) with path + realpath + digest and a dry-run resolve |
| J-05 | P0 | J06 | D11 forbids docs from mentioning recovery; D15/AC14/AC15 and §10.4 require a novice to recover; no UI screen or CLI verb exists for the recovery login | Allow the guide to describe *where* to recover and *what to type* without printing the secret (e.g. “choose Recover access on the login page; enter the recovery secret from your deployment record”); add a rate-limited, audited recovery entry in the login UI and a CLI `account recover`; or remove recovery from the novice acceptance path and say so |
| J-06 | P0 | J17 | All slot products are 0.0.0, `(name, version)` is unique, and 0.x pins protocol 1; AC5/§10.8 require two versions with different protocol majors | Give slots a real package version axis (1.0.0, 1.1.0, 2.0.0) independent of the product release, with `protocol == major(version)`; update D1/§1.1/D3/§1.2 and AC5; keep the product 0.0.0 |
| J-07 | P1 | J10 | `capsule import` exists but no `capsule export`/`list`, no artifact path, no import collision/origin/overwrite policy | Add `capsule export --out` and `capsule list`, define the store path and a stable id; define import as id-idempotent, verify hash, record origin, refuse conflicting bytes |
| J-08 | P1 | J23, J24 | D8 promises https/vpn; model §6.0.0 implements only ssh/loopback (`remote_unsupported_channel`); no certificate generation/import/trust/pinning/rotation and no VPN verification steps | Either scope 0.0.0 explicitly to ssh+loopback and change D8/AC7/§10.10, or specify the full TLS bootstrap (root CA, leaf, pinning, rotation) and a VPN label verification procedure with OS commands |
| J-09 | P1 | J16 | AC11 promises resume after a root crash; no run journal/checkpoint schema or step-state semantics; mailbox is one-shot | Define `$DATA/runs/<run_id>/journal.json` (step states, attempt ids, output digests), orphan-child handling, resume point, and a cancel/resume RPC; add a crash-injection E2E test |
| J-10 | P1 | J32 | Only interactive uninstall/data choice is described; D14 promises `--json`; no `--keep-data`/`--purge-data`/`--yes`; AC10 ticket has no surface | Add explicit data flags, `--yes`/non-TTY behavior, `--json` result, and a headless path; bind the ticket as in J-03 |
| J-11 | P1 | J30 | Restore preconditions are unspecified: stopped root? empty data dir? existing fresh admin? version/protocol validation? ticket? | Document and enforce: root stopped, target data dir empty or explicit `--force`, backup manifest/version checked, `--include-secrets` decides root_id, fresh admin replaced/merged deterministically, audit record |
| J-12 | P1 | J02, J04, J05, J12, J18, J26 | Required surfaces are absent in the current shell/CLI: accounts page, slot/library pages, run target selector, mcp-token page, backup/restore page; native slot/library/run/asset/graph/capsule nouns | Implement C8/C9 as one catalog-driven change; until then mark every affected guide step UNVERIFIED and do not ship the trial build |
| J-13 | P1 | J21, J22 | `remote add` lacks the password prompt/stdin, fingerprint confirmation UX, key generation/print and `--install-key`; current profiles have no password/token field | Add `--password-stdin`, explicit fingerprint display + `--fingerprint` confirmation, `remote key`/`--install-key`, and `remote show --json` fields; document what is stored where |
| J-14 | P1 | J09, J12, J17 | D4 (steps pin `slot{name,protocol}`, header carries the union) vs model §6.2 (header `slot_version`, no `slot_name`, reverse lookup); preflight/dispatch field is ambiguous | Freeze the capsule/1 header: keep per-step `{name, protocol}` and a top-level protocol union; delete `slot_version`/reverse lookup from the 0.0.0 model; define dispatch by step |
| J-15 | P1 | §10.8 (no direct journey) | D12 says the installer validates `ui/1/ui.json` against installed module commands/fields; modules are installed later | Validate at module install/reload (root), not root install; define the owner and the generic-form fallback warning; keep installer validation only for built-in pages |
| J-16 | P1 | J08, J09, J26 | D13 says module manifests are the single source for CLI/MCP/UI; D14/D12 also require root built-ins (accounts, login, root, mcp-token) and built-in editors that are not modules | Declare root built-ins in a signed built-in manifest with the same schema, or explicitly exempt them in D13 and generate their UI forms from a separate table |
| J-17 | P1 | J05, J32 | D14 promises `--json` on every command; login/password/reset/uninstall prompt interactively; no stdin/EOF/non-TTY/exit-code contract | Define `--password-stdin`, `--yes`, non-TTY detection, exit `2` on missing input, and JSON error objects on stderr; document which commands are interactive |
| J-18 | P1 | all | No trial guide, no golden outputs, no error-code table, no support-bundle surface; AC14 requires a scripted clean-prefix walkthrough that reproduces promised output | Generate the guide from a real E2E run (capture stdout/stderr per step), publish an error-code table, add `root support-bundle`, and attach the walkthrough log as AC15 evidence |
| J-19 | P1 | J08 | §10.5 says “wire ports” but the model says no inter-node data transfer; D14 has no graph import/export | Either remove “wire” and explain that ports are parameter inputs, or add explicit edges/dataflow to the graph model; add `graph export/import` if §10.5 keeps the promise |
| J-20 | P2 | J12 | AC5/§10.9 say “specific error”/“slot missing” but no code or message is named | Name the code (e.g. `slot_protocol_unavailable`), include the capsule step, required protocol and installed alternatives in the detail, and print it verbatim in the guide |
| J-21 | P2 | J29 | Backup while running, backup inside `$DATA`, and no `backup verify` are undefined | Add a quiesce/snapshot rule, refuse targets inside the data root, and add `root backup --verify` or make restore `--dry-run` the verifier |
| J-22 | P2 | J24 | VPN is only a label; no OS verification or troubleshooting steps; a novice cannot tell whether traffic uses the VPN | Add a “verify your VPN” subsection with OS commands and a per-channel failure table; state clearly that the label adds no cryptographic guarantee |
| J-23 | P2 | J07, J28 | Sole-admin lockout has no UI unlock; disabling the last admin has no guard; recovery is the only way back | Add a last-admin guard (refuse or require a second admin + ticket), expose unlock in the accounts page, and document the 15-minute wait |
| J-24 | P2 | J04, J28 | No role-change command; accounts page is absent; one-time passwords are printed to a stream | Add `account role`, an accounts table with role/status/disable/reset/delete, and a one-time-password reveal/copy control with a clear “shown once” warning |
| J-25 | P2 | J09, J26 | `module describe` returns no command/argument/target schema in the current baseline; D13 needs it for UI forms | Emit `commands[]` with positional args, flags, file/JSON types, target schema and role, from the same manifest that generates CLI/MCP |
| J-26 | P2 | J31 | Upgrade identity is ambiguous: all products are 0.0.0 and “nothing derives version from build” (`GOALS.md:42-44`), so a newer release can only be a larger build, but `root update`/the state machine speaks of versions and never states the comparison | State the upgrade predicate: compare `build` ints (and protocol ids), never 0.0.0 product strings; print current/available build in `root update --check`; add a test that a same-version/higher-build package upgrades |

---

## 8. UNVERIFIED list

The following could not be verified statically or by execution. None of them
was used to mark a journey `PASS`; where a journey depends on one, the status
is `UNKNOWN` or the item is called out in the journey.

| # | Item | Why unverified | What would verify it |
| --- | --- | --- | --- |
| U1 | Windows installer wizard/silent flow, `admin-password.txt` creation/deletion, directory selection, UAC | No installer was run; `installer/` is C# and has no Inno script or password string; `scripts/install.ps1` was not executed | Execute the installer on a clean Windows VM and inspect the file lifecycle |
| U2 | Clean-machine first run and login UI | No UI was launched; the current shell is the 6.x canvas studio, not the 0.0.0 fixed shell | Run the built 0.0.0 UI on a clean prefix |
| U3 | Recovery login UI/CLI path | No recovery surface exists in D12/D14; current `Login.tsx` has no link; `recovery_login` is not wired to a CLI | Implement and run the recovery flow, including lockout interaction |
| U4 | Remote loopback/ssh/https/vpn behaviour, fingerprint pinning, nonce replay, audit root_id | No second root, sshd or network was run; `root_remote.py` is 6.0.0 and refuses https/vpn | Two isolated roots on loopback + a local sshd; a TLS test server |
| U5 | MCP token issue/verify/revoke, scope/elevated checks | No MCP client was run; current server uses scoped `Client` keys, not `mcp-token/1` | Run the MCP server with a real token and a scripted client |
| U6 | Capsule `resume`/`import` internals | Only grep-level reads of `capsule/service.py`; the 0.x handlers do not expose them | Unit/integration test of `CapsuleService.resume/import_` with a crashed run |
| U7 | Slot package install/uninstall, protocol dispatch, active-task refusal | Current handler installs a tree (`tree_fp`), not `<data>/slots/<name>/<version>`; no 0.0.0 slot installer exists | Build a slot package and run AC5's two-version test |
| U8 | `run` actually executes and returns artifacts | Current `_run` returns `executed=False` (`root_modules.py:493-520`); no real run was executed | Execute a capsule against a real slot and compare receipt/artifacts |
| U9 | Cancel kills the process tree on Windows | No cancel handler exists in the current root | Spawn a child/grandchild, cancel, assert both gone |
| U10 | Root CLI session enforcement and exit codes at runtime | Static read plus peer audit; no command was run | Integration test with/without a session for every mutating verb |
| U11 | macOS `.pkg`/notarization and Linux `.run`/deb/rpm | No macOS/Linux build host in this session | Platform install gates M2/M3 |
| U12 | `ui/1` installer validation and generic fallback | No `ui.json` validator was run; modules are installed after the root | Install a module with an invalid page and observe the fallback warning |
| U13 | Current tree's `root update` path and rollback | No upgrade package was applied; `root_cli.py:1432-1491` delegates to an installer | Apply a test build and simulate a failed switch |
| U14 | Account `mcp_keys`/`elevated` records | Read by grep only; not exercised | Unit test of issue/verify/revoke/expiry |

---

## 9. Evidence ledger and closing statement

### 9.1 Primary text read

- `docs/design/OPERON-0.0.0-GOALS.md` in full (345 lines): D1–D18 at
  `:75-92`; protocols at `:46-69`; module catalog at `:96-110`; phases at
  `:114-145`; audit rules at `:169-212`; AC1–AC15 at `:216-257`; environment
  at `:261-268`; trial outline at `:296-345`.
- `docs/design/OPERON-MODEL-6.0.0.md` in full (278 lines): accounts `:89-98`;
  auth/remote/MCP `:100-111`; slots `:143-146`; libraries `:148-153`; assets
  `:155-161`; graph/capsule `:165-184`; mailbox/run `:188-218`; UI `:220-225`;
  install/upgrade/uninstall `:229-254`; invariants `:266-278`.
- `docs/design/ACTION-CATALOG-2026-12-11.md` in full (208 lines): the
  one-catalog/three-surfaces rule and the 387-action 6.x baseline. It is a
  6.x artifact; the 0.0.0 catalog does not exist.
- Headings and counts of `docs/design/USER-ACTION-MATRIX-2026-12-11.md` and
  `docs/design/USER-FLOW-SIMULATION-2026-12-11.md` (J1–J12, personas A–E).
  Their verdicts were not inherited; this audit re-derived each journey from
  the goals/model.

### 9.2 Code read (static)

- `operon/root_cli.py` (2,118 lines): parsers `:480-650`; account handlers
  `:886-1013`; session/auth `:795-850`; remote `:1583-1703`; root
  `:1388-1580`; grants `:1705-1811`; remote mailbox `:1906-1925`.
- `operon/accounts.py` (1,188 lines): constants `:58-82`; fallback
  `:427-460`; bootstrap/create `:674-720`; reset/unlock/change `:774-829`;
  lockout/login `:833-900`; recovery `:911-960`; MCP keys `:1025-1120`.
- `operon/root_modules.py` (952 lines): module table `:58-125`; handler map
  `:887-900`; slot install `:544-615`; run `:493-541`; graph `:402-430`.
- `operon/root_remote.py` (566 lines): profile/channels `:17-66`; unsupported
  channels `:40,445,541`.
- `operon/mailbox.py` (plan types `:31-53`; envelope/receipt `:400-470`;
  redaction `:80-110`).
- `operon/capsule/service.py` (import/export/verify entry points
  `:2108-2130,2874-2900`; `verify.py:38-81`).
- `installer/` listing and `installer/*.cs` grep; `frontend/src/App.tsx`
  component imports; `frontend/src/Login.tsx:6-59`;
  `frontend/src/RemotePanel.tsx:16`.

### 9.3 Files created/modified

Only this file was created: `docs/audit/0.0.0/journeys.md`. No file under
`operon/`, `frontend/src/`, `tests/`, `library/seed/` or `installer/` was
modified. The peer audit `docs/audit/0.0.0/cli.md` was read but not edited.

### 9.4 Counts reconciliation

- 32 journey sections: J01–J32 (matrix §3; sections §4).
- `PASS` 14: J05, J07, J08, J09, J11, J12, J13, J14, J15, J18, J20, J26,
  J28, J29.
- `FAIL` 14: J01, J02, J03, J04, J06, J10, J17, J19, J21, J22, J25, J27,
  J31, J32.
- `UNKNOWN` 4: J16, J23, J24, J30.
- P0 gaps 6: J-01…J-06. P1 gaps 13: J-07…J-19. P2 gaps 7: J-20…J-26.

### 9.5 Closing statement

The 0.0.0 design is much clearer about *semantics* (products, protocols,
mailbox, run engine, receipts) than about *identity and credentials*. Four of
the six P0 gaps are identity/credential gaps: who the first admin is, what a
remote root presents after `remote add`, how a human signs a dangerous
operation, and how recovery is both secret and teachable. The remaining two
P0s are a direct version-arithmetic contradiction (slots) and a direct
filesystem-boundary contradiction (assets). These are not implementation
details that Phase C can paper over; they change what the trial guide can say,
so they block Gate A under D18. The six P1 groups (capsule import, https/vpn,
resume, uninstall/restore, missing surfaces, and the `ui/1`/D13 source-of-truth
questions) are closable in Phase B without changing the product model.
J-18 (the guide and its golden outputs) is the integration test for all of
them: if the guide cannot be written with exact expected output, the design is
not closed.

---

## Appendix A — Required-coverage map

The task list (m00001) against the journeys and their verdicts. Every required
item is present; `UNKNOWN` is not a pass.

| Required journey | Journey | Status |
| --- | --- | --- |
| First install on a clean machine | J01 | FAIL |
| First launch / sign-in | J02 | FAIL |
| Admin account creation | J03 | FAIL |
| Second account + role | J04 | FAIL |
| Password change | J05 | PASS |
| Recovery path | J06 | FAIL |
| Lockout after 5 failures + unlock | J07 | PASS |
| Graph authoring | J08 | PASS |
| Capsule build | J09 | PASS |
| Capsule import from another root | J10 | FAIL |
| Local run | J11 | PASS |
| Preflight: missing slot | J12 | PASS |
| Preflight: missing asset | J13 | PASS |
| Preflight: path escape | J14 | PASS |
| Run cancel | J15 | PASS |
| Resume after root crash | J16 | UNKNOWN |
| Slot install + second version + uninstall | J17 | FAIL |
| Library build + install | J18 | PASS |
| Asset local reference (allowed) | J19 | FAIL |
| Asset local reference (forbidden) + cross-root | J20 | PASS |
| Remote peer via loopback | J21 | FAIL |
| Remote peer via ssh | J22 | FAIL |
| Remote peer via https | J23 | UNKNOWN |
| Remote peer via vpn | J24 | UNKNOWN |
| Remote run + receipt fetch | J25 | FAIL |
| MCP token issue → agent run → revoke → rejected | J26 | PASS |
| Elevated ticket for account creation | J27 | FAIL |
| Disabled account | J28 | PASS |
| Backup | J29 | PASS |
| Restore on a fresh install | J30 | UNKNOWN |
| Upgrade | J31 | FAIL |
| Uninstall with/without data | J32 | FAIL |

**Total:** 32 required journeys; 14 PASS, 14 FAIL, 4 UNKNOWN.

End of audit.

