# Phase C — implementation plan for Operon 0.0.0

Status: **Phase C build 36 delivered** 2026-12-13 (focused gate green + E2E 55 checks; the Studio shell has Plans/Slots/Accounts/Tokens/Root/Operators/Graphs/Capsules/Modules pages and a step-up password dialog for dangerous commands). C1.1–C1.5, C1.7, C1.9–C1.11 (library side), C1.13–C1.15 are done; `install_server.py --studio` closes the installable part of C1.12. C1.6 (legacy studio rewrite), C1.8 (live UI beyond the v0 shell) and the C# desktop setup under `installer/` remain open. Build 35 added `asset resolve` (AC6 DEFERRED→PARTIAL); build 36 adds `POST /api/elevated` plus the Studio step-up ticket flow (AC9 evidence). Release artifacts: `.release/operon-0.0.0-36.zip` (457 files, sha256 `2e1683a1…a022c`), `studio-0.0.0-36.zip` (`d0e2b731…5f6a`), seed library wheel (`e4511a1e…3738`).
Post-build-8 corrections (see `docs/audit/0.0.0/PROGRESS.md`, builds 24–30): slot/library/module roots moved under `<data>` per model §4.1; capsule default operator resolver now reads the installed library; `mailbox put` module/version optional; installed-build walkthrough is 29 steps and all green.
Authoritative semantics: `docs/design/OPERON-MODEL-0.0.0.md`. Scope: `docs/design/OPERON-0.0.0-GOALS.md` (D1–D27, AC1–AC22).

## Ground rules

- One command catalog drives CLI grammar, MCP tools, HTTP routes and the UI action manifest. No surface invents a verb or writes state directly.
- Module and built-in commands share one envelope; both go through `mailbox.submit` with `actor`/`origin` and produce a receipt.
- No plaintext credential anywhere; dangerous operations need a human-signed one-shot ticket.
- Protocols are the 18 namespaced ids in `operon/protocols.py`; no global protocol number.
- Tests: focused suite first, then E2E. Every step below lands with tests.

## Steps

| # | Work | Primary files | Done when |
| --- | --- | --- | --- |
| C1.1 ✅ | Protocol/version foundation: `0.0.0` + build integer, protocol registry, error-code registry, `operon version --json` (model §1.1.4, AC1) | `operon/protocols.py`, `operon/version.py`, `operon/error_codes.py`, `operon/data_schema.py`, `operon/root_cli.py` | done 2026-12-12: 18 namespaced protocol ids, `version` command emits `{product,build,protocols,data_schema}`; `operon data/1` marker created/validated at root open (`data_schema_unsupported` on mismatch); `tests/test_protocols.py` 7 green |
| C1.2 ✅ | Command catalog: single registry, built-in + module commands, envelope validation, deterministic serialization | `operon/builtin.json`, `operon/command_catalog.py`, `scripts/gen_command_catalog.py`, `docs/design/COMMAND-CATALOG.md`, `tests/test_catalog_drift.py` | `gen_command_catalog.py --check` clean; drift test asserts MODEL §13/§14 ids, `account.unlock`, `mailbox.put/ls`, `mcp.serve` local entry, no `slot-pack` command; catalog loads from `builtin.json` + manifests — done 2026-12-12: 74 commands, 9 manifests swept, `` --check`` clean, 32 module/catalog tests green |
| C1.3 ✅ | Kill grant: delete `operon/root_grants.py`, remove `grant_required`/grant checks from root CLI, loop, remote dispatch, MCP | `root_cli.py`, `root_loop.py`, `remote/*` | done 2026-12-12: `root_grants.py` deleted; 6 grant tests removed; `grep -r grant` only prose in `operon/` |
| C1.4 ✅ | Credentials: no plaintext fallback password anywhere (legacy docs redacted), sha256-only recovery digest, one-shot bootstrap token, no seeded account | `operon/accounts.py`, `src/web/ui_auth.py`, `operon/mailbox.py`, docs/tests | done 2026-12-12: token mint + consumption, recovery digest, fallback removed; focused fixtures green; installer wiring = C1.10 (AC16) |
| C1.5 ✅ | CLI conformance: model verbs only, every mutating verb `mailbox.submit` + receipt, scoped permissions, no direct state writes | `operon/root_cli.py` (rewrite dispatch) | done 2026-12-12: 48/48 catalog commands reachable; remote login/session token; roles owner/admin/agent; catalog-driven capability + anonymous gate + one-shot tickets; denial receipts; slot/library families wired to new products; `root status` redacts anonymous; 26 CLI/authorization/receipt tests green. P2 arg-level drift stays in `CLI-RECHECK.md`; end-to-end journey `scripts/e2e_0_0_0.py` passes 55 checks (bootstrap, accounts, slots, libraries, mailbox, receipts, audit, backup/restore, remote loopback two-root, MCP tokens, host, uninstall) |
| C1.6 ◐ | HTTP/API: routes generated from catalog; remove legacy aliases and old schemas | `src/web/*` | v0 bridge delivered (`src/web/v0/`, 11 catalog-driven routes, tickets pass-through, `host_http.py`; 15 tests). Legacy live-studio rewrite + `/api/bootstrap` removal still deferred to C1.8 |
| C1.7 ✅ | MCP: one tool per catalog command, capability checks, token auth (`mcp-token/1`), tickets for dangerous ops, no argv auth | `operon/mcp_server.py`, `operon/module_mcp.py`, delete `action_mcp.py` dead path | done 2026-12-12: 41 catalog-driven tools, five-step token verify, `scope` per token (`fnmatch`), CLI `--token`/`--ticket` bridge, tickets consumed once by the real gate; dead `action_mcp.py` gone |
| C1.8 | UI: catalog-driven menus/forms, replace `window.confirm` with modal, enqueue-not-execute, no direct writes | `frontend/src/*` | UI audit re-run: P0 closed |
| C1.9 ✅ | Paths/portability: no repo-relative data, no absolute home paths, XDG/`OPERON_DATA` | `operon/paths.py`, callers | done 2026-12-12: `operon/paths.py` (default_root/data_dir/secrets_dir slot/library/module/workspace/mailbox/receipt/journal/graph/capsule/assets/root-meta, `OPERON_DATA`/`OPERON_SECRETS` overrides); wired RootApp/RootLoop/MCP/web v0/ui_auth/host/release_update/entry; `tests/test_paths.py` 5 green; `grep` absolute home/`PROJECT_ROOT` zero in `operon/`, `src/`, `scripts/` (legacy `docs/`/`library/seed/examples` untouched) |
| C1.10 ✅ | Slots: independent `<data>/slots/<name>/<version>`, installer/build/list/remove commands, `stateful`, protocol-major check | `operon/slot_install.py`, `module_manifests/slot-*` | done 2026-12-12: `operon/slots/{manifest,package,installer}.py` + CLI `slot-build`/`slot-installer`; deterministic `.opslot`; protocol-major/version-constraint resolve; `slot_in_use` journal guard |
| C1.11 ◐ | Libraries/assets: product wheel, asset-plan/1, workspaces-only local refs, executor-side assembly | `operon/library_*.py`, `operon/assets/*` | library product done (`operon/libraries/*`, 29 tests, CLI `library-build`/`library-installer`); seed library manifest done 2026-12-12 (`library/seed/library.json`, 1079 operators, sha256 26e78ee1…, `scripts/gen_library_manifest.py`, `tests/test_seed_library.py` 4 green); asset-plan/1 + `operon/assets/requirements.py` exist; executor-side assembly still open (gap L-02) |
| C1.12 ◐ | Docs/user guide: TRIAL-GUIDE with every operation, novice-step format; AGENTS kept in sync | `docs/user/*`, `AGENTS.md` | `docs/user/TRIAL-GUIDE-0.0.0.md` covers every verified CLI flow and was run end to end against an installed build 8 (28 steps: bootstrap, accounts, tickets, slots, graph/capsule, mailbox/receipts/audit, host, backup, mcp-token). Still open: Chinese quickstart and the desktop installer (`install.ps1`) on a clean Windows machine |
| C1.13 ✅ | Graph/capsule v0 (model §6): `graph/1` store, `capsule/1` build/import/export/verify/list, deterministic ids | `operon/graphs/*`, `operon/capsules/*`, `operon/assets/requirements.py` | done 2026-12-12: 8 module commands wired through `root_modules`; `tests/test_graphs_v0.py` + `tests/test_capsules_v0.py` 17 green; params/digest rules per model, see L-04 |
| C1.14 ✅ | Studio packaging: deterministic browser bundle product | `scripts/package_studio.py` | done 2026-12-12: `dist/studio-0.0.0-1.zip` 81,585 B sha256 1ac37a27…, `dist/studio-1.json` (`studio-release/1`); `tests/test_studio_package.py` 16 green; installer wiring still pending |
| C1.15 ✅ | Seed library manifest: reference catalog as a library product | `scripts/gen_library_manifest.py`, `library/seed/library.json` | done 2026-12-12: 1079 operators, byte-stable; `tests/test_seed_library.py` 4 green |

Deferred to C1.8/C1.10: `/api/bootstrap` still returns the legacy studio token (`src/web/api.py:248-278`) and `UiAuth.desktop_session` still mints a local session for the desktop shell; the UI/http rewrite and the installer remove both.

## Known gaps (after C1.5, 2026-12-12)

- L-01 (resolved 2026-12-12): seed library now ships `library/seed/library.json` (`operator-sdk/1`, 1079 operators, byte-stable regeneration); readers stay inside the wheel payload but are not manifest entries (no reader kind in `operator-sdk/1`).
- L-02: executor-side asset assembly is still open; `capsule.build` records `asset-requirements/1` + plan but the run path does not yet resolve them against `<data>/assets` and workspaces.
- L-03: `run` still drives the legacy `operon/capsule/` `CapsuleService`; the new `operon/capsules/` store is wired to `graph`/`capsule` module commands only.
- L-04: capsule/graph parameter-schema validation is a subset (required + declared types); model rule 11 lock comparison is canonical-digest only, rule 12 is recorded as `skipped` at verify time.
- L-05: `capsule.build` takes `--lock` as a plain string (single plan-file channel per command), documented in its help text.
- CLI P2 drift: parameter names/flags documented in `CLI-RECHECK.md` remain cosmetic mismatches.
- C1.9 paths: done 2026-12-12. Release candidate built: `.release/operon-0.0.0-1.zip` (441 files, sha256 c7239bb6…, build 1), `--check` clean, installed into `/tmp/op-install` and verified (`build=1`, 10 modules, `root status` redacted). Remaining C1.6/C1.8/C1.11/C1.12 items are tracked below as deferred.

## Verification

- `pytest -q tests/` focused groups per step; full suite at phase end.
- Re-run `cli` / `ui` / `mcp` / `journeys` audit agents against code and record deltas in `CLOSURE.md`.
- E2E scenarios E1–E7 from GOALS §E2E on Linux and Windows.
- Release artifacts: root, library wheel, assets, desktop installer with build integer.

## Notes

- Phase B gate reached (FROZEN 2026-12-12); all C1 steps may proceed, each behind its own tests.
- C23 closes when the catalog drift test lands (asserts `account.unlock`, `mailbox.put`, `mailbox.ls`, `mcp.serve` as a local entry and the absence of a `slot-pack` command).

Build-8 evidence: `.release/operon-0.0.0-8.zip` (447 files, `caabb5cc…1452`) installed into `/tmp/op-i8`; `bin/operon.cmd version --json` reports `build 8`, `data/1`, 18 protocols; `scripts/e2e_0_0_0.py` 55 checks green; the installed-build walkthrough (28 steps, `docs/user/TRIAL-GUIDE-0.0.0.md`) passes; `studio-0.0.0-8.zip` (`1ac37a27…ac7a`) and the seed library wheel `operon_library-operon-seed-0.0.0-py3-none-any.whl` (`e4511a1e…3738`, 1079 operators, install/list/uninstall verified) are in `.release/`.

Phase D gap report: [PHASE-D-GAPS.md](PHASE-D-GAPS.md).

## Phase E — 用户追加的试用验收门（2026-12-13 用户要求）

E2E 交付按三个接口分开执行、分开留证，且客户端根与服务器根都必须从零干净部署：

1. **UI E2E（必须全程录屏）**：浏览器从发行页下载 Windows 安装包与 Linux 安装包 → Windows 侧干净安装 → SSH 到 Linux 服务器执行干净根安装 → 两侧 UI 完成登录/账号/槽/图/胶囊/资产/运行/回执/审计。录屏文件与 sha256 写入 `docs/audit/0.0.0/E2E-TRIALS.md` 并随发行物列出；Windows 主机无 ffmpeg 时用 PowerShell + .NET 帧捕获（2 fps PNG 序列）回退，必要时再装 ffmpeg 编码。
2. **CLI E2E**：干净根上用 `operon`（Windows `bin\operon.cmd`、Linux `bin/operon`）逐条执行 `docs/user/TRIAL-GUIDE-0.0.0.md`，日志与退出码留证。
3. **MCP E2E**：干净根上 `operon mcp serve` + 人工签发 token，按工具表顺序调用（query/invoke/危险命令票据），JSON-RPC 记录留证。
4. **干净部署判定**：安装目标目录必须不存在（`install_server.py install` 只在空/新目录工作），data/secrets 由安装器新建；验收前记录 `root_id` 与 `data/1` 标记，运行结束再核对未混入旧根；Linux 侧 `rm -rf /opt/operon` 后重装。
5. 录制与日志产物目录：`docs/audit/0.0.0/e2e-evidence/<run-id>/`（大文件不入库，入库索引 + sha256 + 关键帧截图）。

Round 1 (UI, 2026-12-13): recorded run `ui-round1` in
[`e2e-evidence/ui-round1/`](e2e-evidence/ui-round1/README.md) — trial page served by Studio, Windows package downloaded and verified, clean Windows root `C:\OperonTrial\root-40`, clean Linux root `~/operon-40` installed over `ssh -p 2222 gavin@localhost` from the Linux tarball, recorded bootstrap, Studio UI bootstrap sign-in and all pages, a Commands-page `version.version` execute with an `execute/1` result, receipts page. Recording: 87 frames, 92 s, GIF sha256 `84236cf1438e50ad6fe79fb17afdd8d77cb8bf92824d7655a059ce368b14c7b9`. Evidence index: [E2E-TRIALS.md](../E2E-TRIALS.md).

Pending: `cli-round1` and `mcp-round1` recorded rounds with the same clean-deployment rules.
