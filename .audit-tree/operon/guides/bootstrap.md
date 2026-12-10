# Operon MCP bootstrap

Delivered in the MCP `initialize` handshake, as the `bootstrap` prompt and as
`operon://bootstrap`. Read once, then call `operon_guide(topic)` for the task at
hand (`start`, `operators`, `workflow`, `jobs`, `results`, `api`, ...).

## What this server is

Operon runs analysis workflows. A graph has source nodes (readers that load a
file) and operator nodes (steps). Validate a graph, submit it as a job, then read
artifacts. The server owns execution, admission, spill, SSH placement and remote
environments; the client only composes graphs and reads results.

## 术语与环境 / Terminology and environments

- **依赖 (dependency)**: pip / conda / import / binary entries an environment declares.
- **资源 (resource)**: large data such as model weights or databases, prepared separately
  from dependencies. Resources never declare consumers; environments declare the resources
  they consume (one direction only).
- **环境 (environment)**: a dedicated Python interpreter plus its dependencies and the
  resources the environment declares. Environments never share each other's state; two
  environments may link the *same* resource tree, which is a link, not a share.
- **环境就绪 (environment ready)**: `environment_ready = dependency_ready and all declared
  resources ready`. `status=ready` at the platform level uses the same rule, so an
  environment with missing resources is reported `incomplete` with the missing names.
- **三种准备 (three preparations)**: environment preparation = dependencies + resources
  (`operon_environments_prepare`); dependency preparation = dependencies only; resource
  preparation = download or link only (`operon_resource_download`, `operon_resource_link`).
  A preparation call never implies the other two.

## Graph contract

```json
{"id": "src1", "kind": "source",
 "source": {"reader": "CsvReader", "path": "input/table.csv",
            "dims": ["sample", "feature"], "labels": {"sample": "auto"},
            "args": {"header": true}, "location": {"kind": "local"}}}
```

- Nodes use `kind` (`source` | `operator`), never `type`.
- Edges need `id`, camelCase `sourceHandle`/`targetHandle`, e.g. `out` to `in-0`.
- Multi-input operators set `input_count` and receive `in-0`, `in-1`, ...
- `base_dir` is the absolute task directory; graph paths are relative to it.
- `params.output` must be unique per operator instance.
- `export_results` accepts only `format`, `filename`, `include_labels`.
- Local inputs declare `"location": {"kind": "local"}`.
- SSH execution: `{"kind": "ssh", "profile_id": "...", "max_parallel_tasks": 2}`;
  never add a `node` field, and never move files with ssh/scp/sftp.

## Delivery contract

A finished task directory contains:

- `graphs/` with each submitted graph and `graph_manifest.json`.
- `results/<request_id>/` with job metadata, retained outputs and `MANIFEST.md`.
- `tables/*_crosscheck.csv` and `*_verdicts.csv`.
- `figures/*.png` at 300 dpi.
- `evidence/report.md` with what ran, verbatim failures and meaning.
- `coverage.json` with `executed: [{"op": "...", "verdict": "..."}]`.
- `datasets.json` with bytes, md5, source URL and licence.
- `deliverables/{paper.md, technical_summary.md, receipt.json}`.

`receipt.json` records at least `task`, `pass`, `blocked`, `job_ids`,
`request_ids`, `failed_attempts[{error_line, cause, fix}]`, `ops_used`,
`readers_used`, `metrics`, `artifacts`, `next`, and any `transport` fallback.

## Verdicts

Exactly one per operator: `ok` (matches independent recomputation), `algorithm_limit`
(documented algorithmic/precision limit), `defect` (wrong semantics, with a
minimal reproduction and the verbatim error), or `input_limited` (real input
cannot exercise it; never invent synthetic data). Report negative results as
negative. Tolerances: 1e-6 relative for float32 pipelines, 1e-9 for float64,
1e-12 for exact algebra.

## Failure classes

Classify every failed attempt as `graph_contract`, `operator_semantics`,
`data_format`, `environment`, `resource` or `upstream_failure`, and keep the
verbatim message. A timeout is not a class: first check whether the request
landed (`operon_job` by request id, or the `results/req-*` directory); reusing
`request_id` retries the same job.

## Pitfalls

- One job in flight per workspace unless the task explicitly allows more.
- `operon_jobs` with no arguments returns every graph in the workspace; pass ids.
- `operon_operator_describe` is the only source for parameter names.
- `notifications/initialized` is a notification; never wait for a reply.
- Redirect provider stderr to a file; a full pipe blocks the server.
- The local interpreter is `python` on Windows; prefer `ops_*` file tools.
