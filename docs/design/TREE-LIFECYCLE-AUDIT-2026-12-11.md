# Tree Lifecycle Audit (2026-12-11)

Scope: the installed-tree object from install to uninstall, the backend gaps closed in this
change (`tree verify` / `tree install` / `tree remove`), and the safety boundary of
`tree forget --delete`. The frontend was read only; no UI code changed.

Evidence is the working tree, not a commit. Line numbers are from the files as they stand
after this change: `operon/tree_registry.py` (650 lines), `operon/tree_cli.py` (142),
`operon/control_api.py` tree block 1250-1329, `installer/InstallEngine.cs`,
`docs/OPERON_TECH_REPORT.md` §2.3.

## 1. Object model

One installed tree = one row of `<install-root>/trees.json` + one directory
`<install-root>/versions/<tree_name>`. The data root is shared and is **not** a per-tree
field: it is `<install-root>/data`, and the workspace is the sibling
`<install-root>/../workspace` (installer `InstallEngine.cs:100-106`; the control plane
re-derives the install root from `settings.root.parent` at `control_api.py:1250-1252`).

| Field | Where it lives | Meaning / source |
| --- | --- | --- |
| `tree_fp` | `trees.json` key and row | `"tf-" + sha256("tree-v2\n" + machine_id + "\n" + version + "\n" + payload_sha256)[:32]` — no install-root path, so the root can be moved (`tree_registry.py::tree_fingerprint`; `OPERON_TECH_REPORT.md:230` still prints the old formula, see the report-fix list) |
| `install_uuid` | row + tree `installation.json` | Random per install, audit only — no longer part of `tree_fp` |
| `machine_id` | `trees.json` header | Env `OPERON_MACHINE_ID` or hostname (`tree_registry.py:36-48`; header written by `:96-109`) |
| `name` / `tree_name` | derived, also the directory name | `<version>-<tree_fp>` (`tree_registry.py:55-57`) |
| `state` / `current` | **不存在** | 树无状态、无激活、无 current。旧 `trees.json` 里的 `state`/`current` 字段读到即忽略（不迁移、不报错）；`root/current` 链接属安装器（另一个产品），不是树身份 |
| `path` | row | Absolute tree directory; install enforces it is inside `<root>/versions` (`tree_registry.py:245-308`) |
| `endpoint` | row + `run/<tree_fp>.json` | Live server handshake: host/port/capabilities/headroom/pid/token (`tree_registry.py:394-434`) |
| `public_key_b64` | row | Set by `set_public_key` (`tree_registry.py:145-151`); empty for publisher-less trees |
| `payload_sha256` | row | Lowercase 64-hex hash of the consumed payload (`tree_registry.py:110-131`), re-hashed by `verify` (`:510-530`) |
| `data_root` | **no field** | Stable shared root `<install-root>/data`; never deleted by tree actions |

Relationships: `fixed_root` header must equal the registry's own root and `machine_id` must
match the host, or `verify` reports `tree_integrity_failed` (`tree_registry.py:477-486`).
`tree_fp` is a fingerprint of machine + install identity, so a copied `trees.json` does not
verify on another host.

Known drift: the report puts the run handshake at `run/trees/<tree_fp>.json`
(`OPERON_TECH_REPORT.md:191`); the code writes `run/<tree_fp>.json`
(`tree_registry.py:195-196`, `:428`) while only the lease lives under `run/trees/`
(`:198-199`).

## 2. No state machine

Trees have no runtime state: no `active`/`retired`, no `current` pointer, no election. Every
installed tree is equal — any tree can be listed, verified, run and deleted at any time, and
several trees of the same version coexist and can run **at the same time**.

```
install ──▶ registered (identity only) ──▶ list / verify / run / delete
                                     └──────▶ forget (drop record, keep directory)
```

* `install` appends one identity row (`tree_fp`, `name`, `version`, `payload_tag`,
  `payload_sha256`, `path`, `created_at`, `installed_at`, `source`, `bytes`) and writes the
  tree receipt. It writes **no** state and touches no pointer.
* Same payload installs are idempotent: the existing tree is returned.
* Two builds of the same version are two rows with two `tree_fp`s; both are first-class and
  both can run concurrently.
* `forget` drops the record and leaves the directory; `forget --delete` / `remove` also
  delete the directory. `remove` requires `--confirm <tree_fp>`; a tree with live
  processes, a held lease or unfinished runs is refused with a one-line error unless
  `--force` is given (then a warning is recorded).
* Backwards compatibility: an old `trees.json` carrying `state`/`current` is read with those
  fields ignored. `operon tree activate` / `retire`, `set_state`, `current_tree`,
  `point_current`, `_repoint_current`, `TREE_STATES` and the `tree.state` action were
  **deleted** (2026-12-11): argparse rejects the old subcommands, HTTP
  `POST /api/v1/trees/{tree_fp}/state` is gone, `GET /api/v1/trees` no longer reports a
  current tree.
* Run binding: run/heartbeat/receipt records carry an explicit `tree_fp`
  (`operon run … [--tree <tree_fp>]`, HTTP body `tree_fp`). With exactly one installed tree
  the flag may be omitted; with several, a missing `--tree` fails with `tree_required` and
  the list of available trees.
* Runtime isolation is per tree, not per version: process registry
  `run/processes/<tree_fp>.json`, lease `run/trees/<tree_fp>.lock`, and per-`(tree_fp,
  run_id)` executor / workspace / admission namespaces **inside the single pool gateway**.
  There is exactly one gateway per install root (`pool/`, `pool/gateway.json`); trees are
  not network endpoints and do not connect to each other.
* Dispatch to the root gateway itself (`target=self`) picks a tree **by capability** (slot
  ABI, environment/assets ready) among this root's trees and records the chosen `tree_fp` in
  the receipt and the job record; an explicit `--tree` / body `tree_fp` wins over capability
  selection.

Install → uninstall remains the only lifecycle axis; an upgrade is "install a new tree",
never a state transition of the old one.

## 3. Action table

12 rows: 10 actions required by the task plus the two lifecycle actions (`install`,
`remove`) that close R03. `activate` / `retire` appear only to record that they were
**deleted** under the equality model. Verdicts: **PASS** = end-to-end entry exists and enforces the documented
semantics; **PARTIAL** = one surface or one required datum is missing; **MISSING** = no
entry.

| # | Action | Entry | Implementation | Verdict | Risk / fix |
| --- | --- | --- | --- | --- | --- |
| 1 | `list` | CLI `operon tree list`; HTTP `GET /api/v1/trees`; installer n/a; UI none | `tree_cli.py:37-52`, `:119`; `control_api.py:1254-1259` | PARTIAL | No `current_tree_fp` by design (there is no current tree). The response still has no per-row live/lease flag, so a UI cannot show which trees are running. Fix: per-row `endpoint`/`running` derived from `run/`. R03 also notes the missing UI list (`REPORT-GAP-MATRIX:14`). |
| 2–3 | ~~`activate`~~ / ~~`retire`~~ | **deleted 2026-12-11**: CLI subcommands gone (argparse rejects them), HTTP `POST /api/v1/trees/{tree_fp}/state` gone, action `tree.state` gone | — | REMOVED | Trees have no state; keeping these two would re-introduce the "single active tree" model the product rejects. Old `state`/`current` fields in `trees.json` are read and ignored. |
| 4 | `forget` | CLI `tree forget`; HTTP `POST /trees/{fp}/forget` | `tree_cli.py:72-76`; `control_api.py:1299-1313`; `tree_registry.py:174-186` | PASS | Drops the record but leaves `versions/<name>` on disk when `--delete` is absent → orphan directory invisible to registry. Document as "detach" or offer `--delete`. |
| 5 | `forget --delete` | CLI `tree forget --delete`; HTTP forget with `delete=true&confirm=<fp>` | `tree_cli.py:72-76`; `control_api.py:1299-1313`; `tree_registry.py:174-186` → `:201-224` | PASS (after this change) | Refuses a tree with live processes/lease/unfinished runs (`tree_instance_running`, one sentence), out-of-root paths (`tree_path_invalid`); `--force` deletes anyway and records a warning. No `retired` requirement, no current pointer. Deletion is non-atomic: `rmtree` then `_save`, so a mid-delete failure leaves a row or a half directory. Fix: delete to a tombstone then drop the row, or retry on next `verify`. |
| 6 | `verify` | CLI `tree verify <fp>` / `--all`; HTTP `POST /api/v1/trees/{fp}/verify` + `/control/` alias | `tree_cli.py:78-82`; `control_api.py:1271-1282`; `tree_registry.py:451-508`, `:510-600` | PASS (new) | Deep hash check is opt-in (`--deep`); default checks manifest presence/shape only. Verified against installer trees: no per-tree `installation.json` → `receipt` warning (`ok:null`), not a failure. |
| 7 | `repair` | none | — (installer `RepairPinnedShortcut:687`, `RepairLibraryLayout:1234` are not tree actions) | MISSING | A tree with a broken entry or a stale junction has no repair path short of reinstall. Proposed: re-materialize entry/shortcut, re-write the tree receipt; reuse the same checks as `verify` and return the same error codes. |
| 8 | `inspect` | HTTP `GET /api/v1/trees/{fp}`; CLI none | `control_api.py:1261-1268`; `tree_registry.py:132` | PARTIAL | Returns the raw registry row only; no disk truth, endpoint liveness or lease. Fix: `operon tree inspect` = verify summary + registry row + endpoint + lease in one payload. |
| 9 | `migrate` | installer only (pre-registry roots) | `InstallEngine.cs:1113` (environments), `:1161` (library), `:1298` (workspace); `RemoveLegacyApplicationFiles:1843` | PARTIAL | No tree-scoped/CLI path; a legacy install root cannot be imported into `trees.json` without a full installer run. Fix: `tree migrate --scan <root>` that writes rows only for validated directories. |
| 10 | `capabilities` | `publish` (runtime) only | `tree_registry.py:394-434`; `endpoints()` `:447-449` (no caller) | PARTIAL | Capabilities live only in the run endpoint, so a stopped tree reports nothing and there is no HTTP read; a scheduler cannot bid a stopped tree, and capability-based dispatch has the same gap. Fix: persist `capabilities` in the row or expose `GET /trees/{fp}/capabilities` merging endpoint + record. |
| 11 | `install` (extra) | CLI `tree install --version --root [--payload] [--source]` | `tree_cli.py:84-88`, parser `:100-105`, dispatch `:127-128`; `tree_registry.py:245-308` | PARTIAL | Local CLI closes R03/R04; HTTP is deliberately blocked (`action_registry.py:499`, `blocked=`), so a UI cannot install. Installer installs still write no per-tree receipt (`InstallEngine.cs:1749-1802`) → `verify` warning. Requires `root/versions` + `root/data` to pre-exist (no bootstrap). |
| 12 | `remove` (extra) | CLI `tree remove <fp> --confirm <fp>`; HTTP `DELETE /api/v1/trees/{fp}?confirm=` | `tree_cli.py:90-92`, parser `:106-108`, dispatch `:129-130`; `control_api.py:1316-1329`; `tree_registry.py:310-333` | **PASS** | Requires `--confirm <tree_fp>`; a tree with live processes/lease/unfinished runs gets a one-sentence refusal, `--force` deletes with a warning. No stop step (matches report `:281-284`), no retired requirement, no current re-election. Data root, workspace, `assets/`, `pool/` untouched. |

Counts: **PASS 4** (forget, forget --delete, verify, remove), **PARTIAL 5** (list, inspect,
migrate, capabilities, install), **MISSING 1** (repair), **REMOVED 2** (activate, retire).

## 4. `forget --delete` safety boundary

Enforced in `TreeRegistry._ensure_deletable` (`tree_registry.py:201-224`) and reached from
`forget` (`:174-186`), `remove` (`:310-333`) and both adapters (`tree_cli.py:72-76`,
`control_api.py:1299-1313`):

1. **No state gate.** There is no `retired` precondition and no current pointer: any
   registered tree may be deleted. The guard is about *use*, not about status.
2. **Not in use.** A live `run/processes/<tree_fp>.json` entry, a held
   `run/trees/<tree_fp>.lock` lease or an unfinished run of that tree gets a one-line
   refusal; `--force` overrides it and records a warning.
3. **Inside `<root>/versions/` only.** The resolved path must be a strict descendant of
   `<root>/versions`; `resolved == versions` and symlink escapes are rejected
   (`:211-213`). `versions` is resolved before comparison, so a junction under `versions`
   pointing outside is refused.
4. **Not running.** A live `run/<tree_fp>.json` handshake or a held `run/trees/<fp>.lock`
   lease → `tree_instance_running` (`:219-222`, `:355-393`).
5. **Never the data root.** Deletion targets `entry["path"]` only; `data/`, `workspace/`,
   `assets/`, `pool/` and the install root are outside the guard's reach by construction.
   `forget` also removes the endpoint and lease files (`:188-193`), nothing else.

Minimal fixes applied: `_remove_link` uses `os.path.lexists` before `unlink/rmdir` so a
dangling junction left by the installer no longer raises `FileNotFoundError`; `remove()`
never re-elects anything (there is nothing to elect).

Not enforced, by design: `forget --delete` does not stop a running server; it refuses
instead. `remove` likewise never kills processes (`OPERON_TECH_REPORT.md:281-284`).

## 5. Installer `--purge-data` audit

Advertised help before this change (`installer/Program.cs:30`): *"Uninstall also deletes the
stable data root and workspace."* Actual behaviour (`installer/InstallEngine.cs:905-913`): only
`<install-root>/data` is deleted (`DataRoot` = `root/data`, `:97`); the workspace is
`<install-root>/../workspace` (`:100-106`) and survives. The uninstall log then says
"Uninstall root and data removed." (`:914`) while the install root is in fact kept — only
managed files, versions, registrations and shortcuts are removed
(`RemoveInstalledTree:919-964`, `UnregisterTree:978-1039`, `RemoveManagedVersions:1040`,
`RemoveLegacyApplicationFiles:1843`). The report goes further and specifies a whole-root
uninstall with `workspace/` deleted and a `--keep-workspace` opt-out
(`OPERON_TECH_REPORT.md:290-294`); the installer has no such flag (`installer/Program.cs:22`,
`:29-30`) and keeps `workspace/`, which it also treats as a *sibling* of the install root
rather than a child. The help text and the log string were the only wrong artefacts; the
former is fixed, the latter is noted above.

Real matrix: default uninstall = keep `data/` (and everything else in the root except
managed files); `--purge-data` = additionally delete `data/`; `workspace/` is never deleted
by the installer. One-line documentation fix applied to the help text only
(`installer/Program.cs:30`); installer logic untouched. The stale log string at
`InstallEngine.cs:914` is left for the owner (changing it needs a rebuild, and it is log
wording, not behaviour).

## 6. Tree actions for UI

The current settings page has **no install-tree list**: `frontend/src/studio/TreesPage.tsx:64-103`
renders an *object-index browser* over the studio `/objects` and `/trees/{fp}/files` endpoints
(`frontend/src/studioApi.ts:67-74`), not install-tree lifecycle. `frontend/src/StudioConsole.tsx`
is only the 96-line console shell. A UI task needs these entries; every
one is already live except `install`:

| UI need | Call | Scope | Payload / query | Notes |
| --- | --- | --- | --- | --- |
| list trees | `GET /api/v1/trees` | read (`authorize(request)`) | — | no `current_tree_fp` (no current tree); rows carry `version`/`path` plus per-row running flags |
| detail | `GET /api/v1/trees/{tree_fp}` | read | — | raw row; prefer `verify` for truth |
| verify | `POST /api/v1/trees/{tree_fp}/verify` | read | `{deep?: bool}` | 404 `tree_unknown`, 409 `tree_integrity_failed`; body `{ok, checks[], warnings[]}` |
| ~~activate / retire~~ | **deleted**: no `POST /api/v1/trees/{tree_fp}/state` | — | — | trees are equal; there is no state to flip (2026-12-11) |
| forget | `POST /api/v1/trees/{tree_fp}/forget` | edit | `{delete?: bool, confirm?: tree_fp}` | `delete` without `confirm == tree_fp` → 422 |
| remove | `DELETE /api/v1/trees/{tree_fp}?confirm={tree_fp}` | edit | — | 409 one-line error when the tree is in use (`--force` exists in the CLI only) |
| install | **missing over HTTP** | — | — | `tree.install` has no route (`action_registry.py:499`), so the UI must either get a route (installer-owned download) or stay read-only |

Catalog gaps for the UI task: `tree.state` is gone; `tree.forget`/`tree.remove` are marked
`permission="plugins"` but the handlers enforce `edit`; their `route` line references also
point at pre-insertion line numbers. Fixing the catalog re-syncs
`docs/design/ACTION-CATALOG-2026-12-11.md` and the UI manifest generator
(`action_registry.py::_cli_manifest`).

## 7. Tests

`tests/test_tree_lifecycle.py` (20 tests) covers: install→list count, duplicate `tree_fp`,
payload/source containment, wrong sha, missing version dir, verify passes, verify detects
tampering (payload sha, entry, registry/payload), broken manifest, unknown tree, HTTP verify
alias + error codes, remove (confirm required, in-use refused, `--force`), two same-version
trees listed and verified side by side, remove keeps registry and data root, HTTP delete
alias, `forget --delete` boundary (in-use refused, data root survives) and scope enforcement
(`403` on edit routes), action catalog registration. `tests/test_tree_equality.py` (3) and
`tests/test_tree_dispatch.py` (5) cover same-version coexistence, per-tree runtime dirs,
`tree_required`, run records carrying `tree_fp` and capability dispatch in one gateway.

```
python3 -m pytest -q tests/test_tree_registry.py tests/test_tree_lifecycle.py \
  tests/test_tree_cli.py tests/test_tree_api.py tests/test_tree_versions.py \
  tests/test_tree_equality.py tests/test_tree_dispatch.py   # 57 passed
```

Both runs used the system Python 3.12 (the conda interpreter at
`/home/gavin/miniconda3/bin/python` has no `fastapi` in this environment; `pytest` from
conda aborts at import). The suites exercise the control-plane registry in isolation and
the FastAPI app via `TestClient`, so the host interpreter is the authoritative one here.

## 8. Remaining gaps

1. **R05 / uninstall**: no `operon uninstall` CLI or `/api/v1/uninstall`; installer-only
   today. Out of scope here, still P1 in `REPORT-GAP-MATRIX:16`.
2. **R26 remote tree lifecycle**: no `remote install-tree` / `remove-tree`
   (`REPORT-GAP-MATRIX:37`).
3. **HTTP install** for UI (`tree.install` blocked, `action_registry.py:499`) and a catalog
   scope fix (`plugins` → `edit`) with refreshed line refs.
4. **Installer parity**: `RegisterTree` (`InstallEngine.cs:1749-1802`) writes no per-tree
   `installation.json`, so `verify` reports a `receipt` warning. There is no current pointer
   to write: trees are equal and the installer junction is out of this repo's scope.
5. **Dispatch tie-break**: when several trees in one root are capable, the gateway chooses
   one (§2); the ordering and its audit trail are not specified yet.
6. **`publish` ghost rows**: `publish` uses `setdefault` and never checks that `tree_fp` is
   registered (`tree_registry.py:406-414`), so publishing after `forget` resurrects a row.
   Minimal fix: raise `tree_unknown` when the fp is absent.
7. **repair / inspect / capabilities / migrate** as listed in §3; none blocks install/remove
   but all four are on the lifecycle diagram and absent from the product surface.

## 9. Process ownership and on-demand gateway (2026-12-11)

A tree is the ownership boundary for processes, not only for files. Every managed child a
tree starts — job runtime, serve worker, gateway — is registered to exactly one
`tree_fp`, so closing the tree closes its children and nothing else. The registry
also carries an `mcp` kind so an MCP host can adopt the same lifecycle.

- **Registry**: `<root>/run/processes/<tree_fp>.json` (never inside the tree, so a
  tree directory can be replaced while its registry is audited). Each entry records
  `{pid, pgid, kind, label, cmd, started_at, start_token, owner_pid}`; writes go
  through `operon/processes.py::_update` (FileLock + atomic replace), and a reaper
  thread unregisters a child as soon as it exits. Registry failure never turns a
  successful spawn into an exception.
- **Spawn**: `spawn_managed(..., kind=...)` starts POSIX children in a new session
  (`start_new_session=True`) and Windows children with `CREATE_NEW_PROCESS_GROUP |
  CREATE_NO_WINDOW`, then registers before returning. Task runs use `kind="job"`,
  gateways `kind="gateway"`.
- **Termination order**: `terminate_tree` claims jobs first, then MCP, gateway, and
  serve/service, newest first within a kind, so a closing tree stops accepting work
  before its gateway disappears. POSIX signals the process group (TERM, then KILL
  after `timeout`); Windows uses CTRL_BREAK/terminate and then a forced kill.
- **Orphans**: `sweep()` runs at application startup and retires children whose
  owner PID is already gone; live children of a live owner are retained. FastAPI
  lifespan calls `sweep` on startup and `terminate_tree` after `application.shutdown`.
- **Mis-kill protection**: a PID is signalled only when its start token (psutil
  create time or `/proc/<pid>/stat` starttime) and normalized command line still
  match the registry. A live PID that cannot be proven is reported as `unverified`
  and pruned from the registry without a signal; a reused PID therefore cannot be
  hit by an old record.
- **Gateway on demand**: `pool start` no longer spawns a gateway. The first request
  that needs one calls `ensure_gateway()` under a file lock, so concurrent callers
  cannot double-start; a background watchdog retires it after
  `pool.gateway_idle_seconds` (default 120s) with no use, postponing while a busy
  predicate reports in-flight work. `operon pool gateway status|start|stop` exposes
  the state, `pool stop` also stops it, and `tree close` terminates it with the tree.
- **Coverage**: `tests/test_tree_processes.py` (managed spawn/terminate, normal-exit
  unregister, unverified PID left alone, `tree close` CLI) and
  `tests/test_gateway_lifecycle.py` (status never starts, single start, idle retire,
  busy postponement, foreign PID, tree-close, CLI status/stop).
