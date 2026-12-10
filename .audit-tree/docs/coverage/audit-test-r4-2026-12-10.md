# Test/Evidence Audit R4 — Operon 6.0.0

- **Audit target:** `044d4372c` (HEAD, clean working tree except untracked audit reports).
- **Previous audit:** `docs/coverage/audit-test-r3-2026-12-10.md`, verdict FAIL, no P0, five P1. That file is untracked and targets `6bf34dfd8`, so its line references are historical; every finding below was re-checked against the current tree.
- **Scope:** test specifications, declared gates, red-case semantics, CF traceability, case-result evidence grammar. Code was read only to confirm that cited seams exist and behave as the cases assume.
- **Method:** `pytest tests/test_archive_extraction.py -q`; `pytest tests/test_stable_roots.py -q`; route/source greps; line-by-line re-read of `test-spec-desktop.md`, `test-spec-sandbox.md`, `sandbox-capsule.md` §17/§18, and `HANDOVER-2026-12-10.md` §4.1/§5.
- **Files written:** this report only. No source, test, or spec change; no commit.

## 1. Verdict

**REJECT.**

There is **no open P0**: the archive suite is correctly red until M2, F5 is correctly `blocked` with a milestone and gate, and stock 5.12.67/F2b are recorded red with exit gates. Eight P1s remain, however, and three of them make owner-required cases unexecutable or semantically wrong. Under the stated rule — PASS only if no P0 and every P1 is fixed or ledgered with milestone + gate — this tree cannot pass.

## 2. Round-3 P1 ledger

| r3 P1 | State at `044d4372c` | Evidence | Gate? | R4 |
|---|---|---|---|---|
| No proxy implementation; cases phantom | **Open** | `test-spec-desktop.md:360-363`; no `operon/rpc/network.py`; no `PUT /api/v1/settings/network`. The row now says `network.proxy` is unregistered and "M4 起；按 §2.4 记 planned", but the case is not marked blocked and no per-row gate exists. | M4 named only | P1-1 |
| Same-version `force` unimplemented; no blocked marker | **Open** | `test-spec-desktop.md:369`, `:384`; `operon/updates.py:285` returns `up_to_date` on equal version; `:320` refuses `prepare` unless `update_available`; `operon/control_api.py:1093-1124` accepts no `force`. | None | P1-2 |
| CF-11 mis-mapped | **Open** | `test-spec-sandbox.md:638` maps link escape to SBX-010/013/064; CF-11 is host `link` escape (`sandbox-capsule.md:479`); the only host-link case is SBX-094 (`test-spec-sandbox.md:352`). | Design §17 M1 | P1-4 |
| Three status vocabularies | **Open** | `test-spec-desktop.md:3` (`pass/fail/blocked/not_run`), `:140` (`passed/failed/blocked/not-run`), `test-spec-sandbox.md:564` (`passed/failed/blocked/skipped`). | — | P1-5 |
| Remote installer/update cases are prose | **Open** | TC-DSK-145/146/225 at `test-spec-desktop.md:382-385`; SBX-113/114 at `test-spec-sandbox.md:358-359`; no route, CLI, or transport is named, and no row is `blocked`. | M5 implied only | P1-6 |

r3's evidence-only note that `TC-DSK-141` requires `apply` to reject an `installer` field while `operon/control_api.py:1098-1122` accepts an absolute installer remains a live contradiction (P1-3).

## 3. P0/P1/P2 at HEAD

### P0 — none

- **Archive:** five tests now assert the protocol outcome (`ContractError`, `capsule_path_rejected`); they fail only because `operon/sandbox/archive.py:48-51` raises `path_escape` instead. Current suite is **5 failed**, which is the intended pre-M2 state, not a green suite.
- **F5:** `TC-DSK-082` is `blocked` at `test-spec-desktop.md:231`; no route exists (`POST /api/v1/libraries/restore` 405) and the spec says it stays blocked until M2.5 (`:504`). Correct.
- **Stock 5.12.67 / F2b:** `TC-DSK-022` (`:159`) and `TC-DSK-043` (`:194`) are explicitly red, with exit evidence and M2.5 ownership. No false green.

### P1 — must be fixed or formally ledgered with milestone + gate

**P1-1 Proxy remains a phantom case.**
`docs/design/test-spec-desktop.md:360-363` (TC-DSK-210..213) calls `PUT/GET /api/v1/settings/network`, but there is no `operon/rpc/network.py` and no such route; the only "proxy" in the tree is an unrelated operator adapter. Traceability now says "M4 起" but the row is still an ordinary case, not `blocked`, and §5.3 has no proxy gate. Terminal downloads therefore still have no tested configuration path.
*Fix:* implement the M4 settings route/`network.py` and make TC-DSK-210..213 green, **or** mark all four `blocked` with "M4 + release gate" and add the gate to §5.3.

**P1-2 Same-version GitHub upgrade is not executable.**
`docs/design/test-spec-desktop.md:369` (TC-DSK-220) says "force the same-version update" and `:384` (TC-DSK-224) repeats it end-to-end. `operon/updates.py:285` returns `up_to_date` when versions are equal; `:320` then raises because state is not `update_available`; `operon/control_api.py:1093-1124` has no `force` body field. The only `--force` in the tree is an installer argument (`installer/Program.cs:260`), not the update service. The exact requirement "install 6.0.0, configure proxy, upgrade 6.0.0 to 6.0.0 from GitHub" cannot pass.
*Fix:* add explicit `force` to `/api/v1/updates/apply` (or document a reviewed alternative) and prove TC-220/224, or mark both `blocked` at the owning milestone with a gate.

**P1-3 Update-apply contract contradicts TC-DSK-141.**
`docs/design/test-spec-desktop.md:290` expects `POST /api/v1/updates/apply` to reject any `installer` field. `operon/control_api.py:1098-1122` deliberately accepts an absolute installer outside the workspace. Two acceptance tests therefore describe opposite APIs.
*Fix:* state the one intended contract, align TC-DSK-141/TC-DSK-220, and add the negative case for the chosen rule.

**P1-4 CF-11 (link escape) is still mapped to the wrong cases.**
`docs/design/test-spec-sandbox.md:638` maps CF-11 to SBX-010, SBX-013, SBX-064. Those are Windows reserved names (`:180`), duplicate-key JSON (`:187`), and archive path escape (`:286`); none tests a `link` resource escaping its approved root. The design CF-11 is exactly that link escape (`sandbox-capsule.md:479`), and SBX-094 (`test-spec-sandbox.md:352`) is the real case. A reader of §7.6 would certify the guard without running the right test.
*Fix:* map CF-11 to SBX-094 (and any M1 link case), and mark CF-11 `planned` until that case is green.

**P1-5 Case-result grammar is still split, and `case.json` has two schemas.**
`docs/design/test-spec-desktop.md:3` says `pass|fail|blocked|not_run`; `:140` says `passed|failed|blocked|not-run`; `test-spec-sandbox.md:564` adds `skipped`. Worse, `test-spec-desktop.md:103-104` defines `case.json` as `{id, started_at, host, commit, result, exit_code, artifacts[]}`, while `:515` defines `{id, layer, status, started/finished, exit codes}`. A run report cannot be validated mechanically against either. The case tables also have no `command` or `assertions` column; "steps" are prose, so "every case has command/status/expected/assertions" is not true at the file level.
*Fix:* one enum (`pass|fail|blocked|not_run`), one `case.json` schema including `status`, `command`, `expected`, `assertions`, and update both specs and HANDOVER §5.

**P1-6 Remote update/install cases are prose, not executable tests.**
`docs/design/test-spec-desktop.md:382-385` (TC-DSK-145/146/225) and `test-spec-sandbox.md:358-359` (SBX-113/114) say "prepare remotely", "download remotely", "run a two-step capsule remotely" without an endpoint, CLI, or transport header. Unlike local cases, they cannot be driven from the platform API; SBX-114's remote run is the only end-to-end remote-execution case and has no method. This is the same prose-drift r3 flagged, plus SBX-113/114.
*Fix:* name the exact `/api/v1/remotes/...` route and request/response fields for each, or mark each `blocked` with "M5 + gate".

**P1-7 Design §18 "app build differs" row has no case; SBX-122 is not it.**
`sandbox-capsule.md:507` requires strict deployment to reject when app build differs but the three majors are equal, unless `require_exact_build` is off. SBX-074..078 (`test-spec-sandbox.md:305-312`) cover version/major/slot/schema rows, not build. SBX-122 (`:369`) runs `scripts/check_version_consistency.py --strict` on the repo — a source-metadata check, not the runtime compatibility gate. r3's claim that SBX-122 closes this row is incorrect.
*Fix:* add a compatibility case (e.g. SBX-125) that varies `build` with equal majors, with `require_exact_build` on/off, and add its fixture row.

**P1-8 F4/F6 gate label is contradictory and F6 is misidentified.**
`test-spec-desktop.md:494` says F4/F6 are 6.0.1 gates; `:501-502` says they are 6.1.0 gates and calls F6 "the stock-5.12.67 upgrade path". F6 is disk-full/concurrent `operd` (`:175`, `:183-184`); stock 5.12.67 is F2b. `HANDOVER-2026-12-10.md:55` says 6.0.1, while `:102` and `sandbox-capsule.md:549` say 6.1.0. The red split is intact, but the release gate is not uniquely defined.
*Fix:* one milestone for F4/F6, restore F6's definition, and reference the same line from desktop, capsule, and HANDOVER.

### P2 — non-blocking but should be corrected

- **P2-1 Stale sandbox count.** `HANDOVER-2026-12-10.md:127` says 104 IDs (90 + 11 + 3); the file is 704 lines with **106 unique IDs** (owner matrix 16 rows: SBX-091..094, 100, 101, 110..114, 120..124). It omits SBX-123/124.
- **P2-2 Stable-root red claim is wrong.** `HANDOVER-2026-12-10.md:128` says "外部路径未被拒" is red; `tests/test_stable_roots.py:111` passes. The two red tests are the default-sibling expectation (`:83`) and the sibling resolver (`:95`) — 2 failed, 6 passed, 1 skipped.
- **P2-3 r3 report is untracked and targets an older commit.** `docs/coverage/audit-test-r3-2026-12-10.md` targets `6bf34dfd8`, not HEAD `044d4372c`; it is not part of the commit under audit. Commit it or cite it only as historical evidence.
- **P2-4 ID gaps are undocumented.** Owner-matrix IDs jump from 101 to 110 and 114 to 120; 102–109 and 115–119 are absent. Not dangling, but a reader cannot tell reserved from missing.
- **P2-5 TC-DSK-220 points at the legacy update surface.** Its traceability is `src/web/update_api.py:63-86`, while the steps use `/api/v1` (`:369`); the legacy surface rejects `installer` at `:78-82`. Cite `operon/control_api.py:1093-1124` for the v1 route.
- **P2-6 The ≥5 GB case has no throughput bound.** SBX-091 (`test-spec-sandbox.md:349`) verifies path, size, and no copy, but "light test" derives no time or GB/s envelope, so two hosts can both pass with very different behavior. State the measurement (first/last 1 MiB, seconds, no full read) or explicitly mark throughput out of scope.

## 4. Coverage matrix (19 owner requirements)

| # | Requirement | Cases at HEAD | State |
|---|---|---|---|
| 1 | Install | TC-DSK-010..014, 040..043 | Specified; not executed |
| 2 | Proxy configuration | TC-DSK-210..213 | **Phantom endpoint**; P1-1 |
| 3 | 6.0.0 -> 6.0.0 from GitHub | TC-DSK-220..224 (+021/022) | **No force path**; P1-2 |
| 4 | Operator library query | TC-DSK-095, 140 | Specified; `GET /api/v1/operators` exists |
| 5 | Operator library install | TC-DSK-090..093 | Specified |
| 6 | Remote connect | TC-DSK-143 | Specified; 20 remote/11 local |
| 7 | Remote app update | TC-DSK-225 | Prose only; P1-6 |
| 8 | Local + remote interpreter/dependency/resource install | TC-DSK-100..114, 145/146; SBX-026..033 | Local specified; remote prose; P1-6 |
| 9 | ≥5 GB light test, then link existing resource | SBX-091..094 | Specified; no throughput envelope (P2-6) |
| 10 | Deploy from scratch | SBX-100, 101 | Specified; `/api/v1/assets/init` absent -> blocked |
| 11 | 20 remote / 11 local environments ready | TC-DSK-143, SBX-110..112 | Consistent; spec only |
| 12 | Graph drawing | TC-DSK-125 | Specified |
| 13 | Sandbox init | SBX-113 | Specified; init API absent -> blocked |
| 14 | Network transfer | SBX-055..063 | Specified |
| 15 | Sandbox receipt | SBX-040..044 | Specified |
| 16 | Local and remote execution | SBX-034..039, 112, 114 | Local specified; remote no transport (P1-6) |
| 17 | Interrupt and resume | SBX-045..050 | Specified |
| 18 | Cancel | SBX-051..054 | Specified |
| 19 | Result return | SBX-069..071 | Specified |

**Presence:** 19/19 requirements have at least one case ID. **Executability:** 0/19 have produced a run artifact at HEAD; 4 groups are blocked by absent platform APIs or prose-only steps. This is a specification audit, not evidence of a passing build.

## 5. Evidence checks performed

### 5.1 Archive extraction (P0 candidate — cleared)

`python3 -m pytest tests/test_archive_extraction.py -q`:

```
5 failed
```

All five failures are the same semantic gap: the five tests assert `ContractError.code == "capsule_path_rejected"` (e.g. `tests/test_archive_extraction.py:48-51`), while the implementation raises `path_escape` at `operon/sandbox/archive.py:48-51`. The tests reject last-wins, link materialization, and traversal; there are no `xfail` markers, so this is a genuinely red suite, not a green suite with suppressed failures. This closes the r2 P0; it remains red until M2.

### 5.2 Stable roots (P2 doc mismatch)

`python3 -m pytest tests/test_stable_roots.py -q`:

```
2 failed, 6 passed, 1 skipped
```

Failures are `test_workspace_defaults_to_the_sibling_of_the_app_root` (`tests/test_stable_roots.py:83`) and `test_sibling_workspace_resolves` (`:95`); the outside-path rejection at `:111` passes. `TC-DSK-072` (`test-spec-desktop.md:221`) expects the sibling result after M2.5, so the red test is the gate evidence. HANDOVER `:128` overstates the red set; fix the sentence.

### 5.3 F5, F2b, and counts

- F5: `TC-DSK-082` is `blocked` (`test-spec-desktop.md:231`), route returns 405, M2.5 gate is explicit (`:504`); no false green.
- Stock 5.12.67: `TC-DSK-022` (`:159`) is red until M2.5, with exit code/log evidence; `TC-DSK-043` (`:194`) is `failed`/`blocked`; F2b destructive result is not recorded as pass.
- Counts: desktop is 570 lines / 107 IDs (matches HANDOVER `:126`); sandbox is 704 lines / **106** IDs (HANDOVER `:127` says 104). The owner matrix has 16 rows, not 11; only 091-094, 100, 101, 110-114, 120-124 exist.
- Result grammar: no run report exists, so the only executable results are the two pytest invocations above; all other cases remain `not_run`. That is consistent with the specs' "specification only" header, but it is not acceptance evidence.

## 6. PASS criteria

| Criterion | Result |
|---|---|
| No open P0 | Pass |
| Every P1 fixed or ledgered with milestone + gate | **Fail** (8 open) |
| Required cases exist and are executable | **Fail** (proxy, force, remote, sandbox init, §18 build) |
| Red cases honestly marked, no false green | Pass (archive 5 failed; F5 blocked; F2b red) |
| Evidence grammar reproducible | **Fail** (two `case.json` schemas, three status vocabularies, no command/assertions field) |
| Counts consistent | **Fail** (sandbox 104 vs 106) |

**Final: REJECT.** The tree is materially better than r2: the archive P0 is closed, red cases are honest, and the F1/F2/F4 fixes landed. It is not yet a passing audit because three owner-required flows (proxy, same-version GitHub update, remote install/update) still cannot be driven through the platform, the CF map still certifies the wrong case for link escape, and the evidence schema cannot be validated mechanically.
