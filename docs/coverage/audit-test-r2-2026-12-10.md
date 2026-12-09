# Audit of the test evidence — round 2, 2026-12-10

- **Audited commit:** `f33d652a910d4ca985c32d474594d704719adbc7` (`git status --porcelain` empty).
- **Inputs:** `docs/coverage/HANDOVER-2026-12-10.md`, `docs/coverage/AUDIT-CLOSURE-2026-12-10.md`,
  `docs/design/test-spec-desktop.md` (564 lines), `docs/design/test-spec-sandbox.md` (692 lines),
  `docs/design/sandbox-capsule.md` §17/§18, `tests/test_archive_extraction.py`.
- **Executed:** `PYTHONDONTWRITEBYTECODE=1 python -m pytest tests/test_archive_extraction.py -q -p no:cacheprovider`
  (`python3` is a no-op Windows Store stub in this host, so the real interpreter was used).
  Result: **2 passed, 2 xfailed, 1 failed (XPASS strict), exit 1**.
- **Verdict: REJECT.** The archive red state is still not the required red state, and required
  upgrade cases use a route that does not exist. Planned product blockers (F5, F2b) are correctly
  labelled, but the test package cannot be accepted as evidence.

## 1. Closure ledger re-check

| Row | Ledger claim | Verified state | Result |
|---|---|---|---|
| P0-a archive tests assert opposite | FIXED, `AUDIT-CLOSURE:58` | 3 `xfail` markers added, but 2 tests still assert the forbidden behaviour; only 1 XPASS. `AUDIT-CLOSURE:58` is false. | **FAIL (P0)** |
| P0-b F5 route absent | PLANNED-M2.5 | TC-DSK-082 is `blocked`; route still 405; M2.5 and gate named. | pass as a planned row |
| P0-c stock 5.12.67 destructive | PLANNED-M2.5 | TC-DSK-022 expected fail; TC-DSK-043 red; M2.5 gate named. | pass as a planned row |
| P0-d zero executed cases | N/A | Specs remain specification-only; no executable run exists. | accepted only as spec-first; see P1-4 |
| Missing #3/#7/#12/#13 | FIXED | TC-DSK-224/225/125 and SBX-113 exist, but 224 uses a nonexistent route and 125/225 are not executable as written. | **partial** |
| Missing #4/#8/#9/#11/#16 | FIXED spec | TC-DSK-095/145/146, SBX-091..094/100..114 exist; #11 still contradicts TC-143. | **partial** |
| F1/F2/F4 fidelity | FIXED | TC-030 hashes stable roots; TC-031 adds rerun; TC-043 is red; D-4 note exists but clashes with §3.3. | **mostly fixed** |
| CF map / §18 row | FIXED | 22 rows exist, but 3 mappings are wrong and the §18 strict-build row has no case. | **FAIL (P1)** |
| Grammar/status | FIXED | Four different status vocabularies and no per-case command/status/assertion columns. | **FAIL (P1)** |
| Counts | FIXED | 564/106 desktop correct; 692/90 sandbox is base-only (101 IDs including owner matrix). | **ambiguous (P2)** |

## 2. P0 findings

### P0-1 — The archive guard still asserts the vulnerability, not CAPSULE §5 (blocking)

`CAPSULE-MANIFEST-v1` §5 requires rejection of path traversal, duplicate normalized names,
symlinks, hard links and device nodes. `tests/test_archive_extraction.py` still encodes the
opposite:

- `tests/test_archive_extraction.py:38-46` — `test_a_conflicting_zip_member_overwrites_the_earlier_one`
  asserts the **second** `tool/config.json` wins (line 46). The `xfail` reason says the protocol
  "forbids overwrite", but the body still requires overwrite. This test is XPASS strict, so the
  suite fails because the implementation still overwrites.
- `tests/test_archive_extraction.py:59-77` — `test_a_tar_link_replaces_a_regular_member_with_the_same_name`
  asserts the member becomes a symlink and its target is materialized (lines 76-77). CAPSULE §5
  rejects links. With `--runxfail` the implementation raises
  `ContractError('Archive link escapes root', code='path_escape')` at
  `operon/environment_store/builders.py:147-152`; the test therefore merely `xfail`s and never
  flags a regression.
- `tests/test_archive_extraction.py:80-97` — same inversion for a regular file replacing a link.

The required red state in the handover/closure is "2 passed + 3 failed (XPASS strict)". The actual
state is **2 passed + 1 failed + 2 xfailed**. The two tar tests are green xfails that assert the
forbidden result; fixing the extractor will make them fail forever, not turn them green. The
`AUDIT-CLOSURE:58` "FIXED" claim is not supported.

**One-line fix:** rewrite the three bodies to assert rejection (`with pytest.raises(ContractError)`)
and keep `xfail(strict=True)` only while the extractor is red; remove the overwrite/symlink
assertions. Then the expected state is 2 passed + 3 XPASS/fail, and a fix produces 2 passed + 3
passed.

### P0-2 — Same-version GitHub upgrade and remote app-update cases are not executable

- `docs/design/test-spec-desktop.md:364` (TC-DSK-220) and `:379` (TC-DSK-224) call
  `POST /api/v1/update/check`. The implemented route is `GET /api/v1/updates/check`
  (`operon/control_api.py:1069`); `POST .../update/check` is 404. TC-DSK-224 is the only end-to-end
  proxy + GitHub same-version case, so requirement #3 cannot be executed as written.
- `docs/design/test-spec-desktop.md:380` (TC-DSK-225) says only "accept a 6.0.0 payload remotely";
  it names no endpoint, no API call, and no failure injection command. The route exists
  (`POST /api/v1/remotes/{key}/install`, `operon/control_api.py:913`) but the case does not use it.
- `docs/design/test-spec-desktop.md:377-378` (TC-DSK-145/146) and `:376` (TC-DSK-125) likewise say
  "prepare ... remotely", "download a resource remotely", "compile a run plan" without an endpoint,
  a CLI command, or an artifact path. These are acceptance sketches, not runnable tests.
- `docs/design/test-spec-sandbox.md:358-359` (SBX-113/114) say "through the platform API" and
  "kill and resume once" without the route, the fault-injection command, or the exact record.

**One-line fix:** replace each with the concrete method+path from `operon/control_api.py`
(`/api/v1/updates/check`, `/api/v1/remotes/{key}/install`, `/api/v1/remotes/{key}/environments/prepare`,
`/api/v1/remotes/{key}/resources/{name}/link`, the sandbox init route) and a shell/JSON command;
add a `command` column to the case tables.

## 3. Planned blockers — correctly labelled, still blocking release

### F5 — restore route

`docs/design/test-spec-desktop.md:228` still marks TC-DSK-082 **`blocked`**: no
`POST /api/v1/libraries/restore` (405), base library is only seeded by
`src/web/service.py::_bootstrap_base_library`. It is assigned to M2.5
(`HANDOVER-2026-12-10.md:96`) and the release gate explicitly says 6.0.0 cannot be tagged until
the route exists (`test-spec-desktop.md:497-499`; `HANDOVER:136`). This is honest and is **not**
recorded as passed. It remains a product P0 outside the test fix.

### Stock 5.12.67 / F2b — destructive upgrade

`docs/design/test-spec-desktop.md:157` TC-DSK-022 remains "currently expected to fail" with the
exact exit-1 text and REL-P0-2. `:192` TC-DSK-043 records the corrupt-25-byte-registry case as
`failed`/`blocked`, never `passed`. M2.5 exit gate is "F2b on stock 5.12.67 non-destructive"
(`HANDOVER:96,137`). The guard evidence remains destructive; the test spec is correctly red, but
the release gate cannot pass.

### F1–F6 fidelity

| Fault | Case | Verdict |
|---|---|---|
| F1 kill installer | TC-DSK-030 `:177` | **fixed**: hashes library/environments/workspace, old version starts, rerun idempotent |
| F2 corrupt/delete source | TC-DSK-031 `:178`, TC-DSK-032 `:179` | **mostly fixed**: TC-031 adds "rerun after repair"; TC-032 still has no rerun (deleted source, acceptable) |
| F3 rename profile | TC-DSK-202 `:343` | matches |
| F4 `--force` | TC-DSK-040 `:189` | D-4 scope note exists, but §3.3 `:163` still says "without softening" while F4 is deliberately softened; contradiction |
| F5 restore | TC-DSK-082 `:228` | matches semantics, blocked |
| F6 disk/operd | TC-DSK-034/035 `:181-182` | matches |

The H§7.1.7 six-operator graph, H§7.2 T118 graph and H§7.3 remote run remain outside the desktop
scope or are not asserted; see the coverage matrix.

## 4. Coverage matrix (19 owner requirements)

Status: **COVERED** = a case with the right observable exists; **PARTIAL** = an ID exists but it
is not executable as written, or the acceptance is contradicted; **MISSING** = no case.

| # | Requirement | Cases | Status / one-line acceptance |
|---|---|---|---|
| 1 | install | TC-DSK-010..014 | COVERED — exit 0, `versions/6.0.0-<sha12>`, `current`, receipt, shortcut |
| 2 | proxy configuration | TC-DSK-210..213 | COVERED — PUT/GET `settings/network`, download log names proxy, restart persistence |
| 3 | install 6.0.0, proxy, upgrade 6.0.0→6.0.0 from GitHub | TC-DSK-220..225 | **PARTIAL** — TC-224 is the only E2E case and calls a 404 route; fix to `/api/v1/updates/check` |
| 4 | operator library query | TC-DSK-095 | COVERED (route exists at `control_api.py:504`), but no command column |
| 5 | operator library install | TC-DSK-090, 092 | COVERED — 200, library recorded, state reflects it |
| 6 | remote connect | TC-DSK-143 | COVERED — 200 with real `server_id/version/build/workspace_root/library_root` |
| 7 | remote app update | TC-DSK-225 | **PARTIAL** — no endpoint/steps; add `/remotes/{key}/install` and forced failure |
| 8 | local+remote interpreter/dependency/resource install | TC-DSK-100..105, 110..114, 145/146; SBX-026..033 | **PARTIAL** — remote half is prose, no routes |
| 9 | ≥5 GB light test then link physical resource | SBX-091..094 | COVERED — 5 GiB link, `size=5GiB`/`mode=link`, light test, no copy |
| 10 | deploy from scratch | SBX-100/101 | COVERED — empty VM, `/api/v1/assets/init`, pool/interpreter/env/step |
| 11 | remote 20 + local 11 environments ready | SBX-110..112 | COVERED spec, but TC-143 says remote 11; resolve the contradiction |
| 12 | graph drawing | TC-DSK-125 | **PARTIAL** — six-operator UI steps only, no command/API |
| 13 | sandbox init | SBX-113 | **PARTIAL** — "platform API" but no route; `capsule_id`/`plan_sha256`, zero steps |
| 14 | network transfer | SBX-055..063 | COVERED — token/segments/retry/corruption/8 GiB |
| 15 | sandbox receipt | SBX-040..044 | COVERED — append-only chain, anchor, lease, fencing |
| 16 | local and remote execution | SBX-034..039, 112, 114 | COVERED spec; SBX-114 steps are not executable as written |
| 17 | interrupt and resume | SBX-045..050 | COVERED — kill points, verified prefix, no duplicate effect |
| 18 | cancel | SBX-051..054 | COVERED — terminal states, holder_lost, effect window |
| 19 | result return | SBX-069..071 | COVERED — digest/tree verification, quarantine on mismatch |

Tally: **14 covered, 5 partial, 0 missing**. The three round-1 missing classes now have IDs, but
#3/#7/#8/#12 are not runnable at this commit.

## 5. CF guard map and §18 compatibility

`sandbox-capsule.md:468-491` now defines CF-1..CF-22; `test-spec-sandbox.md:610-639` has a 22-row
map. The map is not reliable:

- **CF-3 token replay → SBX-054** is wrong: SBX-054 is cancel with an unreachable holder
  (`test-spec-sandbox.md:264`); token cases are SBX-055/056.
- **CF-10 revoked artifact → SBX-031** is wrong: SBX-031 is stale/expired manifest; revoked key is
  SBX-030.
- **CF-11 link escape → SBX-013** is wrong: SBX-013 is the JCS duplicate-key case, not a link.
- **CF-21/CF-22 are "planned"** with no executable case; design §17/18 requires a named test per
  guard (`sandbox-capsule.md:493-495`).
- **§18 strict build row** (`sandbox-capsule.md:506`: app build differs, three majors equal, strict
  deployment → reject unless `require_exact_build` off) has **no case**. SBX-075 (`:309`) covers
  app *version* differs only.

One-line fix: correct the three mappings to SBX-055/056, SBX-030, and SBX-011/064; add
SBX-115 for the strict-build row; add executable CF-21/22 cases or mark the map "spec-only, not a
gate".

## 6. Evidence rules, status grammar and counts

### Status grammar is not one grammar

| Location | Vocabulary |
|---|---|
| `HANDOVER-2026-12-10.md:121` | `{pass, fail, blocked, not_run}` |
| `test-spec-desktop.md:101-104` | `result`, `exit_code` (no `status` field at all) |
| `test-spec-desktop.md:138` | `passed`, `failed`, `blocked`, `not-run` |
| `test-spec-desktop.md:509` | `status`, started/finished, exit codes |
| `test-spec-sandbox.md:554` | `passed`, `failed`, `blocked`, `skipped` |

`HANDOVER:122` says "a case without `command`, `expected`, and artifact hashes is not runnable";
the desktop table has **no command column** (only one occurrence of the word "command" in 564
lines, in a code comment at `:463`) and no `assertions` column. The sandbox table likewise has no
per-case command; commands appear only in the §7.1 example. The claim "every case has
command/status/expected/assertions" is therefore false.

**Fix:** one schema, one enum (`pass|fail|blocked|not_run`), and a mandatory per-case
`command`, `status`, `expected`, `assertions`, `artifacts[]` block; update `§1.5`, `§3`, `§6.1`
and sandbox `§7.1` to the same field names.

### Platform-only rule vs fault injection

`HANDOVER:124-126` says tests create/run/read through `/api/v1` or MCP and never patch installed
trees by hand. Yet TC-DSK-031 (`:178`) truncates `registry.json`, TC-DSK-041 (`:190`) deletes
`current`, TC-DSK-043 (`:192`) pre-creates a 25-byte fragment, TC-DSK-063 (`:211`) crafts
divergent receipts and TC-DSK-202 (`:343`) renames the profile — all direct state edits without
an explicit `fault-injection` label or snapshot. H§6.3 authorizes only kill/corrupt/delete/rename
faults, not receipt fabrication. **Fix:** mark each as `fault-injection`, name the snapshot and
the restore step, and forbid receipt crafting outside a test root.

### Counts

- Desktop: 564 lines, 106 case rows, 106 unique IDs — matches `HANDOVER:116` and
  `AUDIT-CLOSURE:19`.
- Sandbox: 692 lines; **101 unique IDs** = 90 base cases (SBX-001..090) + 11 owner-matrix cases
  (SBX-091..094, 100/101, 110..114). `HANDOVER:117` says "90 case rows spanning SBX-001..090 and
  the owner matrix...", which is consistent only if "90" excludes the owner matrix.
  `AUDIT-CLOSURE:19` ("692 lines/90 rows") undercounts by 11. IDs 095–099 and 102–109 are absent
  by design but not documented as reserved.
- **Fix:** state "90 base + 11 owner-matrix = 101 cases" in both places.

## 7. Verdict and actions

**REJECT.** The test package improved materially — F5/F2b are honestly red, F1/F2 are fixed, the
missing classes have IDs, and the guard table now has 22 rows — but a release-blocking P0 remains
(the archive guard asserts the vulnerability) and the same-version upgrade case cannot execute.

### P0

1. **Archive tests still assert overwrite/symlink materialization** —
   `tests/test_archive_extraction.py:38-46`, `:59-77`, `:80-97`; `AUDIT-CLOSURE:58` falsely says
   FIXED. Fix: invert the three assertions to `pytest.raises(ContractError)`; expect 2 passed +
   3 failed, not 2 passed + 1 failed + 2 xfailed.
2. **Same-version GitHub upgrade has no runnable case** — `test-spec-desktop.md:364`/`:379` use
   `POST /api/v1/update/check`; the route is `GET /api/v1/updates/check`
   (`operon/control_api.py:1069`). Fix: correct the method/path in TC-220/224 and reference it in
   the traceability column.

### P1

1. **Remote update/install/interpreter/resource cases are prose** —
   `test-spec-desktop.md:376-380`; `test-spec-sandbox.md:358-359`. Fix: add exact method+path and
   command/expected/assertions.
2. **Environment count contradiction** — `test-spec-desktop.md:289` says remote `licai-srv` has 11
   environments; `:382-383` and `test-spec-sandbox.md:355` say 20 remote/11 local.
   `AUDIT-CLOSURE:64` claims "TC-143 counts local entries", but TC-143 is the remote case. Fix:
   change TC-143 to 20 remote (or explicitly name the 11 local entries it counts).
3. **CF map has 3 wrong rows and §18 has no strict-build case** — `test-spec-sandbox.md:620`, `:627`,
   `:628`; `sandbox-capsule.md:506`. Fix: retarget CF-3/10/11 and add a strict-build case.
4. **Evidence grammar inconsistent / not runnable** — `HANDOVER:121-122`, `test-spec-desktop.md:101-104`,
   `:509`, `test-spec-sandbox.md:554`. Fix: one schema with per-case command/status/expected/
   assertions; align the enum.
5. **Platform-only rule is not enforced for fault cases** — `test-spec-desktop.md:178,190,192,211,343`.
   Fix: label fault injection, add snapshot/restore, ban receipt fabrication outside test roots.
6. **F4 "without softening" contradiction** — `test-spec-desktop.md:163` vs `:496-499`. Fix: make
   §3.3 say the desktop D-4 reading explicitly; move the remote assertion to 6.0.1.
7. **Sandbox count ambiguity** — `HANDOVER:117`, `AUDIT-CLOSURE:19`. Fix: "90 base + 11 owner
   matrix = 101".

### P2

1. `test-spec-sandbox.md:353` and `:355` use layer `L3`, which is not in the layer enum
   (`unit/component/integration/system/fault/security/perf/cross-platform`); fix to `integration`.
2. `test-spec-sandbox.md:358-359` / `:344` say "red until M1-M4" but do not name the exact
   milestone per case; add `M4` for init and `M5` for remote run.
3. `test-spec-sandbox.md:8` says the design input is 308 lines; `sandbox-capsule.md` is 629.
4. `test-spec-desktop.md:101` still uses `result`; replace with `status`.
5. Case IDs 095/125/145/146/224/225 are appended after 202 rather than numeric order; this is
   cosmetic but makes counting by eye error-prone.

**PASS condition:** P0-1 and P0-2 fixed; P1-1..P1-7 closed; then re-run
`python -m pytest tests/test_archive_extraction.py -q` and expect the 2 passed + 3 failed red
state (or all green after M2), and record the exact command output in `case.json`.

*Read-only audit; this report is the only file written. No commit was made.*
