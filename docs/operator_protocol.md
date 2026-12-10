# Operator protocol v4 with SDK 4.0

**Answers:** how to write a protocol v4 operator or Reader, and what the registry enforces.
The current SDK is 4.0.0. The wire major is protocol 4. Protocol 3 declarations are
historical: the bundled library ships no dual contract, and the installer rejects a
protocol 3 package manifest with a migration error instead of reading it as v4.

The breaking change against 3.7 is a **mandatory deployment asset plan** plus an explicit
`required_assets` list on every operator declaration. Operator IDs, numerical kernels,
Form contracts, resource protocols and graph pins keep their existing meaning. Migration
is mechanical; see `migration` below.

New declarations use `protocol_version: 4`, `protocol_revision: "4.0"`, and must declare
both `data_formats.inputs` and `data_formats.outputs`, including explicit empty arrays for
Readers' inputs and report-only operators' outputs. Logical types and physical
representations remain separate. The contract summary is
[OPERATOR-SDK-v4.md](design/protocols/OPERATOR-SDK-v4.md); deployment asset checks are
described in [PATCH-ASSET-PLAN-2026-12-11.md](patches/PATCH-ASSET-PLAN-2026-12-11.md).

## Asset plans are part of the operator

A bundled operator owns four files:

```text
pca.py
pca.parameters.json
pca.md
pca.asset-plan.json
```

The plan uses `schema: "asset-plan/1"` and records the operator source, platform,
manifest hash or `null`, the entry list and the execution environment. An empty plan is
valid and common for pure numerical operators. The store builds a library union plan from
per-operator plans; its `entries` are the flattened non-empty assets and its `operators`
map records which operator owns each asset.

The registry refuses to compile an operator descriptor without a sibling plan, or whose
`required_assets` names an asset the plan does not carry. `scripts/build_builtin_packages.py
--refresh` verifies all plans before refreshing the static registry, so a missing plan is a
build failure rather than a runtime surprise. Readers do not deploy assets; their
`required_assets` is `[]` and they do not ship a plan.

## Authoring unit: code + parameter JSON + Markdown + asset plan

The Python class contains a literal `definition` dictionary describing identity, ports,
resource capabilities, dependencies and presentation, plus its execution methods. Its
`parameters_file` points to a JSON Schema beside that module. When omitted, the filename is
`<module>.parameters.json` (`parameters.json` for `__init__.py`). Multiple classes in one
module must use distinct explicit filenames. There is no centrally edited parameter document
for the whole library. Markdown explains scientific purpose, assumptions, parameter choices
and interpretation; parameter tables and contracts are generated from the descriptor.

`operon plugin init` creates a standalone example with `required_assets: []` and explains
that libraries shipping compiled operators must add the sibling plan; external wheels
declare only the ids they really need.

## Definition fields

`definition` must be literal data: no function calls, imports or computed values.
Maintenance reads the Python AST and JSON; it never executes module top-level code.

| Field | Meaning |
| --- | --- |
| `protocol_version` | Exactly `4` |
| `required_assets` | Operators: list of unique non-empty asset ids, each present in the sibling plan; use `[]` for an empty plan. Readers: `[]`. Required key for v4 operators |
| `id`, `version`, `kind`, `title` | Stable identity, semantic interface version, `operator`/`reader`, display title |
| `contracts` | Contract version 1, `inputs` list and `output` rule |
| `resources` | `memory_modes`, `supports_cuda`, optional stream/disk protocol |
| `inputs_arity`, `outputs`, `output_parameter` | Operator ports; dynamic output parameter is `output` |
| `extensions`, sibling/compression fields, `file_input` | Reader routing and input hints |
| `dependencies`, `dependency_imports` | PEP 508 requirements and optional import checks |
| `category`, `icon`, `preview`, title hints | Optional presentation; category supplies the default icon |
| `documentation` | Optional SDK-generated Markdown metadata: relative path, content hash, summary and section index |
| `localization` | Optional language pack with `minimum_sdk: "3.5.0"`; newer declarations keep `protocol_revision: "4.0"` |

Use namespaced IDs for external providers, such as `lab.scale`. A bundled provider can
retain its existing IDs. `provider = "operon-core"` chooses ownership for a source-library
implementation; updates cannot steal another provider's IDs. Entry points and hashes are
generated, not written by authors.

## Operator categories, icons and dependencies

Use `quality_control`, `analysis`, `data`, `visualization`, or a custom category in
`definition.category`. Set `definition.icon` to a Studio icon name or a module-relative
image path; include images and parameter JSON files in wheel package data.

Use literal PEP 508 requirements in `definition.dependencies` and optional import names in
`definition.dependency_imports`. Package-wide requirements apply to every entry. Keep
conflicting requirements on their respective operators. See `dependency isolation`.

## Migration from 3.7

`operon migrate path/to/operator.py` previews the rewrite; `--apply` backs up the original
into `.operon-migration-backups/` before publishing. Only the `protocol_version` and
`protocol_revision` literals change and an explicit `required_assets` list is added when it
is absent; implementation code and every other spelling stay byte-identical. A v1/v2
descriptor still needs `--manifest` for the full parameter/contract conversion.

Profiles accept `package_protocol_version` `null`, 1, 2 or 3 and convert them to 4 in one
transaction; mixed old/new libraries in a working profile are refused rather than guessed.
Completed jobs and pinned snapshots stay historical evidence and are outside migration.

## One generated index, several consumers

`library/seed/operon/builtin_packages.json` and profile `plugins/registry.json` are generated
indexes. They combine each class definition and its parameter JSON into a snapshot
descriptor. The frontend, graph compiler, contract checker, memory planner, CLI and MCP
consume that descriptor. Do not edit the generated index to change an operator: edit its own
files and refresh/build the registry.

## Identities and updates

- `code_sha` hashes normalized implementation/helper Python source bytes. Parameter JSON,
  icons and the asset plan are excluded. The bundled library hashes its implementation trees
  together, conservatively invalidating cross-module helpers.
- `declaration_sha` hashes the canonical descriptor excluding the two hashes and
  installed-state fields. It includes the parsed parameter JSON and frozen icon.
- The wheel's package `sha256` is artifact provenance, separate from these identities.
- New wheel pins additionally record `execution_sha`: all wheel bytes except hash-verified
  declared Markdown and parameter JSON, their generated metadata and RECORD checksums.
  Frozen workflow values own execution parameters. Documentation-only updates reuse
  code/dependency targets and match saved routes even in a new profile.

Graph pins match execution identity, not `declaration_sha`:

| Provider | Graph matching fields |
| --- | --- |
| New installed wheel | Package, package version, `execution_sha`, `code_sha` |
| Old wheel pin without `execution_sha` | Package, package version, exact archive `sha256`, `code_sha` |
| Bundled v4 source | Package, package version, `code_sha` |

This is a compatibility contract, not automatic proof that arbitrary schema edits are safe.
Incompatible schema/port changes require a major operator version and a package version bump
before publication. Frozen job locks verify both code and declaration integrity and execute
the complete descriptor stored for that job.

## Compilation and checks

Installation compiles code and dependency targets with the executing Python's
`unchecked-hash` bytecode mode before publication. Workers disable bytecode writes.

`operon registry check` validates schemas/contracts, checks literal parameter reads against
JSON properties, verifies each operator's sibling asset plan and compares the generated
index. Unknown literal keys are errors; dynamic keys and parameters forwarded to helpers
generate warnings. This is conservative static checking, not proof about arbitrary Python
execution. CI runs registry drift checking, documentation link checks and tests.

## Static plotting and R adapters

Protocol v4 supports the public figure-artifact SDK and optional validated `resources.r`
declarations. Multiple figures retain distinct IDs across local and SSH result viewing.
See `Static plotting adapters` for the API, dependency lifecycle, frozen JSON parameters,
memory limits and examples.
