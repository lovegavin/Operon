# Graph protocol

A graph describes one computation. It consists of raw inputs, operator nodes, and
connections between inputs and outputs.

Every operator node binds one concrete operator name and implementation version,
assigns all of its parameters, and connects every input to a valid source. Every
required parameter, port, and connection must be present and type-correct. The
connections form a directed acyclic graph. The final outputs are explicitly
identified.

A graph may be saved in multiple revisions and edited again. A revision is saved
graph content, not a protocol version. Building a capsule freezes exactly one
selected revision.

A graph contains no operator source code, interpreter, assembled environment, asset
contents, or run results. It contains no slot or interpreter requirement; there is
only the root's embedded interpreter.
