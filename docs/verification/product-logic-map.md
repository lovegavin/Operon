# Product logic map — Operon Studio 5.12.78 / library main-v2.6.24

Scope: every state machine the desktop application, the local library and the remote
agent actually implement. Each chain is written as
`input → state change → observable evidence → known failure modes`.
“Observed” = reproduced on r9 (clean-r9, port 53970) or remote r9; “code read” =
read in the installed copy but not yet exercised; “unverified” = no evidence yet.

## 1. Install and boot

1.1 Installer (`Operon-Setup-5.12.78-r8.exe`) unpacks the payload into
`<install-dir>/versions/<version>-<build-sha>` and records
`operon-install.json {version, build_sha256, profile_id, install_dir}`.
Evidence: `result-r9.json status=installed`, version dir `5.12.78-19fdcd04f75b`.

1.2 Launcher starts `current/scripts/desktop_server.py` with a per-instance
`--port`; the server prints `bootstrap JSON` to stdout for the desktop shell and
listens on all interfaces. `GET /health → {status, build}`.
Failure modes observed:
- No listener when two servers share one workspace (single-instance lock waits).
- Server dies with the parent shell if started through a job/pipe (`hold_591.py`
  keeps stdin open); detach with `DETACHED_PROCESS`.

1.3 Bootstrap: first `GET /api/bootstrap` returns `{token, agent_config {command,
args, env}, catalog, paths}`; **all mutating routes require the token header
`X-Studio-Token`** (otherwise 403).

1.4 First boot installs the bundled base library from
`versions/<ver>/library/base/operon-library-main-<v>.operon-library.zip` through
`POST /api/libraries/install {path}` (server-side file path).
Evidence: `/api/libraries → main-v2.6.24 sha c3545862…, 1079 operators, 111
readers, 1190 descriptors`.

## 2. Library install / registry

2.1 Bundle format: zip with `library.json`; `format=operon.library`,
`bundle_format=1`, `library_version`, `minimum_application`, `packages[]`.
A legacy bundle (no `bundle_format`, e.g. the 29.9 MB 2.6.24 built by the old
`release_library.py`) is rejected as `LegacyLibrary` and first boot silently
skips it (only a warning to the server log).

2.2 `POST /api/libraries/install` behaviour:
- already installed same name+version+sha → `installed:false, idempotent:true`
  and the catalog is NOT rebuilt (cheap; returns 1190 descriptors).
- different sha → replaces the entry (delete old registry entry first).
- `minimum_application` > app version → rejected (`minimum_application` gate).
- the registry lives in the profile (`<profile>/libraries.json`), so wiping
  `workspace/*` alone leaves a **dangling install record** → `/api/resources`
  then 500 with `ImportError: No module named 'operon_core'`.

2.3 Registry → catalog: descriptors (1190) are re-parsed for
`/api/operators`, `/api/readers`, MCP `tools/list` (147) and the remote
`/library/check` inventory. `catalog.digest` is stable for identical bundles.

## 3. Operator/reader registration

3.1 Operators declare code + `parameters.json` + Markdown; readers are
`CsvReader`, `TableReader`, … with `dims/labels/args/location`.
3.2 `POST /api/workflows/prepare` returns nodes/edges/inputs for a graph without
execution (this is S3’s contract: 200 + `nodes`/`edges`/`inputs`).
3.3 Unknown operator in a job → 422 `unknown_operator`; a graph whose node needs
a missing environment is still preparable but not runnable (see 6.2).

## 4. Environment lifecycle (local)

4.1 States: `missing → queued → installing → ready | incomplete | failed`.
`incomplete` = staging complete but `dependency_ready=false` (observable in
`progress.detail`); `failed` carries the verbatim command tail in `progress.detail`.
Linux-only environments report `missing` with a platform note on Windows.

4.2 `POST /api/environments/prepare {names[], force?, dependencies?}`:
- names omitted → plan-driven list; explicit names → exactly those.
- per name the queue serialises (single runner); a second prepare while
  running/queued returns the same job, and a **ready** name returns
  `{job:null, status:"ready", skipped:true}` without touching the environment
  (fix in 5.12.78; on r9 observed `skipped:true, started_at` unchanged).
- `force:true` re-creates the staging directory; without it a ready
  environment is never reinstalled.

4.3 Install sequence inside one environment: create `<env>/staging-<hash>` →
remove staging if force → `micromamba create -p staging -c conda-forge -c
bioconda ... python=<v>` → pip requirements (`_pip_env`, proxy-sanitised) →
torch step (`torch_cpu` official index, or `torch_cuda` through
`CUDA_INDEX_CATALOG`) → probe imports (`-X utf8 -c import ...` in a subprocess)
→ atomic rename to `<env>/<name>` → state `ready`.
Failure modes observed on r9:
- Windows WFP/tunnel hijacked python traffic to a dead `127.0.0.1:12650`
  proxy → micromamba/pip stalls with sockets ESTABLISHED but zero bytes; not a
  product bug, mitigated by direct connection.
- `download.pytorch.org/whl/cpu` index points wheels at `download-r2.pytorch.org`
  (Cloudflare) whose TLS handshake times out → torch never downloads. Mitigated
  locally by `OPERON_WHEELHOUSE` (server-side, not a released feature).
- `torch_cuda` mirrors (aliyun/sjtu/bfsu) throttled to ~90 KB/s; direct
  CloudFront is 2.6–9 MB/s.

4.4 `POST /api/environments/{name}/cancel` → `{cancelled:true}` (running job
aborted, state returns to missing/queued); `POST /api/environments/retry`
(no name) is 405, the correct route is `/api/environments/{name}/retry`.

4.5 `GET /api/environments` = `{root, manifest, environments{}, operations[]}`;
`environments[name].progress` carries `phase, detail, bytes, files, started_at,
command`. A snapshot can be slow (>15 s) while an install is running because
the plan imports heavy dependencies.

## 5. Resource lifecycle

5.1 Declared in `library/seed/src/task/step/steps/resources.json`:
`units[{name, files[]}], expected_files[], downloads[], install, platforms,
link_only`. `check_resource` in the library is **platform-agnostic**; the app
applies `platforms` in `resource_api` (5.12.78).

5.2 States: `ok` (all declared files present) · `partial` (some units absent;
`missing[]` lists the absent unit/file names) · `missing` (nothing on disk) ·
`linked` (external tree linked) · `unsupported` (platform policy: vina on
Windows). `download_supported=false` for `link_only` and platform-limited
resources; `download` on those → 409.

5.3 Download: `POST /api/resources/{name}/download {overwrite?, unit?}` →
`{job}`; job runs a driver that fetches units, verifies size/sha, writes under
`<storage>/resources/<name>`; `cancel` aborts and leaves `partial`.
`alphafold2_code` is intentionally link-only (`downloads: []`); `link` mounts an
existing checkout (`/api/resources/alphafold2_code/link {source, replace}`).

5.4 Known defect (2.6.24): `proteinmpnn` layout — before 2.6.24 the manifest
expected `<root>/vanilla_model_weights/...` while downloads wrote
`<root>/ProteinMPNN/vanilla_model_weights/...`, so the operator could not
resolve weights while the resource still reported a gap-less `partial`.
2.6.24 drops the `ProteinMPNN/` prefix and the install hints clone into `<root>`.

## 6. Jobs

6.1 `POST /api/jobs {graph, base_dir?}` → `202 {job_id}` when every node’s
environment is ready; runs the workflow, emits staged reports/figures.
6.2 Pre-flight: unknown operator → 422; a known operator whose environment is
not ready → 409 `environment_not_ready` (verbatim includes the env name).
6.3 `POST /api/jobs/{id}/cancel` (or DELETE) → `{cancelled:true}`; `GET
/api/jobs` no longer lists the id; terminal cancel also drops the registry entry
(fixed 5.12.78; earlier entries lingered as `cancelled`).
6.4 Artifacts: `GET /api/jobs/{id}/artifacts` lists
`refs/job/{id}/stage_<n>-<hash>/{path, artifact_id, bytes}`; `?path=` downloads
one file; an `export_results` step produces an `exported_files` wrapper JSON
whose `files.data` points at the real CSV (the e2e S7 must unwrap it).

## 7. Remote agent

7.1 Profile: flat `ConnectionProfile {name, host, port, username, auth:
"password"|"key"|"agent", key_path, python, environment:
"existing"|"managed", managed_root, workspace}`; `id` generated server-side.
7.2 `POST /api/remote/profiles/{id}/install` requires a trusted host key:
without trust → `{running:false, code:"host_key_required", fingerprint}`.
`POST .../trust {fingerprint}` → `trusted:true`; then install uploads
program/source, runs `setup.py`, installs `operon-studio-5.12.78` and starts the
remote service; `/setup` reports `running` + log lines.
7.3 `connect` launches an SSH session that spawns the remote `operon.remote.server
--serve --workspace .../workspace`; on a code/library mismatch it returns 422
`stale_build`; otherwise `POST .../build` reports
`local/remote source_sha256, library sha, catalog digest` and `matches:true`.
7.4 `POST .../library/check` compares per-operator code/declaration shas;
`missing`/`changed` must be 0 for a healthy deployment.
7.5 `POST .../environments/prepare` starts a daemon thread per name — the API
returns `{started, jobs}` immediately and the environment snapshot is refreshed
in the background (`stale:true` marks a stale cache). **Known defect**: if the
thread raises early (managed root not a Path, missing staging parent) the
`except` calls `mark_failed(name, root, exc)` which itself raises (wrong
argument/type), so the state silently falls back to `missing` with an empty log.
That is why “prepare returned a job id but the environment vanished” — not a
queue bug, a lost exception path.
7.6 Remote S1–S8 use the same app contracts, but `base_dir` must be the remote
workspace relative path.

## 8. E2E judgement (what “green” means)

S1 instance shape: health/build, exactly one bundled library c3545862…, 1079/111,
0 jobs, 0 saved workflows, 11 supported environments missing (fresh), install
workspace under clean-r9.
S2 library install: 200/installed or idempotent, name/version/sha match, 1190
descriptors, no re-parse on idempotent.
S3 prepare: two real graphs → 200 + nodes/edges/inputs.
S4 environments: prepare all 11 supported; core ready; ready-core re-prepare →
`skipped:true, job:null` and `started_at` unchanged; other 10 → ready or verbatim
failure recorded.
S5 resources: 20 accounted, status ∈ {ok,partial,missing,unsupported}, vina is
unsupported with platform flags, any supported `partial` has named gaps.
S6 MCP: `initialize → tools/list` over stdio → 147 tools.
S7 real job: submit CSV graph (stats + export_results) → job complete → console
min/max/mean/std equal numpy within 1e-3 → artifact wrapper unwrapped to CSV.
S8 cancellation: download accepted → cancel → `partial`; cancel unknown job → 404.

## 9. Failure-mode index (observed in r5–r9)

| symptom | chain | class |
|---|---|---|
| first boot: /api/libraries empty | 2.1 bundle_format missing (legacy zip) | code/data (fixed by rebuilding with builder 1.0.4) |
| /api/resources 500 ImportError operon_core | 2.2 registry left behind after workspace wipe | operational; code prints bare traceback |
| prepare returns job but env vanishes | 7.5 lost exception in remote daemon | code defect (unfixed) |
| prepare on ready reinstalls env | 4.2 no ready check (fixed) | code defect |
| vina: status partial, missing [] | 5.2 status not platform-aware (fixed) | code defect |
| torch_cpu never downloads | 4.3 official index → download-r2 TLS | environment |
| pip/micromamba stalls at 0 B | 4.3 WFP dead proxy 12650 | environment |
| install job returns id, never completes | 6.1 pip/conda child silent | environment |
| /api/environments slow | 4.5 plan import heavy deps | known limitation |

## 10. Open questions for review

- Should `GET /api/environments` stream plan states instead of blocking on the
  full plan import?
- Should `prepare` with explicit names verify the manifest first (so a run
  stops on a missing name rather than queueing nothing)?
- Should `download` refuse when `status=unsupported` before starting a job
  (current code rejects only link_only/empty downloads)?
- Should remote `environment_prepare` surface worker exceptions as
  `failed` with the traceback (it currently loses them)?
