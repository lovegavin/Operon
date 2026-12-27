# Asset library protocol

An asset library is an independently installable local repository of actual
artifacts. Operators use three kinds of assets.

- A Python runtime is mandatory for every reader, computation operator and
  writer. Each operator declares its required Python version and a nonempty
  reference to a runtime asset. The runtime supplies its own standard library.
- Each operator declares every dependency it needs outside that standard
  library, including indirect dependencies. This list may be empty.
- Each operator declares every external resource it needs. This list may be
  empty.

The library maintains integrity digests and applicability conditions for
all three kinds of assets. Python and packages bundled with Operon for the
platform itself or installed on the host cannot satisfy operator requirements.
This rule also applies to an operator that uses only the standard library.

An operator and a capsule declare the assets they need. They do not carry the asset
contents and may not assume that an artifact already exists on the root. An asset
is usable only after it exists in a local installed asset library and its integrity
has been verified.

The asset library acquires assets by carrying out an asset plan: it downloads or
links the listed artifacts. The library decides where downloaded content is
stored. For an existing resource it manages a link to the source. It verifies
artifacts acquired by either method and supplies them to the executing root.
Operators and runs may share the same verified asset. The library does not
decide how an operator executes, assemble or cache an operator environment,
or store run state.
