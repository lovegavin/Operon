# Library Package Protocol v1 (draft)

> Canonical English text. The Chinese translation is [LIBRARY-WHEEL-v1.zh.md](LIBRARY-WHEEL-v1.zh.md).

> Status: draft; canonical English text, with the Chinese translation alongside; no frozen
> artifact yet; it is not a basis for a frozen specification, and its clauses are to be
> finalized after checking against the implementation.
> Draft date: 2026-12-11  Basis: `docs/OPERON_TECH_REPORT.md` §2.2, §3.7; Appendix A.4;
> Appendix C.

## 1. Scope

This protocol specifies the shape of the operator library (library) as an installable
package: package layout, metadata, dependency declaration, installation into the tree and
uninstallation. Distribution has exactly one form, the `.whl`:

- The install entry point routes wheels through the wheel channel; a legacy whole-library
  `.zip` is rejected, returning HTTP `422` and error code `wheel_required`; other file
  types return `library_format_unsupported` (`operon/library_install.py:1096`, `:1111`,
  `:1116`; HTTP mapping in `src/web/library_api.py:101`).
- Libraries are installed inside the profile, separate from the application installation;
  application updates do not overwrite explicitly installed libraries (technical report
  §3.7).

Not covered: the declaration format of operators and Readers (operator SDK protocol),
catalog indexing and document generation (operator catalog protocol), and the content and
download cadence of the asset library — this protocol references the asset library only in
dependency declarations.

## 2. Terms

- **Library**: a named collection of operators; multiple libraries can coexist. The
  docstring of `install_library` states "Libraries are branches, not replacements"
  (`operon/library_install.py:1098`).
- **Operator**: a declaration whose `kind` is `operator`; a Reader is its dual, `reader`.
- **Package**: the installation unit, see `PackageDescriptor` (`operon_sdk/protocol.py:128`);
  operator identity does not change with the source.
- **Slice**: the minimal distribution set for one run, cut from the frozen graph (technical
  report §3.7).
- **Dependency**: a PEP 508 string; at operator level it is `descriptor.dependencies`, at
  package level it is `PackageDescriptor.dependencies`.
- **`library-v<version>` tag**: the release tag of a library, corresponding to the library
  version (`README.md:140`).
- **Release immutability**: the bytes of an artifact with the same name and version are
  never changed; changing the content requires a new version number.

## 3. Package layout

The payload root is `operon_library/<name>/<version>/` (`operon/library_wheel.py:677`):

- `manifest.json` (`:781`); `descriptors/<id>.json` (`:714`).
- `operators/<id>.py`, `operators/<id>.md`, `parameters/<id>.json` (`:695`, `:712`, `:702`).
- `assets/<id>.asset-plan.json`; the library root additionally has `assets-plan.json`
  (`:707`, `:774`).
- `sources/`: `src/task/step/steps/`, `src/reader/readers/`, `operon/builtin_packages.json`,
  and optionally `operon/environments.json` (`:696`, `:736`, `:748`, `:770`).
- dist-info: `METADATA`, `WHEEL` and `RECORD` are required (`:81`); it also contains
  `operon-library.json` (`:62`).

`sources/` is the operator directories, sidecars and template routes of `library/seed/`.
Two constraints: it carries no configuration or runtime data (heavy data goes through the
asset library); installation does not import implementations (the payload is assembled from
file bytes and JSON, `operon/library_wheel.py:667`; implementation bytes are verified by the
loader only at runtime, `operon/packages.py:55`). Empty directories cannot travel in a
wheel; they are recreated at fixed paths during installation
(`operon/library_install.py:1084`).

## 4. Metadata

- `manifest.json`: `format`=`operon.library.wheel`, `format_version`=1, `name`, `version`,
  `scope` (`library`/`operator`), `operator`, `protocol_version`, `operators`, `readers`,
  `packages` (`name`/`version`/`origin`), see `operon/library_wheel.py:642`.
- `operon-library.json` is the wheel metadata name (`:62`); its `format` is validated during
  installation (`:1080`).
- The version number must be a valid PEP 440 version (`operon/library_wheel.py:200`); it is
  immutable after release.
- Dependencies: a list of PEP 508 strings (`operon_sdk/protocol.py:77`, `:128`).
- Manifest and digests: `RECORD` accounts for every member
  (`operon/library_wheel.py:803`, `:367`, `:149`); installation additionally computes a
  whole-package SHA-256 (`operon/library_install.py:1075`).

## 5. Installation

1. **Identify**: `is_library_wheel` (`operon/library_wheel.py:431`); a `.zip` reports
   `wheel_required`, any other file reports `library_format_unsupported`
   (`operon/library_install.py:1111`, `:1116`).
2. **Validate**: `inspect_library_wheel` (`:1046`) checks the member count, size and
   compression-ratio limits (`:86`–`:90`) and rejects unsafe members (`:243`).
3. **Extract to staging**: `extract_library_wheel` (`:1298`) extracts into the profile's
   `staging/` (`:1076`–`:1080`).
4. **Rebuild the contract**: `build_bundle` rebuilds the complete bundle from
   `payload/sources` and reads back `library.json` (`:1086`–`:1088`).
5. **Atomic placement and registration**: `_install_complete_bundle` (`:978`) calls
   `install_bundle` (`:983`).

Conflicts are decided on global uniqueness (operator/Reader ID, distribution name, top-level
module; `LibraryConflict`, `:64`, `:427`); uninstallation goes through `uninstall_library`
(`:1238`); the only verified failure codes are `wheel_required` and
`library_format_unsupported`; the rest are pending.

## 6. Slicing

- What is installed is decided by the graph: a slice installs only the operators it
  references (technical report §3.7).
- The wheel supports single-operator slices with `scope=operator` (`:68`), collecting local
  helpers as well (`:477`).
- Operators and asset entries within a slice must be self-consistent: `assets-plan.json`,
  `<id>.asset-plan.json`; missing entries are rejected at registration with
  `asset_plan_incomplete` (`operon/registry.py:82`).
- The five platform `requires` items (`slot_abi`, `capsule_schema`, `platforms`,
  `python_tags`, `sdk_generation`) still have no per-item fields in the wheel metadata —
  pending.

## 7. Open clauses

1. Binding the `library-v<version>` tag to the `manifest.json` version relies only on the
   release script, with no schema-level validation; `library/release.json` (2.6.24) and
   `library/pyproject.toml` (2.6.19) are currently inconsistent (report §3.8).
2. The field names, value domains and requiredness of the five `requires` items in the
   wheel metadata.
3. The digest algorithm for asset entries and the stability contract of `assets-plan.json`
   (`inject_assets=False` during installation).
4. Deterministic preparation and cleanup on failure of shared dependencies:
   `_ensure_shared_dependencies` (`operon/library_install.py:814`).
5. Whether an explicit rename is allowed for top-level module conflicts when multiple
   libraries coexist.
6. The retention/reclamation policy for the old branch and old archive when `replace=True`
   overwrites a library of the same name.
7. Which party is responsible for reclaiming shared dependencies on uninstall.
8. The compatibility matrix between wheels and SDK generations (`sdk_generation`) and the
   rejection codes.
