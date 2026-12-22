# Operator protocol

An operator is an implementation of one computation together with the metadata
required to build with it and execute it.

## Declaration

The metadata declares:

- the operator name and its implementation version;
- every input and output port and its type;
- every parameter, its type, and whether it is required;
- the environment requirements needed to execute the operator;
- the external assets the computation needs.

Operator implementation versions identify the implementation in a graph and a
capsule. They are not protocol version numbers.

## Execution contract

The operator adheres to the one fixed operator protocol. It receives only its
declared parameters and inputs and returns only its declared outputs. Its outputs
must match its declaration.

The operator does not choose, declare, carry, or install an interpreter. It does
not install or modify environments, invoke another operator directly, or modify
the capsule.

An operator's source and metadata must be sufficient for the root to execute it
without an installed operator library.
