# Graph protocol — `operon.graph/1`

Status: **implemented (2026-12-11)**. This document is outside the signed 2.5
freeze set (`freeze.json` / `APPROVAL-2.5.json`, the five protocols listed in
`PROTOCOL-STATUS.md`); it does not re-open the signed set. Machine-readable
schema: [`graph-v1.schema.json`](graph-v1.schema.json).

Reference implementation: `operon/planning/graph_protocol.py`.
Binding resolution: `operon/libraries/binding.py` (implementation notes in
[`../GRAPH-BINDING-2026-12-11.md`](../GRAPH-BINDING-2026-12-11.md)).

## 1. Scope

A *graph* is the unit a user edits on the canvas and saves as a workflow, and
the unit a capsule embeds as its computation. `operon.graph/1` defines:

- the JSON document exchanged for graphs (`.wg.json` import/export and API
  payloads);
- the node binding triple that says **which library release supplies which
  operator**;
- a canonical serialization and a semantic digest (`graph_sha256`);
- compatibility rules so graphs written before this protocol remain readable.

It does **not** define execution, capsules, assets, receipts or the operator
ABI. Those keep their own protocols (`CAPSULE-MANIFEST-v1.md`,
`RECEIPT-STATE-v1.md`, `OPERATOR-SDK-v4.md`, `ASSET-MANIFEST-v1.md`).

## 2. Document shapes

Two shapes are accepted on input; only the envelope is written by `upgrade`.

### 2.1 Envelope (canonical write form)

```json
{
  "format": "operon.graph/1",
  "graph": { "schema_version": 3, "name": "...", "nodes": [], "...": "..." },
  "graph_sha256": "0123...cdef"  // 64 lowercase hex chars
}
```

`format` is exactly `operon.graph/1`. `graph` is the graph object (§2.2).
`graph_sha256` is the digest of §4. No other top-level keys are allowed.

### 2.2 Graph object

| Field | Type | Required | Notes |
| --- | --- | --- | --- |
| `schema_version` | integer `2` or `3` | yes | readers accept 2 and 3; writers emit 3 |
| `name` | string or null | no | display name; excluded from the digest |
| `base_dir` | string or null | no | working directory of the graph; **included** in the digest |
| `nodes` | array of node | yes | §2.3 |
| `edges` | array of edge | yes | `{id, source, target, sourceHandle, targetHandle, adaptation}` |
| `memory` | object or null | no | memory policy; excluded from digest |
| `params` | object | no | workflow-level parameters; **included** |
| `runtime` | object or null | no | runtime hints; excluded from digest |
| `manifest_extra` | object or null | no | free-form manifest metadata; **included** |
| `interface` | object or null | no | typed workflow inputs/outputs; **included** |
| `plugin_lock` | object | no | `{library: {name: version}}` reproducibility pins; **included** |

Unknown keys are rejected unless they begin with `x-` (§6).

### 2.3 Node object

| Field | Type | Required | Notes |
| --- | --- | --- | --- |
| `id` | string | yes | unique within the graph |
| `kind` | `source` \| `operator` \| `route` \| `script` | yes | §3 binding rule applies to `operator` only |
| `position` | object `{x, y}` | yes | layout only; excluded from digest |
| `title` | string | no | layout only; excluded from digest; default `""` |
| `operator` | string or null | for `operator` nodes | operator id/name, e.g. `fastqc` |
| `library` | string or null | for `operator` nodes (v3) | library name, e.g. `operon-core` |
| `library_version` | string or null | for `operator` nodes (v3) | library release, e.g. `1.0.0` |
| `script` | object or null | no | legacy/scripted node body |
| `params` | object | no | execution values, per workflow; included in digest |
| `context_params` | object or null | no | included |
| `source` | object or null | no | `Source` (reader/path/dims/labels/args); included |
| `input_count` | integer or null | no | legacy input arity |
| `route` | object or null | no | nested route graph (legacy pins) |

Binding triple: **`(library, library_version, operator)`**. There is no
per-operator version: an operator has no independent release, exactly like a
Python function has no version while its distribution does.

## 3. Binding rules

1. Every node with `kind == "operator"` carries all three binding fields.
   Missing any field is `graph_binding_required`.
2. `(library, library_version, operator)` must resolve to exactly one operator
   in the library catalog. No catalog entry is `operator_unknown`; more than
   one is `operator_ambiguous` (the same operator name may exist in different
   libraries, which is legal).
3. **Within one `(library, library_version)` the operator name is unique.**
   This is a protocol-level invariant checked when a catalog is loaded
   (`duplicate_operator_in_library`, parse refused). The build/import side is
   enforced by the wheel packaging path, not here.
4. A node whose `library_version` is not installed is `library_not_installed`.
   An installed library with a different release is `library_version_mismatch`.
5. Historical graphs (`schema_version == 2`) may omit the binding fields on
   the wire. Readers backfill them from the catalog when the match is unique
   and never rewrite the file until the user saves. Saving preserves the
   incoming `schema_version` and writes all three binding fields; use
   `upgrade_document` when a v3 document is required.
6. `route` sub-graphs follow the same rule recursively.

## 4. Canonical JSON and digest

`graph_sha256 = hex(sha256(canonical_json({"format": FORMAT, "graph": semantic})))`
(64 lowercase hex characters, no prefix), where:

- The value is **bare lowercase hex**. A `sha256:` prefix is forbidden and
  must be rejected by readers; `CAPSULE-MANIFEST-v1`/`MANIFEST` already store
  the same bare digest.

- `canonical_json` is UTF-8, object keys sorted, separators `,` and `:`, no
  NaN/Infinity (`allow_nan=False`), integers rendered as integers.
- `semantic` is the graph after `schema_version` is normalized to `3` and the
  non-semantic fields `position`, `title`, `memory`, `runtime` are removed —
  at every depth, including inside nested `route.graph`. Extension keys
  (`x-*`) are removed at every depth.
- `semantic` includes `base_dir`, `params`, `context_params`, `edges`,
  `interface`, `plugin_lock`, `manifest_extra`, `source`, `input_count`,
  `script`, and all three binding fields.

`graph_sha256` therefore ignores layout, names, memory/runtime policy and
extension data, and changes when any semantic input changes. A v2 graph and
its backfilled v3 form have the same digest.

Consumers compare `graph_sha256` with `graph_digest_mismatch`; capsule and
receipt code may reuse the same function so a graph can be matched across both.

## 5. Compatibility

| Change | Class |
| --- | --- |
| add an optional field with a default | minor, backward compatible |
| add an optional `x-` extension | out of digest, compatible |
| remove a field, change its meaning, tighten a constraint | major (`operon.graph/2`) |
| new required binding field | major |

Readers accept `schema_version` 2 and 3 (`SUPPORTED_SCHEMA_VERSIONS`); unknown
versions fail with `graph_format_unsupported`. `protocol_document` and
`upgrade_document` emit 3; ordinary workflow saves keep the incoming version,
so a v2 graph stays v2 (with bindings backfilled) until it is explicitly
upgraded.

## 6. Extension fields

Top-level, graph-level and node-level extension keys must start with `x-`.
They are validated as opaque JSON, stripped before model validation (so they
never reach strict internal models) and excluded from the digest. Any other
unknown key is `graph_schema_invalid`.

## 7. Error codes

| Code | HTTP | Meaning |
| --- | --- | --- |
| `graph_format_unsupported` | 422 | `format` is not `operon.graph/1`, or `schema_version` is not 2/3 |
| `graph_schema_invalid` | 422 | document does not satisfy the JSON schema; `details.errors` lists up to 20 pydantic paths |
| `graph_binding_required` | 422 | an operator node is missing `operator`, `library` or `library_version`; `details.nodes` lists `{node_id, missing}` |
| `operator_unknown` | 422 | no catalog entry for the triple; `details.operator`, `details.candidates` |
| `operator_ambiguous` | 422 | more than one catalog entry when no library was named; `details.candidates` |
| `library_not_installed` | 422 | named library is not installed; `details.nodes` |
| `library_version_mismatch` | 422 | library installed at another release; allowed only with `allow_version_mismatch` |
| `graph_digest_mismatch` | 422 | `graph_sha256` does not match the recomputed digest |
| `duplicate_operator_in_library` | parse | catalog invariant violated at load time, not a document error |

Boundary note: the strict binding gate runs at the HTTP/API boundaries
(workflow save, job launch, graph protocol validation), not inside the
low-level compiler, so internal and test-only compile paths that carry legacy
graphs still work. `validate_graph_bindings` is the shared report model behind
all those gates: `bound`, `missing`, `library_not_installed`,
`version_mismatch`, `operator_unknown`, `operator_ambiguous`, plus
`override: true` when a version mismatch was explicitly allowed.

## 8. Python API

```python
from operon.planning.graph_protocol import (
    FORMAT, canonical_json, graph_sha256, protocol_document,
    validate_graph_document, upgrade_document,
)

graph = validate_graph_document(document)                 # Graph, bindings checked
graph = validate_graph_document(document, require_digest=True)
envelope = protocol_document(graph)                       # {format, graph, graph_sha256}
envelope = upgrade_document(document)                     # v2 -> v3 envelope
sha = graph_sha256(graph)                                 # 64 hex chars
```

`validate_graph_document(..., require_bindings=True)` additionally enforces the
binding gate for callers that want a document-level check. `installed=` and
`allow_version_mismatch=` follow the same semantics as
`validate_graph_bindings`.
