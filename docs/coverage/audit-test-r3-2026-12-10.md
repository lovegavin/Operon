# Independent test audit r3 — Operon 6.0.0

| Field | Value |
|---|---|
| Target | commit `6bf34dfd8`, repository `/home/gavin/Operon` (WSL Ubuntu-24.04) |
| Audit date | 2026-12-10 |
| Specifications | `docs/design/test-spec-desktop.md`, `docs/design/test-spec-sandbox.md`, `docs/design/sandbox-capsule.md`, `docs/design/protocols/*.md` |
| Evidence base | `docs/coverage/HANDOVER-2026-12-10.md`, `AUDIT-CLOSURE-2026-12-10.md`, `audit-test-2026-12-10.md` (r1), `audit-test-r2-2026-12-10.md` (r2), `audit-code-r2-2026-12-10.md` |
| Verdict | **FAIL** — no P0 remains; five P1 findings remain, four of them unplanned against a milestone and gate |

## 0. Basis, snapshot and method

- Audit target is `6bf34dfd8`, not the working tree. At audit time HEAD is `8ac4e0b10`
  with six modified coverage/design documents and untracked r3 reports. `git diff --stat
  6bf34dfd8 -- operon src installer tests` is empty, so code citations are valid for both
  snapshots; document line numbers are the target commit's. Some worktree documents already
  contain partial fixes (counts, D-1 -> M2.5, the §3.21.1 driver line, the capsule F4 gate);
  those were **not** counted as target-commit evidence.
- Read-only method: `git show`, `grep`, `sed`, `pytest`; no repository file was modified.
  The only file written by this audit is this report.
- Archive run (WSL Ubuntu-24.04, Python 3.12.3, from `/home/gavin/Operon`):

      $ python3 -m pytest tests/test_archive_extraction.py -q
      5 failed, 2 warnings

  The same file under Windows `python -m pytest` also reports `5 failed, 2 warnings`.
  `python3` on the Windows side is the Microsoft Store stub (exit 9009) — an environment
  quirk, not a test result.
- Counts were computed from the target commit, not copied: 107 desktop rows / 107 distinct
  IDs, 104 sandbox rows / 104 distinct IDs (see section 2). Protocol files live in
  `docs/design/protocols/`, not a top-level `protocols/` directory.

## 1. r1/r2 P0 verification

| P0 | Required state | Verified at `6bf34dfd8` |
|---|---|---|
| r1 P0-1 — F5 restore impossible | F5 blocked with **no** route; TC-DSK-082 `blocked` | **PASS.** `operon/control_api.py:265` GET libraries, `:271` POST install, `:282` DELETE `{name}`; no `POST /api/v1/libraries/restore`, so the documented step returns 405. `test-spec-desktop.md:231` says `blocked` until the route exists; `:501` repeats it. |
| r1 P0-2 — stock 5.12.67 destructive | TC-DSK-022/043 red today, success **after M2.5** | **PASS.** `test-spec-desktop.md:159` records "after M2.5: exit 0 ... old tree/stable intact; before M2.5 ... exact red evidence". `:194` records the 25-byte-registry failure ("returns 0 and leaves the tree broken") and expects `failed`/`blocked`. |
| r1 P0-3 — archive tests assert overwrite/symlink | five protocol-correct rejections, no xfail, 5 failed until M2 | **PASS.** `tests/test_archive_extraction.py:48-51` asserts `ContractError.code == 'capsule_path_rejected'`; tests at `:54,60,66,72,78`; no `xfail`/`skip`. Run above: 5 failed. Red for the right reason: `operon/environment_store/builders.py:105-106` and `:137-138` silently accept identical duplicates; `:114` and `:143` open duplicates `'wb'` (overwrite); `:165` materialises tar symlinks via `path.symlink_to(target)`; the ZIP symlink path raises `invalid_environment` at `:109`, not the protocol code. `docs/design/protocols/CAPSULE-MANIFEST-v1.md` §5 requires all five refusals. |
| r1 P0-4 — zero executed cases | acknowledged as specification-only | **PASS.** `test-spec-desktop.md:3` "no case has been executed"; `test-spec-sandbox.md:2` "draft specification, no case executed". |
| r2 P0-1 — archive tests inverted | rejection semantics | **PASS**, see r1 P0-3. |
| r2 P0-2 — wrong update route | `GET /api/v1/updates/check` | **PASS.** `test-spec-desktop.md:367` and `:382` use `/api/v1/updates/check`; the real route is `operon/control_api.py:1069`. The old `/api/v1/update/check` survives only inside the r2 audit's own quotations. |

The archive corpus is honest red: it is exactly the CAPSULE §5 rejection set, the tests are
not weakened by xfail, and the failures come from extractor semantics that M2 must change.
`AUDIT-CLOSURE:60` independently requires `pytest ... -q` to show 5 failed. No r1 or r2 P0
remains.

## 2. Case counts (counted, not copied)

| File | Rows | Distinct IDs | Expected | Result |
|---|---|---|---|---|
| `docs/design/test-spec-desktop.md` | 107 | 107 | 107 | match |
| `docs/design/test-spec-sandbox.md` | 104 | 104 | 104 | match |

Desktop arithmetic: 93 (`TC-DSK-001..093`) + 14 §3.21 rows = 107. Sandbox: 90 base + 11
owner matrix + 3 planned audit rows = 104, and `HANDOVER-2026-12-10.md:116-122` states
exactly 107/104.

The closure record is wrong: `AUDIT-CLOSURE-2026-12-10.md:18` says the handover "now states
desktop 108 rows, sandbox 101 rows", and `:64` repeats "101 rows". Neither number matches
the handover or the files. P2.

## 3. The five required areas

| Area | Present | Executable to green today | Finding |
|---|---|---|---|
| Proxy configuration | yes, TC-DSK-210..213 `:358-361` | **no** — `PUT /api/v1/settings/network` does not exist; no network/proxy module exists | P1-1 |
| Same-version 6.0.0 -> 6.0.0 via `GET /api/v1/updates/check` + apply/force | yes, TC-DSK-220..224 `:367-382` | **no** — no `force`; an equal version short-circuits to `up_to_date` | P1-2 |
| >=5 GiB link transfer | yes, SBX-091..094 `:349-352` | in principle (sparse fixture + platform API); no time/throughput/integrity bound in the acceptance text | P2-7 |
| Deploy from scratch | yes, SBX-100/101 `:353-354` | **no** — initialises via `/api/v1/assets/init`, which has no route | P2-6 |
| 20-remote / 11-local matrix | yes, SBX-110..114 `:355-359`, TC-DSK-143 `:292` | partially — SBX-110 creates 11 local + 20 remote, but the remote rows name no transport | P1-5 |

Route check: all three update rows use the real `GET /api/v1/updates/check`, and the old
`/update/check` appears in no specification row. But TC-220 step 2 ("force the same-version
update") cannot execute: `operon/updates.py:285` returns `up_to_date` when
`available_key <= installed_key`; `:320` refuses `prepare` unless the state is
`update_available`; `operon/control_api.py:1093-1124` accepts `installer`/`version`/
`close_jobs` but no `force`. TC-224 (L4 end-to-end) inherits the block. TC-220's
traceability, `src/web/update_api.py:63-86`, is the non-`/v1` web surface, which rejects
every `installer` field at `:78-82`; the `/v1` control surface does accept an absolute
installer outside the workspace root (`control_api.py:1098-1122`). TC-141 `:290` expects
the opposite ("must not accept an `installer` field"), so the two rows describe two
different APIs.

## 4. Cross-document consistency

### 4.1 M2.5 gate rows — PASS

- `test-spec-desktop.md:221` (TC-DSK-072): "pass once M2.5 lands: resolver reads the
  recorded sibling `workspace` ...; before M2.5 the resolver raises `ValueError("Installation
  workspace must be inside the installation root")`". Both states present.
- `:159` (TC-DSK-022): success after M2.5 plus explicit pre-M2.5 red evidence.
- `HANDOVER:96-102` agrees (M2.5 = workspace resolver + restore + stock upgrade; gate
  TC-072, F1/F2/F3/F5, F2b non-destructive).

### 4.2 F gate rows — PASS on the requirement, P2 on labelling

`test-spec-desktop.md:492` lists F1/F2/F3/F5 as 6.0.0 and F4/F6 as 6.0.1 gates that must be
recorded red, matching the required scope. The same page's scope note `:498-501` calls F4
"the desktop force-reinstall" for 6.0.0 while item 2 records F4 red — an internal F4-scope
ambiguity. `sandbox-capsule.md:545-547` repeats the M2.5 gate but labels F4 "remote
execution", while the F table defines F4 as `--force` reinstall (`:173`) and F6 as
disk-full/concurrent operd (`:175`). Label defect only; the required/red split is intact.

### 4.3 CF-1..22 map — 22 rows, CF-11 wrong

All 22 rows exist at `test-spec-sandbox.md:620-652`; every referenced ID exists, including
planned `SBX-120/121` (`:365-366`). CF-3 -> SBX-120 and CF-10 -> SBX-121 are correctly
"planned, not green"; CF-21/22 -> SBX-100/101 are correctly "planned (M1)". CF-11 `:636`
is wrong: it maps "link escape" to SBX-010 (Windows device names), SBX-013 (duplicate JSON
key) and SBX-064 (archive path escape) — none creates a `link` resource.
`sandbox-capsule.md:479` defines CF-11 as "`link` resource escaping its approved root
(M1)", and SBX-094 (`:352`) is the only host-link case. `AUDIT-CLOSURE:62` certifies the
wrong mapping as "FIXED". P1-3.

The §18 strict-build row is covered: SBX-122 `:367` runs
`scripts/check_version_consistency.py --strict`, and CF-18 is a different guard (manifest
replay), so there is no §18 gap. P1-3 is CF-11 only.

### 4.4 Status vocabulary — FAIL

`test-spec-desktop.md:3` and `HANDOVER:121` say `pass | fail | blocked | not_run`;
`test-spec-desktop.md:140` says `passed, failed, blocked, not-run`;
`test-spec-sandbox.md:562` says `passed, failed, blocked, skipped`, and `:613` treats
`skipped` as not green. TC-DSK-043 `:194` embeds "expected `failed`/blocked" in prose.
Three spellings of one enum, in documents that require a single machine-readable value.
P1-4. No row claims a status value today, so this is a grammar defect, not a false result.

### 4.5 Platform-only rule — PARTIAL

`test-spec-desktop.md:15` states "Testing rule: platform interfaces only" and
`HANDOVER:124-126` repeats it. The sandbox spec has no equivalent: `:116` allows a
`skipped` platform token and `:613` defines it, without the "never patch installed trees"
rule. P2-8.

### 4.6 Rows whose claimed evidence the repository cannot produce

| Row | Claimed evidence | Reality at `6bf34dfd8` | Marking |
|---|---|---|---|
| TC-DSK-210..213 `:358-361` | `PUT /api/v1/settings/network`; `operon/rpc/network.py:158-243` | neither the route nor `operon/rpc/` nor any network/proxy module exists | red only via the §3.21.1 header `:351`; traceability is a phantom and no milestone is attached -> P1-1 |
| TC-DSK-182 `:328` | README currently says 5.11.2 at `:10,84,153` | `README.md:10` and `:84` say 6.0.0; only `:153` says the source tree declares 5.11.2 | P2-3 |
| TC-DSK-143 `:292` | 20 remote environments + 11 local classes | steps connect/register and `ensure` one remote host; no step creates or enumerates 31 environments | P2-5 |
| SBX-100 `:353` | init via `/api/v1/assets/init` | no `/api/v1/assets*` route; the only asset routes are `src/web/api.py:410-426` `/api/assets*` | red, but the endpoint must be marked planned with M1 -> P2-6 |
| SBX-113/114 `:358-359` | remote capsule run / remote holder | no transport, route or CLI named; no remote-capsule implementation exists | red, unplanned -> P1-5 |
| TC-DSK-145/146/225 `:380-383` | remote interpreter/resource/payload | prose only, no method/path; §5.3 item 3 allows "passed or recorded unreachable with raw SSH" | red, but `blocked`/M5 not attached -> P1-5 |

No row claims `pass`, so nothing is falsely green. The defect is phantom APIs cited as
traceability and rows that are red without a milestone+gate annotation.

## 5. Findings

### P0 — none

r1 P0-1..P0-4 and r2 P0-1..P0-2 are closed, planned with a gate, or honestly red.

### P1 — must be fixed or planned with milestone + gate before PASS

1. **R3-P1-1 Proxy capability is a phantom.** `test-spec-desktop.md:358-361` drives
   `PUT /api/v1/settings/network` and cites `operon/rpc/network.py:158-243`; neither
   exists and `operon/` contains no network/proxy/rpc module. The rows are red only by the
   blanket §3.21.1 sentence `:351`; no per-row milestone or gate is attached, which is what
   r2 P1-1 required. Fix: implement the settings/proxy surface (M4) and gate TC-210..213 +
   the TC-220 proxy path green on E-WIN11, or rewrite the rows against the real proxy
   mechanism (environment/`HTTPS_PROXY`) with an exact method and path.
2. **R3-P1-2 Same-version `force` is unimplemented.** TC-DSK-220 `:367` step 2 and
   TC-DSK-224 `:382` cannot pass: `operon/updates.py:285` returns `up_to_date` on an equal
   version, `:320` refuses `prepare`, and `operon/control_api.py:1093-1124` has no `force`.
   The cited `src/web/update_api.py:63-86` is a different surface that rejects `installer`
   (`:78-82`), and TC-141 `:290` claims `/v1` rejects it while `control_api.py:1098-1122`
   accepts absolute paths. Fix: add an explicit force path (or mark TC-220/224 `blocked`),
   cite the real surface, and align TC-141 with the code.
3. **R3-P1-3 CF-11 is mis-mapped and certified as fixed.** `test-spec-sandbox.md:636`
   maps a `link`-resource escape to three unrelated cases, while
   `sandbox-capsule.md:479` defines it as a host link escaping its root (M1);
   `AUDIT-CLOSURE:62` records the wrong mapping as FIXED. Fix: map CF-11 to SBX-094 or add
   a link-escape case with method/path and remap the row.
4. **R3-P1-4 Three status vocabularies.** `pass` vs `passed`; `not_run` vs `not-run` vs
   `skipped` (`test-spec-desktop.md:3`, `:140`; `test-spec-sandbox.md:562`, `:613`). The
   specs' own §7 requires one enum and the gate reads `case.json`. Fix: one four-value enum,
   platform token defined as `blocked` or `not_run`, used in TC-022/043 too.
5. **R3-P1-5 Remote cases remain prose.** TC-DSK-145/146/225 (`:380-383`) and SBX-113/114
   (`:358-359`) name a remote host and an outcome but no transport, route or CLI; no
   milestone is attached per row. r2 P1-1 asked for exact method/path. Fix: add the exact
   endpoint/CLI, or mark `blocked` under the M5 gate; §5.3 already allows recording remote
   unreachability, but the row must then say `blocked`, not an expected green.

### P2 — documentation and evidence hygiene

1. `sandbox-capsule.md:623-625` (D17) still says the archive tests "assert the opposite" and
   prescribes "red until M2" with stale line references (`:38-45,:58-75`); the tests are now
   the five rejections above. `HANDOVER:129` still calls it "M2 xfails", contradicting the
   no-xfail red discipline. Update both.
2. `AUDIT-CLOSURE:18` and `:64` state 108/101 rows; the files have 107/104 and
   `HANDOVER:116-122` already says so. Correct the closure record.
3. TC-DSK-182 `:328` claims the README currently pins 5.11.2 at `:10,84,153`; `:10` and
   `:84` say 6.0.0. Keep only `:153`.
4. The sandbox table writes 90 rows without a leading `|` (first at `SBX-020`, `:204`) and
   the 14 §3.21 rows with one. GFM renders both, but a `^\|` count yields 14 — a plausible
   source of the 101 figure. Normalise the table.
5. `test-spec-sandbox.md:8` says the design input was "read at 308 lines" but the file is
   629 lines. Update or drop the marker.
6. SBX-100 `:353` initialises through `/api/v1/assets/init`, which does not exist; the only
   asset routes are `/api/assets*` (`src/web/api.py:410-426`). Mark it planned with M1 or
   correct the endpoint.
7. SBX-091..094 `:349-352` assert a >=5 GiB link but set no time/throughput/integrity bound
   beyond "link resolves"; add a measured bound.
8. The sandbox spec omits the desktop's "platform interfaces only" rule
   (`test-spec-desktop.md:15`); `:116`/`:613` allow `skipped` without it.

### P3 — cosmetic

1. SBX-095..099 are unused between SBX-094 and SBX-100.
2. TC-DSK-043 `:194` embeds a status word in expected-outcome prose; move it to a field
   once the enum is fixed.
3. `test-spec-desktop.md:351` names `scripts/drive_desktop_case.py`,
   `scripts/remote_e2e.py`, `scripts/desktop_matrix.ps1` (planned new) and
   `scripts/verify_published_assets.py`; only the last two exist. Fine while §3.21 is red,
   but the missing drivers must be marked planned.

## 6. Verdict

**FAIL.** No P0 remains: the archive corpus is protocol-correct and red by design (5 failed,
no xfail), F5 and the stock 5.12.67 upgrade are correctly blocked for M2.5, the update route
is the real one, counts match the files, and zero executed cases are acknowledged. But five
P1s remain; P1-1, P1-2, P1-3 and P1-5 are neither fixed nor planned with a milestone and a
gate, which is the stated PASS condition. Clearing R3-P1-1..5 (or attaching each to M4/M5
with an explicit gate) plus the P2s would make r4 a PASS candidate.

## 7. Reproduction commands

    git show 6bf34dfd8:tests/test_archive_extraction.py | cat -n
    python3 -m pytest tests/test_archive_extraction.py -q            # 5 failed
    git show 6bf34dfd8:docs/design/test-spec-desktop.md \
      | grep -E '^\| TC-DSK-[0-9]{3} ' | wc -l                      # 107
    git show 6bf34dfd8:docs/design/test-spec-sandbox.md \
      | grep -E '^\| SBX-[0-9]{3} ' | wc -l                          # 14; plus 90 pipe-less rows
    git show 6bf34dfd8:operon/control_api.py | sed -n '265,300p;1060,1130p'
    git show 6bf34dfd8:operon/updates.py | sed -n '280,325p;450,465p'

*This report is the only file written by the auditor. No product, test, fixture, registry,
pool, capsule, receipt or resource file was modified.*
