# Sandbox Capsules and the Execution Protocol (Operon 6.0.0 design)

Status: revision 2.5 (2026-12-10). Normative protocol companions live in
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
| Receipt | the executor tree's run history (`data/history/runs/<run_id>/events.log`): the only progress channel; the capsule keeps only `control.json`. |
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
<APP_ROOT>/versions/<APP_VERSION>-<tree_fp>/slots/<slot_abi>/<slot_version>/
```

An installation bundles every ABI major it still supports, with the highest minor per
major. Within one major, slot changes are additive only; a capsule may pin a preferred
minor for reproducibility, and a missing pinned minor is an error.

All five protocol values live in one source (`operon/version.py`, present since M1, exposed through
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
<fixed root>/                      e.g. %LOCALAPPDATA%\Programs\Operon Studio
  versions/<APP_VERSION>-<tree_fp>/
    operon/ ...                    shell code of this tree
    slots/<slot_abi>/<slot_version>/   operon_slot/ + sdk/ + manifest.json
    interpreter/                   verifier-only Python owned by this tree
  current -> versions/<APP_VERSION>-<tree_fp>
  trees.json                       tree registry (authority for tree identity)
  installation.json                fixed-root identity: machine_id, install_uuid
  data/library/  data/environments/  data/logs/
  assets/                          shared content store (survives uninstall)
    interpreters/ dependency-sets/ resources/ index/ assets/floor.json assets/keys.json
  pool/                            admission service state (queues, slots, reservations)
  pool/logs/<task>.log             pool interpreter runtime log (visible to every tree)
  pool/state/<env>.json            environment install state/progress (visible to every tree)
  run/<tree_fp>.json               endpoint of a running tree (dynamic port)
  workspace/                       user data, never touched by install/upgrade/uninstall
    sandboxes/<sandbox_id>/
      runs/ tmp/                   (no receipts here: the executor tree owns them,
                                    under its data/history/runs/<run_id>/)
    .studio/
```

The fixed root is the shared data plane: every tree under one root shares `data/`,
`assets/`, `pool/`, `workspace/`, `trees.json` and the fixed-root identity. A machine may
host several fixed roots (one per user); roots never share state. A *tree* is one installed
application version: it carries its own shell code, slots, interpreter and MCP adapter and
never shares interpreters or MCP processes with another tree.

Tree directory names are `<APP_VERSION>-<tree_fp>`, with `tree_fp` the authoritative
identity (section 7.4); the directory name is only a human-readable index. Versions are
additive: install and upgrade add a tree and atomically switch `current`, and **no tree is
deleted by an upgrade**. A retired tree stays on disk, remains runnable and can be
re-activated by switching `current`; deletion happens only through an explicit
`tree forget --delete` (section 14). Different trees may be installed and **run concurrently**: each running tree holds its
own lease (`run/trees/<tree_fp>.lock`) and publishes its endpoint in `run/<tree_fp>.json`
(dynamic port); only the same tree started twice fails with `tree_instance_running`.
Install and upgrade never stop, touch or kill a running tree, and uninstall removes only
the tree that invoked it. A desktop shell, its MCP adapter and proxy execution run
inside one of those instances, one per tree.

### 4.5 One application on every platform

The application tree is identical on every platform: the same `operon` package, the
same `/api/v1` HTTP surface, the same MCP server, the same fixed-root layout
(`versions/<APP_VERSION>-<tree_fp>/`, `data/`, `assets/`, `pool/`, `run/`,
`workspace/`) and the same protocol revisions. There is no "server build" and no
platform fork of the engine.

Platform differences are declared as tree capabilities, never as different code:

| Capability | Windows | Linux | macOS |
| --- | --- | --- | --- |
| `ui` | true (WebView2 shell + frontend) | false (headless; same HTTP/MCP) | false |
| `installer` | `OperonSetup.exe` | tar/zip tree + `operon setup` | tar/zip tree + `operon setup` |
| `service` | per-user launcher | systemd user unit (optional) | launchd (optional) |

A Linux tree is therefore the same application with `ui: false`: every operator,
sandbox, capsule, environment, receipt, proxy and pool behaviour is available; the
operator library ships unchanged. `operon mcp serve`, `operon tree`, `operon run`
and the HTTP API are the platform-neutral entry points. The desktop shell is a
consumer of the `ui` capability, not a separate product.

### 4.6 The tree network

A fixed root is a **host**, not an application: it owns the shared data plane
(`data/`, `assets/`, `pool/`, `run/`, `workspace/`, `trees.json`). Every tree under
`versions/<APP_VERSION>-<tree_fp>/` is an **independent application** with its own code,
its own interpreter, its own slots, its own HTTP/MCP endpoint and its own lifecycle state
(`active` or `retired`). No tree loads another tree's modules or touches another tree's
receipt file; the shared root only carries data that must outlive one tree.

```
                       fixed root  (host, shared data plane)
   ┌──────────────────────────────────────────────────────────────┐
   │ trees.json   data/   assets/   pool/   run/<tree_fp>.json     │
   │ workspace/sandboxes/<sandbox_id>/  ← capsule lives here       │
   └───────▲──────────────────────▲───────────────────▲───────────┘
           │ run endpoint         │ run endpoint      │ pool state/logs
   ┌───────┴───────┐      ┌───────┴───────┐    ┌──────┴──────────┐
   │ tree A        │      │ tree B        │    │ pool service    │
   │ owner +       │◄────►│ executor /    │    │ admission only  │
   │ executor      │ HTTP │ proxy         │    │ (no tasks)      │
   │ ui:true       │      │ ui:false      │    └─────────────────┘
   └───────┬───────┘      └───────┬───────┘
           │  capsule transfer    │  remote peer (1:1 per owner)
           └──────────► remote fixed root / peer tree
```

**Tree-to-tree communication.** A tree that owns a submission (`origin = tree A`) may run
it locally or dispatch it to another tree (`executor = tree B`) — same fixed root, another
fixed root on the host, or a remote fixed root. The wire is the ordinary authenticated
`/api/v1` HTTP surface plus the REMOTE-CAPSULE protocol: capability/score queries, capsule
transfer, `execution.start`, cancel and resume, plus the owner-driven receipt poll
(`GET /api/v1/receipts/{run_id}?since_seq=`). No slot-state list is
writes its own `events.log`; the owner never reads that file. The owner receives signed
fetched receipt batches, verifies the executor's key and the chain, keeps only events whose
`origin` is its own and projects the merged stream into its run history; there is no
history. Every frame carries `origin`, `executor`, optional `node_id` and `signature`; the
only shared, read-only cross-tree data is the pool's environment state/logs and the
published endpoints in `run/`.

**Sandbox server relationship.** "Sandbox server" is not a second product: it is the HTTP
surface of an executing tree (`ui:false` on Linux is the same tree without the desktop
shell). The *sandbox* is a capsule directory under `workspace/sandboxes/<sandbox_id>/`;
the *server* is whichever tree the owner selected as executor. The executor supplies the
interpreter, the slot ABI, the operator slice and the per-sandbox lease; the pool never
executes a task. The owner may be its own executor (local run), another local tree, or a
remote peer — the protocol and the receipt semantics are identical in all three cases.

**Selection and lifetime.** The owner queries published capabilities; `environment_score`
is computed against the *sandbox's declared requirement* (the union of operator-dependency
and resource bytes) as installed-bytes/required-bytes, and `compute_score` is the momentary
headroom sample. Selection is a total order: highest `environment_score`, then highest
`compute_score`, then the most recent successful run; the owner itself is a candidate.
A lower-readiness executor is still eligible because its pool prepares exactly the missing
bytes (`missing_bytes`) — readiness is reported, not used as a hard gate. Trees are added by install, switched by `current`, and never deleted by
install/upgrade/uninstall; a retired tree keeps its endpoint out of `run/` but stays
runnable and re-activatable.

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
  .operon/               control.json only; progress/receipts live in the executor tree's history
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

A capsule never stores an expected hash of itself and never contains a receipt area.
The `identity.json` record lives in `<workspace>/.studio/capsules/<capsule_id>/`;
the signed `events.log`, `anchor.json` and `lease.json` live in the executor tree's
`data/history/runs/<run_id>/` (CAPSULE-MANIFEST-v1 §1/§3, RECEIPT-STATE-v1 §1). The SDK is not capsule content: it ships inside the slot, and the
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

Receipt: `<executor tree>/data/history/runs/<run_id>/events.log`, append-only,
one event per line, chained by `prev_sha256`; `control.json` carries `cancel_requested` and
the current `epoch`. It is executor-local state: **only the executing tree reads or writes
it**. The owner tree never mounts or reads this file, even when it shares the same fixed
root; it receives the executor's signed event stream (filtered by `sandbox_id`, section
7.4, REMOTE-CAPSULE-v1 §6). Every line records both identities: `origin` is the owner
`tree_fp` (the tree that submitted the sandbox) and `executor` is the executing tree's
`tree_fp`, with an optional `node_id` when a compute node is selected. Line schema, digest
formula and signature are RECEIPT-STATE-v1 §2; step states are RECEIPT-STATE-v1 §3
(`dispatched`, `started`, `effect_begin`, `effect_committed`, `succeeded`, `failed`,
`cancelled`, `interrupted`, `recovery_required`, `superseded`).

Every line is signed by the executor's tree key (Ed25519, generated at tree install time;
RECEIPT-STATE-v1 §2). The executor's network manager forwards `receipt_delta` messages with
new lines; the owner verifies each executor
signature against `trees.json`, accepts only lines whose `origin` equals its own `tree_fp`,
and applies them to its own history and anchors. An invalid signature is
`receipt_signature_invalid` and never advances state; a line for another origin is dropped.
The executor-local anchor is the truncation detector for the file; the owner-side anchor
advances only on the verified stream and cannot see unshipped bytes.

Run-level events are exactly RECEIPT-STATE-v1 §3: `run_started`, `run_completed`,
`run_failed`, `run_cancelled`, `run_superseded`, with `step_id:null` in the common line format.
`run_started` records `executed_by {app_version, slot_abi, slot_version, sdk_sha256}` (field
defined in RECEIPT-STATE-v1 §2). The owner advances `anchor.json` after acknowledging a line;
the anchor is the only truncation detector. The owner may consume the same receipt from any
of its processes, and the executor never reads another tree's receipts.

Lease and fencing: the executing tree holds the sandbox lease for the duration of the run;
no other tree may execute the same sandbox concurrently. `anchor.json` advances `epoch`
with an `(epoch, head_seq)` compare-and-set (it retains `head_sha256` for chain
verification), so a stale epoch cannot commit. Every line carries the epoch; readers reject
a line whose epoch is lower than the anchor's epoch (`receipt_stale_epoch`). A live holder
heartbeats; takeover freezes the old epoch, verifies the chain and marks the run
`interrupted`. At most one epoch is active at a time; the lease is per sandbox, not per
machine, so different trees run different sandboxes concurrently.

### 7.3 Resume and cancel

Resume from the longest consistently verified prefix (contiguous, hash-chained,
epoch-valid, `seq <= anchor.head_seq`); steps after it are marked `unverified` and re-run,
never deleted, so a validated step is never repeated because a later one broke. A step with
`effects:"external"` interrupted between `effect_begin` and `effect.committed` requires an
explicit `retry_unsafe` decision (`resume_unsafe_effect`); it is never auto-replayed.
Cancellation: only the lease holder writes `cancelled`; a local cancel writes
`cancel_requested` and never `cancelled` when the holder is unreachable, and reconciles on
next contact. If the holder is gone, the application writes `superseded` instead.

### 7.4 Trees, registry, scoring and proxy selection

**Probe and create.** The installer probes the fixed root before writing: it looks for
`trees.json`, `data/installation.json` and the locator, and treats only a root carrying one of
them as an existing root. A missing root is created with the default structure — `versions/`,
`current`, `trees.json` (`operon-trees/1`, empty `trees` map), `data/{library,slots,environments,resources,workspace,history}`,
`assets/`, `pool/`, `run/` — and the bundled default assets (operator-library seed, asset
manifests, interpreter manifests) are materialized from the payload into `assets/` before the
first tree starts. The same probe/create runs at service start, so a root whose `data/` was
removed is repaired instead of failing. The fixed root owns a machine identity and an install
identity:
`machine_id` is generated when the fixed root is created and survives reinstalls;
`install_uuid` is generated per tree install and kept as an audit field. The tree fingerprint is
`tree_fp = "tf-" + sha256("tree-v2\n" + machine_id + "\n" + version + "\n" + payload_sha256)[:32]`, stored in the tree's
`installation.json` and in `<fixed-root>/trees.json`. `tree_fp` is the only identity: there
is no separate machine fingerprint, application fingerprint or session fingerprint. Because
`install_uuid` is per install, two installs of the same version on the same machine are
distinct trees with distinct `tree_fp`s.

`trees.json` is the registry and the lookup authority:

```
{schema:"operon-trees/1", host_id, fixed_root, machine_id,
 trees:{<tree_fp>:{tree_fp, path, version, state, os, arch,
  compute:{free_cpu, free_mem_mb, gpu_count, disk_free_mb, max_parallel},
  node_ids:[], public_key_b64, exposed_port, updated_at, last_used_at}}}
```

`state` is `active`, `retired`, `revoked` or `unregistered`. Installation location, machine and path imply nothing: every tree is equivalent and runs the same application with the same state machine. **There are no capability flags at all.** Owning sandboxes, executing capsules, serving the pool and running the desktop shell are all the same application; whether a piece of code can run on a host is discovered by attempting it, and a platform that lacks it (a Linux host without a display, for example) produces an ordinary platform error at the call site — not a capability, not a different mode, and not a pre-declared flag. `platforms`, `interpreters`, `dependencies` and resource headroom remain environment facts reported on the heartbeat so `env_score` can answer questions; they do not gate code paths. Some Linux systems do have a UI and some Windows sessions do not: the tree's behaviour is the same, only the run result differs (D26).

`compute_score` is the only score: `100 * min(free_cpu/required_cpu, free_mem_mb/required_mem_mb, gpu_free/required_gpu, free_parallel/required_parallel)`, saturated to 0-100 and refreshed on every publish; it measures computing resources only. Dependencies, business resources and slots are **admission facts**, never scores: a tree that cannot satisfy the capsule's required_slots, required_dependencies or required_resources is not a candidate at all, so it cannot be ranked.

Submission: any tree may submit; the submitter names `executor_tree_fp` explicitly and optionally `node_id`. If it does not, it sends an `env_score_query` (REMOTE-CAPSULE-v1 §6) with the sandbox requirement to each reachable candidate, skips candidates that cannot satisfy it, then prefers the highest `compute_score` and the most recent successful run; the submitter itself is a valid candidate. "Owner" and "executor" below denote only the submitting and executing tree for one request; they are not product roles.

The pool (section 13.1) is an admission service only: it validates capsules, schedules
downloads and extraction *through the executor*, allocates slots/queues and answers status.
Pool state is written by one broker process per fixed root (D21, `operon/pool_broker.py`); trees call `/api/v1/pool/{status,query,admit}` and never write `pool/` directly.
It never executes tasks and its own interpreter runs only management logic.

### 7.5 Packages, capsules and admission

**Package/provider.** A provider is a package of operators, readers and routes with a
unique name (`^[a-z0-9][a-z0-9._-]{1,63}$`, `operon/*` reserved) and a version independent
of that name (PEP 440, like a Python distribution: `numpy` 2.1 and 2.2 are different
versions of the same name). Installing a name+version adds an immutable entry under
`providers/<name>/<version>/`; several versions coexist, one version is selectable by a
capsule requirement, and operator ids are unique within `(provider, version)` and may be
repeated across providers. A capsule records `provider`, `operator` and the selected
`version` as provenance; the requirement is a non-empty PEP 440 version range (an exact
version is written `==x.y.z`), never an omitted version or an implicit latest.

**Route library (`.oproute`).** A route library is a package file with
`operon-route.json` (schema 1, `provider` required, no library version) and
`operators/<id>/operator.json` (id, `version`, `kind: route`, entry) plus each saved
route graph, parameters and documentation. Import flattens every route operator under its
provider; inside one provider `id + version` is unique (same id may have several
versions), and a conflict fails with the provider, operator id, version and source file.
Route operators are saved graphs, not provider wheels, and a workflow that references a
route operator records its `provider`, `operator` and `version` the same way a capsule
does. Each step of a route graph binds its provider/operator individually; there is no
route-level library field.

**Requirements.** Capsule build derives three declarations from operator definitions and
the environment lock: `required_slots` (slot ABI and minimum slot version per operator),
`required_dependencies` (Python package name, version range and wheel digest),
`required_resources` (business-data id, digest and bytes) and `required_compute` (cpu,
memory, gpu, concurrency). They are recorded in the capsule metadata and returned by sandbox
status; they are a contract, not a gate.

**Owner initialisation.** `POST /api/v1/sandboxes` materialises the capsule, creates its
run tree, and publishes the requirements. It MUST NOT verify slots, dependencies or
resources: the owner may be unable to run the capsule, and its absence of a slot is not an
error. The resulting state is `prepared`.

**Dependency and resource.** `required_dependencies` are Python packages (name, version
range, wheel digest) satisfied by a materialised environment under
`<fixed-root>/data/environments/<env_id>/`; `required_resources` are business data
objects (database files, model weights, reference data; id and digest) under
`<fixed-root>/data/resources/<resource_id>/`. Neither is scored.

**Executor admission.** Submitting a prepared sandbox to an executor validates, in fixed
order: (1) every `required_slots` entry has a matching slot ABI and minimum version under
`data/slots/`; (2) every `required_dependencies` entry is satisfied by a local
environment lock with matching wheel digests; (3) every `required_resources` entry exists
with a matching digest; (4) `required_compute` does not exceed current headroom. A failure
rejects the whole submission before any download or queueing with 409 and four arrays:
`missing_slots`, `missing_dependencies`, `missing_resources`, `compute`, naming the
missing item. A tree missing any of the first three is not an eligible executor and is
never silently replaced: the user prepares the designated executor's fixed root through
`POST /api/v1/executor/prepare/{slots,environments,resources}` and resubmits. Admission is all-or-nothing
for the capsule and records the admitted slot/dependency snapshot; the run phase never
re-resolves or downgrades it (it may re-assert the snapshot cheaply before start).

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

### 13.1 Proxy execution and the pool

A tree may execute a sandbox for another tree (proxy execution):

1. Tree A publishes its tree list and capabilities through its platform API; tree B (the
   owner) fetches that list and either names an executor explicitly or sends the sandbox's
   environment requirement as `env_score_query` to the candidates whose `compute_score` can
   host it. Environment scores are query results, not published state, and are never cached.
2. B submits with `executor_tree_fp` and optional `node_id`. The executor validates the
   capsule (`needs_slot`, `needs_assets`, `incompatible` as in section 13) using its own
   slots and interpreters; the owner never supplies them.
3. The executor writes receipts with `origin=B.tree_fp`, `executor=its own tree_fp`, and
   serves signed receipt batches (this sandbox only) to the owner's poll; it never
   opens a connection to the owner.
   B verifies the executor signature, keeps only `origin == B.tree_fp`, and applies the
   state; the receipt file itself is read by the executor only. A malformed or forged line
   is rejected and surfaced.
4. Endpoints are per tree (`run/<tree_fp>.json`); a peer reconnect uses the registry entry,
   never a machine-global address.

The pool interpreter writes its runtime log to `<fixed root>/pool/logs/` and the live
installation state/progress of every environment to `<fixed root>/pool/state/<env>.json`;
any tree may read them (read-only) to see which environments are installing and when they
become ready. The pool (a service of the fixed root, not a tree) is lazy: it downloads, admits and
evicts assets, performs static environment assembly tests and queues runs, but only when an
application tree explicitly asks it to. It never executes tasks, its interpreter runs
management logic only, and execution always happens in the executor tree's interpreter.
Owner history records `sandbox_id`, `origin`, `executor`, `node_id`, start/end times, final
state and the last acknowledged receipt sequence.

**The boundary of a connection.** Each side exposes a small API to the other, and the
allowed verbs define the direction of authority:

- Owner to executor: `GET` for queries (`/pool/status`, `/pool/query`, run state,
  capabilities) and `POST` for actions (`/pool/admit`, `/pool/prepare`, `/pool/lease`,
  `/pool/release`, `/pool/gc`, `/runs`, `/runs/{id}/start|cancel`).
- Executor to owner: `POST` only, to the owner's callback endpoints (`/peer/receipts`,
  `/peer/runs/{id}/events`, `/peer/runs/{id}/artifacts`, `/peer/runs/{id}/error`,
  `/peer/heartbeat`). A `GET` there is rejected with 405, and the owner exposes no other
  read surface to the executor.

A verb is authority, not transport: the executor's POSTs must reach the owner over the same
session (or an authenticated reverse stream), so the connection itself is bidirectional.
Executor POSTs carry signed receipts, run state and artifacts for the owner's sandboxes
only; they never gain the owner's pool, trees or data. Closing the session revokes both
directions.

## 14. Install, upgrade, uninstall

- Directory naming is `<fixed-root>/versions/<APP_VERSION>-<tree_fp>`; `tree_fp` is the
  authoritative identity, and the resolver reads the tree's `installation.json`, never the
  directory name. New installs write only this scheme. Trees installed with the earlier
  `<APP_VERSION>-<sha12>` names are read-only legacy: their `installation.json` is
  completed if needed and they are never rewritten.
- Install adds a tree, validates it, registers it in `trees.json` and atomically switches
  `current`. Upgrade does the same and marks the replaced tree `retired`; the old tree and
  its files stay on disk and remain runnable. A failed install or upgrade removes the
  half-installed tree and leaves `current`, the previous tree and every receipt untouched.
- Uninstall is scoped to the tree that invoked it: it stops that tree's server and MCP
  adapter, removes its launchers, shortcuts, registration and endpoint, drops it from
  `trees.json`, deletes only that tree's own version directory, and removes the `current`
  link when it points at that tree. Every other tree, `data/`, `assets/`, `pool/` and
  `workspace/` stay untouched, so an uninstall never strands receipts, sandboxes, libraries
  or environments. Deleting any other tree requires an explicit
  `tree forget --delete <tree_fp>`; uninstall never deletes a tree it did not install.
- Because several trees may run on one host, each running tree publishes `run/<tree_fp>.json`
  with its endpoint; there is no machine-wide single-instance lease. Concurrent execution of
  the *same* sandbox is prevented by the per-sandbox lease in section 7.2, not by a host lock.
- Topology: one fixed root may host many trees; a machine may host several fixed roots; a
  remote host is just another fixed root (it may run several trees and sandboxes). A local
  application links to any number of peer applications and proxies: each peer exposes its
  tree list, scores and nodes, and submits name `executor_tree_fp` explicitly.
- The workspace migration (`data/workspace` -> `<fixed-root>/workspace`) is versioned:
  pre-migration backup, migration marker, retry-safe move and rollback on failure; it is
  covered by TC-DSK-072 and is a 6.0.0 gate. `workspace_root` reads the locator/receipt
  (`operon/installation.py:299-325`); editing the installer alone remains a no-op for
  capsules.
- A capsule whose `SANDBOX_SCHEMA` is newer than the shell is refused with an explicit
  error; the shell never silently downgrades.
- F5 restore (`POST /api/v1/libraries/restore`) is a 6.0.0 requirement. Contract (M2.5):
  body `{library_id?, version?}`; 200 `{restored: true, library_id, version,
  base_zip_sha256}`; `library_not_found` 404, `base_zip_missing` 409, `restore_failed` 500;
  the swap is atomic and never touches environments; TC-DSK-082 turns green only through
  this route.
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

Each CF row's fixture is `tests/fixtures/protocols/<CF-id>/fixture.json`; the fixture, not
this prose, is the contract. It is a JSON object with:

- `id` and `guard`: the CF id; `scenario`: the primary scenario name; `protocol`: the frozen
  protocol the guard derives from; `milestone`: the first milestone that must pass it.
- `expected`: the expected kind and code, encoded as `protocol:<code>` for a stable protocol
  error (for example `protocol:manifest_replay`) or `os:<errno>` for an OS error (for example
  `os:ENOSPC`). `assert_no_partial: true` requires that the failure leaves no partial tree.
- optional `cases[]`: per-scenario entries `{id, protocol, expected, scenario}` for a CF that
  covers several vectors (CF-18 and CF-22); the case-level `protocol` is the derived protocol
  code named by `expected`, and the top-level fields describe the primary case.

The fixture root is `tests/fixtures/protocols/<CF-id>/`, with `capsules/`, `keys/`,
`archives/`, `environments/` and `hosts/` as subdirectories (empty subdirectories carry a
`.gitkeep`); the directory name is the CF id the fixture exercises, and each fixture is
authored by the first milestone whose exit gate names that CF. A CF without a fixture is
`not_run`, never `pass`. The fixture tree is committed: 14 CFs
(CF-1/2/4/5/8/9/10/11/12/13/18/19/21/22) have a `fixture.json`; the remaining CFs land
with their milestone commits.

CF-18 is the worked example: its `cases` are `duplicate_key`
(`protocol:manifest_duplicate_key`), `unknown_key` (`protocol:manifest_key_unknown`),
`expired` (`protocol:manifest_expired`) and `replay` (`protocol:manifest_replay`), and
`tests/test_assets_cf.py:213-271` exercises each against the real manifest verifier.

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

**M0 freeze (no code).** Sign this document at revision 2.5 and the five protocols:
CAPSULE-MANIFEST-v1, RECEIPT-STATE-v1, SLOT-ABI-v1, REMOTE-CAPSULE-v1,
ASSET-MANIFEST-v1. Gate: all five signed; this file and the protocols agree (the audit
checks the digests table, the plan format, the naming and the CF table); the release
branch has no pending schema change.

**M1-0 gate (added 2.4).** `python3 scripts/check_protocol_status.py` must print PASS: the
five protocol files, `docs/design/protocols/freeze.json` and `PROTOCOL-STATUS.md` agree on
version 2.5 and on one sha256 per file. Any drift stops M1; the 2.4/2.5 mismatch in this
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
3. **M2.5 desktop shell integration and installer.** Multi-tree layout and registry:
   `<version>-<tree_fp>` names, `trees.json`, no delete on upgrade, retired trees runnable,
   per-tree endpoints, uninstall keeps every other tree, explicit `tree forget --delete`
   (TC-DSK-076), tree topology cases TC-DSK-075/076 updated to multi-tree coexistence and
   proxy selection, `POST /api/v1/libraries/restore` (F5), workspace migration with
   rollback (TC-DSK-072), stock 5.12.67 non-destructive upgrade, `--keep-data` semantics,
   capability registry entries for assets, trees and restore. Gate: `TC-DSK-072`,
   `TC-DSK-075`, `TC-DSK-076`, F1/F2/F2b/F3/F5 green via
   `python3 scripts/desktop_fault_harness.py --scenario f1,f2,f2b,f3,f5` (harness committed
   with M2.5); REL-F2b is harness scenario `f2b` on the stock-5.12.67 host (non-destructive;
   a successful upgrade retires rather than deletes the replaced tree). The native installer
   suite runs as `dotnet run --project tests/native_setup -c Release -- <fresh-host-dir>` and must print `PASS: 106 native installer checks`;
   it proves promotion and upgrade lifecycle on synthetic `--upgrade-host` instances but has
   no stock-5.12.67 case. `python3 -m pytest tests/test_stable_roots.py
   tests/test_libraries_restore.py tests/test_receipt_chain.py -q`; `python3
   scripts/guard_api.py` PASS and `python3 scripts/guard_release.py` PASS.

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

The 2.5 follow-up records the owner's simplification: receipts and progress are written
into the executor tree's own run history (`data/history/`) instead of a fixed-root
sandbox receipt; the slot-state list is removed. The owner reads only verified,
sandbox-filtered deltas over the network.

### D26 No capability flags (decided 2026-12-10, owner-approved)
There is no capability declaration and no capability registry entry that gates behaviour:
owning, executing, pool serving and the desktop shell are the same application, and platform
availability is discovered at the call site (a missing display yields an ordinary platform
error). `trees.json` publishes only environment facts (platforms, interpreters, dependencies,
resources) for scheduling queries. The installer probes the fixed root and creates it, with
the bundled assets, when absent.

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
- D6 Protocol freeze (resolved 2.5; the 2026-12-10 2.5 correction fixed the receipt paths/streams
  without renumbering): five protocols — CAPSULE-MANIFEST-v1,
  RECEIPT-STATE-v1, SLOT-ABI-v1, REMOTE-CAPSULE-v1, ASSET-MANIFEST-v1 — are the first M1
  deliverable (M0). Owner approval for revision 2.5 is recorded in
  `protocols/APPROVAL-2.5.json`; any content change invalidates it.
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
  HANDOVER §2 plus `APPROVAL-2.5.json` (attestation, not a cryptographic signature);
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

- D19 Multi-tree layout (decided 2.5, owner-approved 2026-12-10): one fixed root holds a
  registry of trees named `<APP_VERSION>-<tree_fp>`; installs and upgrades add trees and
  never delete them; uninstall removes only the tree that called the uninstaller and
  keeps the other trees and their data. `tree forget --delete` removes one tree from the CLI.
  Several trees may run on one host, each published at `run/<tree_fp>.json`. This replaces
  the 2.4 single-instance rule; the per-sandbox lease (section 7.2) is the only mutual
  exclusion.
- D20 Owner/executor/proxy, receipts and queries (decided 2.5, owner-approved 2026-12-10):
  the owner submits with `executor_tree_fp` (+ optional `node_id`); the executor uses its
  own slots and interpreter; receipts are readable only by the executor, and the owner
  polls the signed receipt batches (this sandbox only), verifying the
  executor signature and filtering by `origin`. `env_score` is a query-time answer to the
  sandbox's environment requirement; `compute_score` is derived from the published headroom
sample (free cpu/mem/concurrency at publish time, never a static node count);
  capabilities are still checked before submit. The pool is lazy and triggered only by
  application tasks (section 13.1); it never executes tasks.

- D21 Pool broker (decided 2.5, owner-approved 2026-12-10): one broker process per fixed root is
  the only writer of `pool/` (index, leases, logs). It is started on demand by any tree, holds a
  single-instance lock and serves `status`, `query`, `admit`, `lease`, `release` and `gc` over a
  local socket; trees reach it through `/api/v1/pool/*`. Admission is idempotent per content
  digest, leases keep in-use assets from GC, and a query answers whether an operator,
  dependency or resource is usable in this fixed root (returning the missing entries). The
  broker never executes tasks.

- D21a The channel is owner-driven: the owner uses `GET` (queries, receipt polling,
  artifact fetch) and `POST` (pool actions and run control) on the executor; the executor
  never initiates a connection to the owner, so its "POST" exists only as the response to an
  owner `GET`. The owner records every run it starts in its own history with `origin` = its
  own tree (the owner is the initiator) and polls `GET /api/v1/receipts/{run_id}?since_seq=` to
  ingest signed events and show progress. Task liveness is **not** inferred from the absence
  of new receipts: a quiet poll only means no new events. The executor owns the authoritative
  run state and reports it as an explicit heartbeat (`{run_id,state,last_seq,updated_at}`);
  the owner treats a run as unknown only when the heartbeat is missing for more than three
  advertised intervals, or when the transport fails, and never converts silence into
  `failed`. A poll TTL on the executor only reclaims an orphaned run after the owner stops
  polling; it is a reclamation policy, not the failure signal. There are no executor-initiated
  callbacks, no `receipt_delta` push and no reverse `GET` from a peer. Closing the session
  stops polling and revokes the run.

- D22 Packages, capsules and admission (decided 2.5, owner-approved 2026-12-10; versioning
  amended by D23): a *provider* is a publishing unit with a unique name; operator ids are
  unique inside a provider and may repeat across providers, and
  every reference outside a provider is qualified `provider/operator`. A capsule is
  self-contained: building it writes the operator sources, params, dependency lock and the
  declared `required_slots`, `required_dependencies` and `required_resources` into the plan
  tree; the provider is recorded only as provenance and is never resolved at runtime.
  Sandbox initialisation is an owner action and MUST NOT check availability (the owner need
  not be able to run the capsule); it materialises the tree and publishes the requirements.
  The executor validates them on submission, before download or queue: slot ABI, dependency
  and resource availability, failing with `slot_missing`, `operator_abi_unsupported`,
  `dependency_missing` or `resource_unavailable`. The lifecycle is
  prepared(owner) -> submitted -> admitted|rejected(executor) -> running; once admitted a run
  uses the admitted snapshot and never re-resolves a provider.
- D23 Provider and route versions (decided 2.5, owner-approved 2026-12-10): provider
  *name* and *version* are independent, as with Python distributions; several provider
  versions coexist, each immutable, and a capsule requirement selects `name + version` at
  build time with a required PEP 440 range (for example `>=0.3,<0.4`, or `==0.3.1` for an
  exact pin). Resolution picks the highest installed version satisfying the range and records
  that exact version plus its content digest as provenance, so a later install cannot
  silently drift a run to a different version; an empty or unsatisfiable range is rejected.
  A route library has no library version: `.oproute` flattens its route operators under
  the provider and every route operator carries its own `version`; inside one provider
  `id + version` is unique (same id may have multiple versions), and a conflict reports
  provider, id, version and source file. Before a sandbox build or run, the installed
  libraries are checked against the capsule/workflow requirements and every missing
  `provider/operator/version` is reported by name.

- D25 Receipt pull (decided 2.5, owner-approved 2026-12-10): every received event is
  fetched by an owner `GET /api/v1/receipts/{run_id}?since_seq=`; the executor never calls
  back. Owner-started runs are recorded in the owner's history as initiator so the channel
  itself is observable and progress is shown from the owner's record.
- D24 Single running state (decided 2.5, owner-approved 2026-12-10): every installation,
  on any machine and at any path, runs the same application and the same state machine;
  there is no owner build, executor build or role flag. Capabilities are host facts
  discovered at publish time (platforms, interpreters, dependencies, resource headroom,
  presence of a desktop shell) and may be unavailable because of the OS (for example `ui`
  on headless Linux). A missing capability is reported as a capability, never as a
  different mode; all trees are otherwise equivalent peers.
