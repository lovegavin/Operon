# OperonSI asset library protocol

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
all three kinds of assets. Python and packages bundled with OperonSI for the
platform itself or installed on the host cannot satisfy operator requirements.
This rule also applies to an operator that uses only the standard library.

An operator and a capsule declare the assets they need. They do not carry the asset
contents and may not assume that an artifact already exists on the root. An asset
is usable only after it exists in a local installed asset library and its integrity
has been verified.

Acquire new artifacts only by verified downloads under an approved
[asset plan](asset-plan.md). The library controls storage. Verify the
reviewed source, size, digest and applicability before publication.
Do not create resource links. Existing installed and verified assets
remain usable subject to integrity checks. Missing assets are reported
without automatic network access. Operators and runs may share verified
assets. The library neither decides execution nor assembles environments,
caches them or stores run state.
