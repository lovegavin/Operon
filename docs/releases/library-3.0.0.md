# Library 3.0.0 with SDK protocol 4.0

> Historical document (历史文档): the library shipped with Operon 6.0.0 is
> 1.0.0 (6.0 随发行库为 1.0.0). This page describes the 3.0.0 candidate only.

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
- Workflows pinned to library 2.x continue to build from their recorded artifacts; they
  are not rewritten to protocol 4.
- The application version does not change for library-only releases.

## Artifacts

- `Operon-Library-v3.0.0.operon-library.zip`, built with
  `python scripts/build_builtin_packages.py --library-version 3.0.0 --output .tmp/library`.
  It carries the seven provider wheels plus `sources/`, a sibling
  `<module>.asset-plan.json` for each operator and the library-wide union plan.
- `library.json` inside the bundle, recording protocol version 4, version 3.0.0 and
  the minimum application.
- Release notes and the SDK contract in `docs/design/protocols/OPERATOR-SDK-v4.md`.

This complete bundle is not a 5.0.0 named-library archive: `operon library install`
accepts only the 5.0.0 contract and rejects this archive. Verify or install 3.0.0
through `operon.library_bundle` — `unpack_bundle` to validate and extract,
`install_bundle` to install transactionally into a managed profile.
