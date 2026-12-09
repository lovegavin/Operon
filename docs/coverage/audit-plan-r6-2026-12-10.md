# Plan viability audit r6 — Operon 6.0.0/6.0.1/6.1.0

- Commit audited: `1addbc5fc69de401be649ea1f0d8c2104d007a6d` (`Close r5 audit findings on handover, protocols and specs`), committed `2026-12-10T04:35:46+08:00`.
- Question: can a fresh conversation take `docs/coverage/HANDOVER-2026-12-10.md` plus an empty context and execute M1 with no further clarification, then M2, M2.5, M3–M5 on paper?
- Scope: handover, design rev 2.4, five protocols, both test specs, product/release reports, closure, r5 audit, and the cited scripts/tests at HEAD.
- Verdict: **REJECT** — **3 P0, 12 P1**. PASS requires zero P0 and zero open P1.

## 0. Base facts (git, not prose)

`git log --oneline -5`:

```
1addbc5fc Close r5 audit findings on handover, protocols and specs
f1c1f5cf8 Close r4 audit findings on fixtures, gates and release guards
a21fe45e2 Close r3 audit findings and refresh protocol approval
8c4fc6190 Add independent code audit r4 report
ae5bcf161 Close r3/r4 audit findings and refresh protocol approval
```

`git show --stat HEAD`: 11 files changed, all documentation/protocol/hash files; no runtime code. `git status --short` is clean except the pre-existing untracked `docs/coverage/audit-test-r5-2026-12-10.md` (not created by this audit).

Gate at HEAD (run from the repo root):

```
$ python3 scripts/check_protocol_status.py
ok design f073c31c4eb8
ok CAPSULE-MANIFEST-v1.md 831aecf99e56
ok RECEIPT-STATE-v1.md 3759ad5244e9
ok SLOT-ABI-v1.md 06007d45c0a4
ok REMOTE-CAPSULE-v1.md 95803df0b189
ok ASSET-MANIFEST-v1.md d2d913b65565
PASS protocol status 2.4 (approved 2026-12-10 by owner)
```

`python` is not installed in the documented WSL shell (`command -v python` → none; `python3` → `/usr/bin/python3`). This matters because every handover gate spells the command as `python`.

Red-state evidence at HEAD:

```
$ python3 -m pytest tests/test_archive_extraction.py tests/test_stable_roots.py -q --tb=line
...
7 failed, 7 passed, 2 warnings in 0.45s
```

The 7 failures are the 5 archive rejection tests plus `test_workspace_defaults_to_the_sibling_of_the_app_root` (`tests/test_stable_roots.py:83`) and `test_sibling_workspace_resolves` (`:95`). No xfail. The outside-workspace rejection case is green. This is honest red-first behavior, but it is not the state the handover describes (see P1-1).

## 1. P0 — release-chain blockers

### P0-1 M1's exit gate requires a lock-generation test that is undefined and a resolver test that belongs to M2.5

Evidence:

- `HANDOVER:98` requires, beyond the CF subset: `lock-file generation test; resolver test; signing-key ceremony (keyring/floor/rotation) documented and tested`.
- Lock generation: no spec case exists. C-SBX-08 is lock *validation* — `SBX-026` rejects a lock missing a wheel sha256 and `SBX-027` rejects an interpreter digest mismatch (`docs/design/test-spec-sandbox.md:218-222`); neither generates `environment.lock.json`. The existing `tests/test_environment_install_lock.py` tests the old cross-process slot mutex (`test_slot_is_backed_by_a_file_lock`), not `environment.lock.json` generation. The gate gives no file path, node ID, or command.
- Resolver: the only resolver case is `TC-DSK-072` (`docs/design/test-spec-desktop.md:222`), an M2.5 case. Its tests are `tests/test_stable_roots.py:83` and `:95`, both red until M2.5 (handover `:100`). If the gate instead means a version resolver (`versions/<ver>-<sha12>`), no spec ID or file exists either.
- Key ceremony is the one item that is at least traceable: ASSET §2 (`docs/design/protocols/ASSET-MANIFEST-v1.md:30-36`) defines `keys.json`, `floor.json`, rotation and revocation, and `SBX-029..031` with the `keys/` fixture (`test-spec-sandbox.md:525`) test them. The remaining gap is keyring/signing ceremony coverage, tracked as P1-11 rather than here.
- Design §19's M1 gate (`docs/design/sandbox-capsule.md:541-544`) contains neither the lock test nor the resolver test; it requires the CF subset, version consistency, and `build_sdk_slice.py`. So the handover adds two items the frozen design does not define.
- The gate line gives no file path, pytest node ID, or command for the lock/resolver items.

Why it blocks a fresh conversation: the M1 gate is the first gate after the freeze. A fresh agent cannot tell what `lock-file generation test` refers to, and cannot run the resolver test without pulling M2.5 forward. The only safe options are to invent a lock test (not in the frozen spec) or to mark an M2.5 red test as an M1 gate (making M1 unpassable). M1 cannot exit deterministically.

Smallest acceptance test:

1. Add one spec row for lock generation with a stable ID (`SBX-xxx`), the test file, the command, and the pass condition; or delete `lock-file generation test` from `HANDOVER:98`.
2. Move `resolver test` to the M2.5 row and gate, or add a distinct version-resolver case with ID/path if that is what M1 means.
3. At HEAD, `pytest --collect-only` must collect each new ID and it must be red/blocked, not green.
4. A doc test asserts that every test named in the M1 exit gate appears in a spec table and in a collected pytest node.

### P0-2 The M1-0 "PASS" is not proof of an owner decision, and the D15 approval is still absent

Evidence:

- `HANDOVER:29-30` says D15 "still needs an owner signature"; `:143` says work may not start before "D15 范围 … 需 owner 批准记录"; `:180` says to confirm that record in §2 "否则先请示"; `:181` then tells the operator to run M1-0 and start M1. §2 has no approval record — only the D15 scope text at `:54`.
- §4.2 `:111` simultaneously claims "owner 批准记录 `APPROVAL-2.4.json` 与 `freeze.json` 已提交". That conflates the protocol-freeze approval (D6/M1-0) with the D15 scope decision. They are different owner decisions.
- `docs/design/protocols/APPROVAL-2.4.json:5-7` has `approved_by: "owner"` (a free string), `approved_at: "2026-12-10"`, and `approval_ref` pointing at session messages `m05731`/`m06452`; no signed artifact, issue, or commit is named. `:18` has `recorded_at: "2026-12-10T05:14:00+08:00"`, which is 38 minutes **after** the commit that contains the file (`04:35:46+08:00`) and after this audit's clock (`04:41:44+08:00`).
- `scripts/check_protocol_status.py:63-69` only checks that the fields are non-empty and that `decision == "approved"`. It never checks `approved_by == "owner"`, never compares `recorded_at`/`approved_at` to the commit or the current time, never resolves `approval_ref`, and never checks the D15 scope. `:99` then prints `PASS … approved … by owner` regardless.
- The script is honest about the two things it does check: a missing approval prints `BLOCKED` (`:60-62`) and `--write` refuses when the approval hashes do not match (`:78-83`). It is not honest about the meaning of "approved".

Why it blocks a fresh conversation: the documented start condition is an owner decision that does not exist in the tree. Running the gate yields PASS and invites M1 work; reading §1/§10 yields "ask the owner". The same file says both. A future-dated `recorded_at` means the committed record cannot be a contemporaneous owner signature, so the gate's PASS is self-assertion, not evidence.

Smallest acceptance test (clean clone):

1. Move `docs/design/protocols/APPROVAL-2.4.json` aside → gate must print `BLOCKED` and exit 1 (it does).
2. Restore a record with `approved_by: "not-the-owner"` → gate must fail; currently it passes.
3. Restore a record with `recorded_at` later than `git log -1 --format=%cI` → gate must fail; currently it passes.
4. Require a D15 scope field (`6.0.0 = M0+M1+M2+M2.5`) and a resolvable approval ref (commit/issue URL); a record missing either must fail.
5. Only then may `HANDOVER:181` say "M1-0 PASS" without a second owner query.

### P0-3 The milestone table is not a six-field execution contract; M0 has no row and M3–M5 have no rollback or per-CF fixture/case

Evidence:

- `HANDOVER:96` has five columns: `Milestone | Contents | Owner | Estimate | Exit gate`. There is no Goal, Spec anchors, Deliverable, or Rollback column. `Contents` partly covers deliverable, but nothing maps a milestone to the design/protocol sections it implements.
- M0 is not a row at all. It appears only in prose (`HANDOVER:28,54,143`). It has no owner, estimate, deliverable, or rollback in the handover. The M1-0 hash gate (`docs/design/sandbox-capsule.md:526-529`) is the only freeze check; the handover neither presents it as M0's exit gate nor records the owner/sign-off artifact.
- M3–M5 (`HANDOVER:101-103`) list contents and CF IDs but no spec section anchors, no fixture path, no case ID, and no rollback. Their gates are `CF-6/7/14/15/16/19 green`, `capability parity; CF-20; F4/F6 recorded red`, and `CF-3/17; remote run E2E; matrix` — none names a test path or command.
- The handover's gates are weaker than design §19 in two places: M4 omits the design's `F5 end-to-end` (`docs/design/sandbox-capsule.md:568`), and M5 omits `all remaining CF` (`:570`). A milestone can pass the handover and fail the design.
- Design §17 says every CF fixture is authored by the first milestone whose gate names it and lives at `tests/fixtures/protocols/<CF-id>/` (`docs/design/sandbox-capsule.md:493-498`). The handover's M2–M5 rows name CFs without a path or case ID, and r5's requested `MANIFEST.json` mapping `{milestone, path, case_id}` does not exist.
- Rollback is written only for M2.5 (D16, `HANDOVER:55`). M1/M2/M3/M4/M5 have no rollback or "no rollback because …" statement.

Why it blocks a fresh conversation: M1 can be attempted, but M2–M5 cannot be executed "on paper" from this table: a fresh agent must re-derive each gate from design §19 and each fixture from §17, then guess case IDs from the sandbox spec. That is exactly the clarification the handover is supposed to remove. M0's freeze deliverable is also not a row, so the first milestone has no owner/estimate/rollback.

Smallest acceptance test:

1. Replace §4.1 with one row per M0–M5 and the six columns; M0 row names the sign-off artifact and owner.
2. For every CF named in a gate, the row gives `tests/fixtures/protocols/<CF-id>/` and a case ID; a test parses design §17 plus this table and fails on any missing CF/path/case.
3. Add a "Rollback" cell per milestone (for M1: restore store/lock from backup; M2: keep old builder; M3: unpin slot; M4: disable capability entry; M5: revoke token).
4. A doc test compares the handover gate text to design §19 and fails on the M4/M5 omissions above.

## 2. P1 — plan gaps that keep PASS closed

| ID | Finding and file:line | Why it blocks a fresh conversation | Smallest acceptance test |
|---|---|---|---|
| P1-1 | Red-state inventory is wrong in three places: `HANDOVER:22` says "one red sibling-workspace test"; `:118` says "two red tests (resolver default sibling + external rejection)"; `:128` names only `tests/test_stable_roots.py:83` and says the external rejection is green. Actual: `:83` **and** `:95` fail; the external-rejection case passes. `PRODUCT-TECH-REPORT-2026-12-10.md:193` and `AUDIT-CLOSURE:37` repeat the singular claim. | The first reproduction command in §0 produces a different red set than the handover says. A fresh agent cannot distinguish the documented pre-existing red from a regression, and may "fix" the already-green external-rejection case. | Run the exact command in `HANDOVER:20-22`; assert `7 failed, 7 passed` and the seven node IDs. Update `:22/:118/:128`, product `:193`, closure `:37`; add a doc test that the named node IDs are exactly the failing set. |
| P1-2 | Every gate command uses `python` (`HANDOVER:16,20,180`; `docs/design/sandbox-capsule.md:526`), but `python` is absent in the WSL repo shell; only `python3` works. | A fresh conversation's first gate command exits 127 (`python: command not found`), which looks like a broken plan rather than a PATH detail. | Run `python scripts/check_protocol_status.py` from the repo root → currently 127. Either change every command to `python3` or document the interpreter/venv in §0. Test: copy-paste each §0/§10 command into a clean shell; all must exit 0/1 for the intended reason, not 127. |
| P1-3 | Cross-document gate reductions: product `:205` M1 gate omits CF-5, CF-19 and the version test; product `:209` puts F4/F6 in M4 while `:212-213` says they are 6.1.0 gates; handover `:102` M4 omits design `:568` `F5 end-to-end`; handover `:103` M5 omits design `:570` `all remaining CF`. | An agent that follows the product report under-tests M1 and implements F4/F6 in 6.0.1; an agent that follows the handover skips F5 E2E at M4 and remaining CFs at M5. The release gate can be green against one document and red against another. | One generated gate matrix (milestone × CF/F-case) parsed from handover §4.1, design §19 and product §11; a doc test fails on any set difference. At minimum copy design `:568,:570` into the handover and delete F4/F6 from product M4. |
| P1-4 | SDK-slice ownership is four-way inconsistent: handover `:98` puts `scripts/build_sdk_slice.py` in M1; design `:544` says it lands in M1; sandbox `:132` says `planned M2`; product `:208` puts "SDK 切片" in M3. The script is absent at HEAD. | A fresh agent cannot know whether to build the SDK slice in M1 (and gate it), M2 (sandbox), or M3 (product). If built early it has no consumer; if built late the M1 gate names a nonexistent script. | Pick one milestone in all four documents and add its case ID + command to that milestone's gate. Test: `grep -n "build_sdk_slice"` returns one milestone assignment; a doc test compares the four rows. |
| P1-5 | Fixture layout is still split for the CAPSULE vectors: design `:495-498` says the root is `tests/fixtures/protocols/<CF-id>/` with `capsules/`, `keys/`, etc.; sandbox `:523` puts `tests/fixtures/protocols/V1..V5` at the **top level**, while `:534-535` says every CF corpus lives under `<CF-id>/`. Handover `:98` says "加 CAPSULE §8 V1–V5" with no path. | The M1 gate requires V1–V5 but the two specs give two locations. A test written to `<CF-id>/capsules/` will not find top-level `protocols/V1..V5`, and vice versa; the "one layout" check from r5 is only partially satisfied. | Move V1–V5 under the owning CF dir (e.g. `CF-1/capsules/V1..V5`) or write an explicit named exception in both documents. Test: a fixture-manifest test asserts every path referenced by design §17 and spec §6.3 is under `tests/fixtures/protocols/` and outside it there are no `{capsules,keys,archives,environments,hosts}` dirs. |
| P1-6 | Sandbox §8 is stale against the frozen design: `docs/design/test-spec-sandbox.md:681` says "CF-1..CF-12 have names only … no fixture or pass condition"; `:685` says "No protocol fixtures"; `:687` says "design is 633 lines" (actual 641); `:695-696` says design §17 "does not define their fixtures or pass conditions". Design §17 now defines fixtures, exact error codes, and no-partial-tree invariants (`:493-498`). | A fresh agent reading §8 believes the fixture/pass-condition contract is unspecified and may re-plan it, contradicting the frozen design it is required to follow. This is the same stale narrative r5 flagged. | Rewrite §8.1/§8.2 against 2.4 and the 641-line design; a grep test rejects `names only`, `No protocol fixtures`, `being edited`, and `633 lines` in the spec. |
| P1-7 | The closure ledger is not per-ID and is stale: `AUDIT-CLOSURE:32` P0-06 lists CF-2/5/8/9/10/11/12/18/21/22 and **omits CF-19**; `:37` says "sibling resolver test red" singular; `:144` still lists "M1 gate CF-5/19" as a remaining P1 although handover `:98` now includes both; `:145` repeats "M1 gate not design gate" although the M1 gate is now the design subset. PLANNED rows still have no test IDs. | A fresh conversation cannot tell which r5 findings are actually closed, and the closure table actively misstates the current M1 gate. It may re-fix already-fixed items or accept the missing CF-19. | One row per r3/r4/r5 P0/P1 with `state`, `evidence` (commit + line), `owner`, `milestone/gate`, `test_id`; include CF-19 in P0-06; a ledger test fails on missing ID, duplicate ID, or stale "remaining" entry. |
| P1-8 | `docs/coverage/RELEASE-6.0.0-REPORT.md` still targets the void tag and the old handover: `:3` says "编写中"; `:7` cites `HANDOVER-2026-12-09.md`; `:57` lists "GitHub release v6.0.0 资产" and `:7-9` says `v6.0.0`; handover `:143` and D18 say `v6.0.0` is void/immovable and a new tag must be chosen. | A fresh agent looking for release evidence is pointed at the old plan and the void tag; following it can publish/move `v6.0.0` or treat the old E2E table as current. | Mark the report superseded or update it to `HANDOVER-2026-12-10.md` and the new tag; a link test fails on `2026-12-09` or `v6.0.0` as the release target in current reports. |
| P1-9 | Version consistency is still only the old five-source check: `scripts/check_version_consistency.py:54-61` checks `pyproject.toml`, `frontend/package.json`, desktop csproj, installer csproj, and an optional manifest. Handover `:98` requires protocol values, slot set, and N/N-1; design `:542-543` says an M1-added `tests/test_version_consistency.py` extends it. That test file is absent. | The M1 gate can be "green" by running the old script, which never reads the five protocol values, the slot set, or N/N-1. A stale protocol value or slot set ships. | Add `tests/test_version_consistency.py` with cases for the five protocol hashes/values, the slot set, and N/N-1; make both the script and the test part of the M1 gate; a negative test with one stale value must fail. |
| P1-10 | M3 has an unowned signing/notarization step: handover `:101` includes "signing/notarization" in the contents, but the M3 gate is only `CF-6/7/14/15/16/19 green` (`:101`). No command, script, or artifact is named. `scripts/sign_release.py` is absent and is not cited by any current plan document (grep 0 hits). | A fresh agent can complete every CF and still not know how to sign/notarize the installer payload, so M3 cannot produce a releasable artifact. | Name the signing script/command, inputs (key id, payload digest), and output evidence in the M3 gate, or declare it a manual owner step with a checklist item. Test: the M3 evidence directory contains a signature/notarization record whose subject digest matches the payload. |
| P1-11 | Key ceremony is partially specified but has no pre-code step or dependency: `HANDOVER:98` requires "signing-key ceremony (keyring/floor/rotation) documented and tested"; ASSET §2 (`ASSET-MANIFEST-v1.md:30-36`) documents keys.json/floor/rotation/revocation, and `SBX-029..031` plus the `keys/` fixture (`test-spec-sandbox.md:525`) test verification; but there is no keyring-load or offline-signing case, no ceremony ID, and `cryptography` is not in `pyproject.toml`/constraints (grep 0 hits). `HANDOVER:181` starts M1 without a key step. | The agent does not know whether to generate test keys, production keys, or only a runbook before writing the asset store. Without the dependency, the verifier cannot even import; the M1 gate cannot be run. | Add a numbered pre-code step (before `operon/assets/`) with: dependency addition, reuse of the `keys/` fixture, one keyring-load and one offline-signing case ID, and expected evidence. Test: clean install imports the verifier; the signing case fails before implementation. |
| P1-12 | M4 ordering is still one package: handover `:102` bundles "sandbox UI/API … capabilities/index.json + JSON schema + four adapters; parity test" with no ordering; design `:566-568` likewise. r5 P1-10 asked for M4a (registry + parity) before M4b (UI) or an explicit parity-before-UI assertion. | A fresh agent can build the UI before the registry/parity exists, then the M4 gate is unverifiable (the UI consumes a registry that was never parity-tested). This is exactly the r5 open item. | Split M4a/M4b in §4.1, or add an M4 exit assertion that `capabilities/index.json` schema + four adapters parity pass before any UI entry is enabled. Test: parity test runs and passes with the UI flag off; enabling the UI without parity fails. |

## 3. Milestone contract check

| Milestone | Goal | Spec anchors | Deliverable | Exit gate executable | Effort | Rollback |
|---|---|---|---|---|---|---|
| M0 freeze | implicit only (`HANDOVER:28,54,143`) | design `:526-529` (M1-0 hash gate) | sign-off + five frozen protocols (prose) | M1-0 hash gate only; no M0 row | none | none |
| M1 assets + lock | implicit ("assets and locks") | CAPSULE §8, CF rows, design `:533-544` | contents list at `:98` | **No**: lock test undefined, resolver test is M2.5 (P0-1) | 10–14 | none |
| M2 capsule | implicit | CAPSULE §5, design `:545-548` | contents list `:99` | Partial: CF-1/4/13 named, no fixture path/case ID; five archive tests real | 8–12 | none |
| M2.5 desktop/installer | implicit | design §3/§14, TC-DSK-072, F1/F2/F3/F5 | contents list `:100` | Mostly: TC-DSK-072 + resolver red, F-cases; no command for F2b | 10–14 | D16 backup/marker/retry/rollback |
| M3 slots/receipt | implicit | design `:561-565` (no section anchors in handover) | contents list `:101` | Partial: CF names only; signing/notarization has no gate (P1-10) | 10–14 | none |
| M4 local shell | implicit | design `:566-568` | contents list `:102` | Partial: CF-20/parity; **drops design F5 E2E**; no rollback | 12–16 | none |
| M5 remote | implicit | design `:569-570` | contents list `:103` | Partial: CF-3/17; **drops "all remaining CF"**; no rollback | 15–20 | none |

The table answers "can M1 be executed?": no, because of P0-1 and P0-2. M2–M5 cannot be executed on paper from this table because gates are CF-name-only and M3–M5 have no rollback/spec anchors; the design fills some gaps, but the handover is the entry document a fresh conversation is told to use.

## 4. Cited files and scripts

Checked with `git ls-files` / `test -f` at HEAD:

| Path | State | Notes |
|---|---|---|
| `installer/InstallFiles.cs` | present (14,598 bytes) | cited by desktop spec (`:115,117,131,158,161,194,204,244`), not by handover §7 (which names only `installer/`) |
| `scripts/check_protocol_status.py` | present | gate runs, but approval semantics are weak (P0-2) |
| `scripts/build_runtime.py` | present | — |
| `scripts/build_desktop.ps1` | present | — |
| `scripts/sign_release.py` | **absent** | not cited by any current plan document; M3 signing has no executable path (P1-10) |
| `scripts/verify_remote_release.py` | **absent** | honestly documented as nonexistent in `docs/design/test-spec-desktop.md:50-53`, which points to `verify_published_assets.py`/`release_gate.py`/`verify_release_agent.py`. This one is not a defect. |
| `scripts/build_sdk_slice.py` | **absent** | design says M1, sandbox says M2, product says M3 (P1-4) |
| `tests/test_version_consistency.py` | **absent** | design says M1-added; handover requires its coverage (P1-9) |
| `tests/fixtures/protocols/` | **absent** | expected before M1/M2 work; fixture ownership paths are the issue (P0-3/P1-5) |

`installer/InstallFiles.cs` is present, so the prior concern about that path is closed. `verify_remote_release.py` is also not a new finding: the desktop spec explicitly says it does not exist and names real substitutes. The unowned ones are `sign_release.py` and `build_sdk_slice.py`.

## 5. Fixture contract

- Design §17: root `tests/fixtures/protocols/<CF-id>/` with `capsules/`, `keys/`, `archives/`, `environments/`, `hosts/`; each CF fixture is authored by the first milestone whose exit gate names it; a CF without a fixture is `not_run`, never `pass` (`docs/design/sandbox-capsule.md:493-498`).
- Sandbox §6.3: same `<CF-id>/...` subdirectories for CF corpora (`docs/design/test-spec-sandbox.md:524-528`), and `:534-535` says every CF corpus lives under `<CF-id>/`. **Exception:** `:523` puts `tests/fixtures/protocols/V1..V5` at the top level. That is the residual split (P1-5).
- Every design §17 row names a milestone (M1/M2/M3/M4/M5); the CF→milestone mapping itself is consistent. The handover rows do not carry the path/case ID for M2–M5, and there is no `MANIFEST.json` mapping `{milestone, path, case_id}`. That is the remaining r5 P0-1 half (P0-3).
- `tests/fixtures/protocols/` is absent at HEAD, which is expected before M1; no fixture is claimed green. The risk is path ambiguity, not a false-green fixture.

## 6. D15/D16 and release-line consistency

- **D15 scope labels** are consistent: handover `:28,54,143`; design `:531,555-559`; product `:201,212-214`; closure `:39` all say `6.0.0 = M0+M1+M2+M2.5`, `6.0.1 = M3+M4`, `M5 = 6.1.0`. The **approval** is not: handover says unsigned (`:29-30`), the approval file says approved, and §4.2 says the record is committed (P0-2).
- **D16** is consistent: handover `:55` and `:100`; design `:551`; product `:207`; desktop `TC-DSK-072` (`docs/design/test-spec-desktop.md:222`). No finding.
- **F4/F6**: handover `:102`, design `:556-557`, desktop spec `:499-510`, product `:212-213` say 6.1.0 gates and red at 6.0.0. Product `:209` contradicts this by listing F4/F6 as M4/6.0.1 content (P1-3).
- **Release report** is the outlier: it still describes the old `v6.0.0` delivery against `HANDOVER-2026-12-09.md` (P1-8). D18 says the old tag is void and the owner must pick a new one; no new tag is recorded (`HANDOVER:143,180`).

## 7. Red-state discipline and gate honesty

- Archive tests: 5/5 fail because the current extractor accepts last-wins duplicates and materializes links; the tests assert rejection (`capsule_path_rejected`) and no partial tree. This is the intended red (D17), and no xfail hides it.
- Workspace resolver: 2/2 sibling cases fail at `operon/installation.py:318` with `ValueError: Installation workspace must be inside the installation root`; the outside-rejection case passes. This is the intended red for M2.5.
- The handover's description of this red set is wrong (P1-1), but the tests themselves are honest.
- `scripts/check_protocol_status.py` is honest about hashes and `--write` (it refuses drift and missing approval). It is **not** honest about approval identity/time/scope (P0-2). The gate prints `PASS … approved 2026-12-10 by owner` for a file whose `approved_by` is an unchecked string and whose `recorded_at` is in the future.
- No CF gate is green before its behavior exists: `tests/fixtures/protocols/` is absent, so CF cases are `not_run`, and `check_protocol_status` is only a freeze gate. The archive/resolver reds are real. The problem is the M1 gate's extra items: the lock test has no node at all, and the resolver item is an M2.5 red (P0-1).

## 8. Sequence risks before M1 code

What must be true before M1 code exists, and whether it is written:

1. **Protocol freeze (M1-0)**: written and runnable (`HANDOVER:121,181`; design `:526-529`). Gate PASSes, but the approval record is not a verifiable owner signature (P0-2).
2. **D15 scope decision**: written as a precondition (`HANDOVER:29-30,143,180`), but no owner record exists; §4.2 `:111` claims one by conflating the protocol approval. **Not satisfied** (P0-2).
3. **Corpus / red tests before implementation**: written at `HANDOVER:181` ("每个里程碑先补/改测试红例，再实现转绿"), and D17 archive tests are real. The M1 lock and resolver items have no case to author (P0-1); the key verification cases exist, but there is no keyring/signing case (P1-11). Partial.
4. **Key ceremony**: verification/rotation/revocation are covered by `SBX-029..031` and the `keys/` fixture, but there is no keyring-load or offline-signing case and no `cryptography` dependency; the item appears only in the M1 exit gate (`:98`), not in the pre-code steps. **Not written as a start condition** (P1-11).
5. **Release tag (D18)**: still owner-selected and unrecorded (`HANDOVER:143,180`). A fresh agent cannot run the final tag/asset gate; this is honestly written as owner-blocked, but it is not a decision.
6. **Toolchain**: `python` is missing; use `python3` (P1-2). `cryptography` is absent from dependencies, so even after M1 code the verifier will not import until the dependency is added (P1-11).

## 9. r5 P0/P1 status at HEAD

r5 audited `ae5bcf161`; this table re-checks every r5 ID against `1addbc5fc`.

| r5 ID | Status at HEAD | Evidence |
|---|---|---|
| P0-1 M2 gate weaker + no per-CF fixtures | **OPEN (partially fixed)** | M2 gate text now exactly `CF-1, CF-4 (local), CF-13` (`HANDOVER:99`), but M2–M5 rows still name CFs without fixture path/case ID, and M4/M5 still omit design `:568,:570` (P0-3/P1-3). |
| P0-2 fixture contract split | **OPEN (partially fixed)** | CF layout now matches design (`sandbox:524-528,534-535`); the top-level `protocols/V1..V5` row (`:523`) remains; design `:493` sentence is fixed (P1-5). |
| P1-1 M1-0 not in §10 flow | **PARTIAL** | `HANDOVER:181` now puts M1-0 before M1, but does not record the PASS hash as r5 required; and the D15 approval it assumes is absent (P0-2). |
| P1-2 closure not per-ID | **OPEN** | `AUDIT-CLOSURE:136-149` is still a summary table; `:144-145` stale (P1-7). |
| P1-3 D15/tag owner | **OPEN** | D15 unsigned; no tag recorded (`HANDOVER:29,143,180`); approval claim at `:111` (P0-2). |
| P1-4 sandbox §8.1 stale | **OPEN** | `test-spec-sandbox.md:681,687,695-696` (P1-6). |
| P1-5 slot packaging/uninstall | **PARTIAL** | `HANDOVER:101` now adds installer payload packaging + signing/notarization, but M3 gate is CF-only and `:191` still says slot uninstall must be fixed "M2.5 前" although slots are M3 (P1-10). |
| P1-6 version consistency | **OPEN** | `check_version_consistency.py:54-61`; no `tests/test_version_consistency.py` (P1-9). |
| P1-7 cryptography/key ceremony | **PARTIAL** | `keys/` fixture + `SBX-029..031` now cover rotation/revocation/floor, but `cryptography` remains absent and there is no keyring/signing ceremony test (P1-11). |
| P1-8 release workflow | **OPEN** | `.github/workflows/release-gate.yml:45-50` runs only `python scripts/release_gate.py`; no protocol/version checks (r5 P1-8, unchanged). |
| P1-9 desktop cites 12-09 | **OPEN** | `test-spec-desktop.md:23-24,165` still cite `HANDOVER-2026-12-09.md`. |
| P1-10 M4 ordering | **OPEN** | `HANDOVER:102` still bundles registry/parity/UI with no split or parity-before-UI assertion (P1-12). |
| P1-11 28–40 day schedule | **OPEN** | Handover `:98-100` still gives only per-milestone estimates; no dated critical path, audit reserve, or buffer. |
| P1-12 closure PLANNED test IDs | **OPEN** | `AUDIT-CLOSURE:32,36` still lack test IDs; P0-06 omits CF-19 (P1-7). |

No r5 P0 is fully fixed. r5 P1-1, P1-5 and P1-7 have genuine partial repairs; the other r5 P1s remain fully open. The remaining set is sufficient for REJECT even before the new P0-1/P0-2/P0-3.

## 10. Verdict

**REJECT.** The freeze gate runs and the archive/resolver red tests are honest, but the plan cannot be executed from the handover alone:

- M1's exit gate requires an undefined lock-generation test and an M2.5 resolver test, neither with a command (P0-1).
- M1's start condition is an owner decision that is missing from the tree, while the gate prints PASS from an unchecked, future-dated approval string (P0-2).
- The milestone table lacks the six-field contract, M0 has no row, and M2–M5 gates are CF-name-only with no fixture/case paths or rollback (P0-3).
- Twelve P1s remain, including false red-state counts, a missing `python`, cross-document gate reductions, a fixture-path exception, stale sandbox/closure/release documents, the unowned version/key/signing work, and the r5-open M4 ordering.

The smallest path to PASS is: (1) make M1's gate tests real and collectible or remove them; (2) record and enforce a real D15 owner decision with identity/time/ref/scope checks; (3) complete the six-field milestone table with per-CF paths/case IDs and rollback; then (4) close the twelve P1s. None of these requires code, but all three P0s require the owner or a spec edit before a fresh conversation can start.
