# Operator library protocol

An operator library is an independently installable collection of operators.

Installing a library adds its operators to the local selectable operator catalog.
The catalog is used to choose operators, author graphs, and build capsules.
A library supplies neither the Operon operator interpreter nor assembled
environments. It stores no run results. It preserves each operator's own
Python runtime, dependency and external resource declarations. The asset
library supplies the actual artifacts.

A library has a stable ID and a library version. Every operator in that release
shares this library ID and version. Operator IDs must be unique within the release;
duplicate IDs are rejected. The same operator ID in another library or in another
version of the library is a distinct identity. An implementation change requires a
new library version, not an operator version. A single identity must not resolve to
conflicting contents. Environment and asset requirements belong to each operator,
not to the library as a whole.

Each new release delivers the five [operator files](operator.md) for each
identity independently. The library index must agree with each declaration.
Check the files for completeness, the asset plan against the declared
requirements, and the validation evidence against the exact implementation,
declaration and reported comparisons. A library-wide plan or test report
cannot replace an operator's own files. Keep previously delivered originals
intact and identify absent evidence when inspecting them.

During capsule construction, copy the referenced operators' complete source,
declarations, descriptions and scientific validation evidence and combine
their asset plans under the [capsule protocol](capsule.md). After construction,
executing the capsule does not consult the operator library. Upgrading or
uninstalling a library must not alter an existing graph or capsule.
