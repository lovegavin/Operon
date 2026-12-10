# PRD — Operon Studio 5.12.73: a complete, production-grade toolkit

Status: draft for review · Owner: product + platform · Date: 2026-12-07
Baseline build: 5.12.73 (`ce26d8fa0`, payload sha256 `8d45d765…d5277b`)

This document turns the 5.12.73 end-to-end findings into a product plan. It
inventories what the toolkit actually is today, names the gaps that keep it
from being "complete", breaks the work into workstreams with estimates, and
fixes the test and documentation scaffolding that later iterations depend on.
It is a plan, not a claim: every capability statement below cites the evidence
that produced it.

---

## 1. Summary

Operon Studio today is a large, working analysis platform: 1,079 operators,
111 Readers, 20 isolated environments, 20 declared resources, 147 MCP tools,
local and SSH-remote execution, and a shipped Windows desktop application.
The 5.12.73 acceptance pass proved the core loop end to end on both sides —
local S1/S6/S7/S8 and remote S1/S2/S7 plus forced reinstall and pool recovery.

What is missing is not the core loop; it is **coverage, resilience and
transparency at the edges**: large data movement between hosts, environment
and resource terminal states on every platform, long-tail operator correctness,
remote transport under a flaky network, and release/update mechanics. Closing
those edges is roughly **one quarter of work for a "GA-grade toolkit"** and a
further **two quarters for full long-tail verification** (Section 15).

---

## 2. Vision and positioning

**Vision.** A bioinformatics workstation where a scientist (or an agent acting
for them) can take any supported data format, run any of the ~1,000 curated
operators on a laptop or a cluster, and trust that dependencies, resources,
inputs, provenance and results are handled the same way every time.

**Positioning.** Not a library of scripts (Snakemake/Nextflow) and not a
hosted bioinformatics service; a *science-aware desktop toolkit* with a
governed operator library, isolated environments, a resource manager, and an
agent-facing API (MCP/HTTP) that is honest about what is ready.

**Product principles (from AGENTS.md, restated).**

1. The installed build is the authority; docs describe `main`.
2. Declarations are one-directional: environments declare what they need;
   resources never declare consumers.
3. Truthful terminal states beat optimistic ones (`ready` / `incomplete` /
   `unsupported` with a reason).
4. The operator library is versioned and verified like software.
5. No hidden state: every job, environment and download has a durable record.

---

## 3. Target users and jobs-to-be-done

| Persona | Job | Today's pain |
| --- | --- | --- |
| Wet-lab scientist | "Run alignment / structure prediction on my data" | Multi-GB weights, unclear platform support, long installs |
| Computational biologist | "Compose a reproducible pipeline across tools" | Inputs and formats, remote data paths, environment isolation |
| Power user / admin | "Run on our Linux cluster from my Windows desktop" | SSH flakiness, exchange inputs, pool lifecycle |
| Agent / automation | "Drive Operon over MCP/HTTP and verify results" | Tool naming, terminal-state clarity, error taxonomy |
| Operator contributor | "Add and validate a new operator" | Test harness, golden data, doc templates |
| Maintainer | "Ship a version with confidence" | Build/CI/release automation, signing, upgrade tests |

---

## 4. Baseline capability inventory (5.12.73)

| Capability | State | Evidence |
| --- | --- | --- |
| Operators | 1,079 registered; 111 Readers | `/api/operators`; `s1-575.json` |
| Environment declarations | 1,079/1,079 operators and 111/111 Readers carry `environment`; resources derive `environments` 20/20 | `s1-575.json`, `s1-576.json` |
| Isolated environments | 20 declared; 11 platform-supported on Windows; 9 Linux-only with `platform_note` | `/api/environments` |
| Resources | 20 declared; per-unit planned/downloaded bytes, cancel, resume, link | `s8-573.json`, `/api/resources` |
| Local execution | S1, S6, S7 (`describe`/`zscore`) complete; S8 cancel/resume green | `s7-local-575.json`, `s8-573.json` |
| Remote (SSH) execution | S1/S2 (library match), S7 numeric match, force reinstall, pool force-stop | `remote-s7-573c.json`, `remote-force-573.jsonl` |
| MCP | 147 tools, glossary, `operon_environments_prepare` | `s6-575.json` |
| Release | Windows installer + payload, GitHub release with digest verification | Release `v5.12.73` |
| Library audit | L0 static audit only (6,173 hypotheses skipped by design) | `verification/operator-audit-2.6.22/` |

---

## 5. Gap analysis (observed in the 5.12.71 → 5.12.73 rounds)

Grouped by domain; each gap became a numbered workstream item (Section 6).

**Environments and resources**

- Multi-GB weights dominate "readiness": 8 of 11 Windows-supported environments
  stay `incomplete` while weights download (bandwidth-limited, resumable but slow).
- 9 environments are Linux-only; the product states this, but offers no
  "run it on the remote host" shortcut from the environment card.
- `>5 GB` resources follow a defer-by-user rule; there is no first-class
  "adopt an existing tree via link" workflow in the UI.
- Install workers are serial per host; a failed install can leave staging
  directories that the user cannot clean from the UI.
- The remote environment worker has been observed to stall behind a leaked
  in-process slot (recovered by reinstall; root cause not yet closed).

**Remote transport**

- The Windows iOA tunnel (out of our control) resets SSH every 2–10 minutes;
  the platform must absorb reconnects rather than surface them as failures.
- Exchange inputs declared in a graph are rewritten but not uploaded (fixed in
  5.12.73 by falling back to plain local inputs; a real transfer step is still
  missing).
- The shared pool has had zombie-coordinator states (fenced by 5.12.73's
  force-stop and lease checks); long soak tests are missing.
- Remote environments lag the local ones: no diagnostics bundle, log plumbing
  is thin, and stale states persist after library upgrades.

**Workflow execution and data plane**

- `base_dir` semantics (relative to the server's working directory) are
  surprising; errors do not name the resolved path.
- Large-file streaming and spill paths are exercised only by a handful of
  operators; there is no matrix test across stages.
- Error taxonomy is inconsistent between engine, HTTP, MCP and remote
  (e.g. "Unknown coordinated task" naming defect).

**Operator library**

- Verification stops at L0 static audit. 1,079 operators × runtime behaviour
  (numeric tolerance, dimension semantics, edge cases) is unverified.
- Reader coverage across 105 formats has no sample corpus or round-trip suite.
- Platform-specific operators are documented ad hoc, not as machine-readable
  capability flags consumed by the UI/agent.

**Distribution and operations**

- Release builds are script-driven on one machine; no reproducible pipeline,
  no signing, no update channel, no rollback.
- Upgrade/downgrade across library and application versions is tested by hand.

**Documentation and tests**

- Docs are hand-written and accurate, but operator pages are generated without
  example validation; there is no link-check/snippet-compile gate.
- The E2E S1–S8 harness lives in ad-hoc scripts; it must become a first-class,
  versioned test target.

---

## 6. Workstreams and backlog

Conventions: priority **P0** = required for "GA-grade toolkit"; **P1** = needed
for full coverage; **P2** = polish. Intensity: **S** < 1 person-week (pw),
**M** 1–3 pw, **L** 3–8 pw, **XL** > 8 pw. Estimates assume one experienced
engineer, existing fixtures, and no GPU-dependent verification.

### W1 — Environments and resources

| ID | Task | Outcome / acceptance | Pri | Est |
| --- | --- | --- | --- | --- |
| T1.1 | Declarative platform capability matrix | Every environment/operator carries `supported`, `platform_note`, and a reason in `/api/environments` and MCP; UI renders terminal `unsupported` without user action | P0 | 2 pw (M) |
| T1.2 | Resource manager completion | Per-unit `planned_bytes/downloaded_bytes/percent/ETA/current`, mirror configuration, chunked resume, checksum verification, and a `link` adoption flow in UI; cancel leaves a resumable `.part` | P0 | 6 pw (L) |
| T1.3 | Environment installer hardening | Crash-safe commit (already), per-env isolation locks, retry/backoff, parallel lanes with admission control, remote parity, and a "clean staging" UI action | P0 | 5 pw (L) |
| T1.4 | Large-resource policy and adoption | `deferred-by-user` / `external-blocked` terminal states with evidence; `operon resource link` documented and UI-exposed; >5 GB deferred without blocking the round | P0 | 3 pw (M) |

### W2 — Remote transport

| ID | Task | Outcome / acceptance | Pri | Est |
| --- | --- | --- | --- | --- |
| T2.1 | SSH resilience layer | Heartbeat + reconnect with backoff; ops idempotent; transfers resumable (rsync/sftp chunking); a 30-minute flapping test leaves the remote usable | P0 | 8 pw (L) |
| T2.2 | Exchange inputs staging | `exchange_inputs` uploads local files to the remote task root with hashes before submit; server-side roots honored; 422 gone | P0 | 3 pw (M) |
| T2.3 | Pool lifecycle and leases | Coordinator lease with liveness, `stop`/`stop?force=true` semantics, `pool status` truthful; soak test with kill -9 zombies | P0 | 6 pw (L) |
| T2.4 | Remote parity and diagnostics | Remote env prepare/logs/diagnostics bundle; stale-state recovery after library upgrade; parity check in acceptance | P1 | 6 pw (L) |

### W3 — Workflow execution and data plane

| ID | Task | Outcome / acceptance | Pri | Est |
| --- | --- | --- | --- | --- |
| T3.1 | Durable job model | Submit→exec→artifacts with retry/resume, checkpoint manifest, cancellation semantics | P1 | 8 pw (L) |
| T3.2 | Large-data streaming matrix | Streaming/spill protocol tested across representative stages (alignment, structure, tables) under memory admission | P1 | 8 pw (L) |
| T3.3 | Input resolution semantics | `base_dir`/roots resolved path in errors; absolute/relative/symlink rules documented and tested | P0 | 3 pw (M) |
| T3.4 | Error taxonomy | One structured error envelope (code, cause, next action, evidence) across engine, HTTP, MCP, remote | P0 | 3 pw (M) |

### W4 — Operator library coverage and correctness

| ID | Task | Outcome / acceptance | Pri | Est |
| --- | --- | --- | --- | --- |
| T4.1 | L1 runtime harness for all operators | Fixtures + golden outputs + tolerances; `operon registry verify --level 1` runs a slice nightly; coverage dashboard tracks % L1-pass | P1 | 12 pw (XL) |
| T4.2 | Top-150 priority operators deeply validated | Numeric/edge-case tests with independent recomputation for the 150 most-used operators | P1 | 6 pw (L) |
| T4.3 | Reader corpus and round-trip suite | One sample per format (105) with round-trip and header-variant tests | P1 | 8 pw (L) |
| T4.4 | Capability flags | Machine-readable support notes per operator (platform, memory, input kinds) consumed by UI and agent | P2 | 3 pw (M) |

### W5 — UX and management console

| ID | Task | Outcome / acceptance | Pri | Est |
| --- | --- | --- | --- | --- |
| T5.1 | Environments/resources dashboard truth | UI mirrors API states, progress, bytes, reasons; bulk actions | P0 | 3 pw (M) |
| T5.2 | Remote setup wizard and diagnostics | Guided profile, trust, install with retry and a one-click diagnostics bundle | P0 | 3 pw (M) |
| T5.3 | Job monitoring | Live logs, cancel, retry, artifacts in UI | P1 | 2 pw (M) |
| T5.4 | Guided self-test | In-app S1–S3 smoke test on first run | P2 | 2 pw (M) |

### W6 — Distribution and release engineering

| ID | Task | Outcome / acceptance | Pri | Est |
| --- | --- | --- | --- | --- |
| T6.1 | Reproducible build pipeline | `build.ps1/py` produces payload, installer, SBOM, provenance in CI; bit-identical rebuild check | P0 | 3 pw (M) |
| T6.2 | Signing and update channel | Code signing, signed update metadata, rollback to N-1 | P1 | 5 pw (L) |
| T6.3 | Install/upgrade matrix | Fresh install, upgrade from N-1/N-2, downgrade, repair after a broken update | P0 | 3 pw (M) |
| T6.4 | SBOM and license gate | SBOM per release; license allow-list checked in CI | P2 | 1 pw (S) |

### W7 — Quality infrastructure and CI

| ID | Task | Outcome / acceptance | Pri | Est |
| --- | --- | --- | --- | --- |
| T7.1 | CI matrix | Windows/Linux/macOS unit+contract jobs, coverage gate | P0 | 2 pw (M) |
| T7.2 | E2E harness as a product | Versioned `operon-e2e` CLI (S1–S8) with dockerized SSH target and nightly run; results archived | P0 | 6 pw (L) |
| T7.3 | Flake control and perf baselines | Quarantine workflow, latency/memory baselines, regression alarms | P1 | 3 pw (M) |
| T7.4 | Chaos tests | Network flap, disk full, kill -9, cancel races, mid-download truncation | P1 | 3 pw (M) |

### W8 — Documentation system

| ID | Task | Outcome / acceptance | Pri | Est |
| --- | --- | --- | --- | --- |
| T8.1 | Information architecture refresh | docs/README as the index; roles, references, generated pages; every page owned | P1 | 2 pw (M) |
| T8.2 | Generated docs validation | Operator/Reader pages generated in CI; examples executed; broken links fail the build | P1 | 2 pw (M) |
| T8.3 | Task guides | Install, remote setup, environments, resources, troubleshooting, limits — each with an acceptance checklist | P0 | 2 pw (M) |
| T8.4 | Doc CI | Link checker, snippet compile, version stamping | P1 | 1 pw (S) |
| T8.5 | ADR and changelog discipline | `docs/design/adr/` template; changelog entries mandatory per change | P2 | 1 pw (S) |

### W9 — Security and compliance

| ID | Task | Outcome / acceptance | Pri | Est |
| --- | --- | --- | --- | --- |
| T9.1 | Credential handling | Keys via OS keyring; no plaintext in profiles; audit of token paths | P1 | 2 pw (M) |
| T9.2 | Execution trust policy | Explicit allow-list for script operators/plugins; sandbox notes | P1 | 3 pw (M) |
| T9.3 | Audit log and provenance | Durable record of installs/jobs/artifacts with checksums | P2 | 1 pw (S) |

---

## 7. Roadmap

| Phase | Duration | Contents | Exit criterion |
| --- | --- | --- | --- |
| **M0 — Harden** | 4 weeks | 5.12.73 fixes (already shipped) + T1.1, T2.1, T2.3, T3.3, T3.4, T7.1, T8.3 | Flapping remote keeps working; errors name their cause; S1–S8 green locally and remotely |
| **M1 — Remote GA** | 8 weeks | T1.2, T1.3, T1.4, T2.2, T2.4, T5.1, T5.2, T6.1, T6.3, T7.2 | New host goes from profile → env → job without manual steps; release built in CI |
| **M2 — Coverage** | 12 weeks | T4.1, T4.2, T4.3, T4.4, T3.1, T3.2, T8.1, T8.2, T8.4 | ≥80% of operators L1-passing; readers round-trip green |
| **M3 — GA polish** | 8 weeks | T5.3, T5.4, T6.2, T6.4, T7.3, T7.4, T9.x, remaining P2 | Signed builds, soak tests, docs coverage gate, zero unexplained blockers |

Staffing assumption: 2–3 engineers plus a part-time data/test owner;
estimates scale roughly linearly with staff. With 3 engineers the P0 subset
lands in ~5 months, full GA in ~11 months.

---

## 8. Acceptance model

**Per-task acceptance.** Every task ships with: code, unit tests, one
integration test, a doc page or doc section, and a machine-readable evidence
file (JSON) referenced from the release notes.

**GA gate (all must hold).**

1. S1–S8 pass on a clean Windows install and a force-reinstalled Linux remote,
   with a fresh instance and no code edits between the two halves.
2. Every declared environment and resource is in a terminal state with a
   reason (`ready` / `incomplete` / `unsupported` / `deferred-by-user` /
   `external-blocked`); no `unknown`, no silent queue.
3. The blocker list contains no product defects; residual items are external
   (network, host toolchain, license) and carry evidence.
4. Install, upgrade from N-1, downgrade and repair all pass from release assets.
5. Docs: every public API/tool has a page; examples execute in CI.
6. A 24-hour soak (local + remote) shows no leaked locks, pools or downloads.

---

## 9. Test architecture (how iteration stays safe)

```
tests/
  unit/            # fast, isolated; < 2 min total
  contracts/       # graph contracts, schemas, error envelopes (golden JSON)
  integration/     # per-operator, small fixtures, numeric tolerances
    operators/     # generated from descriptors; one dir per family
    readers/       # one sample per format
  e2e/             # S1-S8 scenarios, local and remote (dockerized SSH target)
  fixtures/        # tiny deterministic inputs; large data fetched by resolver
  golden/          # expected outputs + tolerance metadata
```

Rules that make the pyramid work:

- **Deterministic fixtures.** Synthetic data ≤ 1 MB with fixed seeds; large
  resources are referenced by URL + checksum, never committed.
- **Tolerance policy.** float32 pipelines 1e-6 relative, float64 1e-9, exact
  algebra 1e-12; per-operator overrides recorded in the golden metadata.
- **Contract-first.** Graph JSON, error envelope and artifact manifests are
  snapshot-tested; any shape change needs a version bump and a migration note.
- **E2E as a product.** `operon-e2e` (T7.2) is the same harness this round used
  (S1–S8 scripts), promoted to a versioned CLI with a JSON report and a
  nighty CI run.
- **Evidence discipline.** Each run writes `results/<request_id>/`, a
  `report.md`, a `verdicts.json` and a `receipt.json`; releases link them.

---

## 10. Documentation architecture

- **Entry point:** `docs/README.md` by role (agent, user, power user,
  contributor, maintainer) — already exists; add "Limits and platform matrix".
- **Reference pages:** hand-written guides per capability (install, remote,
  environments, resources, limits, troubleshooting).
- **Generated pages:** per-operator and per-Reader pages from descriptors, with
  example inputs validated in CI (T8.2).
- **Design records:** `docs/design/adr/` ADRs for contracts, terminal states and
  transport; immutable once accepted.
- **Release records:** `docs/releases/<version>.md` + handover/coverage docs;
  every release links its evidence matrix and known limits.
- **Doc CI (T8.4):** relative-link check, code-snippet compile, version stamp
  check, and a "no dead tool names" lint against the registry.

---

## 11. Release engineering

- Build pipeline as code (T6.1): frontend → runtime → payload → installer →
  checksums → SBOM → provenance; reproducible on a clean machine.
- Versioning: application `5.x`, library `2.x` with its own tags; the payload
  records both; `installation.json` is the authority on what is installed.
- Publishing: tag + GitHub release with four assets and digest verification
  (already exercised for 5.12.72 and 5.12.73); add an automated post-publish
  download check (ranged and full) to CI.
- Compatibility: upgrade from N-1 and N-2, downgrade, repair; library
  forward-minimum enforced by the builder.

---

## 12. Security and compatibility

- No credentials in the repository; profiles reference OS keyring entries
  (T9.1). The current round stored a test key path only on the build machine.
- Script operators/plugins are trusted code: install and run require explicit
  user intent; the UI states this at install time (T9.2).
- Least surprise for data: inputs stay in user-provided roots; empty-portable
  exports contain no user data unless explicitly included.
- Cross-platform: Windows client (shipping), Linux remote (shipping); macOS and
  Linux desktop clients are P1/P2 (T7.1, T6.2).

---

## 13. Risks

| Risk | Impact | Mitigation |
| --- | --- | --- |
| Multi-GB weights and slow links dominate readiness time | Users see `incomplete` for hours | T1.2 progress/ETA + link adoption; document expected sizes |
| Third-party hosts/tunnels reset connections | Remote jobs fail mid-flight | T2.1 resilience layer; retries bounded and logged |
| Conda/GCC toolchain variance on remote hosts | Some environments cannot build | T1.1 platform matrix; prefer wheels; document host prerequisites |
| Operator library grows faster than verification | "Complete" claim erodes | T4.1 harness + coverage gate in CI; block new operators without L1 slice |
| Windows-only client | Platform lock-in | T7.1 CI on Linux/macOS; desktop packaging backlog |

---

## 14. Traceability from the 5.12.71–5.12.73 rounds

| Recorded item | Status | Task |
| --- | --- | --- |
| P0-1 remote install interrupted by tunnel resets | error text + retry fallback shipped | T2.1 |
| P0-2 `pool/stop` reported success without stopping | fixed in 5.12.73 (dual-target stop, force semantics) | T2.3 (soak) |
| P0-3 `exchange_inputs` not transferred | fallback shipped; real staging pending | T2.2 |
| P1-6 resource `link` unit-prefix defect | fixed in 5.12.72 | T1.2/T1.4 |
| P1-7 truncated download deleted the partial file | fixed in 5.12.73 (`.part` retained) | T1.2 |
| P1-8 mamba solve killed by 60 s watchdog | fixed in 5.12.73 | T1.3 |
| P1-9 environment replacement WinError 5 | fixed in 5.12.73 (retry + sweep) | T1.3 |
| P1-10/B142 promote race | fixed in 5.12.73 (state self-heal) | T1.3 |
| P2-11 resource size unit mismatch (>5 GB deferred) | open | T1.4 |
| P2-12 download progress missing planned bytes | fixed in 5.12.73 (expected/planned bytes) | T1.2 |
| P2-14 MCP "Unknown coordinated task" wording | open | T3.4 |
| 9 environments Linux-only | documented with platform notes | T1.1 |
| Operator audit only L0 | open | T4.1/T4.2 |

---

## 15. Effort summary

| Workstream | Person-weeks | Priority mix |
| --- | --- | --- |
| W1 Environments and resources | 16 | P0 |
| W2 Remote transport | 23 | P0/P1 |
| W3 Workflow and data plane | 22 | P0/P1 |
| W4 Operator library coverage | 29 | P1 |
| W5 UX and console | 10 | P0/P1 |
| W6 Distribution and release | 12 | P0/P1 |
| W7 Quality infrastructure | 14 | P0/P1 |
| W8 Documentation system | 8 | P0/P1 |
| W9 Security and compliance | 6 | P1/P2 |
| **Total** | **140 pw** | |

**P0 subset** (GA-grade toolkit without full long-tail verification): T1.1–T1.4,
T2.1–T2.3, T3.3, T3.4, T5.1, T5.2, T6.1, T6.3, T7.1, T7.2, T8.3 ≈ **62 pw**.
At two engineers that is roughly one quarter; at three, about nine weeks.

**Full GA** (all P1/P2): ≈ 140 pw, i.e. ~12–14 months with one senior engineer
or ~5–6 months with three, excluding parallel long-tail operator work owned by
domain contributors.

---

## Appendix A — Backlog tracking

A machine-readable copy of Section 6 lives in
[`backlog-5.12.73.json`](backlog-5.12.73.json): `{id, workstream, priority,
intensity, estimate_pw, outcome, acceptance, depends_on}`. Iteration tooling
(issue sync, dashboards) can consume it unchanged; keep the ids stable when
splitting tasks.

## Appendix B — Definitions

- **Terminal state**: a state a user or agent can act on without waiting
  (`ready`, `incomplete` + reason, `unsupported` + platform note,
  `deferred-by-user`, `external-blocked`).
- **Evidence file**: a JSON artifact under `results/<request_id>/` or
  `e2e-rerun-*/` that a reviewer can re-check without re-running the step.
- **L0/L1**: L0 = static descriptor/contract audit; L1 = runtime execution of an
  operator against fixtures with numeric comparison.
