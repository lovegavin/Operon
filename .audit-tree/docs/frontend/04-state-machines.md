# 04 状态机与转换条件

> 本文件是所有“为什么会卡住/被打断/显示不一致”的权威说明。每个状态机都给出：状态集合、触发者、持久化位置、合法转换、非法/异常路径。

## 4.1 作业（Job）

### 状态集合

`queued → preparing → uploading* → waiting_connection* → running → complete | failed | cancelled | interrupted`，另有 `recovery_required`（worker 退出但需人工确认/重试的恢复态）。

`*` 仅在需要时出现：远端作业有上传/重连；本地作业通常 `queued → preparing → running`。

| 状态 | 含义 | 谁写 | 进入条件 |
| --- | --- | --- | --- |
| `queued` | 已落库，等准入/调度 | JobService.create | `job.json` 写入成功 |
| `preparing` | 生成执行计划、准备输入/环境/传输 | `_dispatch`/execution | 准入通过，分配 owner |
| `uploading` | 上传图/参数/输入到远端 | execution | 远端 plan 需要 transfer |
| `waiting_connection` | 目标不可达，等待重连 | execution | SSH 断开/握手失败/取消等待 |
| `running` | worker 进程已起 | launcher | 子进程 PID 存活 |
| `complete` | 正常结束 | launcher | exit 0 且 summary 写完 |
| `failed` | 异常结束 | launcher/service | exit≠0、步骤异常、实现校验失败 |
| `cancelled` | 用户取消 | service.cancel | 终态；远端会尽力转发 cancel |
| `interrupted` | 服务/宿主重启、owner 消失 | reconcile | 见下 |
| `recovery_required` | worker 退出但状态未定 | launcher | 需要人工“重试/恢复” |

### 本地作业转换

```
create ──► queued ──(admission)──► preparing ──(spawn worker)──► running ──► complete/failed
   │            │                        │                          │
   │            └──(cancel)──► cancelled  └──(owner dead)──► interrupted
   └──(restart/owner dead)──► interrupted
```

- owner 心跳：`job.owner = {pid, boot_id, ...}`；`process_alive(owner)` 为假时 `preparing` 直接标 `interrupted`（`service.py:552-560`），避免永久占用准入配额。
- `running` 且 worker 进程不在 → `interrupted`，`error='本地服务重启，之前的任务未完成。'`（`service.py:611-613`），同时写 `launcher.events.jsonl` 的 `worker_interrupted`。
- `recovery_required`：worker 退出但 `run_summary.json` 缺失/损坏，或 artifact commit 失败（`service.py:604`、`:1570`）。
- 终态写 `finished_at`、`logs_complete=true`、`progress.phase=status`。

### 远端作业（桌面视角）

```
POST /api/jobs ──► preparing ──► uploading ──► waiting_connection ──► running ──► complete/failed/cancelled
                       │              │                  │
                       └──────────────┴──(SSH 断)───────┘
```

- 远端作业在桌面侧是“父作业”（`ssh-<profile>-<remote_id>`），远端 run 目录 `…/results/req-<request_id>/`。
- `POST /api/jobs` 返回 `202` + `job`（`total=n`）；**真正的执行在远端**，桌面通过 `poll`/`job` 拉状态。
- 取消：`cancel` 先本地标记 `cancel_pending`；若连接不可用 → `waiting_connection` + `current='Cancellation awaits server connection'`（`execution.py:1091-1096`）。

### 作业产物

- 本地：`<data_dir>/jobs/<id>/output/`（`run_summary.json`、步骤产物、图表）。
- 远端：`<远端 workspace>/<base_dir>/results/req-<request_id>/`（`artifacts/<operator>/<hash>/…`、`exports/`、`logs/`）。
- 桌面只按需拉取单个产物（`preview`/`artifact`/`artifact_file`/`export`/`figure`），**没有“作业完成自动镜像整目录”的默认行为**（见 06-C21，用户要求补）。

## 4.2 远端连接与安装

### 连接状态（每个 profile）

`disconnected → connecting → connected | failed`；`connected` 时附带 `latency/info(catalog, history, handshake)`。

- `connecting` 是一个 `threading.Event`（`remote_service.py` 的 `self.connecting[key]`）；只要 install worker 或 connect 正在跑，其他 `connect` 调用直接抛 `此服务器正在连接或准备环境。`（`remote_service.py:181` 附近）。
- `start_install` 若已有 worker 存活 → 返回 `{'status':'running','started':False}`，**不会**新起线程；UI 只看到“准备中”。
- 安装阶段（`/api/remote/<key>/setup` 的 `phase` 字段）：连接 SSH → 校验/上传程序 → 解包 → 建 venv/装依赖 → 写 readiness → 完成。历史上会停在“正在连接 SSH”数分钟。
- `readiness.json` 是远端安装的完成标记；`invalidated_installation` 表示上次安装被中断/需要重装。

### 安装与 build 的身份约束

```
本地 build_id == 远端 code-<build>/ == handshake.build
本地 library revision == 远端 env-<build>/library revision
missing_count == 0
```

任一不等：`validate` 可能仍通过（声明层面），但执行时 `verify_code` 抛 `Implementation code hash mismatch`（`declarations.py:235`）。

### 远端库同步

`check → plan → install → status → sync` 五个端点。`RemoteLibraryCheck` 字段：`missing_count/changed_count/replacement_required/build.matches/supported`。`replacement_required=true` 时只能整库替换（不能增量），UI 要显式确认。

## 4.3 环境（隔离 Python 环境）

状态：`missing → preparing(installing) → ready | failed`；另有 `stale`（声明变了、需重建）、`incomplete`（部分依赖缺失）。

- 快照 `GET /api/environments`：每个环境 `{name, status, used_by, size, python, packages, error, phase, progress}`。
- 操作：`prepare`（全量/指定）、`retry`（失败重来）、`repair`（修 shebang/半装）、`cancel`、`log`（尾部日志）。
- 就绪判定：`readinessOf(item, gap)`；`ready` 且 `gap.ready==gap.total` 才算“可运行”；否则执行计划标 blocked。
- 失败常见原因：pip 源不可达、wheel 编译失败、磁盘满、stale lock（重试即可）。

## 4.4 算子库 / 目录 / plugin_lock

- 目录（catalog）由磁盘扫描 + 插件注册生成；`plugin_generation` 是版本号。前端每 5 s `catalogIfChanged(generation)`，变了才刷新。
- **保存工作流**时冻结 `plugin_lock`：每个用到的包记录 `{package, version, sha256, code_sha, declaration_sha}`。
- 执行前校验：锁里的 `code_sha` 必须等于当前实现；不等 → 失败（不是警告）。
- 库安装（`/api/libraries` 或 `/api/library/install`）会换目录 generation；已保存但未重存的旧工作流仍指向旧锁 → 需要重新保存（或不带锁提交，取决于接口）。
- 远端库与本地库是两份：`/api/remote/<key>/library/*`；同步前必须 registry build 完成，否则远端用旧声明。

## 4.5 路线（Route）与工作流版本

- 路线文件 `data_dir/routes/route_<12hex>.json`，字段含 `id/version/graph/interface`；`RouteLibrary` 在服务启动时全量加载。
- **任何一条解析失败 → `ValueError` → 服务起不来**（`src/web/routes.py:306`）。这是 P0 稳定性问题（见 06-C1）。
- 保存工作流：`POST /api/workflows/save` → 新版本（version+1）/同版本覆盖；同时写 `plugin_lock`。
- 注册路线：`POST /api/routes/register`（把已保存工作流注册为 route）；注册后出现在左栏“路线”分区。
- 打开路线：前端把它作为 `route` 节点插入；执行时整条路线是一个原子单元。

## 4.6 执行目标（设备/节点）

- 图级：`graph.runtime.execution = {kind:'local'|'ssh', profile_id?, mode:'manual'|'auto', max_parallel_tasks?, node_targets?, file_locations?}`。
- 节点级：`node_targets[id]`；`mode=auto` 时节点级选择被禁用（由计划器决定）。
- 当前实现支持“设备 = 本地 / SSH profile / Slurm 节点”（`node` 字段）；节点级目标在 `source.location`/`TargetRef` 中。
- 执行计划 `GET /api/execution/plan`：把图切成 units，每个 unit 一个 `target`，带 `estimated_bytes` 与 warning；`auto` 模式按容量/亲和性放置，`manual` 尊重用户选择。

## 4.7 工作区草稿（Workspace）

```
bootstrap(demo) ──► load(workspace.json) ──► 编辑 ──(500ms)──► saveWorkspace ──► workspace.json
                                                    │
                                                    └─(关窗 prepare-close)─► flush ─► draft-saved
```

- `workspace.json` 只存“页签 + 图 + 视口 + 面板宽度”；不存作业、不存路线。
- 读取失败/损坏：前端回退到 `bootstrap.demo`，但不覆盖磁盘上的坏文件（下次保存才覆盖）。
- 多窗口/多实例：同一 `data_dir` 只允许一个桌面实例（mutex）；headless 实例不读 workspace.json。

## 4.8 事件流（SSE）

- 端点：`GET /api/jobs/{id}/events`（`text/event-stream`）。
- 事件类型：`update`（job 快照）、`job`（状态/阶段）、`events`（步骤事件增量）、`console`/`console_truncated`、`done`、`remote-error`。
- 前端：按 `job.id` 重建 EventSource；`selectedJobId` 防串台；`done` 关闭流并刷新历史；`remote-error` 只提示一次并调用 `refreshServers()`。
- 事件去重：按 `(event,time,index)` 去重，最多保留 5,000 条；`consoleText` 单独累积并截断。

## 4.9 已知的状态机缺口（对应 06）

1. 本地/headless/桌面共用 `data_dir` 时的 reconcile 互相打断（C3）。
2. 远端结果无自动回传（C21）。
3. “preparing” 与 “connecting” 的 UI 文案重叠，用户无法区分“排队/上传/装环境/等 SSH”。
4. 取消在 `waiting_connection` 下只是“挂起取消”，没有超时/重试策略。
5. `recovery_required` 没有前端入口（Results 只识别 8 个状态）。
