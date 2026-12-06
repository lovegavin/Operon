# Defect fix log (FIXLOG)

Auto-collected from `docs/coverage/e2e-blockers.md`, one row per defect id. Status is keyword-classified from the source line; authoritative detail stays in the blockers document and `workspace/tmp/needs-rerun-progress.md`.

| ID | Source line | Status |
|---|---|---|
| B1 | ## B1 — cold start is silent for minutes (S1) | open/record |
| B2 | ## B2 — closing stdin makes the backend exit with no error (S1) | open/record |
| B3 | ## B3 — `-X utf8` breaks subprocess decoding (S1) | open/record |
| B4 | ## B4 — library catalogue cannot be served (S3) — blocked by credentials | open/record |
| B5 | \| B5 build id was a random GUID \| fixed \| `installer/InstallEngine.cs` stamps `versions/<ver>-<sha256[..12]>`; guard test `tests/test_installer_bui | fixed |
| B6 | \| B6 GitHub unreachable directly \| environment \| this workstation reaches GitHub only through `127.0.0.1:18080`; the app needs `HTTPS_PROXY` and, f | open/record |
| B46 | - Fix direction: retry when B50 is resolved (proxy path), or seed the asset cache locally and let B46 resume from the retained `.part`. | open/record |
| B50 | ## B50 — iOA tunnel runs but carries no traffic (S4, S2) | open/record |
| B51 | ## B51 — GitHub release assets are throttled on the direct path (S2) | open/record |
| B52 | ### B52 — Windows conda environments inherited the desktop proxy and failed every solve | open/record |
| B53 | ### B53. Environment pip fallback ignored an HTTP 403 mirror response (5.12.55 round) | open/record |
| B54 | ### B54. A silent conda solve was killed by the transfer stall (5.12.55 round) | open/record |
| B55 | ### B55. `esm3` failed on the 5.12.55 install (5.12.55 round, environment side) | external |
| B56 | ### B56. `environments/prepare` reports a transport error after dispatching the work (5.12.56 round) | open/record |
| B57 | ### B57. Managed install leaves `server.json` on the previous build (5.12.56 round) | open/record |
| B58 | ### B58（2026-12-05）core 环境在 Windows 声明了无 win-64 构建的 fpocket | open/record |

Status: `fixed` = code fix/tests or shipped artifact is referenced; `external` = network/platform/licence limit; `open/record` = reproduced or recorded only.

## 2026-12-05 手工补记（生成器之外的修正）

| ID | 状态 | 证据 |
| --- | --- | --- |
| B53 | fixed | 5.12.56 起环境安装 HTTP 403 走 `pypi.org/simple` 直连回退，干净轮环境安装不再出现 403 循环 |
| B54 | fixed | `stall=CONDA_STARTUP_SECONDS`；`esm2` 冒烟 `python -c "import esm, torch"` 通过 |
| B56 | fixed | 5.12.57：snapshot 复制剔除线程对象、ControlLoop 回 framed error；远端 `environments/prepare` 200 |
| B57 | fixed | 5.12.57 远端升级后 `/build` `matches=True`，`server.json` 与 build id 一致 |
| B58 | fixed/note | core 环境跳过无 win-64 构建的 `fpocket`，其余依赖装成（`docs/coverage/e2e-blockers.md` B58 记为记载项） |
| B59 | test-harness only | `tests/e2e-remote` 把 client 放进 server 线程组，900 s 超时导致 `remote_transport_error`；产品行为无缺陷，已在文档记录 |
| B60 | fixed | 5.12.57 pip 传输停滞检查（6 GB/6 分钟可调），12 个环境装成 |
| B61 | external | `172.22.148.93:22` 不可达（iOA 隧道无上行），属网络环境 |


## 2026-12-05 阶段二 P0（可验证的工程卫生）

| ID | 状态 | 证据 |
| --- | --- | --- |
| B62 | fixed | 应用版本单一来源：`operon/__init__.py::_version()` 源码读 `pyproject.toml`、安装态读 `importlib.metadata`；`tests/test_version_source.py` 6 passed；`scripts/check_version_consistency.py` 实跑 `version consistent: 5.12.57` |
| B63 | fixed | 前端布局单一解析器：`src/web/profile.py::resolve_frontend`（desktop shim/pool/settings 共用），安装态 `frontend/` 与源码态 `frontend/dist` 两路径都有测试；`tests/test_frontend_resolver_usage.py` 5 passed |
| B64 | fixed | registry 维护：锁移到 `operon.client.data_directory()` 状态目录；单条 route 错误不阻断其余写入；`stale_indexes()` + `OPERON_REGISTRY_STRICT=1` 启动拒绝 + `OPERON_REGISTRY_AUTOBUILD=1` 自动重建；`tests/test_registry_maintenance.py` 7 passed |
| B65 | fixed | 发布门禁脚本化：`scripts/release_gate.py`（版本/摘要/干净安装/health/库/core 环境/真实 workflow）与 `--tag` 发布资产下载校验；`scripts/verify_published_assets.py`；5.12.57 两轮报告 `docs/coverage/release-gate-2026-12-05.json`、`...-published.json` |

## 2026-12-05 环境与覆盖收尾（5.12.57 最终安装）

- 9 个 Windows 支持环境全部 ready 且冒烟通过（antifold/boltz/esm3/esmfold/ligandmpnn/openfold/openmm81/proteinmpnn/rfdiffusion）；`rfdiffusion` 的 `models/Complex_beta_ckpt.pt`（985,708,402 B）经资源下载接口（operation `94a0ab8dfc924417b75a8d87d7969c4e`）真实下载完成，resource `present=true`、`missing=[]`，解释器 torch 2.3.1+cu121/numpy 1.26.4 冒烟通过。证据：`workspace/tmp/clean57/env-watch9.json`、`docs/coverage/STATUS-2026-12-05.md §11`。
- openmm81 冒烟最初记 `missing_interpreter`，实为 venv 布局（`Scripts/python.exe`）而非缺解释器；改用该路径实测 openmm 8.1.1 / numpy 1.26.4 通过，记录已更正。
- 覆盖审计刷新（最终安装 registry）：`tasks 148 / readers 111/111 / operators 1079/1079 / missing 0`，产物 `docs/coverage/coverage_matrix.md`、`gaps.json`。



## 2026-12-05 全量缺陷排查（bug sweep，5.12.57 源码树）

| ID | 状态 | 证据 |
| --- | --- | --- |
| B66 | fixed | 下载看门狗只触发一次、不随数据刷新：`operon/github_release.py::_stream_to_part` 的 `threading.Timer` 改为监控线程 + `stop` 事件，仅"距最后一块超过 stall"才关闭响应；回归 `tests/test_github_release_client.py::test_slow_but_progressing_download_is_not_aborted`（2 KB/1.6 s 通过 1 s 窗口不中断），21 passed |
| B67 | fixed | 服务器忽略 Range 返回 416 时无限重试：新增 `_ResumeRejected`，删除 `.part` 后从零重传（`min(2*attempt,10)` 退避），到上限抛 `Offline`；回归 `test_rejected_resume_range_restarts_from_zero`（`seen == ['bytes=40-', '']`） |
| B68 | fixed/test-hygiene | `tests/sop/test_plot_artifacts_sop.py`、`tests/test_agent_canvas_loop.py` 依赖本机已装 `core` 环境：改为 `resolve('core') is None` 时 skip（4 条），保留真实执行路径 |
| B69 | fixed/test-contract | `operon/guides/bootstrap.md` 8772 B 超过 `tests/test_agent_guidance.py` 的 4000 字符上限：重写为 3501 字符（保留图契约/交付物/判定/失败分类/pitfalls），`guide()` 逻辑未改 |
| B70 | fixed/performance | registry `maintain('check')` 每次 `scan_sources` 194.8 s：新增 `source_fingerprint()`（stat-only）+ `.registry-state.json` 缓存，命中即返回；实测 200.91 s → 2.92 s；`tests/test_registry_fast_check.py` 4 passed |
| B71 | fixed/performance | `operon/plugins.py::_catalog` 每次 deepcopy catalog 并重建 1190 条 `catalog_entry`（启动 80 次请求累计 ~50 s）：按 `(generation, id(catalog))` 缓存；`create_app` 冷 83 s → 同 data_dir 二次 1.64 s |
| B72 | fixed/performance | `operon/library_location.py::source_root` 反复解析 checkout 根（8578 次 ~13 s）：模块级缓存 + `clear_source_root_cache()` |
| B73 | fixed | CLI/MCP 上下文载荷缺 `selection`：`operon/documents.py::context` 返回体新增 `"selection": {**presence, "nodes": sorted(selected), "edges": sorted(selected_edges)}`；`tests/test_sdk_agent.py::test_selection_scope_and_ui_revision` 通过 |
| B74 | fixed | `/api/agent/sessions` 刷新持锁导致 MCP 会话关闭后 GET 超时：`src/web/agent_api.py` 改为 `Thread(target=refresh, daemon=True)` + `_refresh_pending` 去重（非阻塞）；`tests/test_agent_transports.py` 从 60 s 超时变为通过（110.99 s） |
| B75 | documented+test-hygiene | 干净机器未安装 `core` 环境时，任何作业提交都 409 `environment_not_ready`（`operon/readiness.py:369`，`library/seed/operon/environment_assignments.json` 默认 core）：`docs/api_quickstart.md` 增前置条件（`operon environment prepare core`）；第三方示例测试在 `resolve('core') is None` 时 skip；用真实已装 core 解释器（`OPERON_ENV_CORE=<...>/core/python.exe`）实跑 `tests/test_agent_guidance.py` → 5 passed（教程示例真实完成） |

| B76 | fixed | plugins catalog 缓存键用 `(generation, id(catalog))`，对象被回收后 `id()` 复用会跨测试错命中：改为强引用身份 `cache[1] is catalog`（`operon/plugins.py::_catalog`）；`tests/test_plugin_refresh.py` 9 passed |
| B77 | fixed/test-hygiene | Windows 默认 GBK 解码导致 `tests/test_packages.py::run_worker` 读 `run_summary.json` 抛 `UnicodeDecodeError: 'gbk' ...`、子进程 UTF-8 输出乱码：`read_text(encoding='utf-8')` + `subprocess.run(encoding='utf-8', errors='replace', env={PYTHONUTF8:1,...})`；`tests/test_plugin_refresh.py` 9 passed |
| B78 | fixed/test-hygiene | headless 三例：SSH 图 `base_dir` 相对路径被拒（产品要求绝对本地路径，测试图改用绝对路径）；release pin 迁移测试按真实 `operon/bundled_history.json` 重建迁移证据；`tests/test_headless_application.py` 在有 core 环境下通过 |
| B79 | fixed | `prepare`（`src/web/service.py::prepare_graph`、`operon/application.py::prepare`）误调 `job_paths.require_absolute_base`，使 ssh manual 模式对相对 `base_dir` 的元数据 prepare 报 422；删除该调用（绝对路径规则只应作用于 validate/launch 的远端拷贝）；回归 `test_context_only_remote_prepare_does_not_connect_install_or_execute` 1 passed |
| B80 | fixed | `operon/pins.py::released_replacements` 比较 `pin.version == implementation.version`（包版本，operon-core 已升 1.0.4），而 pin 记录的是算子版本 1.0.0，导致 v0.5.1→v1.0.0 迁移永不命中、422 `Unresolved pins`；改为 `pin.get('version') == new.get('version')`；新增 `tests/test_pin_validation.py::test_released_replacement_compares_operator_version_not_package_version`；`test_headless_submission_preserves_released_pin_migration_evidence` 1 passed |
| B81 | fixed | pin 解析在 `released_replacements` 未命中时回退选 `default_lane()` 的第一个候选（可能选成错误实现），使显式旧 pin 在解析阶段被静默替换；改为"请求版本能对上候选算子版本则优先该候选，否则只接受 code_sha 与请求完全一致的候选"（`operon/pins.py::resolve` 的 lane 选取） |
| B82 | fixed | `operon/registry.py::maintain("build")` 在 route 报错时仍写 `.registry-state.json`，后续 `check` 命中缓存返回 `route_errors: 0`，把失败 route 永久隐藏；改为 `route_errors` 非空时不写状态文件并记 warning；回归 `test_route_errors_do_not_cache_the_source_fingerprint` |
| B83 | fixed | registry 严格守卫只有"报错"没有"自愈"：新增 `OPERON_REGISTRY_AUTOBUILD=1`（`check` 发现指纹不符即自动 `build`，仍走文件锁）；`tests/test_registry_maintenance.py` 16 passed；`docs/design/BACKWARD_COMPATIBILITY.md` §8.3 登记 |
| B84 | fixed | `operon/environments.py::EnvironmentStep.run` 只转发 bridge stderr 末 4 行，算子自身 stdout（如 `[describe] form …`）被丢弃；`run_step/_run_step` 增加 `console` 参数并转发 `completed.stdout`；新增 `tests/test_environment_console.py`；`test_shared_services_permissions_frozen_values_and_artifacts` 1 passed |
| B85 | fixed | `tests/test_agent_transports.py` 的 MCP 子进程未安装 `mcp` 导致 `KeyError: 'mcp'`：测试环境安装 `mcp 1.30.0`，transport 用例通过 |
| B86 | fixed | 5.12.58 首版安装包内 `operon/environments.py` 早于 B84 修复（wheel 构建时间 23:15 vs 修复 23:47，安装后用 `inspect.signature(EnvironmentStep.run)` 检查 `console` 参数为 False）：重建 wheel/payload/setup（payload `893e7c216975…` 332,870,226 B、setup `559707f9a956…` 404,647,790 B），并替换 v5.12.58 发布资产；发布门禁安装后校验 `console` 参数存在 |
| B87 | fixed | 发布门禁 `scripts/release_gate.py` 的环境准备等待默认 900 s，`core` 在慢网下（micromamba 555 MB/2 GB）超时 → `environment 'core' did not become ready`；新增 `--env-timeout`（默认 2400 s），门禁重跑用 3600 s |
| B88 | fixed | v5.12.58 发布资产里 `Operon-Setup-5.12.58.exe` 上传中断未落盘（release 仅 zip+SHA256SUMS，而 SHA256SUMS 仍列 setup 哈希）：`fixpublish558.py` 删除并重传三资产，`verify_published_assets --tag v5.12.58` 复核 |

| B89 | fixed | 安装态 profile 固定落在 `C:\Users\<user>\.operon`（`src/web/profile.py` 的 isolated 分支用 `Path.home()`），违反"禁止使用 C 盘"约束：`operon/installation.py` 新增 `home_root()` 读取 `operon-install.json` 的 `home` 字段（安装时 USERPROFILE），`src/web/profile.py` 用 `home_root(installation) or home`；安装器 `installer/InstallEngine.cs` 写入 `home`；回归 `tests/test_isolated_install.py` 28 passed（新增 `test_marker_home_keeps_state_on_the_install_drive`、`test_relative_marker_home_is_rejected`） |
| B90 | fixed/test-hygiene | `tests/test_isolated_install.py::test_product_marker_owns_its_profile_without_adopting_other_product_state` 的 `for older in ('.operon', '.operon')` 重复同一路径，第二次 `mkdir` 抛 `FileExistsError`（HEAD 即存在，属测试缺陷）：改为 `('.operon', '.other-product')`，验证不吞并其他产品状态 |
| B91 | fixed | 安装器 work 目录默认 `%LocalAppData%\Operon\Setup`（C 盘，解压/日志数 GB）：`InstallEngine.cs` 支持 `OPERON_SETUP_WORK` 覆盖；`scripts/release_gate.py` 的 `_pin_scratch` 追加 `USERPROFILE/LOCALAPPDATA/OPERON_SETUP_WORK` 到 `<workdir>/scratch` 并给 setup 传 `--no-register`（不写桌面/开始菜单），实现门禁零 C 盘写入 |
| B92 | fixed | `operon/environments.py` 的环境步骤在未显式设置 `output` 参数时不注册结果（`ctx.written_outputs` 为空），runner 抛 `declared output 'diversity' but did not register it`；根因是 bridge 的 `env_worker` 只在 `params["output"]` 存在时序列化表单：代理现在把 `output` 解析为 `ctx.step_params.get("output") or self.name` 后显式写入 params（兼容旧 bridge），并在请求里带 `output_name`；`tests/test_environment_step_output.py` 2 passed、`tests/test_microbiome.py` 11 passed |
| B93 | fixed | `EnvironmentStep.supports_streaming` 固定 False，与 SDK 声明类 `'stream' in resources.memory_modes` 不一致；改为按 `memory_modes` 置位，并实现 `run_stream` 显式报错（不静默走全量）；`tests/test_microbiome.py` 的 streaming 断言通过 |
| B94 | fixed | run 目录契约回归：`src/web/service.py::_run_skeleton_dir` 返回 `results/<key>` 而契约是 `runs/<key>`（run.json/job.json/graph.json/parameters.json/plugins.lock.json/logs/README.txt），`_job_output_dir` 又嵌套了 `results/`；拆分 `_run_skeleton_dir`(runs)/`_run_job_dir`(results，worker `--run-dir`)，`_job_output_dir` 返回运行目录本身，`_run_payload` 的 results/metadata 相对 `self.root`；provenance 的 `version` 改回算子版本并单列 `package_version`；`tests/test_run_skeleton.py` 5 passed |
| B95 | fixed | `InterfaceAlanineScanStep` 输出仅 3 个 statistic 列，而契约（`tests/test_interface_contracts.py` BE-01）要求 5 个（含 `excluded`、`replicate_conflict`）：输出加两列（gly→ala 排除标记、copy-replicate 最大符号冲突率），schema/labels 同步；`tests/test_interface_contracts.py` 12 passed |
| B96 | fixed | `MetaphlanProfileMergeStep` 描述承诺"concat sample columns"，但实现默认按样本名合并（两 profile 同名样本被折叠）：新增 `duplicate="concat"`（默认，首 profile 列加 `A:` 前缀保留同名样本），`sum/mean/first` 为显式合并；`tests/test_b58b.py` 3 passed |

| B97 | fixed | `src/web/service.py::_refresh_jobs` 对 owner 已死的作业在 worker 仍存活时**无条件 adopt 为 running**（工作树新增块，HEAD 无），使 engine gate 测试的 `recovery_required` 永不出现；删除该块，恢复"仅 coordinator 调度时 adopt，重启接管走 `_adopt_running_jobs`"；`tests/test_execution_cache.py tests/test_engine_environment_gate.py` 14 passed |
| B98 | fixed | `operon/engine/cache_environment.py::fingerprint` 对任何带 `resources.environment` 的算子都返回 `isolated-or-external-environment-unverified`，而 bundled 清单默认 `environment=core` → 缓存永不 eligible；改为允许 bundled+`core`（身份取 `_core_identity()`，即解释器路径+mtime+size），仍拒绝 isolated/外部工具/其它环境；`tests/test_execution_cache.py` 7 passed |
| B99 | fixed | 插件 reader（typed, `.npy`）与内置 metadata-only `FileReader`（也声明 `.npy`）同时候选时，自动路由永远报 "Choose a registered Reader…"；`operon/planning/graph_compiler.py` 在未显式指定 reader 时调用 `prefer_typed()`；`tests/test_sdk_agent.py` 的 reader 插件用例通过 |
| B100 | fixed | `src/web/remote_service.py::local_build` 在 `Settings` 变动后取 `self.service.settings` 失败、根目录解析出 `None`：改为 `getattr(..., 'code_root'/'root'/'directory')` 三级回退；`tests/test_remote.py` 的 reconnect 两条 2 passed |
| B101 | fixed | `src/web/service.py::validate_graph` 与 `operon/application.py::validate` 对 ssh 图强制 `require_absolute_base`，使"校验/物化"阶段与"远端绑定"混淆；绝对路径校验只保留在 launch/远端；`tests/test_remote.py::test_remote_paths_prepare_bundle_offline_and_secret_storage` passed |
| B102 | fixed | app 库 bundle 不携带 `round_trip`（描述符导出）与 `pins`（bundled source pins），`PluginManager.state()` 的 pin 往返校验永远不通过：`operon/library_bundle.py` 的 build/unpack 扩展这两个字段（缺省空），`install_bundle` 透传给 `_publish`；`tests/test_library_bundle.py` 2 条通过 |
| B103 | fixed | 库 bundle 字段存在三套口径（app `protocol_version/version`、`library_install` 的 `library_name/bundle_format`、builder 的 `library_name/library_version/operator_protocol`）；`unpack_bundle` 现归一化读取三类字段（`version=library_version|version`，`protocol=operator_protocol.version|protocol_version`，`name=library_name`），使校验器可接受官方 builder 产物 |
| B104 | fixed | `operon_library_builder` 现在要求每个 descriptor 必须有环境归属，测试用 synthetic seed 缺 `operon/environment_assignments.json` 与 `operon/environments.json`；补 fixture（`default: null` + 3 个算子 `core`），真种子用例改 `operon-library-main-v0.0.0`；`tests/test_library_builder.py` 全绿 |
| B105 | fixed | `/api/operators` 在插件热装后下一次读取可能仍是旧目录（catalog stamp 已变但请求命中旧快照）：路由先 `service.refresh_catalog()`（stamp 未变是 no-op）；`tests/test_sdk_agent.py` 的 hot install 用例通过 |
| B106 | partial | 库 bundle 归一化已落地（B103），但既有 `lib-2619n/z` 产物生成于该修复之前、`round_trip` 为空，`verify_library_release` 的 pins 段仍报 `pin was not published`；需用修复后的 `build_library_bundle` 重建 bundle 后复验（未完成，不宣称通过） |
| B108 | fixed | 5.12.62 的 `Service.validate_graph` 在 `POST /api/jobs` 抛 `NameError: name 'analyze_graph' is not defined`（重构时删掉了函数内 `from .contracts import analyze_graph`，S1 干净安装真实复现）；恢复导入并新增 `tests/test_web_validate_contracts.py`（对 `operon.planning.graph_contracts.analyze_graph` 打桩；缺导入时该测试会 NameError 失败）→ 1 passed |
| B109 | fixed | 远端执行在服务器未连接/未准入时会静默把作业记成 `preparing`（无错误、无子作业）。`src/web/execution.py::ExecutionService.launch` 在写入作业目录前调用 `_require_connected(plan)`：对每个 `ssh` 目标解析所连服务器，未连接时尝试 `ensure`，仍失败则抛 `RemoteError(code='remote_disconnected', message='服务器“<name>”未连接，作业未提交；请先在服务器面板连接后重试。')`，客户端得到 422 而不是空转；`tests/test_execution_remote_guard.py` 2 passed（未连接拒绝 + 已连接放行） |

| B110 | fixed | 应用内升级（`POST /api/updates/apply`）启动的安装器在“创建快捷方式”阶段崩溃：`System.ArgumentException: The path is empty. (Parameter 'path')`（`InstallFiles.NoLinks("")` ← `InstallEngine.Install`），因为无桌面/服务账号下 `GetFolderPath(DesktopDirectory/Programs)` 返回空；安装失败回滚，5.12.64 无法从 5.12.63 升级（S2 实测复现）。`installer/InstallEngine.cs` 快捷方式步骤改为空目录 `continue`（跳过而非崩溃），`--no-register` 场景不再触达。证据：重建 setup `de4dbf66e120…`（404,663,283 B）后 S2 实跑 apply 成功、重启后 health `5.12.64 (e55ba67a)` |
| B111 | fixed | 应用内升级按“全新安装”处理：每次安装器都 `Guid.NewGuid()` 生成新 profile 并取 `USERPROFILE` 为 home，升级后作业/设置/工作区换身份（旧 profile 被弃用）。`installer/InstallEngine.cs` 在 `PrepareReplacement` 前保存旧 receipt 的 `Profile`，`Directory.Exists(previousProfile)` 时复用其 profile_id 并由其父目录推导 home，仅真正的新装才新建；S2 实跑升级后 `installation.json` 的 profile 路径保持不变 |
| B112 | fixed | `RemoteManager.save` 每保存一次同一服务器就新增一条 profile（S4 一次会话产生 7 条 `srv-4`）：新增 `_reuse_key(profile)`，当 `(host, port, username, auth, key_path)` 与 `environment`（managed 再比 `managed_root`，existing 比 `app_dir/workspace`）与已有记录一致时复用其 id；`tests/test_remote_profile_dedupe.py` 3 passed |
| B113 | fixed | `updates.apply` 只凭安装器退出码 0 就返回 "restart to load it"，安装器静默跳过替换（文件被锁/缺 payload）时会把旧版本谎报为已更新：成功后读 `installation.json` 的 `version` 写入 `installed_version_after`，与 `download.version` 不一致时抛 `UpdateError('...did not take effect')`（`detail` 携带回执）；新增 2 条测试（旧版本未切换被拒、成功切换记录版本），`tests/test_update_service.py` 18 passed |
| B114 | fixed | `tests/test_remote_provision.py` 两处旧口径：`source_archive` 桩不接受新关键字 `include_library`（`TypeError` 3 条），且安装器已从清华镜像改为官方索引（`operon/remote/install_linux.py` 注释与 `OPERON_PIP_INDEX` 覆盖），测试仍断言 `pypi.tuna.tsinghua.edu.cn`；更新桩为 `lambda root, **kwargs`，断言改为 `PIP_INDEX[1]` 且新增 `test_pip_index_override_replaces_the_compiled_in_default`，`install_linux.pip_command` 文档改为 index-pinned；18 passed |

| B115 | fixed | 桌面服务被强杀时子进程（池 worker、环境任务、MCP/工具子进程）会成为孤儿并占着端口/内存：`scripts/desktop_server.py` 启动时把自身放入 Windows Job Object 并设置 `JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE`（0x2000），服务进程无论正常退出还是被 taskkill，子进程全部随之终止；容器/嵌套 Job 拒绝赋值时静默降级，不影响 stdin-EOF 退出路径 |
| B116 | fixed | `tests/test_desktop.py::test_backend_shutdown_cancels_dependency_preparation` 的合成子进程不再被触发：注册表 565 个带依赖入口在 environment-first 迁移后全部带 `resources.environment`，`DependencySession.check(repair=True)` 走 `environment_install.prepare()` 而非测试打桩的 `repair_entries`。测试改为在 `DependencySession.sync` 后把这些入口的 `environment` 置空，使场景重新落在维修子进程路径（产品代码不变）；`test_desktop.py -k shutdown_cancels` 2 passed |
| B117 | fixed | 共享池下两个 workspace 的 `execution_environment_guard().path` 各落各的 workspace（`admission is None` 时 `_open_environment_guard()` 用 `<workspace>/.operon/environment-gate.json`），导致同一池的安装维护锁不互斥、`test_managed_pool` 长红。`src/web/service.py::execution_environment_guard` 在 `pool_remote` 且当前 guard 路径位于本 workspace 内时切换到 `_shared_environment_guard()`（`managed_pool.locations()` 的 admission 旁 `environment-gate.json`），两 workspace 得到同一把锁；`tests/test_managed_pool.py` 16 passed |
| B118 | fixed | `operon/engine/fs.py::atomic_json` 的 `os.replace` 在 Windows 上没有重试：`canvas.status` 高频读取 `request.json` 时持共享句柄，准备线程写回 `ready` 抛 `PermissionError`，线程静默死亡，状态永久停在 `preparing`（`test_remote_concurrency` 3 s 超时根因；固定 sleep 时必过、轮询时必挂）。与 `src/web/storage.py` 相同语义加 20×25 ms 有界重试后 `test_remote_concurrency::test_canvas_preparation_and_reads_share_server_application` 1 passed（40 s） |
| B119 | fixed | 余下测试口径修正（无产品行为变化）：`test_manifest_v3` 在 `ctx.finalize()` 后读取已被释放的 `pcs` → 改为 finalize 前记 shape；`test_memory_runtime` 的 gwas 图在 `run_dir/output/figures` 而断言 `run_dir/figures` → 改路径；`test_protocol_v2` 改为临时 library 根编译避免 `registry.build()` 的 stamp 副作用并补 UTF-8；`test_managed_pool` 子脚本 `read_text` 补 `encoding='utf-8'`；`test_route_parameters` 按容错加载断言 `invalid_routes()` 且原文件保留 |

- **B120 工作进程 cwd 带扩展前缀（2026-12-06）**：`src/web/service.py` 的 worker 启动 cwd 一律走 `io_path()`，普通路径也变成 `\\?\` 前缀，池/CLI 测试断言真实路径失败。改为仅根路径 >=240 字符时用 `io_path(self.root)`；长路径能力保留（`tests/test_service_long_paths.py`、`tests/test_pool_service.py` 通过）。

- **B130**：资源下载在数据源接受连接后不再发字节时（远端 `files.ipd.uw.edu` 等）会永久卡住——`src/web/resource_api.py::_download` 的 `response.read()` 是阻塞读，取消标志只在读块之间检查，取消后作业永远停在 `running/cancelling`，后续 download 复用同一挂起操作，导致"10s 断线再下"无法进行（实测远端 esm2 的 `contact-regression.pt`）。修复：下载循环增加 stall watchdog（默认 180 s 无字节即关闭响应并判 `failed`，`OPERON_RESOURCE_STALL_SECONDS` 可调、≤0 关闭），取消时同样关闭活动响应；读取异常先判 `event.is_set()` 转 `_Cancelled`，保证取消在数秒内 settle 并释放 `_running`。回归：`D:/OperonBuild/test_stall.py`（cancel 2.0 s 抛 `_Cancelled`、stall 2.0 s 抛 `ValueError`）、`tests/test_resource_*.py` 相关用例。
