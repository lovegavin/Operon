# Desktop, Installation and Platform-Surface Test Specification — Operon 6.0.0

> 派生来源：docs/OPERON_TECH_REPORT.md §2（可执行面）、§3（安装）、§10（远端）、§11（权限矩阵）。
> 规范优先级：协议 > 设计主体 > 本测试规范 > 技术报告。

Status: **specification only**; case status is exactly `passed | failed | blocked | not_run`. No case in this document has been executed; nothing here is
evidence of a passing build. Results, once produced, belong in a separate run report.

Baseline under specification: `fe33914b2` (doc/test r8 audits); M1/M2 code landed in `b46012301`; the working tree is the run target once committed.
`main` was 123 commits behind at that time
(`7ed990b6e266cffdeda7904da394fc7de1e8c2dc`); the delivery branch is what this spec pins.

Every case below derives from code or documentation that was actually read. Where the current
tree cannot satisfy a case, the case is written against the *required* behaviour and carries the
guard finding or handover clause that demands it — the case then fails, and that failure is the
finding, not a defect in the specification.

**Testing rule: platform interfaces only.** Cases create, run and read state through the desktop platform API/MCP; hand-editing production state is a fault-injection only.

This specification defines **126** cases: **117** functional and contract cases plus the **9** end-to-end cases TC-DSK-330–338. Any earlier text that quotes 114 describes the pre-E2E subset; 126 is the committed row count.

## 0. Reading conventions and unresolved conflicts

| Token | Meaning |
|---|---|
| `C-DSK-nn` | Capability ID (§2). Stable; do not renumber across releases. |
| `TC-DSK-nnn` | Test case ID (§3). One row per case; never reuse a retired number. |
| `H§n.m` | `docs/coverage/HANDOVER-2026-12-09.md` section. |
| `F1…F6` | Failure-path table of `HANDOVER-2026-12-09.md` §7.5, reproduced verbatim in §3.3. |
| `API-Pn-m`, `REL-Pn-m` | Finding IDs of `docs/coverage/guard-api-2026-12-10.md` and `-release-2026-12-10.md`. |
| `CF-n` | Capsule acceptance criterion `CF-n`, `docs/design/sandbox-capsule.md` §17. |
| `D-n` | Unresolved document conflict, listed below. |

**D-1 workspace location (owner decided 2026-12-10).** The workspace is a sibling of APP_ROOT
(`<install-parent>/workspace`), survives uninstall, and is shared with the asset-store root. The
installer now records the sibling workspace in the receipt (`installer/InstallEngine.cs:476`,
`WorkspaceRoot` at `:99-100`) and migrates `data/workspace` with rollback (`:512`);
`operon/installation.py:321-324` accepts the sibling (or a path inside the application root) and
rejects anything else. TC-072 asserts the decided contract; the migration is covered by TC-073.

**D-2 receipt location and name.** `H§5.1` names the locator `operon-install.json` in APP_ROOT
and a stable-root receipt `installation.json`; `installer/InstallEngine.cs:97-98` implements
`<data>/installation.json` (`ReceiptPath`) plus the legacy `<root>/installation.json`
(`LegacyReceiptPath`); `sandbox-capsule.md` §4 shows `data/installation.json` inside APP_ROOT.
`operon/installation.py:213-239` reads a four-entry ordered chain to bridge this. Cases test the
chain, not one filename.

**D-3 environment check route.** `H§7.4.2` specifies `POST /api/environments/{name}/check`.
`src/web/environment_api.py` has no such route: the check surface is `POST /api/check-environment`
(`src/web/api.py:360`). Cases call the implemented route and record the divergence.

**D-4 F4 wording.** The `H§7.5` F4 assertion is written in remote vocabulary (`code-<id>`,
`managed-v1/data`) although its trigger is a desktop `--force` reinstall. The case keeps both
halves and asserts the desktop equivalent under 2.5 (D19): a forced reinstall **adds**
`versions/<APP_VERSION>-<tree_fp>` and marks the previous tree `retired` in `trees.json` — the old
tree and its files stay on disk and remain runnable — while `<STABLE_ROOT>` stays byte-identical.
No tree is deleted except by `tree forget --delete <tree_fp>`.

**D-5 paths named by the brief that do not exist.** `installer/CLI.cs` (the installer CLI is
`installer/Program.cs`) and `scripts/verify_remote_release.py` (nearest real scripts:
`scripts/verify_published_assets.py`, `scripts/release_gate.py`,
`scripts/verify_release_agent.py`). Cases reference the files that exist.

### 0.3 单一运行状态与能力

所有树运行同一个应用、同一个状态机；安装路径、机器、桌面/服务器身份都不改变产品形态。能力（ui、own、execute、serve-pool）由宿主事实决定并在心跳中发布：headless Linux 发布 ui=false，Windows 桌面发布 ui=true。用例只断言能力值与端点可用性，不引入 owner/executor 角色开关；单次执行的提交方/执行方由请求参数指定。

信道边界按动词：owner→executor `GET` 查询 + `POST` pool 动作/运行控制；executor→owner 只允许 `POST` 回调（回执、运行事件、产物、错误、心跳），`GET` 返回 405；传输双向、权限单向，关闭会话即撤销（未实现前相关断言标 not_run）。

## 1. Scope, layers, and where each layer runs

### 1.1 In scope

The Windows product EXE and its installer (`installer/`), the locator/receipt/stable-root layout
(`operon/installation.py`, `operon/environments.py`), library seeding and import (`library/base`,
`src/web/library_api.py`), environment lifecycle (`operon/environment_install.py`,
`src/web/environment_api.py`), resource manifest and mirrors (`src/web/resource_api.py`), the
desktop UI (`frontend/src/`), the adapter surfaces (HTTP `/api`, HTTP `/api/v1`, MCP `operon mcp`,
CLI `operon`), version/build identity, and the release artifacts (`scripts/build_setup.py`,
`scripts/package_release.py`, `scripts/verify_published_assets.py`).

### 1.2 Out of scope (and where it is covered instead)

Sandbox capsule runtime, slot ABI and asset store (`operon/assets/` exists as M1;
`sandbox-capsule.md` §19 milestone M1), remote-cluster fleet behaviour beyond one remote
(`H§7.3`), macOS, scientific correctness of operator results (`H§7.2` covers T118), Windows
Authenticode signing (no signing step exists in `installer/` or `scripts/build_setup.py`).

### 1.3 Layers

| Layer | Proves | Primary runner | Wall time |
|---|---|---|---|
| L0 unit | Pure functions and invariants: path resolution, receipt parsing, version comparison, marker schema, manifest discovery, exit-code mapping. No process, no network, no registry. | WSL Ubuntu-24.04 `pytest`, Windows `pytest` | < 2 min |
| L1 component | One component against a temporary filesystem: installer stage/promote/rollback, library importer, environment marker writer, resource manifest parser, static-page serving, CLI subcommand handlers. | WSL Linux and Windows host | < 10 min |
| L2 integration | Two real components: installed tree + HTTP API; installer + on-disk tree; CLI + bridge; MCP server + tool registry. One machine, temporary `OPERON_STABLE_ROOT`. | Windows host (`ci.yml` `check`), WSL | 10–30 min |
| L3 system/E2E | The product as a user meets it: download the published Setup exe, install over an existing version, drive only platform HTTP/MCP (`H§7`), uninstall. | Windows 11 VM (clean snapshot); remote `licai-srv` for `H§7.3` | 30–90 min |
| L4 fault injection | Behaviour when a step dies or the medium lies: kill at each installer stage, full disk, truncated payload, wrong hash, locked file, corrupt registry, renamed profile. | Windows 11 VM with snapshot/restore; `FaultInject` shim (new) | 20–60 min |
| L5 platform matrix | The same capability on each supported OS family, and the same bytes under a different shell/path flavour. | GitHub `windows-latest`, `ubuntu-latest`; WSL; `licai-srv` | nightly |

### 1.4 Execution environments

| ID | Host | Role |
|---|---|---|
| E-WIN11 | Windows 11 24H2 x64 VM, clean snapshot, non-admin user `operon-test` | L2–L4 default; L5 Windows |
| E-WIN10 | Windows 10 22H2 x64 VM | L5 only (installer/ARP/shortcut quirks) |
| E-WSL | WSL Ubuntu-24.04 under the Windows host | L0/L1 majority, remote-provision logic, CLI/MCP stdio |
| E-GHA-WIN | GitHub `windows-latest` | PR-tier `ci.yml` `check` job |
| E-GHA-LINUX | GitHub `ubuntu-latest` | PR-tier `installer-processes-linux`, `remote-idle-linux` |
| E-REMOTE | `licai-srv` (Linux, SSH) | `H§7.3`, F4 remote half, L5 remote |

Path notation: `%LOCALAPPDATA%` is `C:\Users\<user>\AppData\Local`; `<APP_ROOT>` defaults to
`%LOCALAPPDATA%\Programs\Operon Studio`; `<STABLE_ROOT>` is `<APP_ROOT>\data`; `<PROFILE>` is
`%USERPROFILE%\.operon\profiles\<profile_id>`. Linux remote: `~/.local/share/Operon/managed-v1/`
with `code-<digest>/`, `current`, `data/`.

### 1.5 Evidence discipline

Every L2+ case produces `artifacts/<run-id>/<TC-ID>/` plus `case.json` with `{id, started_at,
host, commit, status, command, expected, assertions, exit_code, artifacts[]}`; `status` uses the
same enum as this document. A case without its artifacts is `not_run`, never
`pass`. Guard runs additionally record `git rev-parse HEAD`, `git status --porcelain`, and per-file
diff sha256 (`H§6.3`).

## 2. Capability inventory

Verified against the tree at the baseline commit. "Surfaces" names the adapters that expose the
capability today; a surface absent from the code is marked `—`.

| ID | Capability | Code anchors | Surfaces | Cases |
|---|---|---|---|---|
| C-DSK-01 | Fresh install | `installer/Program.cs`, `installer/InstallEngine.cs` `Install`, `installer/InstallFiles.cs:85-158` | exe | 010–014 |
| C-DSK-02 | In-place upgrade (5.x→6.0, 6.0→6.0) | `installer/InstallEngine.cs` promote path, `installer/InstallUpgrade.cs:16-69` | exe | 020–024 |
| C-DSK-03 | Install failure containment and rollback | `installer/InstallEngine.cs:1035-1039`, `installer/InstallFiles.cs:160-215` | exe | 030–036 |
| C-DSK-04 | Repair and force reinstall | `installer/InstallEngine.cs:1058-1097` (`RepairLibraryLayout`), `Program.cs` `--force` | exe | 040–043 |
| C-DSK-05 | Uninstall, keep-data and purge-data | `installer/InstallEngine.cs` `Uninstall` :767-836, `UninstallManagedOnly` :838-862 | exe, ARP | 050–054 |
| C-DSK-06 | Locator, receipt, install identity | `installer/InstallEngine.cs:12-14,97-98,195-260`, `operon/installation.py:213-239` | file only | 060–063 |
| C-DSK-07 | Stable-root layout, `OPERON_STABLE_ROOT` | `operon/installation.py:71-96,146-178`, `installer/InstallEngine.cs:441-497` | file only | 070–073 |
| C-DSK-08 | Bundled base library seed and base zip | `installer/InstallEngine.cs:1007-1055`, `src/web/service.py` `_bootstrap_base_library` | file, bootstrap | 080–084 |
| C-DSK-09 | Library import / switch / update / remove | `src/web/library_api.py:79-127`, `operon/control_api.py:265-282` | UI, `/api`, `/api/v1`, CLI | 090–094 |
| C-DSK-10 | Environment install / check / remove / lock | `operon/environments.py:127-367`, `operon/environment_install.py:1176-1192` | UI, `/api`, CLI | 100–105 |
| C-DSK-11 | Resource manifest, download, link | `src/web/resource_api.py:62-65,2168-2193` | UI, `/api` | 110–114 |
| C-DSK-12 | Desktop UI pages and actions | `frontend/src/App.tsx`, `LibrarySection*`, `LibraryCatalog*`, `RemotePanel*`, `ExecutionSettings*` | UI | 120–124 |
| C-DSK-13 | Desktop HTTP `/api` with studio token | `src/web/api.py:53,90-100,142-187`, `src/web/update_api.py:40-75` | HTTP | 130–133 |
| C-DSK-14 | Platform `/api/v1` with bridge scopes | `operon/control_api.py:116-282,530,1096-1120`, `operon/bridge.py:51-70` | HTTP | 140–144 |
| C-DSK-15 | MCP tool surface | `operon/mcp_server.py` `create_server`, `scripts/mcp_e2e.py` | MCP stdio | 150–153 |
| C-DSK-16 | CLI | `operon/cli.py:179-383,628-642` | CLI | 160–163 |
| C-DSK-17 | Launcher, runtime isolation, build identity | `installer/InstallFiles.cs:130-158`, `operon/installation.py:326-347` | exe, file | 170–173 |
| C-DSK-18 | Five-file version consistency | `scripts/check_version_consistency.py:111-123` | script | 180–182 |
| C-DSK-19 | Release artifacts (trailer, payload, sums) | `scripts/build_setup.py:16-86`, `scripts/package_release.py:280-286`, `scripts/verify_published_assets.py` | script, GitHub | 190–194 |
| C-DSK-20 | Profile, port, tree lifecycle | `src/web/profile.py:12-16`, `installer/InstallUpgrade.cs:16-42` | file, HTTP | 200–202 |
| C-DSK-21 | Network proxy settings and effective config | `operon/control_api.py` `settings/network`, `src/web/update_api.py` | HTTP | 210–213 |
| C-DSK-22 | Same-version update 6.0.0 → 6.0.0 from the GitHub release, through the proxy | `operon/control_api.py` `updates/check`, `updates/apply`; `scripts/package_release.py` | HTTP, GitHub | 220–225 |
| C-DSK-24 | End-to-end 6.0.0 through platform interfaces only | §3.24 | platform interfaces | 330–338 |
| C-DSK-25 | Pool broker (D21) | §3.25 | `/api/v1/pool/*` | 339–341 |

## 3. Test cases

Column meanings: **layer** per §1.3; **automation** is `path` when the test exists, `new` plus a
path when it must be written. Steps are numbered inside the cell and each names its observable.
Case status is one of `passed`, `failed`, `blocked`, `not_run` (`skipped` is not used; use `not_run`); `blocked` is never green and
`expected fail` must be recorded as `failed` (audit-test 2026-12-10).

### 3.1 C-DSK-01 fresh install

| ID | capability | layer | preconditions | steps | expected result | evidence to capture | traceability | automation target |
|---|---|---|---|---|---|---|---|---|
| TC-DSK-010 | C-DSK-01 | L3 | E-WIN11 clean snapshot; Setup exe downloaded from the release page | 1) record URL/time/sha256; 2) `Operon_Setup-6.0.0.exe --quiet`; 3) wait for exit; 4) read receipt and locator | exit 0; `<APP_ROOT>/versions/6.0.0-<tree_fp>` exists; `current` resolves to it; receipt written; launcher starts | exe sha256, setup log, `current` target, receipt JSON, exit code | H§7.1.1–7.1.3 | new `tests/native_setup` case + HANDOVER §4.5 record (E2E driver not yet implemented) |
| TC-DSK-011 | C-DSK-01 | L3 | as 010 | 1) run Setup interactively with defaults; 2) accept; 3) inspect the destination field first | default destination is `%LOCALAPPDATA%\Programs\Operon Studio`; tree lands there; shortcuts created | screenshot of destination page and of installed tree | H§5.1 | new (FlaUI); manual fallback |
| TC-DSK-012 | C-DSK-01 | L2 | clean VM | 1) `--install-dir D:\OperonTest --quiet`; 2) inspect tree and receipt | install root is `D:\OperonTest`; nothing written under `%LOCALAPPDATA%\Programs`; receipt `InstallRoot` matches | receipt, listing of both roots | H§5.1, capsule §4 (`--install-dir` moves APP_ROOT) | new |
| TC-DSK-013 | C-DSK-01 | L4 | target dir pre-populated with foreign files | 1) run Setup against it; 2) observe conflict handling; 3) confirm | installer refuses or requires explicit consent; foreign files untouched; non-zero exit on refusal | dialog text or `--result` JSON, hashes before/after | `installer/InstallEngine.cs:153-165` (`ValidateConflict`) | new |
| TC-DSK-014 | C-DSK-01 | L2 | install from 010 | 1) check shortcuts; 2) check ARP entry; 3) check `.operon-setup.json`; 4) launch via shortcut | shortcut targets the launcher of the current version; ARP name/version 6.0.0; setup marker present; app boots | shortcut properties, ARP export, marker file | `installer/InstallEngine.cs:160,380-655` | new |

### 3.2 C-DSK-02 upgrade in place

| ID | capability | layer | preconditions | steps | expected result | evidence to capture | traceability | automation target |
|---|---|---|---|---|---|---|---|---|
| TC-DSK-020 | C-DSK-02 | L3 | E-WIN11 with 5.13.5 installed and receipt present | 1) hash `<STABLE_ROOT>/{library,environments,workspace}`; 2) run 6.0.0 Setup `--quiet`; 3) read `current`; 4) `GET /api/bootstrap` | new `versions/6.0.0-<tree_fp>` (resolver reads `data/installation.json`, never the directory name); `current` switched; bootstrap reports 6.0.0 with `current` on the new tree; stable-root hashes unchanged | before/after hash manifests, bootstrap JSON, setup log | H§7.1.2–7.1.4 | new |
| TC-DSK-021 | C-DSK-02 | L3 | 6.0.0 installed | 1) rerun the same Setup; 2) compare `current`, receipt and `trees.json`; 3) list `versions/` | either no-op, or a new tree registered and `current` switched atomically; the previous tree is marked `retired` in `trees.json`, stays on disk and remains runnable (D19: nothing is deleted); receipt rewritten atomically; no duplicate stable data | `trees.json` state per tree, `versions/` listing, receipt, log | `installer/InstallEngine.cs:380-655`, `InstallFiles.PromoteStage :179-215`; design §14 (D19) | new |
| TC-DSK-022 | C-DSK-02 | L3 | stock 5.12.67 install (`library/{seed,release.json}`, no `registry.json`) | 1) run 6.0.0 Setup; 2) read exit code and log | after M2.5: exit 0, new tree installed, the stock 5.12.67 tree and stable data stay intact; before M2.5 the upgrade is destructive/refused — record that exact failed evidence (REL-P0-2, code-audit P1-6) | exit code, log excerpt, tree state | REL-P0-2, `installer/InstallEngine.cs:1035-1039` | new |
| TC-DSK-023 | C-DSK-02 | L3 | after a successful upgrade | 1) list `versions/`; 2) read both trees' `state` in `trees.json`; 3) start the old launcher; 4) compare data roots | two version trees stay on disk: the new one `active`, the previous one `retired` and still runnable (D19); `current` resolves to the new tree; the retired tree's launcher still starts its own tree; stable data untouched; only `tree forget --delete <tree_fp>` removes a tree. A failed upgrade removes only the half-installed tree and leaves both live trees intact (F2/TC-DSK-030-032) | `versions/` listing, `trees.json` states, launcher exit/message, before/after hashes | design §14 (2.5, D19: upgrade marks the previous tree `retired`, never deletes) | new |
| TC-DSK-024 | C-DSK-02 | L2 | stage promoted, `current` about to switch | 1) inspect `current` (junction vs symlink); 2) resolve target mid-switch; 3) sample repeatedly | switch is one rename/repoint; `current` never dangles; readers see old or new, never neither | `fsutil reparsepoint query`, resolution samples | `installer/InstallFiles.cs:179-215` | new |

### 3.3 C-DSK-03 failure containment; F1–F6

Reproduced from `HANDOVER-2026-12-09.md` §7.5 without softening. Chinese source strings are
quoted where the installer emits them.

| # | Trigger (verbatim) | Assertion (verbatim) |
|---|---|---|
| F1 | 升级到一半杀掉安装器进程 | 旧 `current` 仍可启动；稳定根三目录未变；重跑升级幂等成功 |
| F2 | 迁移中写坏 `library/registry.json` 或删源目录 | 安装器回滚 `current`，不删旧版本；日志含原因；重跑可修复 |
| F3 | 升级前把 profile 目录改名 | 新版本启动后重建 profile，workspace/library/environments 不丢 |
| F4 | 远端执行端到端（6.1.0 门） | 经平台接口在 licai-srv 跑到结束并取回结果；本地只记 `blocked` |
| D-4 | `--force` 重装（owner decision；不是 F4） | `code-<id>` 换新，`managed-v1/data` 与稳定根不丢 |
| F5 | 删稳定根 `library/registry.json` | 从 `versions/<ver>/library/base` 的 base zip 恢复成功（平台接口，不手工解压） |
| F6 | 磁盘满/并发 operd | 升级/迁移失败并返回明确错误，稳定根与旧 `current` 不受损 |

| ID | capability | layer | preconditions | steps | expected result | evidence to capture | traceability | automation target |
|---|---|---|---|---|---|---|---|---|
| TC-DSK-030 | C-DSK-03 | L4 | 5.13.5 installed; 6.0.0 payload staged | 1) start upgrade; 2) kill `OperonSetup.exe` at ~50% extract; 3) inspect `current`; 4) start old version; 5) rerun | `current` still on `versions/5.13.5-<id>`; old version starts; no partial tree promoted; rerun exits 0 and installs 6.0.0 once; stable-root hashes (library/environments/workspace) unchanged | tree listing, `--version`, exit codes, log | **F1** | new `tests/native_setup/FaultTests.cs` |
| TC-DSK-031 | C-DSK-03 | L4 | stable root with valid `library/registry.json` | 1) truncate `registry.json` to an invalid fragment; 2) upgrade; 3) read exit/log; 4) inspect `versions/` | upgrade fails explicitly; `current` rolled back; old tree not deleted; log names the parse failure; a rerun after repair completes and keeps the old tree (F2 rerun) | exit code, log excerpt, tree listing | **F2**, REL-F2b (`:1007` only checks existence) | new |
| TC-DSK-032 | C-DSK-03 | L4 | legacy library under `versions/<old>/library` | 1) delete the source dir between scan and migrate; 2) upgrade | migration fails cleanly; `current` unchanged; error names the missing source; no half-copied library | log, `current` target | **F2** | new |
| TC-DSK-033 | C-DSK-03 | L4 | exclusive lock held on `versions/<old>/library` | 1) hold a write lock; 2) upgrade; 3) inspect; 4) release and rerun | exit 1 with `稳定库迁移失败，旧版本保持完整可用。详情见安装日志。`; log lines `Stable migration failed:` and `Stable library migration incomplete`; rerun after unlock succeeds | exit code, log lines, lock handle | REL-F2a, **F2** | new |
| TC-DSK-034 | C-DSK-03 | L4 | disk with less free space than the payload needs | 1) fill disk; 2) upgrade; 3) free space; 4) rerun | abort before promote with a disk-space error; `current` and stable root intact; rerun succeeds | free-space reading, exit code, tree | **F6**, `installer/InstallFiles.cs:33-34` | new |
| TC-DSK-035 | C-DSK-03 | L4 | `operd` running and executing jobs | 1) start a job; 2) upgrade; 3) observe freeze/wait; 4) confirm outcome | the upgrade adds a tree and switches `current` without stopping the running tree; the job continues on its own tree and completes; stable data untouched; no `retired` tree is deleted | process list, lease file, exit code | **F6**, `installer/InstallUpgrade.cs:16-42` | new |
| TC-DSK-036 | C-DSK-03 | L4 | payload copy with one byte flipped | 1) run Setup; 2) read exit code and message | refuses to extract: `安装文件校验失败，请重新下载安装包。`; nothing promoted | exit code, message, tree unchanged | `installer/InstallFiles.cs:85-128` | new |

### 3.4 C-DSK-04 repair and force reinstall

| ID | capability | layer | preconditions | steps | expected result | evidence to capture | traceability | automation target |
|---|---|---|---|---|---|---|---|---|
| TC-DSK-040 | C-DSK-04 | L3 | 5.13.5 installed, 6.0.0 available | 1) run Setup with `--force`; 2) compare tree sets and `trees.json` states; 3) read receipts | a new 6.0.0 tree is added and `current` switches to it; the previous tree is marked `retired`, kept on disk and runnable; `<STABLE_ROOT>` byte-identical; workspace/library/environments survive; the UI states the 2.5 semantics (`强制重装（停止共享池任务并安装新树，旧树标记为 retired，保留工作区）`) — the former `彻底删除旧版本` wording must not reappear | before/after hashes, `trees.json` states, tree listing | D-4（force-reinstall 语义，不是 F4）；design §14（D19） | new |
| TC-DSK-041 | C-DSK-04 | L2 | `current` junction deleted | 1) delete `current`; 2) run repair/uninstaller path; 3) inspect | repair recreates `current` on the surviving version, or reports "no version installed" with non-zero exit | `current` target, exit code | `installer/InstallEngine.cs` `PointCurrent` | new |
| TC-DSK-042 | C-DSK-04 | L2 | launcher missing, versions intact | 1) delete the launcher exe; 2) rerun Setup | launchers rewritten; app starts; stable data untouched | launcher hash, start log | `installer/InstallFiles.cs:130-158` | new |
| TC-DSK-043 | C-DSK-04 | L2 | pre-existing corrupt `registry.json` (25-byte fragment) | 1) upgrade; 2) read exit code; 3) read backend log | must detect and refuse or repair; **today it returns 0 and leaves the tree broken** (REL-F2b) — expected `failed`/`blocked` until fixed, never `pass` (REL-F2b) | exit code, backend log excerpt, file bytes | REL-F2b, API-P0-2 | new `tests/test_stable_roots.py` |

### 3.5 C-DSK-05 uninstall

| ID | capability | layer | preconditions | steps | expected result | evidence to capture | traceability | automation target |
|---|---|---|---|---|---|---|---|---|
| TC-DSK-050 | C-DSK-05 | L2 | 6.0.0 installed with one imported library and one env | 1) `uninstall.exe --keep-data`; 2) list roots; 3) read `trees.json` | launchers, shortcuts and the `current` link are removed and the tree is dropped from `trees.json`; only the invoking tree's `versions/<version>-<tree_fp>` directory is deleted and every other tree stays (D19); `<STABLE_ROOT>/{library,environments,workspace}` and `installation.json` intact | tree listings, `trees.json`, receipt, exit code | H§7.1.8; design §14 (D19) | new |
| TC-DSK-051 | C-DSK-05 | L2 | as 050 | 1) `uninstall.exe --purge-data`; 2) list roots | stable root cleared as documented; unattended path does not hang on a prompt | tree listing, exit code | `installer/InstallEngine.cs:820-830` | new |
| TC-DSK-052 | C-DSK-05 | L2 | as 050 | 1) run the uninstaller with no flag; 2) observe the default; 3) check `versions/`, `data/`, `assets/`, `workspace/` | the default deletes only the invoking tree's own `versions/<version>-<tree_fp>` directory; other trees, `data/`, `assets/` and `workspace/` stay (H§5.4.10 plus D19); deleting another tree requires an explicit `tree forget --delete <tree_fp>`; record the actual behaviour against that contract | tree listing, log | H§5.4.10; design §14 (D19) | new |
| TC-DSK-053 | C-DSK-05 | L4 | a file under `<APP_ROOT>` open in another process | 1) uninstall; 2) read exit code | non-zero with explicit "file in use"; nothing half-deleted outside APP_ROOT | exit code, message, tree | `installer/InstallFiles.cs:217-239` | new |
| TC-DSK-054 | C-DSK-05 | L2 | as 050 | 1) check ARP, shortcuts, Start-menu items; 2) check `%LOCALAPPDATA%\Programs` | all removed; no orphan shortcut points at a missing exe | ARP export, shortcut enumeration | `installer/InstallEngine.cs:767-836` | new |

### 3.6 C-DSK-06 locator and receipt

| ID | capability | layer | preconditions | steps | expected result | evidence to capture | traceability | automation target |
|---|---|---|---|---|---|---|---|---|
| TC-DSK-060 | C-DSK-06 | L1 | installed tree | 1) parse the receipt; 2) assert required keys | `Owner`, `Version`, `Current`, `Profile`, `Versions`, `Shortcuts`, `UninstallKey`, `InstallRoot` present and typed (`installer/InstallEngine.cs:12-14`) | receipt JSON, schema check output | H§5.1 | new `tests/test_installation_receipt.py` |
| TC-DSK-061 | C-DSK-06 | L1 | legacy `installation.json` in APP_ROOT only | 1) resolve `installed_root()`/`stable_root()`; 2) read the `_record_paths` order | legacy file honoured; stable-root file wins when both exist (`operon/installation.py:213-239`) | resolution output | H§5.1, D-2 | new `tests/test_stable_roots.py` |
| TC-DSK-062 | C-DSK-06 | L1 | receipt deleted | 1) resolve layout; 2) launch | layout resolves by probing `versions/<ver>`; app starts and rewrites the receipt or reports an explicit repair requirement | resolution output, log | `operon/installation.py:42-69` | new |
| TC-DSK-063 | C-DSK-06 | L2 | receipt in APP_ROOT differing from stable root | 1) craft divergent records; 2) resolve | documented precedence holds; no silent merge of `workspace`/`home` keys | resolved paths, warnings | `operon/installation.py:195-239` | new `tests/test_stable_roots.py` |

### 3.7 C-DSK-07 layout

| ID | capability | layer | preconditions | steps | expected result | evidence to capture | traceability | automation target |
|---|---|---|---|---|---|---|---|---|
| TC-DSK-070 | C-DSK-07 | L2 | install 010 | 1) walk the tree; 2) assert each documented path | `versions/<ver>-<tree_fp>/`, `current`, launcher, `<STABLE_ROOT>/{library,environments,workspace,logs,installation.json}` present; no `library` under a version tree after migration | `dir /s` or `find` listing | H§5.1–5.3 | new |
| TC-DSK-071 | C-DSK-07 | L1 | temp dirs | 1) set `OPERON_STABLE_ROOT`; 2) resolve library, workspace, environments roots | all three honour the override; nothing written inside the code tree (`operon/installation.py:71-96,146-178`) | resolved paths | H§5.4.2 | `tests/test_installation_visibility.py` + new |
| TC-DSK-072 | C-DSK-07 | L1 | receipt with `workspace` outside APP_ROOT | 1) resolve `workspace_root()`; 2) read the recorded sibling | resolver reads the recorded sibling `workspace` and returns it; `tests/test_stable_roots.py` is green (M2.5) | resolved path | D-1, H§5.3 | `tests/test_stable_roots.py` |
| TC-DSK-073 | C-DSK-07 | L2 | migrated install | 1) search every `versions/<ver>` for `environments`/`workspace`; 2) list stable root | zero environments/workspace dirs under version trees; all under `<STABLE_ROOT>` and `<install-parent>/workspace` | directory audit output | H§5.3, H§7.4.1 | new |
| TC-DSK-074 | C-DSK-07 | L1 | receipt with `workspace` outside `<install-parent>` | 1) resolve `workspace_root()`; 2) capture the exception | explicit error naming the path; a path outside the sibling workspace and the application root is rejected | exception text | D-1 | `tests/test_stable_roots.py` |

### 3.8 C-DSK-08 base library seed

| ID | capability | layer | preconditions | steps | expected result | evidence to capture | traceability | automation target |
|---|---|---|---|---|---|---|---|---|
| TC-DSK-080 | C-DSK-08 | L2 | fresh install | 1) inspect `<STABLE_ROOT>/library`; 2) parse `registry.json`; 3) call `/api/bootstrap` | base zip unpacked; `registry.json` parses; bootstrap exposes the library with `available: true` | file listing, parse output, bootstrap JSON | H§5.4.3, `installer/InstallEngine.cs:1007-1055` | new |
| TC-DSK-081 | C-DSK-08 | L1 | built payload zip | 1) list payload entries; 2) grep forbidden prefixes | exactly one `library/base/*.operon-library.zip`; zero `environments/`, `workspace/`, `data/` entries (25,402 files observed) | payload index, counts | H§5.4.4, REL manifest | new `tests/test_release_build.py` |
| TC-DSK-082 | C-DSK-08 | L3 | installed, then delete `<STABLE_ROOT>/library/registry.json` | 1) `POST /api/v1/libraries/restore` with a `plugins` bearer; 2) read the response and `GET /api/v1/libraries`; 3) repeat the POST | 200; response `restored: true`, `registry_exists: true`, `packages: 1`, `registry` under the stable root; the library listing shows the base library `available: true`; a second POST reports `restored: false` (idempotent, no duplicate packages) | response JSON twice, library listing, registry parse output | **F5**, API-P0-7 (fixed), `tests/test_libraries_restore.py:30,40` | `tests/test_libraries_restore.py`（真实节点）+ 手工平台记录 `curl -X POST /api/v1/libraries/restore`；驱动未实现 → 状态 `not_run` |
| TC-DSK-083 | C-DSK-08 | L1 | built payload | 1) assert the base zip name and inner manifest | name carries the library version (`operon-library-main-v2.6.24.operon-library.zip`); manifest declares version/platform | filename, inner manifest | H§5.4.4, REL | new |
| TC-DSK-084 | C-DSK-08 | L2 | imported library present | 1) `--keep-data` uninstall; 2) reinstall 6.0.0; 3) list libraries | imported library still present; seed does not overwrite it; no duplicate registry entries | library listing before/after | H§5.4.4 | new |

### 3.9 C-DSK-09 library import/switch/update/remove

| ID | capability | layer | preconditions | steps | expected result | evidence to capture | traceability | automation target |
|---|---|---|---|---|---|---|---|---|
| TC-DSK-090 | C-DSK-09 | L2 | app running, valid provider `.whl` | 1) `POST /api/v1/libraries/install` with a `plugins` bearer; 2) poll state | 200; provider generation recorded; operators resolve from it | request/response, state JSON | `operon/control_api.py:287-288` | `tests/test_library_catalog_api.py` + new |
| TC-DSK-091 | C-DSK-09 | L2 | two libraries imported | 1) switch the active library via UI/API; 2) run one operator | active pointer changes; operators resolve from the new root; restart required only if documented | state JSON, run output | `src/web/library_api.py:79-127` | new |
| TC-DSK-092 | C-DSK-09 | L2 | library 2.6.24 active | 1) install a newer library; 2) read version; 3) run a smoke graph | new version active; registry rebuilt; old version still on disk for rollback | state JSON, disk listing, job id | H§5.4.3 | new |
| TC-DSK-093 | C-DSK-09 | L2 | two libraries | 1) `DELETE /api/v1/libraries/{name}`; 2) resolve operators | removal rejected while active, or active switches first; no dangling operator references | response, state JSON | `operon/control_api.py:282` | new |
| TC-DSK-094 | C-DSK-09 | L1 | truncated `.whl` | 1) install; 2) read the error | rejected with an actionable message; no partial provider generation | error body, tree unchanged | `installer/InstallFiles.cs:160-177` analogue | `tests/test_library_install_500.py::test_minimum_application_newer_than_running_is_rejected` pattern + new |

### 3.10 C-DSK-10 environments

| ID | capability | layer | preconditions | steps | expected result | evidence to capture | traceability | automation target |
|---|---|---|---|---|---|---|---|---|
| TC-DSK-100 | C-DSK-10 | L3 | 5.13.5 tree with envs under `versions/<ver>/library/environments` | 1) upgrade; 2) list `<STABLE_ROOT>/environments`; 3) read markers | all envs migrated; each has `operon-environment.json` with `migrated_from` recorded once; sources retained (`operon/environments.py:187-239`); repeated start idempotent | marker JSONs, migration log | H§7.4.1, H§7.4.5 | new |
| TC-DSK-101 | C-DSK-10 | L1 | one env installed | 1) read the marker; 2) change the interpreter mtime; 3) re-check | fields `schema/installed/interpreter/fingerprint/migrated_from/updated_at`; fingerprint changes; `describe()` reports not-ready | marker before/after, `describe` output | `operon/environments.py:267-278` | `tests/test_environment_install.py` + new |
| TC-DSK-102 | C-DSK-10 | L1 | two concurrent installs of the same env | 1) start both; 2) inspect lock and states | second waits as `queued`; `.operon-install.lock` is exclusive; cancel releases it | lock presence, state JSON, timings | `operon/environment_install.py:1176-1192`, `tests/test_environment_install_lock.py:13,47,56,70` | existing + new |
| TC-DSK-103 | C-DSK-10 | L2 | env installed | 1) `POST /api/check-environment`; 2) inspect python/pip | executables inside the env; versions match spec; no system-python impersonation | response JSON, `python --version`, `pip --version` | H§7.4.2, **D-3** | new (route differs from H§7.4.2) |
| TC-DSK-104 | C-DSK-10 | L2 | env installed | 1) remove the env; 2) inspect disk and API | directory removed or quarantined; API no longer lists it; dependants report explicit missing state | state JSON, tree listing | `src/web/environment_api.py` | new |
| TC-DSK-105 | C-DSK-10 | L4 | one env's interpreter corrupt | 1) upgrade; 2) read `.migration-pending`; 3) fix and rerun | failed envs listed in `.migration-pending`; app starts; second run retries only failures | marker files, pending file, log | `operon/environments.py:187-239` | new |

### 3.11 C-DSK-11 resources

| ID | capability | layer | preconditions | steps | expected result | evidence to capture | traceability | automation target |
|---|---|---|---|---|---|---|---|---|
| TC-DSK-110 | C-DSK-11 | L2 | library with `resources.json` | 1) `GET /api/resources`; 2) validate fields | ≥20 items incl. the core set; each `name/kind/status/path` non-empty; missing → `incomplete`/`missing` with reason, never ready | response JSON, count | H§7.1.5, H§7.4.4 | `tests/test_environment_resources.py` + new |
| TC-DSK-111 | C-DSK-11 | L1 | library without `resources.json` | 1) call `/api/resources`; 2) capture the error | `ValueError("The installed library has no resources.json.")` surfaced with `available:false` plus error text (observed) or a documented 4xx | response body | `src/web/resource_api.py:62-65` | new |
| TC-DSK-112 | C-DSK-11 | L2 | mirror with a large resource | 1) `POST /api/resources/{name}/download`; 2) poll | completes, sha256 verified, status ready; failure keeps `incomplete` with reason | response, file hash, status | `src/web/resource_api.py:2168` | new |
| TC-DSK-113 | C-DSK-11 | L2 | `link_only` component | 1) `POST /api/resources/{name}/link` with a path; 2) read state; 3) `DELETE` the link | link recorded; unlink restores `missing`; path must be absolute and existing | response JSON | `src/web/resource_api.py:2179-2193,638` | new |
| TC-DSK-114 | C-DSK-11 | L4 | mirror artifact truncated | 1) download; 2) inspect status | hash mismatch fails the download; status `incomplete` with reason; never `ready` | error body, status | H§7.4.4 | new |

### 3.12 C-DSK-12 desktop UI

| ID | capability | layer | preconditions | steps | expected result | evidence to capture | traceability | automation target |
|---|---|---|---|---|---|---|---|---|
| TC-DSK-120 | C-DSK-12 | L2 | app running | 1) open each page; 2) capture console errors | pages render from the static mount (`src/web/api.py:610`); no 404 for bundled assets; no uncaught console error | screenshots, console log | `frontend/src/App.tsx` | new Playwright suite `frontend/e2e/` |
| TC-DSK-121 | C-DSK-12 | L3 | two libraries | 1) open the library page; 2) import; 3) switch; 4) remove | UI reflects each API state change; toasts match server messages | screenshots before/after, network log | `frontend/src/LibrarySection*`, `LibraryCatalog*` | new |
| TC-DSK-122 | C-DSK-12 | L2 | update available | 1) open the update panel; 2) apply with an `installer` field injected | UI offers no arbitrary installer execution; injected field yields 400 `installer_not_trusted` | request body, response, screenshot | H§7, `src/web/update_api.py:75-86`, `tests/test_update_api.py:104,124` | existing + new |
| TC-DSK-123 | C-DSK-12 | L2 | app running | 1) change appearance/language/execution settings; 2) restart | settings persist in the profile; no writes outside it | settings files, screenshots | `frontend/src/AppearanceSettings*`, `ExecutionSettings*` | new |
| TC-DSK-124 | C-DSK-12 | L2 | library removed | 1) open the operator browser; 2) inspect the message | explicit empty state naming the missing library; no crash, no fake operators | screenshot, DOM text | `src/web/api.py:341` | new |

### 3.13 C-DSK-13 desktop HTTP `/api`

| ID | capability | layer | preconditions | steps | expected result | evidence to capture | traceability | automation target |
|---|---|---|---|---|---|---|---|---|
| TC-DSK-130 | C-DSK-13 | L2 | app running | 1) `GET /health`; 2) `GET /api/version`; 3) `GET /api/bootstrap` | `/health` 200 `{"status":"ok"}`; version equals the product version; bootstrap has `current`, `installation_root`, `stable_root` | three responses | H§7.1.3 | `tests/test_desktop.py` + new |
| TC-DSK-131 | C-DSK-13 | L2 | app running | 1) POST a mutating `/api/*` without token; 2) with `x-studio-token`; 3) with a foreign Host header | 401/403 without token; 200 with; non-local Host rejected | responses with status codes | `src/web/api.py:90-100` | new |
| TC-DSK-132 | C-DSK-13 | L2 | app running | 1) `GET /api/updates/state` without token; 2) with token | 403 then 200 (observed) | responses | `src/web/update_api.py:63` | `tests/test_update_api.py` |
| TC-DSK-133 | C-DSK-13 | L2 | app running | 1) `GET /openapi.json`; 2) count paths | 327 paths at baseline; no duplicate operation IDs; `/api/v1/*` present | openapi hash, path count | observed 327 | `tests/test_desktop.py` + new |

### 3.14 C-DSK-14 platform `/api/v1`

| ID | capability | layer | preconditions | steps | expected result | evidence to capture | traceability | automation target |
|---|---|---|---|---|---|---|---|---|
| TC-DSK-140 | C-DSK-14 | L2 | app running, bridge token with `plugins` | 1) `GET /api/v1/libraries`; 2) repeat without bearer | 200 with token; 403 with guidance text without it | responses | `operon/control_api.py:265`, `operon/bridge.py:51-65` | `tests/test_control_api_updates.py` + new |
| TC-DSK-141 | C-DSK-14 | L2 | token with `plugins` | 1) `GET /api/v1/updates/check`; 2) `POST /api/v1/updates/apply` | check 200; apply is the only automated upgrade entry and must not accept an `installer` field | responses | H§7, `operon/control_api.py:1096-1097`, `:1119-1120` | new |
| TC-DSK-142 | C-DSK-14 | L2 | bridge token without scope | 1) call a `plugins` route; 2) call a `run` route | 403 naming the missing capability; no state change | responses | `operon/bridge.py:51-65` | new |
| TC-DSK-143 | C-DSK-14 | L3 | remote `licai-srv` | 1) connect/register; 2) `ensure`; 3) read fields | 200 with `server_id`, `version`, `build`, `workspace_root`, `library_root` as real paths (no `{managed}` placeholder); 20 remote environments and 11 local environment classes; base plus ≥1 package | response JSON, remote `find` | H§7.3 | `not_run` — 未实现驱动；手工经平台接口按本行步骤执行并记录命令与输出 |
| TC-DSK-144 | C-DSK-14 | L2 | app running | 1) `GET /api/agent/identity` without `x-operon-bridge`; 2) with it | 403 without the secret; 200 with | responses | `operon/bridge.py:67-73` | new |

### 3.15 C-DSK-15 MCP

| ID | capability | layer | preconditions | steps | expected result | evidence to capture | traceability | automation target |
|---|---|---|---|---|---|---|---|---|
| TC-DSK-150 | C-DSK-15 | L2 | app installed | 1) `python scripts/mcp_e2e.py --exe <exe> --profile <dir> --list`; 2) parse tools | initialize and tools/list succeed; 151 tools at baseline; every tool has a schema | tool list JSON, count | `tests/test_mcp_server.py:128`, `scripts/mcp_e2e.py` | existing + new |
| TC-DSK-151 | C-DSK-15 | L2 | app installed | 1) call one capability via HTTP, CLI, MCP with identical args; 2) diff the results | same state transition and same error vocabulary (capability registry, `sandbox-capsule.md` §16) | three responses, diff | capsule §16, CF parity | new `tests/test_capability_parity.py` |
| TC-DSK-152 | C-DSK-15 | L2 | app installed | 1) call a mutating MCP tool without authorization; 2) with it | rejected with an explicit reason, no side effect | responses, state diff | `operon/bridge.py` scopes | new |
| TC-DSK-153 | C-DSK-15 | L1 | wheel installed | 1) `python3 -m operon.mcp_server`; 2) observe | **currently a silent no-op** (no `__main__` block); documented entry is `operon mcp` | exit code, stdout/stderr | API-P2-4 | `tests/test_mcp_server.py` + new guard test |

### 3.16 C-DSK-16 CLI

| ID | capability | layer | preconditions | steps | expected result | evidence to capture | traceability | automation target |
|---|---|---|---|---|---|---|---|---|
| TC-DSK-160 | C-DSK-16 | L1 | installed launcher | 1) `operon --version`; 2) `operon help`; 3) `operon capabilities` | version equals receipt and `/api/version`; help lists documented topics; capabilities lists tools | stdout, exit codes | `operon/cli.py:179-186,382-383` | new |
| TC-DSK-161 | C-DSK-16 | L2 | app running | 1) `operon library list/install/remove`; 2) cross-check the API | CLI goes through the same client (`operon/cli.py:566`); state identical | stdout, API state | `operon/cli.py:364` | new |
| TC-DSK-162 | C-DSK-16 | L2 | app running | 1) `operon environment ...`; 2) `operon resources ...` | same routes and same status fields as HTTP | stdout | `operon/cli.py:230,240` | new |
| TC-DSK-163 | C-DSK-16 | L1 | server not running | 1) `operon library list`; 2) read exit code and stderr | non-zero exit, actionable message, no traceback | stderr, exit code | `operon/cli.py` | new |

### 3.17 C-DSK-17 launcher and build identity

| ID | capability | layer | preconditions | steps | expected result | evidence to capture | traceability | automation target |
|---|---|---|---|---|---|---|---|---|
| TC-DSK-170 | C-DSK-17 | L2 | installed | 1) read launcher ProductVersion; 2) compare with receipt | launcher `6.0.0+<sha12>`; receipt version 6.0.0; strings agree | file version, receipt | REL build identity (`6.0.0+c4fe35503…` observed) | `tests/test_installer_build_identity.py` |
| TC-DSK-171 | C-DSK-17 | L2 | Setup exe | 1) read setup host version; 2) compare | setup host carries its own `6.0.0+<sha12>`; no stale 5.x strings | file version | REL build identity | new |
| TC-DSK-172 | C-DSK-17 | L1 | payload manifest | 1) read `source_commit`, `source_dirty`, `build` | `source_dirty` must be `false` for a release; `build` field present (`scripts/package_release.py:280-286`) | manifest fields | REL-P2-1 | new |
| TC-DSK-173 | C-DSK-17 | L1 | installed interpreter | 1) print `sys.executable` and `sys.path` through the launcher; 2) dump env | interpreter under `runtime/python`; `PYTHONNOUSERSITE=1`; no `OPERON_*` leakage from the parent (`operon/installation.py:326-347`) | stdout, env dump | H§5.1 | new |

### 3.18 C-DSK-18 version consistency

| ID | capability | layer | preconditions | steps | expected result | evidence to capture | traceability | automation target |
|---|---|---|---|---|---|---|---|---|
| TC-DSK-180 | C-DSK-18 | L0 | source tree | 1) read the four source declarations; 2) compare with `pyproject.toml:8` | `pyproject.toml:8`, `frontend/package.json`, `desktop/OperonStudio.csproj`, `installer/OperonSetup.csproj` all 6.0.0 | four values, diff | H§1, `scripts/check_version_consistency.py:111-123` | `scripts/check_version_consistency.py` |
| TC-DSK-181 | C-DSK-18 | L0 | built payload | 1) run `scripts/check_version_consistency.py --manifest <payload>/package-manifest.json`; 2) read exit code | exit 0 `version consistent: 6.0.0` with five names including `package-manifest.json`; the manifest equals the four source declarations; exit 1 on any mismatch | script output | REL evidence, `scripts/check_version_consistency.py:117-123` | existing script |
| TC-DSK-182 | C-DSK-18 | L0 | docs | 1) grep user docs for version strings; 2) compare | `README.md` states 6.0.0 (currently 5.11.2 at `:10,84,153`) | grep hits | API-P2-1 | new doc check |

### 3.19 C-DSK-19 release artifacts

| ID | capability | layer | preconditions | steps | expected result | evidence to capture | traceability | automation target |
|---|---|---|---|---|---|---|---|---|
| TC-DSK-190 | C-DSK-19 | L1 | Setup exe | 1) read the last 32 bytes; 2) parse `<16sqq` | magic `OPERON-SETUP-V1\0`; payload offset/size plausible; offset+size equals file size minus trailer (`scripts/build_setup.py:43-55`) | trailer fields | REL evidence (offset 71,783,211; size 333,276,170) | new `tests/test_setup_trailer.py` |
| TC-DSK-191 | C-DSK-19 | L1 | Setup exe + zip | 1) hash the embedded payload; 2) compare with the zip hash | equal (`e2991503…` setup, `ab554bce…` zip observed; payload hash equals zip hash) | both hashes | REL evidence | new |
| TC-DSK-192 | C-DSK-19 | L1 | release dir | 1) parse `SHA256SUMS.txt`; 2) verify both assets | both lines match computed sha256; no extra or unlisted asset | sums file, verification output | REL evidence | new |
| TC-DSK-193 | C-DSK-19 | L1 | published release | 1) `python scripts/verify_published_assets.py`; 2) read the report | downloaded bytes match sums; draft/published state recorded; tag target commit recorded | report JSON | REL-P0-1 (tag rewritten twice) | `scripts/verify_published_assets.py` |
| TC-DSK-194 | C-DSK-19 | L1 | payload index | 1) count entries; 2) assert exclusions | 25,402 files; zero `environments/`, `workspace/`, `data/`; one base zip | counts | H§5.4.4, REL manifest | new `tests/test_release_build.py` |

### 3.20 C-DSK-20 profile and lifecycle

| ID | capability | layer | preconditions | steps | expected result | evidence to capture | traceability | automation target |
|---|---|---|---|---|---|---|---|---|
| TC-DSK-200 | C-DSK-20 | L2 | app running | 1) read the profile layout; 2) read `port.txt` | `<PROFILE>` has `port.txt`, logs, cache; `profile_dir`/`workspace`/`data_dir` per `src/web/profile.py:12-16` | tree listing, port file | H§5.1 | `tests/test_desktop_server_lifecycle.py` |
| TC-DSK-201 | C-DSK-20 | L2 | app installed | 1) start twice; 2) observe the second instance | a second desktop launch focuses the running instance; two different trees may serve concurrently on distinct ports; the same tree started twice is refused with `tree_instance_running`; there is no host-wide lease (`operon/run_lease.py`, design D19) | process list, ports | H§5.1 | `tests/test_desktop_server_lifecycle.py` |
| TC-DSK-202 | C-DSK-20 | L3 | profile dir renamed before upgrade | 1) rename `<PROFILE>`; 2) upgrade; 3) start | profile rebuilt at the same path; workspace/library/environments intact; stable-file hashes unchanged | profile tree, hash manifest | **F3** | new |

## 3.21 Owner-required matrices added 2026-12-10

Added because the 2026-12-10 review found no case for proxy configuration, same-version update, or
the environment matrix. Same column grammar as section 3; every case is failed until its implementing
milestone lands.

### 3.21.1 Network proxy (C-DSK-21)

驱动未实现（本 checkout 无 `scripts/e2e_desktop.py`，`tests/e2e/` 也不存在）：以下四条经平台接口
手工执行并记录命令与输出；外部代理用固定测试端点 + 日志关键字；在驱动落地并跑过之前，状态保持
`not_run`。

| ID | capability | layer | preconditions | steps | expected result | evidence to capture | traceability | automation target |
|---|---|---|---|---|---|---|---|---|
| TC-DSK-210 | C-DSK-21 | L2 | fresh install; no system proxy | 1) `PUT /api/v1/settings/network` `{"http_proxy":"http://127.0.0.1:3128","https_proxy":"http://127.0.0.1:3128"}`; 2) GET the same route; 3) start a platform download | PUT returns `{saved: true, network: {...}}`; GET returns the same endpoints; the download log names the proxy endpoint and no direct connection is made | response bodies; proxy log lines; download record | design §16 settings capability; `operon/control_api.py:148,154` + `operon/network_settings.py` (`http_proxy`/`https_proxy`/`no_proxy`); no test yet | new `tests/test_network_proxy.py` |
| TC-DSK-211 | C-DSK-21 | L2 | as 210 | 1) set a proxy with a wrong port; 2) trigger a download; 3) restart | the operation fails with a network error naming the endpoint; the app remains usable; the previous proxy is restored on restart | error body; restart config diff | 同上；`operon/network_settings.py` `_validate` 拒绝非 http(s) URL | new |
| TC-DSK-212 | C-DSK-21 | L2 | proxy set to manual | 1) switch to `system`; 2) inspect effective config | effective config is the system proxy; the manual fingerprint is cleared | GET body; environment of a download process | design §16 settings capability | new |
| TC-DSK-213 | C-DSK-21 | L2 | proxy set | 1) restart the app; 2) inspect proxy state | settings persist and are applied before any network call | startup log; GET body | design §16 settings capability | new |

**Blocked until M4/M5:** same-version reinstall is unsupported today — `operon/updates.py:285` returns `up_to_date` on the same version, `:320` refuses `prepare`, and `operon/control_api.py:1093-1124` has no `force` parameter. All four cases stay `blocked`, never `pass`.

### 3.21.2 Same-version update 6.0.0 -> 6.0.0 from the GitHub release (C-DSK-22)

| ID | capability | layer | preconditions | steps | expected result | evidence to capture | traceability | automation target |
|---|---|---|---|---|---|---|---|---|
| TC-DSK-220 | C-DSK-22 | L3 | installed 6.0.0; proxy configured per 210; GitHub reachable | 1) `GET /api/v1/updates/check`; 2) force the same-version update; 3) wait for the installer; 4) read version, receipt, workspace hash | check offers 6.0.0 for a 6.0.0 install when the published digest differs or `force` is explicit; download uses the proxy; installer exits 0; version stays 6.0.0; workspace and asset store survive; receipt `InstallVersion` is 6.0.0 | check/download logs; installer log; receipt; workspace hash before/after | `operon/control_api.py:1069`; `installer/Program.cs` `--force` | `not_run` — 未实现驱动；手工经平台接口强制同版本更新并记录命令与输出 |
| TC-DSK-221 | C-DSK-22 | L2 | as 220 | 1) tamper one byte of the downloaded payload; 2) apply | apply refuses; error names both digests; installed tree and version unchanged | error body; tree hash before/after | update verify path | new |
| TC-DSK-222 | C-DSK-22 | L2 | as 220 | 1) complete the same-version update; 2) list version trees; 3) resolve `current`; 4) read both `state` values in `trees.json` | the previous tree is marked `retired` and kept on disk, runnable (TC-DSK-023; D19 deletes nothing automatically); `current` resolves to the new tree; a failed upgrade discards only its own half-installed tree and keeps both existing trees runnable | `versions/` listing; `trees.json` states; `current` target | install/upgrade rules (design §14, D19) | new |
| TC-DSK-223 | C-DSK-22 | L2 | no proxy; GitHub unreachable | 1) run update check; 2) inspect partial state | check returns a network error; no partial payload or temp tree is left behind | error body; temp dir listing | design §14 | new |

**Proxy route exists; update force path still blocks:** `GET/PUT /api/v1/settings/network` are implemented (`operon/control_api.py:148,154` over `operon/network_settings.py`) but have no test coverage yet — proxy setup is not a blocker. The four cases stay `blocked` on the same-version force path recorded above (`operon/updates.py:285,320`; `operon/control_api.py:1093-1124`); they run once that path lands.

### 3.21.3 Audit-closure matrices (2026-12-10)

Added from `docs/coverage/audit-test-2026-12-10.md` and `audit-test-r3-2026-12-10.md`; every case is failed until its milestone.

| ID | capability | layer | preconditions | steps | expected result | evidence to capture | traceability | automation target |
|---|---|---|---|---|---|---|---|---|
| TC-DSK-095 | C-DSK-09 | L2 | installed library with known operators | 1) `GET /api/v1/operators?query=<prefix>`; 2) read the payload | only matching operator summaries with stable IDs; no execution and no full code payload | response body; library state unchanged | audit-test #4 | new |
| TC-DSK-125 | C-DSK-12 | L3 | canvas open, empty graph | 1) add six operators; 2) connect and remove edges; 3) save one revision; 4) reload; 5) compile a run plan | one revision saved; reload identical; the plan compiles with no hand-edited JSON | revision file; reload diff; plan JSON | audit-test #12 | new |
| TC-DSK-145 | C-DSK-14 | L3 | remote `licai-srv`, quota available | 1) prepare a pinned interpreter + dependency set remotely; 2) read the receipt | both under the remote stable root; status ready; measured versions recorded | receipt; remote listing | audit-test #8 | `not_run` — 未实现驱动；手工经平台接口准备解释器与依赖集并记录命令与输出 |
| TC-DSK-146 | C-DSK-14 | L3 | as 145 | 1) download a resource remotely; 2) link a host path; 3) verify sha256 and mode | sha256 matches; link mode leaves the host file unchanged; physical mode copies | resource JSON; hashes | audit-test #8 | `not_run` — 未实现驱动；手工经平台接口下载/链接资源并记录命令与输出 |
| TC-DSK-224 | C-DSK-22 | L4 | 6.0.0 installed; manual proxy; GitHub reachable | 1) check/apply the same-version update end to end through the proxy; 2) read tree, receipts, workspace hash | asset resolves from GitHub through the proxy; version stays 6.0.0; after success two trees are on disk — the new one `active`, the previous one `retired` and kept (never deleted); stable roots and asset store intact | update log; receipts; before/after hashes | audit-test #3; TC-DSK-210/220 merged; design §14 (D19) | `not_run` — 未实现驱动；手工经平台接口按本行步骤执行并记录命令与输出 |
| TC-DSK-225 | C-DSK-14 | L3 | remote on a 5.x or 6.0.0 tree | 1) accept a 6.0.0 payload remotely; 2) read version/build; 3) force a failure; 4) inspect | reports new version/build; old tree and stable data retained; failure leaves no partial tree | remote receipt; listings | audit-test #7 | `not_run` — 未实现驱动；手工在远端经平台接口执行并按本行步骤记录命令与输出 |

Environment counts: SBX-110 is authoritative (11 local / 20 remote, 31 ready). Any desktop case that
states a different remote count is wrong; the owner matrix of 2026-12-10 supersedes earlier prose.

## 3.23 Owner-required architecture and E2E cases (2026-12-10)

| ID | capability | layer | preconditions | steps | expected result | evidence to capture | traceability | automation target |
|---|---|---|---|---|---|---|---|---|
| TC-DSK-075 | C-DSK-07 | L2 | 同一固定根下已装 6.0.0（tree A）；随后装/启动第二棵树 B | 1) 启动 A 的路由服务；2) 启动 B 的路由服务；3) 在 A 上启动一个 sandbox 运行，同时用 B 的 HTTP 端点运行另一个 sandbox；4) 读两棵树的 `run/<tree_fp>.json` 与 `trees.json`；5) 让 B 用 `owner_merge` 合并 A 的签名 delta，并确认 `origin` 不是 B 的行被丢弃 | A/B 同时运行，各自发布 endpoint；两个 sandbox 各自持有 per-sandbox lease 并成功执行；`trees.json` 列出两棵树；B 的本地视图不出现 A 的事件（origin 过滤），`owner_merge` 的验签失败被显式抛出；没有任何机器级 single-instance 拒绝 | 两个 endpoint JSON、trees.json、合并后的 history、进程列表 | design §7.4/§13.1/§14（D19/D20）；owner 2026-12-10 | 新 `tests/test_tree_registry.py` + `tests/test_receipt_chain.py::test_owner_merges_signed_stream_and_ignores_foreign_origin` |
| TC-DSK-076 | C-DSK-07 | L2 | same host, two fixed roots (`C:\Users\a\Operon`, `C:\Users\b\Operon`) or two `tree_fp` under one fixed root | 1) install 6.0.0 in each; 2) start both; 3) switch `current` and start again; 4) run `python3 -m pytest tests/test_scheduling.py -q`; 5) call `environment_score(e, req)`, then `rank([...], req)`, then `choose_proxy([...], req)` over two executors with different headroom | the roots and trees are fully isolated — `versions/<APP_VERSION>-<tree_fp>` never collides — and after the `current` switch the old tree stays in `trees.json` as `retired` and can be re-activated; workspace/data/assets never land in the wrong tree; the selector picks the highest `environment_score`, then the highest `compute_score` (`min(headroom)`), then the most recent success, and the owner tree is a valid candidate. Environment here means the dependencies and resources the operator declares, installed on demand — there is no preset environment set to choose from | pytest output (real node), two directory trees `versions/`, `trees.json`, `current` target, selector output | design §7.4/§14（D19/D20）; `operon/scheduling.py` `environment_score`/`rank`/`choose_proxy`; `tests/test_scheduling.py` | `tests/test_scheduling.py` (real node, 6 tests) + new `tests/test_tree_registry.py` for the tree half |
| TC-DSK-195 | C-DSK-11 | L4 | 6.0.0 payload; T118 six-operator graph fixture `tests/fixtures/t118/h7.2-six-op.json` | 1) rebuild the six-operator graph through the platform API; 2) run to completion; 3) read each result | six operators return a result object; for the operations T77 shares with the fixture, `antibody_cdr_physchem`, `antibody_cdr_motifs` and `vhh_humanization_score` match the documented status, while `antibody_cdr_graft` and `antibody_cdr_failedesign` report `input_limited` with the documented reasons (no legal donor/acceptor pair; no PDB/weights); `interface_bsa` is recorded from the run with no matrix baseline; no numeric result is asserted for an `input_limited` operator | run receipt, per-operator result JSON (status + reason) | `correctness_matrix.md:92` (T77); H§7.2 six-operator replay | `not_run` — 未实现驱动；手工经平台接口提交六算子图并记录命令与输出 |
| TC-DSK-196 | C-DSK-14 | L4 | remote reachable; 1–2 operator graph | 1) register the remote node with `POST /api/v1/remotes` (url + token) and read it back from `GET /api/v1/remotes`; 2) submit the small graph through the platform API; 3) read receipt/results | the remote is listed by `GET /api/v1/remotes`; the run executes on it, one capsule, receipt anchored; local shows `blocked` only if remote unreachable | remotes JSON, receipt, result, events.log excerpt | H§7.3 remote 1–2 operator run; `operon/control_api.py:557-562` | `not_run` — 未实现驱动；手工经平台接口注册远端并提交图，记录命令与输出 |
| TC-DSK-197 | C-DSK-14 | L4 | remote SSH unreachable | 1) submit through the platform API; 2) read the raw failure text | the raw SSH error text is surfaced (no traceback, no silent retry), local records `blocked` with the text | raw text, receipt status | H§7.3 raw SSH failure text | `not_run` — 未实现驱动；手工提交到不可达远端并记录原始错文 |
| TC-DSK-198 | C-DSK-14 | L4 | remote with core + openmm81 environment capability; fixture `tests/fixtures/t118/h7.2-six-op.json` | 1) run the T118 real task through the platform API; 2) read results | task completes with real libraries; no missing dependency; results match the fixture | receipt, result, `pip check` output | H§7.2/7.3 real task | `not_run` — 未实现驱动；手工在远端执行 T118 实任务并记录命令与输出 |
| TC-DSK-199 | C-DSK-14 | L3 | any completed remote run | 1) run `pip check` in the slot environment; 2) read output | `pip check` reports no broken requirements (partial check is not enough) | command output | H§7.3 pip check full | new |

### 3.23.1 Release gate (published release, automated)

| ID | capability | layer | preconditions | steps | expected result | evidence to capture | traceability | automation target |
|---|---|---|---|---|---|---|---|---|
| TC-DSK-338 | C-DSK-19 | L1 | GitHub release `v6.0.0` published with the setup, payload and `SHA256SUMS.txt`; clean host | 1) run `python scripts/release_gate.py --tag v6.0.0 --json <receipt>` (the gate downloads the release assets through the GitHub HTTP API, verifies `SHA256SUMS.txt`, silently installs and starts the server); 2) read the report's `steps`; 3) spot-check `operon --version` and the workspace receipt | `passed` is true and every step is `ok`: tag, assets and sums verified; install completed; `/health` returns 6.0.0; the base libraries load; one workflow completes; no repository-only artifact and no manual UI action is required | gate JSON report, downloaded asset digest, server log, `operon --version` | 发布门（published release, automated） | `scripts/release_gate.py --tag v6.0.0` |

### 3.24 C-DSK-24 end-to-end 6.0.0 (platform interfaces only; no driver yet — every case `not_run`)

Every case runs through platform interfaces only (`/api/v1/*` HTTP, MCP, the installer CLI);
manual edits of installed state are forbidden (HANDOVER §5.2). Each case, when it is run, records
its receipt, the exact commands and the raw responses under
`%LOCALAPPDATA%\Programs\Operon Studio\data\logs\e2e\<case>.json`.

**No driver exists in this checkout.** `scripts/e2e_desktop.py` and `tests/e2e/` are absent, so the
eight cases below have no automation target: they are platform-interface procedures run by hand, or
by a script written later, with commands and output recorded verbatim. Until such a driver exists
and has actually run, every case's status is `not_run` — never `passed`, never `failed`. A manual
result belongs in a run report, not in this table. The release-gate case §3.23.1 is not part of
this suite.

| ID | capability | layer | preconditions | steps | expected result | evidence to capture | traceability | automation target |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| TC-DSK-330 | C-DSK-24 | L4 | 5.13.x installed; 6.0.0 release asset published | update via `GET /api/v1/updates/check` + `POST /api/v1/updates/apply`; compare `current` | update reaches 6.0.0 in a new tree; the previous tree is `retired` and kept; stable data intact | version + tree listing | E2E 更新 | `not_run` — 未实现驱动；手工经平台接口执行更新并记录命令与输出 |
| TC-DSK-331 | C-DSK-24 | L4 | 6.0.0 installed; a local recording HTTP proxy; empty `no_proxy`; a known-good previous proxy config | 1) `GET /api/v1/settings/network` and save the previous values; 2) `PUT` the recording proxy as `http_proxy`/`https_proxy` and `GET` it back; 3) restart and `GET` again; 4) run one platform download through `POST /api/v1/jobs` and read the recording proxy's access log; 5) `PUT` the saved previous values, `GET` them, and run a second download; 6) compare the proxy log and the server log | proxy persists across restart; the first download appears in the proxy access log as a `CONNECT`/absolute-URI `GET`; after restore `GET` equals the saved values; the second download succeeds through the restored path, the proxy log gains no platform entry, and the server log has no `DIRECT` fallback (`the proxy declined the request; retrying without it`) | settings JSON before/after, restart log, proxy access log, server log, download receipts | 配置代理 | `not_run` — 未实现驱动；经平台接口设置/恢复代理并记录命令与输出 |
| TC-DSK-332 | C-DSK-24 | L4 | proxy reachable | install one operator library from the asset manifest through `POST /api/v1/libraries/install`; run a 1-operator workflow | library installs from signed manifest, workflow runs | receipt, run result | 安装算子库 | `not_run` — 未实现驱动；经平台接口装库并跑一算子，记录命令与输出 |
| TC-DSK-333 | C-DSK-24 | L4 | app running with token | connect one MCP client with `mcp --allow-run --allow-plugins`, call one tool | tool returns without capability error | client transcript | 链接 MCP | `not_run` — 未实现驱动；经平台接口建立 MCP 会话并记录 transcript |
| TC-DSK-334 | C-DSK-24 | L4 | licai-srv reachable | register the remote server with `POST /api/v1/remotes` (url + token); `GET /api/v1/remotes` | server connected and listed in the remotes response; no local execution | remotes JSON | 链接服务器; `operon/control_api.py:557-562` | `not_run` — 未实现驱动；经平台接口注册远端并记录命令与输出 |
| TC-DSK-335 | C-DSK-24 | L4 | 11 local + 20 remote environments defined | prepare each through the platform API; compare counts | 31 environments ready (11 local / 20 remote) | prepare receipts | 双端环境备齐 | `not_run` — 未实现驱动；经平台接口准备 31 个环境并记录命令与输出 |
| TC-DSK-336 | C-DSK-24 | L4 | ≥5GB file available | link-mode import, sha256 first/last 1 MiB, then run | no silent copy; digest matches; run reads the link | link receipt, digests | ≥5GB 轻测后 link | `not_run` — 未实现驱动；经平台接口 link 模式导入并记录命令与输出 |
| TC-DSK-337 | C-DSK-24 | L4 | both ends ready | run one real graph locally and the same graph remotely; collect results | both complete with equal outputs | run receipts | 双端真实任务 | `not_run` — 未实现驱动；经平台接口在本地与远端各跑一次并记录命令与输出 |

### 3.25 C-DSK-25 Pool broker (D21, TC-DSK-339..341)

| ID | Contract | Layer | Preconditions | Steps | Expected | Evidence | Anchor | Status |
|---|---|---|---|---|---|---|---|---|
| TC-DSK-339 | C-DSK-25 | L2 | 6.0.0 running; empty pool | `GET /api/v1/pool/status`; `POST /api/v1/pool/query` with one operator | broker starts on demand; status returns `pool-broker/1`; query lists the operator as missing | status JSON; query JSON | 算子池入口; `operon/pool_broker.py` | `tests/test_pool_api.py` |
| TC-DSK-340 | C-DSK-25 | L2 | empty pool | `POST /api/v1/pool/admit` twice with the same asset; query it | first admit reports `admitted=true`, the second `false` (idempotent); query reports it available | admit JSON twice; query JSON | 算子池入口; D21 | `tests/test_pool_api.py` |
| TC-DSK-341 | C-DSK-25 | L3 | pool with one admitted asset | `POST /api/v1/pool/admit`, then `GET /api/v1/pool/status` and `query` | status reports the asset as available and zero active leases; lease/release/gc HTTP routes remain `not_run` (D21 broker `gc` only expires leases; asset eviction is not implemented) | admit JSON; status JSON | 算子池入口; D21 | `not_run` |

## 4. Cross-cutting matrices

### 4.1 OS matrix

| Capability | Windows 10 22H2 | Windows 11 24H2 | WSL Ubuntu-24.04 | Remote Linux (`licai-srv`) |
|---|---|---|---|---|
| install/upgrade/uninstall | TC-010,020,050 | all of §3.1–3.5 | n/a (shell install) | `H§7.3` install path |
| layout/resolution | L1 | L1/L2 | L1 (`OPERON_STABLE_ROOT`) | L2 |
| library/envs/resources | L3 | L3 | L2 | L2 |
| API/MCP/CLI | L2 | L2 | L2 (stdio MCP) | L2 (bearer) |
| release artifacts | L1 | L1 | L1 | n/a |

Windows-10-specific assertions: junction creation without developer mode, paths longer than 260
characters, ARP name collision, shortcut creation under a non-admin user.

### 4.2 Upgrade matrix

| From → To | Case | Expected |
|---|---|---|
| 5.12.67 → 6.0.0 | TC-022 | currently fails: legacy library has no `registry.json` (REL-P0-2) |
| 5.13.5 → 6.0.0 | TC-020 | success; stable-root hashes unchanged |
| 6.0.0 build A → 6.0.0 build B | TC-021 | new tree or no-op; old tree retained |
| 4.x → 6.0.0 | new negative | refused with explicit minimum-version text |
| any → 6.0.0 while a job runs | TC-035 | installer waits or fails explicitly |

### 4.3 Failure matrix (L4)

| Fault | Injection point | Case |
|---|---|---|
| kill installer | after stage, before promote; during extract; during migrate (25/50/75%) | TC-030 |
| corrupt `registry.json` | before upgrade, during migration | TC-031, TC-043 |
| deleted migration source | between scan and copy | TC-032 |
| exclusive lock | legacy library, target file | TC-033, TC-053 |
| full disk | before extract, during promote | TC-034 |
| truncated or wrong-hash payload | payload copy | TC-036 |
| concurrent `operd` | during promote | TC-035 |
| renamed profile | before start | TC-202 |

Each L4 case restores a VM snapshot before and after; the run records the snapshot id.

### 4.4 Permission matrix

| Scenario | Expected |
|---|---|
| non-admin user, default `%LOCALAPPDATA%` install | succeeds; no UAC; per-user ARP entry |
| admin user, all-users install dir | succeeds if supported, otherwise explicit refusal |
| read-only install directory | detected before extract; non-zero exit with a path-specific message |
| ACL denies `<STABLE_ROOT>/library` write | migration fails per F2; `current` rolled back |
| uninstall by a different user than install | refuses or removes only the per-user entry; never touches another user's stable root |

### 4.5 Parity matrix (UI / `/api` / `/api/v1` / MCP / CLI)

| Capability | UI | `/api` | `/api/v1` | MCP | CLI |
|---|---|---|---|---|---|
| list libraries | LibrarySection | `/api/library/state` | `/api/v1/libraries` | tool | `operon library` |
| install library | LibraryCatalog | `/api/libraries/install` | `/api/v1/libraries/install` | tool | `operon library install` |
| updates check/apply | update panel | `/api/updates/*` | `/api/v1/updates/*` | tool | absent — gap |
| environment check | env panel | `/api/check-environment` | — | tool | `operon environment` |
| resources | LargeResourceSection | `/api/resources` | — | tool | `operon resources` |

A parity case fails when two surfaces disagree in vocabulary or state, not merely when one is
missing; missing surfaces are recorded as gaps in §7.

## 5. CI tiers

### 5.1 Every PR — fast, under 10 minutes (blocking)

Runs on E-GHA-LINUX, E-GHA-WIN and E-WSL. No installer run, no download.

```
python scripts/check_version_consistency.py
python -m pytest tests/test_stable_roots.py tests/test_installation_idle.py \
  tests/test_installation_maintenance.py tests/test_installation_visibility.py \
  tests/test_installer_build_identity.py tests/test_desktop.py \
  tests/test_environment_install_lock.py tests/test_update_api.py -q
npm --prefix frontend ci && npm --prefix frontend test
dotnet build installer/OperonSetup.csproj -v quiet
dotnet run --project tests/native_setup/SetupTests.csproj -- "$TEMP/operon-native-setup"
PYTHONPATH=src python -m pytest tests/test_resource_roots.py -q   # API-P1-1 workaround
```

Covers L0 in full, the L1 install-engine and layout subset, and the L2 receipt/API smoke.
Targeted cases: 010,011,014,020,021,060,061,070,071,072,100,101,102,130,131,140,142,160,180,181,
190,191.

### 5.2 Nightly — 45–90 minutes (non-blocking, reported)

Runs on E-WIN11 snapshot plus E-REMOTE.

```
python scripts/release_gate.py --assets <staged-release-dir>
python scripts/mcp_e2e.py --exe "<APP_ROOT>/current/Operon.exe" --profile nightly --list
python -m pytest tests/test_desktop_upgrade.py tests/test_isolated_install.py -q
```

The two E2E driver lines (`scripts/e2e_desktop.py update|real-task`) are removed: no such driver
exists in this checkout and `tests/e2e/` is absent, so a nightly line that cannot run must not be
listed as a green path. Re-add a line only when its driver exists and has run; the C-DSK-24 cases
stay `not_run` until then. A nightly failure opens a tracking issue automatically; it does not block
merges.

### 5.3 Release-blocking — must be green before tagging

1. `release-gate.yml` on `windows-latest`: `python scripts/release_gate.py` plus one clean install
   (`H§8.4–8.5`).
2. F1–F3 and F5 on E-WIN11 with snapshot evidence; F4/F6 are 6.1.0 gates and must be recorded failed, never skipped.
3. `H§7.1`, `H§7.2`, `H§7.4` executed through the platform API only; `H§7.3` passed or recorded
   unreachable with raw SSH text.
4. Both guards PASS on the tagged commit; `REL-*` and `API-*` findings closed or explicitly
   deferred with the owner's signature in the release report.
5. `python scripts/verify_published_assets.py` against the published release.

Scope notes (audit-closure 2026-12-10): F4 is remote execution and F6 is disk-full/concurrent-`operd`;
both are 6.1.0 gates and must be recorded failed for 6.0.0, never skipped (D15). The stock-5.12.67 upgrade path is **REL-F2b**, a 6.0.0/M2.5 gate that must be green before tagging.
TC-DSK-040 exercises force-reinstall semantics and is not F4. F5's route exists —
`POST /api/v1/libraries/restore` (`operon/control_api.py:298`); TC-DSK-082 stays `not_run`
until a platform run proves DELETE → restore, and 6.0.0 cannot be tagged without that evidence.

## 6. Definition of evidence

### 6.1 Per-run layout

```
artifacts/<run-id>/            # run-id = <utc-date>T<time>-<commit12>
  run.json                     # commit, host, OS build, cases, statuses
  <TC-ID>/
    case.json                  # id, layer, status, command, expected, started/finished, exit codes
    stdout.log, stderr.log
    files/                     # receipts, listings, JSON responses, hashes
    screenshots/               # UI cases only, PNG, <step>-<state>.png
```

`run-id` and `case.json` are mandatory: a case without `case.json` is `not_run`.

### 6.2 Receipt fields to capture

`Owner`, `Version`, `Current`, `Profile`, `Versions[]`, `Shortcuts`, `UninstallKey`,
`InstallRoot` (`installer/InstallEngine.cs:12-14`), plus the resolved `stable_root`, `library_root`,
`workspace_root`, `environments_root` from `operon/installation.py`.

### 6.3 Log paths

| Producer | Path |
|---|---|
| Setup | `<setup log dir>/<yyyyMMddTHHmmss>-<id>/setup.log` (guard sample `20261209T170954-3a8afd27\setup.log`) |
| Desktop backend | `<PROFILE>/logs/desktop-<yyyyMMdd>.log` |
| Environment install | `<STABLE_ROOT>/logs/` and `GET /api/environments/{name}/log` |
| Remote | `~/.local/share/Operon/managed-v1/logs/` |

### 6.4 Exit codes and hashes

Installer exit codes: `0` installed, `1` failure, `2` usage (`installer/Program.cs`). Every run
records sha256 of the Setup exe, the payload zip, `SHA256SUMS.txt`, the receipt, `registry.json`
and `installation.json`. Stable-root hash manifests come from a sorted walker so that before/after
comparison is order-independent.

### 6.5 Screenshot rules (UI)

Full window at 100% scaling; the OS build visible in the title bar for matrix runs; file name
`<TC-ID>-<step>-<state>.png`. A screenshot without the matching `case.json` status is not
evidence.

## 7. Known gaps and what replaces them

| Gap | Why it cannot be automated yet | Replacement evidence |
|---|---|---|
| F5 library restore | route exists since the 6.0.0 installer work (`POST /api/v1/libraries/restore`); the case is `not_run` until a platform run proves DELETE → restore | platform run artifacts (API-P0-7 fixed) |
| F4 desktop half | F4 text is written in remote terms; the desktop `--force` path exists but stable-root survival was never asserted end-to-end | `blocked` until automation; a hash-manifest run may be attached as evidence but the case stays `blocked` |
| Installer GUI pages | no UI automation dependency in the repo (FlaUI/WinAppDriver absent) | `blocked`; screenshots plus an `Inspect.exe` control-tree dump may be attached, status stays `blocked` |
| Sandbox capsule, slot ABI, asset store | `operon/assets/` 已实现 M1；`operon/capsule/` 实现 M2；CF-1/CF-8/CF-9 由 assets/capsule 套件覆盖 | 6.0.0 已交付 |
| `environment.lock.json` generation lock | documented (`sandbox-capsule.md:175`) but not implemented; the implemented model is `.operon-install.lock` plus `operon-environment.json` | TC-102 asserts the implemented model; gap recorded for the M1 gate |
| macOS | no build pipeline in `installer/` | out of scope, stated in §1.2 |
| Authenticode signing | no signing step in `scripts/build_setup.py` or `scripts/package_release.py` | SmartScreen behaviour recorded manually; no case asserts a signature |
| `H§7.3` flakiness | `licai-srv` availability is outside CI control | recorded "unreachable + raw text" per `H§8.7`; never a green pass |
| `python3 -m operon.mcp_server` | entry point missing (no `__main__`) | TC-153 asserts the no-op as a known defect until fixed (API-P2-4) |
| `tests/test_resource_roots.py` import | fails without `PYTHONPATH=src` (API-P1-1) | PR tier runs it with `PYTHONPATH=src` and a TODO to fix `pytest.ini` |
| `tests/test_isolated_install.py` | `StudioProfile.profile_id` missing (API-P1-2) | excluded from the PR tier; listed as a pre-existing failure in the release report (`H§8.2`) |
| D-1 workspace location | owner decision pending | TC-072 pins the implemented contract; sibling layout marked blocked |
| Draft/tag mutation | tags were rewritten twice during the audit (REL-P0-1) | TC-193 records the tag target commit and refuses to certify a moved tag |

Gaps are not waivers: each row names the evidence standing in for the missing automated case, and
the release report must state the substitution verbatim.
