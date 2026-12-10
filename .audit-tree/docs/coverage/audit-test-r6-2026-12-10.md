# Test-specification audit r6 — desktop and sandbox specs

- Date: 2026-12-10
- Auditor: independent test-specification auditor (agent `audit-test-r6`)
- Target commit: `1addbc5fc69de401be649ea1f0d8c2104d007a6d`
- Files audited: `docs/design/test-spec-desktop.md` (575 lines), `docs/design/test-spec-sandbox.md` (715 lines), against frozen `docs/design/sandbox-capsule.md` (641 lines), the five protocols, and the code at the target commit.
- Verdict: **REJECT**. One P0 and fifteen open P1 findings. The specs are not executable or honest enough to gate 6.0.0/6.0.1.

This audit did not modify code, tests, protocols or design documents. It wrote only this report.

## 0. Method and commit discipline

All line references are to the target commit, obtained with `git show 1addbc5fc:<path> | nl -ba`; the working tree was not trusted because it advanced to `e227660b8` (M1 asset work) during the audit. The only working-tree reads used for confirmation were the two unchanged test files (`git diff --stat 1addbc5fc -- tests/` was empty). Counts and field checks were made with `grep`/`ops_grep` over the target blobs and are reproducible with the commands quoted below.

The specifications use two table conventions. Desktop tables are GFM tables. Sandbox base tables are plain `ID | …` rows without a leading pipe, as §0.2 `:45-47` permits; appendix rows use leading pipes. Counts below count case IDs, not Markdown rows.

## 1. Check 1 — required fields, row counts, per-section totals

### 1.1 Fields present per case

| Required field | Desktop | Sandbox | Evidence |
|---|---|---|---|
| ID | yes, 107/107 | yes, 107/107 | `grep -oE 'TC-DSK-[0-9]{3}' | sort -u | wc -l`; same for `SBX-` |
| Behavior | implicit in “expected result”, no separate field | same | 9-column header, `test-spec-desktop.md:145`, `test-spec-sandbox.md:45-47` |
| Citation (design/protocol §) | traceability column, partly stale | traceability column | e.g. `desktop:361` cites nonexistent “§2.4” |
| Preconditions | yes | yes | header |
| Exact platform call (HTTP method+path or MCP tool) | **not per case** | **not per case** | see 1.3 |
| Steps | yes, numbered | yes, unnumbered | header |
| Expected | yes | yes | header |
| Assertions | implicit, no column | implicit, no column | header |
| Oracle | **absent** | **absent** | no oracle/independent-oracle column anywhere |
| Status | **absent as a column** | **absent as a row field** | `desktop:3`, `desktop:140`, `sandbox:571-572` |

The desktop header is
`| ID | capability | layer | preconditions | steps | expected result | evidence to capture | traceability | automation target |`
(`test-spec-desktop.md:145`). The sandbox header is the same nine fields (`test-spec-sandbox.md:45-47`). Neither has `status`, `assertion`, `oracle`, or `call`.

Status is therefore not reportable per case. Three incompatible schemas are defined:

- `desktop:3`: `pass | fail | blocked | not_run`
- `desktop:140`: `pass | failed | blocked | not_run`
- `sandbox:571-572`: `passed | failed | blocked | skipped`
- `desktop:103-104` and `:520`: `case.json` carries `result`, not `status`; the artifact schema carries `status`.

`grep -nE '^\| TC-DSK-[0-9]{3} \|.*\| (pass|failed|blocked|not_run) \|' docs/design/test-spec-desktop.md` returns zero. A row cannot be marked red or green; §5.3 and §7.1 rely on a status that the tables cannot carry. This is P1-1.

### 1.2 Per-section totals

Desktop: 107 rows / 107 unique IDs.

| Section | Rows | Section | Rows |
|---|---:|---|---:|
| 3.1 fresh install | 5 | 3.13 C-DSK-13 diagnostics | 4 |
| 3.2 upgrade in place | 5 | 3.14 platform `/api/v1` | 5 |
| 3.3 failure containment F1–F6 | 7 | 3.15 MCP | 4 |
| 3.4 repair/force | 4 | 3.16 CLI | 4 |
| 3.5 uninstall | 5 | 3.17 canvas/plan | 4 |
| 3.6 locator/receipt | 4 | 3.18 build identity | 3 |
| 3.7 layout | 5 | 3.19 release artifacts | 5 |
| 3.8 base library | 5 | 3.20 profile/ports | 3 |
| 3.9 library upgrade | 5 | 3.21.1 proxy | 4 |
| 3.10 environments | 6 | 3.21.2 same-version | 4 |
| 3.11 resources | 5 | 3.21.3 audit closure | 6 |
| 3.12 canvas | 5 | **Total** | **107** |

Sandbox: 107 rows / 107 unique IDs.

| Block | Rows | Block | Rows |
|---|---:|---|---:|
| C-SBX-01 capsule | 3 | C-SBX-13 cancel | 4 |
| C-SBX-02 identity | 3 | C-SBX-14 accept token | 4 |
| C-SBX-03 path matrix | 6 | C-SBX-15 transfer | 5 |
| C-SBX-04 manifest | 3 | C-SBX-16 extraction | 5 |
| C-SBX-05 inputs | 4 | C-SBX-17 return | 3 |
| C-SBX-06 slicing | 3 | C-SBX-18 assets | 2 |
| C-SBX-07 slot SDK | 3 | C-SBX-19 version matrix | 5 |
| C-SBX-08 environment lock | 3 | C-SBX-20 uninstall/GC | 3 |
| C-SBX-09 signed assets | 5 | C-SBX-21 parity | 3 |
| C-SBX-10 step bridge | 6 | C-SBX-22 quota/disk | 3 |
| C-SBX-11 receipt | 5 | C-SBX-23 crash/torn tail | 3 |
| C-SBX-12 resume | 6 | C-SBX-24..28 appendix | 14 |
| | | §3.22 closure rows | 3 |
| **Base C-SBX-01..23** | **90** | **Total** | **107** |

### 1.3 Exact-platform-call gap

Counted by rows containing an HTTP method+path (`GET|POST|PUT|DELETE /api…`) or an MCP tool name:

- Desktop: 21/107 rows name an HTTP route; 0/107 name an MCP tool; 86/107 name neither. The other rows use installer CLI, PowerShell, `pytest`, filesystem edits, or plain English.
- Sandbox: 1/107 rows names an HTTP route (`SBX-100`, `/api/v1/assets/init`); 0/107 name an MCP tool. The rest name Python functions/modules (`builders.extract_locked`, `python -m operon.env_worker`) or an opaque “platform API”.

That is not the “HTTP method+path or MCP tool name” required by this audit, and it conflicts with `desktop:15` (“platform interfaces only”). It is P1-1; examples: `desktop:147` (`Operon_Setup-6.0.0.exe --quiet`), `desktop:220` (`walk the tree`), `sandbox:168` (`build capsule`), `sandbox:237` (`python -m operon.env_worker`).

## 2. Check 2 — frozen-protocol honesty

Commands used over both specs and the protocols:

```
grep -nEi 'last[- ]archive|later wins|needs_host_paths|clamp|4\.\.64|4-64|50%' docs/design/test-spec-*.md
grep -nEi 'materiali[sz]|symlink|link mode' docs/design/test-spec-*.md
grep -n 'capsule_rejected\|network_install_forbidden\|manifest_tampered\|asset_rejected' docs/design/test-spec-sandbox.md
git grep -n 'settings/network\|assets/init' 1addbc5fc -- operon src tests
```

Results:

- **Last-archive-wins:** no case asserts it. All archive cases require rejection: `SBX-007..012`, `SBX-064..067`; `tests/test_archive_extraction.py:48-51` asserts rejection. The only last-wins statement is prose (`sandbox:683`, `design:635-637`) and is false about the tests; see P1-11.
- **Link materialisation:** no violation. `SBX-017` (`sandbox:200`) resolves a symlink during input migration, which design §8 `:245-248` requires; `SBX-092` (`:355`) uses the ASSET §3 link mode. These are not archive-link materialisation.
- **50% threshold:** zero occurrences.
- **`needs_host_paths`:** zero occurrences.
- **Clamp 4..64 MiB:** zero occurrences; design §13 `:370-377` specifies 64 MiB and 2..8 segments, and no case asserts 4..64.
- **Write guard hiding partial trees:** no case asserts a hidden partial tree. `SBX-066`/`SBX-068` require no partial tree to survive, which is the opposite and is correct.
- **Remote answer tokens that do not exist:** four cases use undefined codes: `SBX-120` `capsule_rejected` (`:373`), `SBX-123` `manifest_tampered` (`:365`), `SBX-124` `network_install_forbidden` (`:366`), `SBX-121` `asset_rejected` (`:374`). The protocols define `accept_token_invalid` (used by `SBX-055/056`), `manifest_signature_invalid`, `asset_link_escape`; none of the four strings exists in `docs/protocols/` or code. See P1-8.

## 3. Check 3 — red cases at this commit and milestone mapping

- D17 archive tests: five are red at this commit, and the sandbox spec says so at `sandbox:526` (“5 red at 1addbc5fc”). `pytest` confirms all five (`test_an_identical_zip_member_cannot_repeat`, `test_a_conflicting_zip_member_cannot_overwrite`, `test_a_repeated_tar_member_is_rejected`, `test_a_zip_symlink_is_not_materialized`, `test_a_tar_link_is_not_materialized`). Mapping to M2 is stated.
- Workspace sibling: `TC-DSK-072` (`desktop:222`) explicitly says “pass once M2.5 lands … before M2.5 the resolver raises `ValueError`”; `pytest` confirms two failures at `operon/installation.py:318`. Mapping is stated.
- However, “explicitly red at this commit” is not a per-row property: there is no status column (P1-1), and only these two groups carry an explicit red→milestone note. `TC-032` (`desktop:182`) still has no rerun step, so r5 P1-8 remains open (P1-10).
- The PR gate includes a red test file: `desktop:466` runs `tests/test_stable_roots.py` in the blocking tier; that file has 2 failures at this commit. A blocking tier cannot be green (P1-10).

## 4. Check 4 — platform-only rule

The normative rule is `desktop:15`: “Cases create, run and read state through the desktop platform API/MCP; hand-editing production state is a fault-injection only.” There is no §2.4/§2.5 in either spec; the proxy cases' citation “按 §2.4 记 planned” (`desktop:361`) is dangling.

Fault-injection is carved out by §4.3 (`desktop:420-433`) and listed in its matrix (`:425-431`). Three cases mutate installed state outside that matrix:

- `TC-DSK-041` (`:193`): step 1 “delete `current`”.
- `TC-DSK-042` (`:194`): step 1 “delete the launcher exe”.
- `TC-DSK-063` (`:214`): step 1 “craft divergent records” in APP_ROOT.

None is in `:425-431`, and none is an L4 case with the snapshot/restore required at `:433`. This is P1-2. `TC-043` and `TC-202` are in the matrix but are L2/L3 respectively, not L4, so even the carve-out does not match its own snapshot rule (P2).

Evidence reads are file-based (install tree, receipts, logs, `versions/`, `find`). Most are documented artifacts, not private in-memory state; I did not count them as a separate violation. The mutations above are the concrete breach.

## 5. Check 5 — CF coverage, gates, SBX references

- CF-1..CF-22 all have at least one row in the sandbox guard table (`sandbox:637-660`). All three-digit SBX IDs referenced in prose (059, 063, 100, 101, 123-125, 037-039) exist; there are 107 unique IDs and no dangling reference.
- The CF table is not honest in three places:
  - CF-11 (`:649`) maps `SBX-010` (reserved names), `SBX-013` (duplicate JSON key), `SBX-064` (traversal) and `SBX-125` (link escape). Only `SBX-125` is a link escape; the other three are path/manifest cases. P1-5.
  - CF-19 (`:657`) maps only `SBX-037..039` (step/environment write protection). Design §19 `:541` requires the asset half at M1; no asset-half case exists. P1-6.
  - CF-21/CF-22 narrative (`:633-635`) says `SBX-123` is a hosts file and `SBX-124` is `.pth`/`sitecustomize`; the rows (`:365-366`) are manifest tamper and uv/network. The narrative contradicts the rows (P2).
- §6.4 (`:545-551`) claims to be “derived from design 19 and does not change any milestone gate”, but M1 lists only C-SBX-08/09/22 (SBX-026..033, 085..087). Design M1 (`design:541-542`) also requires CF-10 (SBX-121, C-SBX-19), CF-11 (SBX-125, C-SBX-24), CF-21 (SBX-123, C-SBX-28) and CF-22 (SBX-124, C-SBX-28). C-SBX-24..28 are absent from every §6.4 row, and C-SBX-19 is placed in M5 (`:551`) even though `check_version_consistency.py` is an M1 gate. M1 cannot pass under this mapping. P1-7.
- M2 (CF-1, CF-4 local, CF-13) and M3 (CF-6,7,14,15,16,19 step) are consistent with their capability ranges. M1 is the mismatch.

## 6. Check 6 — exact test and protocol state at the target

Command, run against the target tree (test files unchanged from `1addbc5fc`):

```
$ python3 -m pytest tests/test_archive_extraction.py tests/test_stable_roots.py -q
FFFFF....FF...                                                           [100%]
FAILED tests/test_archive_extraction.py::test_an_identical_zip_member_cannot_repeat
FAILED tests/test_archive_extraction.py::test_a_conflicting_zip_member_cannot_overwrite
FAILED tests/test_archive_extraction.py::test_a_repeated_tar_member_is_rejected
FAILED tests/test_archive_extraction.py::test_a_zip_symlink_is_not_materialized
FAILED tests/test_archive_extraction.py::test_a_tar_link_is_not_materialized
FAILED tests/test_stable_roots.py::test_workspace_defaults_to_the_sibling_of_the_app_root
FAILED tests/test_stable_roots.py::test_sibling_workspace_resolves
7 failed, 7 passed, 2 warnings in 0.44s
exit 1
```

The five archive failures are `assert_rejected` failures (`DID NOT RAISE ContractError`, or `AssertionError: invalid_environment`); the two stable-root failures end in

```
ValueError: Installation workspace must be inside the installation root; rerun Operon Setup.
```

at `operon/installation.py:318`.

Protocol status:

```
$ python3 scripts/check_protocol_status.py
ok design f073c31c4eb8
ok CAPSULE-MANIFEST-v1.md 831aecf99e56
ok RECEIPT-STATE-v1.md 3759ad5244e9
ok SLOT-ABI-v1.md 06007d45c0a4
ok REMOTE-CAPSULE-v1.md 95803df0b189
ok ASSET-MANIFEST-v1.md d2d913b65565
PASS protocol status 2.4 (approved 2026-12-10 by owner)
exit 0
```

The current checkout later moved to `e227660b8` and now prints `ok design 1cb851c644e0` / `ok REMOTE-CAPSULE 2350512c035b`; that is not the target commit and is not the basis of this report.

## 7. Findings

### P0

**P0-1 — F6 has two incompatible definitions, so the F4/F6 gate is not evaluable.**
- `desktop:173`: F4 = “远端执行端到端（6.1.0 门）”.
- `desktop:176`: F6 = “磁盘满/并发 operd”.
- `desktop:506-507`: “F4 is remote execution and F6 is the stock-5.12.67 upgrade path; both are 6.1.0 gates”.
- `desktop:184-185`: `TC-034`/`TC-035` trace to **F6** for disk-full and concurrent-operd.
- `design:555-557`: F4 remote, F6 `stock 5.12.67`; `design:629-631` repeats F4/F6 6.1.0.

The same ID names both disk-full/concurrency and the stock upgrade. A reader can neither select the F6 evidence nor decide whether `TC-034/035` are 6.0.0 or 6.1.0 work. This survives from r5's P0.
- Proof: `grep -n 'F6' docs/design/test-spec-desktop.md` returns `:176` and `:506`; `grep -n 'F6' docs/design/sandbox-capsule.md` returns `:556`; `grep -n 'F6' docs/design/test-spec-desktop.md` shows `:184-185` traceability.
- Acceptance test: one normative F6 definition; `TC-034/035` retagged to that definition (or new IDs for the other behavior); a test asserts that every `F6` traceability cell resolves to the same row in `design §19` and that `TC-034/035` are green only in the matching milestone.

### P1

**P1-1 — No per-case status, assertion, oracle, behavior field, or exact call; three status vocabularies.**
- `desktop:145`, `sandbox:45-47` (9 columns); `desktop:3`, `desktop:140`, `sandbox:571-572` (three enums); `desktop:103-104`, `:520` (`result` vs `status`).
- 22/214 rows name an HTTP route; 0 name an MCP tool; 192 name neither.
- Proof: `grep -nE '^\| TC-DSK-.*\| (pass|failed|blocked|not_run) \|' docs/design/test-spec-desktop.md` → 0; `grep -cE 'GET|POST|PUT|DELETE /api'` → 21 desktop / 1 sandbox.
- Acceptance test: the tables gain `behavior`, `assertion`, `oracle`, `status`, and `call` columns (or a per-case JSON sidecar), with one enum; CI fails a row missing any field or carrying a status inconsistent with the evidence record.

**P1-2 — Platform-only rule violated by three mutating cases.**
- `desktop:193` (`TC-041` delete `current`), `:194` (`TC-042` delete launcher), `:214` (`TC-063` craft divergent records). The fault matrix `:425-431` does not list them; `:433` requires L4 snapshot/restore for fault injection.
- Proof: `grep -n 'TC-04[123]\|TC-063' docs/design/test-spec-desktop.md`; check the §4.3 matrix rows.
- Acceptance test: each case either moves under §4.3 at L4 with snapshot evidence, or is rewritten to use the platform repair/restore API; a test asserts every mutating step appears in the fault matrix.

**P1-3 — C-DSK-21/22 are not capabilities; the route and sections they cite do not exist; the blocked notes are swapped.**
- §2 inventory `:113-134` ends at C-DSK-20; `:355-375` adds C-DSK-21/22.
- `TC-210..213` use `PUT /api/v1/settings/network` (`:361`); no such route exists (`git grep -n 'settings/network' 1addbc5fc -- operon src tests` → empty). `:377` admits it is not a route.
- `:361` cites “§2.4”; neither spec has §2.4/§2.5. It also cites “design §16 settings capability”; design §16 is “Capability parity” (`design:430`).
- `:366` is the same-version blocked note under the proxy heading; `:377` is the proxy note under the same-version heading.
- Acceptance test: register C-DSK-21/22 in §2 with a real route, or mark them explicitly blocked with an existing section; unswap the notes; a link check resolves every cited §.

**P1-4 — Same-version update cases require a `force` the platform deliberately lacks, and TC-141 contradicts the API.**
- `desktop:370-375` (`TC-220..223`) require “force the same-version update”.
- `desktop:366` says `operon/updates.py:285` returns `up_to_date`, `:320` refuses `prepare`, and `operon/control_api.py:1093-1124` has no `force`; `TC-DSK-220` cannot be executed through the platform.
- `desktop:291` (`TC-141`) requires apply “must not accept an `installer` field”; `operon/control_api.py:1094-1122` accepts it.
- Proof: read the two code spans; `grep -n 'force\|installer' operon/control_api.py` at `1094-1122`.
- Acceptance test: either implement `force` and the installer-field contract, or rewrite the cases to the current `up_to_date` behavior; a test asserts the route rejects/accepts exactly the documented fields.

**P1-5 — CF-11 maps four unrelated cases; only one is a link escape.**
- `sandbox:649`: `SBX-010` reserved names, `SBX-013` duplicate JSON key, `SBX-064` traversal, `SBX-125` link escape. CF-11 is “link escape” (`design §17`).
- Proof: read the four rows `:185`, `:192`, `:291`, `:367`.
- Acceptance test: CF-11 row lists only cases whose expected error is `asset_link_escape` or whose trigger is a symlink/junction escape; a script cross-checks CF name against trigger/error.

**P1-6 — CF-19's asset half has no case, though M1 gates it.**
- `sandbox:657` lists `SBX-037..039` only (step writes/environment pollution). `design:541` gates M1 on “CF-19 (asset half)”.
- No case covers asset-store read-only/pollution at M1; `SBX-028` covers environment prefix, not the asset store.
- Acceptance test: add an M1 asset-store CF-19 case (write denial + inventory digest + no pollution) and include it in the CF-19 row.

**P1-7 — §6.4 M1 does not contain the cases its CF subset requires; C-SBX-24..28 are unmapped.**
- `sandbox:547` M1 = C-SBX-08/09/22 (SBX-026..033, 085..087).
- `design:541-542` M1 requires CF-10 (SBX-121, C-SBX-19), CF-11 (SBX-125, C-SBX-24), CF-21 (SBX-123, C-SBX-28), CF-22 (SBX-124, C-SBX-28).
- `sandbox:549-551` puts C-SBX-19 in M5 and never lists C-SBX-24..28.
- Proof: `grep -n 'C-SBX-2[4-8]\|C-SBX-19' docs/design/test-spec-sandbox.md`.
- Acceptance test: §6.4 M1 lists C-SBX-19/24/28 (or the design M1 gate removes the corresponding CFs); a matrix test asserts set equality between `design §19` and §6.4 per milestone.

**P1-8 — Four cases assert error tokens the protocols do not define.**
- `SBX-120` `capsule_rejected` (`:373`); `SBX-123` `manifest_tampered` (`:365`); `SBX-124` `network_install_forbidden` (`:366`); `SBX-121` `asset_rejected` (`:374`).
- Protocols define `accept_token_invalid` (`SBX-055/056`), `manifest_signature_invalid`, `asset_link_escape`; `git grep` finds none of the four in `docs/protocols/` or `operon/`.
- Acceptance test: each expected error is a code present in the protocol text; a script extracts backticked `*_*` tokens from cases and checks them against the protocol code lists.

**P1-9 — SBX-059's 300 ms boundary is wrong.**
- `sandbox:282` case 4: “1 GiB at 100 Mbps 300 ms … cases 2 to 4 use one stream”.
- `design:371`: single-stream only when `RTT > 300 ms`; at exactly 300 ms the formula yields `segments=8` for 1 GiB (64 MiB threshold, 2..8 clamp). At 100 Mbps the rate is 12.5 MB/s, above the 4 MiB/s single-stream rule.
- Acceptance test: change the case to 301 ms (or 350 ms) and assert 8 segments there; add a boundary pair 300/301 ms asserting 8/1.

**P1-10 — Red/blocking state is not consistently recorded; r5's P1-8 is still open.**
- `desktop:466` includes `tests/test_stable_roots.py` in the blocking PR tier; it has 2 failures (check 6).
- `desktop:182` `TC-032` has no rerun step (r5 P1-8).
- `desktop:232` `TC-082` is explicitly blocked; `desktop:222` `TC-072` is explicitly red until M2.5; most other red cases carry no status.
- Acceptance test: per-row status plus a red→milestone map; the PR tier lists only green tests, or the red test is quarantined; `TC-032` adds “rerun after restoring the source” and asserts success.

**P1-11 — The specs misdescribe the archive tests; the tests are red rejections, not green last-wins.**
- `sandbox:683`: “Extraction test expects overwrite … accepts a duplicate entry and expects the later one to win”.
- `design:635-637` D17 says the same.
- `tests/test_archive_extraction.py:48-51` defines `assert_rejected` expecting `capsule_path_rejected`; `:54-81` are the five red tests. `:38-46` are the `write_zip_symlink`/helpers, not an overwrite expectation.
- Proof: `sed -n '38,81p' tests/test_archive_extraction.py`; `pytest` output in check 6.
- Acceptance test: the prose states “five rejection tests are red because extraction does not yet reject”; a doc test greps that sentence and the test names.

**P1-12 — D15 is still unsigned, and the approval record post-dates the commit.**
- `design:629` “D15 … needs the owner's signature”; `docs/coverage/HANDOVER-2026-12-10.md:29` “D15 still needs an owner signature”.
- `docs/design/protocols/APPROVAL-2.4.json` has `approved_by: "owner"`, no signature field, and `recorded_at: 2026-12-10T05:14:00+08:00`, later than the 04:35 commit and the 04:37 audit sample.
- `python3 scripts/check_protocol_status.py` passes, so the gate does not detect the unsigned/future record.
- Acceptance test: a signed approval with a verifiable owner signature and `recorded_at <= commit time`; the status script fails when the signature is absent or the timestamp is in the future.

**P1-13 — The strict-build contract has no executable case, and SBX-122's command is invalid.**
- `design:514`: strict deployment rejects a differing app build “unless `require_exact_build` is off”.
- No case mentions `require_exact_build`. `SBX-122` (`sandbox:375`) runs `python scripts/check_version_consistency.py --strict`; the script only accepts `--root`/`--manifest` (`scripts/check_version_consistency.py:48-49`), so the command exits 2 (observed).
- Acceptance test: a case sets `require_exact_build` on/off and asserts accept/reject; `SBX-122` uses a real flag or `--manifest` and asserts exit 0/1, not 2.

**P1-14 — F4 remote has no executable M5 case.**
- `design:570` puts F4 in M5; `desktop:387-390` has only `TC-145` (interpreter), `TC-146` (resource), `TC-225` (upgrade), all L3 and none exercising “run to completion and return the capsule” end to end.
- The M5 gate `design:570` (“F4”) has no row traceable to it; `TC-224` is a same-version update, not F4.
- Acceptance test: one M5 E2E case builds, uploads, runs remotely, returns, verifies the returned capsule and records `blocked` only on unreachable-host evidence.

**P1-15 — D-1 is both decided and pending.**
- `desktop:29-33`: “D-1 workspace location (owner decided 2026-12-10) … sibling”.
- `desktop:571`: “D-1 workspace location | owner decision pending”.
- Acceptance test: delete the pending row or mark it decided with a link to `:29`; a doc check asserts no token has both states.

### P2

- `sandbox:358` `SBX-100` uses `/api/v1/assets/init`, which is not a route at this commit; `:360` `SBX-110` and `:358` use layer `L3`, which is not in §0.2's layer set (`:40-43`). Acceptance: name the real init path, use `system`/`integration`.
- `sandbox:633-635` CF-21/22 narrative swaps the `SBX-123`/`SBX-124` triggers. Acceptance: narrative matches `:365-366`.
- `sandbox:641,648` mark CF-3/CF-10 “planned, not green” while the same table calls every other case “mapped”; CF-3 is an M5 gate (`design:570`) and CF-10 an M1 gate (`:541`). Acceptance: state the milestone, not “planned”.
- `sandbox:286` `SBX-063` says an 8 GiB capsule “may use a single-stream PUT” with no rate; the formula only single-streams if rate <4 MiB/s or RTT >300 ms. Acceptance: state the rate/RTT or delete the clause.
- `sandbox:431` (`TC-202`, L3 renamed profile) is in the L4 failure matrix; `:433` says every L4 case restores a snapshot. Acceptance: make `TC-202` L4 or remove it from the L4 matrix.

## 8. Prior-round closure

| Prior finding | r5/r4 status | At `1addbc5fc` | Evidence |
|---|---|---|---|
| F4/F6 dual definition (r5 P0) | open | **open** | P0-1 |
| Proxy phantom route/capability (r4/r5 P1) | open | **open** | P1-3 |
| Same-version `force` (r4/r5 P1) | open | **open** | P1-4 |
| TC-141 installer field (r5 P1) | open | **open** | P1-4 |
| CF-11 mapping (r4/r5 P1) | open | **open** | P1-5 |
| Status vocabulary (r4/r5 P1) | open | **open** | P1-1 |
| Remote F4 prose only (r4/r5 P1) | open | **open** | P1-14 |
| Strict-build case (r4/r5 P1) | open | **open** | P1-13 |
| TC-032 rerun (r5 P1) | open | **open** | P1-10 |
| D15 unsigned (r5 P1) | open | **open** | P1-12 |
| r4 row cleanup | claimed | only TC-210 duplicate cell removed | `git diff 044d4372c..1addbc5fc -- docs/design/test-spec-desktop.md` |

`docs/coverage/AUDIT-CLOSURE-2026-12-10.md` claims F4/F6, platform-only, CF-11 and strict-build fixed (`:38`, `:53-54`, `:62-63`). None is true at this commit.

## 9. Acceptance criteria for PASS

A future revision passes only when:

1. Every case row (both specs) has ID, behavior, citation, preconditions, exact platform call, steps, expected, assertions, oracle and status; row counts and per-section totals are unchanged or explicitly re-baselined.
2. F6 has one definition and every F6 traceability cell resolves to it; F4/F6 milestone rows agree with `design §19`.
3. All mutating cases are inside the §4.3 fault matrix at L4 with snapshot evidence, or use a real platform route.
4. C-DSK-21/22 and their route are either real or removed; every cited § resolves; blocked notes are under the right heading.
5. Same-version `force` and the installer-field contract are implemented, or the cases assert the implemented `up_to_date`/rejection behavior.
6. CF-11/CF-19/CF-21/CF-22 rows list only matching cases; M1/M2/M3/M5 subsets equal `design §19`; C-SBX-24..28 are assigned.
7. Every asserted error code exists in a protocol; SBX-059 uses a boundary that matches `design:371`; SBX-122's command exists.
8. Red cases carry a status and a red→milestone mapping; no red test is in a blocking tier; the archive prose matches the five red rejection tests.
9. D15 is signed with a timestamp not later than the commit, and the status script enforces it.
10. `pytest` is green for the tests claimed green; the two known red groups (archive extraction, workspace sibling) remain explicitly red until M2/M2.5.

Until then: **REJECT**.
