# Operon documentation

**Answers:** which document to read for a given question. This is the only
documentation index.

Operon 1.0.0 is a full rewrite: root application, independently installed slots
and libraries, Studio (web bundle), and one command catalog driving CLI, MCP and
HTTP. Everything older than 2026-12-12 is historical evidence, not a
specification.

## 1. Understand the product

| Question | Page |
| --- | --- |
| What is Operon, and what is in the repository? | [`README.md`](../README.md) |
| What is this build trying to achieve? Locked decisions D1–D27, acceptance AC1–AC22 | [`design/OPERON-1.0.0-GOALS.md`](design/OPERON-1.0.0-GOALS.md) |
| What are the authoritative semantics? (root, accounts, slots, libraries, assets, graphs, capsules, runs, remote, MCP, receipts, UI, data schema) | [`design/OPERON-MODEL-1.0.0.md`](design/OPERON-MODEL-1.0.0.md) |
| What did the design audits find, and is every P0 closed? | [`audit/1.0.0/GAPS.md`](audit/1.0.0/GAPS.md) and [`audit/1.0.0/CLOSURE.md`](audit/1.0.0/CLOSURE.md) |
| How was the rewrite executed? | [`audit/1.0.0/PHASE-C.md`](audit/1.0.0/PHASE-C.md) |
| What ships in this build, and what is deferred? | [`RELEASE-NOTES-1.0.0.md`](user/RELEASE-NOTES-1.0.0.md) |
| Which gaps are accepted for the first trial? | [`audit/1.0.0/PHASE-D-GAPS.md`](audit/1.0.0/PHASE-D-GAPS.md) |

## 2. Install and try

| Question | Page |
| --- | --- |
| How do I install, run and try the product step by step? | [`user/TRIAL-GUIDE-1.0.0.md`](user/TRIAL-GUIDE-1.0.0.md) |
| Chinese shortest path | [`../QUICKSTART.zh.md`](../QUICKSTART.zh.md) |
| Which commands exist and what do they take? | [`design/COMMAND-CATALOG.md`](design/COMMAND-CATALOG.md) (generated from `operon/builtin.json`) |
| How does an agent drive Operon through MCP? | [`agent_operations.md`](agent_operations.md) |
| How do I call the HTTP API? | [`api_quickstart.md`](api_quickstart.md) |
| How do I fetch, verify and deploy the bulk databases offline? | [`user/DB-ASSETS.md`](user/DB-ASSETS.md) |

## 3. Build and release

| Question | Page |
| --- | --- |
| How do I produce `.release/` artifacts and the SHA256SUMS file? | `scripts/package_release.py`, `scripts/package_studio.py`, `scripts/install_server.py` |
| How do slots and libraries get built? | `operon slots` — `slot-build build --source DIR --out DIR`; libraries — `library-build build --source library/seed --out DIR` |
| How do I regenerate the command catalog after changing metadata? | `python scripts/gen_command_catalog.py` (then `--check`) |
| What is the release gate? | [`audit/1.0.0/RELEASE-PLAN.md`](audit/1.0.0/RELEASE-PLAN.md) |

## 4. Evidence and history

| Question | Page |
| --- | --- |
| What did the CLI conformance audit find? | [`audit/1.0.0/CLI-RECHECK.md`](audit/1.0.0/CLI-RECHECK.md) |
| What were the pre-rewrite products and audits? | `docs/audits/`, `docs/releases/`, `docs/HANDOVER/` — historical evidence for the 6.0.0 line, superseded by 1.0.0 |

Working notes for agents (process, token discipline, environment repair) stay in
`docs/design/agent_working_notes.md` and `docs/agent_environment_repair.md`.
