# Operator SDK protocol 4.0 contract

**Answers:** what changed in the operator/Reader declaration contract at protocol 4.0, and
which parts of the 3.7 contract remain binding.

This is the contract of record for SDK 4.0 and the bundled library 3.0.0. It is not a
capsule protocol: the frozen capsule documents and their `freeze.json` records are unchanged
and are still gated by `scripts/check_protocol_status.py`. Protocol 3.7 remains a historical
declaration contract; the bundled library ships a single v4 registry and the installer
rejects v3 package manifests with an explicit migration error; the SDK still parses v3
declarations so `operon migrate` can rewrite them.

## Required changes relative to 3.7

| Contract element | 3.7 | 4.0 |
| --- | --- | --- |
| `protocol_version` | `3` | `4` |
| `protocol_revision` | `"3.5"` / `"3.6"` / `"3.7"` | `"4.0"` (legacy revisions accepted only on v3 declarations) |
| Deployment assets | optional, per-operator convention | mandatory sibling `<module>.asset-plan.json` for every operator |
| `required_assets` | optional | required on operators (may be `[]`); each id must exist in the sibling plan |
| Readers | no asset obligations | `required_assets: []`, no plan file |
| `data_formats` | required by revision 3.7 | required for inputs and outputs, explicit empty lists allowed |

## Unchanged relative to 3.7

- Descriptor shape, `PackageDescriptor`, parameter schema validation and contract version 1.
- `data_formats` logical types, physical representations, `file_artifact` and metadata keys.
- `code_sha` / `declaration_sha` computation and graph pin matching rules.
- Reader extension/sibling/compression routing and `file_input` hints.
- Language-pack `minimum_sdk` behavior; a language pack declared on a v4 descriptor keeps
  `minimum_sdk: "3.5.0"`.

## Enforcement

1. `operon_sdk.protocol.validate_declaration` rejects `protocol_version` 3 with revision
   `4.0` and `protocol_version` 4 with a legacy revision; on operators it requires an
   explicit `required_assets` list (possibly `[]`) of unique, nonempty ids.
2. The registry source scan (`operon registry check`, `scripts/build_builtin_packages.py
   --refresh` and bundle building) fails when an operator has no sibling asset plan, when
   the plan's `source` does not name that operator, or when a declared `required_assets`
   id is absent from the plan (see
   [PATCH-ASSET-PLAN-2026-12-11.md](../../patches/PATCH-ASSET-PLAN-2026-12-11.md)).
3. `operon migrate --apply` rewrites 3.x declarations to 4.0 with a backup, and profiles
   convert `package_protocol_version` `null`/1/2/3 in one transaction; installing a library
   bundle whose `operator_protocol.version` is not 4 fails with an explicit error.

## Freeze

Protocol 4.0 is frozen with library 3.0.0: the SDK constant
(`operon_sdk/protocol.PROTOCOL_VERSION = 4` and `PROTOCOL_REVISION = "4.0"`) and the
declaration validation bounds move together. Future changes require a new revision and a
library minor/major release; a revision bump is not a documentation-only change.
