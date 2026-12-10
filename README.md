# Operon

**Contract-first bioinformatics workflows — visual, scriptable and agent-operable.**

Describe the analysis in plain language; an agent composes it from validated
operators, Operon checks it before anything runs, and the same engine records
what produced each result. Context goes to the steps in play, not the catalogue.

[中文说明](README.zh.md) · [中文快速开始](QUICKSTART.zh.md) · [Quick start](QUICKSTART.md) · [Documentation](docs/README.md) · [Releases](https://github.com/lovegavin/Operon/releases) · [License](LICENSE)

---

## Why Operon exists

Most bioinformatics analyses are assembled from shell scripts, notebooks and
one-off Python, which works until the pipeline has to be re-run a year later,
handed to a collaborator, or explained to a reviewer. Operon treats an analysis
as **data, not code**: a workflow is a graph of typed steps with declared
inputs, outputs, parameters and runtime requirements, and each step is a
validated operator whose contract is checked when the library is built.
Every surface drives the same engine, and an agent pays only for the steps in
play.

## What you get

| Area | What it does |
| --- | --- |
| **Visual canvas** | Compose workflows by connecting operator cards; edit parameters, inspect schemas, save revisions, undo as one transaction. |
| **Operator library** | Validated operators and Readers for statistics, machine learning, sequences and omics, structures, genomes, quality control, phylogenetics, proteomics, single cell, Hi-C, microbiome, docking and visualization. |
| **Workflow routes** | Ready-made templates (alignment QC, ATAC/ChIP, assembly QC, codon design, annotation, ML baselines) to open, adapt and save. |
| **Execution** | Local environments, explicit dependency preparation, memory admission, disk/stream protocols, resumable transfers, SSH and Slurm. |
| **Automation** | Run history, retained tables, native viewers and publication figures, plus a versioned HTTP API, scriptable CLI, MCP tools and portable export of a frozen run plan. |

## Four surfaces, one service

| Surface | Reach it with | Best for |
| --- | --- | --- |
| Desktop Studio | Windows installer or `operon serve` | Building and debugging analyses |
| CLI | `python -m operon …` | Batch jobs, servers, reproducible commands |
| HTTP API | `operon serve`, `/api/v1/openapi.json` | Web front ends, LIMS, pipelines |
| MCP | `operon mcp` | Agents that compose and run workflows |

MCP is a protocol bridge, not an AI provider: Operon never calls a model. Grant
`--allow-run` only when execution is intended and use `--read-only` for
inspection-only sessions. Discovery is three bounded layers: `operon_guide`
returns one cached topic, `operon_operator_search` summaries, and
`operon_operator_describe` the schema of the operators in play.

## Install

| Target | How |
| --- | --- |
| Windows desktop | Run `Operon_Setup.exe`; it ships its own relocatable CPython runtime, isolates the app profile and uses a signature-verified WebView2 bootstrapper. |
| Linux / headless server | Unpack `Operon-<version>-Server.zip` and run `install.sh --prefix <dir>`, or `pip install . ./library`. |
| Source checkout | `python -m pip install -e ".[agent]"` (Python 3.11+); the `agent` extra enables MCP. |
| Agent client | Start `operon mcp` from the MCP client configuration. |

```text
operon --version        # installed application version
operon capabilities     # API version, protocol version, capability list
operon registry check   # operator, Reader, package and route counts
```

Windows keeps the workspace under the install directory and the shared profile
in `%USERPROFILE%\.operon`; Linux and macOS use `~/.operon`. Weights, databases
and external tools are prepared on demand, never by the installer.

## First run

Open the canvas, drag in a Reader (`CsvReader` with a matrix file and
`sample,feature` dimensions), connect an operator such as `PCA`, check the
environment, run, then inspect the viewer and run history. Viewers are configured
under **Settings → Output and viewers**; sub-graphs collapse, single operators
bypass, and the whole canvas edits as one undoable transaction.

```text
python -m pip install . ./library
operon serve --port 8765              # headless: then open http://127.0.0.1:8765
operon environment check examples/workflows/script_pipeline/workflow.yaml --require-files
operon run examples/workflows/script_pipeline/workflow.yaml --progress --request-id demo-001
```

`environment check` validates declarations and input files; `environment
prepare` explicitly authorizes installation. Neither ever installs silently.

## Operator library

The library is versioned separately from the application; this repository carries
the application sources and the factory seed. Operators and Readers use **SDK
protocol v3**: a literal class declaration, a separate parameter schema, adjacent
Markdown documentation, declared ports and a content-hashed implementation. The
registry rejects declarations that do not compile, read undeclared parameters, or
reference a missing operator from a route.

```text
operon registry check
operon operators list --kind reader
python scripts/check_protocol_status.py   # prints PASS protocol status 2.5
```

Third-party operators live in packages: `operon plugin init/check/test/build`, a
hot reload through **Library Management → Refresh library**, or
`operon library install` for a signed library.

## Repository layout

| Path | Contents |
| --- | --- |
| `operon/` | Application: service, CLI, HTTP API, MCP server, execution engine, environments, remote coordinator, storage and pool. |
| `operon_sdk/` | Public SDK for protocol v3 Steps and Readers. |
| `src/` | Implementation package the bundled library imports from: `src/task/step/steps/`, `src/reader/readers/`, `src/core/`, `src/web/`. |
| `library/seed/` | Generated library: registry indexes, operator documentation, routes and package manifest. |
| `frontend/` | React 19 + Vite canvas UI. |
| `desktop/`, `installer/` | Windows desktop host and installer. |
| `docs/` | Documentation; start at [docs/README.md](docs/README.md). |
| `examples/` | Protocol v3 examples and an example workflow. |
| `tests/`, `scripts/` | Test suite, build and release tooling. |

## Development

The packaged application needs no Node.js, .NET or Python installation. Node.js
is only required to build the canvas bundle from source (**not** installed by the
installer; install Node.js 20 LTS or newer):

```text
python -m pip install -e ".[dev]"
python -m pytest -q                          # full suite
cd frontend && npm ci && npm run build       # canvas bundle
python -m operon registry build              # rebuild registry after authoring changes
python scripts/build_operator_docs.py        # regenerate operator documentation
```

Documentation-only changes must not change execution identity or force users to
re-pin workflows. Keep product paths portable and documentation in English.

## Release model

`main` integrates the application and the bundled library, released on separate
semantic versions and tags: application `v<major>.<minor>.<patch>`, library
`library-v<major>.<minor>.<patch>`. Each application release records the exact
library sources it was built with, and each library declares the minimum
application that can load it. Published tags and installers are immutable, so an
application fix never silently rewrites the seed.

## Status

Operon releases with acceptance evidence rather than claims here; the test
standard, the acceptance audit and the current handover are listed in
[docs/README.md](docs/README.md). Counts, platform support and coverage vary by
release and by the library installed; `operon registry check` and `operon
capabilities` report the truth for your tree.

## Open source

Operon is released under the [Apache License 2.0](LICENSE), Copyright 2026
Haojian Li. Keep `LICENSE` and `NOTICE` with any distribution and review
[THIRD_PARTY_NOTICES](THIRD_PARTY_NOTICES) for bundled components. Contributions
are welcome; see [CONTRIBUTING.md](CONTRIBUTING.md).
