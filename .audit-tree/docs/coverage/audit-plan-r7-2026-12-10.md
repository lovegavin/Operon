# Plan / executability audit r7 — Operon 6.0.0 (M0 + M1 + M2 + M2.5)

- **Audited commit:** `e227660b8` ("Close r6 audit findings: freeze 2.4 with signed
  approval, align product/handover/spec docs"), branch `release/candidate`,
  committer/author date `2026-12-10T05:02:04+08:00`, parent `1addbc5fc`.
- **Question:** is M0 + M1 + M2 + M2.5 executable *as written* at this commit, and
  are the r6 P0/P1 findings actually closed?
- **Method:** read-only inspection (`git`, `grep`, `sed`, `find`,
  `python3 scripts/check_protocol_status.py`, `python3 -m pytest`); the only file
  written is this report. All citations below are pinned to `git show
  e227660b8:<path>` objects, not to the working tree (see §7: the branch advanced
  during the audit).
- **Verdict: REJECT — 4 P0, 13 P1, 3 P2.** PASS requires zero open P0 and zero
  open P1. All fifteen r6 items are still open or only partially closed; three
  findings are new in r7 (the future-dated approval record, the nonexistent
  guard-script gate, and the M1 CF-9/CF-19 mapping).

## 0. Evidence base (commands actually run at e227660b8)

```
$ git log -1 --format='%H %ci' e227660b8
e227660b8... 2026-12-10 05:02:04 +0800
$ git status --short            # at audit start, before the branch advanced
 M pyproject.toml
?? operon/assets/                     # 11 modules: __init__, checksum, lock, manifest, materialize, ...
?? tests/fixtures/protocols/          # CF-2,5,8,9,10,11,12,18,19,21,22
?? tests/test_assets_cf.py ... tests/test_assets_store.py, test_sdk_slice.py, test_version_consistency.py
$ python3 scripts/check_protocol_status.py     # run while the doc tree was clean
ok design 1cb851c644e0
ok ... (five protocols)
PASS protocol status 2.4 (approved 2026-12-10 by owner)
$ command -v python
(no output; exit 1)                    # every documented `python ...` command exits 127
$ python3 -m pytest tests/test_archive_extraction.py tests/test_stable_roots.py -q
7 failed, 7 passed
  5 failed: test_an_identical_zip_member_cannot_repeat,
            test_a_conflicting_zip_member_cannot_overwrite,
            test_a_repeated_tar_member_is_rejected,
            test_a_zip_symlink_is_not_materialized,
            test_a_tar_link_is_not_materialized
  2 failed: test_workspace_defaults_to_the_sibling_of_the_app_root,   # :83
            test_sibling_workspace_resolves                            # :95
$ find . -name 'guard_*.py'            # none; `git log --all -- scripts/guard_release.py` is empty
```

The declared red/green state is therefore *substantively* honest: the five
archive tests and exactly the two sibling-resolver tests are red (D17 / M2.5),
and no M1/M2 code other than `scripts/build_sdk_slice.py` is in the commit.
It is not *textually* honest: `docs/coverage/HANDOVER-2026-12-10.md:127` still
cites only `tests/test_stable_roots.py:83`, and
`docs/coverage/PRODUCT-TECH-REPORT-2026-12-10.md:188` still speaks of one
"sibling 用例". A concurrent workstream also had most of M1 materialised as
untracked files (`operon/assets/`, `tests/fixtures/protocols/`, six
`tests/test_assets_*.py`, `tests/test_sdk_slice.py`,
`tests/test_version_consistency.py`) while `HANDOVER:114` says M1–M2.5 code is
"未完成（有意）". Those files are outside the audited commit and cannot satisfy
any gate at `e227660b8`. Design `:501-503` does say a CF without a fixture is
`not_run`, but the handover never repeats that rule, so a local pytest run can
look green against a fixture tree the commit does not contain (P2-3). The
untracked WIP also means the plan's own start gate (D15) has in practice been
crossed before the owner's signature.

## 1. Can M0+M1+M2+M2.5 be executed as written?

| Gate | Where | Written exit criteria | Test IDs / fixture layout present? | Traceable to a frozen protocol? | Runnable today? |
|---|---|---|---|---|---|
| M0 | `docs/design/sandbox-capsule.md:522-526` | five protocols signed; design/protocols agree; "no pending schema change" | none; no handover row; no script checks the digests table/plan format/naming/CF table | CAPSULE §2/§10.1/§12, SLOT §2, REMOTE §4, ASSET §2 are the objects, but no test maps to them | **No** — doc-only, and the only enforcement is `scripts/check_protocol_status.py` (hashes). |
| M1 | `HANDOVER:97`, design `:535-545` | CF-2/5/8/9/10/11/12/18/19(asset half)/21/22 green; lock-generation test; resolver test; signing-key ceremony documented+tested; M1-0 PASS | CF cases exist in `docs/design/test-spec-sandbox.md:637-660`; lock, resolver, ceremony have **no** case ID, path or command; CF-9 and CF-19 asset half are mapped to M3/M5 cases (§3 P1-13) | CF-2/5/8/10/11/12/18/21/22 yes; CF-9/19 no | **Partial** — CF suite is defined; three named M1 obligations are undefined. |
| M2 | `HANDOVER:98`, design `:547-550` | CF-1, CF-4(local), CF-13 green; five archive tests green; schema migration on a 5.12.67 data set | CF-1/4/13 map to SBX-004..012/064..067/069..071; the five red tests exist; "schema migration" has no ID or fixture | yes for CF-1/4/13 (CAPSULE §4/§6/§9, ASSET §6) | **Partial** — one gate clause is undefined test-wise. |
| M2.5 | `HANDOVER:99`, design `:551-559` | TC-DSK-072 + sibling resolver red test green; F1/F2/F3/F5 green; F2b non-destructive on stock 5.12.67; guard-api/release re-run PASS | TC-DSK-072 = `docs/design/test-spec-desktop.md:222`; F1/F2/F3/F5 exist; **`scripts/guard_api.py` and `scripts/guard_release.py` do not exist** | F1/F2/F3/F5 trace to design §14–§16; the guard scripts trace to nothing | **No** — two gate steps invoke nonexistent scripts. |

Per-gate observations behind the table:

1. **Every fixture/expectation traceable to a frozen protocol?** Almost. The
   fixture root is `tests/fixtures/protocols/<CF-id>/`, pass conditions are
   `protocol:<code>` / `os:<errno>` (design `:493-503`), and CF corpora are laid
   out per CF id (sandbox spec `:519-536`); that is traceable. The exceptions
   are the M1 lock/resolver/ceremony clauses, the M2 "schema migration" clause,
   and the M1 CF-9 / CF-19(asset half) assignment, which point at cases the
   same spec assigns to M3/M5.
2. **No gate depends on nonexistent tests/scripts?** False: M2.5 (and
   `HANDOVER:136-138`) depends on `scripts/guard_api.py` /
   `scripts/guard_release.py`; M1/M2 each contain one obligation with no case
   ID. `docs/coverage/AUDIT-CLOSURE-2026-12-10.md:131-133` asserts these guard
   scripts exist ("still encode r1 expectations"), which a fresh agent would
   believe and then fail to run.
3. **Milestone groups complete (M0 independent)?** M0 is independent in design
   but has no row in the handover table (`:93-102`), and no gate script can
   check five of its six clauses. M2/M3/M4/M5 rows still lack per-CF fixture
   paths and rollback steps; M4/M5 also omit the design's F5 end-to-end
   (`:568-570`) and "all remaining CF" (`:571-573`) scope.
4. **Scope boundaries consistent with D15?** Yes in principle: design
   `:631-633` restricts 6.0.0 to M0+M1+M2+M2.5 with F4/F6 red until 6.1.0, and
   `PRODUCT-TECH-REPORT:204` repeats that. The M2.5 release-guard step and the
   untracked M1 implementation do, however, sit awkwardly inside this boundary
   (the plan says M1 starts only after D15, yet an M1 deliverable
   `scripts/build_sdk_slice.py` is the only runtime file added by this commit).

## 2. P0 findings (blockers; each must be fixed and re-verified before PASS)

### P0-1 — M1's lock/resolver/ceremony obligations still have no test ID, path or command

- **Evidence:** `docs/coverage/HANDOVER-2026-12-10.md:97` lists "lock-file
  generation test; resolver test; signing-key ceremony (keyring/floor/rotation)
  documented and tested" as M1 exit criteria without names. Design
  `:535-545` repeats the three obligations without IDs. The sandbox spec's only
  M1 lock cases validate a pre-existing lockfile and do not generate one:
  `docs/design/test-spec-sandbox.md:221-223` (SBX-026 "missing wheel sha
  validation", SBX-027 "interpreter digest mismatch", SBX-028 "write denied").
  There is no case for `versions/<version>-<sha12>/` resolver behaviour, and
  no security/ceremony test anywhere in either test spec. A grep of the tree
  finds no `versions/<ver>` resolver test; the untracked
  `tests/test_assets_lock.py` contains
  `test_lock_records_interpreter_and_transitive_dependencies` (which calls
  `build_environment_lock`), but that file is not in `e227660b8` and the gate
  does not cite it.
- **Why it blocks:** M1 cannot go red or green; a fresh agent cannot tell what
  "lock-file generation test" means, which file it lives in, what fixture it
  needs, or which frozen protocol section defines its expectation. This is r6
  P0-1 (`docs/coverage/audit-plan-r6-2026-12-10.md:49`) verbatim, unclosed.
- **Acceptance test:** the M1 row names runnable node IDs, e.g.
  `tests/test_assets_lock.py::test_lock_records_interpreter_and_transitive_dependencies`
  plus a new `tests/test_layout_resolver.py::test_versions_dir_selects_highest_matching_sha12`
  (fixture under `tests/fixtures/protocols/CF-*` or a dedicated tree), and a
  ceremony artifact path (e.g. `docs/design/operations/signing-key-ceremony.md`)
  with a matching test that fails if the keyring/floor/rotation sections are
  absent. Running those exact commands at the gate commit must show the
  documented red state.

### P0-2 — D15 is still unsigned, the M1-0 gate cannot prove it, and the approval record is future-dated

- **Evidence:** `docs/coverage/HANDOVER-2026-12-10.md:28` says D15 "still needs
  an owner signature"; `:142` says work starts only after the owner's approval
  record; `§2` (`:35-57`) has the D15 scope row but no sign-off. The only
  artifact is `docs/design/protocols/APPROVAL-2.4.json`, which records the *D6
  freeze* (`:5-7` `approved_by: owner`, `approved_at: 2026-12-10`,
  `approval_ref` naming in-session messages m05731/m06452/m06679) and has
  `"recorded_at": "2026-12-10T05:20:00+08:00"` (`:17`) — 18 minutes **after**
  the commit (`05:02:04`) and later than the audit clock (`05:07`). The gate
  script only checks that `approved_by`/`approved_at` are non-empty strings
  (`scripts/check_protocol_status.py:63-66`); it never checks who signed, a
  real date, a scope, or that `approval_ref` resolves to anything. The product
  report (`PRODUCT-TECH-REPORT:58-59`) admits the script "只做哈希比较，签名是
  人工步骤", contradicting `HANDOVER:17`, which claims the script "verifies
  `APPROVAL-2.4.json` (owner, date, design + five protocol hashes)". The
  protocol's own admission row still says the signature is outstanding
  (`docs/design/protocols/PROTOCOL-STATUS.md:22`), so "frozen" is a hash
  snapshot, not an owner decision.
- **Why it blocks:** D15 is a *start* gate for M1–M2.5 and a *pass* condition
  for M1-0; as written, PASS means "the hashes match", not "the owner approved
  scope (M0+M1+M2+M2.5)". A future `recorded_at` proves no date validation
  exists, and the commit has already added an M1 deliverable
  (`scripts/build_sdk_slice.py`) before the sign-off.
- **Acceptance test:** add a signed D15 record to `HANDOVER §2` (signer name,
  date ≤ commit time, scope "M0+M1+M2+M2.5", revision 2.4 digest) and extend
  `scripts/check_protocol_status.py` to parse it; `tests/test_approval_record.py`
  must reject a record whose `approved_by != owner`, whose `approved_at` is in
  the future relative to `SOURCE_DATE_EPOCH`/commit, or whose `approval_ref`
  does not resolve to a committed artifact. At `e227660b8` that test must be
  red; after the fix, `python3 scripts/check_protocol_status.py` must print the
  D15 signer and scope.

### P0-3 — the §4.1 milestone table still is not the six-field contract the design requires

- **Evidence:** `docs/coverage/HANDOVER-2026-12-10.md:93-102` has five columns
  (Milestone | Contents | Owner | Estimate | Exit gate); the design's six
  fields (owner, contents, per-gate test IDs + fixture paths, estimate,
  rollback, dependencies) are absent. There is no M0 row at all (M0 exists only
  in design `:522-526` and in handover prose `:16/:28/:120/:142`). M2 `:98`
  still has the untestable "schema migration on a 5.12.67 data set"; M3 `:100`
  and M4 `:101` have no rollback or per-CF path; M4/M5 `:101-102` omit the
  design's F5 end-to-end (`:568-570`) and "all remaining CF" (`:571-573`);
  only M1 received fixture paths in this commit.
- **Why it blocks:** this is r6 P0-3 (`audit-plan-r6:89`) and the r6 acceptance
  was explicit: six-field table, M0 row, per-gate test IDs + fixture paths +
  rollback, and a generated diff against design §19. None of that is present,
  so the table cannot be machine-checked and a new agent still cannot execute
  M0/M2–M5 on inspection.
- **Acceptance test:** `scripts/check_plan_contract.py` (new) parses
  `HANDOVER §4.1` and design §19, fails unless every gate row has ≥1 test ID or
  fixture path per clause, M0 has its own row, and every data/migration gate
  has a rollback; run at `e227660b8` → red; after the rewrite → PASS, and the
  handover table renders with the six required columns.

### P0-4 — M2.5 and the release gate require guard scripts that do not exist

- **Evidence:** `HANDOVER:99` gates M2.5 on "guard-api/release re-run PASS";
  `HANDOVER:136-138` runs `python scripts/guard_adversarial.py --report` and
  `python scripts/guard_release.py` before tagging; `HANDOVER:150` lists
  `scripts/guard_api.py` and `scripts/guard_release.py` in the repo map;
  `AUDIT-CLOSURE:131-133` says they "still encode r1 expectations". `find . -name
  'guard_*.py'` returns nothing, `git ls-tree -r --name-only e227660b8 scripts`
  has no such script, and `git log --all -- scripts/guard_release.py
  scripts/guard_api.py` is empty — they never existed in this repository. The
  only related artifact is the handwritten
  `docs/coverage/guard-release-2026-12-10.md` ("Verdict: REJECT"), which cannot
  be reproduced.
- **Why it blocks:** one of the four 6.0.0 milestone gates cannot pass by
  construction, and the release checklist in §6 cannot be executed as written.
  This is also a truthfulness defect: the closure ledger claims the scripts
  exist. New in r7 (r6 did not flag it because the r6 plan text did not yet gate
  M2.5 on them).
- **Acceptance test:** either add `scripts/guard_api.py` and
  `scripts/guard_release.py` with documented checks (API/ABI and release
  hygiene per CAPSULE §11 / SLOT §6) and have M2.5 run them, or replace the
  gate with the existing `scripts/release_gate.py` and delete the references;
  then `python3 scripts/guard_release.py && python3 scripts/guard_api.py`
  must run at the gate commit, and `tests/test_guard_scripts.py` must assert
  the files are present and executable.

## 3. P1 findings (must reach zero before PASS)

| ID | Finding (file:line) | Why it matters | Acceptance test |
|---|---|---|---|
| P1-1 | `python` is absent; every documented command uses it (`HANDOVER:16,20,22-23,120,136-138`; design `:528`; sandbox SBX-122 `:375`). `command -v python` → none; the documented commands exit 127. (r6 P1-2, open) | The first command a new agent runs fails, including the M1-0 gate. | Document `python3` (and a venv bootstrap), or add a `python` shim; a smoke test runs the §0 commands with the documented interpreter and exits 0. |
| P1-2 | Red-state citations still disagree: `HANDOVER:22-23` says two red, `:127` names only `tests/test_stable_roots.py:83`, `PRODUCT-TECH-REPORT:188` says one sibling 用例; actual is `:83` + `:95`. (r6 P1-1, partial) | The "honest red" discipline is a release requirement; the one-line inventory is the evidence. | Cite both node IDs in all three places; extend `check_version_consistency.py` (or a doc test) to fail if the two lists differ. |
| P1-3 | Handover gates still reduce the design: `HANDOVER:101` omits F5 end-to-end (design `:568-570`) and `HANDOVER:102` omits "all remaining CF" (`:571-573`); `PRODUCT:200` omits lock/resolver/ceremony/version checks from M1. (r6 P1-3, partial) | Same gate, two definitions → "green" is ambiguous. | A single generated table is the source of truth; a test diffs handover/product gate cells against design §19 and fails on any reduction. |
| P1-4 | SDK slice ownership is still split four ways: `HANDOVER:97` puts `build_sdk_slice.py` in M1; design `:544-545` puts it in M1 and packaging in M3; `PRODUCT:203` lists "SDK 切片" under M3; sandbox spec `:701-705` says the builder writes `slots/<slot_abi>/<slot_version>/sdk/` (a slot-tree change), which is M3. (r6 P1-4, partial) | Either M1 changes the published slot layout (breaking 2.3 SDKs) or M3's work is mis-scoped; no test can pin which. | One milestone owns the builder, one owns packaging; a test asserts the builder only emits the manifest slice in M1 and the slot tree in M3. |
| P1-5 | V1..V5 fixture location contradicts itself: sandbox spec `:523` puts them top-level under `tests/fixtures/protocols/` "required by CAPSULE 8", while `:534-535` says every CF corpus lives under `tests/fixtures/protocols/<CF-id>/`; design `:497-503` says only `<CF-id>/` trees. (r6 P1-5, open) | Two layouts → two valid fixture trees; the CF-FIXTURE check cannot be written unambiguously. | Pick `<CF-id>/` (or top-level), update both specs and the fixture manifest test; `tests/fixtures/protocols/V*/` must be either present-and-checked or absent everywhere. |
| P1-6 | Sandbox spec §8 is stale: `:681` "CF-1..CF-12 have names only", `:685` "No protocol fixtures", `:687` "design is 633 lines" (actual 643), `:696` "design §17 does not define fixtures" — all contradicted by §6.3/§7.6 of the same file and design §17. (r6 P1-6, open) | §8 is where an auditor starts; it says the opposite of the normative sections. | Rewrite §8 from §6.3/§7.6/§10, fix the line count; add a doc-lint that greps for "names only"/"No protocol fixtures"/"633 lines". |
| P1-7 | The closure ledger is not a per-ID ledger: `AUDIT-CLOSURE:136-161` says "机械生成" but contains `?` cells, no r7 column and no per-finding closure; `audit-plan-r6` row reads 3/12 while `audit-code-r6` reads 0/6. (r6 P1-7, open) | The one table that decides "are we done" cannot be produced from the docs it claims to derive from. | Generate the table from the audit files (one row per P0/P1 with state, evidence, test), fail if any `?` remains; the r7 row must be filled by this audit. |
| P1-8 | `docs/coverage/RELEASE-6.0.0-REPORT.md` is untouched by the "close r6" commit: `:1` "编写中", `:7` cites `HANDOVER-2026-12-09.md`, `:57` GitHub v6.0.0 assets. (r6 P1-8, open) | The release report cites a superseded handover and an unpublished tag; it is the artifact auditors read. | Update or supersede the report (cite `HANDOVER-2026-12-10.md`, mark v6.0.0 unpublished); a link check fails on `HANDOVER-2026-12-09`. |
| P1-9 | `check_version_consistency.py` still does not do what the plan says: 71 lines, only `--root`/`--manifest` (`:49-50`), five app version sources (`:57-63`); no `--strict`, no protocol values, no slot set, no N/N-1. `HANDOVER:97` claims "覆盖协议值/槽集合/N/N-1"; design `:544`; sandbox SBX-122 `:375` invokes `--strict`. (r6 P1-9, open) | M1's version gate is claimed done but the command in the spec errors on the unknown flag; the "one source of truth" idea is unenforced. | Implement `--strict` (protocol digests, slot ABI set, N vs N-1) or correct all three claims; a test runs SBX-122 and expects exit 0 on a consistent tree and non-zero on drift. |
| P1-10 | The signing dependency/ceremony is still partial: `HANDOVER:97` says "add cryptography" but `git show HEAD:pyproject.toml | grep -c cryptography` = 0 (only the untracked `M pyproject.toml` adds it); no ceremony doc, no `cryptography` test; SBX-029..031 only cover rotation/floor. (r6 P1-11, partial) | M1's signing work cannot start without the dependency, and the ceremony remains "documented" only in prose. | Commit the dependency and a ceremony doc + test; the test signs/verifies a fixture capsule with an Ed25519 key and fails without `cryptography`. |
| P1-11 | M3 signing/notarization is still unowned and untested: `HANDOVER:100` (6.0.1 M3) contents include signing/notarization but the gate lists only CF-6/7/14/15/16/19; no script/ID. (r6 P1-10, partial) | A whole M3 deliverable has no exit criterion; 6.0.0 excludes M3, but the plan claims M3 is executable. | Name the command (e.g. `scripts/release_sign.py --notarize`) and a CI job, or mark the item OUT-OF-SCOPE in the M3 row. |
| P1-12 | M4 still bundles two independently failing workstreams (desktop import/bind UX + capability parity) and gates neither separately: `HANDOVER:101`, design `:568-570` (parity includes F5 end-to-end). (r6 P1-12, open) | If parity fails after UI is "done", the milestone cannot be partially green. | Split M4 into M4a (UI) and M4b (parity) with separate gates, or state parity-before-UI ordering in the row. |
| P1-13 | M1's CF set points at M3/M5 cases: design `:488` puts CF-19 in M1 *and* M3, but sandbox `:657` maps CF-19 only to SBX-037..039 (step half; §6.4 `:549` puts SBX-034..054 in M3); design `:478` puts CF-9 in M1, but sandbox `:647` maps it to SBX-078, which §6.4 puts in M5 (SBX-055..078) and which tests capsule schema, not the asset floor. (new) | Two clauses of the M1 gate cannot turn green without cases that the spec assigns to later milestones. | Add asset-floor cases for CF-9 and step-half cases for CF-19 under M1, or move those CFs out of the M1 gate and record why in design §19. |

## 4. P2 findings (fix, non-blocking)

- **P2-1 — attack-matrix arithmetic is double-counted.**
  `PRODUCT-TECH-REPORT:185-186` says "107 行（90 + 17）… 另含 17 行攻击矩阵" —
  17 is counted twice; `HANDOVER:126` gives the real split (90 base + 11 matrix
  + 2 security + 1 asset + 3 workspace = 107). Rewrite the sentence to match
  the handover breakdown.
- **P2-2 — stale "five application places" wording.** Design `:75` still says
  `check_version_consistency.py` covers "five application places"; M1
  (`:544`) extends it to protocol values, slot set and N/N-1, so the sentence
  is already false in intent. Update the sentence when P1-9 is fixed.
- **P2-3 — the handover never repeats the design's `not_run` rule.** Design
  `:501-503` says "A CF without a fixture is `not_run`, never `pass`", but
  `HANDOVER §4.1/§5` does not; with `tests/fixtures/protocols/` only untracked
  at `e227660b8`, a local pytest run can declare CF gates green against a tree
  the commit does not contain. State the rule in the handover gate prose and
  run gate commands in a clean worktree of the gate commit.

## 5. r6 closure table

State: CLOSED = fixed with evidence; PARTIAL = some acceptance criteria met;
OPEN = unchanged.

| r6 ID | r6 finding (short) | State at e227660b8 | Evidence |
|---|---|---|---|
| P0-1 | M1 lock-generation and resolver behaviour undefined | **OPEN** | `HANDOVER:97` unchanged; no case ID in `docs/design/test-spec-sandbox.md:221-223,637-660`; no resolver test. See P0-1. |
| P0-2 | M1-0 PASS is not owner proof; D15 absent | **OPEN** | `HANDOVER:28,142`, empty §2 sign-off; script checks presence only (`check_protocol_status.py:63-66`); approval `recorded_at` future. See P0-2. |
| P0-3 | Milestone table not six-field; M0/M3–M5 unexecutable | **OPEN** | `HANDOVER:93-102` still 5 columns; no M0 row; no rollback; M2–M5 paths absent. See P0-3. |
| P1-1 | Red-state inventory wrong in three places | **PARTIAL** | `HANDOVER:22-23` and `PRODUCT:187` now say two, but `HANDOVER:127` and `PRODUCT:188` still singular. See P1-2. |
| P1-2 | `python` missing on the target shell | **OPEN** | Verified `command -v python` empty; all docs still use `python`. See P1-1. |
| P1-3 | Handover/product gates reduce design §19 | **PARTIAL** | M1 gate now lists CFs but omits lock/resolver/ceremony; M4/M5 still omit design `:568-570/:571-573`. See P1-3. |
| P1-4 | SDK-slice ownership split across four docs | **PARTIAL** | `build_sdk_slice.py` now exists (M1) but `PRODUCT:203` says M3 and sandbox `:701-705` still describes slot-tree output. See P1-4. |
| P1-5 | V1..V5 top-level vs `<CF-id>/` split | **OPEN** | Sandbox `:523` vs `:534-535` unchanged. See P1-5. |
| P1-6 | Sandbox spec §8 contradicts itself | **OPEN** | `:681,:685,:687,:696` unchanged (633 vs 643 lines). See P1-6. |
| P1-7 | Closure ledger not per-ID / stale counts | **OPEN** | `AUDIT-CLOSURE:136-161` still `?`/no r7, plan 3/12. See P1-7. |
| P1-8 | Release report stale (12-09 handover, v6.0.0) | **OPEN** | `RELEASE-6.0.0-REPORT.md:1,7,57`; not in this commit's stat. See P1-8. |
| P1-9 | Version consistency still old five-source | **OPEN** | `check_version_consistency.py` 71 lines, `--root/--manifest` only; SBX-122 `--strict`. See P1-9. |
| P1-10 | M3 signing unowned/untested | **PARTIAL** | `HANDOVER:100` contents include signing; gate/script unchanged. See P1-11. |
| P1-11 | Key ceremony partial; `cryptography` dependency absent | **PARTIAL** | HEAD `pyproject.toml` has 0 `cryptography`; ceremony still prose. See P1-10. |
| P1-12 | M4 ordering (UI before parity) unspecified | **OPEN** | `HANDOVER:101`, design `:568-570` unchanged. See P1-12. |

## 6. Verdict

**REJECT.** M0+M1+M2+M2.5 is **not** executable as written:

- 4 P0 blockers (3 carried from r6, 1 new: the nonexistent guard scripts that
  M2.5 and the release gate depend on), plus the future-dated D15 approval
  record, which means the only "owner proof" on file cannot be a real sign-off.
- 13 P1 findings; all fifteen r6 items are open or partial, including every
  P0. The commit's subject ("Close r6 audit findings") is therefore not
  supported by the tree.
- The red/green discipline is empirically honest (5 archive + 2 resolver tests
  fail exactly as D17/M2.5 require), but the citations are stale and an
  uncommitted M1 implementation already exists, which contradicts
  `HANDOVER:114` and the D15 start gate.

To flip to PASS: close P0-1..P0-4 and P1-1..P1-13, then re-run
`python3 scripts/check_protocol_status.py`, the two test files (expect the
documented red/green split at the gate commit), the new `check_plan_contract`
and approval tests, and `python3 scripts/guard_release.py` — every command in
the gate rows must be copy-paste runnable and produce the stated result.

## 7. Post-audit drift (context, not part of the verdict)

While this audit was running the branch advanced from `e227660b8` to
`fe33914b2` ("Close r7 audit findings: one F table, topology rules, T118/E2E
cases, audited baseline"), a docs-only commit (9 files, +97/−67) that edits the
same docs and test specs; the previously untracked M1 assets/tests/fixtures
remain untracked and outside both commits. All citations and the verdict above
are pinned to `git show e227660b8:` objects; `fe33914b2` must be re-audited
separately. Preliminary spot check at `fe33914b2`: `APPROVAL-2.4.json` now has
`recorded_at 2026-12-10T05:10:54+08:00` (still after the audited commit), the
handover gains a `not_run` rule for untracked fixtures (`:128`), but
`scripts/guard_*.py` still do not exist and D15 still has no owner sign-off
(`HANDOVER:29`).
