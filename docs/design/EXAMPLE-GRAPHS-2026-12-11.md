# Read-only example graphs (whole-graph templates)

> Design record, 2026-12-11. Status: implemented behind the existing web API,
> CLI and action catalogue; no commit, no push. Baseline: current working tree.
> Related: `docs/design/CAPSULE-IMPLEMENTATION-2026-12-11.md`,
> `docs/design/protocols/ASSET-MANIFEST-v1.md`,
> `docs/design/protocols/CAPSULE-MANIFEST-v1.md`.

## 1. Product definition

An **example** is a read-only whole-graph template. Its content has the same
shape as a capsule plan — `graph` + `parameters` + `asset-plan` + optional
`inputs/` — but it is not executable and owns no identity or run tree.

- Opening an example is a pure read: the client receives a complete graph with
  every node inlined, plus its parameters and its example-level asset plan. The
  client then creates an ordinary, editable workflow from that payload.
- An example never contains a route node. Routes are an internal authoring
  construct; the build step expands them completely.
- Examples are generated at build time from the 79 bundled template routes
  (`library/seed/routes/<key>/`). Curated examples can be added later without
  changing the generator; they use `source: "curated"`.
- Examples are discovered from the installed library seed, never from user
  state. `list`, `get`, `open` and `verify` do not read or write user files and
  do not touch the network.

Non-goals: example execution, example version pinning, per-user example
storage, or editing a stored example in place.

## 2. Storage layout

```text
library/seed/examples/<slug>/
  example.json          # metadata + digests + readiness
  graph.json            # portable graph document: {format, graph, graph_sha256}
  parameters.json       # the graph's parameter values (== graph.params)
  asset-plan.json       # example-scoped plan (scope=example, plan_id=example:<slug>)
  inputs/               # optional; only when a template ships literal input files
```

`slug` is a lower-case, hyphen-separated id derived from the route directory
(`^[a-z0-9][a-z0-9-]{0,119}$`). It is stable for a given route name.

`example.json` fields:

| Field | Meaning |
| --- | --- |
| `schema` | `operon.example/1` |
| `id` | Slug; equals the directory name |
| `title` | Human title, derived from route metadata/task name |
| `description` | Route summary or README lead paragraph |
| `tags` | Sorted unique tags from route metadata |
| `version` | Template version, currently `1` |
| `source` | `route:<key>` or `curated` |
| `graph_format` | `operon.graph/1` |
| `graph_sha256` | Protocol digest of the graph (see §3) |
| `plan_id` | `example:<slug>` |
| `plan_scope` | `example`; marks domain separation from operator/library plans |
| `created_at` | UTC ISO-8601; preserved across rebuilds |
| `operator_count` | Distinct operator ids in the expanded graph |
| `node_count` / `edge_count` | Expanded graph size |
| `runnable` | `true` only when not degraded, the plan has no downloads, and all operator sidecars were found |
| `degraded` | `true` when the graph has script operators, unknown operators, or missing plan sidecars |
| `requires` | Admission hints: `{kind:"library", name, version}` per operator package, plus `{kind:"input", mode:"local"}` when source nodes exist |
| `unknown_operators`, `plan_error` | Optional diagnostics; never replace the graph |
| `curated`, `featured`, `order` | Optional presentation metadata preserved on rebuild |

`graph.json` is the portable envelope, not a bare workflow:

```json
{"format": "operon.graph/1", "graph": {"schema_version": 3, "name": "...", "nodes": [], "edges": [], "params": {}}, "graph_sha256": "..."}
```

`parameters.json` is written separately for consumers that only need values; it
must equal `graph.params`. Edge ids, node positions and titles are presentation
data and do not participate in the digest.

## 3. Generation rules

Entry point: `operon/examples/build.py` (`build_examples`), invoked by
`scripts/build_builtin_packages.py` during package construction and directly by
`python -m operon.examples.build`.

1. **Enumerate routes.** Every directory under `library/seed/routes/` that has a
   `task.yaml` is a source. Missing route root is a hard error.
2. **Restore parameters.** If `task.yaml` names `parameters_file`, read values
   with `operon.parameter_values.read_values` and restore them with
   `restore_task`; otherwise split the manifest with `split_task` and restore the
   implicit topology. Saved values, not current defaults, are used.
3. **Compile and expand.** `operon.planning.graph_compiler.import_manifest`
   compiles the task with `resolve_inputs=False`; then
   `operon.planning.route_expansion.expand_routes` expands every route node in
   place. Expansion inlines the child nodes, merges parameters and maps
   interface parameters into the parent context.
4. **Clean the graph.** `inline_graph` drops route wiring and empty defaults.
   Residual route nodes are a build error (`route_residue`). Operators are
   stamped with `library` and `library_version`; there is no independent
   `operator_version` — the library version is the unit, and operator ids are
   unique within one library version.
5. **Wrap in the protocol.** `protocol_document` produces `{format, graph,
   graph_sha256}`. The digest is
   `sha256(canonical_json({"format":"operon.graph/1","graph":semantic_graph}))`,
   where `semantic_graph` excludes `position`, `title`, `memory`, `runtime` and
   any `x-` extension keys, and normalises `schema_version` to 3.
6. **Build the example plan.** Collect the graph's operator ids, index every
   `*.asset-plan.json` sidecar by stem, and take the union of entries keyed by
   `(id, version, platform)`. Feed that union to the public API
   `operon.assets.plan.build_operator_plan("example:<slug>", entries)`. The
   resulting plan is example-scoped: `source.operator` is `example:<slug>`, the
   plan id is domain-separated from operator and library plans, and there is no
   new source/download logic in the example layer.
   - If a sidecar is missing, the affected operator is reported and the example
     is marked `degraded`; the graph is still written.
   - If plan construction raises, the error is recorded as `plan_error`, an
     empty-operator plan is written, and the graph remains available. A broken
     sidecar must not hide a template.
7. **Write idempotently.** `write_json` serialises with two-space indentation
   and writes only when the resulting bytes differ. `created_at` and
   `plan.created_at` are preserved from existing files, so a second run on
   unchanged inputs writes nothing and returns `written: false`.
8. **Never mutate routes.** The generator only reads `library/seed/routes/`.
   Existing routes and their parameter files are unchanged; route ids remain the
   internal authoring key.

Build report shape (also printed by the module CLI):

```json
{"root":"...","routes":79,"built":[...],"failures":[],"elapsed_seconds":4.13,
 "operators":417,"nodes":763,"plan_entries":0}
```

`plan_entries` is a diagnostic sum, not a readiness signal. A non-zero
`plan_error`/`degraded` count means the operator sidecars or their manifest
entries need attention upstream in the asset pipeline.

## 4. Service, HTTP, CLI and actions

The shared service is `operon/examples/service.py`; CLI, HTTP and MCP are
adapters only.

| Operation | Function | HTTP | CLI | Action id |
| --- | --- | --- | --- | --- |
| list | `list_examples` | `GET /api/examples` | `operon examples list` | `examples.list` |
| get | `get_example` | `GET /api/examples/{id}` | `operon examples show <id>` (`get` alias) | `examples.get` |
| open | `open_example` | `POST /api/examples/{id}/open` | `operon examples open <id>` | `examples.open` |
| verify | `verify_example(s)` | `POST /api/examples/verify` | `operon examples verify [id]` | `examples.verify` |

- **list** returns `{id,title,description,tags,operator_count,node_count,degraded,
  runnable,plan:{plan_id,entries,ready,operator}}`. A missing/unreadable plan
  yields `plan: null`; it does not hide the example.
- **get** returns `{example,graph,plan,plan_summary,parameters,files}`.
- **open** returns `{example,graph,graph_format,graph_sha256,parameters,plan,
  plan_id,plan_summary,plan_check}`. It is pure in-memory: nothing is written to
  the user's workflow directory. The returned graph is validated as a graph
  document, checked for route residue and cycles, checked that
  `parameters == graph.params`, and checked against the plan.
- **verify** checks required files, schema/id/format, graph digest, `plan_id`,
  `plan_scope == "example"`, parameters equality, DAG validity, route residue,
  operator availability, and that plan entries equal the operator union. With no
  body or `{id:null}` it verifies all examples; `{id:"..."}` verifies one.
- Errors use `ExampleError` codes (`example_not_found`, `example_invalid`,
  `plan_missing`, `plan_invalid`, `graph_invalid`, `route_residue`,
  `operator_missing`, `parameters_mismatch`). The web adapter maps
  `example_not_found` to HTTP 404 and other cases to 400.
- HTTP authentication and CSRF are inherited from the studio's global
  `AccessPolicy` middleware (`src/web/api.py`), the same boundary as every other
  studio API. The examples adapter adds no second auth scheme.
- The action catalogue registers `examples.list/get/open/verify` with the same
  paths, permissions and error tokens; an MCP action surface can be generated
  from those ids without new prose.

## 5. Library packaging and discovery

- `scripts/build_builtin_packages.py` runs `build_examples()` before snapshotting
  the seed, so generated examples are part of the library sources.
- `operon/source_library.py` includes `examples/` in the snapshot allowlist and
  unpacks it like the rest of the seed. `operon/library_bundle.py` accepts
  `examples/` entries in bundles (they are data, not code) and rejects path
  escapes as for every other source.
- Installed discovery uses `library_location.source_root()/examples`, i.e. the
  examples travel with the same immutable library the operators and asset plans
  come from. There is no separate registry to initialise; installing or
  refreshing the capsule library makes them visible to `list_examples`.
- `asset-plan.json` sits at the example root, next to `graph.json` and
  `parameters.json`, matching the capsule plan convention (`asset-plan.json` at
  the plan root). Optional `inputs/` would sit beside it.

## 6. Difference from capsules, graphs and routes

| Aspect | Example | Capsule plan | Ordinary workflow graph | Template route |
| --- | --- | --- | --- | --- |
| Audience | End user picking a template | Transfer/execution | Author editing | Library author |
| Mutability | Read-only; `open` copies | Immutable (`plan_sha256`) | Editable with revisions | Internal, expanded at build |
| Contents | graph, parameters, plan, optional inputs | manifest, graph, environment lock, inputs, asset plan, operators/params trees | graph + params | route nodes + child manifests |
| Identity | None | identity chain, capsule id | Workflow record | Route key |
| Executable | No | Yes (staged/run) | Yes | No |
| Storage | Library seed | Capsule root (user/remote) | User workspace | Library seed |
| Asset plan | `scope=example`, union of operator plans | Operator/library plans referenced by the capsule | Plan resolved at run time | Operator sidecars |

Key distinction: a capsule is an **executable, sealed plan**; an example is a
**read-only authoring template**. The example carries just enough plan
information to show asset readiness and to let a client create a new workflow,
but no environment lock, operator copies, params trees, identity, control area
or run history. Conversely, an ordinary workflow graph has no plan scope of its
own.

## 7. Migration

- Routes remain the internal authoring source. They are **not** exposed as a
  user-facing template surface; clients migrate to `/api/examples`.
- The example surface is additive. Existing workflows, capsule APIs, library
  bundles and routes are unchanged; opening an example creates a new workflow
  and never edits an existing one.
- Regeneration is safe: ids, `created_at`, curated/featured/order metadata and
  writes are stable. Generated files are build outputs and should not be
  hand-edited; curated examples add a directory with `source: "curated"` and are
  preserved by future rebuilds.
- Library owners can drop a route once its generated example is accepted, but
  keeping the route preserves the ability to regenerate. The recommended
  transition is: ship examples, observe usage, then retire routes internally.

## 8. Verification

`tests/test_examples.py` covers:

- all 79 routes expand to whole graphs with zero route nodes and an acyclic DAG;
- generated output is idempotent (second build writes nothing, digests stable);
- `graph_sha256`/`verify` positive and negative cases (tampered graph, tampered
  plan, wrong parameters);
- `open` output passes graph-document validation and contains no route nodes;
- example plan entries equal the operator-level union for the same graph;
- existing routes and their parameter files are byte-identical before/after a
  build.

Run:

```bash
pytest -q tests/test_examples.py
python -m operon.examples.build --output /tmp/examples-check --json
operon examples verify
```

Known limitation at the time of writing: the final build produced 79/79 graphs
with 0 failures and 0 degraded examples, but `plan_entries` was `0` for every
example. 78 examples have empty operator sidecars (the seed's asset-plan
generator has not populated entries yet). `vhh-cdr-quantification` is the one
exception: one of its operators (`structure_interface_core`) has a sidecar
entry, but `build_operator_plan` rejects it with
`asset_schema_invalid: plan entry is missing ['sha256', 'size']`, so the build
records `plan_error` and falls back to an empty plan (the stored plan therefore
differs from the one-entry operator union, which `verify` reports). The graph pipeline is
complete; the empty/rejected plans depend on the operator-side asset-plan
generator, not on route expansion. `runnable` is `true` for the 78 empty-plan
examples (no downloads) and `false` for the one rejected plan, but a plan with
zero entries is not a useful readiness signal.

## 9. Files

- `operon/examples/_shared.py` — storage, digest, graph cleanup and plan-union helpers.
- `operon/examples/build.py` — build-time generator.
- `operon/examples/service.py` — list/get/open/verify.
- `operon/examples/cli.py` — CLI adapter.
- `src/web/examples_api.py` — studio HTTP routes.
- `operon/cli.py` — `examples` command group and dispatch.
- `operon/action_registry.py` — `examples.*` action ids.
- `scripts/build_builtin_packages.py` — build-time generation hook.
- `operon/source_library.py`, `operon/library_bundle.py` — packaging/discovery.
- `tests/test_examples.py` — coverage listed in §8.
