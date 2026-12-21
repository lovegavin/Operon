# Operon 1.0.0 — Project Index

Navigation map for this repository: where each behaviour is implemented, which
file to edit for a given change, and which files are generated. Use it to jump
straight to the owner module instead of re-scanning the tree.

Verified 2026-12-14 against the working tree (trial build 62). Re-verify paths
after large refactors; generated artifacts are marked **generated** — edit
their sources, never their output.

## 0. What the product is

Operon 1.0.0 is a local-first scientific workflow runtime with three
independently installed products:

* **root** — `operon/` owns one installation root: data, secrets, catalog,
  accounts, executor and the gateway role.
* **operator library** — `library/` is installed as data; graphs and capsules
  never bundle it.
* **slots** — `operon/slots/` are interpreter/dependency providers selected by
  a tree's own slot inventory.

CLI, MCP, HTTP and the Studio UI are projections of **one command catalog**
(85 commands = 51 root built-ins + 34 module commands), so a new behaviour
normally starts with a catalog declaration, not with a surface.

Authorities (read before changing semantics): `docs/design/OPERON-1.0.0-GOALS.md`
(D1–D27, AC1–AC19), `docs/design/OPERON-MODEL-1.0.0.md` (authoritative
semantics), `docs/design/COMMAND-CATALOG.md` (generated catalog table),
`docs/audit/1.0.0/GAPS.md` + `CLOSURE.md` (open P0 backlog).

## 1. Top-20 files (start here)

| File | Why it matters |
| --- | --- |
| `operon/root_cli.py` (3.8k) | Root CLI: parser, `COMMANDS` map, every `cmd_*` handler; `host serve` at :3757, `mcp serve` at :3776 |
| `operon/entry.py` | Console entry (`operon = operon.entry:main`) → `root_cli.main` |
| `operon/builtin.json` | 51 root built-in command declarations |
| `operon/module_manifests/<m>/1/module.json` | 34 module commands across 9 modules |
| `operon/command_catalog.py` | Loader for the catalog (built-in + manifests) |
| `operon/action_registry.py` (1.1k) | Declarative action catalog; parity + route generation |
| `operon/serve.py` | `create_gateway` (:67) and `run_serve` (:137), uvicorn, MCP mount |
| `src/web/v0/app.py` (448) | The 1.0.0 FastAPI app (all `/api/*` routes of `host serve`) |
| `src/web/v0/commands.py` (359) | HTTP → one CLI invocation → one outcome |
| `src/web/v0/studio/{index.html,app.js,style.css}` | Shipped 1.0.0 Studio shell (vanilla JS) |
| `scripts/host_entry.py` | Installed launcher: `current.json` → `sys.path` → `OPERON_ROOT` → entry |
| `scripts/install_server.py` (1.5k) | Installer engine: install/update/uninstall/status |
| `scripts/windows_setup/Setup.cs` (347) | setup.exe GUI: elevation, payload extraction, shortcuts/doc copy |
| `scripts/build_windows_setup.py` | Builds setup.exe with `csc.exe`; stages payload |
| `scripts/package_release.py` | Deterministic `operon-1.0.0-<build>.zip` (`release/1`) |
| `scripts/package_studio.py` | `studio-1.0.0-<build>.zip` from `src/web/v0/studio` |
| `scripts/build_platform_packages.py` | Windows/Linux trial packages (adds install.cmd/sh) |
| `operon/accounts.py` (1.5k) | Accounts, sessions, scoped keys, audit chain, bootstrap token |
| `operon/library_install.py` (1.5k) | Immutable operator-library installation |
| `operon/version.py` | Single product version (1.0.0) + build integer resolution |

## 2. Directory map

| Path | Role |
| --- | --- |
| `operon/` | Root application package (537 files, ~110 modules) — §3 |
| `src/web/v0/` | The 1.0.0 HTTP app + shipped Studio shell + MCP-mountable app |
| `src/web/` | 6.0 Studio backend (app factory, services, resource/remote APIs) |
| `src/core/`, `src/reader/`, `src/resources/`, `src/task/` | 6.0 analysis engine: executor core, readers, resources, task framework |
| `frontend/` | 6.0 React Studio (Vite, Tailwind 4, @xyflow/react) → `frontend/dist` |
| `desktop/` | 6.0 WinForms + WebView2 shell (`Program.cs`, `WebViewBootstrap.cs`, …) |
| `desktop/v0/Program.cs` | 1.0.0 thin shell: starts `host serve`, shows it in WebView2 |
| `library/` | Operator-library product: `seed/`, `staging/`, `forks/`, seed wheel |
| `library/seed/` | Library source + indexes: `operator_index.json`, `reader_index.json`, `library.json`, `routes/`, `asset-plan.json` |
| `operon_sdk/` | Public SDK package + `schemas/` |
| `operon_library_builder/` | Library packaging helpers |
| `scripts/` | Build, release, install, verify, asset-fetch tooling (§9) |
| `installer/` | Legacy C# WinForms installer (`InstallEngine.cs`, `InstallFiles.cs`, …) |
| `docs/` | Design, audit, user guides, handover (§13) |
| `tests/` | Pytest suite (`pytest.ini`, 1,300+ files incl. fixtures) |
| `tasks/` | ~100 demo task workspaces (per-operator smoke cases) |
| `workspace/` | Trial cases `T01`…`T27` + shared `cases/`, `docs/`, `tmp/` |
| `examples/` | Sample graphs, plugins, API client, localized operator |
| `data/` | Source-checkout root data (`root/root.json`, `receipts/`, `root_id`) |
| `.studio/` | Source-mode Studio profile state (jobs, exchanges, agent, logs) |
| `dist/`, `.release/` | Local build outputs / packaged release zips |
| `build/` | Build inputs: `python-runtime/`, `packages/` |
| `snapshots/` | Asset-fetch progress snapshots (`fetch-status-*.json`, …) |
| `run/trees/`, `tasks/`, `tools/` | Runtime trees; demo tasks; `coverage_audit.py`, `route_lint.py` |

## 3. The `operon/` package, by concern

### 3.1 Entry, catalog, identity

| Module | Purpose |
| --- | --- |
| `entry.py` | Console entry → `root_cli.main`; everything is a catalog command |
| `root_cli.py` (3840) | Root CLI: parsing, `COMMANDS` dispatch, `cmd_*` handlers, process entries |
| `cli.py` (1368) | Machine-readable CLI helpers (JSON on stdout, diagnostics on stderr) |
| `client.py` | Shared transport client for CLI and MCP adapter |
| `application.py` (910) | Transport-independent services used by Studio, CLI and MCP |
| `command_catalog.py` | Runtime loader for the 1.0.0 command catalog |
| `action_registry.py` (1140) | Curated `ACTIONS` + generated `ROUTE_ACTIONS`; `--check`, `--sync-routes` |
| `action_cli.py` / `action_mcp.py` | `operon actions <id>`; one MCP tool per catalogued action |
| `action_routes_generated.py` | **generated** completeness layer from FastAPI routes |
| `builtin.json` | Root built-in command declarations (schema `builtin/1`) |
| `module_cli.py` (873) / `module_mcp.py` / `module_pages.py` / `module_runtime.py` | Module commands, module MCP entry, `ui/1` pages, runtime module execution |
| `version.py` | Product `1.0.0`; build integer from env, `__build__.py`, else 0 |
| `build_info.py` / `build_identity.py` | Build identity for HTTP/CLI/UI; deterministic app+library identity |
| `protocols.py` / `error_codes.py` | Namespaced protocol ids (`capsule/1`, `envelope/1`, …); stable error codes |
| `pins.py` / `parameter_values.py` / `lazy.py` / `platforms.py` | Graph pin resolution; concrete task values; lazy provider mapping; catalog compatibility |

### 3.2 Accounts, authorization, receipts

| Module | Purpose |
| --- | --- |
| `accounts.py` (1482) | Accounts, sessions, scoped keys, sha256 recovery digests, audit chain, bootstrap token |
| `authorization.py` (368) | Administrator-only operation gates |
| `receipts.py` (479) | `receipt/1` receipt store (every mutating command) |
| `mcp_server.py` (628) | Catalog-driven MCP server; token verified via `accounts.verify_mcp_key` |
| `mcp_compat.py` (183) | Guards the optional MCP SDK version |

### 3.3 Canvas, plans, runs, mailbox

| Module | Purpose |
| --- | --- |
| `documents.py` (410) | Authoritative canvas sessions; transactional edits; semantic context |
| `document_changes.py` (85) | Keyed document diffs and conditional compensation |
| `canvas_api.py` (58) / `canvas_plans.py` (425) | Permission-checked canvas adapters; canvas → `RunPlan` |
| `bridge.py` (507) | Loopback agent gateway; CLI/MCP share exactly these canvas commands |
| `plan_service.py` (192) | Compile and submit plans through the host-pool authority |
| `plan_store.py` (442) | Content-addressed, multi-version plan store |
| `plan_api.py` (171) | HTTP adapters for the shared plan service |
| `plan_results.py` (208) / `plan_artifacts.py` (184) | Bounded result projections; committed-file preview/download |
| `plan_export_service.py` (315) / `plan_binding_options.py` (87) / `plan_ui_state.py` (107) | Export builds; explicit binding hints; desktop plan receipts |
| `host.py` (133) / `host_service.py` (411) | Execute one plan against one root; install/control headless host |
| `run_service.py` (595) | Local run service (model §3.4–3.5, §8.5–8.6; AC4/AC11) |
| `run_history.py` / `run_lease.py` / `run_log.py` | Executor run history; per-tree lease; dependency-free run events |
| `instruction.py` (718) | One small request routed to a tree, answered once |
| `mailbox.py` (685) | Mailbox kernel (model §7–8) |
| `root_loop.py` (460) / `root_modules.py` (1235) | Root interpreter loop; plan dispatch handlers |
| `root_state.py` / `root_maintenance.py` | Read-only root state; retention, mounts, backup/restore, TLS |
| `agent_views.py` / `task_files.py` / `job_paths.py` | Bounded agent views; task scaffolding + bounded UTF-8 writes; per-run dirs |
| `guidance.py` / `portable.py` / `workflow_spec.py` / `workflow_archive.py` | Versioned guides; portable script export; public workflow YAML |

### 3.4 Execution engine and planning

| Module / package | Purpose |
| --- | --- |
| `engine/` (25 files) | Coordinator, executor, DAG, supervisor, admission limits, budget, artifacts, events, retention, recovery, resume, telemetry, transport, policy, resources, environment, cache |
| `execution/` (13 files) | Runner, unit executor, worker entry, adapters, codecs, containment, context bridge, path translation |
| `planning/` (19 files) | Compiler, graph compiler/models/protocol, validation, resolver, route expansion, references, identity, limits, parameter lowering, legacy import |
| `graphs/store.py` | Graph store |
| `capsule/` (16 files) | Capsule build/run/verify/identity/receipts, run models, session runs |
| `conversions.py` / `converter_kernels.py` | Bounded, fail-closed representation planning/execution |
| `worker.py` | Installed worker entry point (`scripts/run.py` is the source wrapper) |

### 3.5 Environments, isolation, readiness

| Module | Purpose |
| --- | --- |
| `environments.py` (851) | Dedicated interpreters for operators with conflicting pins |
| `environment_install.py` (3017) | Provision isolated operator environments declared by the library |
| `env_worker.py` / `isolated_worker.py` / `isolation.py` | One step / one operator call in a fresh dependency process |
| `readiness.py` (379) / `dependencies.py` (400) | Route-scoped read-only readiness; session-scoped dependency checks |
| `targets.py` (201) / `r_runtime.py` (219) | Immutable dependency dirs; on-demand R runtime + libraries |
| `environment_estimates.py` / `environment_store/` | Rough install sizes; environment state store |
| `registry.py` (560) / `developer.py` (250) | Reproducible registry maintenance; plugin scaffolding/validation/wheels |
| `script_operators.py` (495) / `operator_docs.py` (308) / `format_migration.py` (127) | Script authoring; progressive operator docs; SDK 3.7 declaration conversion |

### 3.6 Gateway, pools, trees, cluster

| Module | Purpose |
| --- | --- |
| `gateway.py` (795) / `gateway_app.py` / `gateway_serve.py` / `gateway_transport.py` | Every root owns the gateway role: plans, instructions, identity, health |
| `pool_service.py` (1296) / `pool_broker.py` / `pool_client.py` / `pool_link.py` / `pool_plans.py` / `pool_runtime.py` | Dedicated multi-workspace resource pool (D20/D21) |
| `managed_pool.py` (616) | Automatic per-host/account pool discovery and detached lifecycle |
| `dispatch.py` / `nodes.py` / `scheduling.py` | Dispatch target resolution; node inventory/ranking; executor ranking |
| `tree_registry.py` (803) / `tree_cli.py` / `tree_capability.py` / `slot_select.py` | Tree lifecycle (D19); per-tree capability; tree choice by slot inventory |
| `cluster/` | Postgres-backed multi-node scheduler: service, scheduler, placement, repository, migrations, executors, receipts |

### 3.7 Library, slots, plugins

| Module | Purpose |
| --- | --- |
| `library_install.py` (1515) / `library_wheel.py` (1384) | Install immutable library bundles; wheel format `operon.library.wheel/1` |
| `library_bundle.py` / `library_catalog.py` / `library_location.py` / `library_pins.py` | Transactional distribution; GitHub catalog search/install; location; namespace receipts |
| `source_library.py` / `install_targets.py` / `packages.py` | Static source refresh; transactional provider install; bundled providers |
| `plugins.py` (544) / `dropins.py` (340) | Versioned local plugin installs; drop-folder snapshots → wheels |
| `slots/installer.py`, `slots/manifest.py`, `slots/package.py` | Slot install/manifest/package protocol |

### 3.8 Storage, assets, media, IPC

| Module | Purpose |
| --- | --- |
| `storage/service.py` + `inputs.py`, `mounts.py`, `ssh.py`, `dispatch.py`, `browsing.py`, `references.py`, `configuration.py` | Input mounting, browsing, SSH, references |
| `storage_api.py` (140) | Authenticated storage adapter for desktop/headless |
| `inspect.py` (54) | Bounded input inspection (never materialise a dataset) |
| `exchange.py` (346) / `wire.py` (105) | Tagged JSON/NPY/file handoffs; version-neutral local IPC |
| `file_formats.py` (30) / `viewers.py` (277) / `viewer_api.py` (59) | External compression rules; retained-artifact handoff (IGV) |
| `operon/assets/` + `network_settings.py` | Asset descriptors/planning helpers; user proxy settings |

### 3.9 Remote

| Module | Purpose |
| --- | --- |
| `remote_ops.py` (989) | Remote plan and capsule operations |
| `remote/` | Server/client, handshake, protocol, Linux install, provision, transfers, library mirror, plan service, runtime |
| `root_remote.py` (605) | Remote root profiles and transport |

### 3.10 Install, update, maintenance, self-check

| Module | Purpose |
| --- | --- |
| `installation.py` (358) / `installation_maintenance.py` | Setup identity + stable-root layout; Windows Setup maintenance exclusion |
| `selfcheck.py` (351) | Read-only installation self-check (D43) |
| `updates.py` (729) / `release_update.py` / `github_release.py` (879) | Studio update flow; CLI↔install bridge; GitHub Releases client |
| `migrate.py` (432) / `bytecode.py` (91) | Explicit protocol migration; compile-once bytecode |
| `runtime.py` / `runtime_bootstrap.py` / `entry.py` / `paths.py` / `data_schema.py` | Interpreter hint; stdlib-only bootstrap; entry; root/data/secrets resolution; `data/1` marker |
| `user_config.py` / `desktop_upgrade.py` | Profile-scoped preferences; backed-up old-profile conversion |
| `processes.py` (758) / `tool_runner.py` (189) / `tool_relay.py` (47) | Own/stop process trees; logged cancellable commands; Linux process-group relay |
| `headless.py` (177) / `serve.py` (180) | Loopback host + detached lifecycle; gateway app + uvicorn |

## 4. Command catalog and dispatch

* Total 85: **51 root built-ins** (`operon/builtin.json`) + **34 module
  commands** (`operon/module_manifests/*/1/module.json`, 9 modules: `asset`,
  `capsule`, `env`, `graph`, `library-build`, `library-installer`, `run`,
  `slot-build`, `slot-installer`).
* Generated reference: `docs/design/COMMAND-CATALOG.md`
  (`python scripts/gen_command_catalog.py`, `--check` fails on drift; it also
  reconciles against `docs/design/OPERON-MODEL-1.0.0.md` §13).
* CLI: `operon/root_cli.py` — `COMMANDS` maps `(group, verb)` → `cmd_*`
  handler; unknown names are refused as `unknown_command`. `host serve` and
  `mcp serve` are process entries handled before catalog parsing
  (`root_cli.py:3757`, `:3776`).
* HTTP: `src/web/v0/commands.py` bridges one HTTP call to one CLI invocation.
* MCP: `operon/mcp_server.py` builds tools from the same catalog.
* Actions (UI/agent layer): `operon/action_registry.py` `ACTIONS` +
  `ROUTE_ACTIONS` (`action_routes_generated.py`, generated by
  `python -m operon.action_registry --sync-routes`); `UI-ACTION-MANIFEST.json`
  at the repo root is generated from `frontend/src`.
* Add a command: declare it in `builtin.json` or a module manifest → run
  `scripts/gen_command_catalog.py` → keep `tests/test_action_parity.py` green.

## 5. Boot chain and installed layout

```
bin\operon.cmd  →  scripts/host_entry.py
   resolve <install>/current.json, put releases/<build> first on sys.path,
   export OPERON_ROOT, call operon.entry:main
→ operon/root_cli.py main (:3733)
→ host serve (:3757) → operon/serve.py run_serve (:137)
→ create_gateway (:67) → src/web/v0/app.py create_app → FastAPI (+ /mcp mount)
→ uvicorn; prints OPERON_READY {url, root, mcp, pid}; --open opens a browser
```

Installed layout (`scripts/install_server.py`, header):

```
<install>/releases/<build>/   immutable application tree
<install>/current.json        {"schema": "installation/1", "build": N, ...}
<install>/installation.json   resolved install/data/root/studio paths
<install>/bin/operon(.cmd)    launcher → host_entry.py
<data>/data.json              {"schema": "data/1", "build": N, ...}
<data>/root/bootstrap-token   one-time token (0600, 24 h, deleted on use)
```

`scripts/install_server.py`: `verify_archive` → `extract_release` →
`switch_current` → `_bin_shims` → `_init_data` (mints bootstrap token) →
`install_studio` (requires exactly `index.html`, `app.js`, `style.css`,
records `studio.json`). `Setup.cs` extracts `payload.zip`, copies the bundled
`python-runtime/` to `<root>/python`, runs `install_server.py install`, copies
`docs/`, writes `Uninstall-Operon.cmd` and the launch `.cmd`.

## 6. HTTP API (v0, what `host serve` serves)

`src/web/v0/app.py` (auth in `auth.py`, projections in `status.py`,
`receipts.py`, bridge in `commands.py`, envelope in `errors.py`):

| Route | Notes |
| --- | --- |
| `GET /health`, `GET /ready` | liveness / build + root |
| `GET /api/bootstrap` | `bootstrap_required`, bootstrap hint (see `app.js:97`) |
| `POST /api/auth/login`, `POST /api/auth/logout` | bearer token in `sessionStorage` |
| `POST /api/elevated` | one-shot elevation ticket |
| `GET /api/catalog`, `GET /api/status` | command catalog; root status |
| `POST /api/execute` | run one catalog command |
| `POST/GET /api/plans`, `GET/DELETE /api/plans/{name}` | plan store |
| `GET /api/receipts`, `GET /api/receipts/{id}`, `.../console` | receipts |
| `GET /api/downloads`, `GET /downloads`, `GET /downloads/{name}` | committed artifacts |
| `GET /api/openapi.json` | schema |
| `GET /` | static mount of `src/web/v0/studio` |

The 6.0 Studio backend is a different app: `src/web/api.py`
`create_app(settings=None, *, auth_required=None, accounts=None)` mounts
plugin/library/asset-plan/studio/update/resource/pool/environment/script/
preferences/examples/remote/capsule APIs plus the built React UI; it is served
by `scripts/studio.py` (defaults `--frontend frontend/dist`, port 8765).

## 7. Studio UI — two generations

* **Shipped 1.0.0 shell**: `src/web/v0/studio/index.html` + `app.js` +
  `style.css` (vanilla JS, ~2k lines of `app.js`). Packaged by
  `scripts/package_studio.py` into `studio-1.0.0-<build>.zip`, installed to
  `<root>/studio`, served at `/`. This is what trial users see.
* **6.0 React Studio**: `frontend/` (React 19, Tailwind 4, @xyflow/react;
  `npm run build` = `tsc -b && vite build` → `frontend/dist`), served by the
  6.0 API above and by the desktop shell. `frontend/src/v0/*.tsx` is the
  React-side v0 page set (Login/Status/Catalog/Console/Receipts) mirroring the
  v0 HTTP API; the packaged shell remains the vanilla `app.js` unless
  packaging changes.
* **Desktop**: `desktop/` is the 6.0 WinForms+WebView2 shell
  (`Program.cs`, `WebViewBootstrap.cs`, `RuntimeLocator.cs`,
  `ShortcutRepair.cs`); `desktop/v0/Program.cs` is the 1.0.0 thin shell —
  `InstallLayout.Resolve(root)` → `StudioHost.Start(layout, port)` →
  `StudioWindow` (WebView2), with `--install-root`, `--port`, `--smoke-test`.

## 8. Library product

* Source: `library/seed/` (indexes `operator_index.json`,
  `reader_index.json`, `library.json`, `routes/`, `asset-plan.json`;
  `generated/counts.md` for sizes). Seed wheel:
  `library/operon_library-operon-seed-1.0.0-py3-none-any.whl`.
* Install path: `library-installer` module commands → `operon/library_install.py`
  + `operon/library_wheel.py`; catalog search/install via
  `operon/library_catalog.py`; assets via `asset-plan.json` and
  `scripts/fetch_*`.
* Slots are separate: `operon/slots/*` + `slot-build` / `slot-installer`
  module commands.

## 9. Build and release pipeline

1. `python scripts/package_release.py --build N --output-dir .release` →
   `.release/operon-1.0.0-N.zip` (`release/1`, deterministic: sorted entries,
   fixed timestamps, `SOURCE_DATE_EPOCH`). Writes `operon/__build__.py`.
2. `python scripts/package_studio.py --build N --output-dir .release` →
   `studio-1.0.0-N.zip` + `studio-N.json` + `SHA256SUMS`.
3. `python scripts/build_platform_packages.py --release .release/operon-...zip`
   → `...-windows-x86_64.zip` / `...-linux-x86_64.tar.gz` (adds `install.cmd` /
   `install.sh`).
4. `python scripts/build_windows_setup.py --release .release/operon-...zip
   --out-dir D:\OperonTrials\build-N --build N` → setup.exe. Payload = release
   zip + sibling studio zip + `build/python-runtime/` +
   `docs/user/{TRIAL-GUIDE-1.0.0.md,QUICKSTART-ZH-1.0.0.md}`. On WSL it stages
   to `D:/opsetup-stage-N` and compiles with
   `C:/Windows/Microsoft.NET/Framework64/v4.0.30319/csc.exe`.
5. Gates: `scripts/release_gate.py`, `scripts/check_release_acceptance.py`,
   `scripts/guard_release.py`, `scripts/check_version_consistency.py`.
6. `scripts/build_python_runtime.py` prepares the bundled interpreter.

## 10. Tests and verification

* `pytest.ini`: `testpaths = tests`, `pythonpath = .`.
* Authoritative focused suites: `python scripts/run_focused_tests.py`
  (three batches; `--e2e` appends the E2E script).
* E2E: `python scripts/e2e_0_0_0.py` (throwaway roots, real CLI subprocesses).
* UI E2E: `scripts/run_ui_e2e.py`, `scripts/ui_e2e_cdp.py`; MCP:
  `scripts/mcp_e2e.py` / `run_mcp_e2e.py`; CLI E2E: `run_cli_e2e.py`.
* Acceptance helpers: `scripts/acceptance/`; asset checks:
  `scripts/verify_assets.py`, `validate_assets.py`.
* Test names group by area: `tests/test_command_*`, `tests/test_action_parity.py`,
  `tests/test_accounts.py`, `tests/test_install*`, `tests/test_library_*`,
  `tests/test_asset*`, `tests/test_web_*`.

## 11. Data and state paths

* Source checkout: `data/root/root.json`, `data/root_id`,
  `data/receipts/index.json`; Studio profile state in `.studio/`
  (`agent/`, `jobs/`, `exchanges/`, `executions/`, `submissions/`,
  `workflows/`, `plugins/`, `logs/`).
* Installed root: `<root>/data` (`data/1`, `root/bootstrap-token`, secrets),
  `installation.json`, `current.json`, `studio.json`.
* Assets: `D:\OperonAssets` (plan 20 items ≈ 456.6 GB); fetch ledger
  `.fetch-chunks/` (resumable); snapshots in `snapshots/`.
* Trials: `workspace/T01-*` … `T27-*`; demo tasks `tasks/<name>_demo/`.

## 12. Recipes — change X, edit Y

| Change | Files |
| --- | --- |
| New/renamed catalog command | `operon/builtin.json` or `operon/module_manifests/<m>/1/module.json`; run `scripts/gen_command_catalog.py` |
| HTTP endpoint | `src/web/v0/app.py` + `commands.py`; then `python -m operon.action_registry --sync-routes` |
| Shipped Studio text/behaviour | `src/web/v0/studio/app.js` (+ `index.html`); repackage studio zip, then setup exe |
| 6.0 React UI | `frontend/src/*` (`npm run build`) → `frontend/dist`, served by `src/web/api.py` |
| Installer text/defaults (e.g. wrong `bootstrap` hint at `Setup.cs:294`, `:336`; default root `C:\Operon`) | `scripts/windows_setup/Setup.cs` → rebuild setup exe |
| Installer engine (shims, `current.json`, token, studio install) | `scripts/install_server.py` |
| Install-time administrator account (id + password, token removed) | `scripts/install_server.py` `create-admin`; `scripts/windows_setup/Setup.cs` (`AccountSetup`, `HasOwner`) |
| Login/bootstrap hint | `src/web/v0/studio/app.js:97`, `src/web/v0/status.py`; legacy React hint `frontend/src/v0/Login.tsx:32` |
| Accounts/auth/audit | `operon/accounts.py`, `operon/authorization.py`; HTTP `src/web/v0/auth.py` |
| Execution semantics | `operon/host.py`, `operon/run_service.py`, `operon/engine/*`, `operon/planning/*` |
| Library install/format | `operon/library_install.py`, `library_wheel.py`, `library_bundle.py` |
| Slots | `operon/slots/*` + `operon/module_manifests/slot-*/1/module.json` |
| Assets fetch/verify | `scripts/fetch_*.py|ps1`, `scripts/verify_assets.py`; planner `src/web/asset_plan_api.py` |
| Version/build number | `operon/version.py` (+ generated `operon/__build__.py`), `pyproject.toml` |
| Action parity / UI manifest | `operon/action_registry.py`; regenerate `action_routes_generated.py` and `UI-ACTION-MANIFEST.json` |

## 13. Docs index

| Doc | Content |
| --- | --- |
| `docs/design/OPERON-1.0.0-GOALS.md` | Scope, D1–D27, AC1–AC19 |
| `docs/design/OPERON-MODEL-1.0.0.md` | Authoritative semantics (19 sections) |
| `docs/design/OPERON-POOLS-1.0.0.md` | Seven-pool amendment, shared asset plans and administrator visibility (2026-12-16) |
| `docs/design/COMMAND-CATALOG.md` | **generated** 85-command table |
| `docs/design/agent_working_notes.md` | Agent process rules, token discipline |
| `docs/audit/1.0.0/GAPS.md`, `CLOSURE.md` | Open P0 backlog; release gate |
| `docs/audit/1.0.0/{PROGRESS,ACCEPTANCE,E2E-TRIALS,RELEASE-PLAN,PHASE-*}.md` | Progress, acceptance, trial evidence |
| `docs/user/TRIAL-GUIDE-1.0.0.md` | English trial guide |
| `docs/user/QUICKSTART-ZH-1.0.0.md` | Chinese quick start (build 63+ ships it) |
| `docs/user/DB-ASSETS.md`, `GATEWAY-AND-ASSETS-1.0.0.md` | Assets and gateway |
| `docs/HANDOVER/HANDOVER-2026-12-14.md` | Latest handover (build 62 state) |
| `docs/installation.md`, `docs/operator_protocol.md`, `docs/api_quickstart.md` | Install, operator protocol, API |

## 14. Generated files — never hand-edit

* `operon/action_routes_generated.py` (`python -m operon.action_registry --sync-routes`)
* `UI-ACTION-MANIFEST.json` (generated from `frontend/src`)
* `docs/design/COMMAND-CATALOG.md` (`scripts/gen_command_catalog.py`)
* `operon/__build__.py`, `operon/bundled_history.json`
* `studio-<N>.json`, `SHA256SUMS` in `.release/` / `dist/`

## 15. Working gotchas (this environment)

1. **WSL UNC paths**: the file tools cannot write to `\\wsl.localhost\...`
   (`GetFileSecurityW` EIO). Stage under `D:\tmp\...` and copy with
   `wsl -d Ubuntu-24.04 -- bash -lc "cp /mnt/d/tmp/<f> /home/gavin/Operon/<f>"`.
2. **pwsh → wsl quoting**: `wsl bash -lc "…$(…)…"` gets mangled by PowerShell
   (`/dev/null` becomes a Windows path, `<` triggers redirection). Write a
   `.sh` to `D:\tmp` and run `wsl -d Ubuntu-24.04 -- bash /mnt/d/tmp/x.sh`.
3. **csc.exe** cannot read UNC inputs; `build_windows_setup.py` stages to
   `D:/opsetup-stage-N` automatically.
4. **Installed `operon` is not on PATH**; use `bin\operon.cmd`. Bootstrap is two
   steps: `account bootstrap-token`, then `account bootstrap --user admin`.
5. The shipped Studio shell is hand-written JS: rebuilding `frontend/` does not
   update it. Rebuild the studio zip (`package_studio.py`) and the setup exe.
6. `.release/` may hold stale zips; rebuild before packaging, and check names
   with `ls .release` rather than assuming the latest build is present.
