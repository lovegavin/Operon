# Operon 6.0 测试规格

版本：2026-12-11。本文定义 6.0 的测试分层、夹具、门禁映射与必须新增的用例。

**本文回答**：6.0 的每一层由什么证明、用哪些夹具与门禁。设计见 `docs/OPERON_TECH_REPORT.md` 与 `docs/design/sandbox-capsule.md`；审计发现的缺口见 `docs/audits/AUDIT-6.0-2026-12-11.md`。

## 1. 分层与运行

| 层 | 目录 | 运行 | 通过标准 |
| --- | --- | --- | --- |
| 单元 | `tests/` | `pytest -q tests -p no:cacheprovider` | 全绿，禁止 skip 无理由 |
| 原生 | `tests/test_native*.py` | 同上 | Windows 与 POSIX 都跑 |
| 契约 | `tests/test_guard*.py`、`tests/test_protocols.py` | 同上 | 路由/工具/命令计数与冻结文本一致 |
| 集成 | `tests/test_integration_*.py` | 同上 | 起真实安装根，跑真进程 |
| E2E | `tests/e2e/` | `pytest -q tests/e2e` | 桌面壳 + HTTP + MCP 三条路径 |
| 跨机 | 手工或 CI 两台 | `pytest tests/test_remote*.py`（`operon remote` 子命令 M5 前不存在） | SSH 装树/升级/删树全绿 |

基线（2026-12-11 实测）：单元 146 passed、native 106、guard 133；E2E 未运行；`check_protocol_status.py` PASS 2.5（重签后）。

## 2. 夹具

- `install_root(tmp_path)`：建 `<root>/{versions,root,workspace,pool}`，写 `root/installation.json`（含 `store_id`）。
- `assets_store(tmp_path, root)`：建 `assets/`（`store.json`、`blobs/`），与安装根同级。
- `tree(tmp_path, root, version="6.0.0")`：装一棵无算子库的树，带 `tree_dir`、`endpoint`。
- `capsule(tmp_path, workspace)`：生成最小胶囊（1 op、空环境锁、1 个输入）。
- `fake_ssh(tmp_path)`：记录调用参数的 SSH 替身，用于远程路径的单元测试（不连网）。
- 时间：所有测试用 `freezegun` 或注入 clock，禁止 `sleep` 超过 50 ms。

## 3. 必须新增的用例（按审计缺口）

### 资产与库

- `test_gc_refuses_store_root`：`gc` 路径解析为库根时抛 `ContractError`，库根存在且内容不变（A3）。
- `test_gc_only_blob_shapes`：只接受 `blobs/<2hex>/<sha256>`、`index.json`、`trash/`，其余拒绝。
- `test_index_concurrent_update`：两个进程并发登记，条目不丢（P1）。
- `test_materialize_mismatch`：物化前 payload 摘要不符即拒，不产生半目录。
- `test_link_escape_allowed_by_design`：符号链接指向库外是允许的（D46），不是崩溃也不是拒绝。

### 胶囊与执行

- `test_capsule_id_deterministic`：同一 plan 构建两次 `capsule_id` 相同；plan 树成员按 CAPSULE-MANIFEST-v1 §1（含 `manifest.json`，不含 `smoke.py`）；易变字段构建期不写入被摘要的字节（A6）。
- `test_capsule_identity_required`：无 identity 时 `capsule_untrusted`（2.6 前 `capsule_identity_mismatch` 亦可），不再默认 `built-local`（A14）。
- `test_extract_capsule_atomic`：解压中途失败 → 目标目录不存在，`staging` 保留 `.part`，重试成功（A13）。
- `test_extract_rejects_traversal`：`..`、绝对路径、链接、设备节点、PAX 覆盖全部 `capsule_path_rejected`。
- `test_extract_limits`：成员数、单成员、总解压三上限，超限即拒且不落盘。
- `test_dispatch_idempotent`：同 `dispatch_id` 重复上传返回同一 offset；完成后重复返回 `already_complete`。
- `test_dispatch_run_dir_mapping`：网关不等待回调——树建 `workspace/capsules/<capsule_id>/runs/<dispatch_id>/<run_id>/` 并写 `run.json {dispatch_id, run_id}`；网关按 `dispatch_id` 精确匹配，无需扫描或取最新；缺 `run.json` → `run_not_found`。
- `test_dispatch_archive_key_resume`：断点续传以 `archive_key="<sha256>:<size>"` 为键，`dispatch_id` 重启后重用；`sha256` 不符即 `transfer_bad_bytes`。

### 回执与租约

- `test_receipt_run_level_seq`：两个 origin 的步骤汇入同一 run，seq 全局递增，两套校验器一致（A8）。
- `test_receipt_rejects_stale_epoch`：旧 epoch 追加返回 `receipt_stale_epoch`，anchor 不变，拒绝行进 `events.rejected.log`。
- `test_append_locked`：两进程并发 append，链不断、序不重（A12）。
- `test_lease_renew_and_takeover`：lease 每次 append 续租；失联 2× 心跳后接管写 `epoch+1` 与 `takeover` 行。
- `test_cancel_sets_control`：`cancel` 写 `control.json` 的 `cancel_requested` 并 bump epoch，执行器轮询后退出。

### 环境

- `test_env_pin_survives_gc`：`resolve` 到 `acquire` 窗口内 GC 不回收（A7）。
- `test_env_corrupt_recovers`：损坏 generation 可被 GC 删除，下次 prepare 重建（A7）。
- `test_env_reconcile_spawning`：启动对账把"pid 不存在/超时"的 `spawning` 标 `orphaned`。
- `test_env_generation_deterministic`：同一锁两次 prepare 得同一 `generation_id`。

### 树与注册表

- `test_machine_id_required`：`machine_id` 缺失即拒绝启动，不静默重建（A9）。
- `test_copied_root_collides_detected`：整根拷贝后 `tree_fp` 相同（`machine_id` 随根走）；握手与 `pool/dispatch` 都带 `{tree_fp, public_key_b64}`，与 `trees.json` 记录比对，不一致即 `tree_identity_conflict`。
- `test_current_resolves_after_remove`：移除 `current` 后按 elect 规则重指最新最高版本（D41）。
- `test_remove_last_tree_no_ask`：删最后一棵树不询问、`current=null`、安装根保留（D41/D42）；`tree state` 显示 `current` 为空。

### 安全

- `test_bridge_scopes_server_side`：`/api/agent/connect` 忽略请求里的 `scopes`，只用服务端配置（A2）。
- `test_local_boundary_bind_loopback`：绑定非回环时 `local_boundary` 拒绝；伪造 `Host` 无效（A4）。
- `test_peer_token_not_in_query`：回执读不再接受 `?peer_token=`，仅 header（P1）。
- `test_pool_socket_peercred`：socket 抢注被 `SO_PEERCRED`/对端校验拒绝（P1）。
- `test_remote_provision_atomic`：SSH 安装写临时目录 + rename，校验 bundle 签名，失败不留半成品。

### 池网关（D49）

- `test_gateway_state_rebuild`：删 `pool/state.json` 能从磁盘重建（树、staging、租约）。
- `test_gateway_epoch_increment`：重启后 `epoch+1`，旧 `admit_token` 复用返回 `token_stale_epoch`。
- `test_gateway_loopback_only`：网关只监听 127.0.0.1；非回环请求被拒。
- `test_readiness_shape`：根级 `{environment,resources,assets}` 三数组 + 每树 `{state,compute_score,slots,sampled_at}`；
  stopped 树 `eligible:false`；readiness 不触发 `start`。
- `test_dispatch_orders_by_score`：同 readiness 下 `dispatch` 按 `compute_score` 降序（§2.8）。

### 能力与适配器

- `test_capability_registry_complete`：每个条目具 11 个必需键；缺失即失败（A15）。
- `test_capability_parity`：每个 id 在 HTTP/CLI/MCP 各存在，参数一致，含未授权负例。
- `test_counts_generated`：`docs/design/generated/counts.md` 由 `scripts/gen_doc_facts.py` 生成，文档引用它（D38）。

### Windows

- `test_windows_imports`：`import operon.pool_broker`、`operon.remote.server` 在 Windows 不因 `fcntl`/`AF_UNIX` 崩。
- `test_windows_long_path`：>260 字符路径经 `io_path()` 可用。
- `test_windows_private_dir`：`private_dir()` 在 Windows 设置 DACL 仅当前 SID。

### 树生命周期与卸载（D41/D42）

- `test_tree_activate_elect`：`activate` 不满足 elect 规则时拒绝（`tree_activation_rejected`），满足则 `current` 指向它。
- `test_uninstall_clears_root`：D42——卸载**不要求**空根（已装未运行的树允许）；有运行中树 → `tree_busy`；无树 → `already_uninstalled`；删后根不在、资产库与 `--keep-workspace` 保留。
- `test_uninstall_concurrent_two_trees`：两棵树同时 uninstall，锁串行，只有一个执行删除，另一个返回 `already_uninstalled`。
- `test_uninstall_keeps_assets`：卸载后 fixture 注入的 `<assets-root>`（非默认名）与共享库完好，审计留 `uninstall.json`。
- `test_remote_tree_ops`：`remote install`/`install-tree`/`upgrade`/`remove-tree` 四个动作经 SSH 执行且参数符合 §2.8；`remote uninstall` 在 CLI 与 MCP 中都不存在。

### 胶囊传输与导入导出

- `test_capsule_export_deterministic`：同一胶囊两次 export，归档字节相同（固定 mtime、顺序、权限）。
- `test_capsule_import_roundtrip`：export→import 得同 `capsule_id`，`trust=imported`，identity 记录不回降。
- `test_capsule_trust_monotonic`：先 imported 后本地重建同 plan，identity 不得变回 `built-local`（A14）。
- `test_receipt_cross_tree_401`：非授权树读别的 `root/history/<tree_fp>/` 回执 → 401。
- `test_pool_transfer_chunked`：分段上传、`transfer_plan_invalid`，网关重启后按 `archive_key` 认领续传。

### 自检（§2.12）

- `test_selfcheck_no_repair_of_registration`：缺 `root/installation.json` 时只报 `root_registration_missing`（需重初始化），不补写。
- `test_selfcheck_orphan_history`：`tree_fp` 已不在 `trees.json` 时 `root/history/<tree_fp>/` 报 `orphan_history` 且 `repairable:true`。
- `test_selfcheck_pool_rebuild`：`pool/state.json` 损坏时重建或终止网关，不静默清空树状态。
- `test_selfcheck_journal_reconcile`：中断的资产写残留 journal 被补账或回滚，配额计数一致。
- `test_selfcheck_triggers`：安装/删树/卸载/启动/HTTP 首请求/MCP `initialize` 六个触发点各跑一次快检，结果写 `selfcheck.last.json`。
- `test_install_root_corrupt_refuses_http_503`：`broken` 时启动拒绝、HTTP 首请求 503 `install_root_corrupt`、MCP 会话被拒。

### 配置与更新

- `test_settings_network_git_policy`：`GET/PUT /api/v1/settings/network` 校验 `git-deny`/`git-allow` 枚举，写审计。
- `test_updates_check_states`：`GET /api/v1/updates/check` 覆盖无更新/需升级/缺依赖三态；有作业时 `apply` 被拒。

### UI 面板（M2.5）

- §2.17 中 UI 列为 `ui:*` 的条目必须有面板级用例：一次点击 → 一次对应 HTTP 调用 → 返回体渲染，错误态显示错误码。
  参数化写法：`@pytest.mark.parametrize("capability_id", UI_CAPABILITIES)`，缺失即失败；`UI_CAPABILITIES` 取
  `capabilities/index.json` 中 `ui != pending` 的 id（A15 是该用例的前置）。

## 4. CF-1…CF-22 验收用例表

编号的唯一来源是 6.0 设计 guard map（原 `docs/archive/test-spec-sandbox.md` §7.6（2026-12-11 归档））；本表是 6.0 的
验收落点：每个 CF 必须在 §3 有同名用例并在测试里可追溯，缺 fixture 的记 `not_run`，不得记为 PASS。

| CF | 名称（guard） | 6.0 验收用例 / 落点 | 里程碑 |
| --- | --- | --- | --- |
| CF-1 | tampered capsule | `test_capsule_id_deterministic`、`test_capsule_identity_required` | M2 |
| CF-2 | untrusted signature | 资产签名校验（`test_materialize_mismatch`、`index.json` 签名负例） | M1 |
| CF-3 | token replay | `test_peer_token_not_in_query`、`test_pool_socket_peercred` | M1 |
| CF-4 | extraction attack | `test_extract_rejects_traversal`、`test_extract_limits`、`test_extract_capsule_atomic` | M2 |
| CF-5 | disk full | 传输/解包/回执写入的 ENOSPC 负例（`test_dispatch_archive_key_resume`） | M1 |
| CF-6 | crash resume | `test_dispatch_idempotent`、`test_dispatch_archive_key_resume` | M3 |
| CF-7 | split-brain writer | `test_lease_renew_and_takeover`、`test_receipt_rejects_stale_epoch` | M3 |
| CF-8 | asset pollution | `test_gc_only_blob_shapes`、`test_index_concurrent_update` | M1 |
| CF-9 | downgrade | `test_updates_check_states` + 版本回退负例 | M1 |
| CF-10 | revoked artifact | 撤销列表负例（`tests/test_assets_cf.py` 既有） | M1 |
| CF-11 | link escape | `test_link_escape_allowed_by_design`（允许链接、拒绝越权读） | M1 |
| CF-12 | quota exhaustion | 配额记账负例（GC/传输/自检 journal 对账） | M1 |
| CF-13 | forged identity | `test_machine_id_required`、握手 `tree_identity_conflict` 用例 | M2 |
| CF-14 | forged or replayed receipt | `test_receipt_run_level_seq`、`test_receipt_cross_tree_401` | M3 |
| CF-15 | external-effect window | `test_cancel_sets_control`、`test_append_locked` | M3 |
| CF-16 | dual writer | `test_append_locked`、`test_lease_renew_and_takeover` | M3 |
| CF-17 | remote extraction matrix | `test_remote_provision_atomic`、`test_remote_tree_ops` | M5 |
| CF-18 | manifest replay | 仓库索引/计划新鲜度负例（`ready` 判定） | M1 |
| CF-19 | `.pth` cross-step pollution | `test_capsule_trust_monotonic`、环境锁 `.pth` 负例 | M1/M3 |
| CF-20 | uninstall/GC with a live lease | `test_uninstall_clears_root`、`test_uninstall_concurrent_two_trees`、`test_gc_refuses_store_root` | M4 |
| CF-21 | locked installation / tampered manifest | 锁定依赖安装门禁（`CF-21` 既有） | M1 |
| CF-22 | uv or network install during a run | 运行期网络/安装门禁（`CF-22` 既有） | M1 |

## 5. 门禁映射

| 里程碑 | 必须通过的用例组 | 附加 |
| --- | --- | --- |
| M0 | 冻结门禁：`check_protocol_status.py` PASS | 五份协议 + 设计摘要一致 |
| 全仓 | `scripts/release_gate.py` 预检：`python -m compileall -q operon src scripts` + `python -m pytest --collect-only -q tests` | 语法或收集错误在跑任何用例前即失败（2026-12-11 新增，`--skip-preflight` 可临时跳过） |
| M1 | 资产/环境/安全（gc、index、materialize、env_*、bridge、local_boundary） | CF-2/5/8/9/10/11/12/18/19(资产半)/21/22 |
| M2 | 胶囊/回执/环境（capsule_*、receipt_* 的构建侧、env_generation*） | CF-1/4/13 |
| M2.5 | 树/注册表/卸载/Windows | TC-DSK-072/075/076、F1/F2/F2b/F3/F5 |
| M3 | 回执/租约/slot（receipt_*、lease_*、cancel_*） | CF-6/7/14/15/16/19(step 半) |
| M4 | 能力/池/UI（capability_*、gateway_*、readiness_*） | CF-20、能力 parity |
| M5 | 跨机（remote_*、dispatch 远端、传输） | F4 |

## 6. 已知红项与处理

- `check_protocol_status.py`：已于 2026-12-11 重签 PASS 2.5（`APPROVAL-2.5.json` 更新 `design_sha256` + `freeze.json` 刷新）。2.6 内容变更仍须按签署流程另行签署。
- E2E 未运行：桌面壳依赖构建产物；先跑 `tests/e2e --collect-only` 确认收集，再由 M2.5 补齐。
- 禁止用"文档写了"代替"测试通过"；每个 CF 项在测试里有唯一可追溯的用例名。
