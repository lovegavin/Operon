# OperonSI graph protocol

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
writer output names and optional layout coordinates. Input IDs are logical names. An exchanged graph contains no
input file name, directory, path or file contents. Exporting a graph does not
export its input data.

Before importing any node, validate the whole graph against the installed
catalog. Reject the entire import if any exact triple is unavailable and
report all missing identities. Never substitute an implementation. Leave
every imported file input unbound. Validate again at construction. Keep
private bindings separately from graph content, keyed by creation identity,
canvas or revision and input. Saving preserves current selections. Recheck
the selected personal file, identity, extension and digest when used.

## Shared drafts

A Studio tab represents one server-side draft. Provide create, switch and
close operations. Keep layout, zoom, undo history, bindings and unsaved
changes independent. Warn before closing with changes. Closing cannot
delete a saved graph or stop work. Unfinished nodes may exist in drafts.
Only a fully valid graph can be committed as a revision.

List drafts by authenticated account and address each change, including
MCP and undo, by explicit canvas ID and base sequence. Persist changes on
the serving root. Bind retry IDs to the exact mutation. Notify or refresh
other clients and reload authoritative state after reconnect. Reject stale
draft and revision writes, preserving the pending edits for comparison.
Never apply a late response or binding to another canvas or account.

A graph contains no operator source code, interpreter, assembled environment, asset
contents, or run results. It contains no slot or interpreter requirement; there is
only the root's embedded interpreter.
