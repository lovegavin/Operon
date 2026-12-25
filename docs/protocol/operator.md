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

## Execution contract

The operator adheres to the one fixed operator protocol. It receives only its
declared parameters and inputs and returns only its declared outputs. Its outputs
must match its declaration.

The operator does not choose, declare, carry, or install an interpreter. It does
not install or modify environments, invoke another operator directly, or modify
the capsule.

An operator's source and metadata must be sufficient for the root to execute it
without an installed operator library.
