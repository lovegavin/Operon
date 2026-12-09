# Audit closure ledger — 2026-12-10

Tracks every P0/P1 from the four 2026-12-10 audits plus the standing v21 architecture reviews.
States: **FIXED** (verify in tree), **PLANNED-Mx** (explicit work package and gate, handover
§4.1), **OWNER** (needs the owner), **N/A** (finding is expected state, not a defect).
Re-audit must re-check each FIXED row and re-classify each PLANNED row against the new commit.

## 1. `audit-doc-2026-12-10.md` — REJECT

| ID | State | Evidence |
| --- | --- | --- |
| P0-1 plan artifact split | FIXED | design §6/§7: one plan tree (`manifest.json`+`graph.json`), no `sandbox.json`; CAPSULE §1 |
| P0-2 capsule SDK variant | FIXED | design "What changed in 2.4", D14 deleted; SLOT §5 slot-only; no capsule `sdk/` |
| P0-3 CF undefined/double-numbered | FIXED | design §17 CF-1…22; sandbox §7.6 rewritten to the same 22 rows |
| P0-4 transfer arithmetic | FIXED | REMOTE §3 formula (`segments=clamp(ceil(size/64MiB),2,8)`, `chunk=ceil(size/segments)`); design §3 |
| P0-5 pool naming | FIXED | ASSET-MANIFEST-v1; `Operon-assets/`, `operon/assets/`, `needs_assets`, `/api/v1/assets` |
| P1-1 `install_files.py` | FIXED | handover §7 names `installer/InstallFiles.cs` |
| P1-2 `test_installation_layouts.py` | FIXED | handover §0 uses `tests/test_archive_extraction.py` + the gate script |
| P1-3 stale counts | FIXED | handover §5: 564 lines/106 rows desktop, 692 lines/90 rows sandbox (recounted at this commit) |
| P1-4 SBX-100…112 | FIXED | handover §5 lists the actual IDs: 091…094, 100/101, 110…114 |
| P1-5 handover contradictions | FIXED | handover rewritten; §5 says spec-level red, §9 says unexecuted |
| P1-6 snapshot identity | FIXED | handover §0 (commit + six hashes); `protocols/freeze.json` |
| P1-7 v21 folded claim | FIXED | handover §9 lists the six reviews and their residual state |
| P1-8 `receipt.jsonl` vs `events.log` | FIXED | design §1/§2 `receipt/events.log`; no `receipt.jsonl` left |
| P1-9 `result_sha256` undefined | FIXED | design uses `output_sha256`/`tree_sha256` per RECEIPT §2; no undefined hash |
| P1-10 `.sha/`, `sandbox_sha256` self-hash | FIXED | design §7.1 five digests; no `.sha/`/`sandbox_sha256` references |
| P1-11 trust enum | FIXED | design uses `built-local|imported|returned` (CAPSULE §4) |
| P1-12 anchor/`executed_by` names | FIXED | design §7.4 tuple `(epoch, head_seq, head_sha256)`; RECEIPT line has `executed_by` |
| P1-13 M1 gate four protocols | FIXED | `scripts/check_protocol_status.py` checks five + design + status |
| P1-14 desktop dangling refs | FIXED | CF → §17, §27 → §19, proxy → §16, restore id API-P0-7 |
| P1-15 sandbox design 7.1 | FIXED | C-SBX-03 traces to design §7 |
| P1-16 false coverage claim | FIXED | text points at SBX-094 + CF-13/CF-17 fixtures |
| P1-17 ZH D5 duplicate | FIXED | ZH §22 has one D5 |

## 2. `audit-plan-2026-12-10.md` — REJECT

| ID | State | Where |
| --- | --- | --- |
| P0-01 plan split | FIXED | design 2.4 §6, CAPSULE |
| P0-02 `.sha/` required | FIXED | design 2.4, CAPSULE §5, D17 |
| P0-03 receipt inconsistent | FIXED | RECEIPT 2.4 states + run events; design §7.2/7.3 |
| P0-04 asset-store naming | FIXED | ASSET manifest + rename in design/specs |
| P0-05 freeze incomplete | FIXED | PROTOCOL-STATUS, freeze.json, M1-0 gate |
| P0-06 M1 CF gate cannot run | PLANNED-M1 | fixtures V1–V5 in §4.1 M1 exit gate |
| P0-07 CF contradictory | FIXED | design §17 + sandbox §7.6, 22 rows |
| P0-08 tag already used | OWNER | D18 policy: no more moves; old v6.0.0 assets declared void; owner to pick the release tag |
| P0-09 interpreter pool contradicts no-uv | PLANNED-M1 | §4.1 M1: pools from manifests, no `uv` |
| P0-10 slots not packaged | PLANNED-M3 | §4.1 M3 slot builder |
| P0-11 workspace unsafe | FIXED spec, PLANNED-M2.5 code | design §14; §4.1 M2.5 resolver P0 |
| P0-12 F1–F6 unmapped | FIXED | §4.1 gates list F1/F2/F3/F5 (M2.5), F4/F6 (6.0.1) |
| P0-13 scope overrun | FIXED | §1 D15 default `M0+M1+M2+M2.5`; table §4.1 |
| P1-01…P1-16 | see §5 | each folded as FIXED/PLANNED/OWNER below |

## 3. `audit-test-2026-12-10.md` — REJECT

| ID | State | Evidence |
| --- | --- | --- |
| P0-a archive tests assert opposite | FIXED | three `xfail(reason=…D17)` in `tests/test_archive_extraction.py`; red until M2 |
| P0-b F5 route absent | PLANNED-M2.5 | contract in design §14; route in §4.1 M2.5; TC-DSK-082 stays blocked |
| P0-c stock 5.12.67 destructive | PLANNED-M2.5 | §4.1 M2.5 F2b non-destructive/repair |
| P0-d zero executed cases | N/A | specs are specification-first; execution starts at M1 (evidence path `docs/evidence/6.0.0/`) |
| missing #7/#12/#13 | FIXED | TC-DSK-225, TC-DSK-125, SBX-113 added |
| partial #3/#4/#8/#11/#16 | FIXED spec, PLANNED-M5 | TC-DSK-224, TC-DSK-095, TC-DSK-145/146, SBX-110/114 |
| env count 11 vs 20 | FIXED explanation | handover §5: 20 remote nodes × 11 local environment classes; TC-143 counts local entries |
| F1/F2/F4 fidelity | FIXED | TC-030 stable-root hash, TC-031 rerun repair, TC-043 forced fail, D-4 note |
| CF map / §18 row | FIXED | sandbox §7.6 rewritten; design §18 row present |
| grammar/status | FIXED | desktop §5.1 statuses `pass/fail/blocked/not_run` |
| P2 counts | FIXED | handover §5 |

## 4. `audit-code-2026-12-10.md` — REJECT

| ID | State | Evidence |
| --- | --- | --- |
| P0 workspace resolver | FIXED spec, PLANNED-M2.5 | design §14 resolver change; §4.1 M2.5 lists installer+`installation.py:317-318` |
| P1-1 `InstallFiles.cs` | FIXED | handover §7 |
| P1-2 wrong commits | FIXED | handover no longer cites them |
| P1-3 lock model | FIXED | design M1 "existing locks stay… single model means the lock contract" |
| P1-4 stats | FIXED | handover §5 |
| P1-5 SBX coverage count | FIXED | handover §5 lists actual IDs |
| P1-6 uninstall ordering | FIXED spec, PLANNED-M2.5 | design §14; §4.1 M2.5 migrates before `CleanVersion` |
| P1-7 inventory | FIXED | handover §7/§9 lists handover, six reviews, four audits, guards, ledger |
| P2 `version.py` exists claim | FIXED | design §2 "planned for M1, not present" |
| P2 old-tree retention scope | FIXED | design §14 scopes retention to upgrade; uninstall removes `APP_ROOT` |

## 5. Standing v21 architecture reviews

| Report | Verdict then | Now |
| --- | --- | --- |
| `arch-review-impl-2026-12-10.md` | 12 P0 / 9 P1 | P0s folded into 2.2–2.4; P1-08/12 → M1/M4 packages |
| `arch-review-protocol-2026-12-10.md` | 8 P0 / 3 P1 | identity/anchoring/limits folded; link portability in M5 |
| `arch-review-risk-2026-12-10.md` | 30 fixed | no open item |
| `arch-review-impl-v21-2026-12-10.md` | APPROVE with P1 | P1 items map to §4.1 M1/M2 |
| `arch-review-protocol-v21-2026-12-10.md` | APPROVE with P1 | idem |
| `arch-review-adversary-v21-2026-12-10.md` | REJECT | artifacts/fixtures are M1 deliverables; no silent acceptance |

## 6. Re-audit protocol

1. Freeze this commit; do not edit while an audit runs.
2. Give each auditor: this file, handover §0 hashes, `git rev-parse HEAD`.
3. Auditors report PASS/REJECT + P0/P1/P2 with file:line evidence; a PLANNED row may only be
   accepted if the milestone, owner, gate and test ID are named.
4. Fix P1s listed; repeat until all four PASS. Only then start M1 code.
