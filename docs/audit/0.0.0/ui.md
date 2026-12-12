# Operon 0.0.0 — UI design-closure audit

Auditor: `audit-ui` (independent). Scope: `frontend/src` + the HTTP surface it calls, mapped onto the 0.0.0
contract in `docs/design/OPERON-0.0.0-GOALS.md` (D1–D18, AC1–AC15). The tree is the 6.0.0 implementation; the
design is the requirement. Nothing was modified outside this file.

**Labels** (one per chain row)

| Label | Meaning |
| --- | --- |
| `PRESENT` | UI flow exists and is wired to a live route; no 0.0.0 UI rule contradicted by the flow itself (backend/product conformance belongs to the CLI/API audits). |
| `NON-CONFORMING` | UI flow exists but violates a named 0.0.0 rule (direct file write, no ticket, wrong object semantics, 6.0.0-only vocabulary). |
| `MISSING` | No UI path at all for the operation. |
| `UNVERIFIED` | UI call exists but the route/handler/state could not be confirmed in this session. Never upgraded to `PRESENT` on assumption. |

Abbreviations used in tables (full paths): `StudioConsole.tsx` = `frontend/src/StudioConsole.tsx`; `App.tsx` =
`frontend/src/App.tsx`; `shared.tsx` = `frontend/src/studio/shared.tsx`; `MP.tsx` = `frontend/src/studio/MorePages.tsx`;
`LibraryPage.tsx`/`PlansPage.tsx`/`CapsulesPage.tsx`/`TreesPage.tsx`/`JobsPage.tsx`/`EnvironmentPage.tsx`/
`ExamplesPage.tsx`/`PublishingPage.tsx` = the same names under `frontend/src/studio/`; `access.tsx` =
`frontend/src/studio/access.tsx`; `api.ts` = `frontend/src/api.ts`; `studioApi.ts` = `frontend/src/studioApi.ts`;
`studio_api.py` = `src/web/studio_api.py`; `api.py` = `src/web/api.py`; `ui_auth.py` = `src/web/ui_auth.py`;
`bridge.py` = `operon/bridge.py`; `Login.tsx` = `frontend/src/Login.tsx`. `manifest` = `UI-ACTION-MANIFEST.json`.

## 1. Shell inventory

### 1.1 Application shell

| Item | Evidence | Note |
| --- | --- | --- |
| App root, page/document state | `App.tsx:191` (`function Studio()`), `:215` (`studioOpen`), `:477` (`activatePage`), `:501` (`newPage`) | 6.0.0 multi-document canvas app; 0.0.0 wants one fixed shell (D12). |
| Login gate | `App.tsx:1284` (`<LoginPage …/>`), `Login.tsx:11` | Password → `api.login` (`Login.tsx:23`); no recovery/SSO path. |
| Console mount | `App.tsx:1962` (`{studioOpen && <StudioConsole …/>}`), import `App.tsx:60,75` | Studio is a modal overlay, not a route. |
| Studio router | `StudioConsole.tsx:18-23` (`pageFromHash`, `#studio/<id>`), `:32-36` hashchange, `:37-40` `open()` | Hand-rolled hash router; unknown id → `plans` (`:22`). No `react-router`, no server-driven route table. |
| Studio page switch | `StudioConsole.tsx:41-65` | Hardcoded `switch` over 19 page ids; no declarative renderer (D12/AC9). |
| Studio nav | `StudioConsole.tsx:66-70`, `shared.tsx:12-38` | 7 core + 8 P0 + 4 P1 entries; `viewers` is a `PageId` (`shared.tsx:8`) with no nav entry and no render case. |
| Manifest routes | `manifest.routes` (19) | All 19 map onto `PageId`; `#studio/diagnostics` exists in the switch (`StudioConsole.tsx:61`) but not in the manifest, `#studio/viewers` in neither. |
| Manifest backend map | `manifest.backend` | Names `src/web/plan_api.py`, `src/web/tree_api.py`, `src/web/library_api.py`; the first two do not exist on disk, `library_api.py` is not where `/api/studio/library*` lives (`studio_api.py:695-759`). Stale. |

### 1.2 Shared components that exist

`shared.tsx` exports exactly these primitives: `Badge` (`:81`), `StatusBadge` (`:85`), `Block` (`:89`), `Empty`
(`:98`), `ErrorNote` (`:106`), `JsonView` (`:117`), `PermissionBadge` (`:124`), `Field` (`:128`), `RelationMap`
(`:135`), `useAsync` (`:185`), plus formatters (`errorText:42`, `errorDetails:49`, `formatBytes:55`, `when:63`,
`toneFor:76`) and row helpers (`isRecord:204`, `rowsOf:208`).

D12 requires *table, form renderer, file picker, confirm dialog, timeline*. Status:

| D12 component | Status | Evidence |
| --- | --- | --- |
| table | missing as a component | `sc-table` markup written inline in `LibraryPage.tsx`, `MP.tsx`, `PlansPage.tsx`, `CapsulesPage.tsx`, `EnvironmentPage.tsx` + `frontend/src/studio.css`. |
| form renderer | missing | forms are hand-written `div.sc-form` blocks only in `LibraryPage.tsx` and `MP.tsx`; no schema→field mapping; D13 "UI forms generated from manifests" unimplemented. |
| file picker | partial | `frontend/src/StorageFilePicker.tsx` exists but is canvas-only; Studio uses raw `<input type="file">` (`MP.tsx:27` capsule import). Canvas has 8 raw inputs (`PluginPanel.tsx:131`, `AddOperators.tsx:128,132`, `PlanExportPanel.tsx:47`, `Inspector.tsx:192,492`, `PlanPanel.tsx:165,166`, `App.tsx:1448`). |
| confirm dialog | missing | only `window.confirm` (`PlansPage.tsx:120,154`, `frontend/src/PluginPanel.tsx:62`, `frontend/src/RemotePanel.tsx:137`, `RuntimeStatusPanel.tsx:811,825`). |
| timeline | missing | no component, no CSS class; receipt/console output is `<pre>` text (`JobsPage.tsx:27`, `MP.tsx:55`). |

### 1.3 Client layer between components and the root HTTP API

Two stacked clients, both plain `fetch` (no axios, no generated client):

1. `api.ts` — canvas + shared transport.
   - `apiFetch`/`request` (`api.ts:146`) adds `X-Studio-Token` (`:151`) and refreshes on 401; `requestFile` at `:188`.
   - `studioFetch` (`api.ts:543`), `studioFetchBlob` (`:571`), `studioFetchText` (`:583`).
   - Domain calls: `catalog:380`, `workflows:386`, `pool:225`, `environments:218`, `viewers:264`,
     `remoteStatus:273`, `connectRemote:275`, `checkRemoteLibrary:278`, `installRemoteLibrary:279`,
     `remoteLibraryStatus:281`, `syncRemoteLibrary:283`, `disconnectRemote:286`, `browsePath:288`,
     `browseRemote:290`, `plugins:326`, `pluginOperation:330`, `installPlugin:333`, `history:473`, `job:474`,
     `cancel:475`.
2. `studioApi.ts` — `/api/studio/*` page API (`base` `:9`), one method per route: `plans:19`, `plan:20`,
   `createPlan:21`, `savePlan:22`, `validatePlan:24`, `publishPlan:26`, `published:29`, `upload:31`,
   `capsules:34`, `capsule:35`, `composeCapsule:36`, `buildCapsule:38`, `importCapsule:39`, `runCapsule:40`,
   `acceptCapsule:42`, `rejectCapsule:44`, `capsuleExport:46`, `capsuleAssetPlan:47`, `libraryState:49`,
   `libraryBuild:50`, `libraryJobs:53`, `libraryJob:54`, `cancelLibraryJob:55`, `resumeLibraryJob:57`,
   `syncLibrary:59`, `examples:62`, `openExample:63`, `objects:66`, `trees:67`, `treeFiles:72`, `store:75`,
   `diagnostics:77`, `identity:78`, `treeFile:80`, `catalog:83`, `jobs:84`, `job:85`, `cancelJob:86`,
   `jobConsole:87`, `operators:88-105`, `environments:106`, `prepare/retry/cancel/log:107-110`, `viewers:111`,
   `installPlugin:112`, `downloadBlob:115`.

Transport invariant that matters for AC10: every authenticated browser request is rewritten by middleware to
carry the process-wide studio token (`ui_auth.py:114-116`), and `bridge.actor` maps that token to the literal actor
`"user"` (`bridge.py:80-81`). The UI therefore has no notion of *which* account acts, and no capability model:
`GET /api/studio/identity` hardcodes `role: "owner"` (`studio_api.py:769-775`). The manifest's
`permission_model: owner|admin|agent|anonymous` is not implemented anywhere in the UI or in `_actor`.

## 2. Component call chains (61 manifest actions + 0.0.0-required operations)

Row = one user operation. Column *state* is the persisted location the handler writes/reads (verified where quoted).

| # | operation | component → client | route → handler | state | label |
| --- | --- | --- | --- | --- | --- |
| C01 | asset_plan.list | `PlansPage.tsx:29` → `studioApi.ts:19` | `GET /api/studio/plans` → `studio_api.py:319` | `asset-plan-drafts/*.json` (`studio_api.py:54-57`) | PRESENT |
| C02 | asset_plan.create | `PlansPage.tsx:168` → `studioApi.ts:21` | `POST /api/studio/plans` → `studio_api.py:330` | draft json (`:54-57`) | PRESENT |
| C03 | asset_plan.save | `PlansPage.tsx:129` → `studioApi.ts:22` | `PUT /api/studio/plans/{id}` → `studio_api.py:414` | draft json | PRESENT |
| C04 | asset_plan.dry_run | `PlansPage.tsx:142` → `studioApi.ts:24` | `POST …/validate` → `studio_api.py:434` | none (in-memory graph validate) | NON-CONFORMING — 6.0.0 graph validator, no slot/asset resolution, no dry-run artifact |
| C05 | asset_plan.publish | `PlansPage.tsx:157` → `studioApi.ts:26` | `POST …/publish` → `studio_api.py:446`; redirect `:478` → `src/web/asset_plan_api.py` | published plan tree (exact root UNVERIFIED) | NON-CONFORMING — publish is an HTTP-side copy, not a plan/publish module command |
| C06 | asset_plan.recover_invalid_source | — | — | — | MISSING |
| C07 | asset_store.list | `MP.tsx:18` → `studioApi.ts:75` | `GET /api/studio/store` → `studio_api.py:818` | `AssetStore.default_root(service.root)` (`:831`) | PRESENT |
| C08 | asset_store.delete / resolve (manifest prose "删除资产") | — | — | — | MISSING |
| C09 | capsule.list | `CapsulesPage.tsx:11` → `studioApi.ts:34` | `GET /api/studio/capsules` → `studio_api.py:525` | `<data>/capsules` (`:515`) | PRESENT |
| C10 | capsule.compose | `CapsulesPage.tsx:60` → `studioApi.ts:36` | `POST …/compose` → `studio_api.py:574-608` | writes `graph.json`/`parameters.json`/`asset-plan.json` into `studio-uploads` | NON-CONFORMING — direct file write (AC9) |
| C11 | capsule.build | `CapsulesPage.tsx:124` → `studioApi.ts:38` | `POST …/build` → `studio_api.py:632` | `CapsuleService` dir (`:515`) | PRESENT |
| C12 | capsule.run | `CapsulesPage.tsx:81` → `studioApi.ts:40` | `POST …/run` → `studio_api.py:610` | job/service state (UNVERIFIED file) | NON-CONFORMING — no `target: local \| remote:<profile>`; runs the 6.0.0 engine (D6) |
| C13 | capsule.export | `CapsulesPage.tsx:92` → `studioApi.ts:46` | `GET …/export` → `studio_api.py:565` | blob download | PRESENT |
| C14 | capsule.accept | `CapsulesPage.tsx:104` → `studioApi.ts:44` | `POST …/accept` → `studio_api.py:547` | capsule dir | NON-CONFORMING — no human-signed ticket (AC10); actor is always `"user"` |
| C15 | capsule.reject | `CapsulesPage.tsx:115` → `studioApi.ts:44` | `POST …/reject` → `studio_api.py:556` | capsule dir | NON-CONFORMING — same ticket gap |
| C16 | capsule.asset_plan | `CapsulesPage.tsx:42-45` → `studioApi.ts:47` | `GET …/asset-plan` → `studio_api.py:536` | capsule dir | PRESENT |
| C17 | capsule.derived_manifest | — | — | — | MISSING |
| C18 | graph.inspect_nodes | `MP.tsx:258-289` (`GraphPage`, props only) | no route | in-memory graph prop | PRESENT (read-only; D12 core editor = canvas) |
| C19 | graph.inspect_edges | `MP.tsx:258-289` | no route | in-memory graph prop | PRESENT |
| C20 | graph.open_in_canvas | `MP.tsx:269` (`onBack`) → `StudioConsole.tsx:52` | no route | — | PRESENT |
| C21 | operator.search | `MP.tsx:229` → `studioApi.ts:88-105` (wraps `api.catalog`, `api.ts:380`) | `GET /api/operators` → `api.py:453` | `service.catalog` (plugin dirs) | NON-CONFORMING — catalog is a 6.0.0 plugin scan, not `module.json` commands (D13); search is client-side filtering |
| C22 | operator.inspect_binding | — | — | — | MISSING |
| C23 | library.state | `LibraryPage.tsx:44` → `studioApi.ts:49` | `GET /api/studio/library` → `studio_api.py:695` | plugins dir (`:51`) | PRESENT |
| C24 | library.build | `LibraryPage.tsx:87` → `studioApi.ts:50` | `POST …/library/build` → `studio_api.py:701` | wheel to `studio-wheels` (`:713`), job in `app.state` (`:643-651`) | NON-CONFORMING — in-process `build_library_wheel` + arbitrary `source`/`output` paths (AC9) |
| C25 | library.build_job | `LibraryPage.tsx:55` → `studioApi.ts:54` | `GET …/library/jobs/{id}` → `studio_api.py:729` | `app.state.studio_library_jobs` | PRESENT (state is memory-only) |
| C26 | library.cancel_build | `LibraryPage.tsx:219` → `studioApi.ts:55` | `POST …/cancel` → `studio_api.py:736` | memory | PRESENT — cancels only while `queued` (`:736-745`) |
| C27 | library.import_whl | `LibraryPage.tsx:98` → `studioApi.ts:112` → `api.ts:333` | `POST /api/plugins` → `src/web/plugin_api.py:133` | plugins dir | NON-CONFORMING — 6.0.0 plugin install, not a `library-install` module command |
| C28 | library.browse_local | `LibraryPage.tsx:79` → `api.ts:288` | `GET /api/browse` — route NOT FOUND in `src/web` | n/a | UNVERIFIED |
| C29 | library.remote_check | `LibraryPage.tsx:117` → `api.ts:278` | route/handler not located | n/a | UNVERIFIED |
| C30 | library.sync | `LibraryPage.tsx:134` → `api.ts:283` | route/handler not located | n/a | UNVERIFIED |
| C31 | library.install (remote) | `LibraryPage.tsx:124` → `api.ts:279` | route/handler not located | remote profile dir (UNVERIFIED) | UNVERIFIED |
| C32 | connection.remote_status | `MP.tsx:188` → `api.ts:273` | route not in `api.py`; likely `src/web/remote_api.py` | profile store (UNVERIFIED) | UNVERIFIED |
| C33 | connection.library_state | `LibraryPage.tsx:46` → `studioApi.ts:49` | `GET /api/studio/library` → `studio_api.py:695` | plugins dir | PRESENT |
| C34 | connection.remote_sync_read_only | `LibraryPage.tsx:134` → `api.ts:283` | route not located | n/a | UNVERIFIED |
| C35 | job.list | `JobsPage.tsx:17` → `studioApi.ts:84` | `GET /api/jobs` → `api.py:573` | service job store (UNVERIFIED file) | PRESENT |
| C36 | job.filter | `JobsPage.tsx` (client-side state) | no route | — | UNVERIFIED — no server-side filter; component behaviour not read line-by-line |
| C37 | job.inspect_status | `JobsPage.tsx` → `studioApi.ts:85` | `GET /api/jobs/{key}` → `api.py:601` | service job store | PRESENT |
| C38 | job.inspect_console | `JobsPage.tsx:27` → `studioApi.ts:87` | `GET /api/jobs/{key}/console` → `api.py:711` | job console buffer | PRESENT |
| C39 | artifact.list_jobs_as_proxy | `StudioConsole.tsx:55` (`results` → `JobsPage initialPage`) | reuses C35 | — | NON-CONFORMING — no artifact object; artifacts only reachable per job (`AC11`) |
| C40 | environment.list | `EnvironmentPage.tsx:15` → `studioApi.ts:106` | `GET /api/studio/environments` → `src/web/environment_api.py` (mount `api.py:103`) | env store (UNVERIFIED) | PRESENT |
| C41 | environment.inspect_dependencies | `EnvironmentPage.tsx:15` payload | same route | env store | UNVERIFIED — dependency detail rendering not confirmed |
| C42 | environment.inspect_plans | — | — | — | MISSING (manifest admits "安装按钮只展示") |
| C43 | receipt.list | `MP.tsx:51` → `studioApi.ts:34` | `GET /api/studio/capsules` → `studio_api.py:525` | capsule dir | NON-CONFORMING — receipts page reads capsules; no receipt object/route |
| C44 | receipt.inspect_identity_chain | `MP.tsx:55` → `studioApi.ts:35` | `GET …/capsules/{id}` → `studio_api.py:529` | capsule dir | NON-CONFORMING — no identity chain; JSON dump only |
| C45 | template.list_workflows | `MP.tsx:97` → `api.ts:386` | `GET /api/workflows` → `api.py:289` | workflow store (UNVERIFIED) | PRESENT |
| C46 | publication.inspect_script | `MP.tsx:334` → `api.ts` `scriptSource` | `GET /api/operators/{id}/source` → `src/web/script_api.py:90` | operator source file | PRESENT |
| C47 | publication.publish_operator | `MP.tsx:346` | `POST` script publish → `src/web/control_api.py:916` (per route map) | writes operator source into plugins dir | NON-CONFORMING — direct write, no ticket (AC9/AC10) |
| C48 | publication.list_viewers | `MP.tsx:308` → `studioApi.ts:111` | route not located | — | UNVERIFIED |
| C49 | user.identity | `access.tsx:51` → `studioApi.ts:78` | `GET /api/studio/identity` → `studio_api.py:769` | accounts store (`ui_auth.py:44-54`) | NON-CONFORMING — role hardcoded `owner` (`:769-775`), ignores account store |
| C50 | user.capabilities | `access.tsx:35-37` → `studioApi.ts:78` | same | — | NON-CONFORMING — capabilities hardcoded, not derived from account/roles (D10) |
| C51 | example_graph.list | `ExamplesPage.tsx:16` → `studioApi.ts:62` | `GET /api/examples` → `src/web/examples_api.py:28` | examples dir | PRESENT |
| C52 | example_graph.open_into_canvas | `ExamplesPage.tsx:30` → `studioApi.ts:63` | `POST /api/examples/{id}/open` → `examples_api.py:42` | canvas state | PRESENT |
| C53 | storage.paths | `MP.tsx:134` → `studioApi.ts:75` | `GET /api/studio/store` → `studio_api.py:818` | `AssetStore` roots | UNVERIFIED — "paths" view may also call `/api/v1/storage/*` |
| C54 | storage.usage | `MP.tsx:134` | same as C53 | — | UNVERIFIED — no quota/usage route located |
| C55 | diagnostics.diagnostics_json | `MP.tsx:134,154` → `studioApi.ts:77` | `GET /api/studio/diagnostics` → `studio_api.py:911` | drafts count (`:923`) | PRESENT |
| C56 | index.object_counts | `MP.tsx:170` → `studioApi.ts:66` | `GET /api/studio/objects` → `studio_api.py:777` | plugins dir listings | PRESENT |
| C57 | index.store_index | `MP.tsx:170` → `studioApi.ts:75` | `GET /api/studio/store` → `studio_api.py:818` | `AssetStore` | PRESENT |
| C58 | tree.list | `TreesPage.tsx:62` → `studioApi.ts:67` | route for `/api/studio/trees` not located (only `:851`/`:870` file routes) | plugins dir (`:847`) | UNVERIFIED |
| C59 | tree.browse | `TreesPage.tsx:18,73` → `studioApi.ts:72` | `GET /api/studio/trees/{fp}/files` → `studio_api.py:851` | plugins dir | PRESENT |
| C60 | tree.preview | `TreesPage.tsx:25` → `studioApi.ts:80` | `GET /api/studio/trees/{fp}/file` → `studio_api.py:870` | plugins dir | PRESENT |
| C61 | tree.search | `TreesPage.tsx:87,116` (client-side filter) | no route | — | NON-CONFORMING — declared action has no server search |
| C62 | tree.refresh | `TreesPage.tsx:18,62` | same as C58/C59 | — | PRESENT |
| M01 | slot.install | — | — | — | MISSING |
| M02 | slot.list / versions | — | — | — | MISSING |
| M03 | slot.uninstall | — | — | — | MISSING |
| M04 | mcp_token.issue | — | — | — | MISSING |
| M05 | mcp_token.list | — | — | — | MISSING |
| M06 | mcp_token.revoke | — | — | — | MISSING |
| M07 | run.target_select (`local \| remote:<profile>`) | — | — | — | MISSING |
| M08 | capsule.verify | — | — | — | MISSING |
| M09 | asset.local_ref resolve (allowed vs forbidden paths) | — | — | — | MISSING |
| M10 | remote.channel_select (loopback/https/vpn/ssh) + credentials | `MP.tsx:199` sends `{}` | `api.ts:275` → route not located | profile store (UNVERIFIED) | MISSING — no channel/credential UI |
| M11 | root.backup | — | — | — | MISSING |
| M12 | root.restore | — | — | — | MISSING |
| M13 | root.uninstall | — | — | — | MISSING |
| M14 | account.create/reset/delete/unlock | — | — | — | MISSING |
| M15 | account.recovery_login / lockout handling | `Login.tsx:17-23` has none | `ui_auth.py:85-96` returns 429 | accounts store | MISSING — no UI treatment of lockout/recovery |
| M16 | profile.logout | `api.ts` `logout` (canvas header) | `POST /api/logout` → `api.py:232` | session store | PRESENT |
| M17 | module page render (`ui/1`) | — | — | — | MISSING |
| M18 | receipts/log drawer + timeline | — | — | — | MISSING |

## 3. 0.0.0 gaps (screens and flows absent)

1. **Slots** (D3, D14 "slot" absent from CLI too): no install/list/versions/uninstall screen. The only slot
   knowledge on disk is the module manifests `operon/module_manifests/slot-installer`, `slot-pack`, `slot-run`;
   `src/web` has no slot route (`studio_api.py:305-911`), `frontend/src` has no page (`PageId` list `shared.tsx:4-8`).
2. **Library install/build via module commands** (D3/D13): the UI builds wheels in-process (`studio_api.py:701-721`)
   and imports wheels through the 6.0.0 plugin route (`plugin_api.py:133`) instead of a `library-install` command.
3. **MCP tokens** (D10): no issue/list/revoke screen; no `mcp-token/1` string in `frontend/src`; `/api/studio/*` has
   no token route. Default MCP config in the UI is a static snippet (`frontend/src/AgentPanel.tsx:10-30`) with no
   account, scope, expiry or `root_id`.
4. **Run target selector** (D6): Studio run sends no `target` (`CapsulesPage.tsx:81`). The canvas keeps a 6.0.0
   per-node target picker with `kind: 'local' | 'ssh'` (`frontend/src/ExecutionSettings.tsx:9,19-21`), which is the
   wrong granularity and vocabulary for `local | remote:<profile>` on a run plan.
5. **Capsule import/verify** (D4): import exists but is a raw multipart upload of a zip (`CapsulesPage.tsx:70` →
   `studio_api.py:620`); no verify step, no hash/`sdk`/pinned-slot checks surfaced, no `verify` route or client
   (`grep verify frontend/src` = 0 hits).
6. **Asset resolve / local refs** (D5): no screen lists entries vs store objects, no allowed/forbidden path display,
   no resolve/preflight result; `AssetsPage` only lists the store (`MP.tsx:18`). No `local_ref`/`resolve` identifier
   in `frontend/src`.
7. **Remote channels and credentials** (D8/D9): `ConnectionsPage` lists pre-existing profiles and toggles
   connect/disconnect with an empty credential object (`MP.tsx:199`); there is no transport selector
   (loopback/https/vpn/ssh), no `/root-id` discovery display, no account password entry for a remote root.
8. **Root backup/restore/uninstall** (D14): absent from UI and from the 6.0.0 UI surface; only `RuntimeStatusPanel`
   has an update panel (`RuntimeStatusPanel.tsx`, out of scope for this audit's line budget).
9. **Account recovery / lockout** (D11/D14): login has username+password only (`Login.tsx:49-59`); the backend
   lockout returns 429 with `retry_after` (`ui_auth.py:85-96`) and the client does not render it specially.
   The plaintext recovery path still exists as a Python object (`ui_auth.py:149-154,157-168`), see §4.
10. **Declarative `ui/1` page renderer** (D12/D13/AC9): pages are a hardcoded switch (`StudioConsole.tsx:41-65`) and
    a static nav (`shared.tsx:12-38`); no module manifest carries a `ui` section (all 9 under
    `operon/module_manifests/*/1/module.json` have only `schema/id/version/protocol/summary/commands`). Panel
    vocabulary mapping therefore has to be invented: `table→` inline `sc-table`, `form→` `sc-form` + `Field`
    (`shared.tsx:128`), `file→` `StorageFilePicker.tsx`, `confirm→` `window.confirm`, `timeline→` nothing,
    `status→` `StatusBadge` (`shared.tsx:85`), `json→` `JsonView` (`shared.tsx:117`), `actions→` button row.
11. **Receipts/log drawer** (D12/AC11): no drawer; the "receipts" page renders capsules (`MP.tsx:51,55`) and the
    console is a `<pre>` block per job (`JobsPage.tsx:27`).
12. **Schema-driven forms** (AC9/D13): no manifest→field generation anywhere; invalid `ui.json` cannot degrade to a
    generic form because no `ui.json` is read.

## 4. Deletions

| Item | Evidence | Action |
| --- | --- | --- |
| Grant UI/flows | `grep -rn "grant" frontend/src` → single comment `access.tsx:34`; no grants page/route in the UI. Grant machinery exists only outside the UI (`operon/root_grants.py`, CLI group `operon/root_cli.py:630-643`). | Nothing to delete in the UI; the CLI/API grant surface is removed by D9 — cross-audit item. |
| Recovery plaintext holder | `ui_auth.py:149-154` (`DesktopAccount.password`) filled by `ensure_desktop_account` (`:157-168`); `desktop_session` (`:143-146`) is defined but has **no caller** in `src/web` | Delete the `password` field and its return value before 0.0.0 (D11). No React component displays it today, so no UI deletion — but do not port this path. |
| Direct-file-write paths | `studio_api.py:488-511` (`POST /api/studio/uploads` writes arbitrary multipart bytes, returns absolute `path` `:512`); `:574-608` (compose writes 3 json files); `:701-721` (build accepts arbitrary `source`/`output`); `plugin_api.py:133` (install writes plugin dir); `control_api.py:916` (publish writes operator source) | Replace with module commands (`library-install`, `asset-*`, `capsule-*`); UI must never POST file bytes to a write route (AC9). |
| Hardcoded 6.0.0 strings | `grep -rn "6\.0\.0" frontend/src` → 0 hits; version arrives from `/api/bootstrap` `build_info` (`api.py:268`) | No string deletion; the *source* must come from the 0.0.0 version registry (D1). |
| 6.0.0-only flows superseded by 0.0.0 | per-node ssh target `ExecutionSettings.tsx:9,19-21`; whl import `LibraryPage.tsx:98`; binding import `PlanPanel.tsx:165-166`; update/uninstall panel `RuntimeStatusPanel.tsx:811,825` | Remove/replace when the module-driven flows land (D6/D13). |

## 5. Gap table

| id | severity | item | evidence file:line | fix |
| --- | --- | --- | --- | --- |
| UI-01 | P0 | No `ui/1` declarative page renderer; no panel vocabulary; pages are a hardcoded switch | `frontend/src/StudioConsole.tsx:41-65`, `frontend/src/studio/shared.tsx:12-38`, `operon/module_manifests/*/1/module.json` (no `ui` key) | Add a `ui/1` renderer driven by module manifests; map `table/form/file/confirm/timeline/status/json/actions` onto shared React components; invalid `ui.json` → generic form + warning (AC9). |
| UI-02 | P0 | MCP token issue/list/revoke absent everywhere in UI | no route in `src/web/studio_api.py:305-911`; `grep mcp frontend/src` only `AgentPanel.tsx:10-30` | Add token screen (account, scopes, expiry default 7d, root_id, revoke) on `mcp-token/1`; replace static config snippet. |
| UI-03 | P0 | No slot install/list/versions/uninstall screen | `frontend/src/studio/shared.tsx:4-8` (no page), `src/web/studio_api.py:305-911` (no route), manifests `operon/module_manifests/slot-*` | Add slot pages wired to `slot-install`/`slot-pack`/`slot-run` commands; show `<data>/slots/<name>/<version>` and `slot-manifest.json`. |
| UI-04 | P0 | Single process-wide actor `"user"`; no owner/admin/agent/anonymous; identity endpoint hardcodes `owner` | `operon/bridge.py:80-81`, `src/web/api.py:44,268`, `src/web/ui_auth.py:114-116`, `src/web/studio_api.py:769-775` | Actor must come from the account session (`request.state.account` + role/capability), not from one token; identity must read the account store. |
| UI-05 | P0 | No human-signed ticket gate for dangerous operations | `grep ticket frontend/src` = 0; only `window.confirm` (`frontend/src/studio/PlansPage.tsx:120,154`) | Add ticket/confirm flow for account create/reset/delete, root update/uninstall, slot/library install, mode change (AC10). |
| UI-06 | P0 | UI writes files directly, bypassing the command channel | `src/web/studio_api.py:488-511`, `:574-608`, `:701-721`, `src/web/plugin_api.py:133` | Route every write through a module command; remove byte-upload write routes from the UI surface (AC9). |
| UI-07 | P0 | No run-target selector (`local \| remote:<profile>`) in the Studio run flow | `frontend/src/studio/CapsulesPage.tsx:81` (no target), `frontend/src/ExecutionSettings.tsx:19-21` (6.0.0 per-node ssh target) | Send `target` on the run plan; single executor/preflight semantics (D6). |
| UI-08 | P0 | Asset local refs: no allowed/forbidden path UI, no resolve/preflight result | no `local_ref`/`resolve` in `frontend/src`; `frontend/src/studio/MorePages.tsx:18` lists store only | Add asset-source entries with `path/realpath/snapshot` display, allowed roots, and blocked-path errors (D5). |
| UI-09 | P0 | Remote channels and credential entry missing; connect sends `{}` | `frontend/src/studio/MorePages.tsx:199`, `frontend/src/api.ts:275` | Add transport selector (loopback/https/vpn/ssh), `/root-id` display, account-password entry, and use B's account for authority (D8/D9). |
| UI-10 | P1 | Receipts page renders capsules, not receipts/identity chain | `frontend/src/studio/MorePages.tsx:51,55` | Add receipt object/route; show state transitions, artifacts, console, identity chain (AC11). |
| UI-11 | P1 | `artifact` object is a jobs proxy; no artifact list | `frontend/src/StudioConsole.tsx:55` | Add artifact list route/component (AC11). |
| UI-12 | P1 | Account recovery/lockout UI absent | `frontend/src/Login.tsx:49-59`, `src/web/ui_auth.py:85-96` | Render lockout `retry_after`, add recovery login using the digest match (D11). |
| UI-13 | P1 | Root backup/restore/uninstall absent | no route/page; `frontend/src/RuntimeStatusPanel.tsx` only has 6.0.0 update | Add root lifecycle screens with tickets (D14/AC10). |
| UI-14 | P1 | No profile screen (only logout) | `src/web/api.py:232`, `frontend/src/api.ts` logout | Add profile/password-change screen (D14 `profile`). |
| UI-15 | P1 | D12 shared components missing (form renderer, confirm, timeline) | `frontend/src/studio/shared.tsx:81-208` (9 primitives only) | Build the shared set; retire inline `sc-table`/`sc-form` markup. |
| UI-16 | P1 | File picker not shared; 8 raw `<input type=file>` sites | `frontend/src/Inspector.tsx:192,492`, `frontend/src/AddOperators.tsx:128,132`, `frontend/src/PluginPanel.tsx:131`, `frontend/src/PlanPanel.tsx:165,166`, `frontend/src/PlanExportPanel.tsx:47`, `frontend/src/App.tsx:1448` | Promote `StorageFilePicker.tsx` to the shared component and use it everywhere. |
| UI-17 | P1 | Tree `search` is a client-side filter | `frontend/src/studio/TreesPage.tsx:87,116` | Server-side search route or remove the declared action. |
| UI-18 | P1 | `environment.inspect_dependencies` / `inspect_plans` unimplemented | `frontend/src/studio/EnvironmentPage.tsx:15` | Show dependency and plan detail; the manifest itself admits a stub. |
| UI-19 | P1 | Capsule verify / derived manifest absent | `grep verify frontend/src` = 0; `src/web/studio_api.py:632` builds but does not verify | Add verify + derived-manifest view (D4). |
| UI-20 | P1 | Operator binding inspector absent | `manifest.objects.operator.actions` includes `inspect_binding`; no client in `frontend/src/studio` | Add binding inspector reading the run plan's resolved bindings (D5/D13). |
| UI-21 | P1 | Library remote check/sync/install routes unlocated | `frontend/src/api.ts:278-283`, `frontend/src/studio/LibraryPage.tsx:117,124,134` | Confirm/route these or mark the flows dead before implementation. |
| UI-22 | P1 | Library jobs are memory-only; lost on restart, no receipt | `src/web/studio_api.py:643-651` | Persist job/receipt records (AC11). |
| UI-23 | P1 | Operator publish writes source directly, no ticket | `frontend/src/studio/MorePages.tsx:346`, `src/web/control_api.py:916` | Command-channel publish + ticket (AC9/AC10). |
| UI-24 | P1 | Asset delete/resolve declared in manifest prose but no action/route | `UI-ACTION-MANIFEST.json` asset_store (only `list`) | Add actions or fix the manifest prose. |
| UI-25 | P2 | Manifest backend map points at non-existent modules | `UI-ACTION-MANIFEST.json` backend (`plan_api.py`, `tree_api.py`, `library_api.py`); `src/web/studio_api.py` is the real owner | Regenerate the manifest from the tree. |
| UI-26 | P2 | `#studio/diagnostics` renders but is not a manifest route; `viewers` has no nav/render | `frontend/src/StudioConsole.tsx:60-61`, `frontend/src/studio/shared.tsx:8` | Align routes, nav and manifest. |
| UI-27 | P2 | `/api/v1/` prefix bypasses the UI session; a UI path must never rely on it | `src/web/ui_auth.py:35` | Remove the prefix exemption for UI-reachable routes (AC10). |
| UI-28 | P2 | Generated action descriptors cite `studio_api.py:NNN` line numbers as "source" | `operon/action_routes_generated.py` (e.g. `studio.capsule_accept` l.235 … `studio.library_sync` l.254) | Generate from module manifests, not route line numbers (D13). |
| UI-29 | P2 | Studio pages hardcode Chinese strings while the canvas uses `t()` | `frontend/src/studio/MorePages.tsx`, `frontend/src/App.tsx` (`t(...)` usage) | Unify i18n; trail guide is bilingual (D15/AC14). |
| UI-30 | P2 | Diagnostics/notifications page is a raw JSON dump; no log drawer/timeline | `frontend/src/studio/MorePages.tsx:134,154` | Implement the receipts/log drawer (D12). |

## 6. Method and limits

Verified by reading the tree (`frontend/src` 124 TS/TSX files, `src/web/*.py`, `operon/module_manifests`), by route
grep of `src/web` and `operon`, and by client-call grep per Studio page. Not verified: exact persisted state of jobs,
remote profiles, workflows and environments (no line-level read of their stores); remote library routes; `/api/browse`;
`/api/studio/trees` list route; jobs filtering behaviour. Those rows are `UNVERIFIED`, not `PRESENT`. No file outside
this audit was modified.
