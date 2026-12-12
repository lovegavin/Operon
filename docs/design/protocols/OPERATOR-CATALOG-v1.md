# Operator Catalog Protocol v1 (draft)

> **6.0.0 归并**：已并入「算子库包协议」（operon.library），目录由轮子 RECORD 承载。
> Canonical English text. The Chinese translation is [OPERATOR-CATALOG-v1.zh.md](OPERATOR-CATALOG-v1.zh.md).
>
> Status: draft; canonical English text, with the Chinese translation alongside; no frozen
> artifact yet; not a basis for a frozen specification, clauses to be finalized after
> cross-checking against the implementation.
> Drafted: 2026-12-11. Basis: `docs/OPERON_TECH_REPORT.md` §2.2, §3.7; Appendix A.4; Appendix C.

## 1. Scope

This protocol specifies how the built-in operator catalog is generated, how it is exposed as
documentation routes, and the boundary for handling a disagreement between the index and the
on-disk declarations.

Out of scope: operator execution and scheduling; library installation and uninstallation (see the
operator library package protocol); parameter default values themselves (they belong to the
parameter JSON).

## 2. Terms

- **Catalog entry**: one record in the catalog; its static form lives in
  `library/seed/operator_index.json` and `library/seed/reader_index.json`; fields in §3.
- **Built-in package**: a package distributed with the application, source tag `bundled`
  (`operon_sdk/protocol.py:135`), manifest `operon/builtin_packages.json`
  (`operon/registry.py:22`).
- **Declaration triad**: literal code + separate parameter JSON + adjacent Markdown (the
  declaration model of SDK protocol v3).
- **Release quartet**: in addition to the three above, it must carry `<module>.asset-plan.json`;
  `scan_sources(require_plans=True)` and library wheel packaging reject a missing one; after
  installation the plan is registered under the asset root (`origin.kind=library`).
- **Documentation route**: a bounded interface that fetches a schema and Markdown sections by
  operator ID (`operon/control_api.py:596`, `:602`; on the MCP side `operon/mcp_server.py:123`,
  `:130`).

## 3. Entry fields

The field names of a static index entry have been verified
(`scripts/build_operator_docs.py:123`—`:129`):
`id`, `kind`, `title`, `category`, `version`, `description`, `doc`, `status`.

The runtime catalog projection (`catalog_entry`, `operon_sdk/protocol.py:253`) derives `parameters`
(`schema_to_fields`, `:212`), `runtime_defaults`, `supported_systems` and `systems_status` on top
of the declarations; the doc strings of these derived fields state "never stored in a package".

- Operator name: `id` (`operon_sdk/protocol.py:62`), with a pattern constraint.
- Owning library and version: `PackageDescriptor.name`/`.version` (`:128`—`:135`); the projected
  entry itself carries no ownership field; the field name is undecided.
- Category: `category` (`:71`), a free-form label; when absent, the icon is chosen by category.
- Parameter schema reference: inline `parameters_schema` (`:74`), not a path reference.
- Markdown documentation path: `documentation.path` (`:33`), relative to the implementation
  directory, and must end in `.md` (`operon_sdk/documentation.py:16`).
- Summary: `documentation.summary` (≤500 characters, `operon_sdk/protocol.py:38`); when absent it
  falls back to `description`.
- Documentation status: `documentation.status` ∈ `generated`/`authored`/`reviewed`; with no
  documentation it is presented as `missing` (from `operon/operator_docs.py:168`).

## 4. Generation and updates

- Index rebuild: `scripts/build_builtin_packages.py --refresh` → `maintain("build", scope="packages")`
  (`:32`), writing `operon/builtin_packages.json` and `src/web/builtin_routes.json`
  (`operon/registry.py:22`, `:23`).
- Documentation generation: `scripts/build_operator_docs.py`; it rewrites only missing pages or
  pages carrying the `<!-- operon:generated -->` marker, keeps hand-written pages (`:111`—`:113`),
  and rewrites the two index JSON files (`:132`—`:139`).
- When to rebuild: after an operator's or Reader's metadata, implementation or documentation
  changes (`AGENTS.md` item 7); `--check` treats "changes or errors" as failure
  (`scripts/build_operator_docs.py:150`—`:151`).
- Relation to the source digest: the scan input is bounded by `source_fingerprint`
  (`operon/registry.py:33`, each item `[relative path, size, mtime_ns]`); the built-in package
  digest additionally includes the manifest bytes and the provider source bytes
  (`operon/packages.py:76`—`:89`).
- Staleness detection: `maintain("check")` compares the new result byte by byte with the on-disk
  index and returns `changed` (`operon/registry.py:486`); when the fingerprint is unchanged it
  skips the full scan (`:457`—`:465`); `inventory` reports `indexed`, `source_differs`,
  `missing_operators` (`:379`).

## 5. Consistency

- Hard failure on the generation side: if any of library-ownership migration
  (`operon/registry.py:242`), duplicate extension IDs, or `asset_plan_incomplete` (`:82`) occurs,
  `errors` is non-empty and the index is not written to disk (`:492`).
- The consumer side is bounded by generation: `PluginManager.state()` atomically publishes a
  generation and writes a snapshot (`operon/plugins.py:286`—`:287`); `OperatorDocs._state` picks
  the catalog by generation (`operon/operator_docs.py:155`), and an unknown generation raises an
  error rather than degrading.
- Whether a disagreement between the catalog and the on-disk declarations is externally a
  "failure" or a "degradation" (and which view it degrades to) has no written contract —
  undecided.

## 6. Open clauses

1. The field name for "owning library/version" in a projected entry, and whether it is serialized
   with the entry.
2. Whether the static index and the runtime projection fields need a unified schema (the latter
   has more derived fields).
3. The merge order when a built-in package and an installed library carry operators of the same
   name.
4. The owner and the gate for advancing `documentation.status` to `reviewed`.
5. How strong `source_fingerprint` is when relying on size/mtime as evidence (an mtime change
   alone triggers a rebuild).
6. Generation and routing of multilingual documentation pages.
7. The authoritative source of `summary` when generated and hand-written pages are mixed (the
   first Markdown paragraph or the declaration).
