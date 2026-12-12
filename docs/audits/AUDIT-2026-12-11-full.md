# 独立审计：2026-12-11「资产计划 + 胶囊 + 算子库 whl 打包 + UI」交付审计

- **审计对象**：`release/candidate` @ `05ede99d53af8caec9bd23d3cae74f55f4abea46`（工作区含未提交改动）
- **审计时间窗**：2026-12-11 10:23–10:35（Asia/Shanghai）。**工作区在本审计期间被并行改写**，见 §1.2。
- **口径**：以"用户可操作的功能"为准——命令（CLI）、HTTP、MCP、UI 四个入口逐一核对；不以单元测试存在与否代替可用性。
- **约束**：只读审计，未修改业务代码、未 commit/push、未写 `C:`；本文件是唯一产物。
- **快照**：本文所有 file:line 均以 **10:33 快照** 为准；10:31 之前的状态单独标注。

---

## 0. 总判定

> **未达到"UI 里全部可用"的交付标准。**
>
> 24 步验收中 **PASS 5 / PARTIAL 12 / MISSING 7**；用户点名的六类能力里，
> **胶囊四动作（封装/运行/导出/接受）零实现**、**资产计划的 UI 与大部分 HTTP/MCP 入口缺失**、
> **树在 MCP/UI 两入口缺失**；工作区没有任何 `frontend/` 改动，
> 因此"到 UI 里全部可用"在结构上不成立。另有 2 个交付门禁测试为红（P0-4）。

---

## 1. 基线事实与审计方法

### 1.1 基线

| 项 | 值 |
| --- | --- |
| HEAD | `05ede99d53af8caec9bd23d3cae74f55f4abea46`（`release/candidate`） |
| 已跟踪修改 | 17 个（10:33 快照；10:36 实测 19，随并行改动增长）（`operon/cli.py`、`operon/assets/{plan,index,store}.py`、`src/web/api.py`、`docs/…`、`tests/…`） |
| 未跟踪新增 | `operon/assets/{install,inject}.py`、`operon/selfcheck.py`、`src/web/asset_plan_api.py`、`scripts/gen_doc_facts.py`、`docs/design/*-2026-12-11.md`、`library/seed/generated/`、`tests/test_{selfcheck,gen_doc_facts,agent_scope_authorization}.py`、`.tmp-probe/` |
| 测试基线（报告 §0.3 自述） | 单元 146 passed、native 106 passed、guard 133 passed；**E2E 未运行** |
| 冻结门禁（报告 §0.3 自述） | `check_protocol_status.py` PASS 2.5 |

### 1.2 审计期间的并行改动（重要）

本仓库在审计窗口内被其他进程持续改写，以下事实必须按时间读：

1. **10:28–10:31 `operon/assets/plan.py` 两处 SyntaxError**（`plan.py:633`、`plan.py:1000`，报错文本
   `closing parenthesis ']' does not match opening parenthesis '('` / `unterminated string literal`）。
   后果：`import operon.assets.*` 失败 → `tests/` 收集 **6236 collected / 35 errors**、`operon selfcheck` 直接 traceback、
   `operon assets` 不可用。
2. **10:31:56 该文件被重写**（72 981 bytes，mtime `10:31:56`），`import operon.assets.plan` 输出 `IMPORT_OK`，
   `ast.parse` 输出 `AST_OK`；HEAD 版本也 `py_compile` 通过。
3. **10:32 前后**出现 `src/web/asset_plan_api.py`（3 条 `/api/v1/assets/plans*` 路由，挂载于 `src/web/api.py:63-64`）、
   `operon/assets/install.py`、`operon/assets/inject.py`、`operon/selfcheck.py`、`scripts/gen_doc_facts.py`。
4. 10:24 的快照里**没有**上述文件——所以"HTTP 有资产计划接口"是审计期间才成立的事实，且**零测试、零 UI 调用**。

> 结论：本文按 10:33 快照裁定；对 10:31 前的红态单独作为 P1-10（无 import/compile 门禁）记录，不重复计 P0。

### 1.3 已读材料

`docs/OPERON_TECH_REPORT.md` §0.3/§2.9/§2.17、`docs/patches/PATCH-ASSET-PLAN-2026-12-11.md`、
`docs/design/CAPSULE-IMPLEMENTATION-2026-12-11.md`、`docs/design/ASSET-LINK-UI-2026-12-11.md`、
`docs/design/E2E-ACCEPTANCE-2026-12-11.md`（24 步表，行 51–74）、`docs/design/REPORT-GAP-MATRIX-2026-12-11.md`、
`src/web/*.py`（129 条 `/api/*` 路径）、`operon/control_api.py`（`/api/v1/*`）、`operon/cli.py`、
`operon/mcp_server.py`、`frontend/src/*`（30+ 文件）。

> **导航不一致**：用户要求读的"第 4 部分（24 步验收）"实际是**测试规格（CF-1…CF-22）**；
> 24 步验收位于 `docs/design/E2E-ACCEPTANCE-2026-12-11.md` 的步骤表。建议在报告里改指或加交叉引用（P2-8）。

---

## 2. 24 步验收：四入口逐项核对

图例：**PASS** = 四入口中至少有真实可操作路径且无已知缺口；**PARTIAL** = 有实现但入口不全/未验证/有回归；
**MISSING** = 该入口无任何可操作实现。证据行号以 10:33 快照为准。

| # | 步骤 | CLI | HTTP | MCP | UI | 判定 | 证据 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | 安装到指定目录 | PASS | 无（N/A） | 无（N/A） | PASS（安装器） | PASS | `installer/Program.cs`、`install.ps1 -InstallDir` |
| 2 | 内置算子库下载并安装 | PASS | PASS | MISSING | PASS | PARTIAL | `operon library install`；`/api/libraries/install`、`/api/library/catalog/install`；`frontend/src/LibraryCatalog.tsx:45` |
| 3 | 工具箱（算子浏览） | PASS | PASS | PASS | PASS | PASS | `operon operators`；`/api/operators`；`operon_catalog/operator_search`；算子库面板 |
| 4 | 建资产计划（发布/导出） | PASS | PARTIAL | MISSING | MISSING | PARTIAL | `operon assets plan {build,publish,list,show,prepare,remove}`；`src/web/asset_plan_api.py:41,58,68` |
| 5 | 本地下载/安装资产（含 local 链接） | PARTIAL | MISSING | MISSING | MISSING | PARTIAL | `operon/assets/install.py:115 install_plan`（0 测试）；无 install 路由 |
| 6 | 服务器（添加/连接远端） | MISSING | PASS | PASS | PASS | PARTIAL | 无 `remote` 子命令（§2.17 自述）；`/api/remote/*`；`operon_remote_*`；`RemotePanel.tsx` |
| 7 | 从服务器下载安装（树） | MISSING | PASS | PASS | PASS | PARTIAL | `/api/remote/{key}/install`；`operon_remote_install`；`RemotePanel` |
| 8 | 服务器下载算子库 | MISSING | PASS | PARTIAL | PARTIAL（未验证） | PARTIAL | `/api/remote/{key}/library/{install,plan,sync,status}`；`operon_remote_library_plan/sync` |
| 9 | 服务器封装/下载胶囊 | MISSING | MISSING | MISSING | MISSING | **MISSING** | 无 capsule 入口 |
| 10 | 请求方发起（跨机） | MISSING | MISSING | MISSING | MISSING | **MISSING** | 仅文档 |
| 11 | 接收方发起（跨机） | MISSING | MISSING | MISSING | MISSING | **MISSING** | 仅文档 |
| 12 | 执行 step | PASS | PASS | PASS | PASS | PASS | `operon run`；`POST /api/jobs`（`frontend/src/api.ts:442`）；`operon_submit`；运行按钮 |
| 13 | 树（list/state/forget） | PARTIAL | PASS | MISSING | MISSING | PARTIAL | `operon tree {list,activate,retire,forget}`（**无 state/set**）；`/api/v1/trees*`（`control_api.py:1236-1290`） |
| 14 | 画布绘制与参数变化 | PARTIAL | PARTIAL | PARTIAL | PASS | PARTIAL | `Inspector.tsx` 参数编辑；`operon graph/workflow` |
| 15 | 胶囊封装 | MISSING | MISSING | MISSING | MISSING | **MISSING** | 仅有 `operon/capsule/build.py:stage_capsule` 库函数 + 测试 |
| 16 | 抽取算子库打包 | PASS | PASS | MISSING | PASS | PARTIAL | `library install/list/remove`、builder；`/api/library/manage|state`；`LibraryCatalog.tsx` |
| 17 | 环境执行/检查/修复 | PASS | PASS | PASS | PASS | PASS | `operon environment`；`/api/environments*`；`operon_environments*`；`ReadinessChecks.tsx:25,40` |
| 18 | 结果查看 | PASS | PASS | PASS | PASS | PASS | `operon artifacts/viewers`；`/api/jobs/{key}/artifacts/*`；`ResultViewers.tsx:9` |
| 19 | 导出/恢复运行数据 | MISSING | PASS | PARTIAL | MISSING | PARTIAL | `/api/export|import`、`/api/jobs/{key}/exports/*`；UI 只有图 YAML `api.ts:439` |
| 20 | 胶囊运行 | MISSING | MISSING | MISSING | MISSING | **MISSING** | 无 `capsule run` |
| 21 | 胶囊导出 | MISSING | MISSING | MISSING | MISSING | **MISSING** | 无 `capsule export` |
| 22 | 池分支 | PASS | PASS | PARTIAL | MISSING | PARTIAL | `operon pool query/submit`；`/api/v1/pool/{status,query,admit}`；`pool_status/stop` |
| 23 | 胶囊接受 | MISSING | MISSING | MISSING | MISSING | **MISSING** | 无 `capsule accept`；`required_assets[]` 未落地 |
| 24 | 发布上线 | MISSING | PASS | PASS | PASS | PARTIAL | `/api/updates/*`；`operon_updates_*`；`UpdatesSection.tsx` |

**统计**：PASS 5（1/3/12/17/18）、PARTIAL 12（2/4/5/6/7/8/13/14/16/19/22/24）、MISSING 7（9/10/11/15/20/21/23）。
与 `docs/design/E2E-ACCEPTANCE-2026-12-11.md` 自述的"12 项未实现"一致（5/8/9/10/11/15/19/20/21/22/23/24 中本轮已把 5/8/22 做到 PARTIAL）。

---

## 3. 六个点名的专题

### 3.1 资产计划（sources 五类 / local 链接 / 发布与回执）

**已实现（CLI 侧，10:33 快照）**
- 计划模型与校验：`operon/assets/plan.py`（`SCHEMA_ID`、`finalize_plan`、`plan_id = sha256(JCS(去 plan_id/created_at))`）。
- 发布/列表/加载/删除/准备：`plan.py:81 plan_path`、`plan.py:980 publish_plan`、`list_plans`、`load_plan_by_ref`、`prepare_plan`。
- 五类 source **类型**：`plan.py:51 _SOURCE_TYPES = ("local","http","rsync","scp","git")`；`plan.py:332 _validate_source` 逐类校验。
- local 链接：`install.py:65 _install_local` → `_link` 依次尝试 **symlink → hardlink → copy**，并把实际 mode 写回 store 索引；
  rsync/scp/git 明确 `transport_unavailable`（`install.py:24 TRANSPORT_TYPES`）——即"五类"是**声明级**支持，真正可装的只有 local/http。
- 发布位置：`plan.py:987` 写 `asset-plans/`（`ASSET_PLAN_DIR`），旧 `plans/` 仅读（`plan.py:40-41`）。

**缺口**
1. **契约字段不一致**：设计写 `sources[].kind="local"` 与 `mode: link|hardlink|copy`（`docs/OPERON_TECH_REPORT.md:718`、
   `docs/design/ASSET-LINK-UI-2026-12-11.md`），代码用 `type` 且 `_validate_source` 的允许集是
   `{type,path,url,sha256,size,unpack}`——**没有 `mode`、没有 `kind`**（`plan.py:335`）。接收方无法复现"指定链接方式"，
   `_link` 只能自动探测，失败静默降级。
2. **发布无回执**：`publish_plan` 返回 `Path`，无 `plan_id`/`sha256`/`origin` 回执；`assets plan show` 按 plan_id 走
   `load_plan_by_ref` 全目录 glob 兜底，但 `plan_path()`（`plan.py:81`）仍按 `<plan_id>.json` 解析，与 `publish_plan` 的
   `<slug>-<prefix>.json` 命名不一致 → `tests/test_assets_plan.py::test_publish_list_load_remove_roundtrip` 红（见 P0-4）。
3. **HTTP 只有 3 条**：`GET /api/v1/assets/plans`、`GET /api/v1/assets/plans/{id}`、`POST /api/v1/assets/plans`
   （`src/web/asset_plan_api.py:41,58,68`）；**无 install/prepare/remove/校验**，**无测试**（`tests/` 无 `asset_plan_api`）。
4. **MCP/UI 全无**：`operon/mcp_server.py` 无 asset 工具；`frontend/src` 对 `asset-plan` 0 命中。

### 3.2 胶囊（封装/运行/导出/接受）

- `operon/capsule/` 只有**库函数**：`build.py:11 stage_capsule`、`identity.py`、`paths.py` 等，被
  `tests/test_capsule_build.py`（9 个测试）验证；`operon/cli.py` 的顶层子命令表**没有 capsule**
  （`python -m operon --help` 实测：`…,plan,assets,plugin,library,routes,schema,browse,mcp,capabilities,canvas`）。
- HTTP：`src/web/` 无 capsule 路由（§2.17 自述 `/api/v1/capsules` 0 条，10:33 复核仍 0）。
- MCP：无 capsule 工具。
- UI：`grep -rli capsule frontend/src` = **0**。
- 结论：**封装/运行/导出/接受四个动作在四个入口全部 MISSING**；与 `docs/design/CAPSULE-IMPLEMENTATION-2026-12-11.md`
  自称的"service.py / CLI / HTTP / UI 已实现"直接矛盾（P0-5）。

### 3.3 库 whl 打包与只读导入

- 打包：`scripts/build_builtin_packages.py`（`--refresh/--library-version`）与 `operon/library_install.py` 的
  `complete_bundle_document`/`install_bundle` 链路存在；`tests/test_library_install_500.py` 覆盖"protocol-four bundle"。
- 只读导入：`operon/assets/store.py` 有 `mark_readonly`（0444）与 `ensure_clean`；`install.py:90` 对非 symlink 安装调用二者。
  但**没有 `--read-only` 选项、没有 HTTP/UI 入口**；"只读"只体现在 store 层物料权限。
- 回归：`tests/test_library_install_500.py::test_install_library_accepts_a_complete_protocol_four_bundle` 红——
  新增的资产计划注入返回 `asset_plan.error = "asset_library_missing: no library tree under …"`（P0-4）。

### 3.4 树

- CLI：`operon tree {list,activate,retire,forget}`（隐藏命令），**无 `state`、无 `set --assets-root`**；
  文档 `docs/OPERON_TECH_REPORT.md:660` 声称有 `tree set <name> --assets-root <path>` → 文档-代码不符（P1-5）。
- HTTP：`operon/control_api.py:1236-1290` 提供 `GET /api/v1/trees`、`GET /api/v1/trees/{fp}`、
  `POST /api/v1/trees/{fp}/state`、`POST /api/v1/trees/{fp}/forget`。
- MCP：无。
- UI：无。

### 3.5 环境 / 运行 / 参数

- 环境：CLI `operon environment`；HTTP `/api/environments*`（含 prepare/log/repair/retry/dependency download）；
  MCP `operon_environments*`；UI `frontend/src/ReadinessChecks.tsx:25` 调 `api.checkEnvironment/prepareEnvironment`，
  40/47/53 行有 dependencies/repair/preflight 按钮，含 `locked` 禁用态与 `blocked` 分支。**四入口齐**（PASS）。
- 运行：CLI `operon run`；HTTP `POST /api/jobs`（`frontend/src/api.ts:442`）；MCP `operon_submit`；UI 运行入口存在（PASS）。
- 参数：`Inspector.tsx` 可编辑参数；但 `_input_names` 等引擎所有参数由后端注入（符合 AGENTS.md 约定）。

### 3.6 发布与查看器

- 算子发布：`frontend/src/ScriptInspector.tsx:95` 调 `api.publishScript` ——**这是 UI 唯一"发布"动作**，与资产计划/胶囊无关。
- 查看器：`frontend/src/ResultViewers.tsx:9` + `ViewerSettings.tsx` + `data-*` 预览路由；HTTP
  `/api/jobs/{key}/artifacts/{id}/{preview,download,files}`。查看器四入口中 UI/HTTP/CLI 可用（PASS）。
- 发布上线：`UpdatesSection.tsx` + `/api/updates/*` + `operon_updates_*`；CLI 无（PARTIAL）。

---

## 4. UI 专项：是否只读/占位

### 4.1 页面清单（`frontend/src/`，无 capsule/asset-plan/tree 文件）

`App.tsx`（单页画布）、`api.ts`、`Inspector.tsx`、`Results.tsx`、`ResultViewers.tsx`、`ViewerSettings.tsx`、
`ReadinessChecks.tsx`、`LibraryCatalog.tsx`、`RemotePanel.tsx`、`RemoteLibraryPanel.tsx`、`ScriptInspector.tsx`、
`PlanPanel.tsx`、`PlanExportPanel.tsx`、`SettingsPage.tsx`、`UpdatesSection.tsx`、`PluginPanel.tsx`、
`LargeResourceSection.tsx`、`TaskManager.tsx`、`ExecutionSettings.tsx`、`ConcurrencySettings.tsx`、`StorageFilePicker.tsx` 等。

### 4.2 按钮 / 错误态 / 权限校验

- `LibraryCatalog.tsx:24,45`：搜索 + 安装按钮，`busy/error/notice` 三态齐全（真实可用）。
- `ReadinessChecks.tsx:25,40,47,53`：环境检查/修复/预检按钮，`locked`/`blocked` 分支（真实可用）。
- `ScriptInspector.tsx:95`：发布算子脚本。
- `RemotePanel.tsx`：远端连接/安装。
- **权限校验**：前端无权限 UI；后端默认回环监听、无 token（`docs/OPERON_TECH_REPORT.md:667-671` 自述），
  新 `asset_plan_api.py` 也未接入 `capabilities/index.json` 与 parity（P1-4）。
- **错误态**：新接口无前端消费 → 无错误态可谈。

### 4.3 "UI 触发不了"的动作清单（用户视角）

1. 资产计划：build / publish / list / show / prepare / remove / install（全部无 UI）。
2. 胶囊：create（封装）/ run / export / accept。
3. 树：list / state / forget / set --assets-root。
4. 远端资产：`remote assets plan publish`、远端 `assets install`。
5. selfcheck / repair（`operon selfcheck` 仅 CLI）。
6. 回执（receipts）：本树/跨树回执查看与 delta 拉取。
7. 运行数据导出/恢复（UI 只有图 YAML 导出，`api.ts:439`）。
8. 发布资产计划到远端（单向推送）。

---

## 5. 文档-代码一致性（逐条）

| # | 文档声称 | 代码事实 | 级别 |
| --- | --- | --- | --- |
| D1 | `docs/design/E2E-ACCEPTANCE-2026-12-11.md:44`（R21）"`tests/test_library_wheel.py` 通过" | **该文件不存在**（`ls` ENOENT） | P0-5 |
| D2 | `docs/design/CAPSULE-IMPLEMENTATION-2026-12-11.md` 称 service/CLI/HTTP/UI 已实现 | 四者全无（§3.2） | P0-5 |
| D3 | `docs/OPERON_TECH_REPORT.md:674` "`assets install|gc|delete` 不接受 `--store`" | `operon assets install --store` 存在（`cli.py:419`），且 726 行自述"写命令以 `--store` 给出" | P2-1 |
| D4 | `docs/OPERON_TECH_REPORT.md:741` "publish 当前仍写库根 `plans/`" | 10:33 代码写 `asset-plans/`（`plan.py:987`） | P2-1 |
| D5 | `docs/OPERON_TECH_REPORT.md:753` "`operon capsule create --name <n>`" | 无此子命令 | P2-2 |
| D6 | `docs/OPERON_TECH_REPORT.md:718` `sources[].kind` + `mode` | 代码 `type`，无 `mode`（`plan.py:335`） | P1-2 |
| D7 | `docs/OPERON_TECH_REPORT.md:1019-1034` §2.17"资产库 plan/install/status/gc 全无、selfcheck 全无" | 工作区已有 `assets plan|install`、`selfcheck` CLI、`asset_plan_api.py`（报告未同步） | P2-3 |
| D8 | `docs/design/REPORT-GAP-MATRIX-2026-12-11.md` R36/R39 称 selfcheck 缺失、bridge scope 升级存在 | 工作区 `operon/selfcheck.py` 已实现；`operon/bridge.py` 已修 | P2-4 |
| D9 | `docs/OPERON_TECH_REPORT.md:660` `tree set --assets-root` | `operon tree` 无 `set` | P1-5 |
| D10 | `docs/design/ASSET-LINK-UI-2026-12-11.md` "尚未实现；本页不含代码" | 属实（与 D2 相反，说明两份设计文档完成度口径不一） | — |

> 说明：§2.9/§2.17 大量段落用"目标/待补/当前仍"标注，属**设计目标**而非伪称；上表只收录**无标注的既成事实陈述**。

---

## 6. 缺陷清单

### P0（阻断交付）

**P0-1 胶囊全链路零实现（封装/运行/导出/接受）**
- 证据：`operon/cli.py` 顶层无 `capsule`；`src/web/` 无 capsule 路由；`operon/mcp_server.py` 无 capsule 工具；
  `frontend/src` 0 命中；仅 `operon/capsule/build.py:11 stage_capsule` 库函数 + `tests/test_capsule_build.py`。
- 最小复现：`python -m operon --help | grep -c capsule` → `0`；`grep -rn "capsule" src/web/*.py` → 0。
- 修复建议：按 `docs/design/CAPSULE-IMPLEMENTATION-2026-12-11.md` 落 4 动作 × 4 入口最小闭环
  （create = stage+seal；run = 本机执行；export = tar；accept = 导入 + 派生 asset plan），
  HTTP 加 `/api/v1/capsules`，UI 加 CapsulePanel，MCP 加 `operon_capsule_*`。

**P0-2 UI 端零实现，且本次交付无任何 `frontend/` 改动**
- 证据：`git status --porcelain` 无 `frontend/` 条目（10:24 与 10:32 两次快照一致）；
  `grep -rli 'capsule' frontend/src` = 0、`grep -rli 'asset-plan' frontend/src` = 0；
  无 `Capsule*.tsx` / `AssetPlan*.tsx` / `Tree*.tsx` 页面。
- 最小复现：`git status --porcelain | grep '^ M frontend'` → 空。
- 修复建议：先落 UI 骨架（资产计划列表/详情/发布向导、胶囊面板、树面板），再谈"UI 里全部可用"。

**P0-3 资产计划写面残缺 + 新 HTTP 接口零测试**
- 证据：`src/web/asset_plan_api.py:41,58,68` 仅 list/show/publish；无 install/prepare/remove；`tests/` 无 `asset_plan_api` 引用。
- 最小复现：`grep -n "assets/plans" src/web/asset_plan_api.py`（3 条）vs `grep -rln asset_plan_api tests`（空）。
- 修复建议：补齐 4 条写路由 + `tests/test_asset_plan_api.py`（鉴权负例、幂等、回执）。

**P0-4 交付门禁红：2 个既有测试失败**
- `tests/test_assets_plan.py::test_publish_list_load_remove_roundtrip`：
  `assert PosixPath('…/asset-plans/manual-plan-76f8b9586e83.json') == PosixPath('…/asset-plans/76f8b9586e83….json')`
  ——`publish_plan` 的命名（`plan.py:97 _slug` + `_published_name`）与 `plan_path`（`plan.py:81`）不一致。
- `tests/test_library_install_500.py::test_install_library_accepts_a_complete_protocol_four_bundle`：
  `{'asset_plan': {'error': 'asset_library_missing: no library tree under /tmp/operon-library-…', 'injected': False}}`
  ——新增 `inject.py` 在"无 library tree 的完整 bundle"上注入失败，且结果对既有断言是新增键。
- 最小复现：`python -m pytest tests/test_assets_plan.py::test_publish_list_load_remove_roundtrip tests/test_library_install_500.py::test_install_library_accepts_a_complete_protocol_four_bundle -q` → `2 failed`。
- 修复建议：统一 `plan_path`/`publish` 命名（或让 `plan_path` 走 `_plan_files` 匹配 plan_id）；
  `asset_plan` 注入改为"成功才出现"或同步更新测试契约，并在 `library_install` 中对 `asset_library_missing` 降级为 warning。

**P0-5 验收材料与仓库事实不符（会误导"已完成"判断）**
- `docs/design/E2E-ACCEPTANCE-2026-12-11.md:44` 引用不存在的 `tests/test_library_wheel.py`；
  `docs/design/CAPSULE-IMPLEMENTATION-2026-12-11.md` 声称已实现全套 capsule 服务（D2）。
- 修复建议：删除/更正不存在的测试引用；把"设计/目标"与"已交付"分栏，交付前用脚本核对引用的测试文件存在性。

### P1（阻断"四入口齐"或引入回归风险）

- **P1-1** `assets install` 无任何测试（`tests/` 无 `test_assets_*.py` 覆盖 `install_plan`；仅
  `tests/test_environment_install_order.py` 引用）→ 链接/只读物料化/幂等未验证。
- **P1-2** plan schema 缺 `mode`（与设计 718 行不符），`install.py:44 _link` 自动降级且无告警。
- **P1-3** `plan_path`（`plan.py:81`）无生产调用方，仅测试使用，且与 publish 命名不一致（死代码/隐患）。
- **P1-4** 新 HTTP 接口未登记 `capabilities/index.json`，无 parity 测试（§2.17 的 CI 规则要求）。
- **P1-5** `tree` CLI 缺 `state`/`set --assets-root`，与文档 660 行不符；MCP/UI 全无。
- **P1-6** selfcheck 仅 CLI（MCP/HTTP/UI 无）；`operon selfcheck --json` 可用但无文档入口。
- **P1-7** UI 唯一发布动作是算子脚本（`ScriptInspector.tsx:95`），资产计划/库/胶囊均无发布 UI。
- **P1-8** UI 无运行数据导出（step 19），只有图 YAML 导出（`api.ts:439`）。
- **P1-9** 测试顺序依赖：`tests/test_assets_union.py::test_union_records_operators_and_environments`
  单跑 PASS、与 `test_assets_plan.py` 同跑 FAIL（全局状态泄漏）。
- **P1-10** 10:31 前 `operon/assets/plan.py` 语法错误导致全仓不可导入、35 个测试模块收集失败；
  当前无 `python -m compileall`/import smoke 门禁，同类破坏可再次进入主干。

### P2（一致性/卫生）

- **P2-1** `docs/OPERON_TECH_REPORT.md:674` 与 `:726` 自相矛盾；`:741` 的"仍写 plans/"已过时。
- **P2-2** `docs/OPERON_TECH_REPORT.md:753` 引用不存在的 `operon capsule create`。
- **P2-3** §2.17 能力地图与工作区不同步（assets/selfcheck 已出现）。
- **P2-4** `REPORT-GAP-MATRIX` R36/R39 与工作区相反（已修但报告未更新）。
- **P2-5** `library/seed/generated/` 未跟踪，若构建依赖该目录，干净 clone 会缺文件。
- **P2-6** 工作区遗留 `.tmp-probe/` 未清理（审计快照含 `?? .tmp-probe/`）。
- **P2-7** `operon assets plan list` 输出与 `plan_path` 口径不一致，外部脚本易踩坑（与 P1-3 同源）。
- **P2-8** 用户所指"第 4 部分（24 步验收）"实际是测试规格；24 步表在 E2E 文档，建议加交叉引用。

---

## 7. 测试与门禁记录

| 时间 | 命令 | 结果 |
| --- | --- | --- |
| 10:24–10:26 | `python -m pytest tests -q`（收集阶段） | **6236 collected / 35 errors**（`plan.py:633,1000` SyntaxError） |
| 10:26 | `python -m operon selfcheck --json` | traceback（同上） |
| 10:30 | `pytest tests/test_library_install_500.py tests/test_docs_links.py -q` | **24 passed, 6 xfailed**，57.4s |
| 10:32–10:34 | 定向 9 文件（assets_plan/union/library_install_500/capsule*×5/docs_links） | **3 failed, 82 passed, 6 xfailed**，60.3s |
| 10:34 | `python scripts/release_gate.py --help` | 前置 5 门禁 exit 0（version/protocol/guard_api/guard_adversarial/guard_release） |
| — | 全量 `pytest tests -q`、E2E、前端 `tsc/vitest` | **未运行**（本审计未获授权跑全量；前端本次无改动） |

失败明细见 P0-4；`test_assets_union` 的顺序依赖见 P1-9。

**与基线的差异**：报告 §0.3 的基线（146/106/133）早于本轮；本轮定向套件在 10:31 修复后仍有 3 红，
说明交付时"测试全绿"的宣称不成立。

---

## 8. 结论与建议路线

**总判定：未达到"UI 里全部可用"的交付标准。**（24 步 PASS 5 / PARTIAL 12 / MISSING 7；胶囊 0 入口；
UI 0 实现；2 个门禁测试红；验收文档引用不存在的测试。）

建议按以下顺序收口：

1. **先修红**（0.5 天）：P0-4 两个测试 + `plan_path`/publish 命名统一；`asset_plan` 注入失败降级。
2. **补门禁**（0.5 天）：`compileall` + `pytest --collect-only` + 前端 `tsc --noEmit` 进 `release_gate.py`；
   测试文件引用存在性校验（防 D1 类问题）。
3. **资产计划四入口**（2–3 天）：schema 增 `kind`/`mode`（兼容 `type`）；HTTP 补 install/prepare/remove + 回执；
   UI 资产计划页（列表/详情/发布向导/本地链接选择）；MCP 3 个工具。
4. **胶囊最小闭环**（3–4 天）：create/run/export/accept × CLI/HTTP/MCP/UI；`required_assets[]` 派生计划；
   `tests/test_capsule_cli.py`、`tests/test_capsule_api.py`、UI 测试。
5. **树/回执/发布**（1–2 天）：`tree state|set`、UI 树面板；回执 CLI/MCP/UI。
6. **文档重生成**（0.5 天）：`docs/gen_doc_facts.py` 之后重跑 §2.17 与 REPORT-GAP-MATRIX，删除不存在的引用。

---

*审计人：full-auditor（独立审计，只读业务代码）。*
