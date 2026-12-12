# 用户流程全量模拟与对象能力审计（USER-FLOW-SIMULATION）2026-12-11

> 目的：回答"你理解的树是什么对象"，把安装→建图→校验→运行→资产→胶囊→分发→远端→升级/退役的
> 全流程按真实代码重放一遍，列出用户可能的每一个动作，逐项判定现有**对象与方法**能否支撑，
> 并给出最终技术报告可直接引用的缺口清单与最小修法。
>
> **只读审计**：本次未改业务代码、未 commit、未 push、未写 `C:`；唯一新增文件是本文件。
> 所有 `file:line` 均在当前工作树核对；引用数字的实测口径见 §0.2（与任务给定基线不一致处已标注）。
>
> 输入材料：`docs/design/USER-ACTION-MATRIX-2026-12-11.md`（352 行，153 条动作）、
> `docs/design/PRODUCT-FLOW-2026-12-11.md`（542 行，流程 A–G）、
> `docs/design/ASSET-LINK-UI-2026-12-11.md`（139 行）、`operon/*`、`src/web/*`。

---

## 0. 口径、快照与可复现计数

### 0.1 快照

| 项 | 值 |
| --- | --- |
| 仓库 | `//wsl.localhost/Ubuntu-24.04/home/gavin/Operon`（WSL 侧 `/home/gavin/Operon`） |
| 起点 | `main` @ `05ede99d5`（沿用矩阵快照；工作树另有并行未提交改动，条数以 `git status --short` 为准） |
| 协议 | operator SDK v4；library 独立版本；`operon.graph/1` 信封 schema_version ∈ {2,3} |
| 判定口径 | 以**代码可达性**为准：动作目录 → HTTP 路由 → 服务方法 → 存储对象，四段任一段断即降级 |
| 本次新增 | 仅本文件（未新建补充表；153 条原表仍以矩阵为准，本文件 §3.3 重新出表） |

> **行号快照（重要）**：本文件 `file:line` 以 **2026-12-11 11:30 的工作树**为准（HEAD `05ede99d5`
> + 并行未提交改动）。审计期间树线正被另一条工作流补齐：`operon/tree_registry.py` 443 → **644 行**
> （`install:245`、`remove:304`、`point_current:329`、`_repoint_current:337`、`verify:445`、
> `_lease_running:349`），`operon/tree_cli.py` 89 → **142 行**（新增 `install/remove/verify` 子命令 `:102-115`），
> `operon/action_registry.py` 373 → **383 条**。§1–§3 的判定以 **11:10–11:20 基线**为准，
> 11:25–11:30 的落地统一记在 **§0.4 变更追记**，并已就地改写受影响的 API 行与动作判定。
> 若与最新工作树不符，请**按符号名重新定位**，不要直接信任行号。

### 0.2 计数（实测命令 + 与基线的差异）

| 指标 | 基线 | 实测 | 方法与结论 |
| --- | --- | --- | --- |
| 算子 | 1079 | **1079** | `len(json.load(library/seed/operator_index.json))` |
| Reader | 111 | **111** | `len(json.load(library/seed/reader_index.json))` |
| 路线 | 79 | **79** | `ls library/seed/routes` 条目数 |
| 非空资产计划 | 61 | **61** | `glob('library/seed/**/*.asset-plan.json')` = 1079 份，其中 `entries` 非空 61 份 |
| union 条目 | 20 | **20** | `library/seed/asset-plan.json` 的 `entries`；`plan_id=0387accd5600…`，`operators=1079`，`source=1`，`platform=any` |
| 动作注册 | 103 | **383** | `len(operon.action_registry.ACTIONS)` = 383（260 条由路由表自动生成 `ROUTE_ACTIONS` + 123 条手工 `A()`）；30 个 group；快照 11:20 |
| 用户动作 | 153 | **153** | 矩阵四张表 74–280 行，`PASS 83 / PARTIAL 36 / MISSING 27 / UNVERIFIED 7`（逐行重解析，见 §3.4） |

 > **口径差异（须在技术报告统一）**：任务给定的"103 条动作注册"在本工作树无法复现。
> `operon/action_registry.py` 全文有 123 处 `A(...)` 调用，`ROUTE_ACTIONS` 260 条，合并后
> `ACTIONS` 字典 383 条（`ui`/`cli`/`mcp` 三个表面各 383 条，权限分布 read 169 / write 159 /
> plugins 27 / edit 14 / run 11 / context 2 / assets:write 1）。103 很可能是旧快照或某个过滤口径
> （如仅 curated、或仅某前端可达子集），本文件一律使用 **383（260+123）**，并建议 lead 在
> `docs/OPERON_TECH_REPORT.md` 注明过滤口径而不是直接写 103。
>
> **目录在审计窗口内仍在长**：11:10 实测 373（251 条路由动作 + 122 条手工），11:20 复测已是
> 383（260+123），新增的 10 条集中在树线与发布线（如 `tree.verify` `action_registry.py:490`、
> `tree.install` `:498`、`tree.remove` `:501`）。引用本数字时请连同时间戳一起引用。

### 0.3 "树"在本项目的两种含义（先消歧）

| 术语 | 指什么 | 是否存在对象 | 证据 |
| --- | --- | --- | --- |
| **安装树**（install tree / version tree） | 一次安装/一个版本目录 + 机器指纹 + 运行端点 + 生命周期状态 | **存在** | `operon/tree_registry.py:61`（TreeRegistry）、`versions/<version>-<tree_fp>`、`operon/tree_cli.py` |
| **运行记录树**（execution tree） | 一次运行内部的步骤/依赖/重试结构 | **不存在** | 全仓只有一句注释 `operon/engine/supervisor.py:366`「than risk an execution tree the engine does not own」；无 `ExecutionTree`/`execution_tree` 任何类或字段 |
| 运行记录（job/run/回执） | 一次提交的运行态与可验证证据 | **存在，但为"记录"而非"树"** | `operon/plan_service.py:90`、`operon/run_history.py:29`、`operon/capsule/receipt.py:116` |

**一句话定义**：本项目的"树"= 安装树，即
`tree_fp = H(machine_id, install_uuid)`（`tree_registry.py:34,48`）标识的一份**版本化安装实例**，
其目录名为 `f"{version}-{tree_fp}"`（`tree_registry.py:53`），状态在 `active` / `retired` 之间迁移，
可被 `forget` 删除；它**不是**运行任务的执行树。

---

### 0.4 变更追记（Phase B：11:25–11:30 并发落地）

审计末尾复核时发现树线正被另一条工作流补齐。**本节记录"审计之后"的状态**；§1–§3 的判定
除已就地改写处，均按 11:10–11:20 基线保留，以与矩阵快照对齐。

| 原判定 | 11:30 状态 | 证据 | 仍缺 |
| --- | --- | --- | --- |
| O2 树写生命周期缺失（P0） | **大部分落地** | `TreeRegistry.install():245`（payload zip / staged source / uuid）、`remove():304`（confirm==fp、先 retire、`_repoint_current`）、`point_current():329`、`verify():445`；CLI `install/remove/verify` `tree_cli.py:102-115` | 无 `previous`；无 `rollback`/`upgrade`；install 不点 current（`add():110`） |
| T01 登记新安装树 MISSING | **PARTIAL** | 同上；`tree.install:498` 仍 `route=None`，无 HTTP/安装器绑定 | 动作/HTTP 入口 + 装完自动 `point_current` |
| T02 切换 current MISSING | **PARTIAL** | `point_current():329` 已有实现（原 R04） | CLI `tree switch` 或 `POST .../current` |
| T05 旧版本清理 PARTIAL | **PASS（策略已改）** | `installation_maintenance.py:124` 现"保留每棵树，只清暂存"；`remove()` 拒绝删 current/运行中 | 限额与 dry-run（可选） |
| T03 回滚 MISSING | **仍 MISSING** | 无 `previous`、无 rollback 命令 | 同左 |
| S5 权限错位 | **仍存在且扩大** | HTTP `state/forget/remove` 用 `authorize('edit')`（`control_api.py:1284,1296,1312`），动作目录声明 `permission="plugins"`（`action_registry.py:494-506`） | 统一 installation scope |
| O3 回滚保留冲突 | **已消解** | 见 T05 行 | — |

影响：§5.1 第 1 件（写生命周期）已大部分由并发工作流完成、第 2 件（保留策略）完全完成，本节据此
把 §5.1 重排为 5 件；§3.4 计数已按新判定更新；§4.5 的 P0 相应收缩。

## 1. 树对象：定义、存储、生命周期、API、UI

### 1.1 安装树的四元组

| 组成 | 定义 | 代码 |
| --- | --- | --- |
| 身份 | `machine_id` + `install_uuid` → `tree_fp`；`install_uuid` 首次生成后落盘 | `tree_registry.py:34` `machine_id()`、`:48` `compute_tree_fp()`、`:57` `install_uuid()` |
| 版本目录 | `versions/<version>-<tree_fp>`；`current` 可指向其中一棵 | `tree_registry.py:53` `tree_name()`、`:151` `_tree_path()`、`:199-223`（`_ensure_deletable` 内 `current` realpath 比较） |
| 端点 | `run/<tree_fp>.json`，含 `port` / `capabilities` / `headroom` / `pid` | `tree_registry.py:193` `_endpoint_path()`、`:263` `publish()`、`:305` `unpublish()`、`:316` `endpoints()` |
| 状态 | `active` / `retired`；注册表 `registry.json` | `tree_registry.py:78` `_load()`、`:94` `_save()`、`:162` `set_state()` |
| 单实例 | `run/trees/<tree_fp>.lock`（`flock`）+ 运行登记 `run/<tree_fp>.json` | `operon/run_lease.py:24,39,101`；`tree_registry.py:186-261` |

**关键事实（决定后续判定）**

1. `TreeRegistry.add()`（`tree_registry.py:108`）在仓内**没有任何生产调用方**，仅测试调用
   （`tests/test_tree_registry.py:35,38,52,60`、`tests/test_tree_cli.py:21`）。"把一棵新树登记进 fixed root"
   仍由仓外安装器完成；11:25 起 `operon tree install` 已是仓内 CLI 路径，但 HTTP/动作层仍缺（§0.4）。
2. `set_state()`（`:150`）**不校验状态迁移**：`retired → active` 只在 CLI `activate` 里被允许
   （`tree_cli.py:55-62`），HTTP `tree.state`（`control_api.py:1271`）直接用 `set_state`，因此
   HTTP 可以把任意树改成 active/retired，且**没有 redo/审计**。
3. `forget(delete=True)`（`:179-213`）有四道闸门：state 必须 `retired`（`tree_active`）、路径必须在
   `<root>/versions/` 下（`tree_path_invalid`）、不能是 `current` 的 realpath（`tree_is_current`）、
   不能有活实例（`tree_instance_running`，来自 `run/<fp>.json` 或 `flock` 抢锁失败）。
4. CLI 子命令现有 **list / activate / retire / install / remove / forget / verify**（`tree_cli.py:37,55,64,84,90,72,78`，
   解析器 `:102-115`）：11:25 起 `install`（`--payload`/`--source`/`--install-uuid`）与 `remove`（`--confirm`）已可用；
   **没有 undo、没有 unretire（只能 activate）、没有 rollback/upgrade，`install` 也不切换 `current`**。
5. 树还是**执行器**：`operon/scheduling.py` 用 `Executor:13` / `rank:62` / `choose_proxy:70` /
   `missing_requirement:88` / `env_score_query:99` 在端点间挑树跑任务 —— 安装树同时承担"算力端点"角色。
6. `operon/installation.py` 只负责 root/identity/profile 路径（`installed_root:42`、`stable_root:71`、
   `library_root:146`、`workspace_root:299`），**没有任何 upgrade/rollback 函数**。

### 1.2 安装树 API 面（三层）

| 层 | 能力 | 位置 | 权限 |
| --- | --- | --- | --- |
| 对象 | add / install / remove / point_current / verify / tree / trees / set_state / forget / publish / unpublish / endpoints / set_public_key | `tree_registry.py:110,245,304,329,445,130,136,162,172,263,305,316,143` | 无（进程内） |
| HTTP | `GET /api/v1/trees`、`GET /api/v1/trees/{tree_fp}`、`POST .../{tree_fp}/verify`、`POST .../state`、`POST .../forget`、`DELETE /api/v1/trees/{tree_fp}` | `control_api.py:1255,1261,1272,1284,1296,1312` | 读用 `authorize(request)`；写用 `authorize(request,'edit')`；**无 install/switch/rollback** |
| HTTP（文件浏览） | `GET /api/studio/trees/{fingerprint}/files`、`.../file` | `src/web/studio_api.py:477-493` | 只读 |
| CLI | `operon tree list/activate/retire/install/remove/forget/verify` | `tree_cli.py:37,55,64,84,90,72,78`；`remove` 需 `--confirm <tree_fp>` | 本地进程 |
| 动作目录 | `tree.list:487`、`tree.show:488`、`tree.verify:490`、`tree.state:494`、`tree.forget:497`、`tree.install:498`、`tree.remove:502` | `action_registry.py` | read / edit（`state/forget/remove` 声明为 `plugins`，与 HTTP 的 `edit` 不一致，见 §4.4 S5） |

**UI 入口：没有。** `frontend/src` 只有 Studio 的"树文件浏览"（`StudioConsole.tsx`/`studioApi.ts` 引用
`trees`），没有任何"安装树列表/状态/退役"页面；树的运维目前只在 CLI 与 HTTP。

### 1.3 生命周期（现状）

```
(安装器/CLI) --install--> versions/<v>-<fp> --add--> active --set_state--> retired --remove/forget--> gone
                              |                         ^  |                  |
                              |                         |  +--activate(CLI)--+
                              +--point_current(仅 active)--+   (HTTP state 也可，无审计)
                              desktop_server 启动时 publish(endpoint)；remove 先 retire 再 _repoint_current
```

- 启动：`scripts/desktop_server.py:179-200` 先 `prune_versions()`，再算 `tree_fp`（`run_history.py:158 resolve_own_tree`），
  再 `acquire_tree_lease()`；失败文案 `'这棵版本树已在运行；同一棵树不能重复启动。'`（`tree_instance_running`）。
- 发布端点：`desktop_server.py:297-299` → `publish(tree_fp, port, {"owner":True,"execute":True}, [], pid=os.getpid())`。
- 身份：`run_history.py:178 ensure_identity()` 在 `data/identity/<tree_fp>.ed25519` 生成并登记公钥；
  **没有轮换/吊销入口**。
- 安装：`TreeRegistry.install()` `:245`（zip 解包或 staged 目录，算 `payload_sha256`，校验版本号/路径/receipt/manifest），
  `tree_cli.py:84` 起 CLI 入口；**install 不点 `current`，要另调 `point_current()` `:329`**。
- 删除：`TreeRegistry.remove()` `:304`（`confirm==tree_fp`、先 retire、`_ensure_deletable`、`rmtree`、`_drop_runtime_files`、`_repoint_current`）。
- 清理：`installation_maintenance.py:124 prune_versions()` 现**保留每棵已安装树**，只清 `.install-*`/`.prune-*` 暂存目录（11:25 改）。

### 1.4 "安装树 vs 运行记录树"对比表

| 维度 | 安装树（存在） | 运行记录树（不存在，只有记录三件套） |
| --- | --- | --- |
| 对象 | `TreeRegistry` + `registry.json` 记录 | `Plan`（DAG 快照）+ `run`（RunHistory 目录）+ `job` + 回执链；无树 |
| 身份 | `tree_fp=H(machine_id,install_uuid)` | `run_id`（`run_history.py:154 new_run_id`）；plan 有 `plan_id`/`graph_sha256`；三者互不引用 |
| 存储 | `<root>/registry.json`、`versions/<v>-<fp>/`、`run/<fp>.json`、`run/trees/<fp>.lock`、`data/identity/<fp>.ed25519` | `data/runs/<run_id>/anchor.json`（`run_history.py:52,58`）+ events（`:87`）+ cap 目录（`job_paths.py:58 ensure_run_skeleton`）+ 回执事件链（`receipt.py:308 append_event`） |
| 生命周期 | active ⇄ retired → forgotten；进程级单实例锁 | run: submitted→running→(succeeded/failed/cancelled)；回执: 事件 append + `verify_chain` |
| API | `GET/POST /api/v1/trees*`、`operon tree *` | `POST /api/v1/plans`、`GET /api/v1/plans/{run_id}/*`、`GET /api/v1/receipts/{run_id}`、`GET /api/v1/jobs/*` |
| 可写性 | registry 可写（add/set_state/forget/publish） | 只能 append（事件/回执），**没有"树编辑"语义** |
| 并发 | `flock` 单实例；冲突即拒绝 | 多次 attempt 并存于同一 run；无跨 run 结构约束 |
| UI 入口 | 无（仅 studio 文件浏览） | 有：运行面板/产物/日志（`run.*` 12 条动作） |
| 现状判定 | **PARTIAL**：读齐、写半套（无 install/upgrade/rollback，无审计，权限语义错位） | **MISSING（树）/ PASS（记录）**：记录链完整可验，但没有"运行树"这个对象 |
| 用户价值 | 回答"我装了几份、哪份在跑、哪份能删" | 回答"这次运行跑了哪几步、每步什么状态"——目前只能靠 plan+events 拼 |

### 1.5 运行记录需不需要"树对象"？

**结论：不需要第二棵"可写执行树"，需要一棵"只读执行树视图"（derived view）。**

理由（按重要性）：

1. **执行结构已经存在，只是没被命名为树**：`PlanService.compile()`（`plan_service.py:19`）产出
   `Plan`，`units` 就是步骤节点，`submit()`（`:90`）校验 `binding` 必须覆盖"frozen plan"的
   environments/storage/inputs，否则 `missing_binding`。再造一棵可写树 = 第三份真源。
2. **因果序已有密码学载体**：回执事件链 `verify_chain`（`receipt.py:116`）、`verify_delta`（`:200`）、
   `owner_merge`（`:223`）已经能证明"谁在第几步做了什么"；树对象只会重复它。
3. **用户真正缺的是视图不是存储**：现在要回答"这棵树长什么样、哪步在哪个环境/哪台远端跑、
   第 2 次 attempt 重跑了哪些节点"，必须同时查 plan、`/api/v1/plans/{run_id}/attempts`（`plan_api.py:95`）、
   events、receipt 四处 —— 缺的是 `run_id → (units, edges, attempts, events, receipts)` 的**派生端点**。
4. **反例成本**：若引入可写 ExecutionTree，必须定义 plan 变更后树如何迁移、attempt 与节点的多对多、
   远端执行时树的权威端在哪（`plan_service.py` 的 `remote-plan-` 分支说明远端也有 run 副本），
   这些都会与"回执不可篡改"冲突。

**最小修法（P1）**：新增 `operon/execution_view.py`（纯派生，不落盘）：
`view(run_id) -> {nodes:[{unit_id,operator,library,library_version,environment_ref,status,attempts[]}],
edges:[...], receipts:[...], digests:{plan_id,graph_sha256}}`，挂 `GET /api/v1/plans/{run_id}/tree`。
若坚持要"对象"，也应是 `ExecutionView`（无状态、可重建），而不是有生命周期的 `ExecutionTree`。

---

## 2. 全流程重放（12 条端到端旅程）

记号：**PASS** 用户可达且行为正确；**PARTIAL** 有路径但缺关键环节；**MISSING** 无路径；
**UNVERIFIED** 代码存在但本次无法确认用户可达。每条旅程末尾给"当前结论"。

### J1 首次安装与启动（Windows 安装器 / 源码）

| # | 用户动作 | 对象/方法（file:line） | 期望结果 | 现状 | 失败时用户看到什么 |
| --- | --- | --- | --- | --- | --- |
| 1 | 下载并双击 `Operon_Setup.exe` | 安装器（仓外） | 选目录、装完可启动 | PASS（矩阵 U001） | 安装失败弹窗；无静默/企业分发 |
| 2 | 安装器写版本目录并登记树 | `TreeRegistry.install()` `tree_registry.py:245`（add `:110`） | `versions/<v>-<fp>` 出现且 `active` | **PARTIAL**（Phase B 上修）：CLI `operon tree install` 可用，但安装器仍无调用点、不切 `current` | 版本号/路径非法或 receipt 缺失 → `tree_invalid`；已存在 → `tree_exists` |
| 3 | 双击桌面图标 | `desktop_server.py:179-200`：`prune_versions` → `resolve_own_tree` → `acquire_tree_lease` | 起服务并开窗 | PASS（矩阵 U003） | 首次启动无进度提示（矩阵备注） |
| 4 | — | `run_history.py:178 ensure_identity` 生成树身份 | `data/identity/<fp>.ed25519` | PASS | 磁盘只读 → 启动失败，文案来自异常 |
| 5 | — | `desktop_server.py:297-299` → `TreeRegistry.publish` `tree_registry.py:263` | `run/<fp>.json` 出现端点 | PASS | 端口占用 → 发布失败 |
| 6 | 观察首页/健康 | `/health`、`/ready`（矩阵 §0 路由探测） | 200 | PASS | 503 时前端提示弱 |
| 7 | 首次进入工作区 | `workspace_root` `operon/installation.py:299` | 工作区目录/示例 | PASS | 路径不可写 → 报错 |

**结论：PARTIAL（Phase B 上修）** —— 仓内已有 `install`（payload/staged source、fingerprint、receipt/manifest 自检）
与 `operon tree install`，装树不再是真空；但仍无安装器调用点、install 不切换 `current`、`_load` 不校验目录存在。

### J2 日常启动与"同一棵树只能跑一个实例"

| # | 用户动作 | 对象/方法 | 期望 | 现状 | 失败时看到什么 |
| --- | --- | --- | --- | --- | --- |
| 1 | 再次双击图标 | `run_lease.py:101 acquire()` | 拒绝第二实例 | PASS | `'这棵版本树已在运行；同一棵树不能重复启动。'`（`desktop_server.py`） |
| 2 | 想知道"谁在跑、占哪个端口" | 无 API | 看到 pid/port/启停时间 | **MISSING** | 只有 `tree list`（`tree_cli.py:37`、`control_api.py:1255`）间接看端口 |
| 3 | 崩溃后重启 | `run_lease` 残留锁 | 自愈或提示清理 | **UNVERIFIED** | 若锁残留且无 stale 判定，用户会永久无法启动 |
| 4 | 强制接管 | 无入口 | 接管/清理 | MISSING | 只能任务管理器杀进程 |
| 5 | 查看历史启动 | `events.log` | 时间线 | PARTIAL | 无 UI |

**结论：PARTIAL** —— 单实例保护有了，但缺"租约可见性/残留自愈/强制接管"三件，属 P1
（否则一次崩溃就可能让用户以为"软件坏了"）。

### J3 建图 → 保存路线（CAS）

| # | 用户动作 | 对象/方法 | 期望 | 现状 | 失败时看到什么 |
| --- | --- | --- | --- | --- | --- |
| 1 | 打开画布 | 会话文档（`documents.py:63 DocumentHub`） | 加载上次图 | PASS | — |
| 2 | 拖入算子 | `apply(op="add_node")` `documents.py:245` | 节点出现 | PASS | `invalid_command` |
| 3 | 连线 | `apply(op="connect")`；随后 `analyze_graph` 校验契约 | 合法则连上 | PASS | `incompatible_contract`（`documents.py:245` 内抛出） |
| 4 | 改节点参数 | `apply(op="update_node")`；`id/kind` 不可变 | 参数更新 | PASS | `invalid_patch`「Node ID and kind are immutable」 |
| 5 | 保存 | `api.py:274 save_workflow` → `routes.py:129 save()` | 版本 +1 落盘 | PASS | 绑定缺失→`GraphError`；`revision_conflict`→`'流程已被其他页面更新，请重新打开。'`（`api.py:274` 捕获 `CommandError.code=='revision_conflict'`） |
| 6 | 两人同时保存 | `routes.py:139`：`previous.version != expected_version` → `fail(...)` | 后写者被拒 | PASS | `'路线已在其他页面更新，请重新打开或另存为，避免覆盖。'`（`routes.py:129` 内） |
| 7 | 另存为新路线 | `payload.id` 为空 → `route_<uuid12>`，version=1 | 新文件 | PASS | 原 id 不在→`KeyError("原路线已不存在，请另存为新路线。")`（`routes.py:129`） |
| 8 | 撤销/重做 | `documents.py:340 undo(..., redo=False)`；HTTP `graph.undo:412`、`graph.redo:414` 共用 `/undo` 路径（redo 由 body 标记） | 一步可逆 | PASS（路径复用是 P2 命名问题，不是缺陷） | 超界→`CommandError` |
| 9 | 导出图 | `graph.export:405 POST /api/v1/graphs/export` | 得到 `operon.graph/1` 信封 | **UNVERIFIED**：仓内 `protocol_document()` 只被 `operon/examples/build.py:168` 调用，导出实现未走统一信封 | 可能得到"裸 Graph"而非带 `graph_sha256` 的文档 |

**结论：PASS（保存链）/ UNVERIFIED（导出信封）** —— 保存的 CAS、绑定回填、版本自增都真实存在，
是当前最完整的一条链路；导出是协议一致性的薄弱点。

### J4 就绪校验（提交前）

| # | 用户动作 | 对象/方法 | 期望 | 现状 | 失败时看到什么 |
| --- | --- | --- | --- | --- | --- |
| 1 | 点"校验" | `graph.validate:400 POST /api/v1/workflows/validate` | 报告缺什么 | PASS | — |
| 2 | 缺算子 | `readiness.py:33 required_ids()` | 列出缺失算子 | PASS | 清单 |
| 3 | 缺脚本/工具 | `readiness.py:55 required_scripts()` | 列出 | PASS | 清单 |
| 4 | 缺绑定版本 | `readiness.py:72 scoped_pins()`；`graph_protocol.py:113 validate_graph_document(require_bindings=)` | 精确到节点 | PASS | 节点级 |
| 5 | 输入文件变更 | `readiness.py:215 _input_stamps()` | 输入戳失配提示 | PASS | 戳不一致 |
| 6 | 环境/依赖 | `readiness.py:132 inspect_declared_environment()`、`:94 environment_identity()` | 环境可解析 | PARTIAL | 远端环境不存在时提示不够具体 |
| 7 | 提交前强校验 | `readiness.py:366 require_ready()` | 阻断 | PASS | 抛错→前端 toast |
| 8 | 全量还是首条 | `:251 validate()` → `_validate:283` 聚合 | 全量 | PASS | — |

**结论：PASS** —— 对象层做得最扎实的一块（`ReadinessService` 209 起，方法齐全）。
唯一缺口是"校验结果没有结构化落盘"，无法在运行后追溯"当时校验通过的是什么图"（P2）。

### J5 运行（compile → submit → 轮询 → 产物 → 回执）

| # | 用户动作 | 对象/方法 | 期望 | 现状 | 失败时看到什么 |
| --- | --- | --- | --- | --- | --- |
| 1 | 点"运行" | `POST /api/v1/plans/compile`（`plan_api.py:60`）→ `PlanService.compile` `plan_service.py:19` | 得到 Plan | PASS | 校验错误 |
| 2 | 提交 | `POST /api/v1/plans`（`plan_api.py:65`，202）→ `submit()` `plan_service.py:90` | 202 + run_id | PASS | `missing_binding`（binding 未覆盖 frozen plan） |
| 3 | 无共享池时 | `_call()` 抛 `'RunPlan execution requires the existing shared host pool'` | 明确不可用 | PARTIAL | 该文案是英文技术句，用户难懂；且**本地无回退**（`operon/application.py:535` 同样强调无本地 fallback） |
| 4 | 远端池 | `pool_remote` + `pool_client.request('plan.submit')` | 远端执行 | PASS | 连接失败→`engine_unavailable` |
| 5 | 看进度 | `GET /api/v1/plans/{run_id}` `plan_api.py:70` → `details:110` | 状态 | PASS | — |
| 6 | 看步骤 | `attempts:95`、`events:88` | 每步状态 | PARTIAL | **没有"运行树"视图**：节点→单元→attempt 要前端自己拼 |
| 7 | 看产物 | `artifacts:103`、`.../files:120`、`preview:128` | 列表/预览 | PASS | — |
| 8 | 取消 | `cancel:75` → `cancel:114` | 停止 | PASS | 已完成不可撤 |
| 9 | 验回执 | `GET /api/v1/receipts/{run_id}`（`action_registry.py:458`）→ `verify_chain` `receipt.py:116` | 链可验 | PASS | `ReceiptError`（`receipt.py:38`） |
| 10 | 找"这次跑的树" | 无 | 步骤树 | **MISSING** | 只能看 plan JSON |

**结论：PARTIAL** —— 提交/查询/产物/回执四段齐备，但（a）依赖外部共享池且无本地回退，
（b）"plan"命名与资产 plan、graph digest 混淆，（c）缺运行树视图（§1.5）。

### J6 资产准备（计划 → 安装 → 注入）

| # | 用户动作 | 对象/方法 | 期望 | 现状 | 失败时看到什么 |
| --- | --- | --- | --- | --- | --- |
| 1 | 运行前看到"缺资产" | — | 明确缺哪个资源 | PARTIAL | 依赖 readiness 的错误文本 |
| 2 | 查看资产计划 | `assets.plans_list:272`、`assets.plan_show:277` | 列表/详情 | PASS | — |
| 3 | 发布计划 | `assets.plan_publish:281 POST /api/v1/assets/plans` | 落 `plan_id` | PASS（`assets/plan.py:243 finalize_plan`、`:81 plan_path`） | — |
| 4 | 安装 | `assets/install.py:124 install_plan()` | 下载/解包到 store | PASS | `AssetError` |
| 5 | 注入共享资产 | `assets/inject.py:139/160/182`（library/capsule/shared） | 资产可见 | PASS | — |
| 6 | 校验已安装资产 | **无 `assets/verify.py`** | 校验 digest/size | **MISSING** | 只能重装 |
| 7 | 断点/取消/进度 | `assets/install.py:124` 内部 | 可续传可取消 | UNVERIFIED | 大文件体验未知 |
| 8 | union 计划一致性 | `assets/plan.py:482 build_library_plan`、`:532 write_library_plan`；`library/seed/asset-plan.json`（20 条） | 20 条与 1079 算子对齐 | PASS | — |

**结论：PARTIAL** —— plan/install/inject 三段都有对象，缺"验证 + 进度 + 取消"三件套；
`61 份非空计划 / 20 条 union` 是当前真实规模，UI 需要能承受这个量级。

### J7 胶囊创建 → 打开预览 → 接受

| # | 用户动作 | 对象/方法 | 期望 | 现状 | 失败时看到什么 |
| --- | --- | --- | --- | --- | --- |
| 1 | 从路线创建胶囊 | `POST /api/v1/capsules`（`action_registry.py:288`）→ `CapsuleService.build` `service.py:1345` | 目录 + manifest | PASS | 缺库→`_checks:1193` 报 blocked |
| 2 | 打开预览 | `open_preview` `service.py:1424`（接受 capsule_id 或 archive） | 只读预览 | PASS | 归档损坏→`_materialise:1640` |
| 3 | 看详情 | `inspect` `service.py:1413`、`list:1540` | 元数据 | PASS | — |
| 4 | 看资产计划 | `asset_plan:1416` → `_asset_plan:1530` | 计划 | PASS | — |
| 5 | 看库是否匹配 | `capsule.library_check:306`（动作标 **blocked**） | 依赖库清单 | PARTIAL | 只能看 build 时的 `_checks` 报告 |
| 6 | 看身份/公钥 | `capsule.identity:299`（动作标 **blocked**） | 签名者 | PARTIAL | `_identity:1098` 有数据，无独立端点 |
| 7 | 接受胶囊 | `capsule.accept:324` → `accept:1863` | 记录 accepted_by/note | PASS | — |
| 8 | 拒绝 | `reject:329` → `reject:1924` | 记录原因 | PASS | — |
| 9 | 验证胶囊完整性 | **`verify_capsule` `capsule/verify.py:38` 无服务方法** | 一键校验 | **MISSING** | 用户看不到"这胶囊是否被改过" |

**结论：PARTIAL** —— 生命周期（build/accept/reject/remove）完整，但 **verify 是孤儿 API**
（模块级函数存在、`CapsuleService` 无 `verify`/`verify_step`），且 identity/library 两个动作为 blocked。

### J8 胶囊改包（repack）→ 导出 → 导入

| # | 用户动作 | 对象/方法 | 期望 | 现状 | 失败时看到什么 |
| --- | --- | --- | --- | --- | --- |
| 1 | 改绑定后重打包 | `capsule.repack:311` → `repack:1785`（`_spec_from_capsule:1746`） | 新 digest | PASS | 规格冲突 |
| 2 | 导出 | `capsule.export:316` → `export:1593` → `_publish:1325` | `.capsule` 归档 | PASS | 目标已存在 |
| 3 | 导入 | `capsule.import:320` → `import_archive:1673` | 落地 | PASS | 重复 id/digest 冲突 |
| 4 | 导入前预检 | `import_` `:1668` / `_materialise:1640` | 拒绝恶意 zip | PASS | 路径穿越等 |
| 5 | repack 后身份 | `_identity:1098` 是否重签 | 新 digest 对应新签名 | **UNVERIFIED** | 若沿用旧签名，回执链会指向旧内容（P1 风险） |
| 6 | 删除 | `capsule.remove:333` → `remove:1584`（`force`） | 删除 | PASS | 有运行中禁止 |

**结论：PARTIAL** —— 改包/导出/导入都有方法；缺"repack 后签名与回执是否一致"的显式契约，
建议 `repack` 强制返回 `old_digest/new_digest/signature` 三元。

### J9 wheel 打包 → 导入 → 冲突 → 回滚 → 卸载

| # | 用户动作 | 对象/方法 | 期望 | 现状 | 失败时看到什么 |
| --- | --- | --- | --- | --- | --- |
| 1 | 打包 library 为 whl | `library_wheel.py:918 build_library_wheel` | `*.whl` + 元数据 | **PARTIAL**：无 `wheel.*` 动作组，HTTP 不可达；调用方在 `src/web/library_api.py`、`studio_api.py` | 用户只能走内部/CLI |
| 2 | 检查 whl | `inspect_library_wheel:1046`、`is_library_wheel:431`、`extract_library_wheel:1298` | 清单 | PARTIAL（同上） | — |
| 3 | 安装 | `library.install:364` → `install_library` `library_install.py:1095`；`is_library_archive:85` 接受 whl | 装上 | PASS | `LegacyLibrary:47`/`LibraryFormatError:59`/`LibraryConflict:64` |
| 4 | 冲突 | `LibraryConflict`（:64）、`RoutePinMismatch:81` | 明确冲突项 | PASS | 冲突列表 |
| 5 | 回滚/恢复 | `restore_library:639`、`library.restore:370` | 恢复旧库 | PARTIAL | 恢复点由 `_release:306` 记录，UI 无"选版本"入口 |
| 6 | 卸载 | `library.remove:373` → `uninstall_library:1237` | 卸载 | PASS | 被路线 pin 时拒绝 |
| 7 | 集合导入 | `import_collection:389`、`import_archive:392`、`install_routes_collection:1391` | 路线包 | PASS | — |

**结论：PARTIAL** —— 安装/卸载/冲突/集合都 PASS，**打包与检查没有产品动作**（只有库函数），
这是"WHEEL 协议"在动作目录里唯一的空档（P1）。

### J10 远端：查询 → 传输 → 运行

| # | 用户动作 | 对象/方法 | 期望 | 现状 | 失败时看到什么 |
| --- | --- | --- | --- | --- | --- |
| 1 | 打开远端面板 | `GET /api/remote`、`/api/remote/summary`（`remote_api.py:23,27`） | 列表 | PASS | — |
| 2 | 新增/连接 | `POST /api/remote/profiles:31`、`/{key}/connect:35` | 连上 | PASS | 认证失败 |
| 3 | 安装/刷新 | `/{key}/install:39`、`/refresh:47`、`/build:54`、`/setup:58` | 装好 | PASS | — |
| 4 | 库检查/安装/同步 | `/{key}/library/check:62`、`/install:66`、`/sync:70`、`/plan:74`、`/status:78` | 库一致 | PASS | `RoutePinMismatch` |
| 5 | 环境准备 | `/{key}/environments/prepare:92`、`dependencies/download:98`、`cancel:102`、`retry:106`、`repair:110`、`log:114` | 环境可用 | PASS | — |
| 6 | 资源 | `/{key}/resources:118`、`link:122`、`download:130`、`unlink:139`、`cancel:143`、`log:147` | 数据就位 | PASS | — |
| 7 | 池 | `/{key}/pool:151`、`/pool/stop:155` | 算力可用 | PASS | — |
| 8 | 信任/断开/移除 | `/{key}/trust:159`、`/disconnect:164`、`/remove:169`、`/browse:174`、`/source:178` | 生命周期 | PASS | — |
| 9 | 在远端跑 | `plan_service.py` 的 `remote-plan-` 分支 → `canvas_plans.remote_reference` | 远端 run | PASS | — |
| 10 | 远端"运行树" | 无 | 视图 | MISSING | 与 J5 同缺 |

**结论：PASS（动作面）** —— 远端是全仓最大的动作面（83 条），能力齐；问题是**粒度太细**，
默认 UI 不应全暴露（见 §5）。真正缺口仍是"运行树视图"与统一 id 语义。

### J11 升级 → 回滚

| # | 用户动作 | 对象/方法 | 期望 | 现状 | 失败时看到什么 |
| --- | --- | --- | --- | --- | --- |
| 1 | 装新版本 | `TreeRegistry.install()` `:245` / `operon tree install` | 新 `versions/<v>-<fp2>` | PASS（Phase B 起仓内可做） | `tree_exists`/`tree_invalid` |
| 2 | 启动新树 | `desktop_server.py:179-200`；tree_fp 不同则租约不冲突 | 新树并行可跑 | PASS | — |
| 3 | 切换 `current` | `TreeRegistry.point_current()` `:329`；**无 CLI/HTTP/动作入口** | 一键切换 | **PARTIAL**（方法有、入口无） | 只能手工改链接 |
| 4 | 回滚到上一版 | **registry 无 `previous` 字段/历史** | 一键回滚 | **MISSING** | 只能 `tree activate <tree_fp>`（`tree_cli.py:55`），前提是用户记得 fp |
| 5 | 旧版本清理 | `installation_maintenance.py:124 prune_versions()` 保留所有已安装树 | 保留可回滚点 | PASS（Phase B 起） | 只清暂存目录 |
| 6 | 版本可见性 | `GET /api/v1/trees` `control_api.py:1255` | 列出所有树+版本 | PASS | — |
| 7 | 升级失败恢复 | 无事务概念 | 回到旧树 | PARTIAL | 靠用户手动 activate |

**结论：PARTIAL（Phase B 上修）** —— 11:25 起仓内已有 `install()`/`remove()`/`point_current()`，
"装新版本"与"删旧版本"不再是真空；但"切换"没有入口、"回滚"没有 `previous` 承载，
`upgrade` 仍只是"再装一棵树"，回滚点仍靠用户记 `tree_fp`。

### J12 退役 → 卸载 → 树运维

| # | 用户动作 | 对象/方法 | 期望 | 现状 | 失败时看到什么 |
| --- | --- | --- | --- | --- | --- |
| 1 | 退役 | `POST /api/v1/trees/{fp}/state`（`control_api.py:1271`）或 `operon tree retire`（`tree_cli.py:64`） | state=retired | PASS（HTTP 权限为 `edit`，语义错位） | 未知树 404 `tree_unknown` |
| 2 | 撤销退役 | 只能 `activate`（`tree_cli.py:55`） | 恢复 active | PARTIAL（无 UI / 无 "unretire" 动作） | — |
| 3 | 删除树 | `DELETE /api/v1/trees/{fp}` `control_api.py:1312` → `TreeRegistry.remove()` `:304`（`confirm==tree_fp`，先 retire 再 `_repoint_current`） | 目录删除 | PASS（Phase B 起） | 422 `invalid_request`；409 运行中/`tree_is_current` |
| 4 | 删除时正在跑 | `run/<fp>.json` 或 `flock` | 拒绝 | PASS | `tree_instance_running` |
| 5 | 删除 current | realpath 比较 | 拒绝 | PASS | `tree_is_current` |
| 6 | 看树内文件 | `src/web/studio_api.py:477-493` | 浏览 | PASS（只读） | — |
| 7 | 审计"谁退役/删除了" | registry 只存 state | 审计日志 | **MISSING** | 无 |
| 8 | 批量清理（多树） | 无 | 批量 | MISSING | 逐个 CLI |

**结论：PARTIAL（Phase B 起主体 PASS）** —— `remove()` 的 confirm/retire/current/运行中四道闸门 + `verify()`
构成完整对象级保护，值得在报告里正面写；仍缺审计日志、批量清理与 installation 级权限（S5）。

---

## 3. 动作全集（153 + 30 = 183）

### 3.1 口径

- **原 153 条**：逐条取自 `docs/design/USER-ACTION-MATRIX-2026-12-11.md` 的四张表（U001–U153），
  verdict 沿用矩阵判定（本次未逐条重审；凡本次代码核对与之冲突的，已在 §2 旅程与 §4 中标出）。
- **新增 30 条**：安装树 12 条（T）、协议 12 条（P）、跨域 6 条（X）。只收「用户/运维真的会做，
  但矩阵没有作为一个动作列出来」的项；不把内部函数当动作。
- **修复归属**：P0 = 不做则产品叙事不成立；P1 = 做错会反复伤用户；P2 = 体验/一致性问题。

### 3.2 新增动作（T 安装树 / P 协议 / X 跨域）

| 编号 | 类 | 动作 | verdict | 修复归属 |
| --- | --- | --- | --- | --- |
| T01 | T | 登记新安装树（install → registry.add） | PARTIAL（Phase B：CLI+registry 有，安装器/HTTP/current 缺） | P1 |
| T02 | T | 切换 current 到另一棵树 | PARTIAL（Phase B：point_current 有，入口缺） | P1 |
| T03 | T | 回滚到上一个 active 树 | MISSING | P0 |
| T04 | T | 撤销退役（unretire） | PARTIAL | P1 |
| T05 | T | 旧版本清理（prune，含保留策略） | PASS（Phase B：改为保留每棵树） | — |
| T06 | T | 查看谁在跑（租约/端点可见） | MISSING | P1 |
| T07 | T | 残留锁接管（崩溃自愈） | MISSING | P1 |
| T08 | T | 手动发布/下线端点 | PARTIAL | P2 |
| T09 | T | 轮换/吊销树公钥 | MISSING | P2 |
| T10 | T | 浏览树内文件 | PASS | — |
| T11 | T | 退役/激活（状态机） | PASS | P1（权限语义） |
| T12 | T | 树操作审计日志 | MISSING | P2 |
| P01 | P | GRAPH 导出为 operon.graph/1 信封 | UNVERIFIED | P1 |
| P02 | P | GRAPH 文档导入 + digest 校验 | PARTIAL | P1 |
| P03 | P | GRAPH schema 2→3 迁移 | PARTIAL | P2 |
| P04 | P | 节点绑定三件套编辑（library+version+operator） | PARTIAL | P1 |
| P05 | P | GRAPH 冻结/签名（freeze.json） | PARTIAL | P1 |
| P06 | P | PLAN 编译 | PASS | — |
| P07 | P | PLAN 提交/查询/取消/事件/产物/日志 | PASS | — |
| P08 | P | PLAN 导出 | MISSING | P2 |
| P09 | P | plan_id / run_id / graph_sha256 三域 id 统一 | MISSING | P0 |
| P10 | P | CATALOG 浏览与安装 | PASS | — |
| P11 | P | CATALOG 条目来源/信任 | MISSING | P2 |
| P12 | P | WHEEL 打包与检查（产品动作） | PARTIAL | P1 |
| X01 | X | 胶囊完整性校验（verify/verify_step） | MISSING | P0 |
| X02 | X | 资产校验（store digest/size） | MISSING | P1 |
| X03 | X | 回执增量校验 | PASS | — |
| X04 | X | 运行树视图（run → units → attempts → receipts） | MISSING | P0 |
| X05 | X | 校验结果留痕（可追溯「当时通过的图」） | MISSING | P2 |
| X06 | X | 错误码/文案统一（英文技术句外露） | PARTIAL | P2 |

新增项的关键证据（避免与 §2 重复，只列对象断点）：

- `T01`：11:25 起 `TreeRegistry.install()` `tree_registry.py:245` + CLI `tree_cli.py:84` 已有路径；剩 HTTP/动作入口与 `current` 切换。
- `T02/T03`：`tree_registry.py:199-223` 只读比较 `current`；registry 无 `previous`/切换历史字段。
- `T05`：`installation_maintenance.py:124` 由 `desktop_server.py:179-200` 启动时自动调用。
- `T06/T07`：`run_lease.py:101 acquire()` 只返回争用结果，无「查询/接管」方法；无 HTTP。
- `T09`：`tree_registry.py:143 set_public_key()` 仅在 add 时使用；无轮换/吊销。
- `T11`：`control_api.py:1271` 用 `authorize(request,'edit')`（工作流编辑权限）管安装树状态。
- `P01`：`graph_protocol.py:90 protocol_document()` 仅 `operon/examples/build.py:168` 调用。
- `P02/P03`：`graph_protocol.py:113 validate_graph_document()`、`:207 upgrade_document()` 无 HTTP 动作。
- `P04`：`graph_models.py:66,69,70` 三字段齐备；`src/web/api.py:274` 有 `backfill_graph` 回填，但无编辑 UI。
- `P05`：`docs/design/protocols/freeze.json` 存在，`GRAPH-v1.md` 不存在（`graph_protocol.py:1-6` 引用它）。
- `P08`：`operon/plan_export_service.py` 模块存在；`action_registry` 无 `plan.export`。
- `P12`：`library_wheel.py:918 build_library_wheel`、`:1046 inspect_library_wheel`；动作目录无 `wheel` 组。
- `X01`：`capsule/verify.py:38 verify_capsule`、`:81 verify_step`；`CapsuleService`（`service.py:1041`）无对应方法。
- `X02`：`operon/assets/` 无 `verify.py`；校验逻辑内联在 `assets/install.py:124`。
- `X04`：`supervisor.py:366` 仅注释；`plan_api.py:95 attempts` 是最接近的数据源。

### 3.3 总表（183 条）

| 编号 | 类型 | 动作 | verdict | 归属 |
| --- | --- | --- | --- | --- |
| U001 | A | 获取并安装（Windows） | PASS | — |
| U002 | A | 服务器或源码方式安装 | PASS | — |
| U003 | A | 首次启动桌面窗口 | PASS | — |
| U004 | A | 浏览器打开界面 | PASS | — |
| U005 | A | 冷启动空态说清下一步 | PASS | — |
| U006 | A | 导入算子库（合法 .whl） | PASS | — |
| U007 | A | 导入损坏包 | PASS | — |
| U008 | A | 导入旧版 8.x 库 | PASS | — |
| U009 | A | 导入同名冲突 | PASS | — |
| U010 | A | 导入恶意路径/越界 zip | UNVERIFIED | P0 |
| U011 | A | 从示例/模板开始 | PASS | — |
| U012 | A | 打开已保存路线 | PASS | — |
| U013 | A | 新建空白画布 | PASS | — |
| U014 | A | 添加算子 | PASS | — |
| U015 | A | 连线 | PASS | — |
| U016 | A | 填参数 | PASS | — |
| U017 | A | 必填/类型不符被拦住 | PARTIAL | P1 |
| U018 | A | 环境检查 | PASS | — |
| U019 | A | 一键装依赖 | PASS | — |
| U020 | A | 运行 | PASS | — |
| U021 | A | 看进度/日志 | PASS | — |
| U022 | A | 结果预览 | PASS | — |
| U023 | A | 下载结果 | PASS | — |
| U024 | A | 用外部查看器打开 | PASS | — |
| U025 | A | Ctrl+S 保存 | PASS | — |
| U026 | A | 关掉再开还在 | PASS | — |
| U027 | A | 换界面语言 | PASS | — |
| U028 | A | 换主题 | PASS | — |
| U029 | A | 查快捷键 | PASS | — |
| U030 | A | 查版本/关于 | PARTIAL | P2 |
| U031 | A | 查帮助/跳文档 | PARTIAL | P2 |
| U032 | A | 检查更新 | PASS | — |
| U033 | A | 升级 | PARTIAL | P1 |
| U034 | A | 降级 | MISSING | P1 |
| U035 | A | 卸载 | MISSING | P2 |
| U036 | A | 卸载残留清理 | MISSING | P2 |
| U037 | A | 安装自检 | PARTIAL | P2 |
| U038 | A | 数据目录在哪/能否搬 | PARTIAL | P2 |
| U039 | B | 换本地输入数据 | PASS | — |
| U040 | B | 选远端路径数据 | PASS | — |
| U041 | B | 多文件组合输入 | PASS | — |
| U042 | B | 文件被换/缺哈希要告警 | PARTIAL | P0 |
| U043 | B | 清空/解绑输入 | UNVERIFIED | P2 |
| U044 | B | 查看资源清单 | PASS | — |
| U045 | B | 大资源只链接不复制 | PASS | — |
| U046 | B | 解除资源链接 | PARTIAL | P1 |
| U047 | B | 下载资源/看进度/取消 | PASS | — |
| U048 | B | 下载中断后续传 | PARTIAL | P1 |
| U049 | B | 配置资源根目录 | PARTIAL | P1 |
| U050 | B | 搜索算子（库目录） | PASS | — |
| U051 | B | 收藏/最近使用算子 | MISSING | P2 |
| U052 | B | 按分类/标签浏览 | PASS | — |
| U053 | B | 查算子说明与参数文档 | PASS | — |
| U054 | B | 看算子源码 | PASS | — |
| U055 | B | 只重跑某一步 | PARTIAL | P1 |
| U056 | B | 取消运行 | PASS | — |
| U057 | B | 卡死任务强杀 | PARTIAL | P1 |
| U058 | B | 并发/排队控制 | PASS | — |
| U059 | B | 设置超时 | UNVERIFIED | P1 |
| U060 | B | 断点续跑 | MISSING | P0 |
| U061 | B | 服务重启后任务还在 | PARTIAL | P1 |
| U062 | B | 单步失败重试 | PASS | — |
| U063 | B | 看完整日志 | PASS | — |
| U064 | B | 导出日志文件 | PARTIAL | P2 |
| U065 | B | 结果表格/图交互 | PASS | — |
| U066 | B | 批量下载结果 | MISSING | P2 |
| U067 | B | 删除运行记录/产物 | MISSING | P1 |
| U068 | B | 从历史恢复到画布 | PASS | — |
| U069 | B | 复制/粘贴子图 | PASS | — |
| U070 | B | 撤销/重做 | PASS | — |
| U071 | B | 多页面并行 | PASS | — |
| U072 | B | 页面重命名/关闭 | PASS | — |
| U073 | B | 删除已保存路线 | PARTIAL | P2 |
| U074 | B | 另存为副本 | PASS | — |
| U075 | B | 导入工作流文件 | PASS | — |
| U076 | B | 导出路线为 YAML | PASS | — |
| U077 | B | 编译执行计划 | PASS | — |
| U078 | B | 计划导入与绑定检查 | PASS | — |
| U079 | B | 提交计划拿回执 | PARTIAL | P1 |
| U080 | B | 导出记录满了怎么办 | PASS | — |
| U081 | B | 生产环境/共享池运行 | PASS | — |
| U082 | B | 远端环境准备与重试 | PASS | — |
| U083 | B | 远端库同步 | PASS | — |
| U084 | B | 远端断线重连 | PASS | — |
| U085 | B | 信任主机指纹 | PASS | — |
| U086 | B | 增删服务器配置 | PASS | — |
| U087 | B | 资产清单导入导出 | PASS | — |
| U088 | B | 资产计划查看/预检/发布 | PARTIAL | P0 |
| U089 | C | 新建算子脚手架 | PASS | — |
| U090 | C | 结构检查 | PASS | — |
| U091 | C | 写 v3 声明与相邻 Markdown | PASS | — |
| U092 | C | 单算子打包 | PASS | — |
| U093 | C | 整库打包 | PASS | — |
| U094 | C | 指定输出目录 | PARTIAL | P2 |
| U095 | C | 校验包（结构/依赖） | PASS | — |
| U096 | C | 安装到本地库 | PASS | — |
| U097 | C | 发布路线/注册接口 | PASS | — |
| U098 | C | 发布查看器 | PARTIAL | P2 |
| U099 | C | 撤回/删除已发布算子 | PASS | — |
| U100 | C | 恢复预装版本 | PASS | — |
| U101 | C | 维护版本号 | PASS | — |
| U102 | C | 包签名/验签 | MISSING | P1 |
| U103 | C | 创建胶囊 | MISSING | P0 |
| U104 | C | 运行胶囊 | MISSING | P0 |
| U105 | C | 导出/导入胶囊 | MISSING | P0 |
| U106 | C | 接受/拒绝胶囊 | MISSING | P1 |
| U107 | C | 升级/撤回/删除胶囊 | MISSING | P1 |
| U108 | C | 查看胶囊内容清单 | MISSING | P1 |
| U109 | C | 跨机回执交换 | PARTIAL | P1 |
| U110 | C | 依赖锁定/构建配方 | PARTIAL | P1 |
| U111 | D | 启动/停止服务 | PASS | — |
| U112 | D | 注册为系统服务/开机自启 | UNVERIFIED | P2 |
| U113 | D | 健康检查 | PASS | — |
| U114 | D | 运行自检 | PARTIAL | P1 |
| U115 | D | 导出诊断包 | MISSING | P1 |
| U116 | D | 日志级别与保留 | MISSING | P2 |
| U117 | D | 权限范围（agent） | PASS | — |
| U118 | D | 只读模式 | PASS | — |
| U119 | D | 多用户账号 | MISSING | P2 |
| U120 | D | 审计日志 | MISSING | P1 |
| U121 | D | 审计导出 | MISSING | P2 |
| U122 | D | 配额管理 | MISSING | P2 |
| U123 | D | 缓存磁盘上限 | PASS | — |
| U124 | D | 磁盘清理/GC | PARTIAL | P1 |
| U125 | D | 整体备份 | PARTIAL | P1 |
| U126 | D | 迁移到新机 | PARTIAL | P1 |
| U127 | D | 升级应用 | PARTIAL | P1 |
| U128 | D | 回滚到旧版 | MISSING | P1 |
| U129 | D | 卸载与残留清理 | MISSING | P2 |
| U130 | D | 向远端导入库 | PASS | — |
| U131 | D | 服务器树注册/中继 | PARTIAL | P1 |
| U132 | D | 删除服务器树 | PASS | — |
| U133 | D | 远端资源登记/链接 | PARTIAL | P1 |
| U134 | D | 存储根/白名单 | PARTIAL | P1 |
| U135 | D | 内网共享访问 | MISSING | P0 |
| U136 | D | 通知/更新提醒 | PARTIAL | P2 |
| U137 | E | 无网安装 | PARTIAL | P1 |
| U138 | E | 离线导入算子库 | PASS | — |
| U139 | E | 离线装依赖 | MISSING | P1 |
| U140 | E | 离线资产（拷贝+链接） | PASS | — |
| U141 | E | 离线完整性校验 | PARTIAL | P1 |
| U142 | E | 内网远端 SSH 执行 | PASS | — |
| U143 | E | 内网多树远端 | PARTIAL | P1 |
| U144 | E | 无 DNS/走代理 | UNVERIFIED | P1 |
| U145 | E | 只读介质运行 | UNVERIFIED | P2 |
| U146 | E | 纯 CLI 无浏览器 | PASS | — |
| U147 | E | headless 供同事访问 | MISSING | P0 |
| U148 | E | 空气间隙搬运清单 | PARTIAL | P1 |
| U149 | E | 小容量磁盘 | PARTIAL | P1 |
| U150 | E | 长时间离网运行 | UNVERIFIED | P2 |
| U151 | E/D | 无障碍：键盘与读屏 | PARTIAL | P2 |
| U152 | A/B | 通知（完成/失败） | MISSING | P2 |
| U153 | B/D | 计划任务/定时运行 | MISSING | P2 |
| T01 | T | 登记新安装树（install → registry.add） | PARTIAL（Phase B：CLI+registry 有，安装器/HTTP/current 缺） | P1 |
| T02 | T | 切换 current 到另一棵树 | PARTIAL（Phase B：point_current 有，入口缺） | P1 |
| T03 | T | 回滚到上一个 active 树 | MISSING | P0 |
| T04 | T | 撤销退役（unretire） | PARTIAL | P1 |
| T05 | T | 旧版本清理（prune，含保留策略） | PASS（Phase B：改为保留每棵树） | — |
| T06 | T | 查看谁在跑（租约/端点可见） | MISSING | P1 |
| T07 | T | 残留锁接管（崩溃自愈） | MISSING | P1 |
| T08 | T | 手动发布/下线端点 | PARTIAL | P2 |
| T09 | T | 轮换/吊销树公钥 | MISSING | P2 |
| T10 | T | 浏览树内文件 | PASS | — |
| T11 | T | 退役/激活（状态机） | PASS | P1（权限语义） |
| T12 | T | 树操作审计日志 | MISSING | P2 |
| P01 | P | GRAPH 导出为 operon.graph/1 信封 | UNVERIFIED | P1 |
| P02 | P | GRAPH 文档导入 + digest 校验 | PARTIAL | P1 |
| P03 | P | GRAPH schema 2→3 迁移 | PARTIAL | P2 |
| P04 | P | 节点绑定三件套编辑（library+version+operator） | PARTIAL | P1 |
| P05 | P | GRAPH 冻结/签名（freeze.json） | PARTIAL | P1 |
| P06 | P | PLAN 编译 | PASS | — |
| P07 | P | PLAN 提交/查询/取消/事件/产物/日志 | PASS | — |
| P08 | P | PLAN 导出 | MISSING | P2 |
| P09 | P | plan_id / run_id / graph_sha256 三域 id 统一 | MISSING | P0 |
| P10 | P | CATALOG 浏览与安装 | PASS | — |
| P11 | P | CATALOG 条目来源/信任 | MISSING | P2 |
| P12 | P | WHEEL 打包与检查（产品动作） | PARTIAL | P1 |
| X01 | X | 胶囊完整性校验（verify/verify_step） | MISSING | P0 |
| X02 | X | 资产校验（store digest/size） | MISSING | P1 |
| X03 | X | 回执增量校验 | PASS | — |
| X04 | X | 运行树视图（run → units → attempts → receipts） | MISSING | P0 |
| X05 | X | 校验结果留痕（可追溯「当时通过的图」） | MISSING | P2 |
| X06 | X | 错误码/文案统一（英文技术句外露） | PARTIAL | P2 |

### 3.4 统计

| 口径 | PASS | PARTIAL | MISSING | UNVERIFIED | 合计 |
| --- | --- | --- | --- | --- | --- |
| 原 153 条 | 83 | 36 | 27 | 7 | 153 |
| 新增 30 条（Phase B 后） | 7 | 10 | 12 | 1 | 30 |
| **合计 183 条（Phase B 后）** | **90** | **46** | **39** | **8** | **183** |

> Phase B（11:25–11:30）把 T01/T02 由 MISSING 上修为 PARTIAL、T05 由 PARTIAL 上修为 PASS；
> 原表口径 89/45/41/8 是 11:10 基线，二者差异见 §0.4。

> 与任务书给的基线（153 条：PASS 123 / PARTIAL 4 / MISSING 21 / UNVERIFIED 5）不一致。
> 本节按 `docs/design/USER-ACTION-MATRIX-2026-12-11.md` **表体逐行重解析**：153 行 U001–U153
> 全部有合法 verdict、无空值，得 83/36/27/7。矩阵开头若另有汇总数字，与表体不符，
> 建议技术报告统一采用本节口径（表体优先），并在矩阵文件的汇总行加一条"以表体为准"注记。

按类型看新增缺口：T（安装树）12 条里 7 条 MISSING，集中在「写生命周期」（install/switch/rollback/lease/audit）；
P（协议）12 条里只有 3 条 PASS，缺口集中在「信封 / digest / 迁移」三件；
X（跨域）6 条里 1 条 PASS、4 条 MISSING，全部指向「校验与视图」。

---

## 4. 逐项判定：现有对象和方法能不能做好

### 4.1 对象缺失（有流程、无承载）

| # | 缺口 | 证据 | 后果 | 优先级 |
| --- | --- | --- | --- | --- |
| O1 | 无执行树 / 无执行视图 | `operon/engine/supervisor.py:366` 仅注释；`plan_api.py:95` 只暴露 attempts | 用户问「跑到第几步、第 2 次 attempt 重跑了什么」答不出 | P0 |
| O2 | 树写生命周期**只剩切换与回滚** | 11:25 已补 `install:245`/`remove:304`/`point_current:329`/`verify:445`；仍无 `previous`、无 rollback/upgrade、install 不点 current | 「升级/回滚」在产品层仍不存在，但"装/删/验"已闭环 | P0 |
| O3 | ~~回滚保留策略缺失~~（已消解） | `installation_maintenance.py:124` 现保留每棵树、只清暂存目录 | 旧版本不再被自动删 | — |
| O4 | 租约只是锁、不是可观测对象 | `run_lease.py:24,39,101` | 崩溃残留锁 → 永久无法启动且无法自愈 | P1 |
| O5 | 胶囊 verify 对象断裂 | `capsule/verify.py:38,81` 无 `CapsuleService` 方法 | 「这胶囊是否被改过」无入口 | P0 |
| O6 | 资产无 verify 对象 | 无 `operon/assets/verify.py` | 装完不可验，只能重装 | P1 |
| O7 | 树操作无审计对象 | registry 只存 `state` | 谁退役/删除了树不可追 | P2 |

### 4.2 方法缺失（对象在、方法不在）

| # | 对象 | 缺的方法 | 最小修法 | 优先级 |
| --- | --- | --- | --- | --- |
| M1 | `CapsuleService` | `verify(capsule_id)` / `verify_step(...)` | 直接复用 `verify_capsule` `verify.py:38`，返回逐条 step/ok/code | P0 |
| M2 | `TreeRegistry` | `rollback()` / `previous` 维护（`install`/`remove`/`point_current` 已有） | 加 `previous` 字段并在 set_state 时维护；`remove` 前拒绝删除 `previous` | P0 |
| M3 | `installation_maintenance` | ~~`prune_versions(keep=)`~~（11:25 已改为保留每棵树） | 若要限额再做 `keep=N, dry_run=`；当前不需要 | P2 |
| M4 | `graph_protocol` | 导出/导入/digest 校验/迁移的 HTTP 动作 | 导出内部改用 `protocol_document()`；新增 `POST /api/v1/graphs/validate` 调 `validate_graph_document` | P1 |
| M5 | `library_wheel` | `wheel.build` / `wheel.inspect` 动作 | 在 `action_registry` 加 `wheel` 组（2 条），复用 `:918/:1046` | P1 |
| M6 | `PlanService` | `export`（`plan_export_service` 未挂动作） | 加 `plan.export` 动作 | P2 |
| M7 | `ReadinessService` | 校验结果落盘 `validate(...)->snapshot` | 把 `_validate:283` 的输出写 `run_dir/readiness.json` | P2 |
| M8 | `run_lease` | `inspect(fp)` / `reclaim(fp, force)` | 暴露 pid/port/开始时间；`stale_after` 后可接管 | P1 |

### 4.3 语义不清（名字相同、指代不同）

| # | 现象 | 证据 | 修法 | 优先级 |
| --- | --- | --- | --- | --- |
| S1 | 三个 plan：资产计划 / 运行计划 / 图 | `assets/plan.py:81 plan_path`；`plan_api.py:65`（`/api/v1/plans` 实际是 run 提交）；`graph_protocol.py:85 graph_sha256` | 运行域改称 run（`/api/v1/runs` 或 action 改 `run.submit`）；资产用 `asset_plan_id`；图统一叫 `graph_sha256` | P0 |
| S2 | `run_id` 与 `plan_id` 同实体两名 | `plan_api.py:65` 返回 run_id；`plan_service.py:90` 注释称 plan | `Plan` 是模板、`Run` 是实例；响应只留 `run_id` | P1 |
| S3 | `graph.undo` / `graph.redo` 共用 `/undo` | `action_registry.py:412,414` | 拆 `/redo`（不动 `documents.py:340` 的 redo 参数） | P2 |
| S4 | `capsule.identity` / `capsule.library_check` 标 blocked | `action_registry.py:299,306`；底层 `_identity:1098`、`_checks:1193` 有数据 | 解 blocked，返回只读派生 | P1 |
| S5 | 安装树状态用工作流编辑权限，且与动作目录声明不一致 | `control_api.py:1284,1296,1312` 用 `edit`；`action_registry.py:494-506` 却声明 `plugins` | 统一为 installation scope（或 admin），声明与执行同源 | P1 |

### 4.4 权限缺口

| 动作 | 现状 | 应为 | 风险 |
| --- | --- | --- | --- |
| `tree.state` / `tree.forget` / `tree.remove` | `edit`（`control_api.py:1284,1296,1312`），动作目录声明 `plugins`（`action_registry.py:494-506`） | installation/admin，且声明与执行一致 | 能改工作流的人即可删整份安装；权限声明不可信 |
| `remote.*`（83 条） | 单一级别 write | 拆分 install / transfer / execute | 一条 token 同时能装软件、传数据、跑任务 |
| `capsule.import` | write | 增加签名/来源校验再落盘 | 导入即可信 |
| `library.install` | write | 保留（已是管理动作） | 可接受 |

### 4.5 排序总表

| 级别 | 项 | 一句话修法 |
| --- | --- | --- |
| P0 | O1/X04 执行树视图 | `operon/execution_view.py` 派生 + `GET /api/v1/plans/{run_id}/tree` |
| P1 | O2 残项/T02-T03 切换与回滚 | install/remove/verify 已落地；再加 `previous` 字段 + `tree switch/rollback`，install 末尾自动 `point_current` |
| 已消解 | O3/T05 回滚保留 | `prune_versions` 已改为保留每棵树（11:25） |
| P0 | O5/M1 胶囊 verify | `CapsuleService.verify()` 复用 `verify.py:38` |
| P0 | S1/S2 三域 id | 运行域改名 run，资产 `asset_plan_id`，图只叫 `graph_sha256` |
| P1 | M4 协议信封 | 导出走 `protocol_document`，新增 validate/digest 端点 |
| P1 | M5 wheel 动作组 | `wheel.build` / `wheel.inspect` 两条 |
| P1 | O4/M8 租约可见 | `inspect/reclaim` + 端点 |
| P1 | O6/X02 资产 verify | `operon/assets/verify.py` |
| P1 | S4/S5 语义与权限 | 解 blocked identity/library；installation scope |
| P2 | M6/M7/S3/T08/T09/T12 | plan.export、readiness 落盘、/redo、端点手控、密钥轮换、审计 |

---

## 5. 结论

### 5.1 如果只能做 5 件事

1. **把「切换/回滚」补成对象**（O2 残项 + M2 + T02/T03）：install/remove/verify 11:25 已落地，
   还差 registry `previous` 字段 + `tree switch/rollback` 两个子命令，并让 `install` 末尾自动 `point_current`。
2. **把权限与审计收口**（S5 + O7）：`state/forget/remove` 从 `edit` 升到 installation scope，
   动作目录声明同源；retire/remove 写审计条目。这是唯一"能删掉整份安装"的入口。
3. **把「运行」从 plan 里正名，并给出运行树视图**（O1 + S1 + S2 + X04）：
   `run_id` 唯一、`GET /api/v1/plans/{run_id}/tree` 派生 units+edges+attempts+receipts。
   这一步同时解掉「树是什么」的叙事矛盾（安装树 vs 执行树）。
4. **胶囊 verify 上服务**（O5 + M1）：复用已存在的 `verify_capsule`，把「孤儿 API」变成动作，
   让回执链的强度真正被用户看见。
5. **协议信封闭环 + wheel 可达**（M4 + M5 + P12）：`protocol_document` 进导出、`validate_graph_document`
   进端点、`wheel.build/inspect` 进动作目录。这三件决定「图能不能跨机器复现」「库能不能分发」。

### 5.2 默认 UI 不该暴露的动作

| 组 | 动作 | 原因 | 建议位置 |
| --- | --- | --- | --- |
| tree | `install` / `forget` / `prune` / `audit` / `state` | 破坏性，且需要安装级权限 | CLI 或「高级 → 安装管理」 |
| capsule | `import` / `export` / `repack` 的路径参数 | 面向分发者 | 「高级 → 分发」 |
| wheel | `build` / `inspect` | 开发者工具 | CLI / CI |
| run | `attempts` / `logs` / `artifacts/{id}/files` / `preview` | 诊断细节 | 运行详情抽屉 |
| receipts | `delta` | 校验内部量 | 回执详情 |
| remote | 83 条里的 `install/build/setup/refresh/browse/source/pool/trust` | 向导化后用户不需要逐步点 | 远端向导（3 步） |
| 全部 | 383 条动作目录 | 目录本身不是 UI | 仅 `/api/v1/actions` 供代理/诊断 |

默认 UI 建议只保留 **约 45 条**（建图 12 + 校验 3 + 运行 12 + 资产 6 + 胶囊 6 + 树 4 + 库 2），
其余折叠到高级/诊断；这与矩阵「153 条里 83 条 PASS」并不矛盾 —— PASS 是可达性，不是应当常驻。

### 5.3 一句话结论

**安装树在 11:25 后已从"只读对象"长成"可装/可删/可验的写对象"，只剩切换与回滚没有承载；
运行记录是完整的记录、缺席的树；协议层函数齐备、信封与端点断裂。** 183 条动作里
90 PASS / 46 PARTIAL / 39 MISSING / 8 UNVERIFIED（Phase B 后口径），真正阻塞产品的只剩 5 件（§5.1）。

---

## 附录 A：关键证据索引

| 主题 | 证据（file:line） |
| --- | --- |
| 树指纹与命名 | `operon/tree_registry.py:34,48,53` |
| 树注册表读写 | `operon/tree_registry.py:78,94,108` |
| 树状态 / 删除闸门 | `operon/tree_registry.py:162,172,199,224` |
| 树端点 | `operon/tree_registry.py:193,263,305,316` |
| 树 CLI | `operon/tree_cli.py:37,55,64,84,90,72,78`（解析器 `:102-115`） |
| 树 HTTP | `operon/control_api.py:1255,1261,1272,1284,1296,1312` |
| 树写生命周期 | `operon/tree_registry.py:245,304,329,337,445`；`operon/installation_maintenance.py:124`（保留策略） |
| 树文件浏览 | `src/web/studio_api.py:477-493` |
| 单实例租约 | `operon/run_lease.py:24,39,101` |
| 安装清理 | `operon/installation_maintenance.py:31,66,89,124` |
| 启动序列 | `scripts/desktop_server.py:179-200,297-299` |
| 画布编辑事务 | `operon/documents.py:63,245,340` |
| 路线保存 CAS | `src/web/api.py:274`；`src/web/routes.py:129,139` |
| 图协议 | `operon/planning/graph_protocol.py:21,22,23,44,74,85,90,113,207,214` |
| 图模型绑定 | `operon/planning/graph_models.py:57,66,69,70,103` |
| 就绪校验 | `operon/readiness.py:33,55,72,94,132,209,215,251,283,366` |
| 运行提交 | `operon/plan_service.py:19,90,110,114`；`operon/plan_api.py:60,65,70,95,103` |
| 运行历史 | `operon/run_history.py:29,52,87,126,154,158,178` |
| 回执 | `operon/capsule/receipt.py:38,71,87,104,116,200,223,308` |
| 胶囊服务 | `operon/capsule/service.py:1041,1345,1413,1424,1530,1540,1584,1593,1673,1785,1863,1924,1941` |
| 胶囊校验（孤儿） | `operon/capsule/verify.py:38,81` |
| 资产计划 | `operon/assets/plan.py:81,243,482,532` |
| 资产安装/注入 | `operon/assets/install.py:124`；`operon/assets/inject.py:139,160,182` |
| 库 wheel | `operon/library_wheel.py:421,431,918,1046,1298` |
| 库安装 | `operon/library_install.py:47,59,64,81,85,639,1095,1237` |
| 远端 | `src/web/remote_api.py:23-178`（30+ 路由） |
| 执行/资产端点 | `src/web/execution_api.py:45,49,53` |
| 动作目录 | `operon/action_registry.py`（`ACTIONS`=383；tree 487-506、run 424-458、capsule 288-336、library 362-392、graph 397-418） |

## 附录 B：UNVERIFIED 清单（本次未能确认）

1. 原矩阵 5 条 UNVERIFIED（见矩阵表，本次未重审）。
2. `P01` 图导出是否真的产出 `operon.graph/1` 信封 —— 仓内只有 `operon/examples/build.py:168` 调 `protocol_document`。
3. J2 #3 崩溃残留锁能否自愈 —— `run_lease.py` 未见 stale 判定（需实测）。
4. J8 #5 repack 后是否重签身份 —— `_identity:1098` 未见 repack 路径强制重签。
5. `assets/install.py:124` 的断点/取消能力 —— 未读实现内部。
6. `tree_registry._load` 是否校验目录存在 —— 未见显式检查（安装器异常时才暴露）。

## 附录 C：本次未改动声明

- 未修改任何业务代码、未改 `docs/OPERON_TECH_REPORT.md`、未 commit / push。
- 唯一新增：本文件。未新增补充表（153 条原表以矩阵为源，§3.3 为重出表）。
- 复现命令（本文件所有计数）：
  `python -c "import json;print(len(json.load(open('library/seed/operator_index.json'))))"`
  `python -c "import sys;sys.path.insert(0,'.');import operon.action_registry as a;print(len(a.ACTIONS))"`
  `python -c "import glob;print(len(glob.glob('library/seed/**/*.asset-plan.json',recursive=True)))"`
