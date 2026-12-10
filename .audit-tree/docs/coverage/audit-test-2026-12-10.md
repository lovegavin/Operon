# Independent test audit — Operon 6.0.0

| Field | Value |
|---|---|
| Auditor | `audit-test` (independent; read-only apart from this report) |
| Date | 2026-12-10 |
| Repository | `/home/gavin/Operon` (WSL) |
| Commit audited | `629cc29d9d7c6410987d0b6513d71175f726d083` (`release/candidate`) |
| Documents | `docs/coverage/HANDOVER-2026-12-10.md`, `docs/coverage/HANDOVER-2026-12-09.md` §7, `docs/design/test-spec-desktop.md`, `docs/design/test-spec-sandbox.md`, `docs/design/sandbox-capsule.md`, all five `docs/design/protocols/*.md`, guard reports, implementation seams |
| Verdict | **REJECT** |

The brief cites `HANDOVER-2026-09`; no such file exists. The F1–F6 definitions audited here are
`HANDOVER-2026-12-09.md` §7.5 (lines 217–228), which is what the specs themselves cite.

Both test specifications self-declare that no case has been executed
(`docs/design/test-spec-desktop.md:3-4`, `docs/design/test-spec-sandbox.md:5`). The guard reports
executed only the installer F1/F2/F3/F2b samples and the API repro, not the enumerated acceptance
cases. Therefore the required list is covered **on paper** unevenly and **in evidence** not at all.

---

## 1. Coverage matrix

Status meaning: **COVERED** = an executable case already exists with the right assertion;
**PARTIAL** = cases exist but a stated sub-requirement is unasserted; **MISSING** = no case exists.
"Existing" includes cases added in the 2026-12-10 owner matrix (§3.21 of each spec).

| # | User requirement | Existing case IDs | Status | Proposed new ID | One-line acceptance criterion |
|---|---|---|---|---|---|
| 1 | Install | TC-DSK-010, 011, 012, 013, 014 | COVERED | — | Clean Windows host: Setup produces an install root, 6.0.0 tree, shortcuts/ARP entry; conflict and non-elevated paths refuse without residue. |
| 2 | Proxy configuration | TC-DSK-210, 211, 212, 213 | COVERED (spec only) | — | `PUT /api/v1/settings/network` with `proxy.mode=manual` changes the persisted fingerprint, a GitHub download traverses the proxy, a bad port fails while the previous proxy remains usable, and the setting survives restart. |
| 3 | App upgrade: install 6.0.0, configure proxy, upgrade 6.0.0 → 6.0.0 from GitHub | TC-DSK-021 (local rerun), 220, 221, 222, 223 | PARTIAL | **TC-DSK-224** | With manual proxy configured, check/apply resolves the 6.0.0 asset from the GitHub release, downloads through the proxy, keeps version 6.0.0, and leaves stable roots/pool intact. |
| 4 | Operator library query | TC-DSK-140/161 list installed libraries only | PARTIAL | **TC-DSK-095** | `GET /api/v1/operators?query=…` returns only matching operator summaries with stable IDs, no execution and no full code payload. |
| 5 | Operator library install | TC-DSK-090, 094 | COVERED | — | Valid `.operon-library.zip` installs and becomes queryable; truncated zip is rejected with no partial extraction. |
| 6 | Remote connect | TC-DSK-143 | COVERED | — | `licai-srv` connect/register/ensure returns server id, version, build and real workspace/library roots. |
| 7 | Remote app update | — | **MISSING** | **TC-DSK-225** | Remote on 5.x/6.0.0 accepts a 6.0.0 payload, reports the new version/build, retains the old tree and stable data, and leaves no partial tree on failure. |
| 8 | Local + remote interpreter/dependency/resource install | Local: TC-DSK-100–105, 110–114; SBX-026–033, SBX-091–094. Remote: only TC-DSK-143 lists environments | PARTIAL | **TC-DSK-145** (remote interpreter/deps), **TC-DSK-146** (remote resource) | Remote env prepare installs the pinned interpreter and dependency set under the remote stable root and reports ready with measured versions; remote resource download/link verifies sha256 and preserves link/physical mode. |
| 9 | ≥5 GB resource light test, then link an existing physical resource | SBX-091, 092, 093, 094 | COVERED (spec only) | — | 5 GiB sparse resource in `link` mode passes exists + first/last 1 MiB sha256 without copy; linking a host path lets a capsule read it and leaves the file unchanged. |
| 10 | Deploy from scratch | SBX-100, SBX-101 | COVERED (spec only) | — | Empty VM: install 6.0.0, initialize pools, materialize one interpreter/env, run one step, with all four roots created by the platform. |
| 11 | Remote 20 environments and local 11 environments ready | SBX-110, 111, 112; TC-DSK-143 asserts **11 remote** | PARTIAL (contradiction) | Keep SBX-110; fix TC-DSK-143 or SBX-110 to one authoritative count | Local 11 and remote 20 environments each report ready with receipts; no environment is hand-registered. |
| 12 | Graph drawing | — (TC-DSK-120 only renders pages) | **MISSING** | **TC-DSK-125** | Canvas adds six operators, connects/removes edges, saves one revision, survives reload, and compiles a run plan without hand-edited JSON. |
| 13 | Sandbox init | — (SBX-100 is pool init, not sandbox init) | **MISSING** | **SBX-113** | Platform init builds a capsule for a selected slot from the installed app, returns `capsule_id` + `plan_sha256`, executes zero steps, and is idempotent on retry. |
| 14 | Network transfer | SBX-055–058, 059–063 | COVERED | — | Token-bound transfer, reservation quota, adaptive segmentation, resume-by-range and segment digest checks all match REMOTE 1/3. |
| 15 | Sandbox receipt | SBX-040–044 | COVERED | — | Hash chain verifies from seq 1, epoch takeover rejects the old writer, forged/truncated chains are refused before any step is trusted. |
| 16 | Sandbox local and remote execution | Local: SBX-034–039. Remote: SBX-069–073 accept/return, SBX-112 smoke | PARTIAL | **SBX-114** | Remote holder executes a two-step capsule and writes receipt events locally, then returns outputs and a receipt chain whose step/effect events and digests verify end-to-end. |
| 17 | Interrupt and resume | SBX-045–050 | COVERED | — | Kill after each transition resumes at the longest verified prefix, never reruns a committed effect, and reports `resume_unsafe_effect` for the ambiguous window. |
| 18 | Cancel | SBX-051–054 | COVERED | — | Cancel is terminal at safe points, never tears a receipt line, and unreachable holders end in `holder_lost` after two TTLs. |
| 19 | Result return | SBX-069, 070, 071 | COVERED | — | Returned tree digest is recomputed; mismatch is quarantined; trusted return is not executed locally without confirmation. |

**Matrix totals:** 19 requirements — 11 covered (none executed; #9 and #10 additionally lack
fixtures), 5 partial (#3, #4, #8, #11, #16), 3 missing (#7, #12, #13). The user's own list has five items that no
acceptance case exercised on 2026-12-10: remote app update, graph drawing, sandbox init, remote
interpreter/dependency/resource install, and a single 20-remote/11-local environment run.

---

## 2. Correctness of the red cases

### 2.1 F5 restore → 405

`TC-DSK-082` is marked **blocked**, with the observation that
`POST /api/v1/libraries/restore` returns 405 and the base library is only seeded at bootstrap
(`docs/design/test-spec-desktop.md:226`). The guard independently found no restore route in the
OpenAPI document (327 paths) and a 405 curl result (`docs/coverage/guard-api-2026-12-10.md:94-105`);
the implementation has GET/install/DELETE only (`operon/control_api.py:265-291`). **Correct: blocked,
not passed.** It is also a release blocker: §5.3 requires full F1–F6 green
(`docs/design/test-spec-desktop.md:471`), so 6.0.0 cannot be tagged while TC-DSK-082 is blocked.

### 2.2 Stock 5.12.67 upgrade

`TC-DSK-022` is marked **"currently expected to fail"** with exit 1, the exact Chinese message and
the two legacy-log lines (`docs/design/test-spec-desktop.md:155`). The guard reproduced this on a
clean 5.12.67 tree (`docs/coverage/guard-release-2026-12-10.md:324-363`). **Correct red state, not
passed**, but it is labelled `expected fail`, not `blocked`; the desktop case grammar has no
`blocked`/`failed` enum (`docs/design/test-spec-desktop.md:486`), so a harness could record the
observed failure as a pass by matching the message. That ambiguity is a P1, not a false green today.

The stronger defect is F2b: a pre-existing 25-byte `registry.json` makes the installer return 0,
delete the old 5.12.67 tree and leave the invalid registry in place
(`docs/coverage/guard-release-2026-12-10.md:175-176`, `:227-248`). `TC-DSK-043` correctly expects
`fail` with "today it returns 0 and leaves the tree broken" (`docs/design/test-spec-desktop.md:190`),
so the case is honestly red — but the product is destructive and cannot pass.

### 2.3 Archive extraction with the opposite assertion

This one is **not** correctly marked red. The repository still contains green tests asserting the
opposite of the protocol:

- `tests/test_archive_extraction.py:38-45` — `test_a_conflicting_zip_member_overwrites_the_earlier_one`
  asserts the later conflicting member wins.
- `tests/test_archive_extraction.py:58-75` — `test_a_tar_link_replaces_a_regular_member_with_the_same_name`
  asserts a tar link replaces a regular file and is materialised as a symlink; `:78-94` asserts the
  reverse replacement.

The protocol requires rejection of absolute paths, `..`, symlinks, hard links and devices
(`docs/design/sandbox-capsule.md:210`). `SBX-067` says duplicate names must **not** be overwritten
and claims "the current overwrite expectation in `tests/test_archive_extraction.py:38-46` is
replaced" (`docs/design/test-spec-sandbox.md:289`), and the security matrix repeats "duplicate never
overwrites" (`:382`). But no test was deleted, xfailed or rewritten; the spec cites only `:38-46` and
misses the symlink assertions at `:58-94`. A `pytest` run can therefore be fully green while the
shipped extractor violates CAPSULE §5. This is a false-green evidence defect (P0-3).

### 2.4 Answer

| Red case | How marked | Correct? |
|---|---|---|
| F5 restore 405 | `blocked`; reason and route gap recorded | yes — blocked, not passed |
| Stock 5.12.67 upgrade | `currently expected to fail`; exact exit/log | yes as red, but status should be `failed`, and the release gate must treat it as blocking |
| Archive extraction opposite assertion | **not marked anywhere in the test**; spec prose says "replaced" | **no** — the contradicting tests remain green |
| F2b corrupt registry (related) | TC-DSK-043 `expected fail`, with "today returns 0" | yes as red; product defect is destructive |

---

## 3. F1–F6 versus `HANDOVER-2026-12-09.md` §7.1–§7.5

The §3.3 table quotes the six triggers and assertions verbatim
(`docs/design/test-spec-desktop.md:164-171`). Per-case fidelity:

| Fault | HANDOVER §7.5 semantics | Spec case | Match |
|---|---|---|---|
| F1 kill installer mid-upgrade | old `current` starts; **stable-root three dirs unchanged**; rerun idempotent success | TC-DSK-030 (`:175`) | **Partial** — checks old current, no partial tree, rerun; does **not** hash `{library,environments,workspace}` before/after. |
| F2 corrupt registry **or** delete source dir | installer rolls back `current`, keeps old tree, log names reason, **rerun repairs** | TC-DSK-031, 032 (`:176-177`); TC-033 lock rerun (`:178`) | **Partial** — 031/032 omit the rerun-repairs assertion; only the lock case reruns, and that is not the F2 trigger. |
| F3 rename profile | new version rebuilds profile; workspace/library/environments survive | TC-DSK-202 (`:341`) | **Match.** |
| F4 `--force` reinstall | `code-<id>` replaced; `managed-v1/data` and stable root survive | TC-DSK-040 (`:187`), D-4 (`:46`) | **Mismatch as written** — D-4 reinterprets remote F4 as desktop force reinstall, while §3.3 claims "without softening" (`:161`); `code-<id>`/`managed-v1/data` are not asserted. |
| F5 restore base zip via platform API | delete stable `library/registry.json`; restore from `versions/<ver>/library/base` succeeds, no manual unzip | TC-DSK-082 (`:226`) | **Blocked** — no route, 405; semantics preserved but untestable. |
| F6 disk full / concurrent operd | fail with explicit error; stable root and old `current` intact | TC-DSK-034, 035 (`:179-180`) | **Match.** |

HANDOVER §7.1–§7.4 coverage:

- §7.1.1–§7.1.6, §7.1.8: TC-DSK-010/021/023/024/100/110/084 mostly cover them.
- **§7.1.7** (post-update 6-operator graph complete) has no case. TC-DSK-092 runs a "smoke graph",
  not the six-operator T118 graph.
- **§7.2** (T118 S1 graph, 6 operators, `bsa_ra` shape `[58,2]`) is declared out of scope
  (`docs/design/test-spec-desktop.md:67-69`) while §5.3 requires H§7.2 through the platform API
  (`:472`). The spec contradicts itself and has no graph case.
- **§7.3** remote: TC-DSK-143 covers connect/ensure. It asserts **11** remote environments
  (`docs/design/test-spec-desktop.md:287`) against HANDOVER-2026-12-10's **20**
  (`docs/coverage/HANDOVER-2026-12-10.md:82`) and HANDOVER-2026-12-09's 11
  (`docs/coverage/HANDOVER-2026-12-09.md:193`). No case runs 1–2 operators after ensure and no case
  captures the raw failure text.
- **§7.4** environments: TC-DSK-100–105 and 110–114 cover markers, check route, resources and
  migration. §7.4.2's route differs from the implementation and is recorded as D-3 (`:45-46`);
  §7.4.3 real `pip` dependency checks and §7.4.6 running core + `openmm81` are not asserted.
- **§7.5** F1–F6: as the table above.

Verdict on this question: the fault table is textually faithful, but three cases soften or omit
assertions (F1 stable hashes, F2 rerun repair, F4 literal paths), one is blocked (F5), and the
surrounding H§7 E2E narrative is only partially represented.

---

## 4. CF-1..CF-20 guard coverage vs design §17/§18

`sandbox-capsule.md` §17 names only **CF-1..CF-12**; CF-13..CF-20 are defined in the adversary
review and referenced from the spec (`docs/design/test-spec-sandbox.md:29`). The spec's §7.6 map
(`:599-610`, `:618-627`) is materially wrong: several guards point at unrelated cases, and CF-13..20
are absent from the map even where cases cover them.

| Guard | Design §17 meaning | Spec map §7.6 | Cases that actually test it | Coverage |
|---|---|---|---|---|
| CF-1 | tampered capsule | 004, 005, 064 | SBX-006/069/070 | covered; map wrong (004/005 are identity mutation, 064 traversal). |
| CF-2 | untrusted signature | 024, 026, 027 | SBX-029/030/031 | covered; map points at SDK/env cases. |
| CF-3 | token replay | 054, 055, 056 | SBX-055/056/057 | partial; 054 is cancel, 057 expiry omitted from map. |
| CF-4 | extraction attack | 010, 011, 012, 065, 066 | SBX-007/011/012/064/065/066/067 | partial; 010 is identity, 067 duplicate/PAX omitted. |
| CF-5 | disk full | 045, 046 | SBX-085/086/087 | covered by cases, **absent from map** (045/046 are resume). |
| CF-6 | crash resume | 047–051 | SBX-045–050 | partial; 051 is cancel, set shifted. |
| CF-7 | split-brain write | 036, 037 | SBX-041/042/043 | covered; map wrong. |
| CF-8 | pool pollution | 026, 027 | SBX-029–033, 081 | covered; map wrong. |
| CF-9 | downgrade | 025 | SBX-078 | covered; map wrong. |
| CF-10 | revoked artifact | 028 | SBX-030 | covered; map wrong. |
| CF-11 | link escape | 011, 013, 064 | SBX-007/011/064 | mostly covered; 013 is duplicate-key, not link escape. |
| CF-12 | quota exhaustion | 045, 046, 086 | SBX-058/066/085/087 | partial; map misses 058/066/085 and reuses resume cases. |
| CF-13 | tamper operator + `.sha`, return valid identity | not mapped | SBX-006/069/070 | covered. |
| CF-14 | remote resume without anchor / forged completion | not mapped | SBX-044/048/088/089 | covered. |
| CF-15 | kill in `effect_begin`/`effect_committed` window | not mapped | SBX-046 | covered. |
| CF-16 | two writers, same token/epoch | not mapped | SBX-041/042/043 | covered. |
| CF-17 | extraction corpus: sparse tar, PAX, `..\`, `C:`, UNC, `\\?\`, duplicate normalized, 100k entries, 10 GiB from 10 MiB | not mapped | SBX-007/011/012/064/065/066/067 | **partial** — sparse tar, `..\`, UNC and `\\?\` are not named in any case. |
| CF-18 | manifest replay/stale/expired/unknown key/duplicate JSON | not mapped | SBX-013/029/030/031/032 | covered. |
| CF-19 | `.pth`/sitecustomize pollution and step-2 mutation | not mapped | SBX-032/037 | covered. |
| CF-20 | uninstall/purge with live slot/lease | not mapped | SBX-079 | covered. |

Design §18 compatibility matrix: SBX-074–078 cover same majors, no slot, missing pools, newer schema
and differing app versions (`docs/design/test-spec-sandbox.md:308-312`). The **strict app-build**
row (`require_exact_build` on → reject; off → accept with warning) has no case; SBX-075 only varies
app version. SBX-074 also folds four independent incompatibilities into one case, so a single
failure cannot identify which major broke.

The guard set has at least one case for all 20, but CF-3, CF-4, CF-6, CF-12 and CF-17 are partial,
and the §18 strict-build row is missing. The published mapping cannot be used as a traceability
gate; regenerate it from the CF table, not from case-number ranges.

---

## 5. Evidence rules and the platform-only rule

### 5.1 Desktop specification

`docs/design/test-spec-desktop.md:480-492` defines `artifacts/<run-id>/` with `run.json` and a
per-case `case.json` containing `id, layer, status, started/finished, exit codes`; a missing
`case.json` means `not-run`. That is a good start, but it is not sufficient for reproduction:

- No `command` field and no `expected`/`assertions` field. Steps are prose and often GUI ("open
  Settings", "run Setup --quiet") without the exact executable path, working directory, arguments,
  or API base/token. A second operator cannot replay TC-DSK-010 from the case file.
- `status` has no enumerated vocabulary (`passed|failed|blocked|skipped`); the F5 row puts
  `blocked` in the *expected result* column (`:226`) while TC-022/043 put "expected to fail" in the
  same column (`:155`, `:190`). Those are three different semantics in one field.
- No artifact hashes. `files/` may contain JSON/hashes, but nothing binds the captured file to the
  assertion; sandbox evidence does bind sha256 (`docs/design/test-spec-sandbox.md:541-556`).
- No redaction rule: proxy address, remote host keys, SSH output and bearer tokens can land in
  `files/` and screenshots (`:504` log path, `:507` remote logs).
- Screenshots are specified (full window, 100 %, OS build/title bar, `<TC-ID>-<step>-<state>.png`)
  but there is no automated runner; TC-DSK-120 is a proposed Playwright suite and the rest is manual.

### 5.2 Sandbox specification

Evidence is better: JSON object with `case`, `commit`, `os`, `host_class`, `status`, `expected`,
`command`, `artifacts[].path/sha256`, `assertions`, and an explicit `blocked` status
(`docs/design/test-spec-sandbox.md:541-556`). But:

- Almost every case is `new`, and §6.2's proposed runner files
  (`tests/sandbox/...`, `tests/support/fake_remote.py`, `shaper.py`, `clock.py`) do not exist
  (`:503-514`). No command in the spec can currently run.
- `SBX-091` says "5 GiB sparse fixture" but gives no creation command or filesystem caveat
  (Windows sparse support vs Linux `truncate`), so the ≥5 GB light test is not reproducible as
  written (`:349`).
- Performance thresholds are tied to host classes (`:441-447`), but no calibration or skip rule is
  defined for slower CI, so pass/fail is environment-dependent.

### 5.3 Platform-only rule is stated, then routinely violated

HANDOVER-2026-12-10 §2 says tests may use only the platform APIs and must not hand-edit the install
tree, pool, capsule, receipt, or resource store (`docs/coverage/HANDOVER-2026-12-10.md:39,44`). The
desktop spec then specifies direct mutation of product state:

- TC-DSK-031 truncates the live `library/registry.json` (`:176`).
- TC-DSK-041 deletes the live `current` junction (`:188`); TC-DSK-042 deletes the launcher (`:189`).
- TC-DSK-043 assumes a pre-existing corrupt registry (`:190`); TC-DSK-202 renames the live profile
  (`:341`); TC-DSK-063 crafts divergent receipt records (`:209`).

HANDOVER §6.3 authorises exactly three fault injections (kill installer, corrupt registry/delete
source, rename profile) and the installer cases are arguably inside that carve-out. Deleting
`current`, deleting the launcher and fabricating receipt records are **not** in §6.3 and are not
expressed as a disposable-snapshot fixture. Nothing in the spec says "copy the tree to
`tests/fixtures/<case>` first, mutate the copy, and keep the product install read-only." As written,
an operator following the steps edits the product installation, which the handover forbids.

`SBX-006` (copy capsule, flip bytes), `SBX-042` (epoch bump), `SBX-048` (delete tail) and `SBX-088`
(crash anchor) are legitimate fault fixtures, but the spec does not state the copy/snapshot rule
either, so the same ambiguity applies.

### 5.4 Answer

Commands, fields and screenshots are **not** specified well enough to reproduce the desktop matrix
without judgement calls; the sandbox matrix is structurally reproducible once its fixtures exist,
but those fixtures are all proposed. The platform-only rule is stated at the top level and violated
by the desktop cases without an explicit exception. Fix: add `command`, `expected`, `assertions`,
`status` enum and artifact hashes to `case.json`; add a redaction rule; define a fault-injection
carve-out that limits mutation to a per-case snapshot under `artifacts/<run-id>/fixtures/` and keeps
the installed product read-only; cite that carve-out in every mutating case.

---

## 6. Verdict and findings

**REJECT.** The test design is substantially better than nothing and correctly refuses to call F5
green, but it cannot be accepted as the 6.0.0 test evidence:

1. F5 is a release-gating fault with no platform route, so the release criterion is unsatisfiable.
2. The archive-extraction suite still asserts the protocol's opposite and is allowed to stay green.
3. The stock 5.12.67 upgrade and F2b corrupt-registry path are destructive, and no green gate exists.
4. No enumerated case has been executed; both specs are specification-only, and the sandbox module
   they test does not exist.
5. Five required areas have no case, and the 20-vs-11 environment matrix contradicts itself.
6. The CF traceability map is wrong for most guards, and §18's strict-build row is missing.

### P0 — release blockers

| ID | Finding | Evidence | One-line fix |
|---|---|---|---|
| P0-1 | F5 restore is structurally impossible (405), yet full F1–F6 is release-blocking. | `docs/design/test-spec-desktop.md:226`, `:471`; `docs/coverage/guard-api-2026-12-10.md:94-105`; `operon/control_api.py:265-291` | Implement `POST /api/v1/libraries/restore` (base zip → stable root, no manual unzip) and unblock TC-DSK-082; do not tag while blocked. |
| P0-2 | Stock 5.12.67 cannot be upgraded; F2b returns rc=0, deletes the old tree and leaves a 25-byte invalid registry. | `docs/design/test-spec-desktop.md:155`, `:190`; `docs/coverage/guard-release-2026-12-10.md:175-176`, `:227-248`, `:324-363` | Migrate from `library/seed`/`release.json` or add a registry bootstrap; make F2b refuse/repair without deleting the old tree, then rerun TC-022/043. |
| P0-3 | Green tests assert the opposite of CAPSULE §5 extraction and are not marked red. | `tests/test_archive_extraction.py:38-45`, `:58-75`; `docs/design/sandbox-capsule.md:210`; `docs/design/test-spec-sandbox.md:182`, `:289`, `:631` | Delete/xfail both tests and replace them with the SBX-012/SBX-067 rejection corpus; run `pytest` and attach the red result. |
| P0-4 | No enumerated case has been executed; the required evidence does not exist. | `docs/design/test-spec-desktop.md:3-4`; `docs/design/test-spec-sandbox.md:5`; `:344-345` (all new/red) | Execute the runnable subset or mark every unexecuted case `blocked` with the missing fixture/route, and attach `run.json` + per-case `case.json`. |

### P1 — must fix before the matrix is trustworthy

| ID | Finding | Evidence | One-line fix |
|---|---|---|---|
| P1-1 | Five required areas have no case: remote app update, operator catalog query, graph drawing, sandbox init, remote execution end-to-end. | `docs/coverage/HANDOVER-2026-12-10.md:68`; `operon/control_api.py:504`, `:913`, `:931`; `docs/design/test-spec-desktop.md:265`; `docs/design/test-spec-sandbox.md:344` | Add TC-DSK-095/125/225 and SBX-113/114 with the acceptance criteria in §1. |
| P1-2 | Remote environment count contradicts itself: 20 in the handover and SBX-110, 11 in H§7.3 and TC-DSK-143. | `docs/coverage/HANDOVER-2026-12-10.md:82`; `docs/coverage/HANDOVER-2026-12-09.md:193`; `docs/design/test-spec-desktop.md:287`; `docs/design/test-spec-sandbox.md:344-345` | Pick one authoritative 20-remote/11-local matrix and align H§7.3, TC-143 and SBX-110. |
| P1-3 | F1/F2/F4 assertions are softened: no stable-dir hashes in TC-030, no rerun-repair in TC-031/032, and D-4 rewrites F4 despite "without softening". | `docs/design/test-spec-desktop.md:161`, `:166-171`, `:175-177`, `:46`, `:187` | Add before/after hashes for the three stable dirs, a rerun step to 031/032, and the literal `code-<id>`/`managed-v1/data` assertions to 040. |
| P1-4 | H§7.1.7, §7.2 and §7.3 execution are not represented: no six-operator graph run after update, no T118 graph, no remote run/failure text. | `docs/design/test-spec-desktop.md:67-69`, `:472`; `docs/coverage/HANDOVER-2026-12-09.md:137-228` | Add the post-upgrade T118 run and the remote 1–2 operator run (or record unreachable with raw SSH as §5.3 allows). |
| P1-5 | CF traceability map is wrong for CF-1..CF-12 and omits CF-13..CF-20. | `docs/design/test-spec-sandbox.md:599-610`, `:618-627` | Regenerate the map from the CF table; add CF-13..20 rows and the strict-build §18 row. |
| P1-6 | Evidence is not reproducible: no `command`/`expected`/`status` enum/hashes in desktop `case.json`; no redaction rule; mutating cases edit product state outside the §6.3 carve-out. | `docs/design/test-spec-desktop.md:480-492`, `:176-190`, `:209`, `:341`; `docs/coverage/HANDOVER-2026-12-10.md:39,44` | Add the missing fields and a snapshot/fault-injection rule; keep the installed tree read-only; redact credentials. |
| P1-7 | "Expected fail" is used as an acceptance value; the status grammar cannot distinguish red from pass. | `docs/design/test-spec-desktop.md:155`, `:190`, `:486` | Define `passed|failed|blocked|skipped` and require TC-022/043/082 to be `failed`/`blocked`, never `passed`. |

### P2 — documentation hygiene

| ID | Finding | Evidence | One-line fix |
|---|---|---|---|
| P2-1 | Spec metadata is stale: handover says 92 desktop + 90 sandbox + 17-row matrix; both specs have grown (desktop 541 lines, sandbox 680 lines, 107 sandbox case IDs). | `docs/coverage/HANDOVER-2026-12-10.md:29`; `docs/design/test-spec-desktop.md:1`; `docs/design/test-spec-sandbox.md:1` | Update counts or stop pinning counts in the handover. |
| P2-2 | Sandbox IDs 095–099 are unused, then jump to 100–112. | `docs/design/test-spec-sandbox.md:342-345` | Renumber 100–112 into 095–107 or document the reserved block. |
| P2-3 | Desktop spec says CF-n is design §20; the names are in §17. | `docs/design/test-spec-desktop.md:24` | Correct the cross-reference to §17. |
| P2-4 | Guard evidence does not cover F4–F6 although the spec treats them as release-blocking. | `docs/coverage/guard-release-2026-12-10.md:169`; `docs/design/test-spec-desktop.md:471` | Run TC-040/082/034/035 or record them explicitly as unrun in the release report. |
| P2-5 | The spec cites only `tests/test_archive_extraction.py:28-46`; the symlink assertions at `:58-94` are missed. | `docs/design/test-spec-sandbox.md:182`, `:631` | Cite the whole file and list all four contradicting tests. |

---

*This report is the only file written by the auditor. No product, test, fixture, registry, pool,
capsule, receipt or resource file was modified.*
