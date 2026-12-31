# OperonSI operator library protocol

An operator library is an independently installable collection of operators.

Installing a library adds its operators to the local selectable operator catalog.
The catalog is used to choose operators, author graphs, and build capsules.
A library supplies neither the OperonSI operator interpreter nor assembled
environments. It stores no run results. It preserves each operator's own
Python runtime, dependency and external resource declarations. The asset
library supplies the actual artifacts.

Each release has a stable ID and version. Operator IDs are unique
within that original library version. Collections use the full triple.
Changing an implementation requires a new library version. Verify each
complete identity, index, [operator files](operator.md), requirements
and validation evidence against the exact declaration and implementation.
A library-wide summary cannot replace individual evidence.

Only an administrator may install a verified `.whl` from
`@root/operator-packages/`. Display origin and digest before confirmation
and recheck both at installation. Keep the installed libraries usable.
Acquisition sources in existing packages stay under root control.

## Adoption

An administrator may review an `.opcapsule` in `@root/capsules/` and
extract the verified operators to a package in `@root/operator-packages/`.
The editable collection name defaults to the capsule ID. Preserve original
library IDs, versions, operator IDs, provenance, licensing, requirements and
scientific evidence even for multiple source libraries. Identify subsets
as such. Reject duplicate triples within a package and conflicting content
under any installed identity. Reuse identical definitions without ambiguity.
Include no user inputs, bindings, results, acquisition sources or plans.
Review and extraction must not execute uploaded code. Record reviewer,
source digest, selected identities and output digest. Require a separate
confirmed installation. Installed operators follow the same catalog and
execution rules regardless of collection name or origin.

Freeze each referenced implementation and its complete files when building
a [capsule](capsule.md). Running uses the frozen content. Upgrading or
uninstalling a library cannot change an existing graph or capsule.
