# Action catalog: one declaration, three surfaces

**Status:** implemented (2026-12-11). **Owner surface:** `surface-parity`.

## 1. Principle

The user interface defines the functional baseline. Every capability a person can
reach from the UI must be reachable from the CLI and from MCP with the same
parameters and the same error codes. The CLI and MCP entry points are **not**
written by hand: they are generated from one declarative catalog, so the three
surfaces cannot drift apart.

```text
                 operon/action_registry.py  (ACTIONS + ALIASES)
                    |            |             |
            UI  <---+            +---> CLI   operon/action_cli.py
             (HTTP routes)             `operon actions <id> ...`, aliases
                                 +---> MCP   operon/action_mcp.py
                                   one tool per action, `operon_actions` index
```

Rules:

1. The registry is the only place an action is declared. Adding a surface-specific
   wrapper, a second parameter list or a hand-written command is a defect.
2. HTTP handlers are **not** modified by the catalog; it registers what already
   exists. `operon/action_routes_generated.py` is produced from the route
   decorators and must not be edited by hand.
3. A capability with no backend route stays visible in the catalog but is marked
   `blocked` with the gap reference. Blocked actions are never faked.
4. `python -m operon.action_registry --check` is the consistency gate; it runs in
   `tests/test_action_parity.py` and should run in CI.

## 2. Files

| File | Role |
| --- | --- |
| `operon/action_registry.py` | `Action`/`Param` models, curated `ACTIONS`, `ALIASES`, route scanner, `--check` / `--list` / `--show` / `--sync-routes`, `parity_report()` |
| `operon/action_routes_generated.py` | Generated transport layer: one `Action` per HTTP route that no curated action already covers. Regenerate, never edit. |
| `operon/action_cli.py` | `operon actions` parser generated from the schema, alias rewrite, HTTP dispatch, JSON output |
| `operon/action_mcp.py` | MCP tools generated per action plus the `operon_actions` discovery tool |
| `tests/test_action_parity.py` | Four-way parity tests (UI manifest, CLI, MCP, HTTP route table) |

## 3. Action model

Each `Action` carries:

| Field | Meaning |
| --- | --- |
| `id` | `<domain>.<verb>`, e.g. `library.install`; unique, the CLI/MCP identity |
| `title`, `description` | Human text reused by `--help`, MCP tool descriptions and docs |
| `method`, `path` | The one HTTP route this action calls (`action.http`); empty when blocked |
| `legacy_paths` | Additional paths that also serve the same action (never used for dispatch) |
| `group` | Domain used for `--list --group`, MCP filtering and docs |
| `params` | Schema: `name`, `type`, `required`, `default`, `description`, `choices`, `minimum`, `maximum`, `location` (`path`/`query`/`auto`) |
| `permission` | Catalog permission (`read`, `write`, `plugins`, ...) used to derive agent scopes |
| `result`, `errors` | Documented response kind and the error codes clients must handle |
| `surfaces` | `{"ui": bool, "cli": bool, "mcp": bool}` |
| `aliases` | `((group, verb), ...)` shortcuts, declared in `ALIASES` |
| `blocked` | Non-empty gap description when no backend route exists |

`Param.location` decides transport: `path` substitutes `{name}`, `query` appends,
`auto` goes to the JSON body (a `body`/`query` object parameter is merged).

## 4. Coverage (after `--sync-routes` on 2026-12-11)

Counts move as parallel UI/backend surfaces land; `python -m operon.action_registry
--check --json` is authoritative and `--sync-routes` regenerates this layer.

* **387 actions** = 123 curated + 264 generated from route decorators.
* **440 route registrations** scanned from `src/web/**/*.py`: 431 unique
  `(file, handler, method)` pairs plus 9 legacy `/api/v1/...` aliases of those same
  handlers. Every registration is in the catalog and every catalog path exists in
  the FastAPI route table. The scanner is recursive, so a route package added under
  `src/web/<package>/` joins the catalog with no scanner edit.
* **30 groups**: remote 83, studio 46, run 40, library 20, environment 18, diagnostic 15, resource 15,
  assets 14, capsule 13, graph 13, plugin 13, workflow 12, plan 9, routes 8, workspace 8,
  publish 7, storage 7, tree 6, pool 5, update 5, examples 4, execution 4, operator 4,
  preferences 4, script 3, viewer 3, nodes 2, settings 2, browser 1, receipt 1.
* **2 blocked** (no backend route; listed in §8). `tree.remove` left this list on
  2026-12-11 when its route landed and `capsule.identity` / `capsule.library_check`
  followed when their routes landed, which is exactly the `unblock_candidates` flow.
  `tree.state` is gone entirely (2026-12-11): trees have no state, no activation and no
  current tree, so there is nothing to set.

Routes and actions are counted separately and must not be conflated:
`--sync-routes` reports `actions` (deduplicated catalog entries) **and** `routes`
(decorator registrations), and `--check --json` adds `route_handlers` and
`legacy_paths`, so `routes == route_handlers + legacy_paths` always holds.
`--check` exits `0` only when `ok` is true; any entry in `errors` exits `1`.

Parity report on the same tree: `no_ui=0`, `no_cli=0`, `no_mcp=0`, `blocked=2`.
`docs/design/UI-ACTION-MANIFEST.json` has not landed yet, so the UI baseline is
still derived from the route scan; re-run `pytest tests/test_action_parity.py -q`
and record the result here once it appears.

## 5. CLI

```text
operon actions --list                      # table of every action
operon actions --list --group library      # one domain
operon actions --describe library.install  # parameter schema as JSON
operon actions library.install --path bundle.zip --json
```

* Flags are generated from `params`; required flags are validated before any HTTP
  call (`missing_parameter`), types/choices/bounds are checked (`invalid_parameter`).
* `--json` (global, may appear anywhere) prints the response payload; failures print
  `{"error": {"code", "message", "details"}}` on stderr with exit code 2 (3 for
  `revision_conflict`, 4 for connection/session errors).
* Object/array parameters accept JSON, `-` (stdin) or `@file`.
* High-frequency shortcuts are registry-driven aliases, e.g. `operon tree list`,
  `operon studio prepare`, `operon remote list`, `operon library package`. `rewrite_aliases()` expands them to
  `operon actions <id>` **before** argparse, so a shortcut can never shadow a native
  subcommand; aliases are only declared for groups without a native command
  (`library`, `workflow`, `environment`, ... keep their established argument shapes).
* `operon tree select --slot-abi N` is a native, read-only tree verb: it selects the
  local executor tree by slot ABI/version. It has no HTTP route, so it is not an action
  and needs no catalog entry.
* Remote profile save/connect has no self-connection rejection: a profile may
  point at the local gateway, and a gateway/runtime submission to `target=self`
  executes locally without a network packet. Targets are the connected gateways
  plus the gateway itself; local clients (Studio/CLI/tree) use loopback normally,
  and trees never connect to each other directly.
* No existing command was removed or changed; `operon actions` is additive.

## 6. MCP

* One tool per action, `id` with dots replaced by underscores: `library.install` →
  `library_install`. Input schema is the registry schema (`type`, `description`,
  `enum`, `default`, `minimum`, `maximum`, `required`, `additionalProperties: false`).
  Output is structured JSON: `{"ok": true, "action": ..., "result": ...}` on success,
  `{"ok": false, "error": {"code", ...}}` on failure.
* `operon_actions(query, group, ...)` is a discovery tool over the same catalog; it
  returns ids plus schemas so a model can find an action without loading the table.
* Tools are filtered by the session's agent scopes (an action requiring `plugins`
  is not advertised to a `context`-only session). `OPERON_MCP_ACTIONS=off|curated|all`
  (default `all`) limits registration further; `register_action_tools(..., groups=[...],
  include_generated=False)` exists for narrow servers.
* Registration happens in `operon/mcp_server.py:create_server` after the native tools;
  native MCP tools are untouched.

## 7. Consistency gate and tests

`python -m operon.action_registry --check --json` reports `ok`, counts, unresolved
routes and `blocked`. `tests/test_action_parity.py` asserts:

| Test | Assertion |
| --- | --- |
| `test_ui_manifest_is_covered_when_present` | every id in `docs/design/UI-ACTION-MANIFEST.json` is in the catalog (falls back to route-derived manifest, and reports the source) |
| `test_every_http_route_is_catalogued` | every scanned route is in the catalog (path or legacy path) |
| `test_every_action_path_exists_on_the_app` | every catalog `path` exists in the built app's route table |
| `test_every_action_has_cli_and_mcp_entry` | CLI parser flag set == schema names; MCP tool set == action set |
| `test_cli_parses_catalogued_parameters` | required values round-trip; missing required raises `missing_parameter` |
| `test_mcp_schemas_match_the_catalog` | MCP input schema properties/required match the registry |
| `test_cli_aliases_are_registry_driven` | aliases exist only for catalogued actions and never shadow a native verb |
| `test_generated_layer_is_reproducible` | `operon/action_routes_generated.py` equals a fresh derivation |
| `test_check_reports_clean_parity` | `check()` is green (`no_ui`, `no_cli`, `no_mcp` empty) |
| `test_check_exit_code_is_nonzero_when_errors_exist` | `--check` exits `1` as soon as `errors` is non-empty, `0` when clean |
| `test_scanner_recurses_into_new_web_packages` | a new `src/web/<package>/*_api.py` route is scanned without touching the scanner |
| `test_every_route_module_under_src_web_is_scanned` | every module under `src/web/**` is in `_route_files()` |
| `test_route_accounting_reconciles_with_the_scanner` | `routes == route_handlers + legacy_paths`, duplicate paths counted once per handler |

Run: `python -m pytest tests/test_action_parity.py -q`. The suite builds the real
FastAPI app for the route-table assertion; set `OPERON_PARITY_SKIP_APP=1` to skip it
when `frontend/dist` or dependencies are unavailable.

Live-tree run on 2026-12-11 18:35 (after the tree-equality change and `--sync-routes`):
`--check --json` -> `ok: true, errors: 0, actions: 387, routes: 440, blocked: 2`;
`pytest tests/test_action_parity.py -q` -> **18 passed**. Earlier on the same day an
`actions: 386, routes: 436` snapshot passed too (frozen copy `/home/gavin/parity-snapshot2`
reproduced it at `actions: 385, routes: 435`), so the suite does not depend on live-tree
ordering. On a live tree shared with
parallel UI work, the same suite can fail transiently between a peer adding a route
and `--sync-routes` being re-run: re-sync, then re-run.

## 8. Blocked actions

| Action | Gap |
| --- | --- |
| `tree.install` | CLI/HTTP tree install is missing (R03) |
| `remote.install_tree` | remote install-tree does not exist (R26) |

They remain callable identities with CLI/MCP entries that fail fast with
`action_blocked`, so clients get a stable code instead of a guessed endpoint. A
blocked entry may keep its intended `method`/`path` as a plan; it is never used for
dispatch, and `--check --json` lists it under `unblock_candidates` as soon as the
backend route appears, which is the signal to drop `blocked` and resync.

## 9. Adding or changing an action

1. If the backend route already exists, do nothing: run
   `python -m operon.action_registry --sync-routes` and commit the regenerated file.
2. If the action needs curated metadata (descriptions, choices, permission, errors,
   blocked reason, alias), add one `A(...)` entry in `operon/action_registry.py`.
   Never add a second CLI/MCP definition.
3. Run `python -m operon.action_registry --check` and
   `python -m pytest tests/test_action_parity.py -q`.

If a UI action lacks a backend route, it must be declared `blocked` with the gap
reference; it then appears in `--check --json` under `blocked`, not as a fake path.

## 10. Non-goals

* The catalog does not change HTTP request handling, permissions or persistence.
* It does not replace native CLI verbs or native MCP tools; it adds a uniform
  generated layer over the same service.
* It does not define UI pages; the UI remains the functional source of truth.
