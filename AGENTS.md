# Working with Operon

This repository is Operon 1.0.0, a full rewrite. The previous 4.x / 6.0.0 line
is removed: treat everything older than 2026-12-12 in `docs/` as historical
evidence, not as a specification. The operator library has become a separately
installed product (`libraries`); graphs and capsules never bundle it, and the
application no longer carries the old workflow-engine compatibility layers.

## Read first

1. `docs/design/OPERON-1.0.0-GOALS.md` — scope, locked decisions D1–D27 and
   acceptance criteria AC1–AC19; the single source of the intended product.
2. `docs/design/OPERON-MODEL-1.0.0.md` — authoritative semantics (19 sections
   plus appendices). If an older document contradicts it, the model wins.
3. `docs/audit/1.0.0/GAPS.md` and `docs/audit/1.0.0/CLOSURE.md` — open P0
   backlog; a release is blocked while any P0 is open.
4. `docs/user/TRIAL-GUIDE-1.0.0.md` — the step-by-step guide (Phase D
   deliverable); production documentation describes only what actually ships.
5. `docs/design/PROJECT-INDEX.md` — module and surface index: where each
   behaviour lives and which file owns a change. Read it before touching
   an unfamiliar area.

## Rules

- Versions: every product reports `1.0.0` plus a monotonic build integer;
  protocols are namespaced and start at `1` — `operator-sdk/1`,
  `slot-interpreter/1`, `slot-manifest/1`, `capsule/1`,
  `asset-requirements/1`, `asset-plan/1`, `envelope/1`, `receipt/1`,
  `remote-handshake/1`, `mcp-token/1`, `ui/1`, `module/1`. Never reintroduce a
  global 2.5 / 3 / 4.x protocol number.
- One command catalog drives CLI, MCP, UI and HTTP: built-in commands and module
  commands share the same envelope; no surface may invent a shortcut or write
  state directly.
- Slots and libraries are independently installed products. A capsule declares
  requirements; the executing root resolves and preflights them. Nothing inside
  a graph or capsule owns a slot.
- Secrets: no plaintext credentials anywhere; recovery is a per-account sha256
  digest; MCP tokens are signed, revocable and never stored in plans; the UI
  never persists passwords.
- Dangerous operations (account changes, root update/uninstall, slot or library
  install, mode change) require a human-signed one-shot ticket bound to the
  plan or command.
- Validate schemas and paths before running. Never invent data paths, scientific
  conclusions, test evidence or review status.
- Tests: run focused tests first, then the E2E suite. Documentation-only changes
  must not change execution identity or bump the build.
- Keep product paths portable and technical documentation in English. Do not
  commit credentials, runtime state, generated jobs or private datasets.

## Layout

- `operon/` — root application: CLI, executor, slots, libraries, assets,
  capsules, runs, mailbox, remote, MCP adapter, module manifests.
- `src/web/`, `frontend/`, `desktop/` — Studio (HTTP API, React UI, desktop
  shell).
- `library/seed/` — operator library source; packaging produces the library
  product (wheel + manifest).
- `docs/design/` — frozen design, `docs/audit/` — audits, `docs/user/` — guides.

## Process notes

- Agent process rules and token discipline: `docs/design/agent_working_notes.md`.
- Remote installs and repairs: `docs/agent_environment_repair.md`.
- The library keeps its own semantic versions and release tags
  (`library-v<version>`); preserve the tested factory seed unless an update is
  explicitly requested.
