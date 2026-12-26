# Operon protocols

This directory contains the complete normative protocol set confirmed by the owner.
Every protocol below is fixed. There are no protocol version numbers, negotiation,
fallback modes, or compatibility branches. A protocol is changed only by changing
this specification and the implementation together; a runtime document or payload
never selects a protocol variant.

There is no slot protocol and no slot object. Every root embeds one immutable,
unversioned operator interpreter. It cannot be installed, replaced, selected, or
upgraded. It implements the Operon execution contract. Python runtimes used
to execute individual operators are separate [assets](asset-library.md).
Their versions do not identify or select the Operon operator interpreter.

The complete set is:

- [Operator protocol](operator.md)
- [Form info keyword table](form-info.md)
- [Operator library protocol](operator-library.md)
- [Graph protocol](graph.md)
- [Capsule protocol](capsule.md)
- [Asset library protocol](asset-library.md)
- [Asset plan protocol](asset-plan.md)
- [Capsule run protocol](capsule-run.md)

The core objects are operators, graphs, and capsules. Operator libraries and asset
libraries are installed collections; they are not additional core objects. The
operator interpreter is built into the root.
