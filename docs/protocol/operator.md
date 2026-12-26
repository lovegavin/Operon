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
- the environment requirements needed to execute the operator;
- the external assets the computation needs.

An operator has no version of its own. Its complete identity is the triple
`(library_id, library_version, operator_id)`. The library supplies the first
two fields. A graph, capsule, or run record identifying an operator must use
the complete triple. Neither a display name nor a content digest substitutes
for any of the three fields.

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

A reader, computation operator or writer may declare the Python version it
needs and identify the corresponding Python runtime asset among its own
requirements. Dependencies and external resources also belong to the individual
operator. Different operators in one graph may require different versions of
Python or of the same dependency. A required version cannot be silently
substituted. A name used inside an operator environment does not determine
where the asset library stores an artifact.

An operator's source and metadata must be sufficient for the root to execute it
without an installed operator library.
