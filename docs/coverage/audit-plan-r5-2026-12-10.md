# Delivery-plan audit r5 — Operon 6.0.0

- Commit audited: `ae5bcf161d984e8204cc8d5621aefdec6d379883` ("Close r3/r4 audit findings and refresh protocol approval")
- Scope: M0–M2.5 plan for 6.0.0 (D15 default), design rev 2.4, five frozen protocols, both test specs, `AUDIT-CLOSURE`.
- Method: every citation below was read from `git show ae5bcf161:<path>`; the working tree was not used. The requested commit was clean at audit start. During the audit, uncommitted edits by other sessions appeared in `HANDOVER-2026-12-10.md` and `test-spec-sandbox.md`; they are outside this audit.
- Gate run: Windows Python 3.12 `scripts/check_protocol_status.py` → `PASS protocol status 2.4 (approved 2026-12-10 by owner)`, exit 0. Design `51c7aac02ad6…`; CAPSULE `831aecf99e56…`; RECEIPT `3759ad5244e9…`; SLOT `06007d45c0a4…`; REMOTE `95803df0b189…`; ASSET `d2d913b65565…`.

## 1. Verdict

**REJECT.** Two P0s remain. Several r4 P1s are also still open, and none of the owner-blocked items is recorded as an actual owner decision in the handover.

The r4 M1 gate finding is fixed. The problem has moved one milestone forward: the M2 gate was weakened to “partial” and no milestone after M1 owns the per-CF fixtures its gate names, so the M2 exit gate cannot be run as written.

## 2. P0 — release-chain blockers

### P0-1 M2 gate is weaker than design §19 and has no per-CF fixtures

- Design: M2 gate is `CF-1, CF-4 (local), CF-13` (`docs/design/sandbox-capsule.md:545-546`).
- Handover: M2 exit gate is `CF-1/13/4 partial; the five red rejection tests turn green; schema migration...` (`docs/coverage/HANDOVER-2026-12-10.md:98`).
- “partial” is not defined: it does not say which CF is partial, what subset is required, or what result makes the gate green. A gate with an undefined partial cannot be executed or failed. For CF-4 the design already says “local”; for CF-1/CF-13 the design says full, so the handover weakens both.
- The same row has only `builder fixture` (singular), not fixtures for CF-1, CF-4 and CF-13. `tests/fixtures/protocols/` is absent at this commit (`git cat-file -e ae5bcf161:tests/fixtures/protocols` fails). M1 owns its list (`HANDOVER:97`), but M2, M3, M4 and M5 gates name CFs without a fixture row:
  - M3 gate names CF-6/7/14/15/16/19; contents has no fixture (`HANDOVER:100`).
  - M4 gate names CF-20; contents has no fixture (`HANDOVER:101`).
  - M5 gate names CF-3/17; contents has no fixture (`HANDOVER:102`).
- Design’s rule is explicit: “each fixture is authored by the first milestone whose exit gate names that CF” (`docs/design/sandbox-capsule.md:495-497`). The handover violates that rule for every milestone after M1.

**Why it fails:** the M2 gate is the first 6.0.0 gate after M1; with no CF-1/13 fixture and an undefined “partial”, it cannot turn green and the release chain stops. The later gaps repeat the defect in 6.0.1.

**Test that closes it:** a machine-readable fixture/ownership check, e.g. `tests/fixtures/protocols/MANIFEST.json` mapping every CF to `{milestone, path, case_id}`; a unit test parses design §17 and handover §4.1 and fails if any CF named by a milestone gate is absent from that milestone row. For M2, the gate text must be exactly `CF-1, CF-4 (local), CF-13` unless the design is amended with a written subset.

### P0-2 Fixture contract is still split between design and spec

- Design: fixture root is `tests/fixtures/protocols/<CF-id>/`, with `capsules/`, `keys/`, `archives/`, `environments/`, `hosts/` as subdirectories (`docs/design/sandbox-capsule.md:495-497`).
- Sandbox spec: `tests/fixtures/protocols/` holds only vectors V1–V5 and golden digests; the corpora are separate top-level directories — `tests/fixtures/capsules/`, `tests/fixtures/keys/`, `tests/fixtures/archives/`, `tests/fixtures/environments/`, `tests/fixtures/hosts/` (`docs/design/test-spec-sandbox.md:521-528`).
- These are not the same tree. A test that follows the spec writes `tests/fixtures/keys/`; the design gate looks under `tests/fixtures/protocols/<CF-id>/keys/`. The r4 P0-2 was not fixed; it was restated in the design without changing the spec.
- The design also has a truncated sentence at `docs/design/sandbox-capsule.md:493`: “The M1 gate runs the” with no object. That makes the surrounding fixture paragraph ambiguous.

**Why it fails:** two independent fixture layouts means one of the plan documents is wrong, and the CF gate cannot be reproducible from the design alone.

**Test that closes it:** one fixture-manifest test that asserts every path referenced by the design and the spec is under one declared root (or a single documented root plus named exceptions); no `tests/fixtures/{capsules,keys,archives,environments,hosts}` outside it. Also fix the truncated sentence.

## 3. P1 — plan gaps that keep PASS closed

PASS requires zero P0 and every P1 fixed in this commit or explicitly blocked with a milestone gate plus an owner decision in the handover. The rows below are not fixed, and no owner decision is recorded; the M1–M5 milestone references are plans, not dispositions.

| ID | Location | Why it still fails | Test that closes it |
|---|---|---|---|
| P1-1 | `HANDOVER:121`, `HANDOVER:185-187` | M1-0 is stated as “M1’s blocking step” at `:121`, but the numbered new-session flow at `:185-187` goes from D15/tag confirmation straight to “按 §4.1 M1 → M2 → M2.5”. An operator following §10 starts M1 without running the gate. It is also only in the M1 exit gate (`:97`), not a pre-code step. | Add step 2b: run `check_protocol_status.py`; on FAIL stop; record the PASS hash in the M1 start evidence. A doc test greps §10 for the M1-0 command before the M1 sequence. |
| P1-2 | `AUDIT-CLOSURE:136-148` | The new r3/r4 section is a report summary, not a per-ID ledger. It lists e.g. “M1 gate CF-5/19” and “handover hashes stale” as remaining even though both are fixed at this commit; it has no state, evidence commit, or test ID per finding. `:143-146` cannot be used to close anything. | One row per r3/r4 P0/P1 with `state`, `evidence` (commit + line), `owner`, `milestone/gate`, `test_id`; a ledger checker fails on a duplicate or missing ID. |
| P1-3 | `HANDOVER:29`, `:57`, `:145`, `:186`; `AUDIT-CLOSURE:123-124` | D15 scope and the release tag are still OWNER, not decisions. `:29` says D15 needs a signature; `:57` says 6.0.0 uses “owner 选定的新标签”; `:145` says D15 needs an owner approval record before work starts; `:186` says “confirm” both. The old `v6.0.0` is correctly declared void/immovable, so the doc no longer assumes it is unused — but no chosen tag or signed D15 exists. | Owner-signed decision rows in `HANDOVER`/`AUDIT-CLOSURE` with the tag name and D15 scope; `scripts/verify_published_assets.py --tag <chosen-tag>` must resolve that tag. |
| P1-4 | `docs/design/test-spec-sandbox.md:679,683,685,692-694` | §8.1 still says “CF-1..CF-12 have names only”, “No protocol fixtures”, and “Design document is being edited … 633 lines”; §8.2 says CF-1..12 are used “by name only”. The protocols are frozen at 2.4 (`:675`), design §17 now defines CF-1..CF-22 with error codes, and the fixture directory is planned. The stale narrative contradicts the frozen design. | Rewrite §8.1/§8.2 against 2.4; a grep test rejects “being edited”, “names only” and “No protocol fixtures” in the spec. |
| P1-5 | `HANDOVER:100`, `HANDOVER:197`; `scripts/package_release.py:147` | No work package packages `slots/` into the app payload or copies it in the installer. M3 says “slot builder + `sdk/` release artifacts” but not payload/installer; `package_release.py` packages only `src`, `operon`, `operon_sdk`. Separately `:197` says slots/assets uninstall must be fixed “M2.5 前”, while slots are an M3 deliverable — the fix is scheduled before the artifact exists. | Add an M3 packaging task (payload `slots/<abi>/<ver>/`, installer copy, uninstall `RemoveRootExceptWorkspace` handling) and a test that builds the payload, installs, asserts the slot is present/loadable, then uninstalls and asserts the declared keep/remove behavior. Move the slot-uninstall half to M3. |
| P1-6 | `HANDOVER:97`; `scripts/check_version_consistency.py:53-61`; `tests/test_version_consistency.py` absent | Handover says version consistency covers protocol values, the slot set and N/N-1; the script still checks only pyproject, frontend package, desktop csproj, installer csproj and optional manifest. The named test file does not exist at this commit. | Add `tests/test_version_consistency.py` with five protocol values, slot set and N/N-1 cases; make the M1 exit gate run the script and the test. |
| P1-7 | `HANDOVER:48`, `HANDOVER:97`; `pyproject.toml:12` | D9 requires `cryptography` in runtime dependencies and constraints, and M1 claims keyring/floor, but `pyproject.toml` dependencies have no `cryptography`; there is no key ceremony, offline custody, rotation/revocation drill, or test-key/production-key separation. M1’s CF-2/18/21 cannot be run with production keys as written. | Add the dependency/constraints, `assets/keys.json` + `assets/floor.json` test fixtures, a two-key rotation + revoked-key test, and a signing runbook; assert a clean install can import the verifier. |
| P1-8 | `HANDOVER:138-142`; `.github/workflows/release-gate.yml:45-50`; `scripts/release_gate.py` | The release checklist requires `check_version_consistency`, `check_protocol_status`, F1–F3/F5 and both guards, but the workflow runs only `release_gate.py`; `release_gate.py` has no protocol/version/keyring/floor checks. A 6.0.0 tag can pass the workflow while the plan’s own gates are red. | Extend `release_gate.py` to invoke the protocol/version checks and read the F-case evidence; add a negative test where one check is red and the gate must fail. |
| P1-9 | `docs/design/test-spec-desktop.md:23-24,165` | F4/F6 content is now correct (`:173-176`, `:192`, `:486`, `:499-510`), but the document still defines `H§n.m` and F1–F6 against `HANDOVER-2026-12-09.md` §7.5 and says the table is “reproduced verbatim”; the table has since been changed (F4 remote, D-4 force). Every H§ traceability token points at the old handover. | Repoint to `HANDOVER-2026-12-10.md` §7.5 and update the H§ tokens; a link/ref test fails on `2026-12-09`. |
| P1-10 | `HANDOVER:101`; `docs/design/sandbox-capsule.md:564-566` | M4 combines capability registry, parity test and UI in one package with no ordering; the registry is not required to land/parity-pass before the UI consumes it. | Split M4a (`capabilities/index.json` + schema + four adapters + parity) and M4b (UI), or add an M4 exit assertion that parity passes before UI entry is enabled. |
| P1-11 | `HANDOVER:97-101`, `AUDIT-CLOSURE:138-139` | The 6.0.0 estimates total 28–40 working days (M1 10–14, M2 8–12, M2.5 10–14), before four audits, two guard re-runs, installer/payload re-cut and release verification. No calendar, parallelization, audit reserve, or release buffer is stated; D15 is still unsigned. | Dated critical path with M1→M2→M2.5 dependencies, named parallel installer work, reserved audit/guard/release days, and the D15 signature as a start condition. |
| P1-12 | `AUDIT-CLOSURE:32,36,38,39` | PLANNED rows still lack test IDs: P0-06 names fixtures but no cases; P0-10 names M3 slot builder but no packaging test; P0-12/13 are milestone labels without a closing test. The re-audit rule (`:129-130`) requires milestone + owner + gate + test. | Add exact case IDs (existing or `new:TC-…`) to each PLANNED row; a ledger test fails on an empty test column. |

## 4. r4 finding status

| r4 finding | Status at `ae5bcf161` | Evidence |
|---|---|---|
| P0-1 M1 gate not design gate | **FIXED** | `HANDOVER:97` now requires CF-2/5/8/9/10/11/12/18/19(asset)/21/22; design `:539-542` matches. |
| P0-2 fixture contract split | **OPEN — P0-2** | Design `:495-497` root/subdirs vs spec `:521-528` top-level dirs. |
| P0-3 F4/F6 double mapping | **FIXED (content)** | `test-spec-desktop.md:173-176` F4=remote 6.1.0, D-4=force; `:192` TC-040=D-4; `:486` nightly F1,F2,F3,F5; `:499-510` F1–F3/F5 6.0.0, F4/F6 6.1.0; design `:553-555`; handover `:54`. |
| P1-1 closure r3 section | **OPEN — P1-2** | `AUDIT-CLOSURE:136-148` is a summary, not per-ID; stale entries. |
| P1-2 tag OWNER | **OPEN — P1-3** | `HANDOVER:57,145,186`; `AUDIT-CLOSURE:124`; no chosen tag. |
| P1-3 M1-0 blocking | **OPEN — P1-1** | `HANDOVER:121` states it; `:185-187` flow omits it. |
| P1-4 snapshot hashes | **FIXED** | `HANDOVER:11-15` hashes match gate (design `51c7aac`, CAPSULE `831aecf`, SLOT `06007d45`, etc.). |
| P1-5 sandbox §8.1 | **OPEN — P1-4** | `test-spec-sandbox.md:679,683,685,692-694` still stale. |
| P1-6 slot packaging task | **OPEN — P1-5** | `HANDOVER:100`; `package_release.py:147`; no installer slot handling. |
| P1-7 version consistency | **OPEN — P1-6** | `HANDOVER:97`; `check_version_consistency.py:53-61`; test absent. |
| P1-8 signing key management | **OPEN — P1-7** | `HANDOVER:48,97`; `pyproject.toml:12`; no key ceremony/rotation test. |
| P1-9 release guard | **OPEN — P1-8** | workflow `:45-50`; `release_gate.py` has no protocol/version checks. |
| P1-10 doc structure | **PARTIAL / P2** | Orphan line fixed; duplicate headings remain at `HANDOVER:107-108,123-124,133-134,147-148,168-169`; English-only rule still violated by the Chinese sections. |
| P1-11 old F1–F6 reference | **OPEN — P1-9** | `test-spec-desktop.md:23-24,165` still cite `HANDOVER-2026-12-09.md`. |
| P1-12 scope/timeline | **OPEN — P1-3/P1-11** | D15 unsigned `HANDOVER:29`; 28–40 days with no buffer. |
| P1-13 registry ordering | **OPEN — P1-10** | `HANDOVER:101`; design `:564-566`. |
| P1-14 PLANNED test IDs | **OPEN — P1-12** | `AUDIT-CLOSURE:32,36,38,39`. |

## 5. Fixed and verified

- Protocol freeze: gate PASS, six hashes match `freeze.json`; no PLANNED rows in `PROTOCOL-STATUS`; approval record present.
- M1 gate now matches design §19, including CF-5 and CF-19 asset half.
- Snapshot identity matches the gate; the r4 stale-hash defect is fixed.
- F4/F6 content is consistently 6.1.0 across design, handover and desktop spec; nightly is F1/F2/F3/F5.
- Workspace migration is named in M2.5 with backup/marker/retry/rollback, resolver test and TC-DSK-072; no longer M1.
- Interpreter pools are named as “from manifests, no uv, no network install” in M1; CF-22 is in the M1 gate.
- Slot packaging is not in 6.0.0 by design (6.0.1 M3), so its absence is not a 6.0.0 code blocker; the missing packaging task remains P1-5.

## 6. Acceptance gate for the next re-audit

1. P0-1: M2 gate text equals the design or has an explicit, enumerated subset; every CF named by M2–M5 has a fixture path and case ID in its own milestone row.
2. P0-2: one fixture root; the design and spec reference the same paths; no top-level `tests/fixtures/{capsules,keys,archives,environments,hosts}`.
3. P1-1: M1-0 is step 2b in `HANDOVER §10` before M1, with a recorded PASS hash.
4. P1-2: r3/r4 ledger is per-ID, current, and each row has a closing test.
5. P1-3: D15 and tag decisions are owner-signed in the handover/closure.
6. P1-4: sandbox §8.1/§8.2 has no stale “draft/names only/being edited” statements.
7. P1-5: M3 packaging/payload/installer/uninstall task + install test; slot-uninstall fix moved to M3.
8. P1-6: `tests/test_version_consistency.py` exists and is in the M1 exit gate.
9. P1-7: `cryptography` runtime dependency, keys/floor fixtures, rotation/revocation test.
10. P1-8: release workflow runs protocol/version/F checks and has a negative test.
11. P1-9: desktop spec points at `HANDOVER-2026-12-10.md`, not `2026-12-09`.
12. P1-10–P1-12: M4 ordering, dated schedule/buffer, per-row test IDs.

If the next commit fixes P0-1, P0-2 and the open P1s above, the plan can move to PASS; the protocol gate itself is already green.
