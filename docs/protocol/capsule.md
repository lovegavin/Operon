# Capsule protocol

A capsule is the complete, self-contained, frozen package of one computation. Its
plan contains:

- the frozen graph;
- every raw input data file;
- the complete source and metadata of each operator actually referenced by the
  graph, keyed by its exact `(library_id, library_version, operator_id)`;
- the environment requirements declared by those operators;
- the asset requirements declared by those operators;
- one asset plan combined from the asset plans of those operators;
- a manifest with digests covering every plan file.

The capsule contains no interpreter, assembled environment, environment cache,
asset contents, or run results. It contains no slot requirement.

Construction validates the graph, operator references, parameters, ports, inputs,
and metadata. It collects the required implementation and metadata from the local
operator library at build time. Only operators actually referenced by the graph
are included. Missing or invalid required content makes construction fail.

The plan is immutable after it is written. Repeated runs append only to that
capsule's run records. Appending results must not modify the plan or any digest
covering it.

## Single-file exchange

The portable form of a capsule is one `.operon` file. It is a ZIP archive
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
