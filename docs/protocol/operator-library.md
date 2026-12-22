# Operator library protocol

An operator library is an independently installable collection of operators.

Installing a library adds its operators to the local selectable operator catalog.
The catalog is used to choose operators, author graphs, and build capsules. A
library owns no interpreter, supplies no assembled environment, and stores no
run results.

A library may contain operators with different implementation versions and
different declared environment or asset requirements. Requirements belong to each
operator, not to the library as a whole.

During capsule construction, the complete source and metadata of every operator
referenced by the frozen graph are copied into the capsule. After construction,
executing the capsule does not consult the operator library. Upgrading or
uninstalling a library must not alter an existing graph or capsule.
