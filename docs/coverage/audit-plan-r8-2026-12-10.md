# Audit plan r8 — 2026-12-10

**Audited revision:** `fe33914b2` on `release/candidate` ("Close r7 audit findings: one F table, topology rules, T118/E2E cases, audited baseline").
**Method:** all committed objects read with `git show fe33914b2:<path>`; the worktree was not judged. `fe33914b2` is docs-only against `e227660b8` (9 files, no code/tests/scripts), so r7's code evidence still applies. While this audit ran, HEAD moved to `b46012301` and a parallel M1/M2.5 workstream added untracked `operon/assets/`, `operon/capsule/`, `tests/fixtures/protocols/`, `tests/test_assets_*.py`; those are ignored here.

## Verdict

**REJECT.** M0/M1/M2.5 are not executable as written.

- **3 P0** — M1's CF gate is not reachable with M1 cases; the milestone table still has no M0 row and no testable M1 obligations; M2.5/release gates depend on guard scripts that do not exist.
- **18 P1** — fixture contract, version gate, `python`, stock-upgrade contradiction, missing gate clauses, parity/E2E artefacts, stale sandbox/handover/release text, and the closure ledger.
- **6 P2** — count arithmetic, abbreviated CF names, formatting, F6/F2b labelling.

No `FIXED` claim in this commit is accepted where the committed text still contradicts it. r7's four P0 are not closed: P0-1/P0-3/P0-4 are open; P0-2 is only partial.

## P0 findings

| ID | Evidence (file:line at fe33914b2) | What is wrong | Acceptance test to prove the fix |
|---|---|---|---|
| P0-1 | `docs/design/sandbox-capsule.md:555-556`; `docs/design/test-spec-sandbox.md:647,649,657,545-551`; `docs/design/test-spec-sandbox.md:632` | The M1 gate names CF-9, CF-10, CF-11 and CF-19 (asset half), but their only representative cases are outside M1: CF-9 → SBX-078 (C-SBX-19, §6.4 M5); CF-10 → SBX-121 (C-SBX-19, M5); CF-11 → SBX-010/013 (M2), SBX-064 (M5), SBX-125 (C-SBX-24, no M1 assignment); CF-19 → SBX-037..039 (C-SBX-10, M3), with no M1 asset-half case at all. `test-spec-sandbox.md:632` says the normative assertion for each CF is the cited case, so the M1 gate cannot be green from M1 work. | Add an M1 CF test node per gate CF (`tests/protocols/test_cf_<n>.py` or equivalent), run `pytest tests/protocols -q` at an M1-only commit and get green; assert in that test that every cited case for an M1 CF has milestone ≤ M1, or move the four CFs out of the M1 gate and record why in design §19. |
| P0-2 | `docs/coverage/HANDOVER-2026-12-10.md:104-111`; `docs/coverage/HANDOVER-2026-12-10.md:106`; `docs/design/sandbox-capsule.md:534-538,547-558` | The §4.1 table is still 5 columns (`Milestone/Contents/Owner/Estimate/Exit gate`), with no M0 row, no rollback/dependency field, and no per-milestone acceptance case. M1's lock-file generation, resolver, signing-key ceremony and version-consistency obligations are prose only; the gate row names no spec case, test file, pytest node or command. The design's M0 gate has no owner, estimate or acceptance test. | Rewrite §4.1 as the six-field contract (milestone, deliverables, owner, estimate, exit gate, rollback/dependency), one row per M0–M5. For every gate cell, require a `TC-DSK-*`/`SBX-*` ID or a pytest node; a doc test (`tests/test_plan_contract.py`) parses the table and fails on a missing field, an M0 row, or a gate cell with no resolvable ID. |
| P0-3 | `docs/coverage/HANDOVER-2026-12-10.md:108,145-150,160`; `docs/design/test-spec-desktop.md:514`; `docs/design/sandbox-capsule.md:569` | M2.5's gate ("guard-api/release re-run PASS") and the 6.0.0 release gate ("Both guards PASS") require `scripts/guard_api.py` and `scripts/guard_release.py`. Neither file exists at `fe33914b2`; `scripts/release_gate.py` is an artifact install E2E and contains no guard invocation. `HANDOVER:160` nevertheless lists the two guard scripts as available tools. | Add the two guard scripts with their checks and a `tests/test_guard_scripts.py` that asserts both files exist, are executable, and return 0 on a clean tree and non-zero on a seeded violation; or remove the guard clauses from M2.5/§5.3 and delete the tool-list entries. The gate must fail closed while a named script is absent. |

## P1 findings

| ID | Evidence (file:line at fe33914b2) | What is wrong | Acceptance test to prove the fix |
|---|---|---|---|
| P1-1 | `docs/design/sandbox-capsule.md:534-538`; `docs/coverage/HANDOVER-2026-12-10.md:104-111` | M0 is a design gate but has no row in the milestone table: no owner, estimate, exit test or dependency. The plan cannot show M0 is closed before M1 starts. | Add the M0 row and a `TC-DSK-*`/command for the freeze check; the §4.1 contract test asserts one row per M0–M5. |
| P1-2 | `docs/design/sandbox-capsule.md:507-517`; `docs/coverage/HANDOVER-2026-12-10.md:106`; `docs/coverage/HANDOVER-2026-12-10.md:202` | The fixture contract is not machine-checkable. `HANDOVER:106` writes `tests/fixtures/protocols/CF-2\|5\|.../` (shell alternation), not literal `CF-<n>` paths; design `:507` uses `<CF-id>/`. No gate says the fixtures must first be red: `:510` only says they land with the M1 commit, and `:514-517` only says "green". | Write one literal path per fixture (`tests/fixtures/protocols/CF-9/`) in §4.1; add a manifest test that enumerates the eleven M1 CF directories and fails if any is absent or empty; add the red state (test fails before the implementation) and record the red run in `docs/evidence/6.0.0/`. |
| P1-3 | `scripts/check_version_consistency.py:46-67`; `docs/design/sandbox-capsule.md:556-557`; `docs/design/test-spec-sandbox.md:375` | The M1 gate says `check_version_consistency.py` validates the five protocol values and that `tests/test_version_consistency.py` extends it to slots/N-1. At the audited commit the script checks only pyproject/frontend/desktop/installer (+ optional manifest), has no protocol input, no slot set, no N/N-1, and rejects `--strict` (SBX-122 expects exit 0). | Implement `--strict` (protocol digests from `freeze.json`, slot ABI set, N vs N-1) or correct the gate and SBX-122; add `tests/test_version_consistency.py` cases that pass on a consistent tree and fail on a mutated protocol hash/slot set. |
| P1-4 | `docs/design/sandbox-capsule.md:540`; `docs/coverage/HANDOVER-2026-12-10.md:190`; `docs/design/test-spec-desktop.md:509` | The first command a new agent runs is `python scripts/check_protocol_status.py`. `command -v python` is empty in the platform shell (only `python3` exists), so the M1-0 gate and the release-gate command fail with 127. | Document `python3` (or add a `python` shim/venv bootstrap); a smoke test runs every documented command in §0/§4.1/§5.3 with the documented interpreter and exits 0. |
| P1-5 | `docs/design/test-spec-desktop.md:159`; `docs/design/test-spec-desktop.md:160`; `docs/design/sandbox-capsule.md:398-400`; `docs/coverage/HANDOVER-2026-12-10.md:150` | TC-DSK-022 (stock 5.12.67, REL-F2b) says that after M2.5 the stock tree "stays intact". TC-DSK-023 and design `:398-399` say a successful upgrade deletes the replaced tree; handover `:150` repeats "成功后删旧树". The gate's expected result contradicts the owner decision and the sibling case. | Change TC-022's expected result to "new tree installed, old tree deleted after the post-switch window, stable data intact" (or explicitly make receipt-less 5.x an exception with a retention rule); add a test that after success `versions/` contains exactly the new tree and `TC-DSK-023` passes. |
| P1-6 | `docs/design/sandbox-capsule.md:563-569`; `docs/design/test-spec-desktop.md:223,399-400`; `docs/coverage/HANDOVER-2026-12-10.md:108` | Design `:564` cites TC-DSK-073/075 for single-instance + multi-root, but TC-073 is a directory audit (no single-instance content); TC-075 is single-instance and TC-076 is multi-root. The M2.5 gate lists only TC-072 plus a generic sibling test, omitting TC-023 (successful deletion), TC-075 and TC-076. | Cite TC-075 and TC-076 (not 073) in design `:564`; add TC-023/075/076 to the M2.5 gate; a doc test fails if the design gate cell and the §4.1 M2.5 gate cell differ. |
| P1-7 | `docs/design/sandbox-capsule.md:571-572`; `docs/design/test-spec-desktop.md:170,172`; `docs/coverage/AUDIT-CLOSURE-2026-12-10.md:38` | Design `:571-572` defines F1 as "resource/dependency install" and F3 as "operator install". The authoritative F table (closure `:38`) says F1 = installer killed, F3 = profile renamed. A gate row that cites F1/F3 therefore has two expectations. | Replace the design `:571-572` definitions with the §3.3 text (or delete them and point to §3.3); a doc test diffs the F definitions against `test-spec-desktop.md:170-176` and fails on any difference. |
| P1-8 | `docs/coverage/HANDOVER-2026-12-10.md:110-111`; `docs/design/sandbox-capsule.md:582-586` | The handover M4 gate omits the design's "F5 end-to-end"; the M5 gate omits "all remaining CF". The same milestone has two different exit criteria. | Regenerate the §4.1 gate cells from design §19 (single source), or add the missing clauses; a `tests/test_plan_contract.py` diff fails on reduction. |
| P1-9 | `docs/coverage/HANDOVER-2026-12-10.md:110`; `docs/design/sandbox-capsule.md:582-584`; `docs/design/test-spec-sandbox.md:326-329` | M4's "capability parity" has no test ID, test file or command. SBX-082 exists (`test-spec-sandbox.md:329`) and defines the parity assertion, but the gate does not cite it; the `capabilities/index.json` + schema + four adapters are not in the milestone contents as a testable deliverable. | Cite SBX-082 in the M4 gate; add `tests/test_capability_parity.py` (or the SBX-082 automation target) that runs the registry dump and per-adapter smoke test; a gate cell without an ID fails the doc test. |
| P1-10 | `docs/coverage/AUDIT-CLOSURE-2026-12-10.md:141-146`; `docs/coverage/HANDOVER-2026-12-10.md:135-136` | §10 is a 9-column per-audit-type table, not the required 7-column per-open-item ledger: the doc/plan/code rows are `待 r7 回填` with `-` counts, the test row says 1 P0/6 P1 while r7 has 4 P0/13 P1, all baselines are `e227660b8`, and the r7 reports it cites are not in the commit. There is no row for any individual open P0/P1. | Replace §10 with one row per open item: `type / id / severity / owner / milestone / acceptance / state`; no `?`/`待` cells; a `tests/test_audit_ledger.py` parses it, fails on a missing owner/milestone/acceptance, and cross-checks counts against the latest reports. |
| P1-11 | `docs/design/test-spec-desktop.md:401-405`; `docs/coverage/HANDOVER-2026-12-10.md:139` | TC-DSK-195..199 exist and cover T118, remote operators, raw SSH text, real env and `pip check`, but 195/196 target `scripts/remote_e2e.py`, which does not exist and has no deliverable row; 197-199 are "new" with no owner. TC-195 is tagged C-DSK-11 (resources), not C-DSK-14 (platform API), and T118 is claimed as a 6.0.0 gate at `HANDOVER:139` while design's M2.5 gate (`:568`) does not list TC-195. | Add `scripts/remote_e2e.py` to an M5/M2.5 deliverable row with the five cases; retag TC-195 to C-DSK-14; add TC-195 to the M2.5/6.0.0 gate or remove the claim from `HANDOVER:139`; a dry-run test executes `remote_e2e.py --case H7.2` and asserts the file exists and exits 0. |
| P1-12 | `docs/design/test-spec-sandbox.md:676-687`; `docs/design/test-spec-sandbox.md:132`; `docs/design/test-spec-sandbox.md:698-705` | §8 is still stale: it says "no version.py", "CF-1..CF-12 names only", "no fixtures", "design is 633 lines" (actual 657), while §6.3/§7.6 define 22 CFs and fixtures. `:132` says `scripts/build_sdk_slice.py` is absent, but it is in the commit. `:698-705` says the builder writes `slots/<abi>/<ver>/sdk/`, but `scripts/build_sdk_slice.py` only emits the read-only slice; no test pins which milestone writes the slot tree. | Rewrite §8 from §6.3/§7.6/§10 and fix the line count; add a doc-lint that greps for "names only"/"No protocol fixtures"/"633 lines"/"absent"; one milestone owns the builder and one owns packaging, with a test asserting the M1 builder emits only the manifest slice. |
| P1-13 | `docs/coverage/HANDOVER-2026-12-10.md:158-160,174-186`; `docs/coverage/RELEASE-6.0.0-REPORT.md:1-9` | `HANDOVER:160` lists `guard_api.py`/`guard_release.py` as tools; `:158` claims "two guards", `:174-186` reports r4/r5 status as current, and `:186` runs `## 10` into the previous paragraph. The release report is still "编写中", cites `HANDOVER-2026-12-09.md` and GitHub v6.0.0, and was not updated by this commit. | Update §7/§9 to the fe33914b2 state, split the malformed heading, and update the release report to cite HANDOVER-2026-12-10, the new tag, and the actual guard result; a link check fails on `HANDOVER-2026-12-09` and a doc-lint fails on the missing blank line. |
| P1-14 | `docs/design/sandbox-capsule.md:403-409`; `docs/design/test-spec-desktop.md:399-400` | The owner decision "a locally launched app maps one-to-one to its remote peer; attaching two peers is an error" has no test case. Design `:409` says TC-075/076 enforce it, but TC-075 is single-instance and TC-076 is multi-root; neither attaches a second peer. | Add a case (e.g. TC-DSK-200) that attaches a second remote peer to one local app and expects an explicit error; add it to the M5 gate; a platform-API test runs it and asserts the error vocabulary. |
| P1-15 | `docs/coverage/HANDOVER-2026-12-10.md:109`; `docs/design/sandbox-capsule.md:551-557`; `pyproject.toml` (no `cryptography`) | M3's signing/notarization is in the contents but the M3 gate lists only CF-6/7/14/15/16/19; no command, script or CI job. M1 says "add cryptography" and "signing-key ceremony documented and tested", but the dependency is absent at the audited commit and the ceremony is prose only. | Add `scripts/release_sign.py --notarize` (or equivalent) with a CI job to the M3 gate; add `cryptography` + a ceremony doc and `tests/test_signing.py` that signs/verifies a fixture key; the test fails if the dependency or doc is missing. |
| P1-16 | `docs/coverage/HANDOVER-2026-12-10.md:107`; `docs/design/sandbox-capsule.md:559-562` | M2's "schema migration on a 5.12.67 data set" has no fixture path, case ID or command. The 5.12.67 install/data set is not committed and no TC-DSK case owns the migration. | Add the 5.12.67 fixture path (or a deterministic builder) and a `TC-DSK-*` case; a test runs the migration on that fixture and asserts idempotence and rollback. |
| P1-17 | `scripts/check_protocol_status.py:63-76`; `docs/coverage/HANDOVER-2026-12-10.md:28-30`; `docs/design/protocols/APPROVAL-2.4.json` | The approval now records the architecture rules and `recorded_at` 05:10:54 (before the 05:11:21 commit), but it does not sign the D15 scope `6.0.0 = M0+M1+M2+M2.5`; `HANDOVER:29` still says D15 needs an owner signature. The M1-0 gate checks only field presence and hashes, not the D15 scope or `approval_ref` content. | Add the D15 scope sentence to the approval (or a separate D15 record) and make `check_protocol_status.py` assert it; a test mutates the scope and expects the gate to fail. |
| P1-18 | `docs/design/test-spec-sandbox.md:523,534-535`; `docs/design/sandbox-capsule.md:507-512` | V1–V5 fixture location still contradicts: `:523` puts them top-level under `tests/fixtures/protocols/`, `:534-535` puts every CF corpus under `<CF-id>/`; design §17 puts everything under `<CF-id>/`. | Pick one layout, update both specs and the fixture manifest test; assert `tests/fixtures/protocols/V*` is either present-and-checked or absent everywhere. |

## P2 findings

| ID | Evidence (file:line at fe33914b2) | What is wrong | Acceptance test |
|---|---|---|---|
| P2-1 | `docs/coverage/PRODUCT-TECH-REPORT-2026-12-10.md:184-186` | "107 行（90 + 17）… 另含 17 行攻击矩阵" counts the 17 attack rows twice (90 + 17 + 17 = 124), while the real split is 90 + 11 + 2 + 1 + 3 = 107. | Rewrite to the handover breakdown; a count test compares the product sentence with the spec row counts. |
| P2-2 | `docs/design/test-spec-sandbox.md:658-659`; `docs/design/sandbox-capsule.md:499-500` | The mapping table abbreviates CF-20/CF-21 as "uninstall/GC with a live lease" and "locked installation / tampered manifest"; design names "Uninstall/purge with a running slot and a pinned sandbox" and "Install from locked constraints; tampered manifest rejected". The CF-8/9/21/22 representative sets are loose (e.g. CF-9 → SBX-078 is a compatibility case, not an asset-floor downgrade). | Use the design's exact names and add one representative case per CF that directly asserts the named attack; a doc test diffs the mapping names against design §17. |
| P2-3 | `docs/coverage/HANDOVER-2026-12-10.md:186` | `## 10. 下一步` is appended to the preceding sentence; the section heading is not a heading. | Split into a blank line + heading; markdown lint. |
| P2-4 | `docs/design/test-spec-desktop.md:173,176`; `docs/coverage/AUDIT-CLOSURE-2026-12-10.md:38` | F4 says 6.1.0; F6's row does not, though closure `:38` says F4/F6 = 6.1.0. `F2b` appears in handover/design but is not in the F table (it is `REL-F2b`, the stock 5.12.67 path). | Add "6.1.0 gate" to F6 and a one-line note that F2b is REL-F2b; a doc test checks the F rows against closure. |
| P2-5 | `docs/coverage/AUDIT-CLOSURE-2026-12-10.md:32` | P0-06's M1 fixture list is `CF-2/5/8/9/10/11/12/18/21/22`, omitting CF-19, which the M1 gate includes (`design:555`). | Add CF-19 (asset half) to the list; a doc test compares the ledger list with design §19. |
| P2-6 | `docs/coverage/HANDOVER-2026-12-10.md:111` | M5's "matrix" has no `SBX-110..114` IDs and no test path. | Cite the matrix cases; gate-cell ID check. |

## Re-check of audit-plan-r7 open items

r7 report is untracked at `fe33914b2`; status below is against committed files.

| r7 ID | r7 issue | Status at fe33914b2 | Evidence |
|---|---|---|---|
| P0-1 | M1 lock/resolver/ceremony obligations have no test ID/path/command | **OPEN** | `HANDOVER:106` still prose; no case/pytest node. |
| P0-2 | D15 unsigned; M1-0 cannot prove it; approval future-dated | **PARTIAL** | `APPROVAL-2.4.json` now has architecture rules + `recorded_at` 05:10:54; `HANDOVER:29` still says D15 needs signature; `check_protocol_status.py:63-76` checks only hashes/presence. |
| P0-3 | §4.1 table not the six-field contract | **OPEN** | `HANDOVER:104-111`: 5 columns, no M0 row, no rollback/dependency. |
| P0-4 | Guard scripts required but absent | **OPEN** | `HANDOVER:108,160`; `DESKTOP:514`; no `scripts/guard_*.py`. |
| P1-1 | `python` absent; documented commands fail | **OPEN** | `command -v python` empty; `DESIGN:540`, `HANDOVER:190`, `DESKTOP:509`. |
| P1-2 | Red-state citations disagree | **OPEN** | `HANDOVER:137` names only `test_stable_roots.py:83`; actual red nodes are `:83` and `:95`; `PRODUCT:188` says one. |
| P1-3 | Handover gates reduce design | **OPEN** | `HANDOVER:110` omits F5 E2E; `:111` omits all remaining CF. |
| P1-4 | SDK slice ownership split | **PARTIAL** | `build_sdk_slice.py` exists in M1; `PRODUCT:203` lists SDK slice under M3; `SANDBOX:698-705` still describes slot-tree output. |
| P1-5 | V1–V5 top-level vs `<CF-id>/` | **OPEN** | `SANDBOX:523` vs `:534-535`; design §17 `<CF-id>/`. |
| P1-6 | Sandbox §8 stale | **OPEN** | `SANDBOX:676-687` (no version.py, CF-1..12, 633 lines). |
| P1-7 | Closure ledger not per-ID | **PARTIAL** | `CLOSURE:141-146` is now human-maintained and has no `?`, but is still 9-column per-audit-type with `待 r7 回填` rows. |
| P1-8 | Release report stale | **OPEN** | `RELEASE-6.0.0-REPORT.md:1-9` cites HANDOVER-2026-12-09 and v6.0.0. |
| P1-9 | Version consistency still old | **OPEN** | `check_version_consistency.py:46-67`: 4 sources + optional manifest; no `--strict`/protocols/slots/N-1. |
| P1-10 | Signing dependency/ceremony partial | **OPEN** | `pyproject.toml` has no `cryptography`; ceremony is prose. |
| P1-11 | M3 signing/notarization unowned/untested | **PARTIAL** | `HANDOVER:109` contents include signing; gate still only CFs. |
| P1-12 | M4 bundles UI + parity | **OPEN** | `HANDOVER:110`; design `:582-584`; 12–16, lead. |
| P1-13 | M1 CF-9/CF-19 point at later milestones | **OPEN** | `DESIGN:555`; `SANDBOX:647,657`; §6.4 M5/M3. |
| P2-1 | Product attack-matrix double count | **OPEN** | `PRODUCT:184-186`. |
| P2-2 | "Five application places" stale | **OPEN** | `DESIGN:75`; script has 4 + optional manifest. |
| P2-3 | Handover never repeats `not_run` | **FIXED** | `HANDOVER:202` states "无夹具 = not_run". |

## Gate-executability check (a–g)

| Criterion | Result | Evidence |
|---|---|---|
| (a) every gate row has an existing case with matching ID/expectation | **FAIL** | M1 non-CF obligations have no case (`P0-2`); M2.5 cites TC-073 for the wrong expectation (`P1-6`); M4 parity and F5 E2E lack case IDs (`P1-8`, `P1-9`). |
| (b) CF gates name real fixtures and M1 expects every one red-then-green | **FAIL** | Fixtures are required (`DESIGN:507-517`, `HANDOVER:106`) but no literal `CF-<n>-*` path or test file is named; no red-first requirement anywhere (`P1-2`). |
| (c) CF mapping matches design §17 names | **PASS with P2** | The 22 IDs and milestones match; CF-20/21 abbreviated, CF-8/9/21/22 representative sets loose (`P2-2`). |
| (d) closure ledger is a human-maintained 7-column per-item table, no invented FIXED | **FAIL** | 9 columns, per-audit-type, 3 placeholder rows, counts disagree (`P1-10`); §1 P0-12/P1-3 FIXED contradicted (`P1-7`, `P2-1`). |
| (e) counts/roles/paths/time budgets consistent | **FAIL (minor)** | 114/107 counts agree; product double count (`P2-1`); fixture path ambiguous (`P1-2`); M2.5/M3/M4 gates inconsistent (`P1-6`, `P1-8`). Roles/time themselves are consistent. |
| (f) CF/version-consistency/capability-parity artefacts are real with a stated test | **FAIL** | CF fixtures/test path missing (`P1-2`); version script lacks protocol/slot/N-1 and `--strict` (`P1-3`); parity has no case/test (`P1-9`). |
| (g) no gate depends on something that only exists after it | **FAIL** | M1 CF-9/10/11/19 → M5/M3 cases (`P0-1`); M2.5/release → absent guard scripts (`P0-3`). |

## Acceptance criteria for re-audit

An r9 PASS requires all of the following in one commit:

1. `P0-1`–`P0-3` closed with the tests above; `P1-1`–`P1-18` at zero.
2. `HANDOVER:104-111` replaced by one generated six-field milestone table (M0–M5), with each gate cell resolving to a case/test.
3. `tests/protocols/` contains an executable node per M1/M2 CF, and the M1 run is recorded red before implementation and green after.
4. `scripts/check_version_consistency.py --strict` and `tests/test_version_consistency.py` pass; `python`/`python3` is documented and smoke-tested.
5. `AUDIT-CLOSURE §10` is a 7-column per-open-item table with owner/milestone/acceptance for every item and no `待`/`-` cells.
6. `TC-DSK-022` and `TC-DSK-023` agree with the owner decision and with each other; `TC-DSK-075/076` are cited by the M2.5 gate.
7. `scripts/remote_e2e.py`, the M4 parity test and the M3 signing command exist with the gate citations above.
8. `docs/design/test-spec-sandbox.md §8`, `HANDOVER §7/§9`, and `RELEASE-6.0.0-REPORT.md` are current at the audited commit.

## Evidence commands

```bash
git show fe33914b2:docs/design/sandbox-capsule.md | sed -n '478,501p;503,517p;534,586p'
git show fe33914b2:docs/coverage/HANDOVER-2026-12-10.md | sed -n '104,115p;132,152p'
git show fe33914b2:docs/design/test-spec-desktop.md | sed -n '157,160p;395,405p;507,522p'
git show fe33914b2:docs/design/test-spec-sandbox.md | sed -n '523,551p;637,660p;676,687p'
git show fe33914b2:docs/coverage/AUDIT-CLOSURE-2026-12-10.md | sed -n '136,148p'
git show fe33914b2:scripts/check_version_consistency.py | nl -ba
git show fe33914b2:scripts/check_protocol_status.py | sed -n '40,95p'
git ls-tree -r --name-only fe33914b2 scripts/ | grep -E 'guard_|release_gate|build_sdk_slice'
git ls-tree -r --name-only fe33914b2 tests/fixtures/protocols tests/test_version_consistency.py
```
