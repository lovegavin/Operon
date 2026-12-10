# Plan audit round 2 — Operon 6.0.0

- Commit: `f33d652a910d4ca985c32d474594d704719adbc7`
- Date: 2026-12-10
- Scope: M0–M5 delivery plan for 6.0.0; 6.0.0 = M0 + M1 + M2 + M2.5 (D15 default)
- Verdict: **REJECT**
- Report only: no other files edited, no commits made.

The round-1 structural fixes are real: the single capsule plan format, removal of
`.sha/`, asset-store naming, the 22-row CF table, the transfer arithmetic, and the
6.0.0 / 6.0.1 split are now written into the design and addressed by the handover.
The protocol gate also passes on the five frozen files and the design hash.

The plan is still rejected for six reasons: the tag policy is unresolved and the
documents disagree; the receipt contract still contradicts the frozen protocol; the
M2.5 gate cites tests that assert the pre-migration behaviour; F1–F6 are mapped to
different milestones in different documents; slot packaging and the capsule builder
are ordered inconsistently; and the freeze gate only compares hashes, so it cannot
detect the semantic contradictions it is supposed to prevent.

## What I ran / read

- `python3 scripts/check_protocol_status.py` — exit 9009, Windows Store `python3`
  stub. Re-ran with the installed Windows Python 3.12:
  `python.exe scripts/check_protocol_status.py` ->
  `PASS protocol status 2.4`, exit 0.
- Hashes reported by the gate: design `e7274be8931f`, CAPSULE `261cf19d9413`,
  RECEIPT `3759ad5244e9`, SLOT `9846b0870e2d`, REMOTE `95803df0b189`,
  ASSET `3ed218988f19`.
- `git for-each-ref refs/tags/v6.0.0` -> object `7488644948a252bbf4c3ffb4dafc3bddfdf6ce2f`
  ("Operon Studio 6.0.0"). The local tag still exists.
- Read the handover, audit closure, design 2.4, five protocols, PROTOCOL-STATUS,
  freeze.json, both test specifications, `scripts/check_protocol_status.py`,
  `scripts/package_release.py`, `scripts/release_gate.py`, and the installer and
  `operon/installation.py` anchors cited below.

## Focused answers

| Question | Answer |
| --- | --- |
| Plan split fixed? | Yes. Design 2.4, CAPSULE, handover and tests use `manifest.json` + `graph.json`; `sandbox.json` is gone from 6.0.0. |
| `.sha/` fixed? | Yes in the normative docs. Design §19 and §12 no longer require it; CAPSULE §3 abolishes it. |
| Receipt contract fixed? | **No.** Design §7.2 still specifies run-level events and step-id form that RECEIPT-STATE-v1 §3.1/§4 do not define. See P0-2. |
| Asset naming fixed? | Yes. ASSET-MANIFEST-v1 and design §10/§14 use `Operon-assets/`, `/api/v1/assets`, `operon_assets_*`; `/api/pool` remains the compute scheduler. |
| Freeze complete? | **Set yes, semantics no.** The gate's six hashes match; no PLANNED row exists in PROTOCOL-STATUS. The gate does not inspect content, and the design still contradicts two protocols. See P1-1. |
| Tag policy recorded? | **No owner decision.** AUDIT-CLOSURE marks P0-08 `OWNER`; the handover and design still assume `v6.0.0` is usable, and D18 itself is contradictory. See P0-1. |
| Interpreter pool without uv? | Named in M1, but not testable as written: `acquisition.py` still uses `uv`, `cryptography` is not a runtime dependency, and no test asserts a fake `uv`/network path fails. See P1-3. |
| Slot packaging? | **Contradictory.** Design §19 puts `build_sdk_slice.py` and slot packaging in M1; design §19 M3 and handover M3 put the slot builder and SDK artifacts in M3; the payload builder and installer have no slots. See P0-5. |
| Workspace migration? | Named M2.5 with backup/marker/retry/rollback, but the gate test still asserts the old `ValueError`, and the layout cases still assert workspace under the stable root. See P0-3. |
| F1–F6 mapped? | **No single mapping.** Handover/design: F1/F2/F3/F5 M2.5, F4/F6 6.0.1. Desktop spec: full F1–F6 blocks 6.0.0, with F4 desktop and F5 M2.5. See P0-4. |
| M1-0 blocks M1 code start? | **No.** Handover §10 step 3 starts M1 and folds M1-0 into the M1 exit gate; design says the gate runs before implementation. See P1-2. |
| Scope vs timeline realistic? | Scope is fixed, schedule is not. M1 10–14 d + M2 8–12 d + M2.5 10–14 d is 28–40 working days for the 6.0.0 gate, with M2.5 carrying eight release-critical items. See P1-12. |

## P0 — must fix before implementation or tagging

### P0-1 — Tag policy is unresolved; the documents disagree and `v6.0.0` is already used

**Evidence:**
- `docs/coverage/HANDOVER-2026-12-10.md:54` — D18: “release tags are never moved;
  a bad build gets a new patch tag”.
- `docs/design/sandbox-capsule.md:627-629` — D18: “`v6.0.0` was moved three times
  before this revision. A final move is allowed only once at publish … after that,
  tags are immutable.”
- `docs/coverage/AUDIT-CLOSURE-2026-12-10.md:46` — P0-08 is only `OWNER`:
  “owner to pick the release tag”; the old assets are declared void there, nowhere
  in the handover.
- `docs/coverage/HANDOVER-2026-12-10.md:184` — next step 5 still says “tag 6.0.0
  with D18”, while a local tag `refs/tags/v6.0.0` -> `748864494…` exists.

**Why P0:** the release identity is not decided. “Never move”, “move once”, and
“owner picks a new tag” cannot all govern the same tag; a 6.0.0 build can be
published under an object that guard-release already flagged as moved.

**Fix:** record one owner-signed decision in the handover (keep 6.0.0 and move it
once at publish, with release-note acknowledgement, or cut 6.0.1); declare the old
tag and assets void in the handover; make design D18 and handover D18 one sentence;
replace §10:5 with the chosen tag.

### P0-2 — Receipt contract still contradicts the frozen protocol

**Evidence:**
- `docs/design/sandbox-capsule.md:219-222` defines run-level events as
  `capsule.initialized`, `run.queued`, `run.started`, `run.interrupted`,
  `run.resumed`, `run.cancelling`, `run.cancelled`, `run.failed`, `run.completed`,
  `capsule.returned`, `capsule.quarantined`, `capsule.repaired`, `capsule.pruned`,
  with `step_id:""`.
- `docs/design/sandbox-capsule.md:228` defines the anchor CAS tuple as
  `(state, epoch, head_seq, head_sha256)`.
- `docs/design/protocols/RECEIPT-STATE-v1.md:47-55` defines only
  `run_started`, `run_completed`, `run_failed`, `run_cancelled`,
  `run_superseded`, with `step_id: null`.
- `docs/design/protocols/RECEIPT-STATE-v1.md:68-69` defines the CAS as
  `epoch` + `head_seq` only.
- `docs/coverage/HANDOVER-2026-12-10.md:71` mixes the two vocabularies:
  `effect.begin/committed` (design) alongside `run_started/...` (protocol).
- `docs/design/sandbox-capsule.md:239` uses `effect.begin` while the protocol and
  CF-15 use `effect_begin`.

**Why P0:** the audit closure marks P0-03 “FIXED”, but a receipt implementation
built from design §7.2 emits event names the protocol does not define and uses a
different CAS tuple. The freeze gate cannot see this because it checks only hashes
(see P1-1).

**Fix:** make design §7.2 and handover §3 quote RECEIPT-STATE-v1 §3.1/§4 verbatim
(`run_started|run_completed|run_failed|run_cancelled|run_superseded`,
`step_id:null`, `effect_begin|effect_committed`, CAS `epoch+head_seq`); add a
semantic assertion to the M1-0 gate for the run-event set and effect names.

### P0-3 — The M2.5 gate cites tests that assert the pre-migration behaviour

**Evidence:**
- `docs/coverage/HANDOVER-2026-12-10.md:96` — M2.5 exit gate is
  “TC-DSK-072; F1/F2/F3/F5 green; F2b on stock 5.12.67 non-destructive”.
- `docs/design/sandbox-capsule.md:543` — same gate.
- `docs/design/test-spec-desktop.md:219` — TC-DSK-072 expects
  `ValueError("Installation workspace must be inside the installation root; rerun
  Operon Setup.")`, i.e. the exact behaviour M2.5 removes.
- `docs/design/test-spec-desktop.md:157` — TC-DSK-022 (stock 5.12.67 upgrade) is
  still “currently expected to fail”.
- `docs/design/test-spec-desktop.md:217` — TC-DSK-070 asserts workspace under
  `<STABLE_ROOT>/{library,environments,workspace,...}`; line 220 (TC-DSK-073)
  asserts the same old stable-root layout.
- No case asserts the M2.5 migration marker, backup, retry, or rollback.

**Why P0:** the only named M2.5 gate test asserts that the migration has not
happened. TC-022 asserts that the stock upgrade still fails. Passing the gate is
therefore compatible with shipping the old layout and the old upgrade failure; the
new behaviour has no acceptance case.

**Fix:** rewrite TC-DSK-072 to create a receipt with a sibling workspace, resolve
it, assert no exception and the marker/backup fields; add a kill/retry/rollback
case; change TC-022 to expect a non-destructive 5.12.67 upgrade; move TC-070/073
paths to the sibling layout; add F1/F2/F3 assertions for the migrated workspace.

### P0-4 — F1–F6 are mapped to different milestones in different documents

**Evidence:**
- `docs/coverage/HANDOVER-2026-12-10.md:94-99` — M2.5: F1/F2/F3/F5; M3/M4/M5
  (6.0.1): F4/F6.
- `docs/design/sandbox-capsule.md:546-548` — same split: “F1 … F5. F4 remote
  execution and F6 are 6.0.1 gates”.
- `docs/design/test-spec-desktop.md:489` — release-blocking requires “Full F1–F6
  on E-WIN11” before tagging 6.0.0.
- `docs/design/test-spec-desktop.md:496-499` — scope notes say “for 6.0.0, F4 is
  the desktop force-reinstall”, and “F5 requires … M2.5”.
- F6 cases are local (`TC-DSK-034/035`), so there is no technical reason to defer
  F6 to 6.0.1.

**Why P0:** the 6.0.0 release gate is simultaneously “F1–F6” and “F1/F2/F3/F5”.
A release manager cannot tell whether F6 blocks 6.0.0; F4 is both a 6.0.0 desktop
gate and a 6.0.1 remote gate.

**Fix:** publish one table by case: F4 desktop = 6.0.0, F4 remote = 6.0.1; F6 =
6.0.0 (local); F1/F2/F3/F5 = 6.0.0 M2.5; update desktop §5.3 and the handover/design
gate rows to match.

### P0-5 — Slot packaging and the capsule builder are ordered inconsistently

**Evidence:**
- `docs/design/sandbox-capsule.md:534-535` — M1 gate says
  “`scripts/build_sdk_slice.py` and slot packaging land here”.
- `docs/design/sandbox-capsule.md:552-554` — M3 says “`slot_main.py`,
  `operon_slot/`, slot manifest … SDK slice consumed read-only”.
- `docs/coverage/HANDOVER-2026-12-10.md:94` — M1 does not include slot packaging;
  `:97` — M3 includes the “slot builder + `sdk/` release artifacts”.
- `scripts/package_release.py:147` — payload is `['src', 'operon', 'operon_sdk']`
  only; no `slots/` directory.
- No `slot` string exists in the installer source; `scripts/build_sdk_slice.py`,
  `operon/version.py`, `operon_slot/` and `slots/` are absent.
- M2 (capsule builder) precedes M3 (slot/SDK), but the capsule manifest records
  `required_sdk_sha256` and the slot is the only thing that can validate it.

**Why P0:** 6.0.0 scope includes M2, so 6.0.0 is planned to build capsules whose
SDK hash cannot be validated and whose slot does not exist. Either the design’s M1
sentence is right (and 6.0.0 silently includes M3 work), or the handover is right
(and 6.0.0 ships an un-runnable capsule).

**Fix:** assign slot packaging to exactly one milestone. If 6.0.0 needs runnable
capsules, move the SDK slice + slot packaging into M1/M2 before the builder and add
`slots/` to the payload and installer; if not, delete design §19 line 535, state
that 6.0.0 capsules are build-only, and move slot packaging to M3.

### P0-6 — M2.5 is a release gate with no acceptance path for its own scope

**Evidence:** `docs/coverage/HANDOVER-2026-12-10.md:96` puts all of the following
into one 10–14 day package: workspace resolver (installer + `installation.py`),
migration backup/marker/retry/rollback, uninstall ordering, F5
`POST /api/v1/libraries/restore`, stock 5.12.67 upgrade repair, single-instance
behaviour, docs and release notes. The only named test is TC-DSK-072, which
currently asserts the old behaviour (P0-3). `POST /api/v1/libraries/restore`
returns 405 and the route is absent from `src/`/`operon/`.

**Why P0:** this is the 6.0.0 release gate; its scope is eight independent
failure domains, and none of the new behaviours has a passing acceptance case in
the current test specification. The 10–14 day estimate cannot be checked against
the gate because the gate is not executable.

**Fix:** split M2.5 into M2.5a (resolver + workspace migration + rollback) and
M2.5b (F5 restore + stock upgrade + uninstall/pinned), each with its own gate;
add the missing cases before implementation.

## P1 — fix before the named milestone

### P1-1 — The M1-0 gate verifies hashes, not the contract it froze

`scripts/check_protocol_status.py:38-54` checks only the design header revision,
the “frozen at 2.4” string, one status row, and file hashes. It passes while
design §7.2 contradicts RECEIPT §3.1 (P0-2) and design §13 contradicts REMOTE §3
(P1-5). **Fix:** add a small semantic check for the run-event set, effect names,
CAS tuple and transfer thresholds, or add a protocol-to-design lint to M1-0; keep
the hash check.

### P1-2 — M1-0 does not actually block the M1 code start

`docs/coverage/HANDOVER-2026-12-10.md:182` says “start M1; gate = … M1-0 PASS”;
`docs/design/sandbox-capsule.md:518-520` says the gate runs before implementation
and drift stops M1. The handover flow makes M1-0 an exit item, not a precondition.
**Fix:** insert “step 2a: run M1-0; no M1 branch until PASS” before step 3, and
re-run it at the M1 exit.

### P1-3 — Interpreter-pool no-uv is named but not enforceable or tested

`docs/design/sandbox-capsule.md:529-531` and
`docs/coverage/HANDOVER-2026-12-10.md:94` require interpreters from signed
manifests with no `uv`; `operon/environment_store/acquisition.py:51-73` currently
runs `uv python install`/`uv python find` with no signature check.
`cryptography` is only in `constraints-py311-windows.txt:15` and
`constraints-py312-windows.txt:14`, not in `pyproject.toml`. CF-22 is only
“planned” (`docs/design/test-spec-sandbox.md:639`). **Fix:** add the M1 adapter
that verifies the signed entry and sha256, add a no-`uv`, no-network test that
fails if `uv` is invoked, and make `cryptography` a runtime dependency.

### P1-4 — Signing key management is not a deliverable

There is no `assets/keys.json`, no `floor.json`, no key-generation/offline-custody
ceremony, no signing script, and no rotation/revocation runbook. ASSET-MANIFEST-v1
§2 and design §10 assume a keyring; M1 gate CF-2/CF-21 cannot pass with production
keys. **Fix:** add a key ceremony + signing script + `assets/keys.json` and
`floor.json` + rotation/revocation tests to M1, and define who holds the private
key offline.

### P1-5 — Design transfer thresholds contradict the remote protocol

`docs/design/sandbox-capsule.md:372-374` says single stream when `size < 8 MiB` or
RTT > 200 ms; `docs/design/protocols/REMOTE-CAPSULE-v1.md:43` and
`docs/coverage/HANDOVER-2026-12-10.md:73-74` say `32 MiB` / `300 ms`. This is
frozen-protocol-vs-design drift, caught by nothing. **Fix:** change design §13 to
32 MiB/300 ms and add both thresholds to the semantic gate.

### P1-6 — Release guard does not enforce the plan’s own gate

`scripts/release_gate.py:112-312` runs published-asset verification, install,
health, libraries, environment prepare/ready, and one workflow. It does not run
`check_protocol_status.py`, `check_version_consistency.py`, signature/keyring
checks, or F1/F2/F3/F5. `.github/workflows/release-gate.yml` invokes only
`release_gate.py`. The handover §6 says a 6.0.0 tag requires those checks.
**Fix:** extend `release_gate.py` with protocol-freeze, version-consistency,
signing/floor, and F-gate steps; make the workflow fail on any missing check.

### P1-7 — Package payload and installer have no slot story

`scripts/package_release.py:147` ships only `src/`, `operon/`, `operon_sdk/`
(and `library/seed`); no installer source contains a `slot` reference. If
6.0.0 ships slots (design M1), the payload is incomplete; if slots are 6.0.1,
design §19 line 535 is wrong. **Fix:** decide with P0-5, then add `slots/` to the
payload, installer copy/validation, and a payload test that asserts the slot
manifest and SDK hash.

### P1-8 — D5 quotas are still open while M1 gate CF-12 depends on them

`docs/design/sandbox-capsule.md:585-629` lists D5 as open with a proposed
50/60 GB workspace, 200 GB global, keep 20; M1 gate includes CF-12 quota
exhaustion. `docs/coverage/HANDOVER-2026-12-10.md:94` says “per D5” but does not
freeze the numbers. **Fix:** owner-sign D5 in M1 and add the exact quota/ENOSPC
cases (SBX-085..087 already target them).

### P1-9 — Capability registry is missing from the M2.5 scope

`docs/design/sandbox-capsule.md:542` puts capability-registry entries for assets
and restore in M2.5; `docs/coverage/HANDOVER-2026-12-10.md:96` omits them, and
M4 is the first handover milestone that names the registry/parity test. Without
M2.5 entries, the M4 UI cannot bind to a stable capability surface. **Fix:** add
`capabilities/index.json` + schema entries for assets/restore to M2.5 with a
parity smoke test, then expand in M4.

### P1-10 — The sandbox test specification is stale against the freeze

`docs/design/test-spec-sandbox.md:23-29` still calls the design a draft, all five
protocols “Normative draft, not yet frozen”, and says CF-1..CF-12 are “named
only”; §8.1 (`:653-664`) repeats “design 308 lines” and “protocol drafts are not
frozen”. The freeze is 2.4 and the design is 629 lines. **Fix:** update §0.1 and
§8.1 to the 2.4 hashes/freeze, list CF-1..CF-22 including CF-21/22, and remove
the “may move” caveat.

### P1-11 — Desktop layout cases still assert the old workspace location

`docs/design/test-spec-desktop.md:217` (TC-DSK-070) and `:220` (TC-DSK-073)
assert workspace under `<STABLE_ROOT>`; F1/F3 (`:168-170`, `:177`) hash or check
the stable-root `workspace`. After the sibling migration these assertions test
the old contract and will either fail or mask a bad migration. **Fix:** update
TC-070/073 and F1/F3 to resolve the workspace from the receipt/locator and assert
the sibling path; add a negative case that ensures no workspace remains under a
version tree.

### P1-12 — M2 schema/platform migration silently expands 6.0.0

`docs/design/sandbox-capsule.md:265-270` makes platform declarations a task
manifest schema change (`catalog`, `require_files`) that “must ship with migration
for existing manifests”; handover M2 (`:95`) includes it with one line and an
8–12 day estimate that also contains the capsule builder, digests, extractor and
identity. This is a second migration with its own compatibility risk. **Fix:**
split M2 into M2a (capsule builder) and M2b (platform schema/migration), each
with a compatibility gate on the 5.12.67 data set.

### P1-13 — Offline install has no decision and no case

Design D2 (`docs/design/sandbox-capsule.md:585-629`) is still open on whether the
base library is embedded; the handover says offline install with local payload,
but no test case covers it. F5 uses a `library/base` zip. **Fix:** owner-sign D2,
state whether the payload embeds the base library, and add an air-gapped install
case (no network, local assets, base library) to the desktop specification.

### P1-14 — Migration scripts and rollback evidence are unnamed

M2.5 names “migration backup/marker/retry/rollback” but no script/endpoint, no
backup format, no dry-run mode, and no test for a failed rollback. M2 names the
task-manifest/catalog migration but no migration tool. **Fix:** add explicit
script/API names, backup layout, dry-run/report output, idempotency and
failed-rollback cases before M2/M2.5 implementation.

## P2 — clean up before the release report

### P2-1 — README still says 5.11.2 in its compatibility paragraph

`README.md:153` declares application **5.11.2** while the header and CLI examples
say 6.0.0. This is the same stale-doc class guard-release flagged. **Fix:** bump
the paragraph with the 6.0.0 release notes.

### P2-2 — Package manifest still has no build identity

`scripts/package_release.py:281-284` writes `version`, `source_commit`,
`source_dirty`, `files`; no `build` field. Guard-release P2-1 asked for one.
**Fix:** add a build id (timestamp/toolchain hash) to the manifest and payload
verification.

### P2-3 — Telemetry and log retention are not planned

The design mentions `data/logs` and receipt logs, but no structured event schema,
rotation, redaction, support-bundle, or diagnostic upload policy. **Fix:** add a
short observability section to the handover and a log-rotation case to M2.5.

### P2-4 — Windows/Linux parity is deferred but not stated as a product limit

D15 says Windows local, Linux remote in 6.0.1; macOS dev only. No release note or
installer message states this. **Fix:** state supported platforms in the 6.0.0
release notes and make unsupported-host install fail explicitly.

### P2-5 — M4/M5 estimates are optimistic relative to their gates

M4 (12–16 d) includes six sandbox UI/API operations, the capability schema across
four adapters, parity, uninstall protection and F5 integration; M5 (15–20 d)
includes the remote protocol, token/segments, remote slot parity, and a 20/11
environment matrix. These are not obviously one-package estimates. **Fix:**
re-baseline after M3, or split M4 into registry/UI and M5 into protocol/slot
parity.

## Sequenced backlog (max 20)

Each item is ordered; items 1–8 must land before M1 code starts.

1. **Owner sign-off: D15 scope + D18 tag.** Decide 6.0.0 vs 6.0.1, declare old
   tag/assets void, make handover/design D18 identical. Exit: signed paragraph in
   handover and one tag name in §10.
2. **Reconcile receipt contract.** Design §7.2 + handover §3 quote RECEIPT §3.1/§4
   (`run_started…superseded`, `step_id:null`, `effect_begin`, anchor CAS
   `epoch+head_seq`). Exit: text diff zero; semantic gate assertion added.
3. **Reconcile transfer thresholds.** Design §13 -> 32 MiB/300 ms; add both to the
   gate. Exit: design and REMOTE §3 agree.
4. **Fix slot packaging milestone.** Choose M1/M2 or M3; update design §19,
   handover §4.1, payload, installer and tests. Exit: one milestone owns it.
5. **Make M1-0 a real precondition.** Insert step 2a before M1 code; re-run at
   exit. Exit: handover flow and design text agree.
6. **Rewrite TC-DSK-072/TC-022 and layout cases** for sibling workspace, stock
   upgrade success, marker/backup/retry/rollback. Exit: M2.5 gate is executable.
7. **Publish one F1–F6 table.** F4 desktop 6.0.0, F4 remote 6.0.1, F6 local 6.0.0,
   F1/F2/F3/F5 M2.5; update desktop §5.3, handover, design. Exit: one mapping.
8. **Add key management.** Key ceremony, offline private key, signing script,
   `assets/keys.json`, `floor.json`, rotation/revocation tests, `cryptography`
   runtime dep. Exit: signed fixture + tampered/expired/revoked tests.
9. **Add server-side release gate checks.** `check_protocol_status`,
   `check_version_consistency`, signature/floor, F1/F2/F3/F5. Exit: workflow fails
   when any check is removed.
10. **Add M1 no-uv/network guard.** Adapter verifies signed interpreter entry and
    sha256; fake `uv`/network test fails. Exit: CF-22 green.
11. **Freeze D5 and implement quota/GC.** Exact 50/60/200 GB and keep-20; ENOSPC
    and live-reference cases. Exit: CF-12 green.
12. **Add M2.5 capability entries** for assets/restore + parity smoke. Exit:
    `capabilities/index.json` schema validates.
13. **Split M2** into builder and platform migration with separate gates on the
    5.12.67 data set. Exit: both gates green.
14. **Add offline/air-gapped install case** and owner-sign D2. Exit: one case,
    no network access.
15. **Add migration dry-run/backup/rollback tooling** and failed-rollback case.
    Exit: M2.5 evidence includes marker/backup/rollback.
16. **Refresh test-spec-sandbox §0.1/§8.1** to 2.4 freeze and CF-1..CF-22.
    Exit: no “draft/not frozen” text.
17. **Fix desktop layout cases TC-070/073 and F1/F3** to use the sibling workspace.
    Exit: old path absent from all fixtures.
18. **Add slot payload/installer support** if item 4 puts slots in 6.0.0; else
    state build-only capsules and defer. Exit: payload test sees the slot manifest.
19. **Update README compatibility paragraph, windows setup/migration docs, release
    notes.** Exit: docs match 6.0.0 layout and stock-upgrade path.
20. **Re-run all four audits and the protocol gate on the fixed commit; only then
    start M1.** Exit: plan/test/code/doc audits PASS, `PASS protocol status 2.4`.

## Residual risk

The 6.0.0 plan is now coherent at the package level but not at the contract
level. The biggest delivery risk is not a missing feature; it is that the 6.0.0
gate is defined by tests that assert the old behaviour (P0-3) and by milestones
that disagree about whether slots and F6 are in scope (P0-4/P0-5). Until those
are fixed, a 6.0.0 build can pass its written gate while shipping the old
workspace layout and an un-runnable capsule.
