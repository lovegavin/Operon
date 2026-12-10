# Code audit r6 — documentation vs. current tree

- Audited revision: `1addbc5fc69de401be649ea1f0d8c2104d007a6d` ("Close r5 audit
  findings on handover, protocols and specs", 2026-12-10T04:35:46+08:00).
  Parents: `f1c1f5cf8`, `a21fe45e2`. `git show --stat HEAD` touches 11 files,
  all under `docs/` and `docs/design/protocols/`; no code, test or installer
  change.
- Scope: every factual claim in `docs/coverage/HANDOVER-2026-12-10.md`,
  `docs/coverage/PRODUCT-TECH-REPORT-2026-12-10.md`,
  `docs/coverage/AUDIT-CLOSURE-2026-12-10.md`, `docs/design/sandbox-capsule*.md`,
  `docs/design/test-spec-*.md` and `docs/design/protocols/APPROVAL-2.4.json`
  that can be checked against this tree: install/upgrade/uninstall semantics,
  reference artifacts, routes/capabilities, test and gate evidence, and stale
  status/count claims. Design taste is out of scope.
- Method: file:line inspection, `git ls-files`/`git log`, pytest at HEAD,
  `scripts/check_protocol_status.py`, `scripts/check_version_consistency.py`,
  and a mounted-FastAPI reproduction for the restore route. Presence is judged
  against commit `1addbc5fc` via `git ls-files`, not the live worktree: the
  worktree also contains untracked `operon/assets/` and `tests/test_assets_*.py`
  from concurrent work, which are excluded. The untracked peer audits in
  `docs/coverage/` were not used as evidence.
- **Verdict: REJECT — 0 P0, 6 P1 open, 11 P2 open.** PASS requires zero P0 and
  zero open P1. The 6.0.0 protocol freeze itself is sound: all six frozen
  protocol hashes, the approval record and the version are consistent.

## 1. P1 findings (open — block PASS)

### P1-1 Upgrade never prunes version trees; "keep the latest two" is false

- Claim: `docs/coverage/PRODUCT-TECH-REPORT-2026-12-10.md:88` — "成功后才清理
  旧版本树（保留 versions 中最新两代）" (after success, old version trees are
  cleaned, keeping the newest two generations).
- Reality: an upgrade never calls `RemoveVersionTrees`. The comment says so:
  `installer/InstallEngine.cs:588-589` "§5.5 keeps the previous version tree
  until the new version proves it can start; uninstall removes leftover trees,
  an upgrade never does." `RemoveVersionTrees` is reached only from uninstall
  paths (`:1293`, `:1333`), and `IsStaleVersion(item, keep)` (`:1585-1606`)
  deletes every tree not equal to `keep`, not "the newest two".
- Proof:
  ```
  nl -ba installer/InstallEngine.cs | sed -n '575,595p'
  grep -n "RemoveVersionTrees\|IsStaleVersion\|最新两代" installer/InstallEngine.cs
  ```
- Classification: doc bug. Fix: replace the sentence with "upgrade retains the
  previous version trees; uninstall/purge removes them" (or mark retention as
  planned with its milestone if two-generation retention is actually wanted).

### P1-2 Uninstall deletes code/shortcuts/uninstaller before environment migration

- Claim: `PRODUCT-TECH-REPORT-2026-12-10.md:90` — migration must complete
  before `CleanVersion` (`InstallEngine.cs:818 vs :796`), failure aborts with no
  "program already deleted, migration error" state.
- Reality: the order is `CleanVersion` at `:796`, autostart at `:798`,
  shortcuts `:799-801`, registry `:802-808`, uninstaller `:808-817`, then
  `MigrateEnvironments` at `:818`, whose failure throws at `:819` ("环境迁移
  失败…已中止卸载以保留原始数据") before `RemoveRootExceptWorkspace` `:820`.
  The stated safe ordering does not exist. The handover itself lists the fix as
  M2.5 work (`HANDOVER-2026-12-10.md:100`, `:191`).
- Proof:
  ```
  nl -ba installer/InstallEngine.cs | sed -n '790,826p'
  ```
- Classification: doc bug now; the reordering is planned-work (M2.5) and must
  be marked planned, not described as current behavior.

### P1-3 Gate claims three guard scripts that do not exist in the tree

- Claim: `HANDOVER-2026-12-10.md:139` requires
  `python scripts/guard_adversarial.py --report` and
  `scripts/guard_release.py` to pass; `:151` lists `scripts/guard_api.py` and
  `scripts/guard_release.py` as tooling; `AUDIT-CLOSURE-2026-12-10.md:131` says
  "Guard scripts (`scripts/guard_api.py`, `scripts/guard_release.py`) still
  encode r1 expectations".
- Reality: none of `scripts/guard_api.py`, `scripts/guard_release.py`,
  `scripts/guard_adversarial.py` exists on disk or in git. The only guard
  artifacts are review reports (`docs/coverage/guard-api-*.md`,
  `guard-release-*.md`, `guard-adversarial-*.md`).
- Proof:
  ```
  git ls-files | grep -E 'scripts/guard_'    # empty
  ls scripts/guard_* 2>&1                    # No such file
  git ls-files docs/coverage | grep guard    # reports only
  ```
- Classification: doc/evidence bug plus missing planned work. Fix: either add
  the scripts (with a milestone) or rewrite the gate to point at the review
  reports and state explicitly that no automated guard script exists yet.
  Do not claim a PASS for commands that cannot run.

### P1-4 "F2b 红例已修" is contradicted by the product report and test spec

- Claim: `HANDOVER-2026-12-10.md:141` — install/upgrade/uninstall scenarios
  were run on this machine and stock 5.12.67, "F2b 红例已修" (the F2b red case
  is fixed).
- Reality: `PRODUCT-TECH-REPORT-2026-12-10.md:98` says upgrading a 5.12.67 tree
  is still destructive (F2b) and is fixed in M2.5.
  `docs/design/test-spec-desktop.md:195` (TC-DSK-043) says today the corrupt
  registry case returns 0 and leaves the tree broken — expected failed/blocked
  until fixed. Upgrade backup/retry/rollback is listed as M2.5 work
  (`HANDOVER:100`, PRODUCT `:97`).
- Proof:
  ```
  nl -ba docs/design/test-spec-desktop.md | sed -n '190,197p'
  nl -ba docs/coverage/PRODUCT-TECH-REPORT-2026-12-10.md | sed -n '95,99p'
  ```
- Classification: false gate evidence. Fix: delete "F2b 红例已修"; record F2b as
  red/blocked until M2.5, with the failing test named.

### P1-5 F4/F6 are still assigned to 6.0.1 in two documents

- Claim: `PRODUCT-TECH-REPORT-2026-12-10.md:209` puts "F4/F6" in the 6.0.1 M4
  row; `docs/design/sandbox-capsule.zh-CN.md:314` (D15) says
  "6.0.1 = M3+M4（含 F4/F6）".
- Authoritative text: `docs/design/sandbox-capsule.md:629-631` D15 has
  "6.0.1 = M3+M4; M5 = remote execution in 6.1.0; F4/F6 are 6.1.0 gates and
  are recorded red for 6.0.0". This matches `HANDOVER:102`, `:130`, `:138`,
  `test-spec-desktop.md:499` and `AUDIT-CLOSURE:104` (r5 P1-1 was exactly this
  mismatch).
- Proof:
  ```
  nl -ba docs/coverage/PRODUCT-TECH-REPORT-2026-12-10.md | sed -n '201,213p'
  nl -ba docs/design/sandbox-capsule.zh-CN.md | sed -n '313,315p'
  nl -ba docs/design/sandbox-capsule.md | sed -n '629,631p'
  ```
- Classification: doc bug. Fix: in both places say F4/F6 are 6.1.0 gates and
  are red for 6.0.0; do not include them in the 6.0.1 scope.

### P1-6 Product report offers `--embed-sdk`, which D14 says was deleted

- Claim: `PRODUCT-TECH-REPORT-2026-12-10.md:152` — optional
  `sandbox export --embed-sdk` for long-term archiving, off by default.
- Authoritative text: `docs/design/sandbox-capsule.md:627-628` D14
  "Capsule-carried SDK (deleted 2.4): no `--embed-sdk` variant; long-term
  replay uses the archived slot and its own `sdk/`". `sandbox-capsule.zh-CN.md:313`
  repeats the deletion.
- Proof:
  ```
  grep -rn -- '--embed-sdk' docs/design docs/coverage
  nl -ba docs/design/sandbox-capsule.md | sed -n '627,631p'
  ```
- Classification: doc bug. Fix: delete the `--embed-sdk` sentence and point to
  D14 (archived slot + its own `sdk/`).

## 2. P2 findings (open, non-blocking)

1. **Stale audit status.** `HANDOVER:112` says "r3 在审" and `PRODUCT:224`
   says "r3 审计进行中"; r4/r5 reports exist and r6 is running. Update to the
   actual round/commit.
2. **Wrong red-test names.** `HANDOVER:118` says the two red tests are
   "resolver defaults to sibling + outside rejection". `pytest -v` shows red at
   `tests/test_stable_roots.py:83` (default sibling) and `:95` (recorded
   sibling); the outside-rejection test at `:111` is green. `HANDOVER:128`
   states the correct set — fix `:118` to match it.
3. **Report ledger incomplete.** `HANDOVER:177` claims the r3/r4/r5 matrix is
   in `AUDIT-CLOSURE` §10, but §10 (`:136-147`) has only r3/r4; §9 (`:167-175`)
   lists no `audit-test-*` rows at all, although `audit-test-r2..r5` exist. The
   same line also glues "…见其 §10。## 10. 下一步" into one line, breaking the
   heading. Add the r5 rows and test audits; split the heading.
4. **Receipt vs. locator naming.** `PRODUCT:73` labels
   `data/installation.json` as "安装回执（locator）". In code the receipt is
   `data/installation.json` (`InstallEngine.cs:97`) and the locator/profile file
   is `operon-install.json` at the app root (`:99`, `:456-462`). Fix the
   terminology so a future agent edits the right file.
5. **Digest count.** `PRODUCT:121` says "五个摘要" then names six
   (plan/content/archive/tree/step/sdk). Either say six or drop `sdk`.
6. **Sandbox row count.** `PRODUCT:190` says 104 rows plus a 17-row attack
   matrix. At HEAD the spec has 90 case IDs plus 17 `| SBX-` matrix rows = 107
   total; `HANDOVER:127` already has the correct 90+11+2+1+3 breakdown. Fix the
   report to 107 and explain the split.
7. **Capabilities/interpreter read as current.** `PRODUCT:54` (capability
   registry `operon/capabilities/index.json` + four adapters) and `:108`
   (`operon/assets/interpreter.py`, no uv/network installs) are present-tense,
   but neither exists in commit `1addbc5fc` (`operon/assets/` is currently an
   untracked worktree addition, not part of the audited revision). Only the
   global §12.1 disclaimer (`:220-221`)
   marks architecture as contract; add an inline "(planned, M1/M4)" so a
   reader of §3/§5 does not plan against a file that does not exist.
8. **Stale cleanup target.** `HANDOVER:152` lists `operon/sandbox_runtime.py`
   as a cleanup target; the file does not exist. Remove it from the list.
9. **Guard review count.** `HANDOVER:149` says "两份 guard" (two guard
   reports), but `docs/coverage/` has `guard-api-2026-12-09/10`,
   `guard-release-2026-12-09/10`, and `guard-adversarial-2026-12-10` (five
   files). Update the count after P1-3 is resolved.
10. **Approval timestamp is later than the commit.** `APPROVAL-2.4.json:18`
    records `2026-12-10T05:14:00+08:00`; the commit is
    `2026-12-10T04:35:46+08:00` — an approval timestamp cannot postdate the
    commit that contains it by 38 minutes. Fix the recorded time (or record the
    approval in a follow-up commit and reference it).
11. **Phantom CLI gap.** `HANDOVER:191` says "`--keep-data`/`--purge-data` 无
    CLI 参数". `installer/Program.cs:22`, `:29-30`, `:47`, `:67` parse and pass
    both flags. Either remove the gap or state precisely what is incomplete
    (semantics, not parsing).

## 3. Claims verified true at this revision

- **Revision and freeze.** `check_protocol_status.py` exits 0:
  `PASS protocol status 2.4 (approved 2026-12-10 by owner)` with design
  `f073c31c4eb8`, CAPSULE `831aecf99e56`, RECEIPT `3759ad5244e9`, SLOT
  `06007d45c0a4`, REMOTE `95803df0b189`, ASSET `d2d913b65565`.
  `check_version_consistency.py` exits 0: `version consistent: 6.0.0`.
  `installer/` and `operon/` are unchanged since `f33d652` as §12.1 claims
  (`git log --oneline f33d652..HEAD -- installer operon src` is empty).
- **5.x retention on upgrade.** `PrepareReplacement` (`InstallEngine.cs:343-372`)
  backs up the receipt, disconnects agents, terminates managed processes and
  leaves the old version tree in place; `:366-370` explicitly keeps the previous
  tree until the new version proves it can start. (The comment at `:341-342`,
  "previous install deleted first", is stale and should be corrected.)
- **Migration order on upgrade.** Staged/extracted/verified, library → workspace
  → environments at `:500-506`, each failure aborting before promote; promote and
  `current` switch follow (`:535-553`). This matches the product report.
- **Workspace locator omission and resolver rejection.** The locator writes only
  schema/isolated/profile_id/product/home (`:456-462`, comment says workspace is
  deliberately absent); the stage marker has `workspace="data/workspace"`
  (`:466-468`). `operon/installation.py:299-325` resolves the workspace and
  raises `Installation workspace must be inside the installation root; rerun
  Operon Setup.` (`:318`) for a sibling. This is exactly the M2.5 gap described
  in `HANDOVER:100`; it is not claimed as done.
- **Uninstall data preservation.** `RemoveRootExceptWorkspace` (`:915-935`)
  keeps `workspace`, `data/workspace`, `data/environments` and `data` (and the
  `current` link is removed with the root); environments are migrated before the
  root cleanup at `:818-820`. `--purge-data` then deletes `DataRoot` (`:824`).
  The separate defect is ordering (P1-2), not data loss on the normal path.
- **Managed-process termination.** `TerminateManagedProcesses` (`:1485-1535`)
  only targets processes whose image path is under the install root, excludes
  self and `Operon_Uninstall.exe`, retries, and throws rather than deleting an
  in-use tree.
- **Stage promotion.** `installer/InstallFiles.cs:179-212` promotes from the
  same parent, requires the `.install-` prefix and owner marker, refuses a
  no-clobber collision, uses `Directory.Move`, and retries `IOException` for
  15 s (HResult 5/32/33) with a clear "安装文件仍被占用…" error.
- **Routes.** `GET /api/v1/updates/check` exists at
  `operon/control_api.py:1069` (TC-DSK-141 is accurate). The libraries surface
  is exactly GET `/api/v1/libraries` (`:265`), POST `/api/v1/libraries/install`
  (`:271`), DELETE `/api/v1/libraries/{name}` (`:282`); a mounted app returns
  `405 {"detail":"Method Not Allowed"}` for `POST /api/v1/libraries/restore`
  (reproduced with `mount_control` and stubbed viewer/storage/plan mounts). The
  claim in TC-DSK-082 and `HANDOVER:119`/`:138` is accurate.
- **Capabilities route.** `/api/v1/capabilities` is a static list at
  `control_api.py:135-146`; it does not include `network.proxy`, matching
  `test-spec-desktop.md:361` ("尚未注册，M4 实现"). `operon/cli.py:764-765`
  only proxies this route.
- **Test evidence.** At HEAD `pytest tests/test_archive_extraction.py
  tests/test_stable_roots.py -q` gives **7 failed, 7 passed**: the five archive
  cases (`:54`, `:60`, `:66`, `:72`, `:78`) fail on path-escape/link
  materialization, and the two stable-root cases (`:83`, `:95`) fail at
  `installation.py:318`; the outside-rejection case (`:111`) and the override
  case are green. This matches `HANDOVER:128`, `PRODUCT:192-193` and the
  test-spec D17.
- **Counts.** `test-spec-desktop.md` has 107 `TC-DSK-` rows; the sandbox spec
  has 90 case rows plus 17 `| SBX-` matrix rows = 107 (`HANDOVER:127` correct).
  There is no 101-row claim; 101 is only a case ID.
- **Retired sandbox names.** `sandbox.json` appears only as a retirement
  statement (`sandbox-capsule.md:9`, `:170`) and `original_sha256` appears only
  in historical review records, not as a current contract. No finding.
- **r5 spec fixes.** `sandbox-capsule.md:493-498` is coherent again
  (r5 P2-3 fixed); `test-spec-desktop.md:361` no longer duplicates the
  `network.proxy` parenthetical (r5 P2-5 fixed).

## 4. Reference-artifact matrix (as claimed vs. tree)

`State` means present in commit `1addbc5fc` (`git ls-files`), not the live
worktree.

| Artifact | State | Note |
|---|---|---|
| `scripts/build_runtime.py` | present | — |
| `scripts/build_desktop.ps1` | present | — |
| `scripts/check_protocol_status.py` | present | PASS at HEAD |
| `scripts/check_version_consistency.py` | present | 6.0.0 |
| `scripts/verify_published_assets.py` | present | cited correctly |
| `scripts/release_gate.py`, `scripts/verify_release_agent.py` | present | D-5 nearest real scripts |
| `installer/InstallFiles.cs` | present | PromoteStage verified |
| `scripts/sign_release.py` | absent | no current citation; M3 gap |
| `scripts/verify_remote_release.py` | absent | D-5 correctly says absent |
| `tools/verify_desktop_artifacts.py` | absent | zero citations |
| `tests/test_version_consistency.py` | absent | design says M1-added |
| `installer/CLI.cs` | absent | D-5 correctly says absent |
| `scripts/guard_api.py`, `guard_release.py`, `guard_adversarial.py` | **absent** | cited as existing gate tools → P1-3 |

## 5. r5 disposition

| r5 item | Status at HEAD |
|---|---|
| P1-1 closure F4/F6 in 6.0.1 | Partially fixed: closure/EN/handover corrected, but `PRODUCT:209` and ZH D15 still wrong → P1-5 |
| P2-1 HANDOVER:118 red-test labels | Open |
| P2-2 HANDOVER:181 report list missing audit-test-r4 | Open, and broader: §9 has no test audits |
| P2-3 sandbox-capsule:493-497 broken text | Fixed |
| P2-4 approval timestamp/content note | Open (05:14 vs 04:35:46) |
| P2-5 test-spec:361 duplicate proxy | Fixed |
| P2-6 uninstall ordering / no exit-gate test | Open; code unchanged and product still claims the safe order (P1-2) |

## 6. Minimal fix order for the next commit

1. P1-3/P1-4: remove or qualify the guard-script PASS and "F2b 已修" claims;
   a gate must name commands that exist and evidence that is committed.
2. P1-5: one F4/F6 statement across EN/ZH/product/handover (6.1.0).
3. P1-1/P1-2: correct upgrade-retention and uninstall-ordering descriptions;
   mark the reordering as M2.5.
4. P1-6: delete `--embed-sdk`.
5. P2-1..P2-11: status, counts, names and timestamps in the same pass; rerun
   the three test commands above and attach output under `docs/evidence/`.

*Audit performed at HEAD `1addbc5fc`; only file written by this audit is this
report. No code, spec, design or protocol file was modified.*
