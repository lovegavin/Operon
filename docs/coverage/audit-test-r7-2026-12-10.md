# Test-specification audit — round 7 (2026-12-10)

**Target commit:** `e227660b8` — "Close r6 audit findings: freeze 2.4 with signed approval, align
product/handover/spec docs", branch `release/candidate` (parent `1addbc5fc`).
**Auditor:** audit-test-r7 (test-coverage lane). **Date:** 2026-12-10.
**Verdict: REJECT** — 1 open P0, 6 open P1, 6 P2. Zero executed cases is expected at this stage
(the specs are specification-first); the rejection is about spec defects, not missing execution.

**Working tree at audit start (disclosed):**

```
 M pyproject.toml                      # + "cryptography>=42"
?? operon/assets/
?? tests/fixtures/protocols/          # CF-2,5,8,9,10,11,12,18,19,21,22 (11 dirs)
?? tests/test_assets_cf.py  test_assets_download.py  test_assets_lock.py
?? tests/test_assets_manifest.py  test_assets_materialize.py  test_assets_store.py
?? tests/test_sdk_slice.py  test_version_consistency.py
```

The commit itself is unchanged; the untracked tree is a finding (§ P1-4), not just noise: the CF
fixtures the specs cite exist only in this worktree.

**Commands run** (read-only plus the two permitted test files):

```
python3 -m pytest tests/test_archive_extraction.py tests/test_stable_roots.py -q
# 7 failed, 7 passed, 2 warnings in 0.45s
# archive: 5 failed  (all five rejection tests; tests/test_archive_extraction.py:51
#          expects ContractError code 'capsule_path_rejected')
# stable:  2 failed  (test_workspace_defaults_to_the_sibling_of_the_app_root,
#          test_sibling_workspace_resolves)
#          Traceback ends: operon/installation.py:318
#          ValueError: Installation workspace must be inside the installation root;
#          rerun Operon Setup.
# no xfail in either file
```

This matches the handover reproduce block (`docs/coverage/HANDOVER-2026-12-10.md:20-22`) and the
r5 numbers exactly (7 failed / 7 passed).

---

## 1. P0 — open

### P0-1 (carried from r5 P0-1): F4/F6 are still redefined, F6 is misidentified, F1–F3 are relabelled, and the ledger claims the item is FIXED

Evidence at `e227660b8`:

- `docs/design/test-spec-desktop.md:176` defines **F6 = 磁盘满/并发 operd**; `:184` and `:185`
  (TC-DSK-034/035) trace **F6** to disk-full and to a running `operd`.
- The same file contradicts itself: `docs/design/test-spec-desktop.md:499` says "F4/F6 are 6.1.0
  gates", and `:506-507` adds "F4 is remote execution and **F6 is the stock-5.12.67 upgrade
  path**". That is F2b (`docs/coverage/HANDOVER-2026-12-10.md:140`), not F6.
- The handover now propagates the error as authoritative: `docs/coverage/HANDOVER-2026-12-10.md:129`
  — "F1–F6 用例定义以 test-spec-desktop §3.3 与 §5.3 为准（F4=远端执行、**F6=stock 5.12.67 升级**，
  均属 6.1.0 门）" — while citing two sections that disagree with each other.
- `docs/coverage/HANDOVER-2026-12-10.md:140` requires the stock-5.12.67 upgrade scenario **in the
  6.0.0 gate** ("F2b 为已知红"), while `:129` calls the same scenario a 6.1.0 gate.
- `docs/design/sandbox-capsule.md:557` and `docs/coverage/PRODUCT-TECH-REPORT-2026-12-10.md:207`
  relabel **F1/F2/F3** as "资源/依赖安装", "升级/回滚", "算子安装"; `docs/design/test-spec-desktop.md:170-172`
  defines F1 = kill the installer, F2 = corrupt `registry.json` / delete the source, F3 = rename the
  profile. Three documents, three meanings for the same gate labels.
- The closure ledger records this as fixed without an owner act:
  `docs/coverage/AUDIT-CLOSURE-2026-12-10.md:38` ("P0-12 … FIXED … F6=stock-5.12.67 upgrade") and
  `:104`. No owner record authorises the renumber: `docs/design/protocols/APPROVAL-2.4.json`
  lists only segment-plan wording, asset link/mode, capsule-id derivation and one SDK field name.

**Why it blocks.** The 6.0.0 release gate (`docs/design/test-spec-desktop.md:499`,
`docs/coverage/HANDOVER-2026-12-10.md:137`) is stated in terms of F1–F3/F5 green and F4/F6 recorded
red. With three competing definitions an executor cannot say which case discharges F6; the real F6
(disk full / concurrent `operd`, TC-DSK-034/035) has no gate owner, and stock-5.12.67 is at once a
6.0.0 scenario and a "6.1.0 gate".

**Acceptance test.** One F table is authoritative and quoted verbatim by §5.3 and the handover;
`git grep -n "F6" docs/design/test-spec-desktop.md docs/coverage/HANDOVER-2026-12-10.md
docs/design/sandbox-capsule.md docs/coverage/PRODUCT-TECH-REPORT-2026-12-10.md` yields only
disk-full/concurrent for F6, and stock-5.12.67 appears only as F2b with a single milestone.
Either restore HANDOVER-2026-12-09 §7.5 numbering or attach the owner's signed renumber to
`docs/coverage/AUDIT-CLOSURE-2026-12-10.md`.

---

## 2. P1 — open

### P1-1 The audited commit is no longer recorded; the product report's cross-reference dangles

- `docs/coverage/HANDOVER-2026-12-10.md:9-10`: "Commit: the audited HEAD (`git rev-parse HEAD` at
  audit start). This file does not embed its own sha". Not self-hashing is correct, but the *audit
  snapshot* (`e227660b8`) is then recorded nowhere.
- `docs/coverage/PRODUCT-TECH-REPORT-2026-12-10.md:5`: "仓库快照：以 `git log -1` 为准（完整 40 位 sha
  与 `docs/coverage/HANDOVER-2026-12-10.md` §0 一致）" — §0 contains no 40-hex sha, so the pointer
  resolves to nothing.
- `docs/coverage/AUDIT-CLOSURE-2026-12-10.md:143-161`: most commit cells are `?`.

**Acceptance.** HANDOVER §0 records `audit snapshot: <40-hex>`; the product report cites the same
literal; `git grep -n "e227660b8" docs/coverage/HANDOVER-2026-12-10.md` hits.

### P1-2 The handover and product report claim four audit classes at r1–r6, but the test lane has no r6

- `docs/coverage/HANDOVER-2026-12-10.md:111`: "四类审计（doc/plan/test/code）已完成 r1–r6".
- `docs/coverage/PRODUCT-TECH-REPORT-2026-12-10.md:216`: same claim.
- `ls docs/coverage`: `audit-test-*.md` stops at `audit-test-r5-2026-12-10.md`;
  `docs/coverage/AUDIT-CLOSURE-2026-12-10.md:161` is the last test row and it is r5.

**Acceptance.** Add `audit-test-r6-2026-12-10.md`, or narrow the claim to "doc/plan/code r1–r6,
test r1–r5" and add the missing ledger row.

### P1-3 Status vocabulary and run-record schema are still divergent (r4 P1-5 / r5 P1-4, unfixed)

- `docs/design/test-spec-desktop.md:3` — "exactly `pass | fail | blocked | not_run`".
  `:140` — "`pass`, `failed`, `blocked`, `not_run`" (same document, two spellings).
  `docs/design/test-spec-sandbox.md:572` — "`passed`, `failed`, `blocked`, `skipped`".
- Run records: `docs/design/test-spec-desktop.md:103-104` uses
  `{id, started_at, host, commit, result, exit_code, artifacts[]}`;
  `docs/design/test-spec-sandbox.md:563-572` uses
  `{case, commit, os, layer, status, expected, command, artifacts, assertions}`.
- Consequence: the two 107-case suites cannot be merged into one release report, and the desktop
  record carries no rerunnable `command`, which `HANDOVER-2026-12-09.md:155` requires for every
  finding.

**Acceptance.** One enum and one `case.json` schema, identical in both specs;
`git grep -n "pass | fail | blocked"` returns nothing.

### P1-4 The CF fixture tree is not in the audited commit

- `docs/design/sandbox-capsule.md:497-500` requires `tests/fixtures/protocols/<CF-id>/` and states
  "A CF without a fixture is `not_run`, never `pass`"; §19 M1 (`docs/design/sandbox-capsule.md:535-546`)
  names the CF fixtures the M1 gate runs.
- At `e227660b8`, `git status --porcelain` shows `?? tests/fixtures/protocols/` (11 CF directories)
  and `?? operon/assets/`, so a clean checkout cannot run the M1 CF gate; the "fixtures exist" claim
  is true only in this dirty worktree.

**Acceptance.** Commit the fixtures (or mark the unmapped CFs `planned-Mx` with a named owner in
§7.6 and stop citing a fixture root absent from the commit); `git status --porcelain` is empty at
the audited commit.

### P1-5 The T118 six-operator replay — an explicit 6.0.0 gate item — has no case

- `docs/coverage/HANDOVER-2026-12-10.md:128`: "六算子回放（T118）在 6.0.0 门禁用平台接口重建".
- `HANDOVER-2026-12-09.md:182` (§7.1.7) and `:187-188` (§7.2) require the
  `workspace/T118-6X18-INTERFACE/graphs/t118_survey.graph.json` run with six operators and
  `bsa_ra` shape `[58,2]`.
- `grep -n "T118\|bsa_ra" docs/design/test-spec-desktop.md` returns only `:71` (a cross-reference
  in the scope text). The nearest case, TC-DSK-125 (`:386`), is a canvas edit/save/reload/compile
  case, not a run with outputs. No case captures job id, output path or `[58,2]`.

**Acceptance.** Add one case under C-DSK-12 or C-DSK-14 with the graph path, the six operator
names, the `bsa_ra` `[58,2]` assertion, and the platform-API-only route.

### P1-6 Four §7 E2E clauses still have no executable case

| Clause | Requirement | State |
|---|---|---|
| `HANDOVER-2026-12-09.md:182` | post-update six-operator graph → `complete` | covered only by P1-5's missing case |
| `HANDOVER-2026-12-09.md:194` | remote 1–2 operator run, job id/path/sha256 | no case: TC-DSK-143 (`:293`) connects, TC-145/146 (`:387-388`) prepare/link only |
| `HANDOVER-2026-12-09.md:195` | SSH unreachable/auth failure returns raw text | no case; TC-225 (`:390`) forces a payload failure, not an SSH failure |
| `HANDOVER-2026-12-09.md:204` | run a real task in `core` and `openmm81` | no case: TC-100..105 (`:250-255`) cover layout/marker/lock/check/remove/migration only |

`HANDOVER-2026-12-09.md:201` (`pip check`, import sampling) is only partially covered by
TC-DSK-101's fingerprint check (`:251`).

**Acceptance.** One case per row (or an explicit `blocked`+milestone+owner entry in §7), traced
from the table.

---

## 3. P2 — open

- **P2-1** D-1 owner status contradicts itself: `docs/design/test-spec-desktop.md:29` says "owner
  decided 2026-12-10", `:571` says "owner decision pending". Fix the §7 row.
- **P2-2** Proxy traceability is half-closed: TC-DSK-210..213 (`:361-364`) now say "M4 实现" and the
  prose at `:366`/`:377` marks them blocked, and `docs/design/sandbox-capsule.md:432` adds
  `network.proxy` to M4 — but the handover M4 row (`docs/coverage/HANDOVER-2026-12-10.md:101`) has
  no proxy deliverable/gate (r5 P1-1).
- **P2-3** CF-11 row `docs/design/test-spec-sandbox.md:649` still lists SBX-010/013/064 (capsule
  path cases) with SBX-125; SBX-094 (host-path link) appears only in the prose at `:662`. The
  normative case SBX-125 (`:367`) exists, so coverage holds but traceability is noisy (r4 P1-4).
- **P2-4** Same-version force: TC-DSK-220..223 (`:372-375`) stay `blocked`; the spec itself records
  `up_to_date` and no `force` parameter (`:366`), and no owner decision is recorded (r5 P1-2).
- **P2-5** Remote cases remain prose: TC-DSK-145/146/225 (`:387-390`) give no method/path/status,
  against `HANDOVER-2026-12-09.md:172` ("记录 method/path/status") (r5 P1-5).
- **P2-6** The §18 strict-build row still has no runtime-compatibility case; `SBX-122` checks repo
  version consistency only (r4 P1-7).

---

## 4. Closure of earlier findings at `e227660b8`

| Source | Finding | State | Evidence |
|---|---|---|---|
| r5 P0-1 | F4/F6 redefined, F6 misidentified | **OPEN** | §1 P0-1 |
| r4 P1-8 / r5 "F4/F6" | same item | **OPEN** | §1 P0-1 |
| r5 P1-1 | proxy configuration has no gate | **PARTIAL** | P2-2 |
| r5 P1-2 | same-version force unimplemented, no decision | **PARTIAL** | P2-4 |
| r5 P1-3 / r4 P1-4 | CF-11 traceability | **PARTIAL** | P2-3 |
| r5 P1-4 / r4 P1-5 | status vocabulary and run-record schema | **OPEN** | P1-3 |
| r5 P1-5 | remote coverage rows are prose | **PARTIAL** | P2-5 |
| r5 §18 / r4 P1-7 | strict-build compatibility case missing | **OPEN** | P2-6 |
| r4 P1-3 | apply route / `installer_not_trusted` | **CLOSED** | `docs/design/test-spec-desktop.md:273` (TC-122: 400 `installer_not_trusted`) |
| r4 P1-2 | same-version force | **PARTIAL** | P2-4 |
| r3 P0-a | archive tests asserted overwrite/link materialization | **CLOSED (red by design)** | 5 failed, verified above |
| r3 P0-b | F5 restore absent (405) | **CLOSED (spec), product red** | TC-DSK-082 `blocked` (`:232`); gap `:560` |
| r3 P0-c | stock 5.12.67 destructive | **CLOSED (spec), product red** | TC-DSK-022 (`:159`), handover `:140` |
| r3 P0-d | zero executed cases | **N/A** | specification-first |

---

## 5. Verification matrix

### 5.1 The 16 desktop requirements (`HANDOVER-2026-12-09.md` §7.1 + §7.2 + §7.4 = 8 + 2 + 6)

| # | Requirement | Case(s) | State |
|---|---|---|---|
| 7.1.1 | download + URL/time/sha256 | TC-DSK-010 (:147) | covered |
| 7.1.2 | install over 5.13.5 | TC-DSK-020 (:157) | covered |
| 7.1.3 | bootstrap 6.0.0, `current` | TC-DSK-020 (:157), TC-130 (:281) | covered |
| 7.1.4 | old tree + stable roots unchanged | TC-DSK-020/023 (:157,:160) | covered |
| 7.1.5 | env marker `operon-environment.json` | TC-DSK-100/101 (:250-251) | covered |
| 7.1.6 | `/api/resources` ≥20 incl. core | TC-DSK-110 (:261) | covered |
| 7.1.7 | six-operator graph → `complete` | — | **missing (P1-5)** |
| 7.1.8 | uninstall `--keep-data` | TC-DSK-050 (:201) | covered |
| 7.2.1 | T118 graph submitted via platform | — | **missing (P1-5)** |
| 7.2.2 | per-operator output vs baseline (`bsa_ra` [58,2]) | — | **missing (P1-5)** |
| 7.4.1 | layout under `<STABLE_ROOT>` | TC-DSK-073/100 (:223,:250) | covered |
| 7.4.2 | interpreter `check` | TC-DSK-103 (:253) | covered (route divergence D-3) |
| 7.4.3 | `pip check` + dependency fingerprint | TC-DSK-101 (:251) | **partial** (P1-6) |
| 7.4.4 | resources two-element, never ready | TC-DSK-110/114 (:261,:265) | covered |
| 7.4.5 | statuses + `migrated_from` idempotence | TC-DSK-100/105 (:250,:255) | covered |
| 7.4.6 | run core + openmm81 real task | — | **missing (P1-6)** |

The brief's "16" is reproducible as 8 (7.1) + 2 (7.2) + 6 (7.4). Section 7.3 (4 clauses) and 7.5
(F1–F6) are audited separately: 7.3.1 is covered by TC-143 (:293), 7.3.2 by TC-143, 7.3.3/7.3.4
have no case (P1-6); F1–F3/F5/F6 are covered by TC-030..035, TC-202, TC-082 (with F6 still
mislabelled, P0-1) and F4 has no case (see P0-1/P2).

### 5.2 The 22 CFs

`docs/design/sandbox-capsule.md:470-491` contains exactly 22 rows (CF-1…CF-22, verified
mechanically); `docs/design/test-spec-sandbox.md:637-660` maps all 22 to cases — 19 `mapped`, 3
`planned`: CF-3 → SBX-120 (M5), CF-10 → SBX-121 (M1), CF-21/CF-22 → SBX-123/124 (M1). No CF is
unmapped or silently green; the planned rows say "planned, not green" (`:665`). Coverage is
therefore 22/22 at the design level, but the fixture prerequisite is uncommitted (P1-4).

### 5.3 Counts, matrix, red labels

- Desktop: 107 unique `TC-DSK-*` IDs (110 mentions; 3 cross-references). Handover `:125` says 107.
- Sandbox: 107 unique `SBX-*` IDs; handover `:126` decomposes 90 base + 11 matrix + 2 security +
  1 asset-link + 3 workspace = 107. Both verified mechanically.
- Environment matrix: 11 local / 20 remote in TC-143 (`:293`), `:392-393`, SBX-110
  (`docs/design/test-spec-sandbox.md:360`) and handover `:128` — consistent.
- Red labels: F5 → `blocked` + 405 (TC-082 `:232`); stock 5.12.67 → explicit "destructive/refused
  before M2.5, record that exact red evidence" (TC-022 `:159`); archive → 5 red, verified;
  sibling workspace → 2 red, verified. No case claims green for any of them.

### 5.4 Grammar, platform rule, xfail

- Run-record grammar with `command`/`status`/`expected`/`assertions` exists in
  `docs/design/test-spec-sandbox.md:563-572`; the desktop record lacks `command`/`assertions`
  (P1-3).
- Platform-only rule: `docs/design/test-spec-desktop.md:15` and `docs/coverage/HANDOVER-2026-12-10.md:155`.
- No xfail in the two audited files. Repo-wide xfail exists elsewhere
  (`tests/test_library_install_500.py:363`, `tests/test_mcp_source_passthrough.py:47,84`,
  `tests/test_audit_fixes.py:88`) but it does not mask any of the seven required reds.

---

## 6. Re-audit exit criteria

A PASS requires: P0-1 closed with one authoritative F table and an owner record for any renumber;
P1-1..P1-6 closed with the acceptance tests above; the audit snapshot recorded as a 40-hex literal;
and `git status --porcelain` empty at the audited commit. The docs-only fixes in `e227660b8` are
real (protocol 2.4 freeze, CF fixture grammar, count alignment); the F-numbering and the missing
T118/run cases keep the round at REJECT.
