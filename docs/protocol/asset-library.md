# Asset library protocol

An asset library is an independently installable local repository of actual
artifacts. Operators use three kinds of assets.

- Python runtimes of the versions required by individual operators.
- Dependencies required by readers, computation operators and writers.
- External resources required by those operators.

Components and dependencies used only to run the Operon platform itself fall
outside these categories. The library maintains the integrity digests and
applicability conditions of the assets it manages.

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
