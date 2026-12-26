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

During capsule construction, the complete source and metadata of every operator
referenced by the frozen graph are copied into the capsule. After construction,
executing the capsule does not consult the operator library. Upgrading or
uninstalling a library must not alter an existing graph or capsule.
