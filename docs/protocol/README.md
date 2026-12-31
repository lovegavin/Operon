# OperonSI protocols

This directory contains the complete normative protocol set confirmed by the owner.
Every protocol below is fixed. There are no protocol version numbers, negotiation,
fallback modes, or compatibility branches. A protocol is changed only by changing
this specification and the implementation together; a runtime document or payload
never selects a protocol variant.

There is no slot protocol and no slot object. Every root embeds one immutable,
unversioned operator interpreter. It cannot be installed, replaced, selected, or
upgraded. It implements the OperonSI execution contract. Python runtimes used
to execute individual operators are separate [assets](asset-library.md).
Their versions do not identify or select the OperonSI operator interpreter.

The complete set is:

- [Operator protocol](operator.md)
- [Form info keyword table](form-info.md)
- [Operator library protocol](operator-library.md)
- [Graph protocol](graph.md)
- [Capsule protocol](capsule.md)
- [Asset library protocol](asset-library.md)
- [Asset plan protocol](asset-plan.md)
- [Capsule run protocol](capsule-run.md)
- [Identity protocol](identity.md)
- [Remote connection protocol](remote-connection.md)
- [Security protocol](security.md)

The core objects are operators, graphs, and capsules. Operator libraries and asset
libraries are installed collections; they are not additional core objects. The
operator interpreter is built into the root.

## Transition

One [service URL](remote-connection.md) replaces independent listeners and
root-to-root execution. The account creation identity survives the transition.
Map the single owner to an administrator with the ownership grant. Reject
ambiguous ownership. Never turn an old address, peer login or token into a
new grant. Retire direct host file operations, plan exchange, resource links,
capsule-derived deployment plans and installation from personal material.

The installed operator and asset libraries remain in place. An upgrade need
not archive historical originals or accept obsolete artifacts. Reject any
incompatible exchange, including a capsule containing an acquisition plan.
A new build has its own identity. Never silently assign an existing digest,
run or credential to different content or a different account. Preserve
independent user data and the integrity of active computations.
