# 01 宿主、进程与启动/退出协议

## 1. 桌面宿主（desktop/）

| 文件 | 行数 | 职责 |
| --- | --- | --- |
| `desktop/Program.cs` | 447 | 单实例、启动 Python、WebView2、托盘、关闭协议 |
| `desktop/RuntimeLocator.cs` | 219 | 定位 `runtime/python`、入口、`frontend/dist`；`IsolateChild` 清环境变量 |
| `desktop/MainForm.cs` 等 | — | 窗口、菜单、托盘图标 |
| `desktop/SingleInstance.cs` | — | mutex + 激活事件 |

### 1.1 单实例

- mutex 名：`Local\OperonStudio-<SHA256(profileDir.ToUpperInvariant()) 前 24 hex>`。
- 第二个实例：`EventWaitHandle.Set()` 名为 `<mutex 名>-activate` 的事件后退出。
- 已有实例后台线程 `WaitOne(500)` → `RestoreFromTray()`（把窗口从托盘拉回）。

### 1.2 启动时序（成功路径）

1. 解析 `--profile` / 默认 profile 目录（`ProfileDir` 下含 `workspace/`、`data/`、`port.txt`）。
2. `RuntimeLocator.Resolve()`：找 `python.exe`、Operon 入口、`frontend/dist`；缺失 → `RuntimeNotFoundException`，自动模式下弹 `RuntimeSelectionDialog`。
3. 读 `port.txt` 上一次端口；首次为 0（系统分配）。
4. 启动子进程：
   ```
   python -I -X utf8 -B -u <entry> --profile-dir <dataDir> --frontend <dist>
          --port <port> --wait-for-host
   ```
   - `UseShellExecute=false`、重定向 stdin/stdout/stderr、UTF-8 解码。
   - `RuntimeLocator.IsolateChild`：删除 `PYTHONHOME`/`PYTHONPATH`，设 `PYTHONNOUSERSITE=1`。
5. 子进程 stdout 行协议：
   - `OPERON_READY {"url": "http://127.0.0.1:53007"}` → 完成 TCS。
   - `OPERON_STARTUP_ERROR {"message": "..."}` → 抛异常，显示错误页。
   - 其它行写 `DesktopLog`（`%LOCALAPPDATA%/Operon/...` 或 profile 下 `logs/`）。
6. `ready.Task.WaitAsync(300 s)`；成功后 `GET {origin}/ready` 必须 `{"status":"ok"}`（否则视为失败）。
7. 端口写回 `port.txt`（下次复用，减少防火墙弹窗）。
8. WebView2：`CoreWebView2Environment.CreateAsync(null, <dataDir>/browser)`；禁 DevTools、状态栏、自动填充、默认右键菜单。
9. 导航仅允许 `http://127.0.0.1:<port>`；外链交给系统浏览器。
10. 前端 `studio-ready` 消息 → 显示 WebView；60 s 未收到 → `MonitorFrontend` 显示“重试/错误”屏。

### 1.3 关闭协议（重要：会打断作业）

- 窗口关闭按钮 → 默认 `HideToTray()`，进程不退出。
- 托盘“完全退出（停止 Python）”或 `--exit`：
  1. `GET /api/jobs` 若有 `running` → 弹确认框（“任务仍在运行”）。
  2. `PostWebMessageAsJson({"type":"prepare-close"})`，等前端 `draft-saved` 最多 5 s；失败再确认一次。
  3. stdin 写 `shutdown`，关闭 stdin，等 8 s；仍不退 → `Kill(true)`。
- **后端退出时 `JobService` 会执行 reconcile**：把仍在 `running` 的本地作业标为 `interrupted`，错误文案“本地服务重启，之前的任务未完成。”；远端 worker 由 `launcher` 心跳感知，通常也会在数秒内被标记（见 04 状态机）。
- 这就是“重启桌面 = 杀作业”的机制来源。**做前端/库改动前必须先确认没有在跑作业。**

## 2. Python 后端

### 2.1 桌面模式

`operon` 入口解析 `--wait-for-host`：先等宿主发 `start`（stdin），再创建应用并打印 `OPERON_READY`；宿主退出时 stdin EOF → 触发 `shutdown`。

### 2.2 headless 模式（CLI/MCP/CI）

`operon/headless.py`：

- `serve(profile_dir, workspace, data_dir, port)`：
  - `OPERON_REGISTRY_MAINTENANCE=1`
  - `make_settings(root, root/"frontend/dist", ...)`
  - `FileLock(data_dir/"agent/.headless-owner.lock", timeout=1)`：同一 data_dir 只允许一个 headless 服务。
  - uvicorn 绑定单 socket；端口 0 时由内核分配，写入实例描述。
- `ensure_service(directory, workspace, require_api=1)`：
  - `FileLock(directory/"agent/.start.lock", 120)`
  - 已有实例且 `api_version >= 1` → 复用；否则 detached 启动 `python -m operon --workspace <dir.parent 或 workspace> --data-dir <dir> serve`，日志写 `service.log`，90 s 内轮询；失败 `service_start_failed` / `service_start_timeout`。
- 实例登记：`data_dir/instances/*.json`（`Application.instances()`），字段含 `pid/url/api_version/workspace/started_at`。
- 安全边界：FastAPI 中间件只接受 `127.0.0.1`/`localhost` 的 Host 与同源 Origin，否则 403 `local_only`；所有响应 `Cache-Control: no-store`。

### 2.3 服务启动顺序（`create_app` / `create_headless_app`）

1. `make_settings(...)`：workspace 根、data_dir、frontend dist、上传上限、input_roots。
2. `Application(settings)`（`operon/application.py`）：
   - `catalog`（算子目录，延迟加载）
   - `plugins`（插件/库管理）
   - `executions`（执行计划）
   - `storage_inputs`、`readiness`
3. `JobService(application)`（`src/web/service.py`）：
   - **`RouteLibrary(directory)` 加载全部路线**；任何一条路线 JSON 解析失败 → `ValueError` → `JobService.__init__` 失败 → **整个服务起不来**（见 06-C1）。
   - `WorkspaceStore`、`JobStore`（`data_dir/jobs/<id>/job.json` + `logs/`）。
   - `RemoteManager`（SSH 连接、安装 worker、库同步、环境）。
   - `admission`（内存/CPU 准入）与 coordinator/pool 发现。
4. 挂载 `mount_control(app, application, bridge)`、`mount_api(...)` 等；`Bridge` 生成 token 并发布 `instance_url`。
5. `GET /ready` 返回 `{"status":"ok","studio":..., "build":...}`。

### 2.4 端口与服务发现

- 桌面：`port.txt` 复用上次端口；否则 0 → 系统分配（常见 53007/53xxx）。
- headless：`instances/*.json` + `api_version`；`operon service start|status|stop`（`operon/cli.py`）。
- MCP 适配器（`operon/mcp_server.py`）通过 `operon_context` 等工具连接“当前 workspace 的实例”；多实例并存时以 `instance_id` 区分。
- 曾出现的坑：旧的桌面进程/headless 实例占着同一 `data_dir`，新实例被 `FileLock` 拒绝或复用错误端口；排查时先看 `instances/` 与 `tasklist | findstr Operon`。

## 3. 进程/状态盘点表

| 现象 | 真实进程 | 看哪里 |
| --- | --- | --- |
| 桌面窗口在、API 401 | `Operon Studio.exe` + `python -m operon ... --wait-for-host` | `port.txt`、`/api/version` |
| MCP 工具超时但作业在跑 | MCP 客户端连接本地服务；作业在远端 | `workspace/.studio/submissions/*.json`、远端 `squeue` |
| “此服务器正在连接或准备环境。” | 桌面进程内 install worker 占 `connecting[key]` | `GET /api/remote/<key>/setup` 的 `running` |
| 重启后作业全 interrupted | 本地服务 reconcile | `job.json` 的 `error`、`launcher.events.jsonl` |
| 远端 build/库不一致 | 远端 `managed-v1/code-*` / `env-*` | `/api/remote/summary`、`readiness.json` |

## 4. 已知的启动期冲突（详见 06）

- 一条坏路线导致服务整体起不来（`src/web/routes.py:306`）。
- `__pycache__` 未随源码失效，导致“源码已改、行为没变”（本次 `ExecutionTarget.node` 案例）。
- 桌面/headless/CLI 共用同一 `data_dir` 时，reconcile 互相把对方作业标 interrupted。
- 安装 worker 与连接共用 `connecting` 字典，UI 只看到“正在连接或准备环境”，没有阶段信息。
