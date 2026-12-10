# Test-specification audit — round 8 (2026-12-10)

**Target commit:** `fe33914b2` "Close r7 audit findings: one F table, topology rules, T118/E2E
cases, audited baseline", branch `release/candidate`, parent `e227660b8`.
**Auditor:** audit-test-r8 (test-specification lane), read-only. **Date:** 2026-12-10.
**Verdict: REJECT** — 0 open P0, 5 open P1, 7 P2. The two remaining release-blocking classes are
unsatisfiable expected results (undefined protocol error codes) and unverifiable T118 assertions;
the F4/F6 redefinition that was P0 in r7 is fixed.

**Scope and disclosure (read before trusting line numbers).** All judgements are of tracked files at
`git show fe33914b2:<path>`. The worktree is at `b46012301` ("Add M1 asset store and M2 capsule
builder with protocol fixtures", parent `fe33914b2`), so `operon/assets/`, `tests/test_assets_*.py`
and `tests/fixtures/protocols/` are untracked *relative to the audited commit* but are committed at
`b46012301`; they are used below only for the M1-gate question, never as evidence about
`fe33914b2`. The prior report `docs/coverage/audit-test-r7-2026-12-10.md` is **not in the audited
commit** (`git show fe33914b2:docs/coverage/audit-test-r7-2026-12-10.md` fails); it is read from
disk and was written against `e227660b8`.

## 1. Result against the audit questions

| # | Check | Result |
|---|---|---|
| a | Every case has a concrete platform command/API call, observable status, satisfiable expected result | **PARTIAL/FAIL** — TC-DSK-195..199 added but 195's asserted values are unsourced and 196..199 name no call; SBX-120/121/124 assert codes that no frozen protocol defines (P1-2, P1-5) |
| b | F4/F6 semantics consistent everywhere | **PASS** for F4/F6; F1/F3 still relabelled (P1-1) |
| c | T118 / TC-DSK-195 and TC-DSK-196..199 exist with reproducible assertions | **PARTIAL** — all five cases exist (`test-spec-desktop.md:401-405`); TC-195's numbers do not trace to the cited source and contradict the correctness matrix |
| d | One status vocabulary; `skipped` is not a case status | **PASS** for the enum (`:1-3`, `:140`, sandbox `:572`); the run-record schema and `manual` remain divergent (P1-4) |
| e | CF-1..22 map to real cases with correct names and fixture paths | **PARTIAL** — 22/22 rows map to existing cases and `tests/fixtures/protocols/CF-*` exists at `b46012301`, but CF-3/CF-10/CF-22 point at cases with undefined codes (P1-2) |
| f | Counts: desktop 114, sandbox 90 base + 17 matrix; no stale 107/104 | **PASS** — unique rows 114 and 107; no stale 104 |
| g | Red cases explicit and consistent | **PASS** — TC-DSK-072 (`:222`), archive-extraction red set, `tests/test_stable_roots.py` red, all stated as expected red |
| h | No case writes installed state outside the fault-injection carve-out | **PASS** — mutating cases are L4 and H09 §6.3 rule 3 explicitly *requires* the three fault injections; no L1–L3 case edits installed state |

## 2. P1 — open (release-blocking)

### P1-1 F1 and F3 are still relabelled, and the closure ledger claims the item FIXED

`docs/design/test-spec-desktop.md:163-176` defines F1 = installer killed mid-install, F3 = profile
rename/rebuild (F4 = remote 6.1.0, F6 = disk-full/concurrent `operd` are now correct everywhere).
But at the audited commit:

- `docs/design/sandbox-capsule.md:571-572` — "F1 resource/dependency install, F2 upgrade and
  rollback, **F3 operator install**, F5 restore";
- `docs/coverage/PRODUCT-TECH-REPORT-2026-12-10.md:207` — "F3 operator 安装";
- `docs/coverage/AUDIT-CLOSURE-2026-12-10.md:38` — P0-12 marked **FIXED** with the authoritative
  table, while two of the four documents still disagree.

This is the surviving half of r7 P0-1 (F4/F6 half is genuinely fixed: `test-spec-desktop.md:173,176,
511,518-520`, `sandbox-capsule.md:572,646-647`, PTR `:207`).

**Acceptance test.** `git grep -n "F1\|F3"` in the four files yields one meaning each (F1 installer
interrupt, F3 profile rebuild); no file calls F3 "operator install"; the closure row cites the
document that was actually changed.

### P1-2 SBX-120/121/124 assert error codes that no frozen protocol defines

- `docs/design/test-spec-sandbox.md:373` — SBX-120 expects `capsule_rejected`;
- `:374` — SBX-121 expects `asset_rejected`;
- `:366` — SBX-124 expects `network_install_forbidden`.

`grep -n` over `docs/design/protocols/*.md` and `sandbox-capsule.md` returns **zero** occurrences of
any of the three. CF-3 ("token replay", matrix row `:641`), CF-10 ("revoked artifact", `:648`) and
CF-22 ("uv ...", `:660`) therefore map to cases whose expected result is not defined by the
contract they cite (CAPSULE 7 / ASSET 4 / design §10). A conforming implementation cannot produce
these strings, so the cases can never be green as written — the same class of defect as r7 P1-6, now
inside the CF matrix.

**Acceptance test.** Each of the three cases names a code defined in the cited protocol section
(e.g. the ASSET §6 vocabulary actually enumerates `manifest_key_unknown`, `manifest_signature_invalid`,
`asset_link_escape`, `asset_untrusted_content`, `asset_inode_limit`, ...), or the row is explicitly
`planned` with an owner and the CF row says so. `git grep` for each asserted code must hit the
protocol, not only the test spec.

### P1-3 The audit-snapshot record now disagrees across three documents, and the design digest in HANDOVER is stale

- `docs/design/test-spec-desktop.md:5` — "Baseline under specification: `release/candidate` at
  `629cc29d9d7c6410987d0b6513d71175f726d083`" (`629cc29d9` = "Clarify workspace and sandbox
  boundaries", an ancestor of the audited commit);
- `docs/coverage/HANDOVER-2026-12-10.md:9` — "Audited baseline: `e227660b8`" (9 hex);
- `docs/coverage/PRODUCT-TECH-REPORT-2026-12-10.md:4` — "审计基线 commit `e227660b8`（完整 40 位 sha
  记录在 HANDOVER §0）", but §0 contains no 40-hex commit at all (`grep -E '[0-9a-f]{40}'` is empty).

r7 P1-1's acceptance was one 40-hex literal shared by handover and the product report; none of the
three now names `fe33914b2`, and the product report's pointer still resolves to nothing.

The same section is also stale on the frozen design digest: `HANDOVER-2026-12-10.md:12` says "sha256
`1cb851c644e0…`", but this commit edited `docs/design/sandbox-capsule.md` and recorded
`2df293a798f5ad651a6751564e787a253dd7f5e376e0ea1034b71decb6f03900` in both
`protocols/freeze.json:7` and `protocols/APPROVAL-2.4.json:8` (`sha256sum` of the committed file
equals that value). The M0 gate text (`sandbox-capsule.md` §19) says the audit "checks the digests
table", so a stale table entry is a freeze-record defect, not cosmetics.

**Acceptance test.** HANDOVER §0 carries `audit snapshot: <40-hex>`; the desktop baseline line and
the product-report snapshot cite the same literal; the design sha in HANDOVER equals
`freeze.json` and `sha256sum` of the committed design; `git grep -n "<40-hex>"` hits at least the
handover.

### P1-4 The case-record schema is still divergent, and `manual` is used as a recorded state

- `docs/design/test-spec-desktop.md:103-104` — `{id, started_at, host, commit, result, exit_code,
  artifacts[]}`, no `status`, no `command`, no `expected`, no `assertions`;
- `docs/design/test-spec-sandbox.md:563-572` — `{case, commit, os, layer, status, expected, command,
  artifacts, assertions}`;
- `docs/design/test-spec-desktop.md:573` records the F4 desktop half as "`manual`".

The enum itself is fixed (`:1-3` and `:140` = `passed | failed | blocked | not_run`; sandbox `:572`
same; `skipped` appears only in prose forbidding it). But the desktop record still cannot carry the
rerunnable command or the assertion text that sandbox requires, so the 114- and 107-case suites
still cannot be merged into one release report — r7 P1-3 partially closed.

**Acceptance test.** One `case.json` schema quoted identically in both specs (same keys, one enum);
`git grep -n '"result"\|manual'` in the two specs returns nothing.

### P1-5 T118 cases exist but TC-DSK-195's assertions are not reproducible and contradict the repo's own correctness matrix

`docs/design/test-spec-desktop.md:401` (TC-DSK-195) asserts: `interface_bsa [58,2]` / 2175.2 Å²;
CDR 5/17/24; graft 220→233 aa; humanization identity 0.8; redesign 1 sequence — traced to
"H§7.2 (T118 six-operator replay)". But `docs/coverage/HANDOVER-2026-12-09.md:187` (the cited
source) records only the six operator names and `bsa_ra` shape `[58,2]`; and
`docs/coverage/correctness_matrix.md:92` records `antibody_cdr_graft` and `antibody_cdr_redesign`
as **input_limited** ("无合法 donor/acceptor", "无 PDB/权重") and `vhh_humanization_score` identity
as **0.83333**, not 0.8. `grep -rn "2175.2\|220→233\|233 aa"` hits only TC-DSK-195 — no baseline
artifact or prior report contains these numbers. As written the case cannot be replayed to a known
result; it would fail against the repo's own T118 evidence.

TC-DSK-196..199 (`:402-405`) do exist (closing the "no case" half of r7 P1-5/P1-6) but are not yet
executable: 196/197/198 say "submit ... through the platform API" with no method/path, 196's
expected result is conditional ("local shows `blocked` only if remote unreachable"), and 198's
"results match the expected fixture" does not name the fixture. 199 (`pip check` in the slot) is the
only one with a concrete command.

**Acceptance test.** Each asserted value in TC-195 cites a committed artifact (path + sha256) or is
re-derived in the case text; graft/redesign expectations match `correctness_matrix.md:92`
(input_limited) or the matrix is corrected with evidence. 196..199 name method + path + expected
status (`completed`/`blocked` + raw text), as TC-210 does.

## 3. P2 — open

1. **D-1 contradicts itself.** `test-spec-desktop.md:29` "owner decided 2026-12-10", `:583` "D-1
   workspace location | owner decision pending". (r7 P2-1, unfixed.)
2. **Handover §5 labels are wrong.** `HANDOVER-2026-12-10.md:135` says desktop "§3.22 工作区迁移";
   §3.22 is same-version update (`:368-377`), workspace migration is §3.23 (`:395`). `:136` groups
   SBX-120..122 as "3 工作区" although 120 = token replay, 121 = revoked key, 122 = version
   consistency; only SBX-123..125 are workspace-group (and the arithmetic 90+11+2+1+3 is right).
3. **CF-11 row incomplete.** `test-spec-sandbox.md:649` lists SBX-010/013/064/125; SBX-094
   (host-path link) appears only in prose at `:662`. Coverage holds via SBX-125 but traceability is
   still noisy (r7 P2-3).
4. **Same-version force has no owner decision.** `:366` records `up_to_date` and no `force`
   parameter; TC-220..223 (`:372-375`) stay `blocked`; no decision record cited (r7 P2-4).
5. **Remote rows are still prose.** TC-145/146/225 (`:387-390`) give no method/path/status, against
   H09 `:172` (r7 P2-5).
6. **§18 strict-build has no runtime case.** The rule lives at `sandbox-capsule.md:528` (§18:
   reject unless `require_exact_build` is off), but no desktop or sandbox case asserts a
   strict-build reject; SBX-122 checks repo version consistency only (r7 P2-6).
7. **`manual` is not in the status enum** (`:573`) — see P1-4; kept separate because the §7 gap
   table uses it as an evidence class, not a case status.

No P0 found: the F4/F6 misidentification (r7 P0-1) is fixed in all four documents, and the 6.0.0
gate now reads F1–F3/F5 green, F4/F6 recorded red, stock 5.12.67 = REL-F2b/M2.5 (`:511,518-520`).

## 4. Re-check of audit-test-r7 open items

r7 targeted `e227660b8`; this table is against `fe33914b2`.

| r7 item | State at this commit | Evidence |
|---|---|---|
| P0-1 F4/F6 redefined; F6 = stock 5.12.67 | **PARTIAL → P1-1** | F4/F6 fixed (`desktop:173,176,511,518-520`; `capsule:572,646-647`); F1/F3 still "resource install"/"operator install" (`capsule:571`, `PTR:207`); ledger still says FIXED (`closure:38`) |
| P1-1 audited commit unrecorded; 40-hex pointer dangles | **OPEN → P1-3** | `HANDOVER:9` only 9-hex `e227660b8`; `PTR:4` still promises 40-hex in §0; `desktop:5` now names `629cc29d…`; none names `fe33914b2` |
| P1-2 claims four audit classes r1–r6, test stops at r5 | **CLOSED** | `HANDOVER:120` now "doc/plan/code r1–r6 与 test r1–r5（r7 复审同一基线）" |
| P1-3 status vocabulary + run-record schema divergent | **PARTIAL → P1-4** | enum fixed at `desktop:1-3,140` and `sandbox:572`; desktop record still `result`-shaped (`:103-104`), `manual` at `:573` |
| P1-4 CF fixture tree absent from commit | **CLOSED (by design)** | `capsule:504-510` states the fixture tree is an M1 deliverable and lands with the M1 implementation commit; committed at `b46012301`; absence at `fe33914b2` is now explicit, not silent. New content gap is §5 below |
| P1-5 T118 six-operator replay has no case | **PARTIAL → P1-5** | TC-DSK-195 added (`:401`); assertions unsourced and contradicted by `correctness_matrix.md:92` |
| P1-6 four §7 E2E clauses no executable case | **PARTIAL → P1-5** | 196..199 added (`:402-405`); no method/path; 196 conditional expected; 198 fixture unnamed; 199 concrete |
| P2-1 D-1 self-contradiction | **OPEN** | `desktop:29` vs `:583` |
| P2-2 proxy has no milestone gate | **OPEN** | TC-210 says "`network.proxy` 尚未注册，M4 实现" (`:361`); the M4 row (`HANDOVER:110`) lists sandbox UI/API, capabilities and parity only — no proxy deliverable or gate |
| P2-3 CF-11 row omits SBX-094 | **OPEN** | `sandbox:649` vs prose `:662` |
| P2-4 same-version force blocked, no decision | **OPEN** | `desktop:366`, `:372-375` |
| P2-5 remote rows prose | **OPEN** | `desktop:387-390` |
| P2-6 §18 strict-build runtime case | **OPEN** | `sandbox-capsule.md:528`; SBX-122 version consistency only |

## 5. M1 gate: are the fixture tests sufficient? (not a finding against this commit)

At `fe33914b2` the fixture tree is absent by design, so M1 gate rows are correctly `not_run`. At the
disclosed HEAD (`b46012301`, outside this audit's target) the tree exists but is **not sufficient for
the M1 gate**:

- `tests/fixtures/protocols/CF-{2,5,8,9,10,11,12,18,19,21,22}/` contain only `fixture.json`; CAPSULE
  §17 requires `capsules/`, `keys/`, `archives/`, `environments/`, `hosts/` payloads. The tests
  generate Ed25519 keys at runtime and call `operon.assets.*` functions directly, so the "fixture"
  is a metadata stub, not the attack vector CF-2/CF-8/CF-11/CF-19 describe.
- Expected-code mismatches: CF-18 says `asset_schema_invalid` (not in ASSET §6; SBX-013 expects
  `manifest_duplicate_key` for the duplicate-key scenario); CF-5 says `asset_quota_exceeded` for an
  injected `OSError(ENOSPC)`, while CAPSULE §17's own example is `os:ENOSPC` and SBX-085 assigns
  quota to CF-5 as a separate axis; CF-22 says `asset_uv_forbidden`, while the tracked spec
  (SBX-124) says `network_install_forbidden` and neither code exists in a protocol.
- CF-1/CF-3 are correctly not M1 (CF-1 M2, CF-3 M5), so their absence from the M1 set is right.

Minimum for M1: commit payload fixtures under the required subdirectories, align every
`expected_error` with a protocol code (or `os:<errno>`), and assert no-partial-tree for each CF.
Until then the M1 gate should stay `not_run`, which the spec already allows.

## 6. Counts and red evidence verified

- Desktop: 114 unique `TC-DSK-*` rows; inventory rows 010..199 with the §3.21 proxy/update block and
  §3.22/§3.23 additions; no stale 107/104 claim in the specs.
- Sandbox: 107 unique case rows = 90 base IDs (SBX-001..090) + 11 matrix (§3.21) + 2 security
  (SBX-123/124) + 1 link (SBX-125) + 3 version/security (SBX-120..122); §3.22 table has 17 rows and
  §7.6 covers all 22 CFs.
- Red-by-design: TC-DSK-072 (`:222`) states the pre-M2.5 `ValueError`; `tests/test_archive_extraction.py`
  five rejections; `tests/test_stable_roots.py:83` sibling rejection; `HANDOVER:137` calls these
  evidence, not exemptions.

## 7. Commands run (read-only)

```
git -C /home/gavin/Operon show --stat fe33914b2
git cat-file -t 629cc29d9d7c6410987d0b6513d71175f726d083
sha256sum /tmp/r8/docs/design/sandbox-capsule.md
grep -n "capsule_rejected\|asset_rejected\|network_install_forbidden" docs/design/protocols/*.md
grep -rn "2175\.2\|220→233" docs/coverage docs/design
git ls-tree -r --name-only HEAD tests/fixtures/protocols
python/test read of tests/test_assets_cf.py (untracked; HEAD-only context)
```

No repository file other than this report was written; nothing was committed.
