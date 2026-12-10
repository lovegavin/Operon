# Code audit round 4 — Operon handover 2026-12-10

**Verdict: REJECT.** No P0 is open. Three P1s remain: two stale protocol hashes in the handover's
snapshot identity, a sandbox case-count/ID regression (104 claimed vs 106 present), and a
6.0.1/6.1.0 contradiction for the F4/F6 gates. The r3 P0s and the five spec-level P1s are otherwise
closed, and no code changed in this commit.

- Audited HEAD: `044d4372cc3b6b23f4dc4ea2ff7ef97f5408bcef` ("Close audit r3: decisions table,
  F4/F6 gates, protocol corrections").
- r3 baseline: `6bf34dfd8`, report `docs/coverage/audit-code-r3-2026-12-10.md`.
- Commit scope: 16 files, docs plus `scripts/check_protocol_status.py`. `git diff --name-only
  6bf34dfd8 044d4372c -- installer operon tests` is empty; the installer, runtime and tests are
  unchanged since 6bf.
- Working tree: clean except another agent's untracked
  `docs/coverage/audit-test-r3-2026-12-10.md`. This audit wrote only this report and made no commits.
- Method: read handover, closure ledger, design, both test specs, the gate script and the tests;
  ran the gate and both test files; compared every handover prefix against `freeze.json` and
  `APPROVAL-2.4.json`.

## Status of the r3 findings

| r3 finding | State at 044d | Evidence |
| --- | --- | --- |
| Workspace P0 assigned to M1 | fixed → M2.5 | `test-spec-desktop.md:29-33`; `HANDOVER:100` |
| Gate could self-prove | fixed | approval gate; `TC-DSK-072` red |
| Stale design SHA | fixed | `HANDOVER:11` = `149ee74dc3d6…` |
| Digest taxonomy (plan/content/archive/tree/step) | fixed | `HANDOVER:67`; design §2 |
| §13 transfer limits (32 MiB / 300 ms) | fixed | `sandbox-capsule.md:370-371` |
| §16 capability registry present tense | fixed by "M4 adds" | `sandbox-capsule.md:431-432` |
| D-1 assigned the workspace P0 to M1 | fixed → M2.5 | `test-spec-desktop.md:29-33` |
| Closure counts | **still open** | P1-2 below |
| Handover called archive tests "xfail" | fixed | `HANDOVER:20-24`, `:127`; closure `:45`, `:88` |

## P1 — release-bearing inaccuracies

### P1-1 — Two of five protocol hashes in the handover are stale

`HANDOVER:12` states CAPSULE `261cf19d9413…`; `HANDOVER:14` states ASSET `3ed218988f19…`.
`docs/design/protocols/freeze.json` and `APPROVAL-2.4.json` both hold CAPSULE
`831aecf99e56…` and ASSET `d2d913b65565…`, and the observed sha256 of the two files matches
freeze. RECEIPT, SLOT-ABI and REMOTE in the handover are correct.

The M1-0 gate passes because it compares `freeze.json` with `APPROVAL-2.4.json` and the files,
never with the handover. This is the same class as the r3 stale design-SHA finding, now in the
protocol list: the document that calls itself the snapshot identity cites two hashes that no
longer identify the frozen files. Fix: replace the two prefixes with the freeze values (or drop
prefixes and rely on freeze.json, as the handover already says "full hashes in freeze.json").

### P1-2 — Sandbox case count is 106, not 104 (and the ledger still says 101)

`HANDOVER:127` says "104 行（90 ID + 11 矩阵 ... + 3 工作区 SBX-120..122）". The spec now has
**106** unique SBX IDs: 90 un-piped case rows (`^SBX-NNN |`) plus 11 matrix rows (091–094, 100,
101, 110–114) plus 5 workspace/security rows 120–124. The two added in this commit are
`test-spec-sandbox.md:360-361`: SBX-123 (tampered manifest) and SBX-124 (uv/network install).
Neither is in the handover's breakdown, so "104" cannot be reconciled with the file.

`AUDIT-CLOSURE-2026-12-10.md:18` repeats "sandbox 104 rows"; `:64` and `:90` still say "101
rows". Three counts, none equal to 106. Fix: state 106 and the five-row 120–124 group; update the
three ledger rows in the same edit. This is release-bearing because the handover uses the count
to claim the sandbox matrix is enumerated.

### P1-3 — F4/F6 are assigned to 6.0.1 in four places and to 6.1.0 in four others

Say **6.0.1**: `HANDOVER:55` (D15: "6.0.1 = M3+M4（+F4/F6）"), `sandbox-capsule.md:623` (same
D15), `test-spec-desktop.md:494` ("F4/F6 are 6.0.1 gates"), and `AUDIT-CLOSURE:38` and `:104`
("F4/F6 (6.0.1)", "F4/F6 are 6.0.1").

Say **6.1.0**: `HANDOVER:102` (M4 row: "F4/F6 stay red at 6.0.0 (6.1.0 gates)"), `HANDOVER:139`
("F4/F6 记录 red（6.1.0 门）"), `sandbox-capsule.md:549` ("F4 remote execution and F6 are 6.1.0
gates"), and `test-spec-desktop.md:502` ("both are 6.1.0 gates ... for 6.0.0").

The two statements are not compatible: a 6.0.1 gate is not a 6.1.0 gate. The intended reading is
clear from `sandbox-capsule.md:552` ("6.0.1 = M3 + M4. M5 ships as 6.1.0") and `HANDOVER:139`:
F4/F6 are recorded red at 6.0.0 and gate 6.1.0. Fix: make D15 read "6.0.1 = M3+M4; 6.1.0 = M5 +
F4/F6" and change `test-spec-desktop.md:494` and the two closure rows to 6.1.0.

## P2 — editorial, no release effect

- **P2-1:** `HANDOVER:24` is a dangling duplicated tail of the reproduce paragraph at `:20-21`
  ("tests, no xfail: ... a green suite here is a P0)."). `HANDOVER:122-123` also has two `## 5`
  headings ("Tests" and "测试与验收纪律"). Delete both remnants.
- **P2-2:** `HANDOVER:22-24` and `:119` describe the two red stable-root tests as "default sibling
  + outside rejection". The outside-rejection test passes today
  (`tests/test_stable_roots.py:111-123`); the two red tests are
  `test_workspace_defaults_to_the_sibling_of_the_app_root` (`:83`) and
  `test_sibling_workspace_resolves` (`:95`). Fix the wording so the gate expects the right red.

## Requested checks

1. **Workspace P0 is honestly specified — yes.** `HANDOVER:100` names the installer writing
   `workspace` into locator/receipt, `operon/installation.py` reading it and dropping the
   `must be inside app root` rejection (`:317-318`). The code at `operon/installation.py:317-318`
   is still the unmodified `ValueError`; `installer/InstallEngine.cs:468` is still
   `data/workspace`. No document claims the code changed.
2. **M2.5 exit gate — yes.** `HANDOVER:100` lists TC-DSK-072 plus the sibling resolver red test,
   F1/F2/F3/F5 green, F2b non-destructive on stock 5.12.67, and guard-api/release re-run.
3. **TC-DSK-072 and the red sibling test — yes.** `test-spec-desktop.md:221` now expects the
   sibling acceptance after M2.5 and records the current `ValueError` as the red gate evidence;
   `tests/test_stable_roots.py` has the two failing sibling tests.
4. **F4/F6 recorded red for 6.0.0, only 6.1.0 gates — partial.** They are recorded red
   (`HANDOVER:139`; closure `:45`), but the 6.0.1 assignments in P1-3 remain.
5. **No "F1–F6 all green at 6.0.0" claim — yes.** `HANDOVER:139` and the M2.5/M4 rows require
   F1–F3 + F5 green and F4/F6 red; not all six.
6. **No document claims the five archive tests or stable_roots are green — yes.**
   `HANDOVER:20-24`, `:117-118` and `:127` call them red; closure `:45` and `:88` say red by
   design; the test specs say red. The suite confirms it.

## Gate and suite evidence

`python scripts/check_protocol_status.py` prints
`PASS protocol status 2.4 (approved 2026-12-10 by owner)` and exits 0. The script checks the
design revision, the five "frozen at 2.4" statements, the status row, the approval record and the
approval hashes (`scripts/check_protocol_status.py:57-76`); a missing/mismatched approval prints
`BLOCKED` and exits 1 (`:60-62`), and `--write` refuses to rewrite `freeze.json` when approval does
not match (`:78-83`). The approval record matches freeze; the handover hash list does not (P1-1).

`python -m pytest tests/test_stable_roots.py tests/test_archive_extraction.py -q` gives
**7 failed, 6 passed, 1 skipped**:

- archive: 5 of 5 fail (expected codes such as `capsule_path_rejected` vs current `path_escape`,
  and link materialization); no xfail remains.
- stable roots: `:83` and `:95` fail (sibling layout not accepted); the outside-rejection test
  `:111` passes; `test_failed_library_migration_keeps_both_trees` is skipped on Windows
  (`:126`).

These results match the handover's "5 + 2 red" claim.

## Release assessment

The commit genuinely closes the r3 process defects: D-1 now points at M2.5, the M2.5 row carries
the workspace P0 with both sides of the change, the gate cannot self-certify, and the archive
tests are five real red tests rather than xfails. But the handover still fails its own snapshot
test (P1-1), the sandbox matrix count is wrong by two and the ledger has three different values
(P1-2), and F4/F6 are simultaneously 6.0.1 and 6.1.0 gates (P1-3). Per the stated PASS rule —
every P1 fixed or ledgered with milestone + gate — the verdict is **REJECT**.
