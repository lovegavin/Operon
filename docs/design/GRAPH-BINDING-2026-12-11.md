# Graph binding — library + version + operator (2026-12-11)

Status: **implemented**. This page is the implementation note for the binding
rules defined by [`protocols/GRAPH-v1.md`](protocols/GRAPH-v1.md); the protocol
document is authoritative if the two disagree.

Reference implementation: `operon/libraries/binding.py` (resolution, backfill,
validation) and `operon/planning/graph_protocol.py` (document/digest protocol).
No new protocol version is introduced; `Graph.schema_version` stays
`Literal[2, 3] = 2` so every existing graph keeps loading.

## 1. Why a binding triple

An operator name alone is ambiguous: `fastqc` can exist in `operon-core` and in
a third-party wheel, and the same library name can be installed at several
versions. Every operator node therefore names **which release supplies which
operator**:

```
(library, library_version, operator)
```

There is deliberately **no `operator_version`**. Operators have no independent
release number — a function does not have a version, its package does (the
Python analogy). The version of the supplying library fully identifies the
operator implementation, and the library `descriptor` already carries `id` and
`version`; duplicating a per-operator version would create a second source of
truth that no installer or wheel can maintain.

`kind == "operator"` nodes must carry all three values. This is enforced by the
binding validator, not by a `Literal`, because legacy v2 graphs legitimately
lack the fields and must remain readable.

## 2. Graph node fields

Defined in `operon/planning/graph_models.py:57-74` (`GraphNode`).

| Field | Type / constraint | Meaning | Required for `kind=="operator"` |
| --- | --- | --- | --- |
| `library` | `str \| None`; `^[A-Za-z0-9_][A-Za-z0-9_.-]{0,119}$` | Library/package name, e.g. `operon-core` | yes (save + run) |
| `library_version` | `str \| None`; `^[0-9][0-9A-Za-z.+_-]{0,63}$` | Exact installed release, e.g. `1.0.0` | yes (save + run) |
| `operator` | `str \| None` (existing field) | Operator id/name, e.g. `fastqc` | yes (save + run) |

All three are optional at the model layer (`None` default) so old JSON validates.
`extra="forbid"` continues to reject unknown keys.

## 3. Library-side resolution

`load_bindings(seed_root=...)` reads the factory seed
(`library/seed/operon/builtin_packages.json`, `protocol_version: 4`). Each
`packages[]` entry has `name`, `version` and `descriptors[]`; every descriptor
provides `id` and `version`. The result is `operator_id -> [OperatorBinding]`
(`OperatorBinding(library, library_version, operator_id)`), plus a
`(library, library_version) -> {operator_id: version}` index.

Protocol constraint: **within one `(library, library_version)` an operator name
is unique**. The reader (`load_bindings`) rejects a manifest that violates it
with `duplicate_operator_in_library`; the writer (whl-pack build/import) must
enforce the same rule. The bundled seed currently satisfies it: 7 packages,
0 duplicates (`operon-core` 1001, `operon-microbiome` 26, `operon-hic` 7,
`operon-plots` 12, `operon-expression` 13, `operon-genetics` 21,
`operon-readers` 110).

`resolve_operator_binding(operator_id, *, library=None, library_version=None)`
returns the single matching binding; zero matches raise
`BindingError("operator_unknown")`, more than one raises
`BindingError("operator_ambiguous", candidates=[...])`. Ambiguity across two
libraries is legal and intended; the user (or backfill) must disambiguate.

## 4. Statuses and error codes

`validate_graph_bindings(graph, *, installed=None, allow_version_mismatch=False)`
returns one row per operator node:
`{node_id, status, library, library_version, operator, reasons, override}`.
Nested route node ids are prefixed `route_id/node_id`.

| Status | Meaning | HTTP code on save/run |
| --- | --- | --- |
| `bound` | Triple present, library installed, version matches | — |
| `missing` | Any of operator/library/library_version absent | `graph_binding_required` (422) |
| `operator_unknown` | Operator not found in the seed/installed catalog | `operator_unknown` (422) |
| `operator_ambiguous` | Name exists in >1 library (or >1 version without pins) | `operator_ambiguous` (422) |
| `library_not_installed` | `library` not present in the installed set | `library_not_installed` (422) |
| `version_mismatch` | Library installed, but not `library_version` | `library_version_mismatch` (422) |
| `duplicate_operator_in_library` | Reader-side manifest violation | rejected at load (422) |

`installed` may be a plugin-state mapping (`packages`/`descriptors`, as returned
by `application.binding_installed()`), a set of `(library, version)` pairs, or a
mapping `library -> versions`; omitted it is derived from the current library
root / seed. `allow_version_mismatch=True` demotes `version_mismatch` to
`bound` with `override: true` and a reason; it never rescues `missing`,
`unknown`, `ambiguous`, or `not_installed`.

## 5. Save gate

`POST /api/workflows/save` (`src/web/api.py:272`) first backfills uniquely
resolvable nodes on an in-memory copy, then calls `ensure_bindings_present`
(`operon/libraries/binding.py:421`). If any operator node still lacks one of the
three fields, the request is rejected **before** anything is written:

```json
{
  "message": "算子节点缺少库绑定: n1",
  "code": "graph_binding_required",
  "details": {
    "nodes": [{"node_id": "n1", "missing": ["library", "library_version"]}]
  }
}
```

The desktop route save path (`WorkflowService.save`,
`operon/application.py:354`) only backfills and records annotations; the strict
gate lives at the HTTP boundary so internal services and tests that save
in-memory graphs keep working. A successful save returns the saved record plus
`bindings_backfilled` / `bindings_unresolved` when non-empty.

## 6. Run / compile gate

`operon/application.py:397 _require_bindings` runs on every launch:
`WorkflowService.launch` (`:471`), `_launch` (`:480`) and
`_prepare_submission` (`:499`); it is the rejecting gate. `application.validate`
(`:116`) is advisory — it backfills first and returns the per-node `bindings`
report (`/api/validate`, `operon/control_api.py:441`) so the UI can show the
status, but only launch/compile rejects. Backfill runs first in both paths, so
legacy graphs that can be resolved still run. Any remaining problem rejects with
HTTP 422 and

```json
{"code": "library_not_installed",
 "message": "Graph binding rejected for n1: library_not_installed",
 "details": {"protocol": "operon.graph/1",
             "nodes": [{"node_id": "n1", "status": "library_not_installed",
                        "reasons": ["library not installed: ..."]}]}}
```

`allow_version_mismatch=true` (job creation / validate query flag) is the only
permitted degradation: the run proceeds and the launch/validate response carries
`binding_override: true`; the value is also recorded in the job's runtime
metadata. `library_not_installed` is never overridable.

## 7. Legacy graphs and migration

- **Read**: `RouteLibrary._reload` (`src/web/routes.py:40-75`) backfills each
  saved graph in memory and remembers per-key `bindings_backfilled` /
  `bindings_unresolved`. `GET /api/workflows/{key}` (`src/web/api.py:293`) and
  `RouteLibrary.get` (`src/web/routes.py:116`) add those lists to the response.
  **Files are never rewritten on read**; only an explicit user save persists
  the filled fields.
- **Save**: incoming values are never overwritten. A save preserves the incoming
  `schema_version`; the three fields are persisted as part of the graph.
  `upgrade_document` / `protocol_document` emit version 3 when a caller wants a
  v3 envelope.
- **Import** (`POST /api/workflows/import`, `.wg.json` / route bundles): returns
  the bare graph object for compatibility with existing clients, so
  `bindings_backfilled` is not injected there; the filled fields are already in
  the returned graph. Protocol envelopes with `format: "operon.graph/1"` are
  validated semantically and their `graph_sha256` is verified.
- **Unresolved** nodes stay empty (`library`/`library_version` null) and are
  listed in `bindings_unresolved`; the UI must ask the user to choose a library
  before saving.

## 8. Call chain (file:line, current tree)

| Step | Location |
| --- | --- |
| Desktop save | `src/web/api.py:272` `save_workflow` → `operon/application.py:354` `WorkflowService.save` |
| Save backfill | `operon/libraries/binding.py:298` `backfill_graph`; presence gate `:421` `ensure_bindings_present` |
| Save persist | `src/web/routes.py:126` `RouteLibrary.save` (`operon/application.py:363`) |
| Read/list | `src/web/routes.py:40` `_reload`, `:58` backfill, `:116` `get`; `src/web/api.py:293` `get_workflow` |
| Run gate | `operon/application.py:397` `_require_bindings` ← `:473` `launch`, `:480` `_launch`, `:500` `_prepare_submission` |
| Validate gate | `operon/control_api.py:441` `validate` → `operon/application.py:116` `validate` |
| Resolution | `operon/libraries/binding.py:252` `resolve_operator_binding`; table `:172` `load_bindings` |
| Report | `operon/libraries/binding.py:343` `validate_graph_bindings` |
| Document protocol | `operon/planning/graph_protocol.py` `validate_graph_document` / `protocol_document` / `graph_sha256` |
| Error payload | `src/web/api.py:131` `GraphError` handler (`code`, `details`) |

## 9. API contract for the UI

- **Fields**: every operator node in `graph.nodes` carries `library`,
  `library_version`, `operator`; preserve them on round-trip.
- **Annotations**: `GET /api/workflows/{key}` may add top-level
  `bindings_backfilled: [node_id]` and `bindings_unresolved: [node_id]`
  (nested ids are `route_id/node_id`). They are metadata, not graph fields.
- **Errors**: show the nodes from `details.nodes`; `graph_binding_required`
  means "choose a library for these nodes"; `library_not_installed` /
  `library_version_mismatch` offer the override only for version mismatches.
- **Override**: pass `allow_version_mismatch=true` to `POST /api/jobs` (or the
  validate endpoint); the response contains `binding_override: true`, which the
  UI must display as a degraded run.
- **No operator-version field**: do not render or send `operator_version`.

## 10. Tests

`tests/test_graph_binding.py` (12 tests, all passing) covers: missing binding →
422; legacy load → backfill; cross-library ambiguity →
`operator_ambiguous`; not-installed → `library_not_installed`; version
mismatch → reject / override; run gate; save persistence; duplicate detection;
uniqueness in the bundled seed; canonical digest; deleted pin → reject.

## 11. Out of scope

- Enforcing uniqueness at wheel build/import time (owned by whl-pack).
- Auto-upgrading saved files: reads never write.
- Operator-level versions (explicitly rejected).
