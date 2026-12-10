# Operon documentation

This page answers "which document should I read for this question?" and is the
only index; every other page keeps a single relative link back here.

Operon is an operator platform: an application that composes, validates and
runs typed operator graphs, and an operator library that supplies those
operators. The two halves ship and version independently, so read the half you
are changing.

## 1. Understand the product first

| Question | Page |
| --- | --- |
| What is Operon, and what is in the repository? | [`../README.md`](../README.md) |
| How is the engine built and what are its contracts? | [`OPERON_TECH_REPORT.md`](OPERON_TECH_REPORT.md) |
| How do I run a first real workflow? | [`quickstart.md`](quickstart.md) |

## 2. Install and operate

| Question | Page |
| --- | --- |
| How do I install Operon on Windows or Linux? | [`installation.md`](installation.md) |
| How does an agent drive Operon through MCP? | [`agent_operations.md`](agent_operations.md) |
| How do I call the HTTP API or the Python client? | [`api_quickstart.md`](api_quickstart.md) |

## 3. Application and library

| Question | Page |
| --- | --- |
| Where is the boundary between the application and the operator library? | [`application_library_boundary.md`](application_library_boundary.md) |
| How do I author an operator? (SDK protocol v3) | [`operator_protocol.md`](operator_protocol.md) |
| How do I repair or move a development environment? | [`agent_environment_repair.md`](agent_environment_repair.md) |

Operator and Reader documentation is generated next to the code it describes:
`library/seed/src/**/<Operator.md>` companions, indexed by
`library/seed/operator_index.json` and `library/seed/reader_index.json`. Do not
copy those pages into this directory.

## 4. Frozen protocol (the only authority for capsule and remote internals)

These bytes are frozen at revision 2.5 and are signed as one set. Editing any
of them requires a new revision and a new owner signature.

| Question | Page |
| --- | --- |
| What is the sandbox capsule design? | [`design/sandbox-capsule.md`](design/sandbox-capsule.md) |
| What does a capsule manifest contain? | [`design/protocols/CAPSULE-MANIFEST-v1.md`](design/protocols/CAPSULE-MANIFEST-v1.md) |
| How are receipts and run states recorded? | [`design/protocols/RECEIPT-STATE-v1.md`](design/protocols/RECEIPT-STATE-v1.md) |
| What is the slot ABI between owner and executor? | [`design/protocols/SLOT-ABI-v1.md`](design/protocols/SLOT-ABI-v1.md) |
| How does a remote capsule travel and verify? | [`design/protocols/REMOTE-CAPSULE-v1.md`](design/protocols/REMOTE-CAPSULE-v1.md) |
| What does an asset manifest declare? | [`design/protocols/ASSET-MANIFEST-v1.md`](design/protocols/ASSET-MANIFEST-v1.md) |

Gate: `python scripts/check_protocol_status.py` must print `PASS protocol
status 2.5`. It compares the design and protocol hashes against
[`freeze.json`](design/protocols/freeze.json), the signed hashes in
[`APPROVAL-2.5.json`](design/protocols/APPROVAL-2.5.json), and the pinned row in
[`PROTOCOL-STATUS.md`](design/protocols/PROTOCOL-STATUS.md).

## 5. Evidence and history

| Question | Page |
| --- | --- |
| What did the 6.0 acceptance round check? | [`audits/AUDIT-6.0-2026-12-11.md`](audits/AUDIT-6.0-2026-12-11.md) |
| What is frozen history, and why is it kept? | [`archive/README.md`](archive/README.md) |
| What did the last working session hand over? | [`HANDOVER/HANDOVER-2026-12-11.md`](HANDOVER/HANDOVER-2026-12-11.md) |

Per-operator audit tables, coverage ledgers and round handovers from the 5.x
line lived in `verification/` and `docs/coverage/`; they were removed from the
tree in the 6.0 cleanup and remain in git history.

## 6. Verification

| Question | Page |
| --- | --- |
| What must a 6.0 release prove, layer by layer? | [`design/TEST-SPEC-6.0.md`](design/TEST-SPEC-6.0.md) |
| How should an agent work in this repository? | [`design/agent_working_notes.md`](design/agent_working_notes.md) |

Run the evidence the pages describe with `python -m pytest tests/`,
`python -m operon registry check`, and `python scripts/check_protocol_status.py`.
A page may describe a procedure; only the command output is evidence.

## 7. How these pages are kept

One page answers one question, and the first sentence after its title says
which question. Do not pin operator counts, coverage percentages or release
numbers in prose; `operon capabilities`, the registry and the release page are
the sources for those. Keep relative links to one per page, back to this hub;
the only exceptions are this hub and the repository README.

Archived pages are frozen: add a dated row to
[`archive/README.md`](archive/README.md) and never edit archived content to match
a newer decision. Supersede it with a current page instead.
