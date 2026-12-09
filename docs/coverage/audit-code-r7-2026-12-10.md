# Code audit r7 — documentation claims vs. tree at `e227660b8`

**Verdict: REJECT — 0 P0, 4 P1 open, 12 P2 open.**

Audited revision: `e227660b8a6b2d49af7e58a19da749a465c1539b` (branch
`release/candidate`, 2026-12-10T05:02:04+08:00), subject
"Close r6 audit findings: freeze 2.4 with signed approval, align
product/handover/spec docs". The commit touches 14 files (+1135/−396): the four
coverage documents, the three r6 audit reports, `audit-test-r5`, the approval /
freeze / protocol headers, `sandbox-capsule.md` and its zh-CN copy,
`test-spec-sandbox.md`, and one new script `scripts/build_sdk_slice.py`. No
product code is changed.

Method: `git show`/`git ls-files`/`git log` at the commit, `file:line` reads of
the tracked documents and code, the protocol gate, the version-consistency
script, and `pytest` on the two red test files. The working tree carries an
unrelated concurrent workstream (`operon/assets/`, `tests/test_assets_*.py`,
`tests/test_sdk_slice.py`, `tests/test_version_consistency.py`,
`tests/fixtures/protocols/`, `docs/coverage/audit-test-r7-2026-12-10.md`, and a
`pyproject.toml` dependency edit adding `cryptography>=42`). None of it is part
of this commit and none of it is judged here; in particular version claims were
re-checked against `git show HEAD:...`, not against the modified worktree file.

**Worktree drift during the audit.** After the audited commit, a concurrent
edits pass modified six tracked documents in the worktree (`AUDIT-CLOSURE`,
`HANDOVER`, `PRODUCT-TECH-REPORT`, `sandbox-capsule.md`, `test-spec-desktop.md`,
`test-spec-sandbox.md`; `git diff --stat` showed 6 files, +79/-57 when observed).
That pass is not part of `e227660b8` and is not audited here. Every citation
below is a HEAD-blob citation (`git show e227660b8:<path>` at the stated line),
so worktree line numbers may have shifted and worktree text may differ.

## 1. Closed / open summary

| Bucket | Closed at this commit | Still open |
| --- | --- | --- |
| r6 P1 (6) | 3 (F2b, F4/F6, `--embed-sdk`) | 3 (upgrade retention, uninstall ordering, guard scripts) |
| r6 P2 (11) | 3 | 8 (one partially fixed) |
| r7 new | — | 1 P1 (false "r6 fixed" claim) + 4 P2 (SDK-slice story, SDK-slice manifest, "five audits", red-test count) |

No P0: nothing here corrupts data or breaks a shipped path by itself. But the
commit's headline claim ("Close r6 audit findings") is false, three of the six
r6 P1s are untouched, and one new document error is itself P1 because it would
close the audit record over live defects.

## 2. P1 findings

### P1-1 — Upgrade retention claim still contradicts the engine and r6

**Claim.** `docs/coverage/PRODUCT-TECH-REPORT-2026-12-10.md:88`: upgrade
"成功后才清理旧版本树（保留 `versions` 中最新两代）" — i.e. an upgrade prunes
old version trees and keeps the newest two.

**Reality.** The engine never prunes on upgrade. `installer/InstallEngine.cs:588-589`
states in the install comment: "uninstall removes leftover trees, an upgrade
never does." `RemoveVersionTrees` is called only from the uninstall path
(`InstallEngine.cs:1293` and `:1333`), and `IsStaleVersion(item, keep)`
(`installer/InstallEngine.cs:1533-1543`) deletes every `versions/*` entry that
is not `keep` (and not a `.install-*` stage); no upgrade caller passes a
`keep` that would retain "the newest two". This is the same defect r6 P1-1
recorded against `1addbc5fc`; the sentence was not edited by this commit even
though the commit message says r6 findings were closed. The concurrent
worktree pass now rewrites it to "delete the replaced tree", which still does
not match the engine (an upgrade deletes nothing); that edit is outside this
commit and does not cure the finding at HEAD.

**Acceptance test.** `grep -n "最新两代" docs/coverage/PRODUCT-TECH-REPORT-2026-12-10.md`
returns nothing; replacement text says "upgrade leaves old version trees in
place; uninstall / `--purge-data` removes them", or the retention is explicitly
labelled a planned milestone. Add an integration test that installs 5.13.x,
upgrades to 5.14.x, and asserts both `versions/<old>` and `versions/<new>`
exist afterwards (today the old tree survives, contrary to the doc).

### P1-2 — Uninstall ordering claim asserts the opposite of the executed order

**Claim.** `docs/coverage/PRODUCT-TECH-REPORT-2026-12-10.md:89-91`: uninstall
keeps workspace/data, and "迁移环境必须在 `CleanVersion` 之前完成
（`InstallEngine.cs:818` vs `:796`），失败即中止，不出现'程序已删、数据迁移报错'的
顺序错误."

**Reality.** The cited lines show the reverse order. `installer/InstallEngine.cs:796`
runs the `CleanVersion` loop, then removes autostart (`:798`), shortcuts
(`:799-801`), registry entries (`:802-808`) and the uninstaller (`:808-817`),
and only then calls `MigrateEnvironments` at `:818`; on failure it throws at
`:819` before `RemoveRootExceptWorkspace` at `:820`. The program files are thus
already deleted when migration can fail — exactly the state the document says
does not occur. `HANDOVER-2026-12-10.md:100` lists "卸载顺序" as M2.5 work, and
`HANDOVER:190` still admits "卸载报'程序已删、数据迁移报错'". The parenthetical
"`:818` vs `:796`" also inverts cause and effect, so this is not a defensible
description of a requirement; it reads as current behaviour.

**Acceptance test.** Either (a) rewrite `PRODUCT:89-91` as a known gap
("current uninstall order is code deletion at `:796` then migration at `:818`;
failure leaves the program removed — M2.5 reorders"), or (b) move
`MigrateEnvironments` before `CleanVersion` and add a test that injects a
migration failure and asserts the previous version is still installed and the
receipt/current link are intact. A grep-only check is not sufficient; the
assertion must exercise the failure path.

### P1-3 — Release gate still names three guard scripts that do not exist

**Claim.** `HANDOVER-2026-12-10.md:138` makes the gate depend on
`python scripts/guard_adversarial.py --report` and a PASS from
`scripts/guard_release.py`; `HANDOVER:150` lists `guard_api.py` and
`guard_release.py` among tools; `HANDOVER:151` and `:186` say the guard scripts
"still encode r1 expectations"; `AUDIT-CLOSURE-2026-12-10.md:131-133` repeats
that these scripts exist and "cannot PASS" until updated.

**Reality.** `git ls-files 'scripts/*guard*'` is empty and no
`scripts/guard_*.py` exists on disk. Only five review artifacts exist:
`docs/coverage/guard-api-2026-12-09.md`, `guard-api-2026-12-10.md`,
`guard-release-2026-12-09.md`, `guard-release-2026-12-10.md`,
`guard-adversarial-2026-12-10.md`. The gate therefore cannot execute its own
stated commands, and the "cannot PASS" narrative describes a file that was
never in the repository. This is r6 P1-3, unchanged.

**Acceptance test.** Either add the three tracked scripts with exit codes and
run them in the gate, or rewrite `HANDOVER:138/:150/:151/:186` and
`AUDIT-CLOSURE:131-133` to say "no automated guard script; evidence is the five
tracked guard reports". Mechanical check: extract every `scripts/*.py` token
from the gate command list and assert `git cat-file -e HEAD:<path>` succeeds for
each.

### P1-4 — "r6 P0/P1 fixed" is false and would close the ledger over live defects

**Claim.** `HANDOVER-2026-12-10.md:111`: "四类审计…已完成 r1–r6（最新 r6 的
P0/P1 修复见本次提交，待 r7 复审）"; `PRODUCT-TECH-REPORT-2026-12-10.md:219`:
"最新 r6 的 P0/P1 已按本提交修复，待 r7 复审". The commit subject says "Close
r6 audit findings".

**Reality.** `audit-code-r6-2026-12-10.md` reports 0 P0 / 6 P1; at this commit
three of those six are still open (r7 P1-1, P1-2, P1-3), and the r6 ledger row
in `AUDIT-CLOSURE-2026-12-10.md` still records 6 P1 with no closure annotation.
The r6 P2 count is also not "closed": eight remain. The commit did fix P1-4,
P1-5, P1-6 and three P2s, but the blanket "P0/P1 修复" statement is exactly the
kind of unsupported claim this audit series exists to catch, and it is the one
new P1.

**Acceptance test.** Both sentences state the actual disposition ("3 of 6 r6
P1 closed; P1-1/P1-2/P1-3 remain open with owners/milestones") and the closure
ledger gets an explicit per-item status column. Mechanical guard: a check that
fails when any narrative contains "r6 … P0/P1 … 修复" while the r6 report
header still lists `P1 open` > 0 (or, symmetrically, when a report with open P1
is marked closed).

## 3. P2 findings

Numbers here are r7 numbering. Section 4 keeps the r6 report's own
P2-1..P2-11 labels, so a carry-over defect can appear under two numbers
(r7 P2-1 = r6 P2-3, P2-2 = r6 P2-4, P2-3 = r6 P2-6, P2-4 = r6 P2-7,
P2-5 = r6 P2-8, P2-6 = r6 P2-9, P2-7 = r6 P2-10, P2-8 = r6 P2-11).

**P2-1 — Closure ledger is still hand-maintained and partly wrong.**
`AUDIT-CLOSURE-2026-12-10.md:136-160` claims to be machine-extracted, but
`audit-code-r4` (header: "No P0 … Three P1s") is listed as P0 = 3, and
`audit-code-r5` (header: "0 P0 / 1 P1") is listed as `? / ?`; several doc/plan
rows are `?`. The r6 row records 6 open P1 with no closure annotation, and the
§9 heading is still glued to the previous paragraph at
`HANDOVER-2026-12-10.md:176` ("…见其 §10。## 10. 下一步"). The §9 table also
still omits all four tracked `audit-test-r*` reports even though §10 now lists
them. Acceptance: regenerate the table from report headers (P0/P1 parsed), or
drop "机械生成"; no numeric cell may contradict its report's header; heading on
its own line.

**P2-2 — Receipt and locator are still conflated.** `PRODUCT:73` calls
`installation.json` the "安装回执（locator）". In code `InstallEngine.cs:97`
is the receipt (`data/installation.json`), while `:99` is the locator
(`operon-install.json`, fields `:456-462`). A reader debugging a failed install
will look at the wrong file. Acceptance: two distinct names and paths in the
status table; grep `installation.json.*locator` returns nothing.

**P2-3 — Sandbox case count still duplicated.** `PRODUCT:185-186` now says
"107 行（90 个基础用例 + 17 行攻击矩阵；…），另含 17 行攻击矩阵" — the 17 is
counted twice in one sentence. Verified: `test-spec-sandbox.md` has base
SBX-001..SBX-090 (90, no gaps) plus 17 matrix rows at `:354` etc. = 107, and
`HANDOVER:127` is correct. Acceptance: one mention only, "107 = 90 + 17".

**P2-4 — Planned capabilities are still written in the present tense.**
`PRODUCT:54` describes the capability registry and `PRODUCT:108` references
`interpreter.py`; neither is tracked at HEAD (`git ls-tree HEAD operon/capabilities`
and `git ls-tree HEAD operon/interpreter.py` are empty; the `operon/assets/`
copies are the concurrent untracked workstream). Acceptance: inline
"(planned, M2)" markers or removal until tracked.

**P2-5 — Cleanup list still names a non-existent file.**
`HANDOVER:151` and `:186` tell the next session to delete
`operon/sandbox_runtime.py`; `git ls-files` and the filesystem have no such
file. Acceptance: drop the entry or add the file; a cleanup-list check should
assert every path exists.

**P2-6 — Guard report count still wrong.** `HANDOVER:148` says "两份 guard"
reports; five are tracked (see P1-3). Acceptance: "五份 guard 报告" with the
five names, or link the directory listing.

**P2-7 — Approval timestamp still postdates the commit it certifies.**
`docs/design/protocols/APPROVAL-2.4.json` has
`recorded_at = 2026-12-10T05:20:00+08:00`, 18 minutes after the commit time
05:02:04; `approved_at` is a date only (`2026-12-10`). r6 recorded 05:14 vs
04:35:46, so the gap grew, not closed. `scripts/check_protocol_status.py`
validates field presence, `decision`, revision and SHA-256 bindings but not
timestamp plausibility or `approval_ref` resolution, so the gate still passes.
Acceptance: either commit the approval in a follow-up commit and keep
`recorded_at` ≤ that commit time, or add a monotonic "approval recorded before
freeze commit" check plus a full ISO-8601 `approved_at`; document that the gate
does not authenticate the human.

**P2-8 — Phantom CLI gap in the handover.** `HANDOVER:190` says
`--keep-data`/`--purge-data` have "无 CLI 参数". `installer/Program.cs:22`
documents both, `:29-30` defines them, `:47` parses them and `:67` passes
`PurgeData`; r6 P2-11 already found this and r6's verification confirmed the
flags work. Acceptance: delete the claim, or narrow it to the real gap
(slots/assets are not covered by `--purge-data`, which is a separate item on the
same line).

**P2-9 — SDK-slice milestone story is inconsistent across four documents.**
`docs/design/sandbox-capsule.md:543-546` puts `scripts/build_sdk_slice.py` in
M1; `HANDOVER:97` lists it under M1; `PRODUCT:203` puts "SDK 切片" in M3 (slot
packaging); `test-spec-sandbox.md:132` still says the script is "planned M2
(`scripts/build_sdk_slice.py` absent)" although it is tracked at HEAD. The
commit itself adds the script, so the spec row is now factually stale.
Acceptance: one story — "M1: slice script (landed); M3: slot packaging" — and
`test-spec-sandbox.md:132` updated to reference the tracked script.

**P2-10 — "五审计闭环" arithmetic does not match the corpus.**
`PRODUCT:219` says five audits closed; the tree has six code rounds (r1–r6),
four audit types, and 19 tracked audit reports (code r2–r6, doc r2–r6, plan
r2–r6, test r2–r5). `HANDOVER:111` itself says "四类审计…r1–r6". Acceptance:
say "四类审计 r1–r6" or name the five reports; do not mix rounds and types.

**P2-11 — Red-test count understates the stable-roots failures.**
`PRODUCT:187` says "`test_stable_roots.py` 的 sibling 用例" fails (singular);
pytest shows 7 failed / 7 passed with two stable-roots failures
(`tests/test_stable_roots.py:83`
`test_workspace_defaults_to_the_sibling_of_the_app_root` and `:95`
`test_sibling_workspace_resolves`), plus five archive-extraction failures. The
prose matches `HANDOVER:117-118`, but the product report undercounts by one.
Acceptance: "两个 sibling 用例（默认解析、记录 sibling 解析）", and the report's
failure count equals the pytest summary.

**P2-12 — New `build_sdk_slice.py` does not meet the SLOT-ABI manifest contract
and has no test.** `scripts/build_sdk_slice.py` (83 lines, added here) emits
schema `sdk-slice/1` with `sdk_version`, `slot_abi`, `sdk_tree_sha256` and a
`files` map. SLOT-ABI §5 requires `slot_version` and `shim_roots` as well, and
an `sdk_closure_check`; the script has neither, its only shim is a README, it
copies the `operon_sdk` package instead of proving a static closure of
`library/seed/operators`, and it hashes the tree before writing `manifest.json`
(the manifest is therefore not covered by `sdk_tree_sha256`). No tracked test
exercises it. Acceptance: a test that validates the manifest against SLOT-ABI
§5 (all keys, types, non-empty `files`), runs the closure check on a fixture
that contains `src/web`/`operon/web`/`operon/dependencies.py` and expects
rejection, and pins the hash definition (manifest excluded or included — state
which).

## 4. r6 closure table (r6 numbering)

Status of every r6 finding at `e227660b8` (r6 line numbers in parentheses; some
shifted by one or two lines at HEAD).

| r6 item | r6 requirement | Status at `e227660b8` | Evidence |
| --- | --- | --- | --- |
| P1-1 | upgrade retention text matches code | **OPEN** | `PRODUCT:88`; `InstallEngine.cs:588-589`, `:1533-1543` |
| P1-2 | uninstall ordering text is true or labelled gap | **OPEN** | `PRODUCT:89-91`; `InstallEngine.cs:796`, `:818-820` |
| P1-3 | guard scripts exist or claims removed | **OPEN** | `HANDOVER:138,150,151,186`; `AUDIT-CLOSURE:131-133`; no tracked `scripts/guard_*.py` |
| P1-4 | F2b marked known red, not fixed | **CLOSED** | `HANDOVER:140` "F2b 为已知红"; `PRODUCT:97-99` |
| P1-5 | F4/F6 assigned to 6.1.0 everywhere | **CLOSED** | `PRODUCT:204`; zh-CN D15 removed (file is a 19-line non-normative pointer) |
| P1-6 | remove `--embed-sdk` claim | **CLOSED** | no `--embed-sdk`/`embed-sdk` in tracked tree; `PRODUCT:152` gone |
| P2-1 | no stale "r3 in progress" | **CLOSED** | `HANDOVER:111` r1–r6; `PRODUCT:219` |
| P2-2 | correct red-test names | **CLOSED** (note: `:95` omitted, but `:117` correctly says two) | `HANDOVER:117-118`; pytest run |
| P2-3 | ledger complete, heading fixed, test rows | **OPEN (partial)** | §10 now 19 rows, but `HANDOVER:176` glue, `?` cells and code-r4/r5 mismatches remain |
| P2-4 | receipt vs locator named correctly | **OPEN** | `PRODUCT:73`; `InstallEngine.cs:97,99,456-462` |
| P2-5 | digest count is five | **CLOSED** | `PRODUCT:121` five + `:122` excludes `sdk_sha256` |
| P2-6 | 107 sandbox rows, 90+17 split, no duplicate | **OPEN** | `PRODUCT:185-186` duplicate 17; counts themselves verified |
| P2-7 | capability/interpreter marked planned | **OPEN** | `PRODUCT:54,108`; absent at HEAD |
| P2-8 | cleanup list has no phantom file | **OPEN** | `HANDOVER:151,186`; `operon/sandbox_runtime.py` absent |
| P2-9 | guard report count correct | **OPEN** | `HANDOVER:148` "两份" vs 5 tracked |
| P2-10 | approval timestamp plausible | **OPEN** | `APPROVAL-2.4.json` 05:20 vs commit 05:02:04 |
| P2-11 | remove "no CLI flags" claim | **OPEN** | `HANDOVER:190`; `Program.cs:22,29-30,47,67` |

## 5. Claims verified true

- **Protocol gate.** `python3 scripts/check_protocol_status.py` → PASS 2.4
  (approved 2026-12-10 by owner); the approval hashes equal the design header,
  the five protocol headers and `freeze.json`. `--write` refuses when problems
  exist and writes only `freeze.json` after approval verification, so it cannot
  mint an approval (approval is hash-bound; the gate does not authenticate the
  human — see P2-7).
- **Version 6.0.0** is consistent at HEAD in `pyproject.toml`,
  `frontend/package.json`, `desktop/OperonStudio.csproj` and
  `installer/OperonSetup.csproj`; `check_version_consistency.py` passes. (The
  worktree `pyproject.toml` adds an unrelated `cryptography` dependency; HEAD is
  unaffected.)
- **F2b status** is now honest: `HANDOVER:140` calls it a known red, and
  `PRODUCT:97-99` says the stock 5.12.67 upgrade is destructive until M2.5.
- **F4/F6** are assigned to 6.1.0 (`PRODUCT:204`); the zh-CN D15 section that
  said 6.0.1 is gone (replaced by a 19-line non-normative pointer).
- **`--embed-sdk`** is absent from the tracked tree, including
  `PRODUCT` and both capsule documents.
- **`--keep-data` / `--purge-data`** are parsed by the installer
  (`Program.cs:22,29-30,47,67`), contrary to the handover.
- **`POST /api/v1/libraries/restore` returns 405** (route table
  `operon/control_api.py:265` GET list, `:271` POST install, `:282` DELETE, no
  restore; `test-spec-desktop.md:509,560` expects 405). `GET
  /api/v1/updates/check` exists at `operon/control_api.py:1069`.
- **No product code changed** since `f33d652`: `git diff --stat f33d652..HEAD --
  installer operon src` is empty; `operon/installation.py:318` still rejects an
  out-of-root workspace and `tests/test_stable_roots.py:83` remains red.
- **Red tests** at HEAD: 7 failed / 7 passed — five archive-extraction tests
  (`test_archive_extraction.py`) and two stable-roots tests, matching
  `HANDOVER:117-118` and the general description in `PRODUCT:186-187`.
- **Counts**: desktop test spec 107 `TC-DSK-*` rows at HEAD (the
  concurrent worktree edit raises this to 114 and is excluded); sandbox 107 = 90 base
  (SBX-001..090, no gaps) + 17 matrix rows; 19 tracked audit reports (code r2–r6,
  doc r2–r6, plan r2–r6, test r2–r5); 6 arch reviews; 5 guard reports.

## 6. Fix order for r8

1. Correct the P1-4 claim first: no document may say r6 is closed while
   P1-1..P1-3 are open. Update the r6 ledger row and the two status paragraphs.
2. Fix the three substantive P1s: retention text (or code), uninstall ordering
   text (or code + failure test), guard-script claims (or scripts).
3. Then the P2s: closure ledger/heading, receipt/locator, sandbox count,
   capabilities, cleanup list, guard count, approval timestamp, CLI gap,
   SDK-slice milestone/manifest, "five audits", red-test count.

Re-audit trigger: a commit that actually reorders uninstall, or that rewrites
`PRODUCT:88-91` and `HANDOVER:111,138,148,150-151,176,186,190` and the closure
ledger, with the r6 table above still in force.
