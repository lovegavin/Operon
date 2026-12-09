# Implementation review: sandbox-capsule design (2026-12-10)

Scope: `docs/design/sandbox-capsule.md` (351 lines) and `docs/design/sandbox-capsule.zh-CN.md`
(244 lines) mapped onto the code at `629cc29d9 Clarify workspace and sandbox boundaries`.
Read-only audit; no source or design file was modified.

## 1. Conclusion

**Feasible, but not as a greenfield subsystem.** Roughly 55-65% of the required mechanics already
exist, split across two stacks that the document implicitly assumes are one:

* legacy local jobs: `src/web/service.py` -> `.studio/jobs/<id>/task.yaml` +
  `plugins.lock.json` + `parameters.json`, per-step `operon/env_worker.py` launched from
  `operon/environments.py:690`, environments managed by `operon/environment_install.py`
  (pip/conda venv in `data/environments/<name>` + `receipt.json`);
* new portable/pool path: `operon/environment_store/` (content-addressed generations,
  `service.py:33`, `builders.py:216`, `acquisition.py:42`), `operon/execution/unit_executor.py:150-240`
  (bind generation -> materialize -> bootstrap -> `worker_main`), `operon/cluster/` (Postgres
  scheduler with `Dispatch`/`Observation`/`AdmissionLimits`), `operon/portable.py` +
  `operon/export/` (standalone bundle with `run.json`).

Writing a third environment model and a fourth receipt format is the main way this project fails.
A build that reuses `EnvironmentStore` for §10 locks, `export/collector.py` for §9 slicing,
`env_worker.py` for §11 execution and `remote/transfers.py` for §13 transport is a 2-3 month,
1-2 engineer effort. A build that follows the document literally, as new code beside these,
is 4-6 months and will leave three environment managers and two execution ledgers.

Biggest implementation risks, ranked:

1. **Environment semantics collision (§10).** The document says "an environment is a lock, not a
   virtualenv". The live local path *is* a virtualenv with a receipt
   (`operon/environment_install.py:338,353`), and `src/web/environment_api.py:203` reports status
   from that receipt. The portable path already has lock-like generations
   (`operon/environment_store/service.py:63-105`) but no pool. Implementing §10 without retiring or
   aliasing one of these makes "healthy environment" mean three different things.
2. **Receipt as the only channel (§7/§12).** Today there are at least four progress ledgers:
   `job.json` (`src/web/service.py:900-912`), `.studio/executions/exec-*/job.json` +
   `events.jsonl` (`src/web/execution.py`), per-step JSON (`src/task/runner.py:159`) and cluster
   `Dispatch`/`Observation` (`operon/cluster/receipts.py`). The doc's receipt is append-only with a
   sha chain, which none of these are; replacing them silently breaks the control API, progress
   polling and the execution UI.
3. **Remote protocol conflict (§13).** `operon/remote/protocol.py` is a framed opaque SSH RPC
   (VERSION=1), `transfers.py` is a chunked content-addressed store, and `provision.py:563` already
   deploys `managed-v1`. §13's reservation + single streamed `PUT tar.gz` + "chunked out of scope"
   contradicts `AGENTS.md` item 5 ("preserve resumable transfers") and would either duplicate or
   bypass `TransferStore`.
4. **Library policy conflict (§15).** The document says the application ships no operator library;
   `AGENTS.md` states the bundled operator library is integrated on main and recorded per release.
   This is a product decision, not an implementation detail, and it blocks M2 operator slicing.
5. **Job directory is load-bearing.** `src/web/service.py` uses the job directory as the
   idempotency key (`request_id` -> `req-<sha24>`) and as `reservation_key`
   (`reservation_key=str(directory.resolve())`). Moving capsules to `workspace/sandboxes/` while
   leaving `.studio/jobs` as the app-side index is fine; moving the ledger itself is not.

## 2. Section-by-section correspondence

Legend: effort S = <3 days, M = 1-2 weeks, L = 3+ weeks (one engineer familiar with the code).

| Doc | Existing implementation (file:line) | Gap | Effort | Risk |
|---|---|---|---|---|
| §1 terms / slot | `operon/env_worker.py` is the only per-step host process (`environments.py:690`); `operon/isolation.py` proxies readers | "slot" is not a named component; no slot ABI, no sandbox-facing entry point | S | low |
| §2 version vectors | `operon/remote/handshake.py` (protocol/catalog/engine/library capabilities); `operon/installation.py:29` app version | No `SLOT_ABI` / `SANDBOX_SCHEMA` / `REMOTE_PROTOCOL` triple, no accept rule for three majors; handshake fields are additive-safe | S | low |
| §4 local layout | `operon/installation.py:29` (`versions/<version>`); `operon/environments.py:132,416` (stable root); `remote/provision.py:563` (`managed-v1`) | `<ver>-<sha12>` naming, `current` junction, `data/pool/`, `data/installation.json`, workspace locator file all absent; existing `installation.json` lives at app root | M | medium (migration) |
| §5 workspace / sandbox sibling | `.studio/{jobs,executions,workflows}` exist (`.studio/jobs`, `.studio/executions` empty on this host); `src/web/service.py:886-903` freezes a job | No `workspace/sandboxes/<id>/`, no `.operon-workspace.json`; job dir is mutable and app-owned, not freeze-then-run | M | medium |
| §6 capsule layout | `task.yaml` + `plugins.lock.json` + `parameters.json` + graph in `job.json`; `operon/portable.py:176` + `export/kernel.py:77` produce a runnable bundle with `run.json` | No `sandbox.json`, `steps/<NN>-<op>/`, `inputs/<node>/`, `receipt.jsonl`, `.sha/`, `sdk/manifest.json`; layout is a new contract | L | high |
| §7 identity + receipt + sha chain | `job.json` status/progress; `events.jsonl`; cluster `Dispatch`/`Observation` (`operon/cluster/receipts.py`) | No `sandbox_id` content hash, no monotonic `seq`, no cumulative `sha_chain`, no single-writer rename/snapshot | M | high (concurrency/atomicity) |
| §8 input migration | `src/web/graph.py:79` `input_path` enforces `input_roots`; `operon/storage/inputs.py:54` resolve + `:106` verify (mtime/size, explicitly "not a content digest"); `operon/readiness.py:217` caches stamps | Inputs are referenced in place and only stat-verified; no copy into `inputs/<node>`, no `inputs.json` origin/sha, no symlink-by-content | M | medium |
| §9 operator slicing | `plugins.snapshot`/`pin` (`service.py:859-860`); `operon/export/collector.py:93` (`collect`, `kernel_files`, `module_file`); export `validate_coverage` | Slicing exists for portable export, but not "only used nodes", no `platforms.json`, no per-file sha manifest for sidecars | M | medium |
| §10 pools + locks | `operon/environment_install.py` (venv + `receipt.json`, `:334-353,611,650`); `operon/environment_store/service.py:33` + `builders.py:216` + `acquisition.py:42` (uv CPython, conda pack); `src/resources/provision.py:332` | No `data/pool/{interpreters,dependencies,resources}`, no manifest with `tag/platforms/urls/sha256/proxy`, no `environment.lock.json`; "lock not venv" conflicts with live receipt semantics | L | high |
| §11 step execution | `operon/env_worker.py` (request.json -> import -> `Context` -> `result.json`); `environments.py:685,690`; `operon/execution/unit_executor.py:150-240` (materialize, bootstrap, `prepared.json`); `worker_main.py` | Executor does not read `sandbox.json`, does not extract operator source to a temp work dir, does not inject frozen params/inputs, writes no step sha; `worker_main` requires `task.yaml` | L | high |
| §12 recovery | `unit_executor._restore` revalidates plan/attempt/fence/generation (`environment_unverified`, `recovery_required`); `tests/test_cluster_recovery.py`, `test_environment_step_cancel.py` | No interrupted/corrupted classification against a per-step sha chain, no "re-execute clearing later steps", no receipt-based cancel semantics | M | high |
| §13 remote protocol | `operon/remote/protocol.py` (framed SSH RPC, VERSION=1); `handshake.py` (readiness, `_stamp`); `transfers.py` (chunked, content-addressed); `provision.py:563` deploy; `operon/cluster/` scheduler | No reservation/`accept_token`, no single streamed PUT, no capsule return, no pool sync; existing transfer is chunked (opposite of §13) and cluster already owns dispatch | L | high |
| §14 install / switch | `provision.py:563` (`managed-v1`, `_retire_old_servers`), `install_linux.py:457`, `operon/library.py`, `operon/installation.py:96` | `versions/<ver>-<sha12>` + verified `current` switch + keep previous + uninstall flags; no receipts list per install | M | medium |
| §15 operator releases | `operon/library.py` inventory/compare/install_selected; `remote/library.py`; seed library shipped in repo | Pinned archive + `requires{slot_abi,sandbox_schema,platforms,python_tags}` + shell-side platform filter + "switch library without touching capsules"; conflicts with current shipped-seed policy | L | high (policy) |
| §16 capability parity | none: no `operon/capabilities.py`, no registry JSON, no `tests/test_capability_parity.py` | Whole registry + test + surfaces (HTTP/CLI/MCP/UI) | M | medium |
| §17 isolation L1 | `operon/env_worker.py`, `operon/isolated_worker.py` (101 lines), `operon/execution/containment.py` | L1 largely exists; needs sanitized env/cwd guarantees documented and tested, L2/L3 explicitly out | S | low |
| §18 compat matrix | `handshake.runtime_identity`/`runtime_compatible`, `installation_readiness` | Three-major accept/reject table + `needs_pools` result code | S | low |
| §19 milestones | see §5 below | ordering mostly correct, M2/M3 underestimated | - | - |
| §20 acceptance | `tests/test_portable_kernel_v1.py` proves a bundle runs without the library; cluster e2e | No capsule fixtures, no tamper test, no cross-platform fixture | M | medium |
| §21 out of scope | consistent with current cluster/container absence | none | - | - |

## 3. Reusable as-is (do not rewrite)

* `operon/env_worker.py` request/result protocol is already a clean step ABI (request.json in,
  result.json out) and is the natural §11 executor body; it only lacks a capsule layout reader.
* `operon/environment_store/acquisition.py:42` `standalone_python` already downloads a
  uv-managed standalone CPython and probes os/arch; this is exactly §10 "interpreters independent
  of the app runtime". `builders.py:216` `LockedArchiveBuilder` + `canvas.py:213` already verify and
  seal content-addressed archives.
* `operon/export/collector.py:93` + `export/service.py:62` already walk a plan, copy operator
  modules (`module_file`), and record a manifest; `export/planner.py:11` decides bindable units.
* `src/web/graph.py:79` `input_path` already rejects paths outside `settings.input_roots`; reuse it
  in the builder instead of writing a second path policy.
* `operon/remote/transfers.py` and `provision.py:139` `Shell.upload` already move bytes with sha
  verification and resume; they are better than §13's single PUT.
* `operon/cluster/receipts.py` `Dispatch`/`Observation` + `repository.py` canonical run digest
  (`crun-`) are the only existing append-only-ish attempt-state records; reuse the vocabulary
  (states, attempt ids, fences) so M5 does not invent a fifth state machine.

## 4. Hidden couplings that will bite

1. `src/web/service.py` idempotency and admission reservation are keyed on the job directory
   (`request_id` -> `req-<sha24>`, `reservation_key=str(directory.resolve())`). Relocating/renaming
   job dirs breaks replay protection and admission release.
2. `src/web/environment_api.py:203` reads `environment_install.receipt(name)` for `created_at`;
   `operon/pool_service.py` acquires environments through `EnvironmentStore`. Two environment
   identities already coexist; a third (capsule lock) must be mapped, not added.
3. `operon/storage/inputs.py:106` verifies mtime/size only and says so in a comment. Reusing it for
   §8 sha256 integrity is unsound; the builder must hash at copy time.
4. `operon/execution/unit_executor.py` requires a granted admission (memory/cpu) before spawning;
   a capsule slot that runs outside the pool violates that invariant or must carry an explicit
   `sandbox` admission mode.
5. `operon/execution/worker_main.py` reads `task.yaml` and a plugins lock; a capsule with no
   `task.yaml` cannot reuse it unchanged - either synthesize `task.yaml` in the capsule or add a
   capsule manifest branch in `worker_main`.
6. `operon/remote/provision.py:563` adopts legacy 5.x environments and retires old servers; any
   §13 handshake change must stay additive over protocol VERSION=1 or bump it, and the provision
   adoption path must keep working.
7. `src/resources/provision.py:332` expects `operon/resources.json` (absent here); resource
   provenance today comes from workspace `resources.json` written by
   `src/web/resource_api.py`. §9/§10 "resources addressed by sha in pools" needs a translation
   layer, not a new file name.
8. Platform rules (§9) have no home today: `compile_graph` does not record platforms, and
   `src/task/manifest.py` has no `platforms` key. Adding it touches the manifest schema, the
   route/operator catalog and `require_files` validation.

## 5. Minimal viable M1 (pools + locks) file list

New files (all under `operon/pools/` so the subsystem is testable without web/cluster):

* `operon/pools/__init__.py` - public surface: `PoolIndex`, `Lock`, `materialize`.
* `operon/pools/manifest.py` - entry schema `{kind, id, version, tag, platforms, urls, sha256,
  proxy}`, strict validation, canonical JSON digest; reject unknown kind/duplicate id.
* `operon/pools/index.py` - pool root resolution (`data/pool`), layout
  `interpreters/<tag>/<build>/`, `dependencies/<eco>/<name>/<ver>/<sha>/`, `resources/<name>/<sha>/`,
  lookup by (kind,id,version,sha) and reverse index file.
* `operon/pools/download.py` - try `urls` in order, honor `proxy`, write `.part`, resume by
  `Range`, verify sha256, atomic rename; reuse the retry/stream logic from
  `src/web/resource_api.py:_download` (around line 1155) and the `.part`/sha checks in
  `library/seed/.../resource_fetch.py`.
* `operon/pools/interpreter.py` - thin wrapper over
  `operon/environment_store/acquisition.py:42` `standalone_python`; records `{tag, build, sha256,
  sys.version}` under `interpreters/<tag>/<build>`.
* `operon/pools/lock.py` - build/parse/verify `environment.lock.json`
  (`{name, interpreter{tag,build,sha256}, dependencies[{name,version,sha256}],
  resources[{name,sha256,link}], imports[], platforms}`); digest the lock; `verify(root)` runs
  import checks and file shas; this is the only place "environment = lock" is defined.
* `operon/pools/materialize.py` - materialize a lock into a run dir (symlink or copy), order
  capsule-local first, pool second, app last; raise `unsupported_platform` / `sha256_mismatch` /
  `missing_pool_entry` with actionable payloads.
* `tests/test_pools_manifest.py`, `tests/test_pools_download.py` (resume/sha/proxy/offline),
  `tests/test_pools_lock.py` (verify, tamper, platform matrix), `tests/test_pools_interpreter.py`
  (skip when offline).

Touched files (minimal, keep additive):

* `operon/installation.py` - one helper for `<app>/data/pool` (do not move the app tree yet).
* `src/web/resource_api.py` - optional read-only endpoint exposing pool entries; the existing
  manifest/download routes stay.
* `docs/coverage/arch-review-impl-2026-12-10.md` (this file) and the design doc index only.

Deliberately **not** in M1: `sandbox.json`, any `workspace/sandboxes/` write path, receipt/sha
chain, remote changes. M1 must be shippable with zero behaviour change to jobs/executions.

## 6. Interfaces and tests likely to break

| Change | Breaks |
|---|---|
| Receipt becomes the only progress channel | `src/web/service.py` job status readers; `src/web/execution.py`; control API clients; `tests/test_control_api_unknown_job.py`, `tests/test_execution_api.py`, `tests/test_execution_progress.py`, `tests/test_coordinator_job_service.py`, UI polling |
| Environment status from lock instead of venv receipt | `src/web/environment_api.py:203`; `tests/test_environment_api*.py`, `test_environment_install.py`, `test_environment_install_lock.py`, `test_environment_preparable.py`, `test_environment_queue.py`, `test_environment_promote.py`, `test_environment_reap.py` |
| `resources.json` replaced by pool manifests | `src/web/resource_api.py` manifest shape (`_manifest`, ~line 200) and download route (~line 2168); any client reading `workspace/tmp/resources.json` |
| §13 reservation/single-PUT transport | `tests/test_protocol_v2.py`, `test_transfers.py`, `test_remote_library.py`, `test_artifact_remote.py`, `test_bridge_remote_resources.py`; `operon/remote/server.py` RPC surface |
| Slot bypasses cluster admission | `tests/test_cluster_same_host_e2e.py`, `test_cluster_recovery.py`, `test_cluster_host_receipts.py`; executor invariants in `operon/execution/runner.py` |
| New `sandbox` verbs in shell/HTTP/MCP | capability parity test (to be created) must cover all four surfaces per `AGENTS.md` item 7; docs registry rebuild required |

## 7. Milestone ordering, blocking and migration

Critical path: **M1 -> M2 -> M3 -> M5**; M4 can run in parallel with M3 once `sandbox.json` is
frozen.

* M1 (pools+locks): independent, no data migration; can land first. 1-1.5 weeks.
* M2 (builder): depends on M1 lock IDs and on a frozen `sandbox.json`; reuses export collector for
  slicing. Freeze the schema before parallelising M2/M4. 2.5-3 weeks.
* M3 (slot): depends on M2 layout and M1 materialization; hardest part is hash chain + recovery
  semantics, not execution. 2.5-3 weeks.
* M4 (shell integration): depends on M2 + capability registry; needs registry rebuild and parity
  test, plus new HTTP routes. 1.5 weeks.
* M5 (remote): depends on M3 + M1 pool sync; must extend `handshake` additively and decide
  chunking policy against `transfers.py`. 3-4 weeks, highest uncertainty.

Data migration needed: (a) `data/environments/<name>` venvs -> locks + pool entries (dual-read
first, then a one-shot migration script); (b) `.studio/jobs` stays as the app ledger, new
`workspace/sandboxes/` is additive; (c) `workspace/tmp/resources.json` -> pool index (dual-read);
(d) installed `versions/<version>` -> `<ver>-<sha12>` only when `current` switching lands, which is
post-M4.

Total: ~2 months with two engineers if the environment model is unified; ~3-4 months if §10 is
implemented as a third model.

## 8. Decisions needed before coding

1. Is `EnvironmentStore` generation the canonical "lock", with `environment_install` reduced to a
   compatibility adapter? (Without this, §10 cannot be honest.)
2. Does the capsule replace `task.yaml`, or synthesize it for `worker_main`?
3. Does §13 supersede `TransferStore` chunking, or is the single-PUT a fast path over it?
4. Does the app stop shipping the operator library (document) or keep the bundled seed (AGENTS)?
5. Is a slot allowed to run without cluster admission (document implies yes; executor currently
   requires a grant)?

Evidence: reviewed `operon/env_worker.py`, `operon/environments.py`, `operon/environment_install.py`,
`operon/environment_store/{service,builders,acquisition,canvas,closures}.py`, `src/web/{service,
execution,environment_api,resource_api}.py`, `operon/planning/graph_compiler.py`,
`operon/planning/parameters.py`, `src/task/{manifest,runner}.py`, `operon/worker.py`,
`operon/isolation.py`, `operon/storage/inputs.py`, `operon/readiness.py`, `operon/remote/*`,
`operon/cluster/*`, `operon/execution/{unit_executor,runner,worker_main,containment}.py`,
`operon/{portable,installation}.py`, `operon/export/*`, plus `tests/` inventory (1054 files).
