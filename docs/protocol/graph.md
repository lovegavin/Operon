# Graph protocol

A graph describes one computation. It consists of raw inputs, operator nodes, and
connections between inputs and outputs.

Every operator node binds exactly one `(library_id, library_version, operator_id)`,
assigns all of its parameters, and connects every input to a valid source. Every
required parameter, port, and connection must be present and type-correct.

Only Forms flow along edges between operators. Each edge connects a named
Form output to a named Form input. The graph must satisfy both Form counts
declared by every [operator](operator.md). Only readers take raw files.
Neither JSON log entries nor writer files can be connected to another
operator. Reject violations before execution.

The connections form a directed acyclic graph. Every file produced by a
writer is a final result. The graph may name these files. An unnamed file
is identified by its writer node and port. A graph without a writer is
valid, has no final files and still produces a computation log. Naming
a Form or a log entry cannot turn it into a final result.

A graph may be saved in multiple revisions and edited again. A revision is saved
graph content, not a protocol version. Building a capsule freezes exactly one
selected revision.

## Graph exchange

The portable graph file is UTF-8 JSON with the `.opgraph` extension. It contains
the graph ID, optional name, input IDs and types, operator nodes, connections and
writer output names. Input IDs are logical names. An exchanged graph contains no
input file name, directory, path or file contents. Exporting a graph does not
export its input data.

On import, the receiving workspace validates the graph and leaves each input
unbound. The researcher selects a local file for each input before building a
capsule. The receiver never resolves a path from an exchanged graph. A saved
workspace revision may keep its local input file name, which is not a path and is
not included in `.opgraph` exchange.

The binding must resolve exactly when building. If the required library version
or operator is unavailable, construction fails. It never substitutes an operator
from another library or a different version. Changing a binding is an explicit edit.

A graph contains no operator source code, interpreter, assembled environment, asset
contents, or run results. It contains no slot or interpreter requirement; there is
only the root's embedded interpreter.
