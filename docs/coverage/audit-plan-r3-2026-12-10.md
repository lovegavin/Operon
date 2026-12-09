# Audit r3 — Operon 6.0.0 sandbox architecture plan

- Target: commit `6bf34dfd8` (audit HEAD); design revision 2.4, sha256 `83d0aace21b50e8f907682dc8a3c707899be6101bafdd4e7b10a86af671aaa80`. The verdict applies to that commit; the branch advanced during the audit — see §9 for the `8ac4e0b1` delta (both P0s persist there).
- Auditor: independent plan audit r3, 2026-12-10. Read-only: no repository file was modified except this report.
- Verdict: **REJECT** — two P0 findings remain open (the M1 exit gate can pass without exercising its work; F4/F1–F6 still has no single mapping). r2 P0-2 and P0-5 are closed; r2 P0-1, P0-3 and P0-4 are not.

Method. Every `file:line` below resolves at `6bf34dfd8` (`git show 6bf34dfd8:<path>`; it was HEAD when the audit began), because the worktree was dirty during the audit (six modified files and two untracked at audit start, from concurrent doc edits). I ran `python3 scripts/check_protocol_status.py` (prints `PASS protocol status 2.4`, exit 0), `pytest tests/test_archive_extraction.py -q` (5 failed, 2 warnings) and `pytest tests/test_stable_roots.py -q` (2 failed, 7 passed), and inspected the `v6.0.0` ref: annotated tag object `7488644…` pointing at commit `629cc29d…`, not at HEAD.

## Summary

| Area | Result |
| --- | --- |
| r1 P0-01…13 | 4 fully closed (01, 03, 05, 13); 6 closed with a residual P1 (02, 04, 07, 08, 10, 11); 2 open (06, 12); 09 is planned but its guard is part of P0-1 |
| r2 P0-1…5 | P0-2 receipt and P0-5 slot order closed; P0-1 tag and P0-3 gate have residuals; **P0-4 F-mapping is the open P0-2** |
| M1 exit gate | **Can pass vacuously**: CF-21/CF-22 have no case that asserts the attack, so no red test precedes their green; the handover gate is also a different subset |
| M2 exit gate | Executable; its five red tests exist and fail today (correct red-first state) |
| M2.5 exit gate | Mostly executable; the workspace predicate is undefined and one of the two red tests is unnamed |
| Self-referential contradiction | Present and unacknowledged: M1 requires CF-21/CF-22 green while their only cases are positive/non-attack cases; F4 is simultaneously a 6.0.1-red row and a 6.0.0 desktop row |

## 1. r1 P0-01…13

| ID | State | Evidence |
| --- | --- | --- |
| P0-01 plan tree split | CLOSED | `docs/design/sandbox-capsule.md:143-155` (two trees, `manifest.json` + `graph.json`), `docs/design/protocols/CAPSULE-MANIFEST-v1.md:12-18`; `docs/coverage/HANDOVER-2026-12-10.md:61-65` restates it. |
| P0-02 `.sha/` removed | CLOSED in design/CAPSULE, residual P1-4 | Design §7.1 and `CAPSULE-MANIFEST-v1.md:12-18` have no `.sha`; handover `:65` says "no `.sha/`, no self-hash". But `docs/design/test-spec-sandbox.md:172` (SBX-006) still preconditions "one operator source and its `.sha` file modified together". |
| P0-03 receipt contract | CLOSED | `sandbox-capsule.md:216-226`: `effect_begin/effect_committed` step states, run events exactly `run_started\|run_completed\|run_failed\|run_cancelled\|run_superseded` with `step_id:null`, CAS `(epoch, head_seq)`; matches `RECEIPT-STATE-v1.md:47-55` and `:68-69`. Residual P2-1 (`effect.begin` dot form). |
| P0-04 asset naming | RESIDUAL P1-5 | Design `:275` and `:587` reserve `pool` for the compute scheduler and name the store `Operon-assets/`; `test-spec-sandbox.md:353-354,:357` still says "pool roots", "pool verify", "pool manifest", "pool log", "remote pool serialization", and handover `:94` says "interpreter pools". |
| P0-05 freeze complete | CLOSED | `freeze.json` at HEAD pins design `83d0aace…`; that equals the sha256 of HEAD `sandbox-capsule.md`; the protocols were unmodified and the gate printed `PASS protocol status 2.4`. `PROTOCOL-STATUS.md:13-19` states the four checks; `:21-22` states signatures are human and undetectable by the gate. |
| P0-06 M1 CF gate cannot run | **OPEN — P0-1 below** | `docs/coverage/AUDIT-CLOSURE-2026-12-10.md:32` calls it "PLANNED-M1" with evidence "fixtures V1–V5 in §4.1 M1 exit gate". At HEAD the V1–V5 fixtures sit in the M1 *contents* cell; the gate cell does not mention them (`HANDOVER-2026-12-10.md:94`), and V1–V5 are CAPSULE §8 conformance vectors, not the CF fixtures required by `sandbox-capsule.md:492`. |
| P0-07 CF catalogue contradictory | RESIDUAL P1-10 | One table exists (`sandbox-capsule.md:467-490`; `test-spec-sandbox.md:618-652`), but several mappings point at cases that do not test the named attack: CF-5 → SBX-085/086/087 (transfer quota, environment ENOSPC, receipt append, not "download or materialization"), CF-7 and CF-16 → the same SBX-041..043, CF-19 omits SBX-032, CF-21/CF-22 → positive deploy cases. |
| P0-08 tag already used | OWNER rule exists, residual P1-11 | `sandbox-capsule.md:626-629` (D18) and `HANDOVER-2026-12-10.md:54` are a single rule: legacy `v6.0.0` (7488644) never moves, the new release tag is owner-chosen. But the runbook step still says "tag 6.0.0 with D18" (`HANDOVER-2026-12-10.md:186`). |
| P0-09 interpreter pool vs no-uv | PLANNED-M1, guard missing (P0-1) | `sandbox-capsule.md:529-531,:303` and handover `:94` plan manifests + no `uv`; but CF-22's mapped cases are SBX-101 (positive deploy) and SBX-023 (SDK closure), neither asserting a `uv`/network refusal. |
| P0-10 slots not packaged | PLANNED-M3, residual P1-8 | Design `:534` keeps only `scripts/build_sdk_slice.py` in M1 and slot packaging in M3; handover `:94` omits the slice builder entirely, `:97` mentions only "slot builder + `sdk/` release artifacts". |
| P0-11 workspace unsafe | Spec fixed, gate incomplete (P1-9) | Design `:401-403` removes the `operon/installation.py:317-318` rejection with no replacement predicate; `tests/test_stable_roots.py:83-92` and `:95-108` fail today; the negative case at `:111-123` expects rejection for a workspace outside APP_ROOT's parent and is not named by the gate, so its post-M2.5 status is undefined. |
| P0-12 F1–F6 unmapped | **OPEN — P0-2 below** | Design `:545-547` and desktop spec `:492` say F4/F6 are 6.0.1 and must be red; desktop spec `:499-501` says "for 6.0.0, F4 is the desktop force-reinstall", and handover `:98` gates M4 on "F4/F6" while design `:559-560` lists F4 under M5. |
| P0-13 scope overrun | CLOSED for 6.0.0; P1-12 for 6.0.1 | Design `:618-619`, handover `:25,:51`, gate `:96` all say 6.0.0 = M0+M1+M2+M2.5. But design `:549` says "6.0.1 = M3 + M4 + M5 deltas" while design `:619` says "6.0.1 = M3+M4 (+F4/F6); M5 = remote execution", and handover `:25` says "M3–M5 ship in 6.0.1". |

## 2. r2 P0-1…5

| ID | State | Evidence |
| --- | --- | --- |
| P0-1 tag policy | Residual P1-11 | `AUDIT-CLOSURE-2026-12-10.md:101` says "FIXED spec/OWNER". D18 is correct, but the step r2 asked to replace (`HANDOVER-2026-12-10.md:186`) is unchanged and collides with the existing `v6.0.0` tag object `7488644`. |
| P0-2 receipt contract | CLOSED | `sandbox-capsule.md:216-226` matches RECEIPT §3 and §4 exactly; the `(epoch, head_seq)` CAS is `:226`. |
| P0-3 M2.5 gate tests | Residual P1-9 | `AUDIT-CLOSURE-2026-12-10.md:103` says TC-DSK-072 and TC-DSK-022 now expect post-M2.5 behaviour; true (`test-spec-desktop.md:159,:221`), but a second failing test (`tests/test_stable_roots.py:83-92`) is not named by the gate and the workspace predicate is undefined. |
| P0-4 F1–F6 mapping | **OPEN — P0-2 below** | Closure `:104` claims "desktop §5.3: 6.0.0 needs F1–F3 + F5; F4/F6 are 6.0.1". `test-spec-desktop.md:492` agrees, but `:499-501` puts the F4 desktop case inside 6.0.0, and `:191` (TC-DSK-040) is that case. |
| P0-5 slot packaging order | CLOSED | Design `:532-534` moves only the SDK slice builder to M1 and slot packaging to M3; handover M1 `:94` and M3 `:97` no longer claim slot packaging in M1. Residual P1-8 (slice builder missing from the M1 work list). |

The closure ledger tracks only these five r2 P0 rows; it has no row for r2 P0-6 (M2.5 acceptance path) and no rows for any r2 P1, so closure of the r2 findings is not individually auditable from the ledger (P2-5).

## 3. Milestone-gate executability

### M1 — assets, locks, layout (`sandbox-capsule.md:524-534`; `HANDOVER-2026-12-10.md:94`)

| Gate item | Where the case is | State at HEAD |
| --- | --- | --- |
| CF-2, CF-8, CF-9, CF-11, CF-12, CF-18 | SBX-029..031, 026..031, 078, 010/013/064, 085/086 | Cases exist, but design `:492-494` requires each CF test to run from a `tests/fixtures/protocols/` fixture; that directory is "absent" (`test-spec-sandbox.md:515`) and the spec places the needed fixtures in sibling directories (`:516-520`). M1 only plans V1–V5. |
| CF-5 | SBX-085/086/087 | Exists, but none is "download or materialization" (`sandbox-capsule.md:473`); SBX-085/087 are transfer/receipt cases. Handover `:94` omits CF-5 though design `:532` includes it. |
| CF-19 (asset half) | SBX-032 exists (`test-spec-sandbox.md:226`) but is not in the CF-19 map (`:644`) | Trace fix needed; the case itself is defined. |
| CF-10 | SBX-121 exists (`:366`, `asset_rejected`) though the map calls it "planned" (`:635`) | Executable. |
| CF-21 | SBX-100/101 "planned (M1)" (`:646`); both are positive deploy cases (`:353-354`, "pool roots", deploy from scratch) | **No case asserts a locked-constraints install or a tampered manifest rejection.** |
| CF-22 | SBX-023 (`:209`, SDK closure) and SBX-101 (`:354`) | **No case asserts that a `uv` or network install is refused.** |
| `tests/test_version_consistency.py` | absent; handover `:94` instead says extend `scripts/check_version_consistency.py` | Artifact mismatch; no M1 work item creates the design-named test. |
| `scripts/build_sdk_slice.py` | absent; design `:534` says it lands in M1; handover `:94` does not list it | **No M1 work item creates it.** |

Consequence: the gate can be declared green without ever exercising the two guards that M1 exists to close (locked install, no runtime `uv`/network), because CF-21/CF-22 have no red test to turn green. The handover gate is also a different subset (omits CF-5 and CF-19), so the two authoritative-sounding documents describe different exit conditions. This is the same defect r1 P0-06 recorded: its closure evidence says "fixtures V1–V5 in §4.1 M1 exit gate", but they are in the contents cell and are protocol-conformance vectors, not attack fixtures.

### M2 — capsule builder (`sandbox-capsule.md:535-538`; `HANDOVER-2026-12-10.md:95`)

CF-1, CF-4 (local), CF-13 map to SBX-004..012, 064..067 and 069 (`test-spec-sandbox.md:626,629,638`); the five archive tests exist in `tests/test_archive_extraction.py` and fail today (5 failed), and handover `:95` correctly requires them green only when M2 lands. Executable and correctly ordered (red before green). No P0.

### M2.5 — desktop shell and installer (`sandbox-capsule.md:539-543`; `HANDOVER-2026-12-10.md:96`)

- TC-DSK-072 and TC-DSK-022 exist (`test-spec-desktop.md:221,:159`) and TC-DSK-072's red state is real: `tests/test_stable_roots.py:95-108` fails with `ValueError("Installation workspace must be inside the installation root; rerun Operon Setup.")` at `operon/installation.py:318`.
- F1/F2/F3/F5 have rows (`test-spec-desktop.md:179-184,:346,:231`); F5's restore route is absent and TC-DSK-082 is correctly marked "blocked" (`:231,:501`).
- Uninstall ordering is an explicit M2.5 code item (`:96`), and the current code really does clean versions before migrating environments (`installer/InstallEngine.cs:796` before `:818`), so the work item is real.
- Gaps: the workspace predicate is undefined (design `:401-403` deletes `installation.py:317-318` but never says what replaces it; a recorded workspace inside APP_ROOT would now be accepted), the gate names one of two failing tests, and the F4 row is ambiguous (P0-2).

Dependency ordering (design §19): M1 (slice builder, layout) → M2 (builder, identity) → M2.5 (installer/resolver) is coherent; M3 (slot/receipt) needs M1's slice and M2's capsule; M5 needs M3's extraction/receipt. The only ordering defect is the 6.0.1/M5 labelling (P1-12), not a work-order cycle.

## 4. P0 findings

### P0-1 — the M1 gate can pass without exercising the work it gates

Evidence chain: design `:532-534` requires CF-2/5/8/9/10/11/12/18/19(asset)/21/22 green plus `tests/test_version_consistency.py`; `:492-494` requires every CF test to run from a `tests/fixtures/protocols/` fixture and assert its exact error code. But:

1. CF-21 and CF-22 (`sandbox-capsule.md:489-490`) have no case that asserts the attack. The map points CF-21 at SBX-100/101 (`test-spec-sandbox.md:646`), which are deploy-from-scratch cases (`:353-354`), and CF-22 at SBX-023/SBX-101 (`:647`), which are SDK-closure and deploy cases (`:209,:354`). Neither has a red test that fails before the guard is built, so the "green" gate can pass before the work.
2. The fixture contract is split: design `:492` says all CF fixtures live in `tests/fixtures/protocols/`, the spec places the needed fixtures in `capsules/`, `keys/`, `archives/`, `environments/` (`:516-520`), and M1 only plans V1–V5 in `protocols/` (`HANDOVER-2026-12-10.md:94`).
3. The handover M1 gate is a different subset: it omits CF-5 and CF-19 (design `:532-533` includes them), and it names "extend `check_version_consistency.py`" where design `:533` names `tests/test_version_consistency.py`.
4. `scripts/build_sdk_slice.py` is a design M1 deliverable (`:534`) but absent from the handover M1 work list (`:94`), so the SDK slice M2 consumes would not be built.

Fix: reconcile the M1 gate in one place; add attack cases for CF-21/CF-22 (locked-constraints tamper; `uv`/network refusal) and name them as red today; resolve the fixture-location contract; add `scripts/build_sdk_slice.py` and one version-consistency artifact; re-close P0-06 against that text.

### P0-2 — F4 has three definitions and two release scopes

Evidence: design `:545-547` — the 6.0.0 gate is F1/F2/F3/F5; "F4 remote execution and F6 are 6.0.1 gates and must be red". Desktop spec `:492` repeats this. Desktop spec `:499-501` then says "for 6.0.0, F4 is the desktop force-reinstall defined by D-4; the remote force-reinstall assertion moves to 6.0.1", and `:191` (TC-DSK-040) is that 6.0.0 F4 row. Handover `:98` gates M4 on "F4/F6" (local equivalent) while design `:559-560` lists F4 under M5. So F4 is (a) remote-only, 6.0.1-red; (b) desktop, 6.0.0; (c) M4 local; (d) M5 remote — four unreconciled readings. r2 P0-4's fix (one mapping) has not landed.

Fix: one definition per F-case; either F4 stays remote execution in 6.0.1 (then rename/move TC-DSK-040 out of F4 and delete `:499-500`), or add F4 desktop to D15 and the M2.5 gate with a row and a red-today statement. Update design `:545-547`, desktop `:492,:499-501`, handover `:96,:98`.

## 5. P1 findings

Each is fixable before the named milestone; "gate" says what would prove the fix.

1. **Transfer thresholds contradict the frozen protocol.** `sandbox-capsule.md:370-372` says single stream if `size < 8 MiB` or `RTT > 200 ms`, else `clamp(ceil(size/64 MiB), 2, 8)`; `REMOTE-CAPSULE-v1.md:43` and handover `:73-74` say `32 MiB` and `300 ms`. Both files are frozen at 2.4, so the gate's hash check cannot see the semantic conflict. Fix design §13 to the protocol text (or bump the freeze per D6); gate = CF-17/transfer tests plus a 2.4 freeze check. Milestone: before M5.
2. **Handover duplicates the decision register with different content.** `HANDOVER-2026-12-10.md:33` says "design §22 is authoritative", but its D1…D14 (`:37-50`) are a different list from design D1…D14 (`sandbox-capsule.md:586-617`): handover D1 = workspace sibling vs design D1 = asset store; D4 = same-version reinstall vs design D4 = remote trust; D13 = `operon/version.py` vocabulary vs design D13 = `manifest.json.slots[]`. Only D18 and the 6.0.0 half of D15 agree. Fix: delete the handover table and point at §22 (or renumber it). Milestone: M1; no gate catches it today.
3. **The sandbox test spec is stale against the freeze.** `test-spec-sandbox.md:8` says "read at 308 lines" (HEAD is 629), `:23-28` says the protocols are "not yet frozen" and the design is "Draft", `:668` says "CF-1..CF-12 have names only" although `:618-652` maps all 22, `:674` repeats "308 lines", and `:518` says three archive tests are "xfail" though they are plain failures. Fix: regenerate the status block from 2.4; milestone M1; gate = M1-0 does not cover specs (add a doc check).
4. **SBX-006 still needs a `.sha` file.** `test-spec-sandbox.md:172` preconditions "one operator source and its `.sha` file modified together"; the capsule contract has no `.sha` (`sandbox-capsule.md:143-155`, CAPSULE §5, handover `:65`). The test is unimplementable as written. Fix to tamper the operator bytes under the signed digests; milestone M2; trace = CF-1/CF-13.
5. **"pool" is still used for the asset store.** `test-spec-sandbox.md:353-354,:357` ("pool roots", "pool verify", "pool manifest", "pool log", "remote pool serialization") and handover `:94` ("interpreter pools") contradict `sandbox-capsule.md:275,:587` (name reserved for the compute scheduler) and D8. This is the residual of r1 P0-04, whose ledger row says "FIXED". Fix wording; milestone M1; gate = CF-2/CF-8/CF-21 wording review.
6. **Handover claims the archive tests are xfail.** `HANDOVER-2026-12-10.md:107` ("archive-test xfail") and `:129` ("M2 xfails") contradict `:20` (no xfail; green here is a P0), `:53` (D17: five red rejection tests, no xfail), and reality (5 failed, no xfail). Fix both sentences; milestone M2; gate = the pytest command in `:20`.
7. **The M1 version-check artifact does not exist and is named inconsistently.** Design `:533` names `tests/test_version_consistency.py` (absent); handover `:94` says extend `scripts/check_version_consistency.py` (exists, no protocol/slot checks); SBX-122 (`test-spec-sandbox.md:367`) invokes `python scripts/check_version_consistency.py --strict`, and the script has no `--strict`. Fix to one artifact and add the flags; milestone M1; gate = the M1 exit gate itself.
8. **`scripts/build_sdk_slice.py` is missing from the M1 work list.** Design `:534` says it lands in M1; handover `:94` does not list it, and M3 `:97` only says "slot builder + `sdk/` release artifacts". If M1 does not build the slice, M2's capsule builder and M3's slot packaging have no SDK artifact. Fix the M1 contents cell; milestone M1; gate = M1 exit artifact check.
9. **The M2.5 workspace contract is under-specified.** Design `:401-403` removes the `operon/installation.py:317-318` rejection but never states the replacement predicate (sibling of APP_ROOT, never inside APP_ROOT, canonicalized); two tests fail today (`tests/test_stable_roots.py:83-92` and `:95-108`) but the gate names one (`HANDOVER-2026-12-10.md:96`); and it is unstated whether the negative case at `:111-123` must stay green under the new predicate or be rewritten. Fix the predicate in design §14 and name all three tests; milestone M2.5; gate = TC-DSK-072 plus the negative case.
10. **CF traceability is wrong in five places.** `test-spec-sandbox.md:630` maps CF-5 to SBX-085/086/087, but those are transfer quota, environment ENOSPC and receipt append, not "download or materialization" (`sandbox-capsule.md:473`); `:632` and `:642` map CF-7 and CF-16 to the same SBX-041..043 though the attacks differ (`:475,:484`); `:644` omits SBX-032 from CF-19 although `:226` is the asset `.pth` case; `:646-647` map CF-21/CF-22 to non-attack cases. Fix the table and make the M1/M3 subsets explicit; milestone M1 (asset half) / M3 (step half); gate = CF map review against `:467-490`.
11. **The tag runbook still says "tag 6.0.0".** `HANDOVER-2026-12-10.md:186`; D18 (`:54`, design `:626-629`) says the legacy `v6.0.0` tag object `7488644…` never moves and the release takes a new owner-chosen tag. Executing step 5 literally reuses/moves the legacy tag, which `:163` calls a release incident. Fix the step to "tag the release with the owner-chosen tag recorded in the release notes"; milestone before tagging; gate = release-tag check.
12. **The 6.0.1 scope is stated three ways.** Design `:549` "6.0.1 = M3 + M4 + M5 deltas"; design `:619` "6.0.1 = M3+M4 (+F4/F6); M5 = remote execution"; handover `:25` "M3–M5 ship in 6.0.1". The 6.0.0 scope itself is consistent. Fix one sentence; milestone before 6.0.1 planning; gate = D15 owner signature.
13. **The handover snapshot hash is stale.** `HANDOVER-2026-12-10.md:11` says design sha256 `e7274be8931f…`; HEAD design is `83d0aace…` and that is what `freeze.json` pins. The gate checks `freeze.json`, not the handover, so it cannot catch this. Fix the snapshot block; milestone M1 (doc); gate = M1-0 plus a grep for the current hash.

## 6. P2 notes

1. `sandbox-capsule.md:237` uses `effect.begin`/`effect.committed` while `:216` and RECEIPT §3 use `effect_begin`/`effect_committed`; handover `:71` repeats the dot form. Pick the protocol spelling.
2. The freeze gate cannot see a signature refresh or a semantic edit that is re-hashed (`PROTOCOL-STATUS.md:21-22` says so); `APPROVAL-2.4.json` existed only as an untracked worktree file at audit start, so `PROTOCOL-STATUS.md:3` is the only committed sign-off record.
3. The closure ledger is stale: `AUDIT-CLOSURE-2026-12-10.md:18` says handover §5 states "desktop 108 rows, sandbox 101 rows"; handover `:116-117` says 107 and 104, and the files contain 107 TC-DSK rows and 104 SBX rows.
4. `HANDOVER-2026-12-10.md:175` says "doc/plan r2 pending" although `docs/coverage/audit-plan-r2-2026-12-10.md` is committed; clarify whether "pending" means fixes.
5. The closure ledger has no rows for r2 P0-6 or r2 P1-1..14 (see §2), so r2 "fixed" claims are not individually checkable.

## 7. Self-referential-contradiction check

| Claim | Expected state today | Stated honestly? |
| --- | --- | --- |
| M1 gate green on CF-21/CF-22 | no attack case exists, so no red test | **No.** Design `:532-533` and handover `:94` demand green; only the spec map calls the cases "planned" (`test-spec-sandbox.md:646-647`), without saying no case asserts the attack. |
| M1 gate green on CF-2/5/8/… from `protocols/` fixtures | fixtures absent, needed fixtures in sibling dirs | **No.** The gap is in the spec (`:515-520`), not in the gate text. |
| M1 gate green on CF-10 | SBX-121 exists and is executable | **Partly** — the map calls it "planned, not green" (`:635`), so its red-today status is at least recorded, though the gate text does not repeat it. |
| M2 gate green on CF-1/4/13 | five archive tests red | **Yes** — handover `:20,:95` say so explicitly. |
| M2.5 gate green on TC-DSK-072 | resolver test red today | **Yes** — closure `:88`, design `:401-403`, desktop `:221` say so. |
| M2.5 gate green on F5 | restore route 405 today | **Yes** — desktop `:231,:501` mark TC-DSK-082 blocked. |
| F4/F6 red at 6.0.0 | red | **Contradicted** — desktop `:499-501` puts F4 desktop inside 6.0.0; see P0-2. |
| Archive tests "xfail" | plain failures | **No** — handover `:107,:129` vs `:20,:53`. |

## 8. Verdict

REJECT. The r1 plan fixes are substantially landed (plan tree, `.sha`, receipt, freeze, 6.0.0 scope), but two P0s remain: the M1 gate can go green without a red test for two of its guards (P0-1), and F4/F1–F6 still has no single mapping (P0-2). Both would let a release claim "M1 green" or "6.0.0 complete" without the guarantees the design promises. P1s 1–13 are unplanned or under-planned today; each has a named milestone above, but none is currently written into a gate that would fail if it were not fixed. Re-audit after the M1 gate text, the F4 decision and P1-1/2/3 are corrected; P0-1 and P0-2 must be closed in the same commit as their gate text.

Limits: this audit read the plan/design/test/protocol/closure/code surface named in the task; it did not run the desktop matrix, did not build an installer, and did not audit M3–M5 implementation (not present at HEAD). The worktree was dirty during the audit; all claims are against `git show 6bf34dfd8:…`.

## 9. Post-audit delta (`8ac4e0b1`)

While this report was being written the branch advanced to `8ac4e0b1` ("Close audit r2 document findings; re-approve design editorial revision", 2026-12-10 04:06) and design, handover, both specs, freeze and the gate script changed. Re-checking the findings against that commit:

- **P0-2 persists.** Design `:549-552` now says F4/F6 are 6.1.0 gates and "6.0.1 = M3 + M4. M5 ships as 6.1.0", but `test-spec-desktop.md:494` still says F4/F6 are 6.0.1 and `:501` still says "for 6.0.0, F4 is the desktop force-reinstall". The F4 mapping is still split.
- **P0-1 persists.** Design `:492-495` improves honesty (a row without a fixture is `not_run`, never `pass`) and `:533-535` now names `scripts/check_version_consistency.py` plus an M1-added test. But `HANDOVER-2026-12-10.md:97` still has the old M1 gate (no CF-5/CF-19), CF-21/CF-22 still have no attack case, `tests/fixtures/protocols/` is still absent, and `scripts/build_sdk_slice.py` is still missing from the M1 contents.
- **Fixed at `8ac4e0b1`:** P1-6 (the rewritten handover no longer calls the archive tests "xfail"), P1-11 (handover §10 step 2 now says use a new tag and do not move the void `v6.0.0`), P1-12 (design `:552` and D15 `:623` now say 6.0.1 = M3+M4, M5 = 6.1.0).
- **Changed but still open:** P1-1 — design `:370-372` now matches REMOTE's 32 MiB/300 ms, but its segment cap is 2..16 while `REMOTE-CAPSULE-v1.md:43` still says 2..8 (the protocol file is unchanged).
- **Unchanged:** P1-2 (the new handover D table `:40-57` is still the old numbering: D1 "two pools", D4 "stable root", D13 "ABI source", versus design §22's asset store / remote trust / `manifest.slots[]`), P1-3 (`test-spec-sandbox.md:8,:24-28,:668,:674`), P1-4 (SBX-006 `.sha`), P1-5 ("pool" in `test-spec-sandbox.md:353-354,:357` and handover `:97`), P1-7 (`--strict` still unsupported), P1-8, P1-9, P1-10.
- The verdict on `8ac4e0b1` would also be **REJECT**; a re-baselined audit should take its line numbers from that commit.
- After `8ac4e0b1` the worktree is dirty again (`AUDIT-CLOSURE-2026-12-10.md`, design, both specs modified), so the next round must pin a new commit; the findings above are stated against `8ac4e0b1`.
