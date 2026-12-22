# Asset library protocol

An asset library is an independently installable local repository of actual
artifacts. It stores artifact contents such as dependencies and resources, together
with their digests and applicability conditions.

An operator and a capsule declare the assets they need. They do not carry the asset
contents and may not assume that an artifact already exists on the root. An asset
is usable only after it exists in a local installed asset library and its integrity
has been verified.

The asset library acquires assets by carrying out an asset plan: it downloads or
links the listed artifacts. It stores and validates artifacts and supplies verified
artifacts to the executing root. It does not decide how an operator executes, does
not assemble or cache an operator environment, and does not store run state.
