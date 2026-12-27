# Capsule protocol

A capsule is the complete, self-contained, frozen package of one computation. Its
plan contains:

- the frozen graph;
- every raw input data file;
- the complete source and metadata of each operator actually referenced by the
  graph, keyed by its exact `(library_id, library_version, operator_id)`;
- one frozen Markdown description and one independent scientific validation
  evidence file for each of those operator identities;
- the environment requirements of each operator, including its mandatory
  Python version and runtime asset reference;
- the asset requirements declared by those operators;
- one asset plan combined from the asset plans of those operators;
- a manifest with digests covering every plan file.

The capsule carries no Operon operator interpreter, Python runtime binaries,
assembled environment, environment cache, asset contents or run results.
It contains no slot requirement. The asset plan specifies acquisition without
assigning storage locations on a receiving root.

Construction validates the graph, operator references, parameters, ports, inputs,
and metadata. It collects the required implementation and metadata from the local
operator library at build time. Only operators actually referenced by the graph
are included. Missing or invalid required content makes construction fail.

The plan is immutable after it is written. Repeated runs append only to that
capsule's run records. Appending results must not modify the plan or any digest
covering it.

## Operator descriptions

When building a capsule, place one UTF-8 `operator.md` beside each referenced
`operator.json` in the plan. Repeated uses of the same identity share that
file. The description identifies the exact operator, explains its purpose and
use, and includes the definitions and bindings of the relevant
[Form info keywords](form-info.md) as they stand at construction. Describe how
the operator uses these properties and what it preserves or loses. Distinguish
unconfirmed behavior from documented behavior. State when no keywords apply.
A link or digest alone cannot replace the definitions.

The manifest covers each description. A set of descriptions must cover all
and only the referenced identities, with consistent definitions for shared
keywords. Inspection shows the frozen text. Execution never interprets it or
consults a current library or keyword table to replace it. Existing capsules
without descriptions retain their original bytes and identity. Report that
the descriptions are absent when inspecting them.

## Scientific validation evidence and asset plans

For each distinct referenced identity in a new capsule, freeze its
[scientific validation evidence](operator.md) as a separate UTF-8
`validation.json` beside `operator.json`. Verify its identity, full source
and declaration digests and recorded comparisons. Cover the file with the
manifest. Repeated uses of one identity share the same evidence. Combine
only the referenced operators' individual asset plans into the capsule's
single asset plan. Each operator must be covered by its declared runtime
asset. Reject construction if the version, runtime reference or matching
plan entry is missing or empty. Operators may share a verified runtime asset
while retaining their individual declarations.

Inspection exposes the frozen evidence and its scope. Execution never runs
the reference implementation or looks up current validation data. These
comparisons describe the operator implementation and are independent of
the capsule's run records. Existing capsules retain their original bytes,
identity, records and results. Report missing evidence on inspection and
never backfill it from a newer library. Inspection of a historical capsule
without a declared runtime reports the omission. Preserve its original plan
and records. It cannot be executed or resumed.

## Single-file exchange

The portable form of a capsule is one `.opcapsule` file. It is a ZIP archive
containing exactly one unencrypted regular file named `plan.json` at the
archive root, stored or compressed with DEFLATE. This UTF-8 JSON document
contains the complete frozen plan, including its manifest. The frozen plan
determines the capsule identity. Repackaging preserves the plan bytes, its
digests and the capsule identity.

Before importing, the receiving root verifies the container, the capsule
identity, the manifest, all plan paths and all plan digests. Opening a file
for inspection does not import it, acquire assets or start a run. Import
requires confirmation of the inspected capsule identity.

Run records travel separately from the capsule. A received record can serve
as a reference for comparison. It cannot become a local run or a checkpoint.
The workspace may store the verified plan and its local run records separately.
Running a capsule leaves the exchanged file unchanged.
