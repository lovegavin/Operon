# Operator protocol

An operator is an implementation of one computation together with the metadata
required to build with it and execute it.

## Declaration

The metadata declares:

- the operator ID, unique within one version of its library;
- every input and output port and its type;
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

- A reader decodes data from an external format and returns values such as a
  Form through its declared output ports.
- A computation operator transforms or analyzes its input values and returns
  the results through its declared output ports.
- A writer encodes input values in an external file format and returns the
  file contents through a declared output port.

The graph identifies the final outputs. The executing root records the outputs
under the [capsule run protocol](capsule-run.md). Saving a copy of a final
output to a user-selected destination is a separate export action. The writer
does not choose or write to that destination.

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
