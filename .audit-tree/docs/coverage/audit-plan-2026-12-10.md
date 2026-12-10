# Plan audit — Operon 6.0.0 M1–M4 delivery plan

- Date: 2026-12-10
- Auditor: independent delivery-plan audit (read-only; this report is the only file written)
- Plan under audit: `docs/coverage/HANDOVER-2026-12-10.md` §5–§11
- Normative inputs: `docs/design/sandbox-capsule.md` v2.3; `docs/design/protocols/{CAPSULE-MANIFEST-v1,RECEIPT-STATE-v1,SLOT-ABI-v1,REMOTE-CAPSULE-v1,POOL-MANIFEST-v1}.md`; `docs/design/test-spec-desktop.md`; `docs/design/test-spec-sandbox.md`
- Supporting evidence: `docs/coverage/guard-release-2026-12-10.md`, `docs/coverage/guard-api-2026-12-10.md`, `docs/coverage/arch-review-impl-v21-2026-12-10.md`, `docs/coverage/arch-review-protocol-v21-2026-12-10.md`, `docs/coverage/arch-review-adversary-v21-2026-12-10.md`; code anchors in `installer/`, `operon/`, `scripts/`.

**Method.** Document-to-document and document-to-code cross-check only. No product command, test suite, installer, build or release was run; no 6.0.0 artifact was rebuilt. The audit therefore tests *what the plan claims can be built and gated*, not whether the current tree passes.

## Verdict: **REJECT**

The M1–M4 plan is not deliverable as written for 6.0.0. Five blockers are structural:

1. The capsule format is contradictory in three places: the plan and design use `sandbox.json`, the normative manifest uses `manifest.json` + `graph.json` (`CAPSULE-MANIFEST-v1.md:12-13,95-100` vs `sandbox-capsule.md:110-124,268` vs `HANDOVER-2026-12-10.md:56`).
2. The receipt vocabulary and state machine in the design do not match the normative receipt protocol (`sandbox-capsule.md:134-138` vs `RECEIPT-STATE-v1.md:17-38`); the design still requires the abolished `.sha/` (`sandbox-capsule.md:196,268` vs `CAPSULE-MANIFEST-v1.md:44-45`).
3. M1's asset store is named and shaped as `operon/pools/` + `Operon-pool/`, which the pool protocol explicitly forbids (`POOL-MANIFEST-v1.md:7-12`; plan `HANDOVER-2026-12-10.md:51-53`; design `sandbox-capsule.md:90,267`).
4. The plan assumes 6.0.0 is still available, but a `v6.0.0` tag already exists and was moved three times during the release guard (`guard-release-2026-12-10.md:24-36,290-308`); re-cutting 6.0.0 violates the repository's immutable-tag rule (`AGENTS.md`).
5. The M1–M4 gates cannot be executed as written: CF numbers are mapped inconsistently (`sandbox-capsule.md:250,267-271` vs `test-spec-sandbox.md:503-521`), F1–F6 are not in any milestone gate (`test-spec-desktop.md:166-171`; plan `HANDOVER-2026-12-10.md:68` names only F5), and the protocol-freeze deliverable is missing from the work packages despite being a precondition (`sandbox-capsule.md:297`).

The plan is a credible *direction* and M1/M2 are salvageable. The 6.0.0 label, the M1 gate, and the M3/M4 funding are not.

## 1. Scope consistency with architecture and protocols

### 1.1 Protocol-required work absent from M1–M4

| Requirement | Normative source | Plan status |
|---|---|---|
| Freeze all five protocols before any capsule-layout code | `sandbox-capsule.md:297` (D6); each protocol is still "draft for sign-off" (`CAPSULE-MANIFEST-v1.md:3`, `RECEIPT-STATE-v1.md:3`, `SLOT-ABI-v1.md:3`, `REMOTE-CAPSULE-v1.md:3`, `POOL-MANIFEST-v1.md:3`) | Not an M1 item; M1 gate mentions only four specs (`sandbox-capsule.md:267`) and omits POOL |
| `manifest.json` + `graph.json` as the plan tree | `CAPSULE-MANIFEST-v1.md:12-13,95-100` | M2 builds `sandbox.json` (`HANDOVER-2026-12-10.md:56`) |
| `.sha/` abolished | `CAPSULE-MANIFEST-v1.md:44-45` | M2 still lists `.sha/`; §12 still verifies `steps/*/.sha256` (`sandbox-capsule.md:196,268`) |
| Receipt line/state schema, anchor fields, CF-14/15/16 | `RECEIPT-STATE-v1.md:10-12,17-38,46-53,82-88` | M3 says "state machine" but design uses a different vocabulary (`sandbox-capsule.md:134-138`) |
| Slot `step_worker`, import allowlist, read-only materialisation, STEP-IO codec | `SLOT-ABI-v1.md:7-20,24-29,33-53` | M3 lists `slot_main.py`, `operon_slot/`, SDK builder only (`HANDOVER-2026-12-10.md:60-63`) |
| SDK slice ships inside slot payload and installer | `SLOT-ABI-v1.md:57-68`; `sandbox-capsule.md:54` | No packaging/installer work package; payload copies only `src`, `operon`, `operon_sdk` (`scripts/package_release.py:147`) |
| Ed25519 keyring, rotation, revocation, floor | `POOL-MANIFEST-v1.md:29-38` | M1 says "Ed25519 verify" only (`HANDOVER-2026-12-10.md:51`); `assets/keys.json` and `assets/floor.json` do not exist |
| Asset-store naming `Operon-assets/` + `assets` API | `POOL-MANIFEST-v1.md:7-12` | Plan uses `operon/pools/`, `Operon-pool/`, "pool" (`HANDOVER-2026-12-10.md:51-53,69`) |
| `needs_assets` negotiation | `REMOTE-CAPSULE-v1.md:87,102` | Plan/design use `needs_pools` (`sandbox-capsule.md:207,257`) |
| Protocol values + N/N-1 matrix in version check | `sandbox-capsule.md:59` | `scripts/check_version_consistency.py:53-61` checks only five app-version places; no M1 item updates it |
| Capability registry artifact/schema | `sandbox-capsule.md:231-241`; `test-spec-sandbox.md:551-557` | M4 names a test but no registry file/schema (`HANDOVER-2026-12-10.md:66`); impl review P1-12 says it cannot be implemented as specified |
| Signing dependency in runtime | `sandbox-capsule.md:303` (D9) | `cryptography==50.0.2` is only in `constraints-py311-windows.txt:15` and `constraints-py312-windows.txt:14`, not `pyproject.toml` dependencies |

### 1.2 Work packages that contradict protocols

| Plan statement | Protocol requirement | Consequence |
|---|---|---|
| `sandbox.json` → `plan_sha256` → `sbx1_…` (`HANDOVER-2026-12-10.md:56`) | Plan tree is `manifest.json`, `graph.json`, … (`CAPSULE-MANIFEST-v1.md:12-13`); manifest is `capsule-manifest/1` (`:95-100`) | M2 would emit a non-conformant capsule and M3 would verify the wrong object |
| `.sha/` in M2 (`sandbox-capsule.md:268`); `steps/*/.sha256` in resume (`:196`) | `.sha/` abolished; exactly five digests (`CAPSULE-MANIFEST-v1.md:20-45`) | M2/M3 build and test artifacts the protocol forbids |
| `effect.begin/committed`, `run.*`, `capsule.*` events (`sandbox-capsule.md:134`) | `effect_begin`, `effect_committed`, `dispatched/started/succeeded/...` (`RECEIPT-STATE-v1.md:27-38`) | Two incompatible receipt files cannot both be `.operon/receipt/events.log` |
| "The application is the only writer" (`sandbox-capsule.md:134`) | "written only by the current holder" (`RECEIPT-STATE-v1.md:7`); slot appends in `sandbox-capsule.md:189` | Writer identity undefined; fencing tests cannot be written |
| `anchor.json` CAS on `(state, epoch, events_sha256)` (`sandbox-capsule.md:136`) | `anchor.json` is `{capsule_id, epoch, head_seq, head_sha256, holder, updated_at}` (`RECEIPT-STATE-v1.md:10-12`) | CAS fields do not exist in the protocol |
| Pool under `APP_ROOT` parent as `Operon-pool/` (`HANDOVER-2026-12-10.md:53`; `sandbox-capsule.md:90`) | Offline store is `Operon-assets/`; "not called pool in code, wire or docs" (`POOL-MANIFEST-v1.md:7-12`) | Renaming later would migrate user data and invalidate every path/test |
| Interpreter pool "reuse `environment_store/acquisition.py`" (`HANDOVER-2026-12-10.md:51`) | Signed manifest + sha256; "no `uv` at execution time"; a runtime path invoking it is CF-22 (`POOL-MANIFEST-v1.md:29-33,42-46`) | `acquisition.py:51-73` installs with `uv python install` and verifies no archive sha256; cannot satisfy the manifest |
| `needs_pools` handshake result (`sandbox-capsule.md:207,257`) | "anything not in its manifest is `needs_assets`" (`REMOTE-CAPSULE-v1.md:87`); error list has both (`:100-103`) | Compatibility gate and test SBX-072/SBX-077 disagree on the wire value |
| `steps/*/.sha256` and `sandbox_sha256` verification (`sandbox-capsule.md:196`) | Only plan/content/archive/tree/step digests exist (`CAPSULE-MANIFEST-v1.md:22-28`); no `sandbox_sha256` is defined | Resume oracle is undefined |
| Identity trust `local-built|imported|returned|repaired` (`sandbox-capsule.md:130`) | `built-local|imported|returned` (`CAPSULE-MANIFEST-v1.md:41`); identity record has `slot_abi` (`:40-42`) | M3 trust transitions and tests cannot agree on enum values |

### 1.3 Design/protocol issues that the plan inherits rather than resolves

- `sandbox-capsule.md:59` claims `operon/version.py` "exposed through operon_version" exists as a single source; the file does not exist and the plan creates it in M1. That is a correct plan item, but the design sentence is written as current fact.
- The design's own receipt section (`sandbox-capsule.md:134-140`) was not rewritten when `RECEIPT-STATE-v1` was added. The handover says the P0/P1 findings were folded into v2.2/v2.3 (`HANDOVER-2026-12-10.md:31`), but the receipt, `.sha/`, anchor and state vocabulary contradictions remain. This is the main reason the plan cannot be signed off as "protocols frozen".
- `sandbox-capsule.md:25` says "the protocol wins"; by that rule the current design is already non-conformant, so M1–M4 work packages that follow the design would implement a rejected contract.

## 2. Sequencing and dependencies

**2.1 Protocol freeze must be M1-0, not a gate afterthought.** D6 says the five protocols are approved "as the first M1 deliverable" and "capsule-layout code waits for them" (`sandbox-capsule.md:297`). The plan has no such task; it starts M1 with `operon/version.py` and pools (`HANDOVER-2026-12-10.md:49-53`). The M1 gate then requires "four frozen protocol specs with test vectors" (`sandbox-capsule.md:267`), which cannot be produced because the five docs are drafts and only CAPSULE defines vectors V1–V5 (`CAPSULE-MANIFEST-v1.md:107-113`); RECEIPT defines tests (`RECEIPT-STATE-v1.md:87-88`), SLOT defines tests (`SLOT-ABI-v1.md:85-90`), REMOTE and POOL define none. **Ordering fix: M1-0 = sign all five, publish vectors, then M1-1 code.**

**2.2 Pools before capsule is right, but the pool contract is wrong.** M1 must land the signed asset store, naming, and `Operon-assets/` layout before M2 can declare `assets{}` or `required_pool_entries[]`. As written M1 would land `Operon-pool/` and then M2 would reference a name the protocol rejects. **Fix naming first, then M1, then M2.**

**2.3 Slot/SDK before capsule build is inverted.** The capsule manifest records `sdk.required_sdk_sha256` (`CAPSULE-MANIFEST-v1.md:98`), and the slot must present that hash (`SLOT-ABI-v1.md:61-64`). The builder therefore needs the SDK slice builder and at least one slot tree to compute/test the manifest. The plan puts `scripts/build_sdk_slice.py` and `operon_slot/` in M3 (`HANDOVER-2026-12-10.md:60-62`), *after* M2 builds capsules (`:55-58`). M2 can be written against a fixed dummy hash, but it cannot pass a real capsule-run test until M3. **Fix: split a minimal "SDK slice + one slot ABI" deliverable into M2 (or M1.5), and move slot packaging earlier; otherwise M2's gate is fixture-only.**

**2.4 Capability registry before UI is right in principle, but the plan couples them.** M4 lists "capability registry + parity test" and "UI/API: sandbox list, init, run, cancel, delete, import/export" in one package (`HANDOVER-2026-12-10.md:65-68`). The registry has no schema/artifact (`sandbox-capsule.md:231-241`; impl review P1-12), and the UI cannot be built from an example JSON. **Fix: M4-1 registry + four adapters + parity test; M4-2 UI.**

**2.5 Workspace migration ordering and rollback are unsafe.** The plan makes one line of it (`HANDOVER-2026-12-10.md:53`). Current code has exactly one migration: `installer/InstallEngine.cs:1119-1165` moves `<root>/workspace` → `<root>/data/workspace`, with rollback only from `data/workspace` back to `<root>/workspace` (`:623-630`). The new target is a sibling of `APP_ROOT`; `operon/installation.py:299-323` explicitly rejects a workspace outside the root (`:318`). A second migration is needed (`5.x/<root>/workspace` → `6.0/data/workspace` → sibling), with journalled two-way rollback, receipt/locator field changes, uninstall semantics (`workspace` survives APP_ROOT removal), and TC-DSK-072 updated. The test spec still pins the old inside-root contract and marks the sibling layout blocked (`test-spec-desktop.md:27-33,217`). **Fix: dedicated migration package with forward/backward test matrix before M1 closes; do not fold into "layout move".**

**2.6 Versioning/sequencing blocker.** `v6.0.0` is already an annotated tag (`748864494…` → `629cc29d9`) and was moved three times during the release guard (`guard-release-2026-12-10.md:24-36,290-308`); the guard records the remote tag ref and a draft release. The plan says M1–M4 ship in 6.0.0 and M5 in 6.0.1 (`HANDOVER-2026-12-10.md:15`). Rebuilding 6.0.0 from a new commit requires moving that tag again — the exact P0 the guard rejected — and `AGENTS.md` says published tags/artifacts are immutable. **Fix: decide release identity before M1 (6.1.0 for the capsule line, or an explicit owner-approved deletion of the unpublished draft tag before any new upload); record the decision in `sandbox-capsule.md` §22.**

## 3. Missing deliverables

| # | Deliverable | Evidence it is missing | Why it blocks |
|---|---|---|---|
| 1 | Protocol freeze + test vectors for all five protocols | `sandbox-capsule.md:297`; drafts at each protocol `:3`; only `CAPSULE-MANIFEST-v1.md:107-113` has V1–V5 | M1 gate itself |
| 2 | Migration scripts/tooling (pool, workspace, environments, version tree), dry-run/backup/rollback | `HANDOVER-2026-12-10.md:53` one line; `installer/InstallEngine.cs:1119-1165` only one direction; no CLI/script | Existing installs; F1–F3 |
| 3 | Signing key management (key generation, custody, `keys.json`, `floor.json`, rotation/revocation, signing pipeline) | `POOL-MANIFEST-v1.md:29-38`; `assets/keys.json`, `assets/floor.json` absent; no signer script | M1 signed manifest cannot be produced |
| 4 | Pool/asset-store GC, refcounts, quotas, pinned/running protection | `HANDOVER-2026-12-10.md:51` says "配额/GC" only; `POOL-MANIFEST-v1.md:61-66`; D5 open (`sandbox-capsule.md:296`) | Disk exhaustion; CF-12/22 |
| 5 | Packaging: slots + SDK slice + per-slot manifest inside app payload | `scripts/package_release.py:147` copies only `src`,`operon`,`operon_sdk`; no `slots`/`slot_` in `installer/*.cs`, `scripts/build_setup.py`, `scripts/package_release.py` | M3/M4 feature cannot ship in an installed product |
| 6 | Installer changes for slots and workspace sibling | M1 mentions workspace line only; no slot tree verification/copy/repair; `installer/InstallEngine.cs:468` still `data/workspace` | Product install is non-conformant |
| 7 | F5 restore route and base-zip contract | `HANDOVER-2026-12-10.md:68` names route; `guard-api-2026-12-10.md:69,94-105` says 405 and no path in 327 OpenAPI paths; `test-spec-desktop.md:228` marks blocked | M4 gate/F5 |
| 8 | Capability registry artifact/schema + parity test | `sandbox-capsule.md:231-241` one example; impl review P1-12; no `capabilities/` file | M4 gate |
| 9 | Docs updates (README, windows_setup, release notes, layout docs) | `guard-release-2026-12-10.md:269-287,377-406`; `guard-api-2026-12-10.md:146-151`; handover cleanup list `:95-100` is not a work package | User-visible wrong paths/versions |
| 10 | Release guard/version-check updates (protocol values, N/N-1, signature, slots) | `scripts/check_version_consistency.py:53-61`; `scripts/release_gate.py` has no signature/floor checks; `sandbox-capsule.md:59`; `POOL-MANIFEST-v1.md:31-33` CF-21 | Release can pass guards while violating the new contracts |
| 11 | Telemetry/logging schema, rotation, slot `executed_by` audit | `sandbox-capsule.md:89` only `data/logs/`; §7 `executed_by` (`:142`) not in M3 bullets; no log work package | Post-release diagnosis impossible |
| 12 | Windows/Linux parity and local Linux install | `sandbox-capsule.md:100` says local and remote are isomorphic; M1–M4 are Windows installer-centric; `test-spec-sandbox.md:73` includes macOS in scope | Protocol promises a Linux local path the plan does not build |
| 13 | Offline install / no-network first run | D2 open (`sandbox-capsule.md:293`); no offline case in either spec; M4 assumes network library behavior | Deployment requirement unaddressed |
| 14 | Test fixtures/protocol vectors | `HANDOVER-2026-12-10.md:45`; `test-spec-sandbox.md:505`; `CAPSULE-MANIFEST-v1.md:107-113` | M1/M2 gates cannot execute |
| 15 | Environment-lock migration and adapter tests | `sandbox-capsule.md:174`; impl review P1-08: `environment.lock.json` exists nowhere; 41 test files encode venv+receipt | M1 gate |
| 16 | Plan-level estimates, owners, dependency graph, definition of done | `HANDOVER-2026-12-10.md:47-69` has 2–4 bullets per package; no dates/effort/owner | Realism cannot be managed |

## 4. Acceptance gates

### 4.1 CF gates

The gate table is not executable because the CF catalogue is internally inconsistent:

- Design §17 names CF-1..CF-12 but gives no fixture or pass condition (`sandbox-capsule.md:250`).
- Design §19 assigns: M1 = CF-1, CF-8, CF-9; M2 = CF-2, CF-4; M3 = CF-1, CF-5, CF-6, CF-7; M4 = CF-10, CF-11; M5 = all incl. CF-3, CF-12 (`sandbox-capsule.md:267-271`).
- Test spec §7.6 maps the same numbers to entirely different cases: CF-1→SBX-004/005/064 (M2), CF-2→SBX-024/026/027, CF-3→SBX-054/055/056, CF-4→SBX-010/011/012/065/066, CF-5→SBX-045/046, CF-6→SBX-047–051, CF-7→SBX-036/037, CF-8→SBX-026/027, CF-9→SBX-025, CF-10→SBX-028, CF-11→SBX-011/013/064, CF-12→SBX-045/046/086 (`test-spec-sandbox.md:503-521`).
- `RECEIPT-STATE-v1.md:87-88` defines CF-14/15/16; the adversary review defines CF-13..CF-20 (`arch-review-adversary-v21-2026-12-10.md:415-422`). None of CF-13..CF-20 appears in the design milestone gates.
- Concrete unrunnable gates: M1's CF-1 (tampered capsule) needs the M2 builder; M1's CF-9 maps to SBX-025 (SDK closure, M2); M3's CF-1 is already an M2 case; M2's CF-2 is a pool signature case (M1). No gate is strictly M5-only, but M5's "all CF" re-tests M1–M4 cases and adds CF-3 (`sandbox-capsule.md:271`).

**Fix: publish one CF-1..CF-22 table (name, fixture, pass condition, owning milestone, protocol section), delete the per-milestone `subset` wording, and make each gate list explicit case IDs (SBX-xxx).**

### 4.2 F1–F6

`test-spec-desktop.md:166-171` reproduces F1–F6 verbatim; the plan mentions only F5 (`HANDOVER-2026-12-10.md:68`) and no milestone gate names any F case. This matters because M1's workspace move changes the stable-root and uninstall assumptions that F1/F2/F3/F4 assert. Current evidence: F1 PASS, F2a PASS, F2b FAIL, F3 PASS, F4–F6 not run (`guard-release-2026-12-10.md:167-176`). **Fix: M1 gate = F1/F2/F3 + TC-072 after workspace migration; M4 gate = F4/F5/F6 + fresh `--force`; require `case.json` evidence per the spec's evidence discipline (`test-spec-desktop.md:456-470`).**

## 5. Realism: 6.0.0 vs 6.0.1

The plan declares all of M1–M4 in 6.0.0 and M5 in 6.0.1. That split is not credible with the current package contents.

| Package | Realistic release | Reason |
|---|---|---|
| M1 layout/version resolver/pool manifest signing | 6.0.0 (after protocol/naming freeze) | Impl review: "M1 is genuinely small"; existing installer/environment code is reusable (`arch-review-impl-v21-2026-12-10.md:14-45`). Still needs key management, naming, migration, GC, and tests not currently scoped. |
| M1 workspace sibling migration | 6.0.0 only if done as its own package with rollback | One line in plan; current rollback is one-directional; TC-072 blocked. |
| M2 builder | 6.0.0, but larger than written | Hidden expansion: "adding `platforms` changes the task manifest schema, the catalog and `require_files` validation … must ship with migration for existing manifests" (`sandbox-capsule.md:154`). That is a library/catalog migration across the operator set, not a builder detail. |
| M3 slot + receipt | 6.0.1, or 6.0.0 only with a reduced "local single-tenant, native operators via SDK subset" claim | Impl review: M3 "is the milestone that is not funded"; the static closure of `src.task.step.base` + `src.task.context` + `src.core` is 220 modules / 57,932 LOC including `src.web.service` (`arch-review-impl-v21-2026-12-10.md:23-30`). SDK slice + slot runtime + receipt + lease + resume + cancel + memory is the largest package. |
| M4 local shell | 6.0.1 | F5 route absent, capability registry has no schema, UI has six operations, install/uninstall/rollback rules change, and docs/guards are unowned. |
| Packaging/signing/installer slots | 6.0.0 if M2 ships | Completely absent from the plan; without it M3 cannot be installed. |
| M5 remote | 6.0.1 at the earliest, probably 6.1.0 | Remote depends on M3 receipt/lease and L2; D4 says single-tenant only until L2 (`sandbox-capsule.md:295`). |

**Packages that silently expand 6.0.0:** M2's platform schema/catalog migration; M3's SDK slice/closure; M4's F5 + registry + installer/uninstall + docs; and the unlisted packaging/signing/release-guard work. **Recommended re-baseline:** 6.0.0 = protocol freeze + M1 + M2 + packaging/signing + installer + F1–F3; 6.0.1 = M3 + M4 + F4–F6 + docs/guards; 6.1.0 = M5 remote. If the product message requires the capsule architecture in 6.0.0, then M4 must be cut to read-only sandbox listing and F5, and M3 must be explicitly labeled "local trusted tenant only".

## 6. Findings

### P0 — must be fixed before M1 code

**P0-01 — Capsule plan format is split between `sandbox.json` and `manifest.json`/`graph.json`.**
Evidence: `HANDOVER-2026-12-10.md:56`; `sandbox-capsule.md:110-124,268`; `CAPSULE-MANIFEST-v1.md:12-13,95-100`; `test-spec-sandbox.md:163-164` (SBX-001 says `manifest.json`, SBX-002 says `sandbox.json`). Fix: adopt `manifest.json` + `graph.json` from CAPSULE-MANIFEST-v1 everywhere and delete `sandbox.json` from design, handover M2 and tests.

**P0-02 — The abolished `.sha/` is still a required M2/M3 artifact.**
Evidence: `sandbox-capsule.md:268` (M2 `.sha/`), `:196` (`steps/*/.sha256`), `:132` ("no per-step tree hash") vs `CAPSULE-MANIFEST-v1.md:44-45` (`.sha/` abolished; exactly five digests). Fix: remove `.sha/` from M2/M3, rewrite §12 verification to the five digests, and change SBX-006/SBX-012 expectations accordingly.

**P0-03 — Receipt state machine and event vocabulary are irreconcilable.**
Evidence: `sandbox-capsule.md:134-138` (`run.*`, `capsule.*`, `effect.begin`, states `initialized/queued/running/waiting/...`) vs `RECEIPT-STATE-v1.md:17-38` (`dispatched/started/effect_begin/...`, terminal rules) and `:10-12` anchor fields. Fix: make RECEIPT-STATE-v1 the sole receipt vocabulary and rewrite design §7/§12 to its line/state/anchor schema; delete the duplicate event list.

**P0-04 — Asset-store naming violates the pool protocol.**
Evidence: `POOL-MANIFEST-v1.md:7-12` ("not called pool in code, wire or docs"; `Operon-assets/`, `/api/v1/assets`, `operon_assets_*`) vs `HANDOVER-2026-12-10.md:51-53,69` (`operon/pools/`, `Operon-pool/`) and `sandbox-capsule.md:90,267` (`Operon-pool/`, `operon/pools/`); D8 also says `Operon-assets/` (`sandbox-capsule.md:302`). Fix: rename to `operon/assets/`, `Operon-assets/`, `assets` API everywhere before M1; keep `/api/pool` only for the compute scheduler.

**P0-05 — Protocol freeze is missing and the M1 gate lists an incomplete, unfrozen set.**
Evidence: `sandbox-capsule.md:297` (freeze all five as first M1 deliverable); `HANDOVER-2026-12-10.md:49-53` has no freeze task; `sandbox-capsule.md:267` gate names four protocols with test vectors and omits POOL; all five are "draft for sign-off" (`CAPSULE-MANIFEST-v1.md:3` and peers); only CAPSULE has V1–V5 (`:107-113`). Fix: add M1-0 "freeze all five protocols + test vectors", gate M1 on the signed set, and block capsule-layout code until then.

**P0-06 — M1's CF gate cannot run.**
Evidence: `sandbox-capsule.md:267` gate CF-1/CF-8/CF-9; test-spec mapping `test-spec-sandbox.md:503-521` puts CF-1 in M2 cases SBX-004/005/064 and CF-9 in SBX-025 (M2); CF-1 is "tampered capsule", which needs the M2 builder. Fix: M1 gate = CF-8 + pool/asset tests only; move CF-1/CF-9 to M2/M3 and state the exact SBX IDs.

**P0-07 — CF catalogue is contradictory and incomplete.**
Evidence: `sandbox-capsule.md:250` (CF-1..CF-12 names only), `:267-271` (milestone map) vs `test-spec-sandbox.md:503-521` (different map); `RECEIPT-STATE-v1.md:87-88` defines CF-14/15/16; `arch-review-adversary-v21-2026-12-10.md:415-422` defines CF-13..CF-20; none of CF-13..CF-20 is in the design gates. Fix: publish one CF-1..CF-22 table with fixture/pass condition/owner milestone and require every gate to cite case IDs.

**P0-08 — The 6.0.0 tag is already used; "ship M1–M4 in 6.0.0" requires moving it again.**
Evidence: local tag `v6.0.0` object `748864494…` → `629cc29d9`; guard records three tag objects and remote ref (`guard-release-2026-12-10.md:24-36,290-308`); plan `HANDOVER-2026-12-10.md:15`; `AGENTS.md` immutable-tags rule. Fix: decide before M1 — release the capsule line as 6.1.0 (recommended) or obtain owner approval to delete the unpublished draft tag exactly once before any upload, and record it in `sandbox-capsule.md` §22.

**P0-09 — Interpreter-pool implementation contradicts signed manifests and the no-uv rule.**
Evidence: `HANDOVER-2026-12-10.md:51` reuses `environment_store/acquisition.py`; that function uses `uv python install` and `uv python find` with no archive sha256 (`operon/environment_store/acquisition.py:51-73`); `POOL-MANIFEST-v1.md:29-33` requires Ed25519/sha256 and `:42-46` forbids uv at execution (CF-22). Fix: implement a manifest-driven download+sha256 interpreter pool; keep `acquisition.py` only as a development fallback behind a non-release flag.

**P0-10 — Slots are not packaged or installed.**
Evidence: `HANDOVER-2026-12-10.md:60-62` requires `slot_main.py`/`operon_slot/` under `versions/<ver>/slots/...`; `scripts/package_release.py:147` copies only `src`, `operon`, `operon_sdk`; no `slots`/`slot_` references in `installer/*.cs`, `scripts/build_setup.py`, `scripts/package_release.py`. Fix: add slots/SDK slice to the payload, installer verification/copy/repair, and release manifest, with a packaging work package.

**P0-11 — Workspace migration is unsafe and unsequenced.**
Evidence: `HANDOVER-2026-12-10.md:53` one line; `installer/InstallEngine.cs:468` writes `data/workspace`; `:1119-1165` only moves root→data; `:623-630` rolls back data→root; `operon/installation.py:318` rejects a workspace outside the installation root; `test-spec-desktop.md:27-33,217` still pins the inside-root contract and marks sibling blocked. Fix: add a dedicated two-step migration package with journalled forward/backward rollback, update `installation.py`, receipt/locator, uninstall, and TC-072 before M1 closes.

**P0-12 — F1–F6 are not mapped to any milestone gate.**
Evidence: `test-spec-desktop.md:166-171`; plan only names F5 (`HANDOVER-2026-12-10.md:68`); guard F2b FAIL and F4–F6 not run (`guard-release-2026-12-10.md:167-176`). Fix: M1 gate F1/F2/F3 + TC-072, M4 gate F4/F5/F6, each with `case.json` evidence.

**P0-13 — 6.0.0 scope is larger than the plan states and has no re-baseline.**
Evidence: M1–M4 all in 6.0.0 (`HANDOVER-2026-12-10.md:15`); M2 platform schema migration (`sandbox-capsule.md:154`); M3 closure 220 modules/57,932 LOC (`arch-review-impl-v21-2026-12-10.md:23-30`); M4 adds F5 + registry + six UI operations (`HANDOVER-2026-12-10.md:65-68`); packaging/signing/docs/guards are unlisted. Fix: split 6.0.0 = M1+M2+packaging/signing+installer, 6.0.1 = M3+M4, remote later, or cut M4 to the read-only subset.

### P1 — schedule before the owning milestone, never hide

**P1-01 — Receipt writer is described three ways.** `sandbox-capsule.md:134` says the application is the only writer; `:189` says the slot appends; `RECEIPT-STATE-v1.md:7` says the current holder. Fix: define app-as-holder vs slot-as-holder per local/remote and align §7/§11/§13.

**P1-02 — `needs_pools` vs `needs_assets`.** `sandbox-capsule.md:207,257` and SBX-077 use `needs_pools`; `REMOTE-CAPSULE-v1.md:87` requires `needs_assets` (both in `:102`). Fix: one wire value, one compatibility rule, one test (SBX-072/077).

**P1-03 — SDK appears inside the capsule.** `test-spec-sandbox.md:163` puts `sdk/` in the plan tree while D11 (`sandbox-capsule.md:305`) and `SLOT-ABI-v1.md:61` say capsules never carry it; D14 adds an `--embed-sdk` variant (`sandbox-capsule.md:307`). Fix: remove `sdk/` from the default plan tree, define the embed variant as a separate manifest field and test only that variant.

**P1-04 — Identity trust enum mismatch.** `sandbox-capsule.md:130` (`local-built`, `repaired`) vs `CAPSULE-MANIFEST-v1.md:41` (`built-local`, no `repaired`); identity record also needs `slot_abi` (`:40-42`). Fix: use the protocol enum and add a `repaired` transition only by protocol amendment.

**P1-05 — `environment.lock.json` does not exist; M1's "single model" has no implementation.** `sandbox-capsule.md:174`; impl review P1-08; plan `HANDOVER-2026-12-10.md:52`. Fix: make lock-file generation from the EnvironmentStore manifest an explicit M1 deliverable with its own migration tests.

**P1-06 — Signing key management is absent.** `POOL-MANIFEST-v1.md:29-38`; `assets/keys.json` and `assets/floor.json` absent; `cryptography` not in `pyproject.toml`. Fix: add keyring/floor/signing pipeline + runtime dependency + rotation/revocation tests.

**P1-07 — Version and release guards are not updated.** `scripts/check_version_consistency.py:53-61` checks five app places only; `sandbox-capsule.md:59` claims protocol values + N/N-1; `scripts/release_gate.py` has no signature/floor checks; `POOL-MANIFEST-v1.md:31-33` CF-21. Fix: add protocol values, slot set, keyring/floor and N/N-1 matrix to the scripts and CI.

**P1-08 — Capability registry has no artifact/schema.** `sandbox-capsule.md:231-241` one JSON example; impl review P1-12; `HANDOVER-2026-12-10.md:66`. Fix: add `capabilities/` index schema, define required keys, and make the parity test compare index↔HTTP↔MCP↔CLI.

**P1-09 — F5 route has no design/protocol contract.** `HANDOVER-2026-12-10.md:68`; `guard-api-2026-12-10.md:69,94-105` (405, no OpenAPI path); `test-spec-desktop.md:228`. Fix: specify request/response, base-zip selection and failure modes, implement route, then unblock TC-DSK-082.

**P1-10 — Docs/release-notes updates are not a work package.** `HANDOVER-2026-12-10.md:95-100` lists cleanup but no milestone owns it; `guard-release-2026-12-10.md:269-287,377-406`; `guard-api-2026-12-10.md:146-151`. Fix: add a docs deliverable per milestone and a release-notes update to M4.

**P1-11 — Windows/Linux parity and offline install are unplanned.** `sandbox-capsule.md:100` says local and remote are isomorphic; M1–M4 are Windows-installer-centric; D2 open (`:293`); `test-spec-sandbox.md:73` includes macOS. Fix: state the 6.0.0 supported-host matrix and add Linux local/offline acceptance or explicitly defer them.

**P1-12 — GC/quota semantics are under-specified.** `HANDOVER-2026-12-10.md:51` "配额/GC"; `POOL-MANIFEST-v1.md:61-66` refcounts/retention/`asset_in_use`; D5 open (`sandbox-capsule.md:296`). Fix: adopt D5 defaults, define refcount/pin model, and map CF-12/22 to tests.

**P1-13 — Protocol fixtures/vectors are absent.** `CAPSULE-MANIFEST-v1.md:107-113`; `test-spec-sandbox.md:505`; `HANDOVER-2026-12-10.md:45`. Fix: land `tests/fixtures/protocols/` V1–V5 plus RECEIPT/SLOT vectors before M1 gate.

**P1-14 — M2 hides the task-manifest/catalog/`require_files` migration.** `sandbox-capsule.md:154` says it belongs to M2 and must ship migration; `HANDOVER-2026-12-10.md:58` only says `platforms.json`. Fix: add the manifest-schema migration and catalog rebuild to M2 scope, with compatibility tests.

**P1-15 — No plan-level estimates/owners/dependency graph.** `HANDOVER-2026-12-10.md:47-69` is a bullet list. Fix: add per-package owner, effort range, dependencies and exit criteria; otherwise the 6.0.0/6.0.1 split cannot be managed.

**P1-16 — Telemetry/logging and `executed_by` audit are unowned.** `sandbox-capsule.md:89,142`; M3 bullets `HANDOVER-2026-12-10.md:60-63` omit log schema/rotation. Fix: add log schema/retention and the `executed_by` receipt field to M3.

### P2 — correctness/consistency cleanups

**P2-01 — Stale/incorrect section references.** `test-spec-desktop.md:69` cites `sandbox-capsule.md` §27 (document has 22 sections); `test-spec-sandbox.md:29` cites `design` §17 for CF-13..CF-20, which are not there. Fix: update cross-references to current section numbers.

**P2-02 — `sandbox_sha256` is undefined.** `sandbox-capsule.md:196` uses `sandbox_sha256`; the protocol defines `plan_sha256`, `content_sha256`, `archive_sha256`, `tree_sha256`, `step_sha256` (`CAPSULE-MANIFEST-v1.md:22-28`). Fix: delete the stale name.

**P2-03 — "M1 gate subset" is undefined.** `sandbox-capsule.md:267`; `HANDOVER-2026-12-10.md:49`. Fix: replace "subset" with explicit case IDs.

**P2-04 — `needs_pools` remains in the error list after `needs_assets` is normative.** `REMOTE-CAPSULE-v1.md:100-103`; design `:207`. Fix: keep one alias or deprecate `needs_pools` explicitly.

**P2-05 — No changelog for 6.0.0.** `guard-release-2026-12-10.md:423-426`. Fix: add `CHANGELOG.md` or remove the checklist item.

**P2-06 — Design status line and protocol drafts conflict.** `sandbox-capsule.md:3` says implementation paused; `HANDOVER-2026-12-10.md:15` starts M1–M4; all protocols are drafts. Fix: state "design approved for implementation only after M1-0 sign-off" and keep it consistent.

## 7. Proposed ordered backlog (max 20)

1. **Decide release identity** (6.1.0 recommended; do not move `v6.0.0` again) and record it in `sandbox-capsule.md` §22 and `HANDOVER-2026-12-10.md`.
2. **Freeze protocols (M1-0):** resolve `manifest.json`/`graph.json` vs `sandbox.json`, remove `.sha/`, align receipt states/anchor/writer, rename asset store to `Operon-assets/`/`assets`, settle `needs_assets`, and sign all five with vectors.
3. **Rewrite design §6/§7/§12/§19 and handover M1–M4** to the frozen protocols; delete duplicate definitions.
4. **Publish one CF-1..CF-22 table** with fixture, pass condition, protocol section and owning milestone; replace `subset` gates with case IDs.
5. **Update both test specs:** TC-072/sibling workspace, SBX-001/002 manifest naming, CF map, and add the five missing classes (proxy, same-version upgrade, ≥5GB link, from-zero deploy, env matrix).
6. **M1-1 version source:** `operon/version.py`, `versions/<ver>-<sha12>` resolver, protocol values + N/N-1 in `scripts/check_version_consistency.py`.
7. **M1-2 asset store:** rename `operon/assets/`, `Operon-assets/`, signed manifest verification, `assets/keys.json`/`floor.json`, key rotation/revocation, `cryptography` runtime dependency, signing script.
8. **M1-3 acquisition:** manifest-driven interpreter/dependency/resource download with sha256, `.part` resume, proxy, no `uv` at runtime; quota/refcount/GC + D5 defaults.
9. **M1-4 environment lock:** `environment.lock.json` generated from EnvironmentStore, venv+receipt adapter, migration tests; remove the competing model.
10. **M1-5 layout/workspace migration:** two-step workspace move with journalled rollback, `installation.py` update, locator/receipt/uninstall changes, TC-072, F1/F2/F3 evidence.
11. **M1 gate + audit:** run CF-8, pool/asset/lock tests and the three milestone audits; fix P0s before M2.
12. **M2-1 capsule builder:** `manifest.json`/`graph.json`, plan digest, operator slice, safe archive, platform declarations; add task-manifest/catalog/`require_files` migration.
13. **M2-2 input migration:** sha256 + `inputs.json`, symlink resolution, input-root containment, V1–V5 fixtures; wire `tests/fixtures/protocols/`.
14. **M2-3 slot payload prerequisite:** `scripts/build_sdk_slice.py`, one slot ABI tree + `operon_slot/`, packaging/installer inclusion, slot manifest/hash.
15. **M2 gate + audit:** CF-2/CF-4 with SBX IDs, safe-extraction matrix, capsule identity tests, three audits.
16. **M3-1 slot runtime:** `slot_main.py`, `step_worker`, import allowlist, STEP-IO-v1, read-only materialisation, memory schema.
17. **M3-2 receipt/lease:** events.log writer, anchor CAS, epoch/fencing, resume longest prefix, cancel, CF-14/15/16.
18. **M3 gate + audit:** CF-1/5/6/7 with SBX IDs, kill-point tests, environment/GC with live lease; decide whether M3 is 6.0.0 or 6.0.1.
19. **M4-1 capability registry + parity test** (HTTP/CLI/MCP/UI), then **M4-2 sandbox UI/API operations + F5 restore route + install/uninstall rules + F4/F5/F6 evidence + docs/release-notes.**
20. **Release:** update release guard/version checks (protocols, slots, keyring/floor, N/N-1), rebuild from a clean tree (`source_dirty=false`), rerun F1–F6 and both guards, and publish only after the release identity is frozen.

## Appendix — evidence read and limits

Read in full: `docs/coverage/HANDOVER-2026-12-10.md` (122 lines), `docs/design/sandbox-capsule.md` (308), the five protocol docs (113/88/90/103/72 lines), `docs/design/test-spec-desktop.md` (519), `docs/design/test-spec-sandbox.md` (663). Read the relevant sections of `docs/coverage/guard-release-2026-12-10.md`, `guard-api-2026-12-10.md`, `arch-review-impl-v21-2026-12-10.md`, `arch-review-protocol-v21-2026-12-10.md`, `arch-review-adversary-v21-2026-12-10.md`, `HANDOVER-2026-12-09.md`. Checked code anchors in `installer/InstallEngine.cs`, `operon/installation.py`, `operon/environment_store/acquisition.py`, `operon/environments.py`, `operon/storage/inputs.py`, `tests/test_archive_extraction.py`, `scripts/package_release.py`, `scripts/build_setup.py`, `scripts/check_version_consistency.py`, `scripts/release_gate.py`, `.github/workflows/release-gate.yml`, `pyproject.toml`, and the constraints files.

Not verified: remote GitHub state (`git ls-remote` failed with `git@github.com: Permission denied (publickey)`), so the tag/remote evidence above comes from the guard report, not a live remote check. No installer, test suite, build, or product API was run. This audit does not certify any implementation; it rejects the plan as written.
