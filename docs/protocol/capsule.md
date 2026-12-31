# OperonSI capsule protocol

A capsule freezes one computation. Its plan contains:

- the frozen graph;
- either every raw input data file (the default) or local input references for all inputs;
- the complete source and metadata of each operator actually referenced by the
  graph, keyed by its exact `(library_id, library_version, operator_id)`;
- one frozen Markdown description and one independent scientific validation
  evidence file for each of those operator identities;
- the environment requirements of each operator, including its mandatory
  Python version and runtime asset reference;
- the asset requirements declared by those operators;
- internal modules, resources, build information, licenses and provenance;
- a manifest with digests covering every plan file.

The capsule carries no OperonSI operator interpreter, Python runtime binaries,
assembled environment, environment cache, asset contents or run results.
It contains no slot requirement, deployable asset plan or asset download
address. Keep acquisition separate from requirements. Reject incompatible
archives before import, sharing, extraction or deployment.

Construction validates the graph, operator references, parameters, ports, inputs,
and metadata. It collects the required implementation and metadata from the local
operator library at build time. Only operators actually referenced by the graph
are included. Missing or invalid required content makes construction fail.

The plan is immutable after it is written. Repeated runs append only to that
capsule's run records. Appending results must not modify the plan or any digest
covering it.

## Local inputs

When the builder explicitly omits raw data, freeze a single
`local-inputs.json` in place of all raw files. Record the byte length and
SHA-256 of each input by graph input ID. Bind the plan to the building root,
account and exact revision's local file addresses by digest. Each address identifies the exact permitted personal file.
Keep these bindings with the local graph
revision outside the capsule. Include no file contents or host paths in the
references. Validate the files at construction. The manifest covers the
references. Changing the binding or content requires a new capsule.

Inspection and exchange never resolve addresses or grant access to files.
Mark this capsule as local only. Only the originating root and account with
the original bindings can run it. A receiving root can inspect the plan but
cannot supply replacements or run it.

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
consults a current library or keyword table to replace it.

## Scientific validation evidence and asset requirements

For each distinct referenced identity in a new capsule, freeze its
[scientific validation evidence](operator.md) as a separate UTF-8
`validation.json` beside `operator.json`. Verify its identity, full source
and declaration digests and recorded comparisons. Cover the file with the
manifest. Repeated uses of one identity share the same evidence. Verify
each runtime, version, reference and required asset digest. Reject missing
or conflicting requirements. Operators may share a verified runtime asset
while retaining their individual declarations.

Inspection exposes the frozen evidence and its scope. Execution never runs
the reference implementation or looks up current validation data. These
comparisons describe the operator implementation and are independent of
the capsule's run records. Never backfill absent evidence
from a newer library. Reject incomplete definitions.

## Single-file exchange

The portable form of a capsule is one `.opcapsule` file. It is a ZIP archive
containing exactly one unencrypted regular file named `plan.json` at the
archive root. Select an integer compression level for the entire archive.
Level 0 stores the file without compression. Levels 1 through 9 use DEFLATE
at the selected level, defaulting to 6. This UTF-8 JSON document
contains the complete frozen plan, including its manifest. The frozen plan
determines the capsule identity. Repackaging preserves the plan bytes, its
digests and the capsule identity.

Preview and import accept only the archive. Reject a standalone plan JSON
file. Neither the archive nor its plan has a fixed exchange size limit.

Before importing, the receiving root verifies the container, the capsule
identity, the manifest, all plan paths and all plan digests. Opening a file
for inspection does not import it, acquire assets or start a run. Import
requires confirmation of the inspected capsule identity.

Run records travel separately from the capsule. A received record can serve
as a reference for comparison. It cannot become a local run or a checkpoint.
The workspace may store the verified plan and its local run records separately.
Running a capsule leaves the exchanged file unchanged.
