# SLOT-ABI-v1 (normative)

Status: frozen at 2.4 (owner sign-off 2026-12-10, D6). Companion to CAPSULE-MANIFEST-v1.

## 1. Two namespaces, never merged

- **`operon_slot`** — the slot runtime, shipped inside every slot
  (`versions/<ver>-<sha12>/slots/<slot_abi>/<slot_version>/`). It provides `Step`, `Base`,
  `Form`, `FileArtifact`, `Context`, `StepError`, `Reader`, encoders and the step
  request/result codec. It is frozen per `slot_abi`; it is not application source and MUST
  NOT import `src.web.*`, `operon.web`, or any HTTP/UI module.
- **`sdk/`** — the slot's operator-facing code slice: a frozen `operon_sdk/` plus the
  compatibility shims for the legacy import roots operators use (`src.core`,
  `src.core.forms`, `src.task.step.base`, `src.task.context`, `operon.*`). It ships with
  the slot and is trusted application code; capsules only declare
  `protocol.required_sdk_sha256` (see section 5).

The slot host process (`slot_main`) imports only `stdlib` + `operon_slot`. It spawns one
fresh interpreter per step (`step_worker`) whose `sys.path` is, in order:
`<slot>/operon_slot`, `<slot>/sdk`, `<environment>/Lib/site-packages`, `<environment>/lib/python3.11/site-packages`. Application `src/` and `operon/` MUST NOT appear on that path.

## 2. Import allowlist

`step_worker` installs an import hook and records every top-level module imported after the
step starts. Allowed: stdlib, `operon_slot`, `operon_sdk`, modules resolvable inside
`<slot>/sdk`, and modules from the materialised environment. Any other absolute import
(including `operon.*` engine modules and `src.web.*`) fails the step with
`slot_abi_violation`. The audit result is one receipt line (`state:"failed"`,
`error_code:"slot_abi_violation"`).

## 3. Step I/O (STEP-IO-v1)

Request (JSON, stdin or request file):

```
{schema:"step-io/1", step_id, attempt, epoch, operator, params_path,
 inputs:[{name, path, sha256}], output_dir, memory_in}
```

Result: `{schema:"step-io/1", status, outputs:[{name, path, sha256, media_type}],
memory_out, events:[{at, level, message}], error:{code,message,traceback}}`.

Both shapes are the frozen forms of `operon/env_worker.py` `request/result`; divergences
found in `operon/isolated_worker.py` are retired or wrapped, not merged silently.

## 4. Filesystem exposure

- `manifest.json`, `graph.json`, `params/**`, `inputs/**`, `sdk/**`, `operators/**` are
  materialised read-only (0444/0555; Windows: read-only attribute + ACL deny-write for the
  slot user). Writes fail with `EACCES`; a check after the step records any hash change.
- `runs/<step_id>/` is the only writable tree; `tmp/` is per-step and purged on success.
- `memory.json` is untrusted data produced by a step: validated against a schema, never
  used as a resume oracle, never trusted to reconstruct decision state.

## 5. SDK slice (decision D11, slot-owned)

The SDK is built once per application release by `scripts/build_sdk_slice.py`, which computes
the static closure of `library/seed/operators/**` and writes
`slots/<slot_abi>/<slot_version>/sdk/` plus `sdk/manifest.json`
(`{slot_abi, slot_version, sdk_version, sdk_tree_sha256, shim_roots, files{path,sha256}}`).
The slice ships inside the slot, never inside a capsule. A capsule records
`protocol.required_sdk_sha256`; the slot computes the tree hash of its own `sdk/` and refuses
a step with `needs_slot` unless it equals that value. Absent or unmatched requirements fail
with `needs_slot`, never with a silent fallback. The slice MUST pass
`python -I -c "import sdk_closure_check"` against a clean interpreter with no application
checkout, and MUST NOT contain `src/web`, `operon/web`, `operon/dependencies.py` or any
module that opens sockets/HTTP. A shipped operator whose imports fall outside the slice fails
the library release with `sdk_slice_incomplete`.

Rationale: operators today import `src.core.forms`, `src.task.context`,
`src.task.step.base`; the `operon_sdk` export list is insufficient (audit P0-01), so the slot
carries the curated slice and its shims, and library CI imports every operator against it
with no application `src/` on `sys.path`. Long-term replay never embeds SDK code in a capsule: a pinned capsule keeps the
`sdk_tree_sha256` of the slot build that produced it, and that slot build is retained with
the application release (section 1). A capsule whose slot build is gone is not resumable
and answers `needs_slot`; it is never silently re-run against a different SDK.

## 6. Platform declarations

Each operator ships `platforms.json`; binaries under `operators/**` MUST be declared by
platform and sha256. A step whose declared platforms do not include the execution host fails
before materialisation with `unsupported_platform`.

## 7. Tests

- The audit fixture: a clean venv + capsule runs every shipped operator (all 20) with no
  application checkout on `sys.path`.
- Import-audit: an operator that imports `src.web.service` fails with `slot_abi_violation`.
- Read-only: a step writing `params/` or `inputs/` fails; hash unchanged.
- Two-ABI: `env_worker` fixture and `isolated_worker` fixture produce the same STEP-IO-v1
  result for the same step.