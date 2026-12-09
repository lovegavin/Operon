# Code-claims audit r8 — 2026-12-10

**Audited revision:** `fe33914b2` on `release/candidate`
**Audit type:** independent code-claims audit (documentation vs. implementation)
**Scope:** tracked installer/runtime code at `fe33914b2`. Untracked M1 workstream content (`operon/assets/`, `tests/test_assets_*.py`, `tests/fixtures/protocols/`) was deliberately excluded.
**Verdict:** **REJECT** — 0 P0, 5 P1, 8 P2.

PASS requires zero open P0 and zero open P1. Three r6 P1 findings (upgrade deletion, uninstall ordering, guard scripts) are still open, and two new release-status/current-state claims are false. The revision cannot be accepted as a documentation set that describes the current implementation.

The audited commit itself is docs-only: `git show --stat fe33914b2` shows 9 files under `docs/` (97 insertions, 67 deletions) and no code changes. Its parent is `e227660b8`. This matters for P1-4: a docs-only commit cannot have fixed the code-level P1s it claims to have fixed.

---

## 1. Method

- Read every cited doc at `fe33914b2` with `git show fe33914b2:<path>`; read code with `git show fe33914b2:<path> | nl -ba`.
- Resolved the real call graph for `Install`, `Uninstall`, `RemovePreviousInstallation`, `RemoveVersionTrees`, `CleanVersion`, `MigrateEnvironments`, and `RemoveLegacyApplicationFiles` in `installer/InstallEngine.cs`.
- Checked the actual route table in `operon/control_api.py` and `src/web/update_api.py`.
- Checked the real version declarations, the real `scripts/check_version_consistency.py`, and the presence/absence of the guard scripts and `tests/test_version_consistency.py`.
- Did not run the installer (Windows/WPF, destructive). Findings are from source inspection plus the existing guard/audit reports in `docs/coverage/`.
- The working tree contains later untracked M1 files and a later HEAD; none of those files are used as evidence for this revision.

---

## 2. P1 findings (release-blocking)

### P1-1 — Upgrade does **not** delete the replaced version tree; the docs say it does

**Docs**
- `docs/coverage/PRODUCT-TECH-REPORT-2026-12-10.md:69`: `versions/<ver>-<sha12>/ ... 升级成功并验证后删除被替换的旧树`.
- `docs/coverage/PRODUCT-TECH-REPORT-2026-12-10.md:88`: `成功后删除被替换的旧版本树（只保留当前版本；失败时才保留旧树回滚）`.
- `docs/design/sandbox-capsule.md:396-399`: `A successful upgrade deletes the replaced version tree after the post-switch verification window`.

The same product report contradicts those lines at `PRODUCT-TECH-REPORT-2026-12-10.md:217`, where “升级成功删旧树” is listed as M2.5 work that is still `red/planned`, and the capsule contradicts itself at `sandbox-capsule.md:400-402` (`M2.5 adds the post-success deletion`).

**Code at `fe33914b2`**
- `installer/InstallEngine.cs:588-589` states the actual behavior explicitly: `§5.5 keeps the previous version tree ... uninstall removes leftover trees, an upgrade never does.`
- `Install()` (`installer/InstallEngine.cs:380-594`) writes the new tree, migrates, promotes, points `current`, writes the receipt, and returns; it never calls `RemoveVersionTrees`.
- `RemoveVersionTrees` is called only at `installer/InstallEngine.cs:1293` and `installer/InstallEngine.cs:1333`, both inside `RemovePreviousInstallation` (`:1282-1340`).
- `RemovePreviousInstallation` is called only at `installer/InstallEngine.cs:858`, from `UninstallManagedOnly`, not from `Install`.
- `RemoveVersionTrees` itself (`installer/InstallEngine.cs:1545-1582`) deletes every stale tree except the `keep` argument; `IsStaleVersion` (`:1533-1543`) only preserves an exact named version. It is never reached after a successful upgrade.
- `PrepareReplacement` (`installer/InstallEngine.cs:341-371`) only disconnects/terminates processes; it does not delete the previous tree. `old` is set to `null` at `:419` after preparation.

**Impact:** a 6.0-to-6.0 upgrade retains every old `versions/` tree indefinitely. The documented cleanup, the “only current version remains” topology, and the M2.5 gate are all false for the audited revision.

**Required fix:** remove the current-tense deletion claims at `PRODUCT:69`, `PRODUCT:88`, and `CAPSULE:396-399`, or rewrite them as M2.5/red. The capsule must not say “successful upgrade deletes” while two lines later saying M2.5 adds that deletion.

---

### P1-2 — Uninstall runs `CleanVersion` **before** `MigrateEnvironments`; an error at the migrate step happens after code/shortcut/registry deletion

**Docs**
- `docs/coverage/PRODUCT-TECH-REPORT-2026-12-10.md:90`: `迁移环境必须在 CleanVersion 之前完成（InstallEngine.cs:818 vs :796），失败即中止，不出现“程序已删、数据迁移报错”的顺序错误`.
- `docs/design/sandbox-capsule.md:418-422`: `environments are migrated out before any version tree is cleaned (installer/InstallEngine.cs:818 must run before :796 ...)`.

The product report again lists “卸载顺序” as M2.5 at `PRODUCT:217`, contradicting `:90`.

**Code at `fe33914b2` (`installer/InstallEngine.cs`, `Uninstall`)**
1. `:796` `CleanVersion(versionPaths[i])` — deletes the version tree.
2. `:798` removes the autostart entry.
3. `:799-801` removes shortcuts.
4. `:802-808` removes the uninstall registry key.
5. `:808-817` deletes `Operon_Uninstall.exe`.
6. `:818` calls `MigrateEnvironments(root)`.
7. `:819` throws `环境迁移失败：旧版本环境尚未完整迁移到稳定目录，已中止卸载以保留原始数据。`
8. `:820` `RemoveRootExceptWorkspace(root)` is never reached on that failure.

Thus the error at `:819` does occur after the version tree, shortcuts, registry entry, and uninstaller have already been deleted. There is no transactional rollback of those deletions.

**Impact:** a failing environment migration leaves a partially uninstalled product (code/launchers gone, data present) exactly in the state the docs deny.

**Required fix:** mark the current order red and move the ordering fix to M2.5; remove the “no order error” sentence at `PRODUCT:90` and the present-tense `are migrated out` at `CAPSULE:421`.

---

### P1-3 — `scripts/guard_api.py`, `scripts/guard_release.py`, and `scripts/guard_adversarial.py` do not exist; the guard gate is unexecutable

**Docs**
- `docs/coverage/AUDIT-CLOSURE-2026-12-10.md:131-133`: `Guard scripts (scripts/guard_api.py, scripts/guard_release.py) still encode r1 expectations and cannot PASS until their target behaviors land ... their FAIL is truthful`.
- `docs/coverage/HANDOVER-2026-12-10.md:148`: the release gate requires `python scripts/guard_adversarial.py --report docs/coverage/guard-adversarial-2026-12-10.md` to PASS and `scripts/guard_release.py` to PASS.
- `docs/coverage/HANDOVER-2026-12-10.md:160`: lists `scripts/guard_api.py`, `scripts/guard_release.py` as available tools.
- `docs/coverage/HANDOVER-2026-12-10.md:158`: calls the guard reports evidence.

**Code/tree at `fe33914b2`**
- `git ls-tree fe33914b2 scripts` contains only `check_protocol_status.py` and `check_version_consistency.py`; there is no `guard_api.py`, `guard_release.py`, or `guard_adversarial.py`.
- There is no `tests/test_version_consistency.py` either.
- The existing reports are all REJECT, not PASS:
  - `docs/coverage/guard-adversarial-2026-12-10.md` records that the claimed 2026-12-10 guard files did not exist.
  - `docs/coverage/guard-api-2026-12-10.md` is REJECT (no 6.0.0 artifact, F5 not run, failing node IDs).
  - `docs/coverage/guard-release-2026-12-10.md` is REJECT (5.x upgrade FAIL, version manifest not validated).

**Impact:** the documented release gate cannot be run at this revision. The statement that the scripts “still encode r1 expectations” is impossible: the files are absent. No document may cite a guard PASS as evidence for `fe33914b2`; none does, but the gate and the tool list are false.

**Required fix:** remove the guard scripts from the tool list and gate, or record them as `missing/not_run`. The guard REJECT reports can remain as evidence of failure, not as a PASS gate.

---

### P1-4 — “r7 P0/P1 fixed by this commit” is false; `fe33914b2` is docs-only and the r7 test result is still REJECT

**Docs**
- `docs/coverage/PRODUCT-TECH-REPORT-2026-12-10.md:219`: `r7 的 P0/P1 已按本提交修复，待 r8 复审`.
- This is already inconsistent with `docs/coverage/AUDIT-CLOSURE-2026-12-10.md:143-146`, where the r7 code row is `待回填` and the r7 test row is `REJECT` with 1 P0 / 6 P1.

**Revision evidence**
- `git show --stat fe33914b2` lists only 9 documentation/protocol files, 97 insertions and 67 deletions; no `installer/`, `operon/`, or test changes.
- `git diff --stat fe33914b2^ fe33914b2 -- installer operon` is empty.
- The three code-level P1 defects above are unchanged at `fe33914b2`.

**Impact:** the report tells a release reader that the r7 blocking findings are closed when the audited tree still contains them. This is a false audit-closure status, not a documentation nuance.

**Required fix:** state that r7 remains open for code and test; only the documentation fixes in this commit are present. The r8 report (this file) is the re-check, and it is REJECT.

---

### P1-5 — “All code behavior is still the 5.13.x line” is false

**Docs**
- `docs/coverage/PRODUCT-TECH-REPORT-2026-12-10.md:215-216`: `installer/ 与 operon/ 自 f33d652 起未改（除测试/文档），所有代码行为仍是 5.13.x 线；本报告的架构章节描述的是 6.0.0 契约，不是今天的可执行能力。`

**Code at the baseline and at `fe33914b2`**
- The “unchanged since `f33d652`” half is true (`git diff --stat f33d652 fe33914b2 -- installer operon` is empty).
- The “all behavior is 5.13.x” half is false. `f33d652` already declares `version = "6.0.0"` in `pyproject.toml`.
- At `f33d652`/`fe33914b2`, `installer/InstallEngine.cs` already contains the 6.0 machinery: `InstallLease` (`:20-41`, used at `:386`), stable `versions/<ver>-<sha12>` (`:506`), `MigrateEnvironments` (`:499`), and the receipt/current switch (`:537`, `:582`).
- All four version declarations are 6.0.0: `pyproject.toml:7`, `frontend/package.json:5`, `desktop/OperonStudio.csproj:11`, `installer/OperonSetup.csproj:11`.

**Impact:** this sentence tells the reader that none of the 6.0 installer behavior exists, while the same report documents that behavior in detail (and while the code runs it). It is not rescued by the architecture/contract disclaimer; it is a claim about executable behavior.

**Required fix:** replace with a precise statement, e.g. “installer/operon source is unchanged since `f33d652`; the 6.0 installer core exists there, while assets/locks and M2.5 desktop work are absent.”

---

## 3. P2 findings (non-blocking, but must be corrected before the docs are trustworthy)

### P2-1 — `GET /api/v1/updates/check` is cited to the wrong file

- Doc: `docs/design/test-spec-desktop.md:372` (TC-DSK-220) cites `src/web/update_api.py:63-86`.
- Code: the actual route is `operon/control_api.py:1069-1076` (`@app.get('/api/v1/updates/check')`). `src/web/update_api.py:63-86` is `/api/updates/state` (`:63-73`) and `/api/updates/apply` (`:75-86`), a different API surface.
- The route exists; only the citation is wrong. This matters for a test spec that claims to assert a platform API.

### P2-2 — TC-DSK-023 and TC-DSK-222 disagree about whether the old tree remains

- `docs/design/test-spec-desktop.md:160` (TC-DSK-023): after success exactly one version tree remains and the old launcher is not installed.
- `docs/design/test-spec-desktop.md:374` (TC-DSK-222): the replaced tree is still listed until GC and the old tree is runnable.
- Code: `installer/InstallEngine.cs:588-589` says upgrades never delete old trees, so both test expectations cannot describe the same success path. One of the two must be marked red/removed or rewritten against the actual M2.5 contract.

### P2-3 — `data/installation.json` is labeled “receipt (locator)”, but it is only the receipt

- Doc: `docs/coverage/PRODUCT-TECH-REPORT-2026-12-10.md:73` labels `data/installation.json` as `安装回执（locator）`.
- Code: `installer/InstallEngine.cs:97` makes `data/installation.json` the receipt path; `installer/InstallEngine.cs:99` makes the locator `<root>/operon-install.json`; the locator write is at `:456-462`, the receipt write at `:579-582`.
- Conflating the two hides the M2.5 workspace-locator change: the locator, not the receipt, is the file that currently lacks `workspace` (`:456-458`).

### P2-4 — Capability registry and interpreter assets are described in the present tense but do not exist

- Docs: `docs/coverage/PRODUCT-TECH-REPORT-2026-12-10.md:54-55` says the `operon/capabilities/index.json` registry and four adapters exist and enforce parity; `:108-109` says the interpreter no longer uses `uv`/network and resolves `operon/assets/interpreter.py`.
- Code/tree: `git ls-tree -r fe33914b2 operon` has no `capabilities/`, `assets/`, or `interpreter.py`; `HANDOVER:200` itself records that assets are absent. The §12 architecture disclaimer at `PRODUCT:216` mitigates but does not make the present-tense statements true.

### P2-5 — `operon/sandbox_runtime.py` is listed for cleanup but does not exist

- Docs: `docs/coverage/HANDOVER-2026-12-10.md:161` and `:196` list `operon/sandbox_runtime.py` as a file whose old `sandbox.json` code must be cleaned up.
- Code/tree: `git ls-tree -r fe33914b2 operon` contains no `sandbox_runtime.py`. This is a stale path, not a cleanup target.

### P2-6 — `--keep-data` / `--purge-data` **do** exist as CLI flags; the handover says they do not

- Doc: `docs/coverage/HANDOVER-2026-12-10.md:200`: `--keep-data/--purge-data 无 CLI 参数`.
- Code: `installer/Program.cs:22` documents `--keep-data|--purge-data`; `:47` parses flags; `:65-67` sets `PurgeData = flags.Contains("--purge-data")`; `:116` passes it to `engine.Uninstall(...)`. The flags are real. (Default is keep; `--keep-data` is accepted but redundant.)

### P2-7 — Handover still carries the r4/r5 audit table and a glued `## 10` heading

- `docs/coverage/HANDOVER-2026-12-10.md:176-186` lists r4/r5 rows (including “本 commit 修” for old rounds) rather than the r7 ledger, and `:186` ends with `r3/r4/r5 矩阵见其 §10。## 10. 下一步（新对话从这里开始）` — the section heading is glued to the previous sentence.
- `docs/coverage/AUDIT-CLOSURE-2026-12-10.md:143-146` is the current ledger. This is a formatting/staleness defect, but it reinforces P1-4 by making the current status hard to read.

### P2-8 — “Two guard reports” vs. three guard reports

- Doc: `docs/coverage/HANDOVER-2026-12-10.md:158` says evidence includes `两份 guard`.
- `docs/coverage/` contains `guard-adversarial-2026-12-10.md`, `guard-api-2026-12-10.md`, and `guard-release-2026-12-10.md` (three). If the sentence means only api+release, it should say so; the adversarial report is separately listed as REJECT at `:184`.

---

## 4. Verification of the ten requested items

| # | Question | Result | Evidence |
| --- | --- | --- | --- |
| 1 | Does a successful upgrade delete the replaced tree? | **NO — false doc claim** | `InstallEngine.cs:588-589`; `RemoveVersionTrees` only `:1293`/`:1333`; `RemovePreviousInstallation` only caller `:858`; `Install` `:380-594` never deletes. Docs `PRODUCT:69,88`, `CAPSULE:396-399`. **P1-1** |
| 2 | Is `MigrateEnvironments` before `CleanVersion`? Does the migrate error occur after code/shortcut/registry deletion? | **NO / YES — false doc claim** | Order `:796` → `:798` → `:799-801` → `:802-808` → `:808-817` → `:818` → `:819`. Docs `PRODUCT:90`, `CAPSULE:418-422`. **P1-2** |
| 3 | Do the guard scripts exist? Can a guard PASS be cited? | **NO — all three absent; existing reports REJECT** | `git ls-tree fe33914b2 scripts` only version/protocol checks. `AC:131-133`, `HANDOVER:148,160` claim them. **P1-3** |
| 4 | Is today’s stock 5.12.67 upgrade still destructive? Do docs say red and assign M2.5? | **YES — docs are correct on this point** | `PRODUCT:98` (destructive, F2b red), `PRODUCT:202/217` (M2.5), `HANDOVER:108,139,150`, `test-spec-desktop.md:195`. Code: stock path `MigrateLibrary` `:985-1050` writes `.migration-complete` when there is no `versions/`, then `RemoveLegacyApplicationFiles` `:1584-1606` deletes old root app/library files at `:590-592` after receipt commit; no rollback of the 5.x tree. |
| 5 | Does any doc still put F4/F6 in 6.0.1? | **NO — corrected to 6.1.0** | `PRODUCT:204` explicitly “F4/F6 不在 6.0.x 门禁（6.1.0 前必须记录 red）”; `:207-208`, `HANDOVER:62,110,139,147`, `CAPSULE:571-573`, `test-spec-desktop.md:511,519` all say 6.1.0. r6 P1-5 closed. |
| 6 | Does `--embed-sdk` still exist in product text? | **NO — D14 deletion is stated, no offer remains** | `PRODUCT:155`, `HANDOVER:61`, `CAPSULE:608,643`. No product text offers the flag. r6 P1-6 closed. |
| 7 | Single-instance / lease / topology: is code claimed as implemented? | **PASS — docs describe M2.5 as future; code has only per-root/per-profile mutexes** | Current: `InstallLease` `InstallEngine.cs:20-41` used at `:386,:475,:775,:841,:1691`; desktop per-profile mutex `desktop/Program.cs:67-77`. No host-wide lease; multiple app roots/profiles can run. Docs: `CAPSULE:400-409` “M2.5 adds ... single-instance lease”; `HANDOVER:139` TC-DSK-075/076 M2.5. No false “implemented” claim found. |
| 8 | What do version-consistency checks actually validate? Is 6.0.0 real? | **6.0.0 is real; script checks four artifacts only; no `tests/test_version_consistency.py`** | `scripts/check_version_consistency.py:54-66` checks `pyproject.toml`, `frontend/package.json`, `desktop/OperonStudio.csproj`, `installer/OperonSetup.csproj` (+ optional `--manifest`). It does **not** check protocol values, slot sets, or N/N-1. Test file absent. Version files: `pyproject.toml:7`, `frontend/package.json:5`, `desktop/OperonStudio.csproj:11`, `installer/OperonSetup.csproj:11` = 6.0.0. `CAPSULE:556-557` / `HANDOVER:106` describe extra coverage as an M1 gate plan, not current behavior. |
| 9 | CLI flags, restore route, updates/check route | **Flags exist; restore absent (405); updates/check present** | Flags `installer/Program.cs:22,47,65-67,116`. No `POST /api/v1/libraries/restore` in `control_api.py` (libraries routes `:265-282`), so 405. `GET /api/v1/updates/check` at `control_api.py:1069-1076`. Doc error: `HANDOVER:200` says no CLI flags (**P2-6**); test-spec route citation wrong (**P2-1**). |
| 10 | Any other contradicted claim? | See P1/P2 sections | P1-4 audit closure, P1-5 5.13.x, P2-3 receipt/locator, P2-4 capabilities, P2-5 `sandbox_runtime.py`, P2-7 stale table, P2-8 guard count. |

---

## 5. Re-check of `audit-code-r6-2026-12-10.md`

### 5.1 Open P1s from r6 (6)

| r6 ID | r6 finding | Status at `fe33914b2` | Evidence |
| --- | --- | --- | --- |
| P1-1 | Upgrade never prunes versions; docs promise deletion | **OPEN** | `InstallEngine.cs:588-589`, `:1293/:1333`, `:858`, `:380-594`; `PRODUCT:69,88`; `CAPSULE:396-399`. Now P1-1 above. |
| P1-2 | Uninstall order is `CleanVersion` before `MigrateEnvironments` | **OPEN** | `InstallEngine.cs:796` vs `:818`; `PRODUCT:90`; `CAPSULE:418-422`. Now P1-2 above. |
| P1-3 | Guard scripts absent; docs/gate treat them as present | **OPEN** | No `scripts/guard_*.py`; `AC:131-133`, `HANDOVER:148,160`; guard reports REJECT. Now P1-3 above. |
| P1-4 | “F2b red already fixed” false | **CLOSED** | `PRODUCT:98`, `HANDOVER:150`, `test-spec-desktop.md:195` now say destructive/red; code stock path above deletes legacy root after marker. Correct red. |
| P1-5 | F4/F6 assigned to 6.0.1 | **CLOSED** | All current refs are 6.1.0 (`PRODUCT:204,207-208`; `HANDOVER:62,110,139,147`; `CAPSULE:571-573`; `test-spec:511,519`). |
| P1-6 | Product text still offers `--embed-sdk` | **CLOSED** | No current offer; `PRODUCT:155`, `HANDOVER:61`, `CAPSULE:608,643` only say D14 deleted it. |

**P1 totals:** 3 open, 3 closed.

### 5.2 Open P2s from r6 (11)

| r6 ID | r6 finding | Status at `fe33914b2` | Evidence |
| --- | --- | --- | --- |
| P2-1 | Stale audit status | **OPEN** | `PRODUCT:219` says r7 P0/P1 fixed; `AC:143-146` says code r7 `待回填`, test r7 REJECT. See P1-4. |
| P2-2 | Wrong red-test names | **CLOSED** | `HANDOVER:137` now cites `tests/test_stable_roots.py:83`; that test is red at `:83`, sibling-locator test red at `:95`, outside-rejection green at `:111`. |
| P2-3 | Ledger incomplete / heading glued | **OPEN** | `HANDOVER:176-186` still shows r4/r5 rows and `§10.## 10`; `AC:143-146` has the r7 rows but r7 reports are absent. |
| P2-4 | Receipt vs. locator naming | **OPEN** | `PRODUCT:73` calls `data/installation.json` the locator; code `InstallEngine.cs:97` (receipt) vs `:99` (locator `operon-install.json`). |
| P2-5 | Wrong digest count | **CLOSED** | `PRODUCT:121-124` now says five capsule digests and explicitly excludes `sdk_sha256`; correct. |
| P2-6 | Sandbox row count 104 vs 107 | **CLOSED** | `PRODUCT:185-186` now says 107 (90 base + 17 matrix) and test-spec is 107 rows. (The trailing “另含 17 行” is redundant, but the count is right.) |
| P2-7 | Capabilities/interpreter present tense while absent | **OPEN** | `PRODUCT:54-55,108-109`; no `operon/capabilities`, `operon/assets`, `interpreter.py` at rev. |
| P2-8 | `operon/sandbox_runtime.py` phantom | **OPEN** | `HANDOVER:161,196`; file absent. |
| P2-9 | Guard review count | **OPEN** | `HANDOVER:158` says two guard reports; three exist (adversarial/api/release). Minor wording. |
| P2-10 | Approval timestamp later than commit | **CLOSED** | `docs/design/protocols/APPROVAL-2.4.json:18` = `2026-12-10T05:10:54+08:00`, commit `fe33914b2` = `05:11:21+08:00`; approval precedes commit. |
| P2-11 | Phantom CLI gap (`--keep-data`/`--purge-data`) | **OPEN** | `HANDOVER:200`; actual flags `Program.cs:22,47,65-67,116`. |

**P2 totals:** 7 open, 4 closed.

---

## 6. Protocol / internal consistency

- `docs/design/protocols/APPROVAL-2.4.json:18` records approval at `05:10:54`, before the commit at `05:11:21`; the approval is not post-dated.
- `scripts/check_protocol_status.py:31-99` checks the design hash, the five protocol-file hashes, the 2.4 `PROTOCOL-STATUS` row, the approval fields/decision, and `freeze.json`; it does **not** validate code behavior or signatures. `PRODUCT:58` correctly says it only compares hashes and that signing is manual.
- The five-protocol 2.4 freeze is internally consistent as a hash set. However, `check_version_consistency.py:54-66` does not touch protocol values or slot sets; the claims in `CAPSULE:556-557` and `HANDOVER:106` are M1 gate plans, not current checks. There is no `tests/test_version_consistency.py` at this revision.
- No tracked code at `fe33914b2` implements the capsule/receipt/slot/remote/asset protocols: `operon/assets/`, `operon/capabilities/`, and the M1 fixtures are absent. Documentation that presents them as M1 future work is consistent; documentation that presents them as current (P2-4) is not.
- The M2.5 topology rules are described as future and are consistent with the current code, which has only per-root installer leases and a per-profile desktop mutex, not a host-wide lease.

---

## 7. Acceptance check

| Gate | Result |
| --- | --- |
| Open P0 | 0 |
| Open P1 | **5** (P1-1 … P1-5) |
| Open P2 | 8 |
| PASS condition (zero open P0/P1) | **FAIL** |
| Verdict | **REJECT** |

The r8 documentation set cannot pass while the upgrade-deletion, uninstall-ordering, guard-script, closure-status, and 5.13.x claims remain false. The F2b/F4/F6/embed-sdk items that r6 flagged are correctly fixed and should stay as they are.

---

## 8. Minimal correction set for r9

1. **P1-1:** delete/rewrite `PRODUCT:69`, `PRODUCT:88`, `CAPSULE:396-399` as M2.5/red; keep `PRODUCT:217`.
2. **P1-2:** delete/rewrite `PRODUCT:90`, `CAPSULE:418-422`; state that today `CleanVersion` is before `MigrateEnvironments` and the failure is post-deletion.
3. **P1-3:** remove guard scripts from `HANDOVER:148,160` and `AC:131-133`; record `missing/not_run`, or add the scripts in a code commit and re-audit.
4. **P1-4:** change `PRODUCT:219` to “r7 code/test still open; this commit only fixes documentation”; keep `AC:143-146` as the ledger.
5. **P1-5:** replace `PRODUCT:215-216` “all behavior 5.13.x” with the precise unchanged-source statement; 6.0 installer behavior exists at `f33d652`.
6. **P2s:** correct the update-check citation (`test-spec:372`), resolve TC-023 vs TC-222, fix receipt/locator wording (`PRODUCT:73`), remove the phantom `sandbox_runtime.py` references (`HANDOVER:161,196`), correct the CLI gap (`HANDOVER:200`), refresh the `HANDOVER` audit table/heading, and fix the two-vs-three guard count.

---

## 9. Evidence commands

```text
git show --stat fe33914b2
git show fe33914b2:installer/InstallEngine.cs | nl -ba
git show fe33914b2:installer/Program.cs | nl -ba
git show fe33914b2:operon/control_api.py | nl -ba
git show fe33914b2:operon/installation.py | nl -ba
git show fe33914b2:scripts/check_version_consistency.py | nl -ba
git ls-tree -r --name-only fe33914b2 -- scripts tests operon
git diff --stat f33d652 fe33914b2 -- installer operon
git show f33d652:pyproject.toml
```

**Limitations:** this is a source/claims audit, not a runtime install test; the installer is Windows/WPF and was not executed. The untracked M1 worktree (`operon/assets/`, `tests/test_assets_*.py`, `tests/fixtures/protocols/`) is outside the audited revision and was excluded. No repository file was modified; this report is the only write.
