# Operon documentation

**Answers:** which document to read for a given question.

This is the only documentation index and the only place linking the guide set.
Operon is an operator platform: an application that composes, validates and runs
typed operator graphs, plus an operator library that supplies those operators.
The two halves ship and version independently; read the half you are changing.

## 1. Understand the product

| Question | Page |
| --- | --- |
| What is Operon, and what is in the repository? | `README.md` |
| How are the engine, protocols and decisions specified? | [OPERON_TECH_REPORT.md](OPERON_TECH_REPORT.md) |
| How do I run a first real workflow? | [quickstart.md](quickstart.md) |

## 2. Install and operate

| Question | Page |
| --- | --- |
| How do I install Operon on Windows or Linux? | [installation.md](installation.md) |
| How does an agent drive Operon through MCP? | [agent_operations.md](agent_operations.md) |
| How do I call the HTTP API or the Python client? | [api_quickstart.md](api_quickstart.md) |

## 3. Application and library

| Question | Page |
| --- | --- |
| Where is the boundary between application and operator library? | [application_library_boundary.md](application_library_boundary.md) |
| How do I author an operator? (SDK protocol v4) | [operator_protocol.md](operator_protocol.md) |
| How do I repair or move a development environment? | `docs/agent_environment_repair.md` |

Operator and Reader documentation is generated next to the code it describes:
`library/seed/src/**/<Name>.md` companions, indexed by
`library/seed/operator_index.json` and `library/seed/reader_index.json`. Derived
copies under `docs/` were removed in the 6.0 cleanup; do not copy them back.

## 4. Frozen protocol

The frozen *capsule* protocol below is revision 2.5 and is unrelated to the
operator declaration protocol. The current declaration contract is SDK protocol
4.0, owned by [operator_protocol.md](operator_protocol.md) and summarized in
[design/protocols/OPERATOR-SDK-v4.md](design/protocols/OPERATOR-SDK-v4.md).

The capsule and remote internals are frozen at revision 2.5 and signed as one
set. Editing any byte requires a new revision and a new owner signature. The
frozen set is, under `docs/design/`:

| File | Role |
| --- | --- |
| `sandbox-capsule.md` | Capsule design |
| `protocols/CAPSULE-MANIFEST-v1.md` | Manifest contents |
| `protocols/RECEIPT-STATE-v1.md` | Receipts and run states |
| `protocols/SLOT-ABI-v1.md` | Owner/executor slot ABI |
| `protocols/REMOTE-CAPSULE-v1.md` | Remote capsule transport |
| `protocols/ASSET-MANIFEST-v1.md` | Asset manifests |

Gate: run `python scripts/check_protocol_status.py`; it must print
`PASS protocol status 2.5`. It compares those bytes against
`design/protocols/freeze.json`, the signed hashes in
`design/protocols/APPROVAL-2.5.json`, and the pinned row in
`design/protocols/PROTOCOL-STATUS.md`.

## 5. Evidence and history

| Question | Page |
| --- | --- |
| What did the 6.0 acceptance round check? | `docs/audits/AUDIT-6.0-2026-12-11.md` |
| What did the cleanup session hand over? | `docs/HANDOVER/HANDOVER-2026-12-11.md` |
| What ships in 6.0.0? | `docs/releases/6.0.0.md` |
| What changed in library 3.0.0? | [releases/library-3.0.0.md](releases/library-3.0.0.md) |

Frozen history lives in `docs/archive/` (index: `docs/archive/README.md`).
Coverage ledgers, round handovers, release pages and generated operator/SOP
trees from the 5.x line were removed in the 6.0 cleanup and remain in git
history.

## 6. Verification

| Question | Page |
| --- | --- |
| What must a 6.0 release prove, layer by layer? | [design/TEST-SPEC-6.0.md](design/TEST-SPEC-6.0.md) |
| How should an agent work in this repository? | `docs/design/agent_working_notes.md` |

Run the evidence these pages describe with `python -m pytest tests/`,
`python -m operon registry check`, and `python scripts/check_protocol_status.py`.
A page may describe a procedure; only command output is evidence.

## 7. How these pages are kept

One page answers one question, and the first sentence after its title says which
question. Do not pin operator counts, coverage percentages or release numbers in
prose; `operon capabilities`, the registry and the release page are the sources.
Keep relative links to this hub only; the only exceptions are this hub, the
repository README and `AGENTS.md`.

Archived pages are frozen: add a row to the archive index and never edit archived
content to match a newer decision. Supersede it with a current page instead.
