# Delivery-plan audit r4 — Operon 6.0.0

- Commit: `044d4372cc3b6b23f4dc4ea2ff7ef97f5408bcef` ("Close audit r3: decisions table, F4/F6 gates, protocol corrections")
- Scope: M0–M2.5 plan for 6.0.0 (D15 default), design rev 2.4, five frozen protocols, both test specs, `AUDIT-CLOSURE`.
- Method: independent read-only audit. No file other than this report was written; no commits.
- Gate run: `check_protocol_status.py` with Windows Python 3.12 → `PASS protocol status 2.4 (approved 2026-12-10 by owner)`, exit 0.

## 1. Verdict

**REJECT.** Three r3 P0s remain open in substance, even though several individual claims are now true:

- the M1 exit gate is still a different, smaller set than the design gate (CF-5 and CF-19 missing);
- the fixture contract is still split between `tests/fixtures/protocols/` and four sibling directories;
- F4/F6 still have two definitions and two milestone assignments, and `TC-DSK-040` still carries the `F4` label that the scope note says it does not have.

The r3 P1 ledger requirement also fails: `AUDIT-CLOSURE` has no r3 section at all, so none of the 13 r3 P1s is either fixed-and-recorded or ledgered with milestone + gate.

## 2. P0 — release-plan blockers

### P0-1 M1 exit gate still omits CF-5 and CF-19

- `docs/coverage/HANDOVER-2026-12-10.md:98` contents cell lists CF-2, CF-5, CF-8–CF-12, CF-18, CF-21, CF-22 but **not CF-19**; the same row's **exit gate** is `CF-2/8/9/10/11/12/18/21/22 green; lock-file generation test; resolver test; M1-0 PASS`.
- Design M1 requires `CF-2, CF-5, CF-8, CF-9, CF-10, CF-11, CF-12, CF-18, CF-19 (asset half), CF-21, CF-22` (`docs/design/sandbox-capsule.md:531-535`).
- Therefore an M1 implementation can pass the handover exit gate without the CF-5 lock/integrity work and without the CF-19 asset half. That is the same "gate can pass without its work" defect as r3 P0-1.
- The contradiction is explicit in the same file: `docs/coverage/HANDOVER-2026-12-10.md:196` says `tests/fixtures/protocols/` fixtures are built **in M2**, while `:98` puts them in M1 and design §17 says the CF fixtures are required for the M1 gate.
- `AUDIT-CLOSURE-2026-12-10.md:32` still describes P0-06 as `per-CF fixtures ... in the M1 exit gate`; the exit cell does not contain them, and the list omits CF-19.

**Fix:** make the M1 exit cell exactly the design gate (CF-2, CF-5, CF-8–CF-12, CF-18, CF-19 asset half, CF-21, CF-22), move the fixture authoring row to M1, add CF-19 to the contents list, and change `HANDOVER:196`/`AUDIT-CLOSURE:32` to match.

### P0-2 Fixture contract is still split

- Design §17: every CF test uses "the fixture in `tests/fixtures/protocols/`" (`docs/design/sandbox-capsule.md:492-495`; also `docs/design/protocols/CAPSULE-MANIFEST-v1.md:109`).
- The sandbox spec instead puts vectors V1–V5 in `tests/fixtures/protocols/` and the attack corpora in sibling directories: `tests/fixtures/capsules/`, `keys/`, `archives/`, `environments/`, `hosts/` (`docs/design/test-spec-sandbox.md:515-523`).
- The lead's claim that design §17 now says "the CF tables carry target cases and fixture files are authored by their Milestone row" is **not in the document**. `grep -n "authored by\|milestone row\|target cases\|fixtures/keys" docs/design/sandbox-capsule.md docs/design/protocols/*.md` returns only the old `tests/fixtures/protocols/` sentences at `sandbox-capsule.md:493,575`.
- The fixture directory is absent: `test -d tests/fixtures/protocols` → absent.

**Fix:** choose one contract — either one `tests/fixtures/protocols/<CF>/` tree with a `manifest.sha256`, or a documented split with the design amended — and add one target-case ID per CF.

### P0-3 F4/F6 still have two definitions and two milestones

`docs/design/test-spec-desktop.md` simultaneously says:

- F4 is `--force` desktop reinstall (table `:173`), and `TC-DSK-040` cites **F4** (`:191`);
- F4/F6 are 6.0.1 gates (`:494`);
- F4 is remote execution and F6 is the stock-5.12.67 upgrade path; both are **6.1.0** gates and `TC-DSK-040` is **not** F4 (`:501-503`);
- the nightly command runs `-Cases F1,F2,F3,F4,F6` (`:481`).

Design says F4 remote execution and F6 are 6.1.0 gates (`docs/design/sandbox-capsule.md:545-548`). Handover D15 says `6.0.1 = M3+M4 (+F4/F6)` (`docs/coverage/HANDOVER-2026-12-10.md:55`) but M4 says they stay red until 6.1.0 (`:102`). The F-table still defines F6 as disk-full/concurrent `operd` (`test-spec-desktop.md:175`), while the scope note redefines F6 as the stock-5.12.67 upgrade (`:501`), which is already the M2.5 F2b requirement.

So F4 is desktop-force or remote depending on the paragraph, and F6 is disk-full or stock-upgrade depending on the paragraph; the milestones are 6.0.0/6.0.1/6.1.0 in different places. This is r3 P0-2, not fixed.

**Fix:** one F-table with one trigger per ID, one milestone column, and no second definition in prose; replace `TC-DSK-040`'s F4 label with its real force-reinstall case number, and remove `F4/F6` from the 6.0.0 matrix command unless they are red-by-design rows with explicit expected failure.

## 3. P1 — plan integrity, traceability, delivery

### P1-1 r3 P1s are not ledgered

`AUDIT-CLOSURE-2026-12-10.md:97-105` has an `audit-plan-r2` section only. There is no r3 section: `grep -n "r3" AUDIT-CLOSURE` returns only the process note at `:130`. The r3 report recorded 13 P1s; at least P1-3 (sandbox §8.1 still says drafts are not frozen), P1-13 (handover snapshot hash stale), and P1-7 (`tests/test_version_consistency.py` absent) are visibly unfixed below. The PASS rule requires each to be fixed or ledgered with milestone + gate. **Fix:** add an r3 table with owner/milestone/gate/test per ID before the next audit.

### P1-2 Tag policy is recorded as OWNER but the texts still differ

`AUDIT-CLOSURE:124` says the release tag is `OWNER`; `HANDOVER:58,144` says the legacy `v6.0.0` is void and 6.0.0 takes a new owner-chosen tag; design D18 says tags are immutable from now on and the failed `v6.0.0` is never moved (`docs/design/sandbox-capsule.md:629-632`). That is now mostly coherent, but no owner decision is recorded, and the local tag `refs/tags/v6.0.0 = 748864494…` still exists. **Fix:** record the owner's chosen tag (or "new tag TBD, owner signs before release") in `AUDIT-CLOSURE` and the release report; do not use `v6.0.0` in any command.

### P1-3 M1-0 does not actually block the start of M1 code in the handover flow

Design: "Any drift stops M1" (`docs/design/sandbox-capsule.md:518-520`). Handover step 3 says to start M1 in order, with `M1-0 已 PASS` only in parentheses (`docs/coverage/HANDOVER-2026-12-10.md:183-184`); M1-0 also appears only in the M1 exit gate (`:98`). There is no ordered "run M1-0; if FAIL stop; if PASS start M1" step. **Fix:** add step 2b before M1: run `check_protocol_status.py`, record the PASS hash, then start M1; re-run before the M1 exit.

### P1-4 Handover snapshot hashes are stale

`HANDOVER:12-14` still records CAPSULE `261cf19d9413…` and ASSET `3ed218988f19…`. The gate currently reports CAPSULE `831aecf99e56…` and ASSET `d2d913b65565…` (design `149ee74dc3d6…`). **Fix:** update the snapshot table from `freeze.json` after the r3/r4 protocol corrections, or delete the duplicate table and point to `freeze.json`.

### P1-5 Sandbox spec §8.1 is still the stale draft narrative

`docs/design/test-spec-sandbox.md:653-680` still says "Protocol drafts are not frozen", "CF-1..CF-12 have names only", "No protocol fixtures", "Design document is being edited ... 633 lines". The protocols are frozen and `SBX-123`/`SBX-124` now exist (`:360-361`). The lead's claim that the C-SBX-01 row says "five red rejection tests (no xfail)" is not present in §8.1. **Fix:** rewrite §8.1 against 2.4; replace "not frozen"/"names only"/"no fixtures" with the actual gates; add the five red archive tests to C-SBX-01.

### P1-6 Slot packaging has no owner package or exit test

Design says the SDK-slice builder lands in M1 and slot packaging (`slot_main.py`, `operon_slot/`, `slots/<abi>/<ver>/`) is M3 (`docs/design/sandbox-capsule.md:531-535`). Handover M3 says "slot builder + `sdk/` release artifacts" (`HANDOVER:101`), but there is no task to put `slots/` into the app payload or installer: `scripts/package_release.py:147` still packages only `src`, `operon`, `operon_sdk`; no installer slot handling exists. **Fix:** add an explicit M3 packaging task (payload `slots/`, installer copy, uninstall `RemoveRootExceptWorkspace` handling) and an exit test that a slot is present and loadable after install.

### P1-7 Version-consistency work is named but not gated or implemented

`HANDOVER:98` says `check_version_consistency.py` will cover protocol values, slot set, and N/N-1. The script still checks only pyproject/frontend/desktop/installer/optional manifest (`scripts/check_version_consistency.py:53-61`); `tests/test_version_consistency.py`, named by design M1, is absent. **Fix:** specify the five protocol values, the slot set, and the N/N-1 matrix as test assertions, add the test file, and put it in the M1 exit gate.

### P1-8 Signing-key management is still only a bullet

M1 names "keyring/floor" and `cryptography`, but there is no key ceremony, offline custody, rotation/revocation drill, or test-key/production-key separation. `cryptography` is not a runtime dependency in `pyproject.toml`. The M1 gate cannot be run with production keys as written. **Fix:** add a key-management runbook (generate → sign → publish `keys.json`/`floor.json` → rotate/revoke), a test with two keys and a revoked key, and the runtime dependency/constraints change.

### P1-9 Release guard does not enforce the plan's own gates

Handover §8 says a 6.0.0 tag requires `check_protocol_status`, CF vectors, F1/F2/F3/F5, F2b, and both guards (`HANDOVER:134-140`). No work package updates `scripts/release_gate.py` to call those; `.github/workflows/release-gate.yml` still invokes only `release_gate.py` and a clean install. **Fix:** add the protocol/version/F-case checks to `release_gate.py`, make the workflow run them, and add a negative test where one check is red.

### P1-10 Handover has a broken fragment, duplicate headings, and Chinese/English duplicates

`HANDOVER:24` is an orphan sentence fragment ("tests, no xfail: ..."); `:108-109` has two `### 4.2` headings (English then Chinese); sections 4.2–7 and 9 are duplicated in Chinese. AGENTS requires technical documentation in English and stable anchors. **Fix:** keep one English section per heading, move Chinese to a translation file, delete the orphan.

### P1-11 Desktop spec still cites the 2026-12-09 handover

`docs/design/test-spec-desktop.md:24` defines F1–F6 as the failure-path table of `HANDOVER-2026-12-09.md` §7.5, while the current plan is `HANDOVER-2026-12-10.md`. **Fix:** repoint to 2026-12-10 §7.5 and remove the "reproduced verbatim" claim if it is not exact.

### P1-12 Scope vs timeline has no critical path, audit time, or release buffer

The 6.0.0 scope is M0+M1+M2+M2.5 (`HANDOVER:29,55`). Estimates are M1 10–14, M2 8–12, M2.5 10–14 working days (`:94-100`) = 28–40 sequential days, before four audits, two guard re-runs, the installer/payload re-cut, and the protocol/version checks. No calendar, parallelization, or buffer is stated. **Fix:** add a dated critical path (M1 → M2 → M2.5, installer work parallel where possible), reserve audit/guard/release days, and record the D15 owner sign-off as a start condition.

### P1-13 Capability registry is not ordered before the UI

Design M4 puts `capabilities/index.json` + schema + four adapters and the sandbox UI/API in the same package (`docs/design/sandbox-capsule.md:539-543`; `HANDOVER:102`), with parity test at the end. There is no "registry lands and parity passes before UI consumes it" gate. **Fix:** split M4 into M4a registry + parity and M4b UI, or add an ordering assertion to the M4 exit gate.

### P1-14 PLANNED rows do not consistently name a test ID

`AUDIT-CLOSURE:32` names per-CF fixtures but no case IDs; `:38` names M1 pools but no test; `:39` names M3 slot builder but no packaging test. The re-audit rule (`:129-130`) allows PLANNED only with milestone + owner + gate + test. **Fix:** add the exact case IDs (or future case names) to each PLANNED row.

## 4. P2 — cleanup

- `docs/design/test-spec-sandbox.md:677`'s "633 lines" matches the current design; the count is not the defect — the stale "being edited" status is already covered by P1-5.
- `HANDOVER:24` and the duplicate headings are also P1-10; treat as one doc-repair item.
- `docs/design/test-spec-sandbox.md:29` still says CF-1..CF-12 are names only; CF-13..CF-20 were added, but the sentence should say CF-1..CF-22. P2 wording.
- `test-spec-desktop.md:481` runs F4/F6 in the 6.0.0 nightly; if they are red-by-design, mark them expected-red in the harness rather than passing them as ordinary cases. P2 after P0-3.

## 5. What is fixed (verified)

- Protocol freeze: `check_protocol_status.py` PASS, all six hashes agree with `freeze.json`/`APPROVAL-2.4.json`; no PLANNED rows in `PROTOCOL-STATUS`.
- Design receipt vocabulary now uses `run_started|run_completed|run_failed|run_cancelled|run_superseded` with `step_id:null`, and CAS `(epoch, head_seq)` (`sandbox-capsule.md:219-228`), matching RECEIPT.
- Transfer arithmetic is 32 MiB / 300 ms / `clamp(...,2,8)` in design, handover, and REMOTE.
- `.sha/` is gone from the plan tree; CAPSULE §8 still carries V1–V5.
- `SBX-123`/`SBX-124` exist and map CF-21/CF-22.
- `TC-DSK-072` now expects the sibling contract and records the red pre-M2.5 result; `TC-DSK-022` now expects post-M2.5 success.
- `build_sdk_slice.py` is named in handover M1 contents (file still absent; planned).

## 6. Proposed ordered backlog (max 20)

1. Owner signs D15 and the release tag; update D18/closure/§10; declare legacy `v6.0.0` assets void in the release notes.
2. Align the M1 exit gate exactly with design: CF-2, CF-5, CF-8–CF-12, CF-18, CF-19 asset half, CF-21, CF-22.
3. Move fixture authoring to M1; add CF-19 to the M1 contents list; fix `HANDOVER:196` and `AUDIT-CLOSURE:32`.
4. Unify the fixture contract: one root/per-CF directory (or amend design once) and add one target-case ID per CF.
5. Fix F4/F6: one table, one definition each, one milestone column; remove F4 from `TC-DSK-040`; reconcile 6.0.1 vs 6.1.0.
6. Add the M1-0 pre-code gate step to `HANDOVER §10` and require its PASS hash in the M1 exit.
7. Add an r3 P1 ledger section to `AUDIT-CLOSURE` with owner/milestone/gate/test per ID.
8. Update the handover snapshot hashes from `freeze.json`; remove the duplicate hash table.
9. Rewrite sandbox §8.1 against 2.4; add the five red archive tests to C-SBX-01.
10. Add M3 slot packaging to `package_release.py`, installer copy/uninstall, and an install-time slot test.
11. Extend `check_version_consistency.py` and add `tests/test_version_consistency.py`; gate it in M1.
12. Write the signing-key ceremony/rotation/revocation runbook and tests; add `cryptography` to runtime dependencies.
13. Make `release_gate.py` call protocol/version/F gates and add a negative test.
14. Add dated critical path, audit/guard/release buffer, and D15 start condition.
15. Split M4 into registry/parity before UI, or add an ordering assertion.
16. Add exact case IDs to every PLANNED closure row.
17. Fix the handover doc structure, orphan fragment, and English-only rule.
18. Repoint `test-spec-desktop.md:24` to the 2026-12-10 handover.
19. Decide D2 offline library bundling; add an offline-install acceptance case.
20. Re-run all four audits on the resulting commit; cut the release only after PASS + guards PASS.

## 7. Re-audit checklist for the next round

- [ ] M1 exit parity with `sandbox-capsule.md:531-535`, including CF-5 and CF-19.
- [ ] Fixture contract has one source of truth; `tests/fixtures/protocols/` exists.
- [ ] F4/F6 each have one trigger, one milestone, one expected state.
- [ ] No "fixtures in M2" sentence anywhere in the M1 plan.
- [ ] `AUDIT-CLOSURE` has an r3 section and every r3 P1 has a disposition.
- [ ] Tag owner decision recorded; `v6.0.0` is not used in any command.
- [ ] Handover snapshot matches `freeze.json`; gate PASS.
- [ ] M1-0 is a numbered blocking step, not a parenthetical.
- [ ] Slot packaging and version-consistency work each have a test and a gate.
