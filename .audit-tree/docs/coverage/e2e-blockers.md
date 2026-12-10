# E2E blockers — R1 (2026-12-04)

Round R1 ran on fresh root `D:\Operon Studio\Operon-e2e-r1` with
`Operon-Setup-5.12.26.exe` (sha256 `31fc505cdcfde1302727055f938c4c1e302027c31a2c31262db700be7f4b578c`).
Every entry is a real observation, with the command and the verbatim line that
proved it. Fix, then re-run from a brand-new root (R2).

## B1 — cold start is silent for minutes (S1)

- Command: `versions/5.12.26-102a8d005720/runtime/python/python.exe -u scripts/desktop_server.py --workspace <root>/workspace --profile-dir <profile> --frontend <ver>/frontend --port 49620`
- Observed: the process opened the port only after ~3.5 minutes and printed
  nothing before `OPERON_READY`. `tmp/e2e-r1/server4.log` contains only
  `started server process`, `Application startup complete`, `OPERON_READY`.
- Impact: a user (or a CI probe) sees a dead application; N1/N2 of
  `docs/APP-REQUIREMENTS-2026-12-03.md` are violated during the most common
  first launch (profile upgrade + registry load + engine warm-up).
- Fix direction: emit one `OPERON_STATUS` JSON line per phase (profile upgraded,
  library registry loaded, engine ready, listener bound) and document that
  first start reads the release. Do not print the token.

## B2 — closing stdin makes the backend exit with no error (S1)

- Command: same, but with stdin not attached to the host pipe (plain
  `python scripts/desktop_server.py ...` from a shell).
- Observed: exit code 0, no output, no port; `watch_host()` sees EOF and sets
  `server.should_exit = True` before uvicorn starts.
- Impact: a service wrapper (Task Scheduler, CI) reports success while nothing
  is running; the user sees "启动失败" with no reason.
- Fix direction: when the host pipe closes before a `start` handshake, write
  `OPERON_STARTUP_ERROR {"message": "宿主管道已关闭，后端未启动"}` to stderr and
  exit non-zero; keep the current graceful path for a real `shutdown` line.

## B3 — `-X utf8` breaks subprocess decoding (S1)

- Command: same with `-X utf8`.
- Observed (verbatim):
  `UnicodeDecodeError: 'utf-8' codec can't decode byte 0xc3 in position 3937: invalid continuation byte`
  in `subprocess.py` `_readerthread`; the server never binds. The child process
  emitted GBK bytes (Chinese Windows locale) while the parent decoded UTF-8.
- Impact: a UTF-8-mode deployment cannot start on a Chinese Windows host.
- Fix direction: every `subprocess.run(..., text=True)` must pass
  `errors='replace'` (or decode from the child's locale); add one unit test with
  GBK bytes and one `-X utf8` smoke test.

## B4 — library catalogue cannot be served (S3) — blocked by credentials

- Command: `curl "http://127.0.0.1:49620/api/library/catalog?q="`
- Observed: `{"error":{"code":"catalog_error","message":"No library-index release has been published yet."},"detail":"No library-index release has been published yet."}`
- Root cause: the rolling `library-index` release has never been published on
  `github.com/lovegavin/Operon`; this host has no `gh` CLI and no `GH_TOKEN`.
  `scripts/build_library_index.py` + `scripts/verify_library_index.py` produce
  and verify the index locally (smoke-tested against
  `tmp/fix/dist36/operon-library-main-v2.6.15.operon-library.zip`).
- Impact: S3 cannot pass until a maintainer with a token publishes
  `library-index` (index asset) and a `library-v<ver>` release carrying the
  platform bundles. The application-side path then works unchanged.
- Next: publish with `gh release create library-index artifacts/library-index.json`
  and `gh release create library-v2.6.15 --latest=false <bundles>` from CI
  (`library-release.yml` now builds and verifies the index), then re-run S3.

## Non-blockers observed in R1

- `GET /build` is a *remote* route only; local S1 evidence uses `/health` and
  `/api/version` (`{"studio":"5.12.26","build":"102a8d005720"}`).
- POST routes require `x-studio-token`; the desktop bridge gets it from
  `GET /api/bootstrap`. A service wrapper must read that token, not invent one.
- `POST /api/environments/prepare` acknowledged 13 jobs in 1.6 s and returned
  12 queued + 1 installing; this is FIX-092 working in a fresh install.

## R1 outcome and fixes (2026-12-04)

| Blocker | Status | Evidence |
| --- | --- | --- |
| B1 silent cold start | fixed | `scripts/desktop_server.py` emits `OPERON_STATUS` at profile read, profile ready, engine ready and listener bound; `tests/test_desktop_server_lifecycle.py` |
| B2 silent EOF exit | fixed | `--wait-for-host` with closed stdin prints `OPERON_STARTUP_ERROR {"code": "host_pipe_closed"}` and exits 2; before-ready close exits 3 |
| B3 GBK decoding crash | fixed | 24 `capture_output=True, text=True` call sites now pass `errors="replace"`; guard test `tests/test_subprocess_text_decoding.py` |
| B4 catalogue never published | fixed | `library-v2.6.15` and `library-index` releases published through the relay proxy; `GET /api/library/catalog` and the real download path verified (7 344 333 bytes, sha256 match) |
| B5 build id was a random GUID | fixed | `installer/InstallEngine.cs` stamps `versions/<ver>-<sha256[..12]>`; guard test `tests/test_installer_build_identity.py` |
| B6 GitHub unreachable directly | environment | this workstation reaches GitHub only through `127.0.0.1:18080`; the app needs `HTTPS_PROXY` and, for the shared address, `OPERON_GITHUB_TOKEN` (otherwise `GitHub API rate limit reached`). Recorded as a prerequisite in `docs/coverage/E2E-2026-12-04.md`. |

Round R2 therefore starts only from a fresh root and a 5.12.27 payload that
contains every fix above; R1 artefacts stay as evidence, not as a passing round.


## B50 — iOA tunnel runs but carries no traffic (S4, S2)

- Command: `wfp_status`, `wfp_start`, `Test-NetConnection 172.22.148.93 -Port 22`, raw socket test in Python.
- Observed: `ztsmngn.exe` repeatedly starts (7 status=0 lines in `smartvpn/events.log`, ports 12639/12108/53 bound) and dies within about a minute; while port 12639 accepted connections, `ssh lihj@172.22.148.93` and paramiko both raised `TimeoutError` and ping showed 100% loss. The same host answered `SSH-2.0-OpenSSH_7.4` in one window and timed out minutes later with the tunnel process unchanged.
- Impact: S4 cannot connect; the release proxy on 18080 (an SSH tunnel to the same host) is down with it; S2 falls back to direct GitHub.
- Fix direction: this is outside the application — the iOA client needs a fresh authentication; keep `wfp_start` retries and treat the host as reachable only when the SSH banner arrives.

## B51 — GitHub release assets are throttled on the direct path (S2)

- Command: `GET https://github.com/.../Operon-Setup-5.12.55.exe` with `Range: bytes=0-1048575` from Python.
- Observed: `HTTP 206`, 1,048,576 B in 24.9 s ≈ 42 KB/s; the update download therefore advanced to 177,809,024 B over ~20 min and then stalled at 4 KB/s. The same request through `127.0.0.1:18080` refused the connection because B50 had killed the tunnel.
- Impact: a 333 MB payload or a 405 MB setup cannot be downloaded in a reasonable time; S2 cannot complete from this host while the proxy is down.
- Fix direction: retry when B50 is resolved (proxy path), or seed the asset cache locally and let B46 resume from the retained `.part`.

### B52 — Windows conda environments inherited the desktop proxy and failed every solve

The environment installer handed `os.environ` straight to micromamba. When the
launcher shell still carried `HTTPS_PROXY=http://127.0.0.1:18080` (the GitHub relay
tunnel), libmamba ignored `NO_PROXY` and answered
`Failed to connect to conda.anaconda.org:443 over proxy 127.0.0.1 after 0 ms`
for every package, so `antifold` failed while `conda.anaconda.org` was reachable
directly. `_mamba_env` now drops the six proxy variables unless `OPERON_ENV_PROXY`
opts a site back in, matching `_package_no_proxy` for pip.
Fixed in the 5.12.56 tree; verified on 5.12.55 by patching the installed runtime
copy and watching `antifold` reach `installing`.
### B53. Environment pip fallback ignored an HTTP 403 mirror response (5.12.55 round)

`operon/environment_install.py::_index_fallback_worthwhile` only regarded
"not found" style errors as a reason to try the next index. The tuna mirror
answered `403 Client Error: Forbidden` for `biotite-0.38.0-cp311-cp311-win_amd64.whl`
while installing `antifold`, so every retry hit the same mirror and the install
failed. Fix: treat `Client Error: Forbidden`, `HTTP error 403` and
`HTTP error 451` as fallback-worthy. Verified by `antifold` becoming ready.

### B54. A silent conda solve was killed by the transfer stall (5.12.55 round)

`micromamba install` printed nothing while libmamba walked the dependency graph
for `antifold`; the 60 s transfer stall aborted it with
`made no file progress or output for 60s; aborted instead of waiting for the 0s limit`.
Fix: conda calls pass `stall=CONDA_STARTUP_SECONDS` (1800 s) and the `--clone`
step uses the same allowance. Verified by `antifold`, `boltz` and `core` reaching
`ready` on the repaired install.


### B55. `esm3` failed on the 5.12.55 install (5.12.55 round, environment side)

On the 5.12.55 S1 tree `esm3` ended `failed` while `esmfold` and later
environments continued; the failure was contained but leaves S5 short of a
second full queue in that round. The 5.12.56 tree re-queues `esm3` from scratch
through the managed installer; it is not claimed as fixed until that run ends.

### B56. `environments/prepare` reports a transport error after dispatching the work (5.12.56 round)

`POST /api/remote/{key}/environments/prepare {"names":["esm3","esmfold"]}` answers
`422 {"message":"The RPC daemon connection failed after dispatch; it is not replayed","code":"remote_transport_error"}`,
yet the remote daemon does start both preparations: a remote `ps` right after the
call shows `.staging-esm3-.../bin/python -m pip install ... torch==2.6.0` and the
`esmfold` staging process. The desktop treats this as a failure, so the UI cannot
confirm what actually started. Reproduce: connect a 5.12.56 desktop to a 5.12.56
managed server, call `environments/prepare` for any stale name. Mitigation used:
inspect the daemon side (`ps`, environment logs) instead of trusting the 422.
Root cause is in the RPC dispatch path (`operon/remote/server.py`, method
`environments_prepare`), not in the environment installer.

### B57. Managed install leaves `server.json` on the previous build (5.12.56 round)

`POST /api/remote/{key}/install {"force":true}` installed 5.12.56 into
`managed-v1/code-7dfb1cf7d79e661e72d2` and the installer log ends with
`Successfully installed operon-studio-5.12.56`, but `/public/home/lihj/Operon/server.json`
still named `code-826ca4f2edc3ce58476b` (5.12.55, build `fa65216f...`). The next
`connect` was rejected with `422 stale_build` and a hand-run of
`python -I -m operon.remote.installation register --base /public/home/lihj/Operon
--app-dir .../code-7dfb1cf7d79e661e72d2 --build '<identity>'` fixed it; the stale
daemon PID 150280 had to be killed by hand as well. Fix direction: run the
registration step after a version-changing install and retire the previous daemon
as part of provisioning.

### B58（2026-12-05）core 环境在 Windows 声明了无 win-64 构建的 fpocket

- 现场：`library/environments/core/environments.json` 的 conda 依赖含 `fpocket>=3.1`；
  `micromamba install` 报 `conda packages have no build for this platform: fpocket>=3.1`，
  5.12.57 自动剔除该包并重试成功（`core.log` 同段落有 `critical libmamba Could not solve for environment specs`）。
- 影响：用户可见一条"失败"消息，安装耗时多一轮求解；不是致命缺陷。
- 定性（2026-12-05 复核）：这是**信息性提示，不是安装失败**——运行时代码已经
  在 `operon/environment_install.py::_install_conda_packages` 里捕获
  `no build for this platform`，把该包加入 `skipped`、写
  `<staging>/.operon-conda-skipped.json` 后用剩余依赖重试（5.12.57 core 正是这样装完的，
  日志同段有 `critical libmamba Could not solve for environment specs`，随后重试成功）。
- 遗留：声明层仍可在下一版库里按平台门控（win 不声明 `fpocket>=3.1`，或提供 win 轮子），
  把用户可见的这条提示消掉。这需要重新发布算子库，不阻塞 E2E。


## S1 5.12.63 结果（2026-12-06 01:30）

- 安装（18.9 s，D 盘 scratch，安装态自有 profile）→ health 5.12.63/build `14eca5ae7d23` → 库 `main-v2.6.19` → core ready（receipt `910a353c…`）→ MCP `tools/list` 147 → describe 作业 `20261205T172823-5d52764a` **complete**（0.54 s，stats mean 2.375/std 1.672386 与所读矩阵一致）。
- 说明：core 复用 5.12.62 已装好、spec 相同的环境（`core/python.exe` 布局）；本轮验证的是应用/作业/工具链，非环境从零安装。CSV 行样例布局使首列 sample 被 label-encode，describe 统计仍自洽。
- 遗留：S3/S6/S7 独立复验、库四段 verify、远端显式报错。

## 2026-12-06 03:35 新增（5.12.64 窗口）

- **B110（待修）**：`RemoteManager.connect` 在 install/连接线程存活期间对并发 connect 持续返回 422“此服务器正在连接或准备环境。”，窗口上限 `CONNECT_CEILING = 45*60` 秒；脚本无法区分“安装仍在进行”与“事件泄漏”。影响：远端升级后立即连接可能被挡最长 45 分钟。
- **S4 远端作业（5.12.64）未完成**：`POST /api/remote/{key}/trust` 在 S4 脚本调用中返回 422（body 未捕获）；独立 probe 在同一 workspace 曾 trust 200 + connect 200。需按服务端返回码区分 422 具体 code（busy 还是 host_key 过期）并复现。
- 远端 5.12.64 managed 部署本身完成（code/env `e8bc939d…`），依赖安装的 scanpy/arch/RNA/umap/xgboost/pyarrow/bgen 失败属镜像构建限制。
