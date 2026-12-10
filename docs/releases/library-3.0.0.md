# Library 3.0.0 with SDK protocol 4.0

**Answers:** why the bundled operator library became 3.0.0 and what an upgrade requires.

Status: candidate. This release repackages the bundled operator library and moves the
declaration protocol to 4.0. Published tags and artifacts are immutable.

## What this release is

- Every one of the 1,079 bundled operators ships a sibling `<module>.asset-plan.json`
  describing its deployable assets and execution environment. The registry and the wheel
  builder refuse operators without a plan.
- Operator declarations carry `protocol_version: 4`, `protocol_revision: "4.0"` and an
  explicit `required_assets` list.
- The library version is 3.0.0 in `library/release.json` and `library/pyproject.toml`; the
  built bundle and manifest record the same version.
- This release starts a new 3.0.0 line. Published tags and artifacts are immutable, so
  the library is not re-tagged as a patch of a previous artifact.

## Compatibility

- Application 6.0.0 and later supports protocol 4. A profile containing protocol 3
  declarations must run `operon migrate --apply` before it can compile; mixing old and new
  declarations in one profile is rejected.
- Workflows pinned to library 5.0.0 continue to build from their recorded artifacts; they
  are not rewritten to protocol 4.
- The application version does not change for library-only releases.

## Artifacts

- `<library>-3.0.0-py3-none-any.whl` with a sibling `<module>.asset-plan.json` for
  each operator inside the package data; the library-wide union plan is written to
  `library/seed/asset-plan.json` when the registry is refreshed.
- `library-manifest.json` with protocol version 4 and the same version string.
- Release notes and the SDK contract in `docs/design/protocols/OPERATOR-SDK-v4.md`.
