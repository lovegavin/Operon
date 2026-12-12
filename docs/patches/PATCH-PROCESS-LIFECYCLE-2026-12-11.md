# Patch: 应用树进程托管与按需网关（2026-12-11）

## 背景

应用树此前只约束文件与版本，不约束进程：任务运行、serve 等各自 `Popen`，
树关闭或崩溃后子进程可能残留；网关由 pool 启动后长期驻留。本次把应用树变成
进程归属边界，并让网关只在被需要时存在。

## 改动

- **注册表与托管**（`operon/processes.py`，本工作区新增的 tree registry 段）：
  `registry_path`（:207）、`register_process`（:408）、`unregister_process`（:430）、
  `probe_process`（:332）、`_classify`（:390）、`spawn_managed`（:563）、
  `terminate_tree`（:602）、`sweep`（:702）、`list_processes`（:667）。
  注册表 `<root>/run/processes/<tree_fp>.json`（`FileLock` + 原子替换），条目
  `{pid, pgid, kind, label, cmd, started_at, start_token, owner_pid}`；POSIX
  `start_new_session=True`，Windows `CREATE_NEW_PROCESS_GROUP | CREATE_NO_WINDOW`；
  reaper 线程在子进程退出后立即注销。
- **任务运行接线**：`operon/engine/supervisor.py:447-449`、`src/web/service.py:1505-1506`
  改用 `spawn_managed(..., kind="job")`。
- **应用关闭**：`src/web/api.py:46-60` 的 lifespan 启动时 `sweep`、退出时
  `terminate_tree`，崩溃由父进程退出后的 `sweep` 兜底。
- **CLI**：`operon/tree_cli.py` 新增 `list_processes`（:107）、`close`（:123），
  `tree list` 带 `processes` 计数（:38），子命令与参数在 :147-152。
- **网关**：新增 `operon/gateway.py`（`gateway_command`:82、`gateway_idle_seconds`:109、
  `status`:245、`ensure_gateway`:381、`touch`:472、`stop_gateway`:492、
  `bind_busy_check`:530、`watch_main`:609）；`operon/managed_pool.py` 的
  `_serve_gateway` 在首个需要网关的请求里 ensure、`pool stop` 一并停网关；
  `operon/cli.py:90-108` 与 `:284-291` 新增 `pool gateway status|start|stop`、
  `--gateway-idle-seconds`、`--gateway-command`。

## 接口

```python
processes.spawn_managed(argv, *, kind="job", root=None, tree_fp=None, ...) -> Popen
processes.terminate_tree(tree_fp=None, root=None, *, timeout=5.0, kinds=None,
                         reason="tree_close") -> dict
processes.sweep(tree_fp=None, root=None, *, timeout=5.0) -> dict
gateway.status(root=None, settings=None, *, command=None, idle_seconds=None) -> dict   # 只读
gateway.ensure_gateway(..., supervise=False, busy_check=None) -> dict                  # 启动或复用
gateway.stop_gateway(..., timeout=5.0, reason="manual") -> dict
```

CLI：

- `operon tree --root <root> close <tree_fp|version> [--retire]`
- `operon tree --root <root> processes [--tree <tree_fp|version>]`
- `operon pool gateway status|start|stop [--gateway-command ...] [--gateway-idle-seconds N]`

配置：profile `pool.gateway_command` / `pool.gateway_idle_seconds`，环境变量
`OPERON_GATEWAY_COMMAND` / `OPERON_GATEWAY_ROOT`。状态文件
`<pool_root>/gateway.json`；`pool_root` 默认 `<OPERON_ADMISSION_DIR>/managed-pool`。

## 测试

- `python3 -m pytest tests/test_tree_processes.py tests/test_gateway_lifecycle.py -q`
  → **13 passed**（4 + 9）。
- `tests/test_tree_registry.py tests/test_tree_lifecycle.py` → **26 passed**。
- `tests/test_pool_*.py` → **65 passed, 4 failed**：`test_pool_scientific_product`
  的 `graph binding rejected: scale: missing` 与 `test_pool_service` 的 error code
  映射（期望 engine/state unavailable，实得 invalid_request）。两处失败都落在本次
  未触碰的代码/既有未提交改动上，且在 `git worktree` 的 HEAD 副本中单独运行通过，
  按并行工作区的既有失败记录，与本补丁无因果关系。

## 风险

- 身份无法验证的 PID 保守不杀，可能留下进程；`operon tree processes` 的
  `verdict` 会显示 `foreign`/`unverified` 供人工处理。
- Windows 无 psutil 时回退 `tasklist`/`wmic`；读不到命令行则按 `unverified`
  处理，不杀。
- `spawn_managed` 在 Windows 强制 `CREATE_NO_WINDOW`；`headless.ensure_service`
  仍用原生的 `DETACHED_PROCESS` Popen（守护服务生命周期独立），后续若要纳入
  树托管需单独评估。
- 网关 idle 依赖进程内 watchdog 或 `watch_main` 看护子进程；若两者都被外部杀死，
  注册表会留下 `stale` 记录，下次 `ensure/status` 自动清理。
- 注册表写入是 best-effort：写盘失败不会让成功启动的子进程变成异常，但该进程
  不会被 `tree close` 收走。

## 回滚

- 删除新文件 `operon/gateway.py`、`tests/test_tree_processes.py`、
  `tests/test_gateway_lifecycle.py` 与本文档；
- 反向应用 `operon/cli.py`、`operon/tree_cli.py`、`operon/managed_pool.py`、
  `src/web/api.py`、`operon/engine/supervisor.py`、`src/web/service.py` 的对应 hunk；
- `operon/processes.py` 的 tree registry 段回滚需与工作区其他未提交改动一起评估
  （HEAD 版本只有 `owned_process`/`stop_tree`）。
