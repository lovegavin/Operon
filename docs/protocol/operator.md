# Operator protocol

An operator is an implementation of one computation together with the metadata
required to build with it and execute it.

## Declaration

The metadata declares:

- the operator ID, unique within one version of its library;
- the exact number of input Forms and output Forms, including zero, defined by
  enumerating every named Form port on each side;
- every external file input, file output and JSON log output with its type;
- every parameter, its type, and whether it is required;
- a mandatory `python_runtime` with a nonempty Python version and a nonempty
  reference to a declared runtime asset;
- the environment requirements and all required assets, including that runtime,
  every dependency outside its standard library and every external resource.
  The dependency and external resource lists may each be empty.

An operator has no version of its own. Its complete identity is the triple
`(library_id, library_version, operator_id)`. The library supplies the first
two fields. A graph, capsule, or run record identifying an operator must use
the complete triple. Neither a display name nor a content digest substitutes
for any of the three fields.

## Operator files

Each operator in a new library release supplies five kinds of files under its
complete identity. They are the implementation source (including its entry
module and any required modules), its own `operator.json` declaration, its
`operator.md` description including relevant Form info definitions, its
`asset-plan.json` and its `validation.json` with scientific validation evidence.
Each [asset plan](asset-plan.md) includes at least the declared runtime
asset, even for an operator with no imports. The plan describes acquisition
only. Parameters and environment requirements belong to the declaration.

In a published operator package, every asset in `asset-plan.json`, including
the runtime, must have a `sources` list of at least two distinct public,
official HTTPS download URLs. Each entry contains only `kind` set to `https`
and `url` set to a download URL for the same artifact, verified against the
declared size and digest. Published packages must omit local link sources
and local source paths. The interface may show how to enter a local path.
Only the user can supply a local link in their own copy of the plan.

## Scientific validation evidence

Validate a reader against the original files, the format specification and a
recognized implementation of that format. Check values, dimensions, labels,
missingness and the properties attached to each object and axis.

For a computation operator, run the method author's reference implementation
or a recognized implementation in the field directly under matching inputs,
parameters and computational conditions. Compare outputs item by item,
quantify numerical differences and check object correspondence and changes to
metadata. For a wrapper, call the wrapped implementation outside Operon to
check the effects of conversion, parameter passing and execution in Operon.

For a writer, read its files back with appropriate independent software.
Compare their contents, identifiers, units and annotations against the input
Forms and target format. Identify information the format or writer loses.
For each role test applicable exceptional cases, including missing values,
duplicate identifiers, inconsistent dimensions and missing or conflicting
properties. Verify that the operator rejects inputs that violate its
preconditions.

Bind the UTF-8 `validation.json` to the complete operator identity and digests
of its complete source and declaration. For each comparison record the
reference implementation and version, input data and provenance, parameters
and relevant conditions, reference and observed outputs, comparison metric,
predetermined tolerance, measured deviation, conclusion, scope and untested
conditions. Include enough information to repeat and check the comparison.
Report the limits of each claim. Matching repeated runs alone cannot establish
scientific correctness or the suitability of a method for another study.

## Roles in a graph

Readers, computation operators, and writers share the same identity rules,
declaration, and execution contract. These roles describe the work an operator
performs. There is no operator category field.

Only Forms flow between operators. Both Form counts are fixed by the
declaration. Each declared Form input receives exactly one Form and each
declared Form output produces exactly one Form. A Form can feed several
downstream inputs. Parameters, external files and log entries do not count
as Forms.

- A reader takes zero Forms, decodes one or more raw input files and
  produces one or more Forms.
- A computation operator takes one or more Forms and produces one or more
  Forms. It has no file inputs or file outputs.
- A writer takes one or more Forms, produces zero Forms and encodes one or
  more result files. A plotting operator that writes a figure is a writer.

All three may emit JSON entries for the computation log. These entries cannot
supply another operator's input. A writer's file contents are the only final
results. The executing root records them under the
[capsule run protocol](capsule-run.md). Copying a result file to a
user-selected destination is a separate export action. The writer does not
choose or write to that destination.

## Form metadata

Readers, computation operators and writers use the single official
[Form info keyword table](form-info.md). Readers derive properties from the
format, file contents and explicit parameters. They keep selected annotations
under their input names. A computation checks the properties it needs, keeps
annotations aligned with their axes and replaces or removes invalidated
properties. A writer leaves its input unchanged and identifies what the
external format can carry.

For each operator with a Form port, describe the required properties and axis
bindings, which properties it writes, retains or removes, and any information
lost on export. Check these descriptions against actual outputs and connected
operators when updating a library. The table guides development and review.
It adds no declaration fields or runtime dependency.

## Execution contract

The operator adheres to the one fixed operator protocol. It receives only its
declared parameters and inputs and returns only its declared outputs. Its outputs
must match its declaration.

The operator cannot select, supply or change the root's built-in Operon
operator interpreter. It does not install or modify environments, invoke
another operator directly, or modify the capsule.

Each reader, computation operator and writer uses its own declared Python
runtime from the [asset library](asset-library.md). Standard library imports
come from that runtime. All other imported packages and their dependencies
must be declared and supplied through the asset library, as must all external
resources. An operator cannot use the platform's or host's Python or packages.
Different operators in one graph may require different versions of Python
or of the same dependency. A required version cannot be substituted. A name
used inside an operator environment does not determine where the asset library
stores an artifact.

An operator's source and metadata must be sufficient for the root to execute it
without an installed operator library.
