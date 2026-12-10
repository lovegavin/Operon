# Code audit — HANDOVER-2026-12-10 claim verification

- Date: 2026-12-10
- Repository: `/home/gavin/Operon`, branch `release/candidate`, HEAD `629cc29d9` ("Clarify workspace and sandbox boundaries")
- Auditor: audit-code (read-only; this file is the only write)
- Scope: `docs/coverage/HANDOVER-2026-12-10.md` §3–§6 claims against code, repo state, installer upgrade/uninstall path, environment locking, M1–M4 P0 risks.

## Verdict: REJECT

One P0 plan blocker (workspace migration is aimed at a field the runtime never reads and at a layout the resolver rejects), seven P1 claim/evidence errors, and six P2 precision issues. The architecture is not disproven, but §4's "completed, reusable as evidence" list cannot be trusted as written.

## 1. Claim check

| # | Handover claim | Result | Evidence |
|---|---|---|---|
| 1 | §4.1:36 installer work cites `install_files.py` | **FALSE** | No such file: `git ls-files` has no `install_files`; the real file is `installer/InstallFiles.cs` (`PromoteStage` at `installer/InstallFiles.cs:179`). |
| 2 | §4.1:36 cited commits exist | TRUE | `git cat-file -t` returns `commit` for `0f763392e`, `adf1f9d30`, `ec376da97`, `6bb89ac07`. |
| 3 | §4.1:37 environment commits | **FALSE attribution** | `e8b060700` = "Require agent or desktop authorization on v1 mutation routes" (`src/web/environment_api.py`, `nodes_api.py`, `update_api.py`); `c7b92047a` = "Expose the active installation and reject empty installer paths" (`src/web/api.py`, `update_api.py`). Neither is interpreter/environment work. |
| 4 | §4.1:37 `EnvironmentStore` generation lock | **PARTIAL** | Locks exist at `operon/environment_store/service.py:40` (`locks/store.lock`), `:122` (`<requirement>.prepare.lock`), `operon/environment_store/packages.py:79` (`<generation>.packages.lock`); but it is not the interpreter model and not the single model (P1-3). |
| 5 | §4.1:34 `installer/InstallEngine.cs:468` sets workspace to `data/workspace` | TRUE literally | `installer/InstallEngine.cs:466-469` writes `workspace = "data/workspace"` into the per-version `.operon-install.json`; the runtime does not read it (P0-1). |
| 6 | §4.1:34 `operon/installation.py:299-325` rejects workspace outside root | TRUE | `operon/installation.py:317-318`: `if candidate == base or not candidate.is_relative_to(base): raise ValueError('Installation workspace must be inside the installation root; rerun Operon Setup.')`. |
| 7 | §4.3:45 `POST /api/v1/libraries/restore` absent (405) | TRUE (static) | Only `operon/control_api.py:265` GET `/api/v1/libraries`, `:271` POST `/api/v1/libraries/install`, `:282` DELETE `/api/v1/libraries/{name}`; `grep -rn "libraries/restore" operon src tests` is empty. 405 follows from the DELETE path template matching with a wrong method; not exercised at runtime. |
| 8 | §4.3:45 `tests/test_archive_extraction.py:38-45` asserts the opposite of conflicting-member rejection | TRUE | `tests/test_archive_extraction.py:38` `def test_a_conflicting_zip_member_overwrites_the_earlier_one`; `:45` asserts `... == '{"second": true}'`. |
| 9 | §4.3:45 missing pools/version/capsule/SDK-slice/capability/protocol fixtures | TRUE | No `operon/pools/`, `operon/version.py`, `operon/capsule/`, `scripts/build_sdk_slice.py`, `tests/fixtures/protocols/`, capability registry. Nuances: `operon/pool_service.py` exists; `EnvironmentStore` has leases/receipts; a static `/api/v1/capabilities` exists (P2). |
| 10 | §4.2:41-43 working-tree list | **PARTIAL** | `git status --porcelain`: one `M docs/design/sandbox-capsule.md` (568 insertions, 254 deletions) plus 17 untracked entries. The list omits the handover itself and the three sibling reports `docs/coverage/audit-{doc,plan,test}-2026-12-10.md`. |
| 11 | §3:29 specs are "519 lines / 92 cases" and "663 lines / 90 cases + 17-line attack matrix" | **FALSE** | Current: `docs/design/test-spec-desktop.md` 541 lines, 40 `### ` case groups, 20 `TC-` tokens (18 unique); `docs/design/test-spec-sandbox.md` 680 lines, 49 groups, 424 `SBX-` tokens (125 unique). No 17-line attack-matrix section exists. |
| 12 | §6:76 desktop §3.21 `TC-210…213` | TRUE content | `docs/design/test-spec-desktop.md:343` §3.21; cases are `TC-DSK-210…213` at :349-355 (shorthand imprecise). |
| 13 | §6:82 sandbox §3.21 `SBX-100…112` | **FALSE** | `docs/design/test-spec-sandbox.md:342` §3.21 defines only `SBX-100`, `SBX-101`, `SBX-110`, `SBX-111`, `SBX-112` (:353-357); `SBX-102…109` do not exist. |
| 14 | §4.1:35 E2E evidence at `D:\operon-evidence\6.0.0\` | PRESENT, historical | `/mnt/d/operon-evidence/6.0.0/EVIDENCE.md`: fresh-install PASS dated 2026-12-09, HEAD `a972643b` (+ later commits), not current `629cc29d9`. |
| 15 | §8:100 stale refs `installer/CLI.cs`, `scripts/verify_remote_release.py` | TRUE absent | `installer/` has `Program.cs`; `scripts/` has `verify_published_assets.py` and `release_gate.py`. Handover already flags these as cleanup, so this is a known defect, not a new discovery. |

## 2. P0 — blocking

**P0-1. The workspace migration recipe targets an unread field, and the resolver rejects its destination.**
- `installer/InstallEngine.cs:456-464` writes the locator `operon-install.json` and states in-code: "The workspace is derived from the stable root, so it is deliberately absent here."
- `installer/InstallEngine.cs:466-469` writes `workspace = "data/workspace"` only into the per-version `.operon-install.json`.
- `operon/installation.py:213-228` (`_record_paths`) merges only `<stable>/installation.json`, `<layout>/installation.json`, `<root>/installation.json`, and `_identity_locator` — which looks for `operon-install.json`, not the dot-prefixed version marker; `_record` at `:231-243`.
- `operon/installation.py:299-325`: with no `workspace` key it returns `<stable>/workspace` (`:323`); with a sibling path it raises at `:317-318`.
- Evidence install `/mnt/d/operon-evidence/6.0.0/App2/data/installation.json` has no `workspace` key; `App2/operon-install.json` has none either; `App2/data/workspace` is the live workspace.
- Consequence: M1 §5:54 ("现 `installer/InstallEngine.cs:468` 为 `data/workspace`，必须改并迁移") no-ops if only line 468 changes. Python still returns `<APP_ROOT>/data/workspace` (recreated empty), so the app silently starts on a fresh workspace and jobs/settings/capsules appear lost. If the installer instead writes a sibling `workspace` into the receipt, `installation.py:317-318` raises and the app refuses to start.
- Fix: make `workspace` an explicit field of `<stable>/installation.json` (or add the version marker to `_record_paths`), relax `installation.py:317-318` to accept `APP_ROOT.parent/workspace`, and add forward+reverse migration with rollback before any move (TC-072).

## 3. P1

1. **§4.1:36 cites `install_files.py`, which does not exist.** Fix: cite `installer/InstallFiles.cs` (`PromoteStage` at `:179`) and keep the commit list.
2. **§4.1:37 misattributes `e8b060700` and `c7b92047a` to interpreter/environment work.** Fix: move `e8b060700` to the auth/guard evidence set and `c7b92047a` to installation-visibility evidence; list the actual environment commits.
3. **§4.1:37 calls `EnvironmentStore` the generation lock, implying one model; code has three scopes and two environment models.** `operon/environment_store/service.py:40` store lock, `:122` prepare lock, `operon/environment_store/packages.py:79` packages lock; consumers are `operon/plan_binding_options.py:33`, `operon/plan_export_service.py:46`, `operon/pool_service.py:581`, not interpreter installation. Interpreters use `operon/environments.py` (`operon/application.py:176`, `operon/dependencies.py:93`, `operon/env_worker.py:206`), and remote provisioning uses `flock <managed>/environment.lock` at `operon/remote/provision.py:695`; no `environment.lock.json` exists, while §5:53 still plans it as the single model. Fix: reword §4.1 as "generation store + locks exist; interpreter lock unification is M1 work" and add a legacy-adapter inventory.
4. **§3:29 spec statistics are stale and the case counts are unreproducible.** Fix: regenerate the counts from the files (541/680 lines; 40/49 case headings; 18/125 unique IDs) and delete the "17-line attack matrix" claim.
5. **§6:82 overstates sandbox §3.21 coverage as `SBX-100…112` when only five IDs exist.** Fix: enumerate `SBX-100/101/110/111/112` or add `SBX-102…109` to the spec.
6. **Legacy uninstall is not resumable: `CleanVersion` runs before `MigrateEnvironments`.** `installer/InstallEngine.cs:796` cleans every version tree, then `:818` migrates environments; on failure `:819` claims "已中止卸载以保留原始数据", but version code, shortcuts, registration and `Operon_Uninstall.exe` were already removed (`:796-817`), so the install cannot recover (environment trees survive because `CleanVersion` deletes only manifest-listed, hash-matching files, `:1693-1706`). Fix: migrate environments before `CleanVersion` and make the failure path resume-safe.
7. **§4.2:41-43 omits four untracked files and §3:5 undercounts audit reports.** Fix: add `docs/coverage/HANDOVER-2026-12-10.md` and `docs/coverage/audit-{doc,plan,test}-2026-12-10.md` (17 `??` total) and say six `arch-review-*` reports (v1 + v21), not three.

## 4. P2

1. **§4.3:45 "no receipt/lease code" is false if read globally.** `EnvironmentStore` implements non-expiring generation leases (`acquire`, `spawning`, `release_unstarted`, `operon/environment_store/service.py:213-240`) and `EnvironmentBinding.verification_receipt` (`:99-103`). Fix: scope the statement to capsule receipt/anchor/lease.
2. **§4.3:45 "no capability registry" ignores the static endpoint.** `operon/control_api.py:135-146` serves `GET /api/v1/capabilities` with a hard-coded feature list. Fix: say "no platform capability registry".
3. **§4.3:45 "no `operon/pools/`" is true but easily misread.** `operon/pool_service.py` exists (uses `EnvironmentStore` at `:568`, `:581`, `:591`, `:627`) and `docs/design/test-spec-sandbox.md:76-77` names it. Fix: say "no asset-pool package; the compute scheduler is out of scope".
4. **§4.1:35 evidence provenance.** The E2E bundle is 2026-12-09 at HEAD `a972643b`; record it as historical and not acceptance for `629cc29d9`.
5. **§5:64 "旧版本树保留" is ambiguous and false for uninstall.** Upgrades keep old trees (`installer/InstallEngine.cs:577-579`), but uninstall deletes every version tree through `RemoveRootExceptWorkspace` (`installer/InstallEngine.cs:915-936`, called at `:820` and `:853`). Fix: split "upgrade retains / uninstall removes" explicitly.
6. **`docs/design/sandbox-capsule.md:59` states `operon/version.py` exists in the present tense.** The file is absent. Fix: mark it as an M1 target.

## 5. Answers to the numbered questions

**Repo state (Q2).** Branch `release/candidate`; one modified tracked file, `docs/design/sandbox-capsule.md` (568 insertions / 254 deletions); 17 untracked entries: the handover, six `arch-review-*`, three `audit-*`, three `guard-*`, `docs/design/protocols/` (five files), `docs/design/sandbox-capsule.zh-CN.md`, and the two test specs. Stale design paths: `operon/version.py` (`docs/design/sandbox-capsule.md:59`), `operon/pools/*` (`:267`), `anchor.json`/`lease.json` (`:122`, `:130`, `:136`), `/api/v1/pools/init` and the pool/workspace layout (`docs/design/test-spec-sandbox.md:353-357`); `scripts/build_sdk_slice.py` is also absent.

**Installer upgrade path (Q3).** Yes. `installer/InstallEngine.cs:495` `MigrateLibrary`, `:497` `MigrateWorkspace`, `:499` `MigrateEnvironments` run before promote at `:535`; migration failure throws before the new tree becomes current (`:496-500`) and the catch at `:596-650` restores locator/current/workspace. Old trees are kept by design (`:577-579`). Uninstall defaults to keep-data: `installer/Program.cs:67` sets `PurgeData` only when the purge flag is present; `installer/InstallEngine.cs:824-833` deletes `DataRoot` only when purging and logs "Uninstall root cleaned; data preserved."; `RemoveRootExceptWorkspace` (`:915-936`) retains `workspace`, `environments`, `data`. Caveat: P1-6 above for the legacy uninstall ordering.

**Environment lock (Q4).** `EnvironmentStore` exists and is crash-recoverable, but the "generation lock" is not a single lock and not the single model: store lock `operon/environment_store/service.py:40`, prepare lock `:122`, packages lock `operon/environment_store/packages.py:79`; the installed-interpreter path still runs through `operon/environments.py` (851 lines; imported by `operon/application.py:176`, `operon/dependencies.py:93`, `operon/env_worker.py:206`), and remote environments use `flock .../environment.lock` (`operon/remote/provision.py:695`). M1's `environment.lock.json` unification is unstarted.

**P0 risk in the plan (Q5).** Workspace relocation (P0-1) is the only code-contradicted blocker. Pool deletion is not contradicted today (no pool code exists); slot compatibility is safe on upgrade because old trees are retained (`:577-579`), but uninstall and `RemovePreviousInstallation` delete trees, so the §5:64 retention sentence must be scoped per operation.

## 6. Method and limits

Static inspection of the working tree at `629cc29d9` plus read-only inspection of the Windows evidence bundle under `/mnt/d/operon-evidence/6.0.0/`. No server was started, so the 405 is inferred from the FastAPI route table rather than observed; no Windows E2E was re-run; the archive test was read, not executed. Findings 1–9 and 12–15 of the claim table are direct file/commit checks; P1-6 and P2 items were found while validating the upgrade claims.
