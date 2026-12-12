# Operon 0.0.0 — MCP audit

**Auditor:** audit-mcp (independent, Phase A)
**Date:** 2026-12-12
**Tree audited:** branch `release/candidate`, commit `05ede99d5` — still the 6.0.0 tree
**Contract:** `docs/design/OPERON-0.0.0-GOALS.md` (D1–D18, AC1–AC15)
**Scope:** `operon/mcp_server.py`, `operon/module_mcp.py`, `operon/action_mcp.py`, `operon/module_manifests/*`, `operon/root_cli.py`, `operon/root_loop.py`, `operon/root_modules.py`, `operon/mailbox.py`, `operon/authorization.py`, `operon/accounts.py`, `operon/bridge.py`, `operon/client.py`, `docs/design/protocols/`, `src/web/api.py`, `frontend/src/AgentPanel.tsx`
**Method:** static reading only. `python3` is unavailable in this shell (`exit 9009`), so no test was executed; conclusions are code-level and every claim carries `path:line`. Nothing under `operon/`, `tests/`, `frontend/` was modified. Items I could not verify are marked `UNVERIFIED`, never guessed.

---

## 0. Verdict

| Area | 0.0.0 requirement (D/AC) | Today | Label |
|---|---|---|---|
| Token format | `mcp-token/1`: signed, scopes, expiry (7 d), account, `root_id` (D10) | no token type at all; the literal `mcp-token` appears **nowhere** in `operon/`, `tests/` or the protocol docs | **MISSING** |
| Token verification | signature, expiry, revocation, account status, scope **on every call** (D10) | 152 tools have no token argument and no per-call check (`operon/mcp_server.py:96-1469`); the module surface takes a login session token per call (`operon/module_mcp.py:222`) | **MISSING** |
| Capability / ADMIN_ONLY | capability check after token verify (D10, D12) | capability vocabulary exists (`operon/authorization.py:41-70`) but is enforced only at root plan execution (`operon/root_loop.py:146-151`) and root CLI (`operon/root_cli.py:820-853`), never in the MCP server | **NON-CONFORMING** |
| Elevated ticket | human-signed, single-use, ≤10 min, bound to frozen plan hash, consumed at mailbox write (D10, AC10) | primitives exist (`operon/accounts.py:1105`, `:1144`) but have **zero production callers**; no MCP tool, no CLI noun, no mailbox gate | **MISSING** |
| `mcp-token issue/list/revoke` CLI | required (D10, D14) | no parser and no dispatch (`operon/root_cli.py:480-650`); `grep -rn 'mcp-token' operon/ tests/` → 0 hits | **MISSING** |
| MCP config carries only the token (no password) | D10 | config is a `command`/`args` block with argv scope flags and no credential (`frontend/src/AgentPanel.tsx:9-13`, `src/web/api.py:254`); but tools accept `password`/`passphrase` **as tool arguments** (`operon/mcp_server.py:711-713`, `:1189-1190`) | **NON-CONFORMING** |
| Catalog coverage (24 commands, §3) | every catalog command reachable as tool → token → capability → plan → receipt | 11 commands conform, 1 needs a rename, 1 must be deleted, **12 absent** (§3.3) | **MISSING** |
| Receipt surface | `receipt/1` returned to the caller (§3 chain) | no receipt tool at all; only the deprecated hidden `operon_root_command` can reach `receipt show` (`operon/mcp_server.py:1447-1469`, `operon/root_cli.py:1325`) | **MISSING** |
| Grant surface | "grants, grant errors and the grant CLI/MCP surface are removed" (D9) | still fully shipped (`operon/root_cli.py:630-643`, `operon/root_grants.py`, `operon/root_loop.py:157-200`) and reachable through MCP | **NON-CONFORMING** |

**Counts:** P0 **6** · P1 **11** · P2 **8** (25 gaps). Labels: MISSING **10**, NON-CONFORMING **14**, UNVERIFIED **1**.

The 0.0.0 MCP design is not a refactor of what exists; it is a replacement of the authorization model. Today an MCP client is authorized by **argv flags on the server process** (`--allow-run`, `--allow-plugins`, `--read-only`), which are converted into scope strings and handed to an **in-memory HTTP bridge session** (`operon/mcp_server.py:1480-1489`, `operon/bridge.py:108-130`). There is no credential bound to a human, no expiry, no revocation, no account, no `root_id`, and no capability check inside the tool surface.

---

## 1. Transport, entry point, root, and today's auth

### 1.1 Two MCP surfaces — one shipped, one dead code

| Surface | Location | Tools | Auth | Wired to `operon mcp`? |
|---|---|---|---|---|
| Static "catalog" surface | `operon/mcp_server.py` | 152 `operon_*` tools | argv scopes → HTTP bridge session | **yes** (`operon/mcp_server.py:1490-1491`) |
| Module surface | `operon/module_mcp.py` | 13 generated `<module>__<command>` tools from `operon/module_manifests/*` | login **session token passed per call** | **yes** (`operon/mcp_server.py:1491`) |
| Action/registry surface | `operon/action_mcp.py` | one tool per catalog action, capability-aware | `OPERON_MCP_KEY` / account / `OWNER_PRINCIPAL` default | **no** — only `tests/test_action_parity.py` and `tests/test_authorization.py` import it (`grep -rn 'action_mcp' operon/` → 0 hits) |

`action_mcp.py` is the shape 0.0.0 wants (per-action capability gate at `:182-185`), but it is dead code and its fallback identity is a **full admin with no credential**: `OWNER_PRINCIPAL = {"username": "local-owner", "role": "admin", "status": "active"}` (`operon/action_mcp.py:107-110`), returned whenever no key/account is supplied (`:131-132`).

### 1.2 Startup path (stdio)

1. `operon mcp [--allow-run] [--read-only] [--allow-plugins]` — parser at `operon/cli.py:632-635`; dispatch `if args.command == "mcp": from .mcp_server import serve; return serve(args)` at `operon/cli.py:813-815`.
2. `serve(args)` — `operon/mcp_server.py:1477-1495`: `require_installation()` (`:1478`), `require_mcp_sdk()` (SDK pinned `mcp>=1.20,<2` in `operon/mcp_compat.py`, so no FastMCP middleware/lifespan hooks), then builds the scope list from argv (`:1480-1486`), resolves the profile (`:1487`), creates the HTTP `Client(..., scopes=scopes, auto_start=True)` named `"MCP agent"` (`:1488-1489`), builds the FastMCP server (`:1490`), registers module tools (`:1491`), `server.run(transport="stdio")` (`:1493`).
3. **Transport is stdio only.** There is no HTTP/SSE MCP listener, no per-connection identity, and no way to attribute a call to a human.

### 1.3 Root: two different roots

* **Installation root** = `Path(__file__).resolve().parents[1]` (`operon/mcp_server.py:10-12`). It is only a stale-code guard: `require_installation()` exits unless `<root>/operon/managed_pool.py` exists (`:15-28`).
* **Data/root for module tools** = `module_mcp.default_root()` (`operon/module_mcp.py:422-426`): `OPERON_ROOT` env else `DEFAULT_ROOT` (`~/.operon`). `register_module_tools(server, module_mcp.default_root())` (`operon/mcp_server.py:1491`).
* The server **never creates** a root and **never derives one from a token**. The HTTP side gets its data dir from `resolve_profile(...)` (`operon/mcp_server.py:1487`, `operon/client.py:60-100`). A 0.0.0 token's `root_id` therefore has nothing to bind to today.

### 1.4 The four auth paths that exist today

| # | Applies to | Mechanism | Evidence |
|---|---|---|---|
| A | all 152 static tools | argv → `Client.scopes` → `POST /api/agent/connect` → in-memory connection record with `scopes`; each HTTP call checks `capability in value["scopes"]` | `operon/mcp_server.py:1480-1489`; `operon/client.py:86`, `:140-161`; `operon/bridge.py:108-130`, `:84` |
| B | 13 module tools | `token` argument = **login session token** (`operon login`), verified against `RootApp.accounts.verify(token)` on every call | `operon/module_mcp.py:32`, `:102-108`, `:222-224` |
| C | `operon_root_command` | same session token, appended as `--token` to a nested `root_cli.main` run | `operon/mcp_server.py:1447-1469` |
| D | `action_mcp` tools (dead) | `OPERON_MCP_KEY` → `verify_mcp_key`; else account; else `OWNER_PRINCIPAL` admin | `operon/action_mcp.py:113-141` |

Path A is the whole authorization story for the shipped surface. The scopes themselves are constrained by the profile and can never be widened by the agent: `DEFAULT_AGENT_SCOPES = ("context", "edit")` and `profile_agent_scopes()` returns only `DEFAULT ∪ (configured ∩ AGENT_SCOPES)` (`operon/bridge.py:24-48`). That is a **transport-level** guard, not a per-tool one: nothing in `mcp_server.py` distinguishes a read tool from `write_text`, `library_install` or `updates_apply` — all 152 are always registered (`operon/mcp_server.py:1490`), and the only brake is whether the bridge rejects the HTTP verb.

### 1.5 Capability checks today

| Where | Check | Evidence |
|---|---|---|
| Root plan execution | `plan_capability(plan_type, module, kind)` → `require_admin(record, capability)` | `operon/root_loop.py:146-151` |
| Root CLI | `cli_capability(command, subcommand)` → session must be admin | `operon/root_cli.py:820-853` |
| Registry actions (REST) | `action_capability(action.id)` → admin | `operon/action_registry.py` (via `operon/root_cli.py:1890-1900`) |
| Registry actions (MCP, dead) | `is_admin(principal)` before perform | `operon/action_mcp.py:178-189` |
| **MCP server (shipped)** | **nothing** | `grep -n 'require_admin\|plan_capability\|is_admin' operon/mcp_server.py` → 0 hits |
| **Mailbox write** | **nothing** — `Mailbox.submit` accepts any envelope | `operon/mailbox.py:286-341`; `operon/root_cli.py:1151-1195` has no capability or ticket check |

`authorization.py` is a 6.0.0 admin/non-admin model, not D10: two roles (`ROLES = ("admin", "user")`, `operon/accounts.py:70`), no scopes, and `ADMIN_ONLY` (`operon/authorization.py:41-70`) contains no `mcp-token.*`, `graph.*`, `capsule.*`, `env.*`, `run.*`, `slot.build` or `library.build` capability.

---

## 2. Current MCP server inventory

### 2.1 Convention for every row below

For all 152 static tools the definition follows one pattern, so the two required citations collapse:

```python
@server.tool()                     # <-- input-schema source AND handler citation line D
def operon_name(...) -> dict:      # <-- handler definition, line D+1
```

* **schema source** = line **D** (FastMCP derives the JSON schema from the annotated signature at that decorator; there is no separate schema file).
* **handler** = the `def` on line **D+1** — a thin proxy that calls the local HTTP `Client` and returns its JSON. No tool body contains a token check, a capability check or a mailbox write.
* **auth path** = **A** (bridge scope) for every row, unless the row says otherwise. Path B applies only to §2.3 tools.
* **class** — `Q` = query (reads state, returns data, writes nothing durable); `I` = invocation (submits work, mutates a graph/library/service, or writes a file). `†` = the handler's durable side effect is **UNVERIFIED** because I did not read the bridge endpoint it calls.
* `⚠` = high-impact invocation listed again in §2.4.

### 2.2 The 152 static tools (`operon/mcp_server.py`)

| # | tool | D | class |
|---|---|---|---|
| 1 | `operon_guide` | 96 | Q |
| 2 | `operon_sessions` | 104 | Q |
| 3 | `operon_context` | 112 | Q |
| 4 | `operon_catalog` | 117 | Q |
| 5 | `operon_operator_search` | 122 | Q |
| 6 | `operon_operator_describe` | 129 | Q |
| 7 | `operon_workflows` | 145 | Q |
| 8 | `operon_workflow_save` | 159 | I |
| 9 | `operon_plan_compile` | 164 | Q† |
| 10 | `operon_plan_submit` | 173 | I |
| 11 | `operon_plan_status` | 182 | Q |
| 12 | `operon_plan_events` | 187 | Q |
| 13 | `operon_plan_attempts` | 193 | Q |
| 14 | `operon_plan_artifacts` | 199 | Q |
| 15 | `operon_plan_logs` | 205 | Q |
| 16 | `operon_plan_cancel` | 212 | I |
| 17 | `operon_plan_export` | 217 | I |
| 18 | `operon_plan_export_status` | 227 | Q |
| 19 | `operon_plan_export_cancel` | 235 | I |
| 20 | `operon_workflow_prepare` | 240 | Q† |
| 21 | `operon_workflow_check_environment` | 256 | Q |
| 22 | `operon_workflow_prepare_environment` | 265 | I |
| 23 | `operon_environments` | 275 | Q |
| 24 | `operon_environments_prepare` | 290 | I |
| 25 | `operon_environments_cancel` | 310 | I |
| 26 | `operon_environment_retry` | 321 | I |
| 27 | `operon_environment_repair` | 329 | I |
| 28 | `operon_environment_log` | 340 | Q |
| 29 | `operon_environment_dependency_install` | 353 | I |
| 30 | `operon_browse` | 368 | Q |
| 31 | `operon_submit` | 400 | I |
| 32 | `operon_submit_many` | 419 | I |
| 33 | `operon_jobs_many` | 452 | Q |
| 34 | `operon_jobs` | 474 | Q |
| 35 | `operon_logs` | 489 | Q |
| 36 | `operon_artifacts` | 494 | Q |
| 37 | `operon_artifact_table` | 502 | Q |
| 38 | `operon_result_files` | 508 | Q |
| 39 | `operon_plan_artifact_files` | 516 | Q |
| 40 | `operon_plan_artifact_preview` | 522 | Q |
| 41 | `operon_download_plan_artifact` | 529 | I |
| 42 | `operon_download_result` | 535 | I |
| 43 | `operon_download_results` | 543 | I |
| 44 | `operon_download_artifact` | 565 | I |
| 45 | `operon_download_report` | 575 | I |
| 46 | `operon_viewer` | 581 | Q |
| 47 | `operon_task` | 593 | Q† |
| 48 | `operon_write_text` ⚠ | 601 | I |
| 49 | `operon_write_binary` ⚠ | 609 | I |
| 50 | `operon_upload_file` ⚠ | 619 | I |
| 51 | `operon_job_figure` | 630 | I |
| 52 | `operon_updates_check` | 645 | Q |
| 53 | `operon_updates_download` | 657 | I |
| 54 | `operon_updates_state` | 667 | Q |
| 55 | `operon_updates_apply` ⚠ | 675 | I |
| 56 | `operon_remote_status` | 697 | Q |
| 57 | `operon_remote_ensure` | 706 | I |
| 58 | `operon_remote_install` ⚠ | 711 | I |
| 59 | `operon_remote_install_status` | 727 | Q |
| 60 | `operon_remote_library_plan` | 732 | Q† |
| 61 | `operon_remote_library_sync` | 742 | I |
| 62 | `operon_remote_library_status` | 751 | Q |
| 63 | `operon_pool_status` | 756 | Q |
| 64 | `operon_pool_stop` | 766 | I |
| 65 | `operon_remote_pool_stop` | 771 | I |
| 66 | `operon_validate` | 777 | Q |
| 67 | `operon_graph` | 790 | Q |
| 68 | `operon_open` | 795 | I |
| 69 | `operon_apply` | 802 | I |
| 70 | `operon_set_execution` | 814 | I |
| 71 | `operon_status` | 828 | Q |
| 72 | `operon_undo` | 838 | I |
| 73 | `operon_events` | 849 | Q |
| 74 | `operon_transaction_diff` | 858 | Q |
| 75 | `operon_run` | 867 | I |
| 76 | `operon_job` | 873 | Q |
| 77 | `operon_cancel` | 913 | I |
| 78 | `operon_plugin_install` ⚠ | 924 | I |
| 79 | `operon_nodes` | 929 | Q |
| 80 | `operon_resources` | 943 | Q |
| 81 | `operon_resource_download` | 958 | I |
| 82 | `operon_resource_link` | 980 | I |
| 83 | `operon_resource_unlink` | 1000 | I |
| 84 | `operon_resource_cancel` | 1016 | I |
| 85 | `operon_resource_log` | 1027 | Q |
| 86 | `operon_library_install` ⚠ | 1040 | I |
| 87 | `operon_library_list` | 1055 | Q |
| 88 | `operon_library_remove` ⚠ | 1060 | I |
| 89 | `operon_routes_import` ⚠ | 1068 | I |
| 90 | `operon_capabilities` | 1073 | Q |
| 91 | `operon_service_status` | 1078 | Q |
| 92 | `operon_service_stop` ⚠ | 1083 | I |
| 93 | `operon_engine_status` | 1088 | Q |
| 94 | `operon_engine_events` | 1093 | Q |
| 95 | `operon_environment_status` | 1099 | Q |
| 96 | `operon_resource_limits` | 1104 | Q |
| 97 | `operon_job_parameters` | 1109 | Q |
| 98 | `operon_viewers` | 1114 | Q |
| 99 | `operon_viewer_configure` | 1119 | I |
| 100 | `operon_viewer_default` | 1125 | I |
| 101 | `operon_viewer_prepare` | 1130 | I |
| 102 | `operon_storage_roots` | 1136 | Q |
| 103 | `operon_storage_browse` | 1141 | Q |
| 104 | `operon_storage_stat` | 1152 | Q |
| 105 | `operon_storage_preview` | 1158 | Q |
| 106 | `operon_storage_close` | 1169 | I |
| 107 | `operon_storage_status` | 1174 | Q |
| 108 | `operon_plugins` | 1179 | Q |
| 109 | `operon_remote_save` | 1184 | I |
| 110 | `operon_remote_connect` ⚠ | 1189 | I |
| 111 | `operon_remote_trust` | 1198 | I |
| 112 | `operon_canvas_prepare` | 1204 | I |
| 113 | `operon_canvas_status` | 1210 | Q |
| 114 | `operon_canvas_cancel` | 1215 | I |
| 115 | `operon_canvas_execute` | 1220 | I |
| 116 | `operon_canvas_history` | 1228 | Q |
| 117 | `operon_canvas_outcome` | 1233 | Q |
| 118 | `operon_preferences` | 1239 | Q |
| 119 | `operon_preferences_save` | 1248 | I |
| 120 | `operon_workspace` | 1257 | Q |
| 121 | `operon_workspace_save` | 1262 | I |
| 122 | `operon_version` | 1267 | Q |
| 123 | `operon_routes` | 1272 | Q |
| 124 | `operon_routes_register` | 1277 | I |
| 125 | `operon_library_state` | 1282 | Q |
| 126 | `operon_library_manage` | 1287 | I |
| 127 | `operon_route_collections` | 1292 | Q |
| 128 | `operon_route_collection_remove` | 1297 | I |
| 129 | `operon_routes_import_archive` | 1302 | I |
| 130 | `operon_workflow_import` | 1308 | I |
| 131 | `operon_workflow_export` | 1314 | I |
| 132 | `operon_contracts` | 1320 | Q |
| 133 | `operon_graph_export` | 1325 | I |
| 134 | `operon_graph_import` | 1330 | I |
| 135 | `operon_execution_plan` | 1335 | Q |
| 136 | `operon_execution_resources` | 1340 | Q |
| 137 | `operon_plugins_refresh` | 1345 | I |
| 138 | `operon_plugins_dependencies` | 1350 | Q† |
| 139 | `operon_plugins_remove` ⚠ | 1355 | I |
| 140 | `operon_plugins_manage` | 1360 | I |
| 141 | `operon_script_inspect` | 1365 | Q |
| 142 | `operon_script_extract` | 1370 | I |
| 143 | `operon_script_publish` | 1375 | I |
| 144 | `operon_operator_source` | 1382 | Q |
| 145 | `operon_job_export` | 1387 | I |
| 146 | `operon_remote_refresh` | 1392 | I |
| 147 | `operon_remote_disconnect` | 1397 | I |
| 148 | `operon_remote_remove` | 1402 | I |
| 149 | `operon_remote_source` | 1407 | I |
| 150 | `operon_remote_library_check` | 1417 | Q |
| 151 | `operon_remote_library_install` | 1422 | I |
| 152 | `operon_root_command` ⚠ | 1447 | I |

**76 query / 76 invocation** (counted from the table; the four `†` rows are provisional). Every tool's signature is the schema — there is no manifest behind it, so there is nothing in the 0.0.0 sense to validate against and no `capability` field to read.

### 2.3 The 13 module tools (manifest-driven)

Naming rule: `tool_name(module, command)` = `"%s__%s"` lowercased, non-`[a-z0-9_]` collapsed to `_` (`operon/module_mcp.py:63-65`). Tools are generated per command at `operon/module_mcp.py:164` and registered at `:405-431`. Each tool's handler calls `call_module_command`, which submits a `plan/1` envelope and returns only the plan id (`operon/module_mcp.py:229-266`).

| tool | manifest command | schema source | auth | class |
|---|---|---|---|---|
| `asset__status` | `status` (`operon/module_manifests/asset/1/module.json:7`) | manifest JSON → `input_schema` (`operon/module_mcp.py:85-108`) | B | I |
| `capsule__build` | `build` (`operon/module_manifests/capsule/1/module.json:7`) | same | B | I |
| `env__status` | `status` (`operon/module_manifests/env/1/module.json:7`) | same | B | I |
| `graph__save` | `save` (`operon/module_manifests/graph/1/module.json:7`) | same | B | I |
| `graph__delete` | `delete` (same file) | same | B | I |
| `library_installer__install` | `install` (`operon/module_manifests/library-installer/1/module.json:7`) | same | B | I |
| `library_installer__uninstall` | `uninstall` (same file) | same | B | I |
| `run__run` | `run` (`operon/module_manifests/run/1/module.json:7`) | same | B | I |
| `run__remote` | `remote` (same file) | same | B | I |
| `run__resume` | `resume` (same file) | same | B | I |
| `slot_installer__install` | `install` (`operon/module_manifests/slot-installer/1/module.json:7`) | same | B | I |
| `slot_installer__uninstall` | `uninstall` (same file) | same | B | I |
| `slot_pack__pack` | `pack` (`operon/module_manifests/slot-pack/1/module.json:7`) | same | B | I |

`slot-run` contributes **zero** tools: `operon/module_manifests/slot-run/1/module.json:7` is `"commands": []`.

Every module tool is classified `I` because its transport is a mailbox write — it is the only MCP surface in the tree that goes through `plan/1`, which is exactly why it is the right template for 0.0.0. It is also the surface with the weakest credential (a session token in a tool argument, path B).

### 2.4 High-impact invocations that bypass the mailbox (13)

These mutate files, code, the service, or the host and are *not* plans: no `plan/1`, no `receipt/1`, no capability, no ticket.

| tool | D | effect |
|---|---|---|
| `operon_write_text` | 601 | writes arbitrary text to a caller-chosen path |
| `operon_write_binary` | 609 | writes arbitrary bytes (`content_base64`) |
| `operon_upload_file` | 619 | copies a host path into the data root |
| `operon_updates_apply` | 675 | installs an application update |
| `operon_remote_install` | 711 | installs a remote app; takes `password`/`passphrase` as args (`:711-713`) |
| `operon_plugin_install` | 924 | installs a plugin wheel |
| `operon_library_install` | 1040 | installs a library into `<data>/libraries` |
| `operon_library_remove` | 1060 | removes a library |
| `operon_routes_import` | 1068 | imports operator routes into the library |
| `operon_service_stop` | 1083 | stops the local service |
| `operon_remote_connect` | 1189 | connects a remote profile with `password`/`passphrase` args |
| `operon_plugins_remove` | 1355 | removes a plugin |
| `operon_root_command` | 1447 | runs **any** root CLI argv in-process (see §5.2) |

---

## 3. The 0.0.0 chain, per catalog command

### 3.1 The chain, in general form

```
MCP tool  ->  mcp-token/1 verify (signature, expiry, revoked, account active, scope, root_id)
          ->  capability check (ADMIN_ONLY?)
          ->  [elevated ticket if the command is dangerous]
          ->  module describe (schema from module/1 manifest)
          ->  mailbox.put (plan/1, frozen payload + sha256)
          ->  root handler (root_modules.handle)
          ->  receipt/1 back to the caller
```

Today's mapping onto that chain:

| Chain step | 0.0.0 | Today | Evidence |
|---|---|---|---|
| tool | generated from manifest command | 13 generated (module) + 152 static | §2.2, §2.3 |
| token verify | signed, 5 checks | **absent**; path A is an in-memory bridge session, path B a login session | `operon/bridge.py:84`; `operon/module_mcp.py:222` |
| capability | plan-scoped | present but only at root execution, after the mailbox write | `operon/root_loop.py:146-151` |
| elevated | at mailbox write | **absent** | `operon/mailbox.py:286-341` |
| describe | `module describe` / manifest schema | module tools embed the manifest schema; static tools have no manifest | `operon/module_mcp.py:85-108`; `operon/root_cli.py:538` |
| mailbox.put | gate + freeze | `Mailbox.submit`, hash computed but nothing gates it | `operon/mailbox.py:306`, `:286` |
| handler | `root_modules.handle` | same | `operon/root_modules.py:905`; registry `:885-901` |
| receipt | returned to caller | written by the loop, **never exposed over MCP** | `operon/root_loop.py:6-7`; `operon/root_cli.py:1297-1370` |

### 3.2 Per-command closure table (24 commands, §3 catalog)

`handler` cites the `_HANDLERS` registry entry (`operon/root_modules.py:885-901`); verified individual lines: `graph save :894`, `graph delete :895`, `graph list :896`, `run run :898`, `run resume :899`, `slot-pack pack :901`.

| # | module / command | MCP tool today | capability (0.0.0) | elevated? | plan_type (0.0.0) | handler today | status |
|---|---|---|---|---|---|---|---|
| 1 | graph / save | `graph__save` | `graph.save` | no | `graph` | `_graph_save` | **PRESENT** (no token, no cap) |
| 2 | graph / delete | `graph__delete` | `graph.delete` | no | `graph-delete` | `_graph_delete` | **PRESENT** (no token, no cap) |
| 3 | graph / list | — | `graph.list` | no | `graph-list` (**new**) | `_graph_list` exists | **MISSING** tool only |
| 4 | capsule / build | `capsule__build` | `capsule.build` | no | `capsule-build` | `_capsule_build` | **PRESENT** |
| 5 | capsule / import | — | `capsule.import` | no | `capsule-import` (in `PLAN_TYPES`) | none | **MISSING** |
| 6 | capsule / verify | — | `capsule.verify` | no | `capsule-verify` (**new**) | none | **MISSING** |
| 7 | asset / status | `asset__status` | `asset.status` | no | `asset-query` | `_asset_status` | **PRESENT** |
| 8 | asset / list | — | `asset.list` | no | `asset-query` | `_asset_list` exists | **MISSING** tool only |
| 9 | asset / resolve | — | `asset.resolve` | no | `asset-resolve` (**new**) | none | **MISSING** |
| 10 | env / status | `env__status` | `env.status` | no | `env-status` | `_env_status` | **PRESENT** |
| 11 | env / lock | — | `env.lock` | no | `env-lock` (**new**) | none | **MISSING** |
| 12 | slot-installer / install | `slot_installer__install` | `slot.install` (ADMIN) | **yes** | `slot-install` | `_slot_install` | **PRESENT** (no ticket) |
| 13 | slot-installer / uninstall | `slot_installer__uninstall` | `slot.remove` (ADMIN) | **yes** | `slot-uninstall` | `_slot_uninstall` | **PRESENT** (no ticket) |
| 14 | slot-installer / list | — | `slot.list` | no | `slot-list` (**new**) | none | **MISSING** |
| 15 | slot-build / build | — | `slot.build` | no | `slot-build` (in `PLAN_TYPES`) | none | **MISSING** (module absent) |
| 16 | slot-build / pack | `slot_pack__pack` | `slot.build` | no | `slot-pack` → rename `slot-build` | `_slot_pack` | **NON-CONFORMING** (wrong module name) |
| 17 | slot-run / serve | — | `slot.run` | no | `slot-run` (**new**) | `NOT_IMPLEMENTED` | **MISSING** (blocked, §3.3) |
| 18 | library-installer / install | `library_installer__install` | `library.install` (ADMIN) | **yes** | `library-install` | `_library_install` | **PRESENT** (no ticket) |
| 19 | library-installer / uninstall | `library_installer__uninstall` | `library.remove` (ADMIN) | **yes** | `library-uninstall` | `_library_uninstall` | **PRESENT** (no ticket) |
| 20 | library-installer / list | — | `library.list` | no | `library-list` (**new**) | none | **MISSING** |
| 21 | library-build / build | — | `library.build` | no | `library-build` (in `PLAN_TYPES`) | `run_external` only | **MISSING** (module absent) |
| 22 | run / run | `run__run` | `run.execute` | no | `run` | `_run` | **PRESENT** (no cap) |
| 23 | run / resume | `run__resume` | `run.execute` | no | `run-resume` | `_run_resume` | **PRESENT** (no cap) |
| 24 | run / cancel | — | `run.cancel` | no | `run-cancel` (**new**) | none | **MISSING** |

Totals: **11 conforming, 12 missing, 1 to rename, plus 1 extra to delete** (`run__remote`, row below).

`PLAN_TYPES` already declares `slot-build`, `library-build`, `capsule-import` and `slot-pack` (`operon/mailbox.py:31-53`) — i.e. the mailbox vocabulary is *ahead* of the manifests, while the manifests are ahead of the MCP tools for `asset/list` and `graph/list` (handlers exist at `operon/root_modules.py:891-896` but no manifest command exposes them). Three different sources of truth, exactly what D13 forbids.

**Removed surface (D6, D9):**

| item | why | evidence |
|---|---|---|
| `run__remote` / `remote` command | `run-remote` folds into `run --target remote:<profile>` | `operon/module_manifests/run/1/module.json:7`; plan type `run-remote` `operon/mailbox.py:41`; `_KIND_BY_PLAN_TYPE["run-remote"]="run"` `operon/root_modules.py:162` |
| `grant add` / `grant list` / `grant revoke` (MCP-reachable) | D9: grants removed, no grant gate, no grant errors | `operon/root_cli.py:630-643`; `operon/root_grants.py` (380 lines); `operon/root_loop.py:157-200`; advertised in `operon/mcp_server.py:1447` |
| `slot-pack` as a module name | §3 note: `slot-pack` folds into `slot-build` | `operon/module_manifests/slot-pack/1/module.json`; `operon/root_modules.py:901` |

### 3.3 Coverage of the five installer/build modules (asked explicitly)

| module | 0.0.0 commands | today | verdict |
|---|---|---|---|
| **slot-installer** | install, uninstall, list | manifest has install + uninstall; both tools generated; both handlers wired; `list` absent | **1/3 MISSING** — `list` missing; install/uninstall lack ticket |
| **slot-build** | build, pack | no `slot-build` module; predecessor `slot-pack` ships `pack` only, plan kind `slot-pack` | **MISSING** — `build` absent, `pack` under the wrong module name |
| **slot-run** | serve | module exists with `"commands": []`; the module is in `NOT_IMPLEMENTED = frozenset({"slot-run"})` (`operon/root_modules.py:54`), so any plan fails `not_implemented … not implemented in 6.0.0` (`operon/root_modules.py:929-934`) | **MISSING / blocked** — no tool, no handler, no interpreter entry |
| **library-installer** | install, uninstall, list | install + uninstall present and wired; `list` absent | **2/3 MISSING** — `list` missing; install/uninstall lack ticket |
| **library-build** | build | no module, no manifest, no tool; `library-build` is a known plan type (`operon/mailbox.py:35`) and unknown modules fall through to `run_external` (`operon/root_modules.py:918-926`) so an *externally installed* module could answer, but nothing in-tree generates the tool | **MISSING** |

---

## 4. Token design check (D10 / AC8 / AC10)

### 4.1 What exists — primitives only, all unwired

| primitive | line | what it does | production callers |
|---|---|---|---|
| `issue_mcp_key(username, ttl_days=7)` | `operon/accounts.py:1025-1058` | `mcp.<key_id>.<random>`; stores **SHA-256 only**; returns `{key, key_id, expires_at}` | **none** (`grep -rn 'issue_mcp_key' operon/` → definition only) |
| `verify_mcp_key(key)` | `operon/accounts.py:1061-1087` | revoked → `invalid_mcp_key` (`:1070-1072`); expired → `invalid_mcp_key` (`:1077-1078`); digest compare (`:1080-1082`); account must be active (`:1084-1086`); returns `_public(account)` — **no scopes, no root_id** (`:1087`) | `operon/action_mcp.py:138` only (dead surface) |
| `revoke_mcp_key(key_id)` | `operon/accounts.py:1089-1103` | sets `revoked`, audit `mcp-key-revoke` | none exposed; account-level revoke on disable/delete/password reset `:736`, `:761`, `:792` |
| `issue_elevated(username, purpose=None)` | `operon/accounts.py:1105-1143` | `elv.<id>.<random>`, single-use, purpose-bound, "at most ten minutes" (`:1109`) | **none** |
| `consume_elevated(token, purpose)` | `operon/accounts.py:1144-1185` | replay → `elevated_used` (`:1161-1162`); expired → `elevated_expired` (`:1168-1169`); purpose mismatch → `elevated_purpose_mismatch` (`:1172-1175`); marks `used_at` | **none** |
| revocation on lifecycle change | `operon/accounts.py:547-560` | `_revoke_mcp_keys` on disable/delete/reset-password | internal |

So the *cryptographic* half of D10 is 60 % built and 0 % connected. The missing half is exactly the 0.0.0-specific part:

* **no signature** — tokens are random strings with a digest row, not signed claims; there is no offline verification, no public key, no `mcp-token/1` envelope;
* **no scopes** — `ROLES = ("admin", "user")` (`operon/accounts.py:70`); a key grants whatever role the account has;
* **no `root_id`** — the record has `key_id/sub/sha256/created_at/expires_at/revoked` (`operon/accounts.py:1044-1052`);
* **no plan-hash binding** for elevated — `purpose` is a free string (`operon/accounts.py:1105-1119`), never compared to `mailbox.py:306`'s payload digest;
* **no CLI noun** — `operon/root_cli.py:480-650` has no `mcp-token` subparser (`grep -rn 'mcp-token' operon/ tests/` → **0 hits**);
* **no MCP tool** — an agent cannot issue, list or revoke its own token, correctly, but there is also no human surface other than the account password flow.

### 4.2 Where they must hook in (exact seams)

| hook | file:line today | required change |
|---|---|---|
| **server entry** | `operon/mcp_server.py:1477-1495` (`serve`) | take `--token`/`OPERON_MCP_TOKEN`; verify `mcp-token/1` **before** `create_server(client)`; bind `root_id` and use it instead of `module_mcp.default_root()`/`resolve_profile()` (`:1487`, `:1491`); derive `client.scopes` from the token, not `args.allow_run/allow_plugins/read_only` (`:1480-1486`) |
| **per-tool dispatch** | `operon/mcp_server.py:96-1469` (152 direct `@server.tool()` functions) and `operon/module_mcp.py:164-186` (generated closure) | an SDK pin change is required (`operon/mcp_compat.py`: `mcp>=1.20,<2` has no middleware); the cheapest correct seam is a `guard(tool_name, capability)` decorator applied in the registration loop, mirroring the dead `operon/action_mcp.py:178-189` (`capability` → `is_admin` → deny+audit) but with token scopes and `plan_capability` |
| **capability vocabulary** | `operon/authorization.py:41-70` (`ADMIN_ONLY`), `:88-119` (`_PLAN_TYPE_CAPABILITIES`), `:122-146` (`_PLAN_MODULE_CAPABILITIES`) | add `mcp-token.issue/list/revoke`, `graph.*`, `capsule.*`, `env.*`, `run.*`, `asset.status/list/resolve`, `slot.build`, `library.build`; make `slot.install/slot.remove/library.install/library.remove` return "needs elevated ticket" |
| **mailbox write gate** | `operon/root_cli.py:1151-1195` (`cmd_mailbox_put`) and `operon/mailbox.py:286-341` (`Mailbox.submit`, digest at `:306`) | verify token, resolve capability, and for dangerous plan types **consume** an elevated ticket whose bound hash equals `payload_sha256` before the envelope is written; today neither function checks anything |
| **execution-time re-check** | `operon/root_loop.py:120-155` (`_check_*`) | replace `require_admin(record, capability)` with `token scopes ⊇ capability`; the account record alone is not the 0.0.0 subject |
| **orchestrator handler** | `operon/root_modules.py:905-960` (`handle`) | unchanged in shape; it already returns `failure(...)` receipts, which is the `receipt/1` source the MCP surface must return |
| **grant removal** | `operon/root_cli.py:630-643`; `operon/root_grants.py`; `operon/root_loop.py:157-200`; `operon/mcp_server.py:1447` | delete all four; then `GrantsError`/`grant_required` disappear with the mechanism (D9) |

### 4.3 AC8 / AC10 coverage

| AC clause | covered today? | evidence |
|---|---|---|
| issue with scopes, 7-day default | primitives only (7-day default `operon/accounts.py:82`, **no scopes**) | `tests/test_accounts.py:257-304` covers issue/verify/expire at the store level |
| call succeeds with token | **no** | no MCP call path verifies a token |
| revoke → rejected | **no** end-to-end | `operon/accounts.py:1089-1103`; tested at store level only |
| out-of-scope → forbidden | **no** | no scope on any token |
| elevated without ticket → rejected | **no** | mailbox accepts everything |
| ticket replay → rejected | **no** end-to-end | `operon/accounts.py:1161-1162` (store level, `tests/test_accounts.py`) |
| agent token alone cannot do dangerous ops | **no** — the shipped config uses `--allow-run` and the server has no identity | `frontend/src/AgentPanel.tsx:9-13`; `src/web/api.py:254` |

---

## 5. Risk and gap findings

### 5.1 Identity: the MCP agent *is* the local owner

`serve()` builds scopes from argv and creates `Client(..., name="MCP agent", auto_start=True)` (`operon/mcp_server.py:1480-1489`). The bridge then hands out a bearer token over loopback (`operon/bridge.py:108-130`) and enforces only the scope string (`:84`). Consequently:

* there is no human, account, or `root_id` in any MCP audit record;
* `--allow-run` puts `run` in scope for the **same** connection that can call `write_text`/`library_install`; the "read-only" mode is a launch flag a client operator must remember (`operon/cli.py:634`), not a property of the credential;
* the config copied by the Web UI explicitly enables it: `{"mcpServers": {"operon": {"command": "operon", "args": ["mcp", "--allow-run"]}}}` (`frontend/src/AgentPanel.tsx:9-13`), and the server-side spawn uses the same flag (`src/web/api.py:254`). The UI's own note tells the user to strip `--allow-run` and add `--read-only` by hand (`frontend/src/AgentPanel.tsx:30`).

### 5.2 `operon_root_command` is an arbitrary-CLI escape hatch inside the MCP surface

`operon_root_command(args, token="")` is hidden from the tool list but callable by any client that knows the name; it imports and runs `root_cli.main` **in-process with its own stdout/stderr**, trimmed to 20 000 chars (`operon/mcp_server.py:1447-1469`). It reaches every root CLI noun, including `account create`, `account reset`, `root update`, `remote add`, and `grant add` — none of which the 0.0.0 MCP surface is supposed to expose (`operon/root_cli.py:503-643`). Its `token` parameter is a session token, i.e. the same path B credential, with no scope check.

### 5.3 No read-only guarantee for an "agent" role

0.0.0 D10/D12 needs a token whose scopes make writes impossible. Today:

* the *server* registers all 152 tools unconditionally (`operon/mcp_server.py:1490`);
* `--read-only` merely omits `"edit"` from the scope list (`:1481-1483`), so read tools still work but so does anything the bridge classifies under `context` — and nothing prevents a client from launching another server without the flag, since the flag is chosen by the party being constrained;
* the profile guard (`operon/bridge.py:27-48`) bounds *agent-requested* scopes, but the **server itself** is the one requesting them, and it asks for exactly what argv says.

There is no "agent" role in `operon/accounts.py:70` at all — only `admin`/`user`. D12's read-only agent is unrepresentable.

### 5.4 No per-`root_id` attribution

Mailbox envelopes carry an `origin` built by the caller: remote channel adds `root_id` (`operon/root_cli.py:1180-1193`); the **local** branch (`:1195`) and the MCP module path (`origin_extra={"client": "operon-module-mcp"}`, `operon/module_mcp.py:245-253`) do not. The static 152 tools never write a mailbox envelope at all, so their calls are attributed only by the bridge connection name `"MCP agent"` (`operon/mcp_server.py:1489`). D9's "audit records the caller's root_id" is unimplementable without the token's `root_id`.

### 5.5 Schema drift between manifests and MCP schemas

Three sources of truth, all live:

1. **manifest** `operon/module_manifests/<id>/1/module.json` — 13 commands;
2. **root handler registry** `operon/root_modules.py:885-901` — 14 entries, including `asset/list` and `graph/list` that no manifest exposes;
3. **hand-written static tools** `operon/mcp_server.py` — 152 names with no manifest at all.

The MCP layer also mutates the manifest schema on the way out: `token` is injected into the generated JSON schema after the manifest is read (`operon/module_mcp.py:85-108`) and the tool functions are built with `exec(compile(...))` (`:360-389`), so FastMCP never sees a declared schema — a D13 violation that cannot be caught by "compare manifest to tool schema" tests because there is no tool schema to compare.

### 5.6 6.0.0 remnants in the MCP surface

| remnant | evidence |
|---|---|
| `slot-run` declared but `not_implemented` with a 6.0.0 message | `operon/root_modules.py:54`, `:929-934` |
| `slot-pack` module + `slot-pack` plan kind | `operon/module_manifests/slot-pack/1/module.json`; `operon/mailbox.py:51`; `operon/root_modules.py:901` |
| `run-remote` plan kind and tool | `operon/module_manifests/run/1/module.json:7`; `operon/mailbox.py:41` |
| grant noun + grant gate + grant errors | `operon/root_cli.py:630-643`; `operon/root_grants.py`; `operon/root_loop.py:157-200` |
| deprecated hidden `operon_root_command` | `operon/mcp_server.py:1447-1469` |
| SDK pin `mcp>=1.20,<2` (blocks middleware) | `operon/mcp_compat.py` |
| 152-tool 6.0.0 surface with no design counterpart in §3 | `operon/mcp_server.py:96-1447` |

---

## 6. Gap table

| id | severity | label | item | evidence | fix |
|---|---|---|---|---|---|
| M-01 | **P0** | MISSING | `mcp-token/1` does not exist: no token format, no CLI noun, nothing verifies a signed token on an MCP call (D10, AC8) | `grep -rn 'mcp-token' operon/ tests/` → 0 hits; `operon/root_cli.py:480-650` has no parser; `operon/mcp_server.py:96-1469` has no `token` parameter | Add `mcp-token` noun (`issue/list/revoke`), a signed envelope carrying `sub/scopes/exp/root_id/jti`, and a `verify()` used by the server before dispatch |
| M-02 | **P0** | MISSING | The MCP server performs no capability check: 152 tools, zero uses of `require_admin`/`plan_capability`; `ADMIN_ONLY` is never consulted on the MCP path | `grep -n 'require_admin\|plan_capability\|is_admin' operon/mcp_server.py` → 0; `operon/authorization.py:41-70` | Wrap registration with a `guard(tool, capability)`; make every catalog command declare a capability in its manifest |
| M-03 | **P0** | NON-CONFORMING | Identity is the local owner with argv-chosen scopes; the shipped config enables `--allow-run`, and the only per-call control is an in-memory bridge scope (no expiry, no revocation, no account) | `operon/mcp_server.py:1480-1489`; `operon/bridge.py:84`, `:108-130`; `frontend/src/AgentPanel.tsx:9-13`; `src/web/api.py:254` | Replace bridge-scope auth with token auth; make scopes a property of the signed token; keep the bridge as transport only |
| M-04 | **P0** | MISSING | No elevated ticket at mailbox write; `issue_elevated`/`consume_elevated` have zero production callers and no plan-hash binding (D10, AC10) | `operon/accounts.py:1105`, `:1144` (callers: none); `operon/mailbox.py:286-341`; `operon/root_cli.py:1151-1195` | Consume a ticket in `Mailbox.submit` for the dangerous plan types, binding `purpose == payload_sha256`; expose `mcp-token elevate` |
| M-05 | **P0** | NON-CONFORMING | 13 tools mutate files/code/service without `plan/1` or `receipt/1` (write_text, write_binary, upload_file, updates_apply, remote_install, plugin_install, library_install/remove, routes_import, service_stop, remote_connect, plugins_remove, root_command) | `operon/mcp_server.py:601,609,619,675,711,924,1040,1060,1068,1083,1189,1355,1447` | Route dangerous mutations to module plans (`asset`, `library-installer`, `slot-installer`) or delete; keep only read tools outside the mailbox |
| M-06 | **P0** | NON-CONFORMING | Grant surface still shipped and MCP-reachable, although D9 deletes grants entirely | `operon/root_cli.py:630-643`; `operon/root_grants.py`; `operon/root_loop.py:157-200`; `operon/mcp_server.py:1447` | Delete `grant add/list/revoke`, `root_grants.py`, the grant gate and every grant error; replace with the caller's own remote account auth |
| M-07 | P1 | MISSING | 12 of 24 catalog commands have no tool: graph list, capsule import/verify, asset list/resolve, env lock, slot-installer list, slot-build build, slot-run serve, library-installer list, library-build build, run cancel | §3.2; `operon/module_manifests/*/1/module.json:7`; `operon/root_modules.py:885-901` | Add the manifest commands (two handlers — `asset/list`, `graph/list` — already exist, so those are manifest-only edits) |
| M-08 | P1 | MISSING | `slot-run` advertises no commands and rejects every plan as `not_implemented … 6.0.0` | `operon/module_manifests/slot-run/1/module.json:7`; `operon/root_modules.py:54`, `:929-934` | Implement the slot interpreter entry (slot-interpreter/1) and expose `serve` |
| M-09 | P1 | NON-CONFORMING | `slot-build` does not exist; `slot-pack` is the 6.0.0 name and only `pack` is exposed | `operon/module_manifests/slot-pack/1/module.json:7`; `operon/root_modules.py:901`; `operon/mailbox.py:51` | Rename module + plan kind to `slot-build`, add `build` |
| M-10 | P1 | MISSING | `library-build` module absent (plan type exists, no manifest/tool) | `operon/mailbox.py:35`; manifests list; `operon/root_modules.py:918-926` | Ship the module manifest and deterministic wheel builder |
| M-11 | P1 | MISSING | No receipt surface over MCP: an agent gets `plan_id` and must guess; `receipt/1` never returned | `operon/module_mcp.py:257-266`; `operon/root_cli.py:1297-1370` | Return the receipt (or `receipt_show`/`receipt_wait` tools) from the mailbox path |
| M-12 | P1 | MISSING | Capability vocabulary does not cover the catalog: no `graph.*`, `capsule.*`, `env.*`, `run.*`, `asset.status/list/resolve`, `slot.build`, `library.build`, `mcp-token.*` | `operon/authorization.py:41-70`, `:88-146` | Extend `ADMIN_ONLY`/`_PLAN_*_CAPABILITIES`; declare capability in each manifest command (D13) |
| M-13 | P1 | NON-CONFORMING | No read-only agent role: `--read-only` is a launch flag and the shipped config uses `--allow-run`; roles are only admin/user | `operon/cli.py:632-635`; `operon/mcp_server.py:1480-1486`; `operon/accounts.py:70`; `frontend/src/AgentPanel.tsx:9-13` | Make read-only a token scope and drop argv scope flags |
| M-14 | P1 | NON-CONFORMING | Module tools authenticate with a login session token passed **per call** (a password-derived bearer in tool arguments), with no scopes/root_id | `operon/module_mcp.py:32`, `:102-108`, `:222-224` | Replace with the mcp-token; keep the session for the CLI only |
| M-15 | P1 | NON-CONFORMING | Tool schemas drift from the manifests: `token` injected post-hoc, tools built by `exec(compile(...))` outside FastMCP introspection | `operon/module_mcp.py:85-108`, `:360-389` | Generate the MCP schema **from** `module/1` and register declared functions; delete the exec path |
| M-16 | P1 | NON-CONFORMING | `action_mcp.py` is the only capability-aware surface, defaults to an uncredentialed admin, and is never registered by `serve()` | `operon/action_mcp.py:107-110`, `:131-132`, `:260-292`; `grep -rn 'action_mcp' operon/` → 0 | Either adopt it as the dispatch core (dropping `OWNER_PRINCIPAL`) or delete it; do not ship two models |
| M-17 | P1 | MISSING | No per-`root_id` attribution on MCP writes: local mailbox origin has no `root_id`, module origin only `{"client": …}`, static tools write no envelope | `operon/root_cli.py:1180-1195`; `operon/module_mcp.py:245-253`; `operon/mcp_server.py:1489` | Put `root_id` in the verified token and stamp it on every envelope/audit record |
| M-18 | P2 | NON-CONFORMING | Passwords/passphrases are MCP tool arguments (transcript + logs) | `operon/mcp_server.py:711-713`, `:1189-1190` | Move to a credential prompt on the local surface or a secret handle; never in tool args |
| M-19 | P2 | MISSING | No `mcp-token list/revoke` management; revocation only via account disable/delete/password-reset | `operon/accounts.py:547-560`, `:1089-1103` | Add list/revoke through the token noun |
| M-20 | P2 | NON-CONFORMING | `verify_mcp_key` returns an account record with no scopes or `root_id`, so a key cannot express D10's claims | `operon/accounts.py:1061-1087` | Return a verified claim set |
| M-21 | P2 | NON-CONFORMING | `operon_root_command` is a hidden arbitrary-CLI escape hatch accepting a session token | `operon/mcp_server.py:1447-1469` | Delete; expose explicit tools instead |
| M-22 | P2 | NON-CONFORMING | `run-remote` tool + plan kind survive although D6 folds them into `run --target` | `operon/module_manifests/run/1/module.json:7`; `operon/mailbox.py:41`; `operon/root_modules.py:162` | Delete `remote` command and `run-remote` kind |
| M-23 | P2 | NON-CONFORMING | 6.0.0 remnants in MCP-visible strings: module summaries mention 6.0.0, `not_implemented … 6.0.0`, SDK pin blocks middleware | `operon/root_modules.py:54`, `:929-934`; `operon/module_manifests/slot-run/1/module.json:1-10`; `operon/mcp_compat.py` | Rewrite strings; raise the SDK pin when the guard needs middleware |
| M-24 | P2 | NON-CONFORMING | `PLAN_TYPES` is ahead of the manifests (`slot-build`, `library-build`, `capsule-import` declared but unreachable) — a third source of truth | `operon/mailbox.py:31-53` vs `operon/module_manifests/*/1/module.json:7` | Derive `PLAN_TYPES` from manifests |
| M-25 | P2 | UNVERIFIED | No MCP-boundary test for AC8 (call with revoked token, out-of-scope call, ticket replay through a tool): coverage is store-level only | `tests/test_accounts.py:257-304`; `tests/test_authorization.py:401-402`; no test starts the MCP server with a token | Add end-to-end AC8 tests once M-01 lands; marked UNVERIFIED because I did not execute the suite |

---

### Appendix — evidence commands used (re-runnable, no `python3` required)

```bash
grep -rn 'mcp-token' operon/ tests/                       # 0 hits
grep -c '@server.tool()' operon/mcp_server.py              # 152
grep -n 'def operon_' operon/mcp_server.py | wc -l         # 152
grep -n 'require_admin\|plan_capability\|is_admin' operon/mcp_server.py   # 0 hits
grep -rn 'issue_mcp_key\|issue_elevated\|consume_elevated' operon/ | grep -v 'def '
grep -n '"commands"' operon/module_manifests/*/1/module.json              # 9 modules
grep -n '_HANDLERS' -A17 operon/root_modules.py
```
