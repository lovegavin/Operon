# Code audit r5 — commit `ae5bcf161` (2026-12-10)

**Verdict: REJECT.** No P0 is open. One P1 remains open: the audit-closure ledger
still assigns F4/F6 to 6.0.1, contradicting the corrected D15 and the release gate.
All earlier code P0/P1 items are either red-by-design behind a named milestone gate
or correctly scheduled; the workspace resolver and uninstall ordering are still
unimplemented by design.

## Scope and snapshot

- Audited `ae5bcf161d984e8204cc8d5621aefdec6d379883` ("Close r3/r4 audit findings
  and refresh protocol approval"). It changes docs/protocols only; `installer/`,
  `operon/` and `tests/` are byte-identical to `6bf34dfd8` (`git diff --stat
  ae5bcf161..HEAD -- installer operon tests` is empty).
- The tree was clean when the request was sent, but HEAD advanced during the audit:
  `8c4fc6190` (handover cross-reference), `a21fe45e2` (handover/sandbox polish),
  `f1c1f5cf8` (closure renumber). All three touch docs only. Findings are stated
  against `ae5b`; post-request fixes are marked. The P1 below is still present at
  `f1c1f5cf8`.
- Unrelated untracked reports (`audit-doc-r5`, `audit-plan-r5`) belong to other
  agents; this audit did not touch them. Only this file was written; no commits.

## r4 findings

| r4 item | Status | Evidence |
| --- | --- | --- |
| P1-1 stale CAPSULE/ASSET hashes | **FIXED** | `HANDOVER:11-14` now matches `freeze.json`/`APPROVAL-2.4.json`; gate prints PASS |
| P1-2 sandbox count 104 vs 106 | **FIXED** | 90 unpiped + 17 piped = 107 rows; `HANDOVER:128`, `AUDIT-CLOSURE:18,64,90` all say 107 |
| P1-3 F4/F6 6.0.1 vs 6.1.0 | **OPEN** | `AUDIT-CLOSURE:104` still says 6.0.1; every other gate source says 6.1.0 |
| P2-1 dangling duplicate / duplicate headings | **PARTIAL** | dangling line fixed by `ae5b`; duplicate `## 5` and `### 4.2` fixed only by `a21fe` |
| P2-2 "two red stable-root tests" wording | **OPEN** | `HANDOVER:118`; the outside-rejection test is green |

## P1 (open)

### P1-1 Release gate mapping contradicts the ledger — F4/F6

- `docs/coverage/AUDIT-CLOSURE-2026-12-10.md:104` (P0-4 row, marked FIXED):
  "desktop §5.3: 6.0.0 needs F1–F3 + F5; **F4/F6 are 6.0.1** and recorded red".
- Contradicted by `docs/coverage/HANDOVER-2026-12-10.md:54` (D15: "F4/F6 是 6.1.0
  的门"), `HANDOVER:101`, `HANDOVER:140`, `docs/design/sandbox-capsule.md:629`,
  `docs/design/test-spec-desktop.md:499`, and the same ledger at
  `AUDIT-CLOSURE-2026-12-10.md:38` ("F4=remote execution, F6=stock-5.12.67 upgrade
  (both 6.1.0)").
- Release impact: a release owner reading the closure ledger schedules F4/F6 one
  release early. The gate itself is correct; the evidence ledger is not.
- Minimal closure: change `6.0.1` to `6.1.0` at `:104`. Minimal guard: add to
  `scripts/check_protocol_status.py` a fail-if-present check for `F4/F6` within the
  same line as `6.0.1` in `AUDIT-CLOSURE`, then rerun the gate (`PASS` required).

## P2 (open, none release-blocking)

1. `HANDOVER:118` says the two red stable-root tests are "resolver default sibling
   + outside rejection". The outside-rejection test is green
   (`tests/test_stable_roots.py:111-123` passes); the red tests are `:83` (default
   sibling) and `:95` (recorded sibling raises `ValueError`). `HANDOVER:22-23`
   already states the correct split. Fix the wording; no test needed.
2. `HANDOVER:181` lists four reports ending in `audit-test-r3`, but
   `docs/coverage/audit-test-r4-2026-12-10.md` exists in `ae5b` (`git ls-tree`).
   Fix the list; no test needed.
3. `docs/design/sandbox-capsule.md:493-497` is a broken insertion: "The M1 gate
   runs the" ends in mid-sentence, then the fixture-root paragraph starts, then
   "CF subset listed by the milestone table..." resumes the old sentence. Fix by
   merging into one paragraph; no test needed.
4. `docs/design/protocols/APPROVAL-2.4.json` has `recorded_at`
   `2026-12-10T05:05:00+08:00`, later than the commit time
   `2026-12-10 04:25:25 +0800`, and its `content_revision_note` says "editorial
   wording only in design 17/19/22" although the same commit changes design §3.4
   (segment recompute), §8.3 (fixture root/ownership) and D15. Fix the timestamp
   and describe the semantic edits; no test needed.
5. `docs/design/test-spec-desktop.md:361` (TC-DSK-210) carries the same
   `network.proxy` traceability parenthetical twice. Deduplicate; no test needed.
6. Uninstall ordering is scheduled (`HANDOVER:99`) but has no exit-gate test. The
   code still runs `CleanVersion` at `installer/InstallEngine.cs:796` before
   `MigrateEnvironments` at `:818`, so a failed migration still claims preservation
   after version trees were already cleaned. Add to the M2.5 gate a check that
   `MigrateEnvironments(` precedes `CleanVersion(` (source-order guard until an
   installer integration test exists), or make uninstall transactional.

## Earlier P0/P1 items

- **Workspace resolver P0 — scheduled correctly.** `installer/InstallEngine.cs:468`
  still writes `workspace = "data/workspace"`; `operon/installation.py:317-318`
  still raises the must-be-inside error. The M2.5 row names both sides and the
  line (`HANDOVER:99`), TC-DSK-072 (`test-spec-desktop.md:222`) now expects the
  recorded sibling after M2.5 and records the current `ValueError` as the red
  evidence, and `tests/test_stable_roots.py:95` is red. Gate includes TC-DSK-072
  and the sibling test.
- **Uninstall ordering — scheduled, gate gap.** See P2-6; code is still wrong by
  design, and `HANDOVER:99` names `:818` before `:796`.
- **F5 route — scheduled.** `operon/control_api.py` has only GET
  `/api/v1/libraries` (`:265`), POST `/install` (`:271`) and DELETE `/{name}`
  (`:282`); `POST /api/v1/libraries/restore` is absent, so the path matches the
  DELETE template and returns 405. M2.5 contract + "F5 green" gate cover it.
- **Archive rejection — red by design.** Five tests at
  `tests/test_archive_extraction.py:54,60,66,72,78` fail with `path_escape` /
  link-materialization instead of `capsule_path_rejected`, as the M2 gate requires.
- **Stable roots — red by design.** `tests/test_stable_roots.py:83,95` fail;
  `:111` (outside rejection) passes; `:126` is skipped on Windows.

## Checks requested

1. M2.5 row states the workspace P0 with installer + Python refs and `:317-318`:
   **yes** (`HANDOVER:99`).
2. Exit gate = TC-DSK-072 + sibling red test + F1/F2/F3/F5 + F2b + guards:
   **yes** (`HANDOVER:99`).
3. TC-DSK-072 expects sibling acceptance and the red test exists: **yes**
   (`test-spec-desktop.md:222`; `tests/test_stable_roots.py:83,95`).
4. F4/F6 recorded red for 6.0.0 and only 6.1.0 gates: **partial** — handover,
   design and test spec agree, but `AUDIT-CLOSURE:104` says 6.0.1 (P1-1).
5. Handover §5/§6 no longer say F1–F6 all green at 6.0.0: **yes**
   (`HANDOVER:101,140`).
6. No document claims the five archive tests or stable_roots are green: **yes**,
   except `HANDOVER:118` mislabels one green guard as red (P2-1).

## Test and gate evidence

- `python -m pytest tests/test_stable_roots.py tests/test_archive_extraction.py -q`
  → `7 failed, 6 passed, 1 skipped`, exit 1: five archive failures (wrong error
  code), two stable-root failures (default sibling; recorded sibling raises).
- `python scripts/check_protocol_status.py` → all six hashes `ok`, then
  `PASS protocol status 2.4 (approved 2026-12-10 by owner)`, exit 0.
- Commit scope: `git diff --stat ae5bcf161..f1c1f5cf8` touches only
  `AUDIT-CLOSURE`, `HANDOVER`, `test-spec-sandbox`; no code or test changes.
