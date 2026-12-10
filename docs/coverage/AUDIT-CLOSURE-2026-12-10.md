# Audit closure ledger — 2026-12-10

Tracks every P0/P1 from the 2026-12-10 audits, their r2 re-audits, and the v21 architecture
reviews. States: **FIXED** (verified in this tree), **RED-BY-DESIGN** (spec/test written,
implementation is an explicit milestone deliverable; the red result is the expected evidence),
**PLANNED-Mx** (work package and exit gate in handover §4.1), **OWNER** (needs the owner),
**N/A** (expected state, not a defect). Re-audit re-checks FIXED rows and re-classifies the rest.

## 1. `audit-doc-2026-12-10.md` (r1) — REJECT

| ID | State | Evidence |
| --- | --- | --- |
| P0-1 plan artifact split | FIXED | design §6: one plan tree `manifest.json` + `graph.json`; no `sandbox.json` |
| P0-2 capsule SDK variant | FIXED | SLOT §5 slot-owned; capsule declares `required_sdk_sha256` only |
| P0-3 CF catalogue | FIXED | design §17 CF-1…22; sandbox §7.6 rewritten to the same 22 rows |
| P0-4 transfer arithmetic | FIXED | REMOTE §3 formula; design §3 |
| P0-5 asset naming | FIXED | ASSET-MANIFEST-v1; `Operon-assets/`, `operon/assets/`, `needs_assets` |
| P1-3 stale counts | FIXED | handover §5 states desktop 123 rows, sandbox 107 rows |
| P1-4 SBX-100…112 | FIXED | handover §5 enumerates the real IDs |
| P1-6 snapshot identity | FIXED | handover §0 + `protocols/freeze.json`; file does not hash itself |
| P1-14 desktop dangling refs | FIXED | CF → §17, §27 → §19, proxy → §16, restore → API-P0-7 |

## 2. `audit-plan-2026-12-10.md` (r1) — REJECT

| ID | State | Where |
| --- | --- | --- |
| P0-01 plan split | FIXED | design §6, CAPSULE |
| P0-02 `.sha/` required | FIXED | design 2.4, CAPSULE §5, D17 |
| P0-03 receipt inconsistent | FIXED | RECEIPT 2.4; design §7.2/7.3 |
| P0-04 asset-store naming | FIXED | ASSET-MANIFEST-v1 + rename in design/specs |
| P0-05 freeze incomplete | FIXED | five protocols frozen; PROTOCOL-STATUS; M1-0 gate |
| P0-06 M1 CF gate cannot run | PLANNED-M1 | CAPSULE §8 V1–V5 vectors + per-CF fixtures CF-2/5/8/9/10/11/12/18/21/22 in the M1 exit gate |
| P0-07 CF contradictory | FIXED | design §17 + sandbox §7.6 |
| P0-08 tag already used | OWNER | D18: no more moves; old v6.0.0 assets void; owner picks the release tag |
| P0-09 interpreter pool contradicts no-uv | PLANNED-M1 | §4.1 M1: pools from manifests |
| P0-10 slots not packaged | PLANNED-M3 | §4.1 M3 slot builder |
| P0-11 workspace unsafe | FIXED spec / RED-BY-DESIGN code | design §14; sibling resolver test red; M2.5 |
| P0-12 F1–F6 unmapped | FIXED (r9 wording aligned) | authoritative table = desktop §3.3: F1 installer kill, F2 upgrade/rollback, F3 profile rebuild, F4 remote (6.1.0), F5 restore, F6 disk-full/operd (6.1.0); stock 5.12.67 = REL-F2b, M2.5 gate |
| P0-13 scope overrun | FIXED | §1 D15 default `M0+M1+M2+M2.5` |

## 3. `audit-test-2026-12-10.md` (r1) — REJECT

| ID | State | Evidence |
| --- | --- | --- |
| P0-a archive tests assert opposite | RED-BY-DESIGN | five rejection tests in `tests/test_archive_extraction.py`; no xfail; 5 failed at this commit; green only at M2 |
| P0-b F5 route absent | PLANNED-M2.5 | contract design §3; TC-DSK-082 stays `blocked` |
| P0-c stock 5.12.67 destructive | PLANNED-M2.5 | §4.1 M2.5 F2b non-destructive/repair |
| P0-d zero executed cases | N/A | specification-first; execution starts at M1 (`docs/evidence/6.0.0/`) |
| missing #7/#12/#13 | FIXED spec | TC-DSK-225, TC-DSK-125, SBX-113 |
| partial #3/#4/#8/#11/#16 | FIXED spec / PLANNED-M5 | TC-DSK-224, TC-DSK-095, TC-DSK-145/146, SBX-110/114 |
| env count 11 vs 20 | FIXED | TC-143 counts 20 remote + 11 local classes; SBX-110 authoritative |
| F1/F2/F4 fidelity | FIXED | TC-030 stable-root hash, TC-031 rerun repair, TC-043 forced fail, D-4 note |
| grammar/status | FIXED | single vocabulary `pass/fail/blocked/not_run` in desktop §0 and §5.1 |
| platform-only rule | FIXED | explicit rule in desktop §0 |

## 4. `audit-test-r2-2026-12-10.md` — REJECT

| ID | State | Evidence |
| --- | --- | --- |
| P0-1 archive still green | RED-BY-DESIGN | `pytest tests/test_archive_extraction.py -q` must show 5 failed; see §3 P0-a |
| P0-2 update route | FIXED | TC-DSK-220/224 now `GET /api/v1/updates/check` (`control_api.py:1069`) |
| P1 CF map rows | FIXED | CF-3 → SBX-120 (planned), CF-10 → SBX-121 (planned), CF-11 → SBX-010/013/064 |
| P1 §18 strict-build row | FIXED | SBX-122 added |
| P1 sandbox counts/IDs | FIXED | 107 rows; IDs `SBX-100/101, SBX-110…114, SBX-120…125` in handover §5 and §3.21 text |
| P1 F4 softening | FIXED | D-4 note: remote-unavailable = `blocked`, never `pass` |
| P2 HANDOVER counts | FIXED | handover §5 rewritten |
| P2 CF section ref | FIXED | desktop `CF-n` footer points at §17 |

## 5. `audit-code-2026-12-10.md` (r1) — REJECT

| ID | State | Evidence |
| --- | --- | --- |
| P0 workspace resolver | FIXED spec / RED-BY-DESIGN code | design §14; `test_sibling_workspace_resolves` red; M2.5 |
| P1-1 `InstallFiles.cs` | FIXED | handover §7 |
| P1-2 wrong commits | FIXED | handover no longer cites them |
| P1-3 lock model | FIXED | design M1 "existing locks stay; single model = contract" |
| P1-4 stats | FIXED | handover §5 |
| P1-5 SBX coverage count | FIXED | handover §5 |
| P1-6 uninstall ordering | FIXED spec / PLANNED-M2.5 | design §14; §4.1 M2.5 migrates before `CleanVersion` |
| P1-7 inventory | FIXED | handover §7/§9 lists handover, six reviews, four audits, r2 reports, guards, ledger |
| P2 `version.py` claim | FIXED | design §2 says planned for M1, not present |
| P2 old-tree retention scope | FIXED | design §14 scopes retention to upgrade only |

## 6. `audit-code-r2-2026-12-10.md` — REJECT

| ID | State | Evidence |
| --- | --- | --- |
| P0-1 M2.5 gate self-proving | RED-BY-DESIGN | TC-DSK-072 now expects the sibling contract; `tests/test_stable_roots.py::test_sibling_workspace_resolves` fails today, so the gate cannot pass before M2.5 |
| P1-1 "three expected XFAIL" | FIXED | five red rejection tests, no xfail; handover §0 corrected |
| P1-2 sandbox 90 vs 106 | FIXED | sandbox §5/handover §5: 107 rows |
| P1-3 SBX ID ranges | FIXED | handover §5 + sandbox §3.21 text |
| P1-4 freeze cannot verify signature | FIXED wording | PROTOCOL-STATUS + handover §0 say the gate compares hashes; signature is a human step |
| P1-5 uninstall APP_ROOT vs environments | FIXED spec | design §14: keeps `data/library`, `data/environments`, workspace sibling, assets |
| P2-1 chmod guard | FIXED | `skipif(os.name == "nt")` on the migration-failure test |
| P2-2 §9 inventory | FIXED | handover §7/§9 list all reports, guards, ledger |

## 6b. `audit-plan-r2-2026-12-10.md` — REJECT

| ID | State | Evidence |
| --- | --- | --- |
| P0-1 tag policy unresolved | FIXED spec / OWNER | design D18 and handover §2 now say tags are immutable; legacy `v6.0.0` (7488644) stays, the new release tag is the owner's pick |
| P0-2 receipt contract contradicted RECEIPT-STATE-v1 | FIXED | design §7.2 uses exactly `run_started|run_completed|run_failed|run_cancelled|run_superseded` with `step_id:null`; CAS is `(epoch, head_seq)` |
| P0-3 M2.5 gate tests asserted old behavior | FIXED | TC-DSK-072 states one sibling contract; TC-DSK-022 expects post-M2.5 success and records today's destructive result as red evidence |
| P0-4 F1–F6 mapping conflict | FIXED | desktop §5.3: 6.0.0 needs F1–F3 + F5; F4/F6 are 6.1.0 gates and recorded red |
| P0-5 slot packaging order conflict | FIXED | design §4.1 M1 keeps only the SDK-slice builder; slot packaging is M3; handover M1/M3 rows match |

## 7. Standing v21 architecture reviews

| Report | Verdict then | Now |
| --- | --- | --- |
| `arch-review-impl-2026-12-10.md` | 12 P0 / 9 P1 | P0s folded into 2.2–2.4; P1-08/12 → M1/M4 packages |
| `arch-review-protocol-2026-12-10.md` | 8 P0 / 3 P1 | identity/anchoring/limits folded; link portability → M5 |
| `arch-review-risk-2026-12-10.md` | 30 fixed in place | folded |
| `arch-review-adversary-2026-12-10.md` | REJECT | all five must-fix items folded into 2.2/2.3 |
| `arch-review-impl-v21-2026-12-10.md` | APPROVE with P1s | P1-01/03/06/07/08 folded; P1-02/05 → M1 fixtures; P1-04/09/10/11 → M1/M3 |
| `arch-review-protocol-v21-2026-12-10.md` | APPROVE with P1s | P1-01/02/04/05 folded; P1-03/06 → M1 fixtures/matrix |
| `arch-review-adversary-v21-2026-12-10.md` | REJECT (22 P0 / 18 P1) | folded per design 2.4 "What changed"; remaining P1s are M1/M5 gate items |

## 8. Owner decisions still pending

| Decision | State |
| --- | --- |
| D15 6.0.0 scope (`M0+M1+M2+M2.5` default) | OWNER sign-off |
| Release tag (v6.0.0 was moved; D18) | OWNER |
| Product technical report and handover cross-links | lead, after audits PASS |

## 9. Re-audit protocol

1. Commit the doc/test/design tree; dispatch the same four audit subagents against that commit.
2. Only PASS closes §1–§6; a r3 REJECT adds rows here with the new evidence.
3. Guard scripts (`scripts/guard_api.py`, `scripts/guard_adversarial.py`, `scripts/guard_release.py`)
   now exist, run from `scripts/release_gate.py`, and PASS on the clean tree; they must be re-run
   after every change that touches update, library, receipt or asset paths.


## 10. 审计轮次台账（人工维护）

| 轮次 | commit | doc | plan | test | code | 说明 |
| --- | --- | --- | --- | --- | --- | --- |
| r1 | `adf1f9d30` 前后 | 2 P0/9 P1 | 13 P0/16 P1 | — | 12 P0/9 P1 | 初版设计 |
| r2 | `f33d652a9` | REJECT 4 P0/11 P1 | — | — | — | 冻结前 |
| r3 | `6bf34dfd8` | REJECT 2 P0/5 P1 | REJECT 3 P0 | REJECT | REJECT | 交付线 |
| r4 | `044d4372c` | REJECT 2 P0/12 P1 | REJECT 3 P0/12 P1 | REJECT 1 P0/15 P1 | REJECT 0 P0/6 P1 | M1/M2 起始前 |
| r5 | `1addbc5fc` | REJECT 2 P0/5 P1 | REJECT 2 P0 | REJECT 1 P0/8 P1 | REJECT 0 P0/6 P1 | F 表收口 |
| r6 | `ae5bcf161` | REJECT | REJECT | REJECT | REJECT 0 P0/6 P1 | 六列/传输/台账 |
| r7 | `e227660b8` | REJECT 2 P0/7 P1 | REJECT 4 P0/13 P1 | REJECT 0 P0/5 P1 | REJECT 0 P0/8 P1 | 拓扑规则 |
| r8 | `fe33914b2` | REJECT 2 P0/7 P1 | — | REJECT 0 P0/5 P1 | — | T118/E2E 用例 |
| r9 | `53d873aa7b4d0f3783e3ec255bf5d88713fca054` | REJECT 2 P0/10 P1/8 P2 | REJECT 4 P0/13 P1 | REJECT 0 P0/5 P1 | REJECT 0 P0/6 P1 | F1/F3、错误码、guard 脚本、台账 |
| r10 | `39658fa417969277eab43bf26a0405aa3350f010` | REJECT 0 P0/9 P1 | FAIL 6 P0/10 P1 | REJECT 0 P0/9 P1 | REJECT 0 P0/7 P1 | 六列表、M0、guard 入 gate、E2E 表 |
| r11 | `（r11 修复提交）` | REJECT 0 P0/11 P1 | FAIL 1 P0/10 P1 | REJECT 0 P0/11 P1 | 审计中 | 平台路由、负例 guard、E2E 入 HEAD |

规则：每轮四份报告都写“对哪个 commit 审计”的完整 40 位 sha；对同一 commit 全 PASS 才冻结交付；
有 P0 时不得把同一行改称 FIXED，必须换成下一轮 commit 并留旧行。
