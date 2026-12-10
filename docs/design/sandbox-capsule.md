# Sandbox Capsules and the Execution Protocol (Operon 6.0.0 design)

Status: revision 2.4 (2026-12-10). Normative protocol companions live in
`docs/design/protocols/`; the five specs are frozen as M0. Implementation of M1/M2/M2.5
may start after sign-off in section 22. The document is normative for behaviour; where it
and a protocol disagree, the protocol wins until this document is revised.

What changed in 2.4 (addresses audit-doc P0-1…P0-5 and audit-plan P0-01…P0-13): one plan
format (`manifest.json` + `graph.json`, `sandbox.json` is retired); one digest taxonomy
(five digests, section 7); asset store naming (`Operon-assets/`, `needs_assets`); one CF
set (CF-1…CF-22, section 17); transfer arithmetic restated with one adaptation rule
(section 13); capsule-carried SDK removed (D14 deleted); release scope split into 6.0.0
and 6.0.1 (D15); workspace relocation is an installer migration with rollback (D16).

Related: `docs/coverage/HANDOVER-2026-12-10.md` (sections 1, 6), `docs/design/test-spec-desktop.md`,
`docs/design/test-spec-sandbox.md`, `docs/design/agent_working_notes.md`.

## 0. Scope

The application ("shell") ships the UI, HTTP, CLI and MCP entries, the library and asset
management, the sandbox receipt and the run slot. The operator library is a separate
product with its own releases. A capsule is pure data; a run slot executes it locally or
remotely and does not need the operator library installed.

Compatibility between any two parties is decided by three protocol majors only
(`SLOT_ABI`, `SANDBOX_SCHEMA`, `REMOTE_PROTOCOL`). Application version and operator-library
version never gate execution.

## 0.1 Normative protocol companions

Five protocol specifications are normative and signed together with this document:

- `protocols/CAPSULE-MANIFEST-v1.md` — capsule identity, path grammar, canonical encoding, plan tree (sections 5–7).
- `protocols/RECEIPT-STATE-v1.md` — receipt line schema, states, lease, fencing, resume (sections 11–12).
- `protocols/SLOT-ABI-v1.md` — slot runtime, slot-owned SDK slice, step I/O (section 11).
- `protocols/REMOTE-CAPSULE-v1.md` — accept, reservation, adaptive transfer, return (section 13).
- `protocols/ASSET-MANIFEST-v1.md` — signed asset store (formerly called the pool), interpreters, dependency sets, resources (section 10).

## 1. Terms

| Term | Meaning |
| --- | --- |
| Shell | This code: API entries, asset store, receipts, run slots. |
| Run slot | Trusted host component shipped inside an application version tree; materializes environments and executes steps. |
| Operator library | Independently released operator packages, sidecars and declarations. |
| Sandbox / capsule | Directory tree holding one graph's frozen inputs, parameters, operator sources, environment lock and outputs; a capsule is its portable archive. |
| Plan tree | Immutable capsule content: `manifest.json`, `graph.json`, `inputs/**`, `operators/**`, `environment.lock.json`, `params/**`. |
| Receipt | `.operon/receipt/events.log`: the only progress channel. |
| Environment lock | The exact interpreter, dependencies and resources for one step. |
| Asset store | Content-addressed store of interpreters, dependency sets and resources shared by capsules. |
| Trust domain | The set of parties allowed to exchange sandboxes. Default: one operator; multi-tenant requires L2 isolation (section 17). |

## 2. Version vectors

| Vector | Plain meaning | Declared by | On mismatch |
| --- | --- | --- | --- |
| `APP_VERSION` | Version of the shell | Installer | Warning only |
| `SLOT_ABI` (major) | Plug shape: how operators are called, the `operon_sdk` symbol table, form/memory transfer, artifacts, errors, logging | Slot declares; capsule requires | Refuse: `needs_slot` |
| `SANDBOX_SCHEMA` (major) | Container format: `manifest.json`, `graph.json`, `environment.lock.json`, receipt `events.log` | Capsule writes; slot reads | Refuse: `schema_mismatch` |
| `REMOTE_PROTOCOL` (major) | Handshake, reservation, transfer, polling, cancel | Both ends | Refuse: `incompatible` |
| `SDK_VERSION` | Minor API version of `operon_sdk` | Slot-owned SDK slice | Diagnostic; its major is folded into `SLOT_ABI` |

**Slots are part of the application, never of the asset store.** One version tree may carry
several slot ABIs so old capsules keep running after an upgrade:

```
<APP_ROOT>/versions/<APP_VERSION>-<sha12>/slots/<slot_abi>/<slot_version>/
```

An installation bundles every ABI major it still supports, with the highest minor per
major. Within one major, slot changes are additive only; a capsule may pin a preferred
minor for reproducibility, and a missing pinned minor is an error.

All five protocol values live in one source (`operon/version.py`, planned for M1 and not present in this checkout, exposed through
`operon_version`). `scripts/check_version_consistency.py` covers five application places
today; it gains the five protocol values, the slot set and the N/N-1 compatibility matrix in
M1 (audit P1-07). `scripts/check_protocol_status.py` is the M1-0 gate for the freeze itself.

## 3. Goals, non-goals, trust model

Goals: capsules are self-contained; any compatible slot can run them; the shell observes
progress only through receipts; local and remote share layout, receipt format and
transport; slots, libraries and the asset store version independently of the shell.

Non-goals: container-grade isolation in 6.0.0; replacing the operator-library release
process; retaining every run (retention is explicit and capped, section 10).

Trust model:

| ID | Asset | Trust | Threat | Primary control | Gate |
| --- | --- | --- | --- | --- | --- |
| T1 | Capsule contents | Untrusted | Malicious `operators/` executes host code | Pre-execution digest verification, import audit, slot runs capsule code only in the operator subprocess; L2 before untrusted tenants | M2/M5 |
| T2 | Asset artifacts and manifest | Semi-trusted | Proxy/mirror substitutes artifact or hash | Ed25519-signed manifest, embedded keyring, TLS, host allowlist, downgrade floor, revocation | M1 |
| T3 | Remote accept token | Secret | Leak/replay | 32-byte random token, TTL ≤ 10 min, single use, bound to capsule sha and byte length, constant-time compare, never logged | M5 |
| T4 | Archive extraction | Hostile bytes | Path traversal, symlink, device, bomb | Safe extractor, absolute-path and `..` rejection, no links, compressed and expanded limits | M2/M5 |
| T5 | Receipt | Integrity | Forged progress, split brain | Lease with fencing token and heartbeat, epoch CAS anchor, `prev_sha256` chain, optional signed header and local anchor | M3 |
| T6 | Disk/CPU | Shared | Exhaustion | Per-workspace and global quotas, low-water GC, ENOSPC precheck, bounded concurrency | M1 |
| T7 | Versions | Deployed state | Silent downgrade | Newer schema than shell refused, pinned trees never pruned | M2.5 |

## 4. Local layout

```
<install parent>/
  Operon/                         APP_ROOT (removable)
    versions/<APP_VERSION>-<sha12>/
      slots/<slot_abi>/<slot_version>/   operon_slot/ + sdk/ + manifest.json
    current -> versions/<APP_VERSION>-<sha12>
    data/installation.json
    data/library/
    data/environments/<name>/environment.lock.json
    data/logs/
  Operon-assets/                  asset store (survives uninstall by default)
    interpreters/<id>/
    dependency-sets/<ecosystem>/<name>/<version>/<sha256>/
    resources/<name>/<sha256>/
    index/ assets/floor.json assets/keys.json
  workspace/                      user data (never touched by install/upgrade/uninstall)
    sandboxes/<sandbox_id>/
    .studio/
```

The asset store sits outside `APP_ROOT` because capsules and running slots depend on it;
deleting the application must not strand them. The installer default target is
`%LOCALAPPDATA%\Programs\Operon Studio`; `--install-dir` may move `APP_ROOT`, and the asset
store follows the same parent. `workspace/` is a sibling of `APP_ROOT`, never inside
`data/`; moving an existing installation from `data/workspace` to the sibling location is
an explicit installer migration with rollback (D16, M2.5).

An upgrade switches `current` and deletes the replaced version tree once the new version
verifies and commits; an aborted upgrade keeps it. A tree referenced by a running slot is
pinned and never pruned. The workspace
migration runs during M2.5 and never inside the plan tree.

## 5. Workspace and sandbox

The workspace is the user-visible working area and the home of `.studio/` (jobs,
submissions, workflows, configuration). A sandbox is not a hidden job directory: it is
`workspace/sandboxes/<sandbox_id>/`, freezing one graph's inputs, parameters, operator
slice and environment locks. The slot runs it; the capsule starts nothing. Deleting or
upgrading the application leaves existing sandboxes runnable.

## 6. Capsule directory and plan format

```
sandboxes/<sandbox_id>/
  manifest.json          steps, digests, slot requirements, sdk requirement, lock digest
  graph.json             graph structure (nodes, edges, ports)
  environment.lock.json  interpreter + dependencies + resources for every step lock used
  operators/<pkg>/       operator sources and sidecars, one copy, platform-neutral
  params/<step>/
  inputs/<node>/         Reader inputs copied at build time + inputs.json
  runs/<NN>-<op>/        outputs/, result.json, memory.json
  tmp/
  .operon/receipt/       events.log (append-only; the only progress truth)
  .operon/control.json   cancel_requested, epoch (written by the application only)
```

`manifest.json` is the only plan identity document (schema in CAPSULE-MANIFEST-v1 §7):

```
{schema:"capsule-manifest/1", capsule:{created_by, created_at, tool_version},
 graph_sha256:..., steps:[{step_id, operator, operator_sha256, params_sha256,
 inputs_sha256, effects:"pure"|"idempotent"|"external"}],
 slots:[{slot_abi, min_slot_version, platform}], sdk:{required_sdk_sha256},
 environment_lock_sha256}
```

`environment.lock.json` is the EnvironmentStore generation lock
materialized for every lock referenced by a step: `{lock_id, interpreter:{id, sha256,
python}, dependencies:[{name, version, wheel_sha256}], resources:[{id, sha256}],
platforms}`. There is no `sandbox.json` in 6.0.0; any document that still uses it is stale.

A capsule never stores an expected hash of itself. The identity record (`identity.json`),
`anchor.json`, `lease.json` and the local receipt shard live in
`<workspace>/.studio/capsules/<capsule_id>/` (CAPSULE-MANIFEST-v1 §3,
RECEIPT-STATE-v1 §1). The SDK is not capsule content: it ships inside the slot, and the
capsule declares the exact SDK build it requires (sections 7 and 11).

## 7. Identity, receipt, lease and resume

Normative: `protocols/CAPSULE-MANIFEST-v1.md` (identity, five digests) and
`protocols/RECEIPT-STATE-v1.md` (line schema, states, lease, resume).

### 7.1 Identity and the five digests

| Digest | Computed over | Stored where | Authority |
| --- | --- | --- | --- |
| `plan_sha256` | plan tree (section 6) with CAPSULE-PATH-v1 ordering | `identity.json` (outside capsule) | identity |
| `content_sha256` | plan tree, recomputed at observation time | `identity.json` | observation |
| `archive_sha256` | tar.gz bytes on disk | `identity.json`, transfer | transport only |
| `tree_sha256` | plan tree + run tree at checkpoints | receipt/anchor | progress |
| `step_sha256` | one step's declared outputs | receipt field `output_sha256` | resume |

`capsule_id` is `sbx1_` followed by `plan_sha256`. Identity is derived, never
self-declared; `manifest.json` contains no digest of itself. `identity.json`:
`{schema:"capsule-identity/1", capsule_id, plan_sha256, archive_sha256, size, created_at,
created_by, trust:"built-local"|"imported"|"returned", slot_abi}`; `trust` never becomes
`built-local` after import or return. The receipt's resume digest for a step is
`output_sha256 = step_sha256` of that step's declared outputs; there is no separate
per-step tree hash in 6.0.0.

Verification points (fail closed): before opening a capsule for execution; before every
step (recompute the plan digest of `operators/<pkg>`, `params/<step>/`, `inputs/<step>`,
including `environment.lock.json` content); after `import_capsule`/`capsule.return`.
Mismatch -> `capsule_identity_mismatch`; a returned capsule whose plan digest differs from
the sender's recorded value -> `capsule_content_violation`, quarantined untrusted. The
slot's `sdk/` tree hash must equal `manifest.sdk.required_sdk_sha256`; otherwise
`needs_slot` (never a silent fallback).

### 7.2 Receipt, states, lease, fencing

Receipt: `.operon/receipt/events.log`, append-only, one event per line, chained by
`prev_sha256`; `control.json` carries `cancel_requested` and the current `epoch`. Locally the
application is the sole writer and a slot only asks it to append; on the remote lane the remote
holder (executor) is the writer, with the same line schema and chain. Line schema and
digest formula are RECEIPT-STATE-v1 §2; step states are RECEIPT-STATE-v1 §3
(`dispatched`, `started`, `effect_begin`, `effect_committed`, `succeeded`, `failed`,
`cancelled`, `interrupted`, `recovery_required`, `superseded`).

Run-level events are exactly RECEIPT-STATE-v1 §3: `run_started`, `run_completed`,
`run_failed`, `run_cancelled`, `run_superseded`, with `step_id:null` in the common line format.
`run_started` records `executed_by {app_version, slot_abi, slot_version, sdk_sha256}` (field
defined in RECEIPT-STATE-v1 §2). The application advances `anchor.json` after acknowledging a line;
the anchor is the only truncation detector.

Lease and fencing: the application issues leases, never the holder;
`anchor.json` advances `epoch` with an `(epoch, head_seq)` compare-and-set (it retains `head_sha256` for chain verification),
so a stale epoch cannot commit. Every line carries the epoch; readers reject a line whose
epoch is lower than the anchor's epoch (`receipt_stale_epoch`). A live holder heartbeats;
takeover freezes the old epoch, verifies the chain and marks the run `interrupted`. At most
one epoch is active at a time.

### 7.3 Resume and cancel

Resume from the longest consistently verified prefix (contiguous, hash-chained,
epoch-valid, `seq <= anchor.head_seq`); steps after it are marked `unverified` and re-run,
never deleted, so a validated step is never repeated because a later one broke. A step with
`effects:"external"` interrupted between `effect_begin` and `effect.committed` requires an
explicit `retry_unsafe` decision (`resume_unsafe_effect`); it is never auto-replayed.
Cancellation: only the lease holder writes `cancelled`; a local cancel writes
`cancel_requested` and never `cancelled` when the holder is unreachable, and reconciles on
next contact. If the holder is gone, the application writes `superseded` instead.

## 8. Input migration

For every Reader input in the frozen graph, the shell resolves the path against the input
root chosen once by the user and copies the referenced file or directory into
`inputs/<node>/`. Symlinks are resolved by content. The copy computes sha256 (the existing
`storage/inputs.py` check compares only mtime and size and must not be used) and writes
`inputs.json` with origin, size and sha256. Upstream artifacts are not copied; they are
produced inside the sandbox. Paths outside the input root are rejected rather than silently
copied. Legacy inputs use the same resolution during migration, so there is no separate
"provenance" heuristic.

## 9. Operator slicing and platforms

The frozen graph determines the operator packages needed. The builder copies only those
packages and sidecars into `operators/` and records each file's sha256 in the plan digest.
Operator sources are platform-neutral and stored once.

Platform rules appear in three places: `operators/<pkg>/platforms.json`,
`environment.lock.json` `platforms`, and `manifest.json` `slots[].platform`.
Platform-specific binaries, native dependencies and data live in the asset store addressed
by tag and sha256. A slot that cannot serve a step fails with `unsupported_platform`; it
never silently skips the step. Linux-only operator releases run on a Linux remote; the
Windows shell reports the limitation and offers the remote path.

Adding `platforms` changes the task manifest schema, the catalog and `require_files`
validation; that work belongs to M2 and must ship with migration for existing manifests.

## 10. Asset store, signed manifests, locks, quotas

Normative: `protocols/ASSET-MANIFEST-v1.md`.

The store is `Operon-assets/` next to `APP_ROOT`; HTTP/MCP names are `assets` and
`operon_assets_*`. The name "pool" is reserved for the compute scheduler (`/api/pool`).

Every downloadable artifact shares one manifest entry schema:

```json
{"kind": "interpreter|dependency-set|resource", "id": "...", "version": "...",
 "platform": "win-x64|linux-x64|any", "size": 0, "sha256": "...",
 "urls": [{"url": "...", "sha256": "...", "size": 0}], "unpack": "zip|tar.gz|none"}
```

Manifest integrity: the manifest is Ed25519-signed by a key in the application keyring;
canonical JCS is verified before any URL is used; duplicate keys, unknown/revoked keys,
expired manifests and `seq` below the signed floor are rejected. `urls` are
host-allowlisted, TLS enforced, HTTPS proxies only through the application proxy. Mirrors
may change host but never bytes or signature. Downloads stage into `.part`, resume, verify
sha256 before use and never mark a partial entry valid.

Environment model: exactly one definition of a healthy environment — the EnvironmentStore
generation lock (`operon/environment_store/service.py`), surfaced as
`environment.lock.json`. The existing `data/environments/<name>` venv plus `receipt.json`
becomes a compatibility adapter, not a second model. A capsule may reference several locks;
each step names its own. A lock records interpreter id and build sha256, python tag, the
full dependency fingerprint (name, version, wheel sha256) and resource shas; a lock that
only names a python tag is rejected at execution time.

Interpreters come from the signed manifest and are unpacked read-only; `uv` is never used
on a runtime code path (development-only tooling is out of scope). Reusing
`environment_store/acquisition.py` for lock generation is allowed, but the actual install
must verify the signed entry and sha256; a manifest-less `uv` install path is a CF-22
failure. The asset store is read-only after materialisation (POSIX `chmod -R a-w`; Windows
read-only attribute plus ACL deny-write); `.pth`, `sitecustomize.py`, `usercustomize.py`
outside declared `exec_bits` are fatal (`asset_untrusted_content`).

Quotas and retention: defaults are a per-workspace byte and inode cap, a global asset-store
cap, a low-water mark that triggers GC, and a hard precheck before any build or install.
Running and pinned sandboxes are never collected; completed capsules default to "keep
pinned plus the last N (N=20)" and are configurable. ENOSPC fails a build with an
actionable error, never a partial capsule.

## 11. Single-step execution

Normative: `protocols/SLOT-ABI-v1.md`.

The slot never lives inside the capsule and never injects application code into it.

1. Read `manifest.json` and `graph.json`, resolve the step's operator, lock and platform.
2. Verify the capsule (section 7), then materialize the environment from the asset store;
   missing entries fail fast with `needs_assets`.
3. The step entry point is a standalone `slot_main.py` that imports only the standard
   library, `operon_slot` and the slot's `sdk/` (`operon_sdk` plus its `src.*`/`operon.*`
   shims); the slot refuses a step unless its `sdk/` tree hash equals
   `manifest.sdk.required_sdk_sha256`, and must pass its ABI test in a clean environment
   with no application `src/` on `sys.path`.
4. Extract the operator sources to a temporary work directory; provide `params/<step>/`
   and inputs (Reader inputs and upstream outputs).
5. Execute in the slot's isolated interpreter; import audit applies (SLOT-ABI-v1 §2).
6. Write outputs, `result.json`, `memory.json`; compute `step_sha256` over the declared
   outputs and append a receipt line with `output_sha256 = step_sha256`, `tree_sha256`
   checkpoint and the advanced cursor.
7. A failed step records `failed` and stops the run.

Progress is written at step start and step end, atomically. The slot's `sdk/` is loaded
read-only inside the operator subprocess only; the application supervisor never imports
capsule content, and a capsule never supplies SDK code.

## 12. Resume and cancel

- On startup a `running` receipt becomes `interrupted`. Verify the anchor head
  (`tree_sha256`, `head_seq`) before resuming.
- Resume from the longest consistently verified prefix; only `unverified` steps re-run.
  A step whose `output_sha256` still matches a recomputation of its declared outputs is
  skipped; a mismatch is a `capsule_content_violation`, not a silent rerun.
- Before re-running, rebuild step memory from `params/` and `memory.json`. Runtime caches
  and artifacts are not in `memory.json`, so a resumed capsule replays from a step
  boundary, never mid-step; operators with non-idempotent external effects must declare
  them.
- Cancellation: only the lease holder writes `cancelled`. A local cancel asks the remote
  holder to cancel; if the remote is unreachable, local writes `cancel_requested` (never
  `cancelled`) and reconciles on the next contact.

## 13. Remote execution

Normative: `protocols/REMOTE-CAPSULE-v1.md`.

The remote needs the same slot implementation, writable asset storage and capsule storage.
It does not need the operator library or a workspace.

1. Handshake: `{protocol_major, capsule_schema, slot_abi, required_sdk_sha256,
   app_version, capsule_id, plan_sha256, archive_sha256, size, entries,
   required_assets[], expires_at}`; the remote answers `ready`, `needs_assets`,
   `needs_slot` or `incompatible`. It never imports SDK code from the capsule.
2. Reservation: `{token_id, capsule_id, plan_sha256, archive_sha256, size, max_segments,
   chunk_plan, expires_at, session_binding}`, single-use, TTL ≤ 10 min, bound to the capsule
   sha and byte length, compared in constant time and never logged; staging paths stay
   server-side.
3. Transfer (ADAPTIVE-TRANSFER-v1): probe a 1 MiB sample; single stream if `size < 32 MiB`
   or probe rate < 4 MiB/s or RTT > 300 ms; otherwise
   `segments = clamp(ceil(size / 64 MiB), 2, 8)` and `chunk = ceil(size / segments)`.
   Every segment is sha256-verified; the assembly is verified by `archive_sha256`; only a
   failing segment is re-fetched. One adaptation rule (REMOTE-CAPSULE-v1 §3): sample each open lane every 2 s; when a
   lane is below 30% of the median for two consecutive samples, or makes no progress for 10 s,
   resume verified ranges with HTTP `Range`/offset and requeue only the unverified tail; lanes whose
   remaining tail is under 4 MiB close;
   the segment plan (including `segments`) is sealed in the accept token: re-queuing ranges never changes it, and a plan that no longer matches fails `transfer_plan_invalid`.
   A whole-archive single JSON message is forbidden (128 MiB limit applies to JSON control
   messages only).
4. Safe extraction: reject absolute paths, `..`, symlinks, hard links, device nodes, setuid
   bits and PAX overrides; enforce compressed and expanded limits before writing; extract
   into `tmp/<token_id>/` and rename atomically.
5. Execution: the remote executor holds the lease and is the single writer of the receipt.
   Every line carries the epoch; the local side only reads during execution. A local cancel
   is a request to the holder, never a write.
6. Return: completed or cancelled capsules return through the same reservation flow and
   replace the local copy atomically; the sender verifies the returned plan digest.
7. Asset sync: the sender pushes missing entries by sha256, or the remote resolves them
   from its own signed manifest; a capsule never supplies a URL for an asset.

## 14. Install, upgrade, uninstall

- Versions follow one rule everywhere: `versions/<APP_VERSION>-<sha12>`; the Python
  resolver in `operon/installation.py` is aligned in M2.5 (it currently accepts
  `versions/<version>`).
- Install and upgrade write the new tree, validate it, then switch `current`. A **failed**
  upgrade rolls back and keeps the previous tree runnable (and pinned while a slot runs
  from it). A **successful** upgrade deletes the replaced version tree after the
  post-switch verification window; rollback is therefore possible only before success.
  A receipt-less 5.x tree is retained until the new tree is verified, not deleted up front
  (`installer/InstallEngine.cs`, commits `0f763392e`, `adf1f9d30`; M2.5 adds the
  post-success deletion and the single-instance lease).
- Installation topology (owner decision 2026-12-10): a physical host runs **at most one
  Operon instance at a time**; a second start from any app root must be refused or wait on
  the lease. Multiple app roots may coexist at arbitrary paths, each with its own
  `versions/`, `data/`, launcher and receipt; the installer must not assume a shared parent.
  Remote hosts are exempt: they may run multiple sandboxes and trees. A locally launched
  app maps **one-to-one** to its remote peer; attaching two peers to one local app is an
  error. These rules are enforced by M2.5 (TC-DSK-075/076) and recorded in the handover.
- The workspace migration (`data/workspace` → sibling of `APP_ROOT`) is versioned:
  pre-migration backup, migration marker, retry-safe move, and rollback on failure; it is
  covered by TC-DSK-072 and is a 6.0.0 gate. The resolver change is part of M2.5: the installer
writes `workspace` into the receipt, `operon/installation.py` reads it, and the resolver now accepts the sibling workspace (`operon/installation.py:309-327`);
the old "must be inside the app root" rejection is gone, and editing the installer alone
remains a no-op for capsules.
- A capsule whose `SANDBOX_SCHEMA` is newer than the shell is refused with an explicit
  error; the shell never silently downgrades.
- Uninstall removes `APP_ROOT` (launchers, `current`, `versions/`, and migration skeletons)
  by default. It keeps `<install-parent>/workspace/`, `APP_ROOT/data/library/`,
  `APP_ROOT/data/environments/` and `Operon-assets/` unless an explicit purge flag is passed;
  environments are migrated out before any version tree is cleaned
  (`installer/InstallEngine.cs:818` must run before `:796`, audit-code 2026-12-10 P1-6). Capsule receipts live inside the capsule, so uninstalling cannot
  strand recovery metadata. F5 restore (`POST /api/v1/libraries/restore`) is a 6.0.0
  requirement. Contract (M2.5): body `{library_id?, version?}`; 200
  `{restored: true, library_id, version, base_zip_sha256}`; `library_not_found` 404,
  `base_zip_missing` 409, `restore_failed` 500; the swap is atomic and never touches
  environments; TC-DSK-082 turns green only through this route.
- Library release policy is decision D2 (section 22).

## 15. Operator library distribution

- A release is a sha256-pinned archive published on its own cadence, declaring
  `requires: {slot_abi, sandbox_schema, platforms, python_tags, sdk_generation}`.
- The shell lists available releases through the app proxy and mirrors, filters by host
  platform tag, verifies sha256 and installs the chosen release into `data/library`,
  recording provenance. Switching the active library never touches capsules.
- Whether the installer payload embeds a base library is decision D2; the current 6.0
  payload does embed one.

## 16. Capability parity

One capability registry is the single source of truth. M4 adds the settings capability
(`network.proxy`) for the desktop shell and `operon/capabilities/index.json` (required keys: `id`, `title`, `scope`, `args`, `errors`,
`http`, `cli`, `mcp`, `ui`, `idempotent`) with a JSON schema at
`capabilities/index.schema.json`; a capability without all four adapter bindings fails
the parity test. The registry is the single source of truth:

```json
{"id": "sandbox.create", "args": ["graph", "input_root"],
 "scope": "workspace", "errors": ["invalid_graph", "input_outside_root"],
 "idempotency": "none", "versions": {"min_shell": "6.0.0"},
 "http": {"method": "POST", "path": "/api/v1/sandboxes"},
 "cli": ["sandbox", "create"], "mcp": "operon_sandbox_create", "ui": "workspace/sandbox"}
```

Business logic lives in the service layer; HTTP, CLI, MCP and UI are thin adapters for the
same ids. The registry includes assets (`/api/v1/assets/*`, `operon_assets_*`) and keeps
the compute scheduler under `/api/pool`. `tests/test_capability_parity.py` is an M4
deliverable: it asserts every capability exists with identical arguments on every
applicable entry, runs a smoke call per entry and includes unauthorized negative cases.
Missing entries are recorded in the registry rather than discovered by users.

## 17. Isolation and the CF guard set

- L1 (6.0.0): isolated interpreter, sanitized environment variables, sandbox working
  directory, no inherited application state. **L1 is not a security boundary against
  untrusted capsules.**
- L2 (required before multi-tenant remotes, M5 gate): OS sandbox (Windows AppContainer /
  job object, Linux namespaces) with deny-by-default filesystem and network permissions,
  or a dedicated low-privilege account.
- L3 (later): containers or dedicated remote executors behind the same capsule contract.
- Remote hosts are single-tenant trusted infrastructure unless L2 is deployed; this must be
  stated in the remote configuration and the UI.

One CF set is normative for this document and for both test specs; `docs/design/
test-spec-*.md` must map to these ids (no second numbering, no invented cases).

| CF | Attack / failure | Gate |
| --- | --- | --- |
| CF-1 | Tampered capsule (manifest/graph/operators/params/inputs changed) | M2 |
| CF-2 | Unsigned or wrongly signed asset manifest | M1 |
| CF-3 | Accept-token replay / second use | M5 |
| CF-4 | Extraction attack (traversal, link, device, bomb) | M2/M5 |
| CF-5 | Disk full / ENOSPC during download or materialization | M1 |
| CF-6 | Crash and resume from a verified prefix | M3 |
| CF-7 | Split-brain write by a stale epoch | M3 |
| CF-8 | Asset pollution (`.pth`, `sitecustomize`, undeclared exec bits) | M1 |
| CF-9 | Silent downgrade of a schema or an asset | M1 |
| CF-10 | Revoked key or revoked artifact | M1 |
| CF-11 | `link` resource escaping its approved root | M1 |
| CF-12 | Quota exhaustion (workspace, asset store, inodes) | M1 |
| CF-13 | Forged identity record or capsule plan swap | M2 |
| CF-14 | Forged receipt / cross-domain resume without anchor | M3 |
| CF-15 | Kill between `effect_begin` and `effect_committed` | M3 |
| CF-16 | Two writers with the same token, one restored copy | M3 |
| CF-17 | Remote extraction matrix (100k entries, 10 GiB decoded from 10 MiB) | M5 |
| CF-18 | Manifest replay, expired manifest, unknown key, duplicate-key JSON | M1 |
| CF-19 | `sitecustomize.py`/`.pth` written by step 1 mutating step 2 | M1/M3 |
| CF-20 | Uninstall/purge with a running slot and a pinned sandbox | M4 |
| CF-21 | Install from locked constraints; tampered manifest rejected | M1 |
| CF-22 | Any runtime path that invokes `uv` or network installs | M1 |

Each CF row's fixture asserts its **expected outcome** — a protocol error code
(`protocol:<code>`) or an OS errno (`os:<errno>`, for example `os:ENOSPC`) — together with
the no-partial-tree invariant; the row's milestone is the first that must pass it.

The fixture root is `tests/fixtures/protocols/<CF-id>/`, with `capsules/`, `keys/`,
`archives/`, `environments/` and `hosts/` as subdirectories; the directory name is the CF id
the fixture exercises, and each fixture is authored by the first milestone whose exit gate
names that CF. A CF without a fixture is `not_run`, never `pass`. The fixture tree is an M1 deliverable
and lands with the M1 implementation commit, not with the frozen-docs commit; until it is
committed the corresponding gate rows stay `not_run`.

The M1 gate runs the CF subset listed by the milestone table using the fixture in
`tests/fixtures/protocols/`; each CF test asserts its exact error code, and asserts no
partial tree remains. A milestone passes only when its CF subset is green; the subset
mapping is repeated in section 19.

## 18. Compatibility matrix

| Local | Remote / capsule | Result |
| --- | --- | --- |
| slot_abi 1, schema 1, remote 1 | same three majors, assets ready | Accept |
| same majors | assets missing | `needs_assets`; sync or remote fetch |
| same majors | no slot for the required SDK/ABI | `needs_slot`; the tree is too old |
| any major differs | — | Refuse and name which side must upgrade |
| app version differs | three majors equal | Accept; warn; record `executed_by` |
| app build differs, three majors equal, strict deployment | — | Reject unless `require_exact_build` is off |
| capsule schema newer than shell | — | Refuse; no silent downgrade |
| asset manifest `seq` below floor | — | `manifest_stale`; refresh the manifest |

## 19. Milestones

**M0 freeze (no code).** Sign this document at revision 2.4 and the five protocols:
CAPSULE-MANIFEST-v1, RECEIPT-STATE-v1, SLOT-ABI-v1, REMOTE-CAPSULE-v1,
ASSET-MANIFEST-v1. Gate: all five signed; this file and the protocols agree (the audit
checks the digests table, the plan format, the naming and the CF table); the release
branch has no pending schema change.

**M1-0 gate (added 2.4).** `python3 scripts/check_protocol_status.py` must print PASS: the
five protocol files, `docs/design/protocols/freeze.json` and `PROTOCOL-STATUS.md` agree on
version 2.4 and on one sha256 per file. Any drift stops M1; the 2.2/2.4 mismatch in this
round is exactly what the gate prevents.

**6.0.0 = M0 + M1 + M2 + M2.5.**

1. **M1 assets and locks.** The existing locks stay as they are until M1 converges them:
   `environment_store/service.py:40,122` and `packages.py:79` hold store/prepare/package
   locks, interpreters still use `operon/environments.py`, and the remote lane uses
   `flock .../environment.lock` (`provision.py:695`). "Single model" means the
   `environment.lock.json` contract, not that one mutex exists today. `operon/assets/{manifest,index,download,interpreter,lock,
   materialize}.py`, signed manifest and keyring, floor/revocation, quotas/GC, interpreter
   from the signed manifest (no `uv`), environment lock as the single model, layout move
   (asset store outside `APP_ROOT`), keyring/first-run
   packaging. Gate: CF-2, CF-5, CF-8, CF-9, CF-10, CF-11, CF-12, CF-18, CF-19 (asset
   half), CF-21, CF-22; `scripts/check_version_consistency.py` validates the five
   protocol values (an M1-added `tests/test_version_consistency.py` extends it to the shell);
   `scripts/build_sdk_slice.py` lands here (capsules consume the slice read-only); slot packaging (`slot_main.py`, `operon_slot/`, `slots/<abi>/<ver>/`) is M3.
2. **M2 capsule builder.** `manifest.json` + `graph.json` + `environment.lock.json`,
   operator slicing, input migration with sha256, platform declarations in the manifest
   schema, safe archive and extractor, identity record and `sbx1_` id. Gate: CF-1, CF-4
   (local), CF-13; executable nodes `tests/test_capsule_identity.py`, `tests/test_capsule_paths.py`,
   `tests/test_capsule_encoding.py`, `tests/test_capsule_inputs.py`, `tests/test_capsule_build.py`
   and `tests/test_archive_extraction.py` (green).
3. **M2.5 desktop shell integration and installer.** "Upgrade success deletes the old
   version tree" (TC-DSK-023), single-instance lease and multi-root topology (TC-DSK-075/076),
   `POST /api/v1/libraries/restore`
   (F5), `versions/<ver>-<sha12>` resolver alignment for the desktop shell, workspace sibling migration with
   rollback, stock 5.12.67 non-destructive upgrade, `--keep-data` semantics, capability
   registry entries for assets and restore. Gate: `TC-DSK-072`, `TC-DSK-075`, `TC-DSK-076`;
   F1/F2/F3/F5 green via `python3 scripts/desktop_fault_harness.py --scenario f1,f2,f3,f5`
   (harness committed with M2.5); REL-F2b on the stock-5.12.67 host via
   `dotnet run --project tests/native_setup -c Release -- --upgrade-host <fresh-host-dir>` (non-destructive; success
   deletes the replaced tree); `python3 -m pytest tests/test_stable_roots.py tests/test_libraries_restore.py -q`;
   `python3 scripts/guard_api.py` PASS and `python3 scripts/guard_release.py` PASS.

Milestone M2.5 is the 6.0.0 release gate: F1 installer killed mid-upgrade, F2 upgrade and
rollback, F3 profile rebuild, F5 restore, and REL-F2b (stock 5.12.67 upgrade stays
non-destructive). F4 remote execution and F6 are 6.1.0 gates and
must be red, not silently skipped, at 6.0.0.

**6.0.1 = M3 + M4.** M5 ships as 6.1.0.

4. **M3 slot and receipt.** `slot_main.py`, `operon_slot/`, slot manifest
   (`slot_abi`, `slot_version`, `sdk_version`, `sdk_tree_sha256`, `shim_roots`), SDK slice
   consumed read-only, pre-execution verification, import audit, lease/fencing,
   `events.log` chain and anchor CAS, resume longest prefix, cancel. Gate: CF-6, CF-7,
   CF-14, CF-15, CF-16, CF-19 (step half).
5. **M4 local shell and remote prep.** Capability registry plus parity test, UI entries,
   uninstall rules and pinned sandbox protection, F5 integration test. Gate: CF-20, F5
   end-to-end, capability parity.
6. **M5 remote execution.** Handshake, reservation, adaptive transfer, safe extraction,
   asset sync, L2 isolation, receipt anchoring, F4. Gate: CF-3, CF-17, all remaining CF.

## 20. Acceptance tests

- A capsule built on machine A runs on machine B with no operator library installed.
- Killing the slot mid-step and restarting resumes from the last verified digest; a
  tampered step is detected and marked, never silently rerun.
- Cancelling a remote run returns the capsule and leaves a resumable receipt.
- Missing asset entries fail fast with `needs_assets`; sync then succeeds.
- A platform-limited step fails with `unsupported_platform` on Windows and runs on a Linux
  remote.
- Capability parity passes for every registered capability.
- CF-1…CF-22 pass per milestone gate (section 19), with `tests/fixtures/protocols/`.
- The 6.0.0 release gate (F1/F2/F3/F5) is green before the release branch is cut.

## 21. Deferred

- OS-level isolation for local runs (L2/L3).
- Multi-host scheduling and slot federation.
- Parallel lanes beyond the adaptive transfer plan; multiplexing several capsules over one
  connection.
- Signed receipt headers/anchors beyond the M3/M5 minimum.
- `sandbox export --embed-sdk` (deleted in 2.4; the slot owns the SDK).

## 22. Decisions

- D1 Asset store location (resolved 2.4): `Operon-assets/` next to `APP_ROOT`; survives
  uninstall; name "pool" reserved for the compute scheduler.
- D2 Library bundling: keep a base library inside the 6.0 payload (current behaviour) or
  ship the shell only and install the library from a signed release on first run.
- D3 Slot set: which ABI majors an installation must bundle at 6.0.0 (proposed: latest
  minor of every supported major, at least ABI 1).
- D4 Remote trust: accept single-tenant trusted remotes without L2 for 6.0.0, with L2 as
  the M5 gate for enabling untrusted tenants.
- D5 Default quotas: per-workspace 50 GB soft / 60 GB hard, global 200 GB, keep pinned plus
  last 20 completed capsules.
- D6 Protocol freeze (resolved 2.4): five protocols — CAPSULE-MANIFEST-v1,
  RECEIPT-STATE-v1, SLOT-ABI-v1, REMOTE-CAPSULE-v1, ASSET-MANIFEST-v1 — are the first M1
  deliverable (M0). Owner approval for revision 2.4 is recorded in
  `protocols/APPROVAL-2.4.json`; any content change invalidates it.
- D7 SDK slice (superseded by D11).
- D8 Asset store naming (resolved 2.4): store `Operon-assets/`, HTTP `assets`, MCP
  `operon_assets_*`; compute scheduler keeps `/api/pool` and `operon_pool_*`.
- D9 Signing dependency (resolved): `cryptography` enters runtime dependencies and
  constraints files; version-consistency and release-guard cover keyring and floor.
- D10 Transfer (resolved): adaptive segmented transfer per REMOTE-CAPSULE-v1 §3; segment
  count formula in section 13; no whole-archive JSON message.
- D11 SDK ownership (decided): slot-owned. `slots/<slot_abi>/<slot_version>/sdk/` holds a
  frozen `operon_sdk/` plus compatibility shims for `src.core`, `src.core.forms`,
  `src.task.step.base`, `src.task.context`, `operon.*`; `sdk/manifest.json` carries
  `slot_abi`, `slot_version`, `sdk_version`, `sdk_tree_sha256`, `shim_roots`,
  `files[{path, sha256}]`. Capsules never carry the SDK; `manifest.json` declares
  `sdk.required_sdk_sha256`.
- D12 Path precedence (decided): inside a step process `<slot>/sdk` precedes every
  application path on `sys.path`; the application supervisor never imports capsule content.
- D13 ABI source of truth (resolved 2.4): `manifest.json.slots[]` is normative; `steps[]`
  reference `operator`, never an ABI literal; `graph.json` is the only graph structure.
- D14 Capsule-carried SDK (deleted 2.4): no `--embed-sdk` variant; long-term replay uses
  the archived slot and its own `sdk/` from the asset store.
- D15 Release scope (decided 2.4, owner-approved 2026-12-10): 6.0.0 = M0+M1+M2+M2.5
  (F1/F2/F3/F5); 6.0.1 = M3+M4; M5 = remote execution in 6.1.0;
  F4/F6 are 6.1.0 gates and are recorded red for 6.0.0. The approval record is
  HANDOVER §2 plus `APPROVAL-2.4.json` (attestation, not a cryptographic signature);
  a narrower scope requires re-baselining §19 by explicit owner decision.
- D16 Workspace relocation (decided 2.4): workspace is a sibling of `APP_ROOT`; existing
  `data/workspace` is moved by the installer with backup, marker, retry and rollback
  (TC-DSK-072), never silently.
- D17 Archive tests (decided 2.4): `tests/test_archive_extraction.py:38-45,:58-75` assert
  the opposite of CAPSULE-MANIFEST-v1 §5; they must be rewritten as CF-4 fixtures (red
  until M2), not left green.
- D18 Tag policy (decided 2.4, owner-owned): tags are immutable from now on; the failed
  `v6.0.0` (7488644) is legacy and is never moved; the 6.0.0 release takes a new tag chosen by
  the owner, recorded in the release notes; after that,
  tags are immutable.
