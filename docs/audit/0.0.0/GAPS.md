# OPERON 0.0.0 — Cross-Audit Gap Register

Status: **v1**. All four audits are complete (cli, ui, mcp, journeys). This file
is the single merge point: it is finalised before Phase B freezes, and no P0 may
remain open at Phase E.

Method: every entry below is lifted from one of the per-audit files and then
de-duplicated across audits. The per-audit files stay authoritative for the
line-level detail; this register only assigns ownership, phase and acceptance.

- CLI detail: `docs/audit/0.0.0/cli.md` — 55 D14 commands (22 present /
  17 non-conforming / 16 missing), 4 deletions, gaps G-01…G-30
  (P0 8 / P1 10 / P2 12).
- UI detail: `docs/audit/0.0.0/ui.md` — 80 call chains (30 present /
  16 non-conforming / 22 missing / 12 unverified), gaps UI-01…UI-30
  (P0 9 / P1 15 / P2 6).
- MCP detail: `docs/audit/0.0.0/mcp.md` — 152 static tools + 13 module tools,
  gaps M-01…M-25 (MISSING 10 / NON-CONFORMING 14 / UNVERIFIED 1;
  P0 6 / P1 11 / P2 8).
- Journeys detail: `docs/audit/0.0.0/journeys.md` — 32 journeys (14 pass /
  14 fail / 4 unknown), 23 decision contradictions C01–C23, gaps J-01…J-26
  (P0 6 / P1 13 / P2 7).

## P0 register (merged, 22 themes; v1 appends P0-15…P0-22 below)

| # | theme | sources | owning phase | fix (summary) | acceptance |
| --- | --- | --- | --- | --- | --- |
| P0-1 | Root mutations run with no session; any local process that can invoke `operon` may delete/reset admins, flip mode, run installers | `operon/root_cli.py:833-834`, `:838-839`, `:2062` (G-01) | C4, C9 | Every mutating command requires a session or a consumed one-time bootstrap token; read-only commands allowlisted explicitly | AC3, AC10 |
| P0-2 | Constant plaintext recovery password `[legacy fallback password]` plus per-user fallback hash files; `DesktopAccount.password` holder kept on the web side | `operon/accounts.py:69`, `:305-315`, `:911-960`; `src/web/ui_auth.py:149-154` (G-02, UI-12) | C4 | Delete `FALLBACK_PASSWORD`, `secrets/fallback/`, `recovery_login`, `login_with_fallback`, `DesktopAccount.password`; any recovery digest is `sha256`-only and never documented | AC2, AC18 |
| P0-3 | Grant surface and grant gate on remote mailbox writes contradict D9 (remote authority = B's account pool) | `operon/root_cli.py:630-643`, `:1916-1921`, `:1947`; `operon/root_grants.py:172-177` (G-03) | C4, C10 | Delete grant commands, store, gate and errors; remote access flows through authenticated sessions and `run --target` | AC7 |
| P0-4 | No `mcp-token issue/list/revoke`; keys carry no scope/root binding; elevated tokens not bound to a plan hash; no UI surface | `operon/accounts.py:1025`, `:1105`; `operon/authorization.py:268`; `frontend/src/AgentPanel.tsx` (G-04, UI-02) | C4, C8 | Three commands + UI screen; key record `{account, role, scope, root_id, expires_at, revoked_at}`; ticket bound to `plan_id` + plan hash, single-use | AC8, AC10 |
| P0-5 | `root backup` / `restore` / `uninstall` missing in CLI and UI | `operon/root_cli.py:570-591`; `operon/authorization.py:60-61` (G-05, UI-13) | C9, C8 | Implement the three commands with capability checks and audit records; UI screens with tickets; exercise the AC20 backup/restore/uninstall round trip | AC20 |
| P0-6 | `run` lacks `--target local\|remote:<name>` and `cancel`; `run remote` residue | `operon/root_modules.py:493-520`; `operon/module_manifests/run/1/module.json:9-43`; `frontend/src/studio/CapsulesPage.tsx:81`, `frontend/src/ExecutionSettings.tsx:19-21` (G-06, UI-07) | C7, C8 | One executor with target dimension; manifest declares `target`; delete `run remote` and per-node 6.0.0 target UI | AC11 |
| P0-7 | 6.0.0 / 2.5 / 5.0.0 / 4.0 literals survive in code and docs | `operon/version.py:12,16`; `operon/root_remote.py:17`; `operon/tree_registry.py:417`; `operon/cli.py:613`; etc. (G-07) | C2 | All product versions `0.0.0`; protocol numbers from the D18 registry; literals replaced by constants | AC1, AC13 |
| P0-8 | `slot` / `library` nouns absent from CLI; bare `library` is the legacy 5.0.0 branch manager; no slot UI at all | `operon/module_manifests/`; `operon/cli.py:613`; `frontend/src/studio/shared.tsx:4-8`; `src/web/studio_api.py:305-911` (G-08, UI-03) | C5, C8, C9 | `slot build/install/uninstall/list`, `library build/install/uninstall/list`; delete legacy parser; slot pages reading `<data>/slots/<name>/<version>/slot-manifest.json` | AC5, AC21 |
| P0-9 | No `ui/1` renderer or panel vocabulary; pages are a hardcoded switch; no manifest carries `ui` | `frontend/src/StudioConsole.tsx:41-65`, `frontend/src/studio/shared.tsx:12-38`, `operon/module_manifests/*/1/module.json` (UI-01) | C8 | Manifest-driven page renderer with the D12 vocabulary; invalid `ui.json` degrades to a generic form + warning | AC9 |
| P0-10 | One process-wide actor `"user"`; identity endpoint hardcodes `owner`; manifest permission model unimplemented | `operon/bridge.py:80-81`; `src/web/api.py:44,268`; `src/web/ui_auth.py:114-116`; `src/web/studio_api.py:773` (UI-04) | C4, C8 | Actor comes from the session/account; identity reads the account store; `owner/admin/agent/anonymous` enforced on every route | AC3, AC10 |
| P0-11 | No human-signed ticket gate for dangerous actions; only `window.confirm` | `frontend/src/studio/PlansPage.tsx:120,154`; `grep ticket` = 0 (UI-05) | C4, C8, C9 | Ticket flow for account create/reset/delete, root update/uninstall, slot/library install, mode change; CLI parity | AC10, AC19 |
| P0-12 | UI writes files and bytes directly, bypassing the command channel | `src/web/studio_api.py:488-511`, `:574-608`, `:701-721`; `src/web/plugin_api.py:133`; `src/web/control_api.py:916` (UI-06) | C8 (after C3 commands exist) | Every write becomes a module command; byte-upload and direct-write routes removed from the UI surface | AC9 |
| P0-13 | Asset local references: no allowed/forbidden path UI, no resolve/preflight surface; `asset resolve` absent | `frontend/src/studio/MorePages.tsx:18`; `operon/root_modules.py:428,894` (UI-08, G-22) | C6, C8 | Entry form with `path/realpath/snapshot`; allowed roots + blocked-root errors; local references never copied | AC6 |
| P0-14 | Remote channels and credential entry missing in UI (connect sends `{}`); `__remote-exec` is an unauthenticated generic dispatcher | `frontend/src/studio/MorePages.tsx:199`; `frontend/src/api.ts:275`; `operon/root_cli.py:604-606`, `:1814-1873` (UI-09, G-15) | C10, C8 | Transport selector (`loopback/https/vpn/ssh`), `/root-id` display, account-password entry, signed handshake, no `--exec` | AC7 |

## Merge notes

- P0-3 and the UI "grant" row: the UI has no grant surface to delete
  (`access.tsx:34` is a comment); the CLI/root side owns the deletion.
- P0-4 absorbs UI-02 (`mcp-token` screen) and the G-04 sub-items (scope/root
  binding, ticket binding) into one register row owned by C4 with the UI part
  in C8.
- P0-2 absorbs UI-12 (recovery/lockout rendering) — the UI work follows the
  D11 digest-based recovery, so the fix must land after C4.
- P0-8 absorbs G-08 and UI-03; legacy `operon library` deletion is part of the
  same row.
- Divergence to watch: `UI-ACTION-MANIFEST.json` names backend modules
  (`plan_api.py`, `tree_api.py`, `library_api.py`) that do not exist; the live
  owner is `src/web/studio_api.py`. C8 regenerates the manifest
  (UI-25, P2) — do not port the stale mapping.
- Audits may add P0 rows when `mcp.md` and `journeys.md` land; numbering is
  append-only (`P0-15`, `P0-16`, …) so phase ownership stays traceable.

## Not in the P0 register (P1/P2 pools)

P1 and P2 items stay in the per-audit files and are scheduled inside the phase
that owns their theme; they are not repeated here. Current pools: CLI P1 10 /
P2 12, UI P1 15 / P2 6.

## Rules

- Release (Phase E) is blocked while any P0 row is open.
- Each fix lands with a test that fails before the fix; delete-only fixes cite
  the deletion test or the `grep` assertion.
- Phase A closes when `mcp.md` and `journeys.md` are merged into this file and
  the goals-doc contract (AC1–AC22) has no uncovered row.

## P0 register — added at v1 (MCP + journeys audits)

| # | theme | sources | owning phase | fix (summary) | acceptance |
| --- | --- | --- | --- | --- | --- |
| P0-15 | The MCP server performs no capability check at all: no `require_admin`, `plan_capability` or admin/agent distinction on any of the 152 static tools | mcp.md M-02; `operon/mcp_server.py` (no hits for `require_admin\|plan_capability\|is_admin`) | C4 | Route every tool through the D27 catalog plus authorization; agent role is read-only; tests assert denial for each mutating tool | AC8 |
| P0-16 | MCP authorization comes from launch argv (`--allow-run`, `--read-only`, `--allow-plugins`), not from a signed credential; shipped configs carry those flags | M-03; `operon/mcp_server.py:1480-1489`; `operon/bridge.py:84`; `frontend/src/AgentPanel.tsx:9-13`; `src/web/api.py:254` | C4 | Token-only authority (D10); argv flags removed; config carries only the token path | AC8 |
| P0-17 | 13 mutating MCP tools edit files or services outside the plan/receipt path, including one hidden tool that can reach account create, root update and grant add | M-05; `operon/mcp_server.py:601,609,619,675,711,924,1040,1060,1068,1083,1189,1355,1447` | C3, C4 | Every mutation becomes plan → inbox → executor → receipt; direct tools deleted or demoted to read-only | AC4, AC9 |
| P0-18 | Three mutually exclusive first-admin origins; `bootstrap` hard-fails once an account exists and nothing says which path a clean install takes | J-01, C01; `journeys.md:1723,1843` | C4 | Implement D19 end to end (token file, CLI consume, UI paste form, silent/headless parity) | AC16 |
| P0-19 | After `remote add` there is no exchangeable credential: D9 forbids storing B's password, D8 signs with A's root key only, and `remote add` has no password input | J-02, C06; `journeys.md:1844` | C10 | Implement D20 (session token, `remote login`, revocation on password change/disable, audit fields) | AC17 |
| P0-20 | Local asset references have contradictory allowed roots (outside data vs inside `$DATA/workspaces/<account>/`) and no creation surface | J-04, C08; `journeys.md:1730,1846` | C6 | Implement D22 (`asset add/remove/list/resolve`, canonical-path checks, `asset_unavailable_on_target`) | AC6 |
| P0-21 | Recovery is forbidden to document yet required for novice recovery; it also silently bypasses the only brute-force control | J-05, C02, C03; `journeys.md:1724-1725,1847`; `operon/accounts.py:937-940` | C4 | Implement D11/D23 (per-account recovery secret, lockout-counted, audited, guide-documented, zero plaintext constants) | AC2, AC18 |
| P0-22 | “Two slot versions with different protocol majors” is impossible while all slot packages are 0.0.0, `(name, version)` is unique and 0.x pins protocol 1 | J-06, C09; `journeys.md:1731,1848` | C5 | Implement D24 (independent slot semver, `protocol == major(version)`, side-by-side 1.x/2.x) | AC5 |

P0-4 is expanded by D21 to cover root built-ins; P0-18…P0-22 were previously
hidden inside P0-2/P0-4/P0-13/P0-14 and are now separate rows.

## Contradiction resolution (audit C01–C23)

| Contradiction | Resolution |
| --- | --- |
| C01 first-admin origins | D19 |
| C02 recovery hidden vs required; C03 recovery bypasses lockout | D11 + D23 |
| C04 no ticket surface; C05 ticket has no binding for root built-ins | D21 |
| C06 remote authority has no credential | D20 |
| C07 grant removed but still in model/flow | D9 (already) — model rewritten in Phase B |
| C08 local asset reference roots | D22 + D5 |
| C09 two slot versions impossible | D24 |
| C11 capsule header fields ambiguous | D26 |
| C15 `ui/1` validated at install time | D12 sub-amendment |
| C16 built-ins outside module manifests | D27 |
| C17 `--json` vs interactive prompts | D14 sub-amendment |
| C19 https/vpn promised without trust flow | D25 |
| C20 UI “never holds passwords” vs signing | D12 sub-amendment |
| C10, C12, C13, C14, C18, C21, C22, J-07…J-26 (P1/P2) | Kept in per-audit files; scheduled as C-phase work, not design changes |
| C23 D14 command table | **CLOSED.** D14 lists `account.unlock` and `mailbox.put/ls`, §13.1:1442 and §13.8:1543-1544 carry both rows, and the catalog drift test (Phase C) asserts them plus `mcp.serve` as a local entry. |

## Next (Phase B gate)

1. ~~Rewrite `docs/design/OPERON-MODEL-0.0.0.md`~~ — done; the 19-section model is
   the Phase B freeze candidate.
2. Freeze the generated D27 catalog as `docs/design/ACTION-CATALOG-0.0.0.md` and
   regenerate the UI action manifest from `builtin.json` + module manifests.
3. Re-run the four audit prompts against the rewritten model; zero P0 open.
4. Enter C1: version/protocol reset, 6.0.0 code removal, new skeleton.
