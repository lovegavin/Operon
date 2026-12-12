# Protocol freeze status (M1-0 gate)

**Unified registry:** every published protocol (name, version, revision, status, files) is
listed in [PROTOCOLS.md](PROTOCOLS.md) and machine-readable in [registry.json](registry.json).
Use `python scripts/protocol_registry.py list` to print the table and
`python scripts/protocol_registry.py check` to verify no protocol document is unregistered.
The registry becomes the freeze input at the 6.0.0 release build.

Freeze version: **2.5** (owner sign-off 2026-12-10, decision D6). The design document
`docs/design/sandbox-capsule.md` and the five specifications below are signed together; any
edit to one of them requires a new freeze version and a new signature.

| Version | Design | CAPSULE | RECEIPT | SLOT-ABI | REMOTE | ASSET |
| --- | --- | --- | --- | --- | --- | --- |
| 2.5 | sandbox-capsule.md | CAPSULE-MANIFEST-v1.md | RECEIPT-STATE-v1.md | SLOT-ABI-v1.md | REMOTE-CAPSULE-v1.md | ASSET-MANIFEST-v1.md |

> Erratum (documented 2026-12-10, no design change): the design D6 wording still says revision
> "2.4" in two sentences; those sentences refer to the signed revision **2.5**. The design bytes
> are unchanged and remain covered by `APPROVAL-2.5.json` and `freeze.json`; this note is not a
> hash input and does not alter the freeze.

## 6.0.0 protocol families (7)

The 6.0.0 delivery manages protocols as seven families (see [PROTOCOLS.md](PROTOCOLS.md)
and [registry.json](registry.json)); one family carries one version shared by its member
documents. Instruction, plan-publish and provisioning are retired:

| # | Family | Version | Member documents | Status |
| --- | --- | --- | --- | --- |
| 1 | `operon.graph` | v1.0 | GRAPH-v1.md (+ .zh, schema) | implemented |
| 2 | `operon.capsule` | v1.0 | CAPSULE-MANIFEST-v1.md, ASSET-MANIFEST-v1.md | implemented |
| 3 | `operon.slot-abi` | v1.0 | SLOT-ABI-v1.md | implemented |
| 4 | `operon.remote-root` | v1.0 | REMOTE-CAPSULE-v1.md, GATEWAY-v1.md | implemented (remote capsule + gateway merged) |
| 5 | `operon.receipt` | v1.0 | RECEIPT-STATE-v1.md | implemented |
| 6 | `operon.library` | v1.0 | LIBRARY-WHEEL-v1.md, OPERATOR-CATALOG-v1.md | implemented (catalog merged) |
| 7 | `operon.operator-sdk` | v4.0 | OPERATOR-SDK-v4.md | implemented |

Retired (files kept as history, not a contract): `operon.instruction` (replaced by mailbox
plan types), `operon.plan-publish` (plans are capsule/asset inputs), `operon.provision`
(installation is documentation, not a wire protocol).

## 6.0.0 pre-release policy (owner decision 2026-12-12)

The network-accessible 6.0.0 delivery freezes protocol bytes **at release time**, not
incrementally during development. Before the release build:

- protocol documents, schemas and examples may change without a new 2.5 signature;
- `python scripts/check_protocol_status.py` is expected to report drift and MUST NOT be
  quoted as "protocol freeze passed";
- at the 6.0.0 release build the current bytes are frozen once: regenerate `freeze.json`,
  record the new approval file, and require the strict gate to print PASS.

The historical 2.5 signature set above remains recorded as a past freeze; it is not
re-opened by this policy.

## Gate

Before the 6.0.0 release build the registry is authoritative:
`python scripts/protocol_registry.py check` must print PASS (7 families, no unregistered
document). `python scripts/check_protocol_status.py` may report drift during pre-release
development and MUST NOT be quoted as "protocol freeze passed"; the 2.5 signature set is a
historical record. At the release build, freeze the current family bytes once with
`python scripts/protocol_registry.py freeze --confirm`.
