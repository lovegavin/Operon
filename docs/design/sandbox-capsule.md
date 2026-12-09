# Sandbox capsules: reproducible execution units

Status: design baseline for the 6.0.0 line (implementation lands in 6.0.x patches).
It extends the 6.0 stable-data layout; it does not replace the installer or
workspace formats.

The application is a shell: it builds a sandbox, submits a run, polls a receipt
and shows results. The sandbox is the unit of execution and reproducibility;
the capsule is the portable, self-contained form of a finished sandbox.

## Goals

- A sandbox contains everything needed to run a task: graph, parameters,
  environment snapshot, operator sources and input data.
- The sandbox runs without the application: a local or remote executor can start
  it from its directory alone, and a capsule can recreate it elsewhere.
- The application tracks progress only through an atomic receipt file.
- Input data and operator sources used by the task are copied into the sandbox
  (not referenced), so deleting the workspace does not break the sandbox.
- Large resources may stay external when their sha256 matches, so capsules stay
  small without losing reproducibility.
- Local and remote execution use the same layout, receipt and capsule format.

## Non-goals

- Container-grade isolation in the first milestone (see Isolation levels).
- Replacing the operator library release process or the environment catalog.
- Keeping every run forever: retention remains an explicit policy.

## Terms

| Term | Meaning |
| --- | --- |
| Task | One submitted graph run and its declared inputs/outputs. |
| Sandbox | Directory tree holding one task's frozen inputs, code, environment and outputs. |
| Executor | Supervisor process that runs one sandbox and owns its receipt. |
| Receipt | `receipt.json`, the only progress and status channel. |
| Capsule | Compressed, checksummed form of a finished sandbox that can be restored. |

## Layout

```
<stable-root>/data/sandboxes/<task-id>/
  task.yaml              # graph id/version, params ref, input refs, output policy
  graph.json             # frozen graph snapshot
  params.json            # frozen parameter values (defaults materialised)
  environment.json       # environment snapshot, see below
  inputs/                # copies of every input file or directory
  inputs/inputs.lock.json# origin path, size, sha256, mtime per entry
  operators/             # source copies of the operator packages used by the graph
  operators/plugin.lock.json # package name, version, source path, sha256 per file
  resources/             # resource descriptors (external links or local copies)
  run/                   # process state, stdio and scratch space
  outputs/               # produced artifacts, subject to the retention policy
  receipt.json           # atomic status document, written by the executor
```

`task.yaml` fields: `schema`, `task_id`, `graph`, `params`, `inputs`,
`resources`, `outputs.retain` (default `true`), `outputs.migrate_to` (optional),
`limits` (timeout, memory hint), `platform`.

## Workspace and sandbox

The workspace (`<stable-root>/data/workspace`) is the project area users see:
their files, notebooks and results, plus the job and execution ledger under
`.studio/`. A sandbox is not a directory below the workspace; it is a sibling
under `<stable-root>/data/sandboxes/<task-id>/` that freezes one graph, its
inputs, parameters, operators and environment recipe.

The application (or the scheduling service) launches the runner on the host with
the sandbox path, for example `operon-sandbox-runner run <sandbox-root>`. The
sandbox never launches the runner: the runner is the host process that reads the
sandbox, provisions its environment, runs the frozen graph, writes receipts and
stops on request. When the run ends, retained outputs and the receipt are merged
back into the workspace ledger, which is how a sandbox still participates in the
user's project.

## Receipt protocol

- Written by the executor, never by the application.
- Atomic update: write `receipt.json.tmp`, fsync, rename over `receipt.json`.
- The application polls the file (mtime/hash) and never infers state from stdout
  or process liveness.
- Terminal states: `succeeded`, `failed`, `cancelled`. A killed executor leaves a
  non-terminal receipt; the application may recover it from `run/` and resume or
  fail it explicitly.

```json
{
  "schema": "operon.sandbox.receipt.v1",
  "task_id": "...",
  "sandbox_id": "...",
  "state": "queued|running|succeeded|failed|cancelled",
  "progress": {"completed": 5, "total": 6, "current": "antibody_cdr_redesign"},
  "steps": [{"id": "...", "state": "succeeded", "started_at": "...",
             "finished_at": "...", "outputs": ["outputs/..."]}],
  "outputs": ["outputs/report.json"],
  "error": null,
  "updated_at": "..."
}
```

## Input migration

When the application builds a sandbox it resolves each declared input through the
workspace, copies it into `inputs/` and records origin plus sha256 in
`inputs.lock.json`. Because resolution already knows the workspace root, the same
code migrates legacy inputs; no separate "where did this come from" heuristic is
needed. Symlinks are resolved before copying; linked files are copied by content.

## Operator slicing

The frozen graph determines which operator packages are needed. The builder copies
only those packages from the installed library into `operators/`, plus their
sidecars and plugin metadata, recording every file's sha256 in `plugin.lock.json`.
The library release stays authoritative; the sandbox pins a slice of it.

## Environment management stays in the application

The application owns the environment lifecycle; the sandbox only consumes a
frozen snapshot of it. Concretely the application:

- maintains the environment catalog and the declared platform limits;
- installs and prepares environments (`prepare`), including dependency wheels and
  managed resources, and reports per-item readiness;
- checks environments (`check`/`verify`) before a task is submitted, and repairs
  or re-preps them when the check fails;
- records the resulting environment state in its registry and exposes it through
  the platform API/MCP surface;
- hands the resolved environment path (or remote equivalent) to the executor.

An executor never installs environments and never edits the catalog. If a
sandbox requires an environment that is not ready, the application prepares it
before submission; the receipt then records `environment: ready` and the executor
starts with the frozen snapshot. Restoring a capsule asks the application to
rebuild the environment from `environment.json` first, then resumes the sandbox.
### Plugin lock and the provisioning recipe

`plugin_lock` (graph and task metadata) pins each operator's implementation
identity, `{operator: pin}`, so the executor resolves the same plugin code that
produced the graph. It is not a description of environments, dependencies or
resources, and it must not point at machine-local paths.

A capsule that may run on another machine therefore records one self-contained
provisioning recipe, `environment.json`, produced from what the application
actually did when it prepared the environment:

```json
{
  "schema": "operon.sandbox.environment.v1",
  "name": "proteinmpnn",
  "platform": "win32-x64",
  "plugin": {"operator": "antibody_cdr_redesign", "pin": "sha256:..."},
  "runtime": {"python": "3.11", "installers": [{"manager": "pip", "url": "...", "sha256": "..."}]},
  "dependencies": [
    {"manager": "pip", "requirement": "torch==2.3.1", "urls": ["https://...", "https://mirror/..."], "sha256": "..."}
  ],
  "resources": [
    {"name": "v_48_020.pt", "urls": ["https://..."], "sha256": "...", "dest": "vanilla_model_weights/"}
  ],
  "activate": {"env": {"OPERON_ENV": "proteinmpnn"}, "path_prepend": ["<env>"]},
  "checks": [{"command": ["python", "-c", "import torch"], "expect_exit": 0}],
  "provenance": {"app_version": "6.0.0", "library_code": "d3468ba5...", "environment_config": "..."}
}
```

Every artifact carries at least one concrete URL and a sha256, plus mirror URLs
in priority order; the order in which the application tried them is recorded.
There is no abstract "link" object: a resource is copied into the capsule,
downloaded from a recorded URL into the sandbox, or exposed as a read-only
external path or URL, and the recipe says which.

### The independent sandbox runner

Capsules are executed by a separate runner, `operon-sandbox-runner`, that
implements the stable `operon.sandbox.v1` protocol: unpack the capsule, provision
the environment from `environment.json`, run the frozen graph, write receipts,
expose resources, and stop on request. The runner is versioned on its own. The
application, operator library and environment configuration may keep moving, and
a capsule from 6.0.0 still runs because the protocol and recipe are frozen in
the capsule. The runner installs dependencies and resources inside its sandbox
root, so nothing leaks into the host; plugins read those files through the
exposed paths or links rather than through the application.

## Environment snapshot

`environment.json` is a snapshot, not a name:

```json
{
  "schema": "operon.sandbox.environment.v1",
  "name": "proteinmpnn",
  "platform": "win32-x64",
  "python": {"version": "3.11", "source": "managed", "path": "..."},
  "dependencies": [{"requirement": "torch==2.4.1", "channel": "..."}],
  "resources": [{"name": "proteinmpnn", "mode": "external",
                 "path": "D:/...", "sha256": "..."}],
  "created_at": "..."
}
```

Resources are either `copy` (payload inside the capsule) or `external` (a path or
URL plus sha256). External entries are reused only when the checksum matches;
otherwise the restore path downloads them through the platform resource API.

## Capsule

```
<task-id>.capsule.manifest.json
<task-id>.capsule/
  inputs.tar.gz
  operators.tar.gz
  environment.json
  outputs.tar.gz        # only when retained
```

The manifest lists the schema version, platform, entry hashes and the original
receipt digest. Compression is tar.gz, the universal format; the manifest records the codec so
future formats stay readable. Capsule granularity is one graph run. Capsule creation compresses `inputs/` and
`operators/` in place as specified; the sandbox tree may be deleted afterwards.

## Output policy

- Default: `outputs.retain: true`, outputs stay in the sandbox and are compressed
  into the capsule.
- `retain: false`: outputs are migrated to `outputs.migrate_to` before archiving,
  and the capsule records that outputs were intentionally not retained.

## Restore plugin

A new application plugin consumes a capsule:

1. verify the manifest schema and every entry hash;
2. extract inputs and operators (optionally into a target workspace root);
3. rebuild the environment from `environment.json` through the environment API,
   reusing external resources whose sha256 matches and downloading the rest;
4. regenerate `task.yaml`, `graph.json` and `params.json`;
5. submit to a local or remote executor, then compare the new receipt's step
   outputs with the capsule's manifest for reproducibility checks.

Failure modes are explicit: hash mismatch, missing external resource, unknown
schema version, unsupported platform. None of them silently degrade to "run
anyway".

## Local and remote parity

The executor is the same component in both cases. Remote adds two operations:
upload the sandbox (tar/rsync) and transport back `receipt.json` plus retained
outputs. Remote cleanup removes only its own `code-*` trees and finished sandbox
scratch, never `data/`.

## Isolation levels

| Level | Scope | When |
| --- | --- | --- |
| L1 | Fixed sandbox root, cleaned child environment, receipt-only writes by contract | first milestone |
| L2 | Windows AppContainer / Linux bwrap restricting writes to the sandbox root | follow-up |
| L3 | Container or remote executor running the same capsule | later |

## Compatibility

- 6.0 installations keep `data/{library,environments,workspace,logs}`; sandboxes
  live under `data/workspace/sandboxes/` by default.
- Existing jobs remain readable; the new layout is additive.
- Capsule schema is versioned independently of the application version.

## Milestones

1. M1: sandbox builder (inputs, operator slice, environment snapshot) and receipt
   protocol; application reads receipts for new runs.
2. M2: output policy and capsule creation, manifest and hashes.
3. M3: restore plugin (verify, extract, environment rebuild, resubmit).
4. M4: remote transport and remote executor parity.
5. M5: L2 isolation and retention quotas.

## Acceptance tests

- T1: delete the source workspace after building; the sandbox still runs.
- T2: kill the executor mid-run; the application recovers state from the receipt.
- T3: capsule restored on a clean machine produces identical output hashes.
- T4: external resource with matching sha256 is reused; a mismatched one is refused
  and re-downloaded through the platform.
- T5: `retain:false` migrates outputs out and the capsule records it.
- T6: remote round trip yields the same receipt states as local.
- T7: repeated polling never starts a second execution.
- T8: sandbox paths with spaces and non-ASCII characters work end to end.

## Decisions recorded

- Sandbox root: `<stable root>/data/sandboxes/<task-id>/` (user decision, 2026-12-10).
- Capsule codec: tar.gz, one universal format for local and remote (user decision).
- Granularity: one sandbox per graph run (user decision).
- Release train: the 6.0.0 line; no separate 6.1 branch. Implementation ships in
  6.0.x patches on top of this baseline.