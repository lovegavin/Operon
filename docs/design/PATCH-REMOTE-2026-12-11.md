# PATCH-REMOTE-2026-12-11：远程作业台账与运行时轮询

状态：已实现（单测，2026-12-11）。真实跨机验收待隧道恢复。

## 现状（改前）

- 执行端 `operon/remote/plan_service.py` 有 `upload_plan, check_assets,
  fetch_assets, environment, upload_capsule, import_capsule, accept_capsule,
  run_capsule, capsule_archive, receipt, capsule_receipt, job_status`，
  但没有只读清单；构建端无法在不拉归档的前提下知道远端有哪些胶囊/run。
- `operon/remote_ops.py` 的 `submit_capsule/fetch_capsule/wait_receipt/
  reconnect` 都要求调用方在线等待；应用重启后没有持久台账，不知道哪些
  远程作业没收回，Studio 也不显示。
- 连接只在用户点“连接”或调用 `connect` 时才建立；资产计划检查/下载
  在本地无缓存时可能先拒绝，而不是先连接再判断。

## 实现（改后）

### 执行端只读清单

- `capsule_inventory` 加入方法白名单：`operon/remote/plan_service.py:54-58`；
  分发仍走 `handle` → `_guard`（`:201-225`），未知方法与非本 workspace
  请求分别被拒（403/`unauthorized`，传输层鉴权不变）。
- 处理器 `_capsule_inventory`：`operon/remote/plan_service.py:497-514`。
  对每个导入胶囊读取 `service.list()`/`service.runs()`/`runs/<run>/run.json`，
  返回 `{"capsules":[{"capsule_id","plan_sha256","imported_at","runs":[
  {"run_id","state","started_at","finished_at","receipt_sha256"}]}],
  "generated_at"}`；`state` 用 `CapsuleRunState` 值
  （`operon/capsule/run_model.py:13-21`），无 run 时为 `[]`。不含输入字节、
  输出、归档或任何文件系统路径。

### 本地持久台账

- `operon/remote/runtime.py:139-305`：`RemoteJobLedger`，路径
  `<profile_dir>/remote-jobs.json`（`ledger_path` `:121-123`；
  profile 目录由 `profile_dir` `:71-83` 从 settings/profile 或 data_dir 取）。
- 条目字段：`connection, job_id, capsule_id, run_id, submitted_at,
  last_poll_at, status(submitted|running|awaiting_pull|pulled|failed|
  unreachable), last_error, receipt_path`（`:240-251`）。
- 原子写：`tempfile.NamedTemporaryFile` + `os.fsync` + `os.replace`
  （`:183-208`）；进程内按路径共享 `RLock`（`:126-136`），每次变更
  重读文件再写，避免并发 append 丢条目；损坏 JSON 先改名
  `remote-jobs.json.corrupt-<UTC>` 再当空台账重建（`:170-181`）。

### 运行时轮询线程

- `RemoteRuntime`：`operon/remote/runtime.py:308-577`。单次 `poll_once`
  （`:414-429`）遍历连接；`poll_connection`（`:431-459`）先
  `ops.ensure_connection()`（未连接即自动 `connect()`），再调
  `capsule_inventory`；失败走 `_failed`（`:461-476`）记 `unreachable`
  并按 `BACKOFF_SECONDS=(30,60,120,240,300)`（`:51`）退避，退避期内
  直接返回 `backoff`，不阻塞、不忙等；线程异常在 `_run`（`:368-374`）
  记录日志后继续。
- 对账 `_reconcile`（`:478-507`）：远端 run 完成 → `awaiting_pull`；
  失败/取消 → `failed`；运行中 → `running`，其余 → `submitted`。
- 拉取 `_pull_ready`（`:509-543`）：对 `awaiting_pull` 调
  `ops.fetch_capsule`（内部 `capsule_archive` + `trust="returned"` 导入 +
  plan/run 摘要校验），成功 → `pulled` 并写 `receipt_path`，只拉一次；
  失败保留 `awaiting_pull` + `last_error`，同样按退避重试。
- 启动/停止：`src/web/api.py:45-61`（lifespan，`if not settings.testing`
  时 `start()`，退出 `stop()`）与构造 `:102-108`；默认间隔 20s，可用
  `operon.remote.poll_seconds` 覆盖（`runtime.py:86-118`）。

### 提交与资产操作的自动连接

- `RemoteOps.ensure_connection`：`operon/remote_ops.py:203-223`，连接失败
  归一为 `remote_unreachable`；`capsule_inventory` 客户端 `:330-338`；
  `submit_capsule` 入口先 `ensure_connection`（`:404-422`），作业在
  `run_capsule` 后写台账（`:471-501`：running/awaiting_pull/pulled），
  即使没有人 `wait_receipt`，运行时线程也会在后续轮询拉回。
- 资产计划相关 `check_assets`（`:305-316`）与 `fetch_assets` 同样先
  `ensure_connection`，本地无缓存不再直接拒绝。

### Studio 暴露

- `GET /api/studio/remote/jobs`：`src/web/studio_api.py:750-755`，返回
  台账 + 最近轮询时间 + 连接状态；只读本地文件，断网也能答。
- `GET /api/studio/remote/{name}/inventory`：`src/web/studio_api.py:757-767`，
  实时调 `capsule_inventory`，`RemoteRuntime.inventory` 缓存 5 秒
  （`runtime.py:566-577`）。
- 两者都走既有 `bridge.actor(request, "context")`；运行时缺失返回 503，
  `RemoteOpsError` 映射 502。前端不在本补丁内，JSON 契约见
  `docs/design/STUDIO-API-REMOTE-RUNTIME.md`。

## 测试

- `tests/test_remote_runtime.py`：台账原子写/损坏隔离/8 线程并发 append；
  runtime `submitted→running→awaiting_pull→pulled` 且只拉一次；
  `unreachable→backoff→恢复`；`capsule_inventory` 结构与 workspace 守卫；
  `submit_capsule` 缺连接时 `ensure_connection` 一次、连接失败报
  `remote_unreachable`。全部 fake client，不联网、不写 `D:`。
- 验收命令：`python -m pytest -q tests/test_remote_runtime.py
  tests/test_remote_ops.py tests/test_studio_api.py tests/test_docs_links.py`。

## 未覆盖 / 后续

- 真实隧道（172.22.148.93）下的自动连接、退避与断线重连未验收。
- 进程崩溃时线程正在 `fetch_capsule`：台账仍是 `awaiting_pull`，重启后
  会重新拉；对端归档保留策略依赖执行端 `export_result`，未加跨机测试。
- `bridge.actor` 的 401 路径属于既有传输鉴权，本补丁未改动协议冻结文档。
