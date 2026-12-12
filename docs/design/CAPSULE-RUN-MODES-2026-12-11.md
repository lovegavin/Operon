# 胶囊运行位置（本机 / 远端）：用户交互、接口与实现

Status: 2026-12-11（现状快照，代码行号会漂移）。
本文回答一个具体问题：**“远端 capsule 运行仍只支持 local”到底指什么，用户怎么用，UI 和接口分别怎么走，还差什么。**

## 0. 一句话结论

`CapsuleService.run(mode=...)` 是**执行器自己的入口**，只接受 `mode="local"`（`operon/capsule/service.py:2026,2039`）。远端运行不走这个入口，走的是另一条**已经存在**的链路：

`operon capsule run --remote`（`operon/capsule/cli.py:83-90`）
→ `POST /api/v1/remote/capsules`（`src/web/remote_capsule_api.py:119`）
→ `RemoteOps.submit_capsule`（`operon/remote_ops.py:304`）
→ 对端 RPC `upload_plan / check_assets / fetch_assets / environment / upload_capsule / import_capsule / accept_capsule / run_capsule / receipt`（`operon/remote/plan_service.py:51`）
→ 对端用**自己的** tree / runner 执行（`_run_capsule:435`），回执由执行器写。

所以准确说法是：**本机 `run` 接口只做本地执行；远端执行已有 API/CLI/RPC 实现，当前缺的是 UI 运行位置入口、executor 协商字段、以及真实跨机证据。** 把它整体写成“远端只支持 local”是口径错误，本文更正；`docs/patches/PATCH-INDEX-2026-12-11.md:73` 与 `docs/patches/PATCH-CAPSULE-2026-12-11.md:106` 同步改。

## 1. 术语与不变量

| 词 | 含义 |
| --- | --- |
| 所有者 owner | 发起任务的本地应用/本地树 |
| 执行器 executor | 真正跑算子的树，拥有槽位、解释器、资产库、回执签名 |
| 本地运行 | owner == executor，同机同树 |
| 远端运行 | owner ≠ executor；本机只上传、轮询、读回执，不读远端文件 |
| 胶囊 | 携带图、参数、`asset-plan.json`、`inputs/` 的确定性归档 |

四条不变量（来自 `REMOTE-CAPSULE-v1` 与 `RECEIPT-STATE-v1`，实现不得绕过）：

1. 执行器唯一拥有 slots、解释器、资产库；所有者不得指定解释器或槽位（`REMOTE-CAPSULE-v1:22-24`）。
2. 所有者不浏览、不列举远端文件；远端只写 `<remote_root>/Operon Studio`。
3. 胶囊按 archive 传输（`TransferStore` 分片/断点），不塞进一个 JSON 消息（`:9-16`）。
4. 回执由执行器写，`origin` = 所有者 tree_fp，`executor` = 执行器 tree_fp，`seq` 连续且签名（`RECEIPT-STATE-v1:23-34`）。

## 2. 用户交互逻辑

### 场景 A：本机运行（今天可用）

> 我建了一个胶囊，想在这台机器上跑。

1. Studio →「胶囊」→ 选胶囊 → 详情。
2. 详情显示：图名/版本、`runnable` 预检、资产四态（`ready/missing/mismatch/stale`）、身份链、三行绑定（库名/库版本/算子名）。
3. 点「运行」→ 运行对话框默认「本机」→ 可勾选「执行」（默认只准备，不执行）。
4. 提交后进入任务页：`run_id`、状态（`prepared/running/succeeded/failed`）、步骤、输入、回执。
5. 失败时只显示一句话 + 详情入口；细节（栈、路径）折叠。

UI 路径：`Studio → 胶囊 → 详情 → 运行（本机）→ 任务 → 回执`。
接口：`POST /api/studio/capsules/{id}/run`（Studio，`src/web/studio_api.py:469`）或 `POST /api/v1/capsules/{id}/run`（`src/web/capsule_api.py:220`）。
CLI：`operon capsule run <capsule_id> [--execute]`。
状态机：`prepared → running → succeeded | failed`；无远端概念。

### 场景 B：把本机胶囊提交到远端执行（API/CLI 已有，UI 缺）

> 胶囊是我在本机建的，但算力在 172.22.148.93；我想让远端跑，结果回执拿回来。

1. Studio →「胶囊」→ 选胶囊 → 详情 → 点「运行」。
2. 运行对话框「运行位置」选「远端」→ 选 profile（来自 `/api/v1/connections`）→ 显示连接状态、对端树（版本、`env_score`、`compute_score`）、预计需要远端下载的资产量。
3. 点「检查」→ 本机预检（胶囊 `runnable`）+ 远端预检（计划已上传？资产已就位？环境可组装？）。
4. 点「提交」→ 进度时间线：
   上传计划 → 远端核对资产 → 缺则远端下载 → 环境检查 → 上传胶囊（分片/断点）→ 远端接受 → 远端运行 → 回执。
5. 任务页显示徽标「远端 · <profile> · tree_fp」，展开可见 `origin`/`executor`、每阶段耗时、失败一句话。
6. 完成后本机只读回执；结果文件在远端，按回执里的相对路径按需拉取。

UI 路径（目标）：`Studio → 胶囊 → 详情 → 运行 → 运行位置[本机|远端] → 预检 → 提交 → 任务/回执`。
接口：`POST /api/v1/remote/capsules`（`src/web/remote_capsule_api.py:119`）+ `GET /api/v1/remote/capsules/{job_id}`（`:134`）/`receipt`（`:130`）。
CLI：`operon capsule run <id> --remote --connection <key> [--plan plan.json]`（`operon/capsule/cli.py:159-162`）或 `operon remote submit <source> --connection <key>`（`operon/remote_ops.py:628`）。
对端 RPC：见 §4.3。

### 场景 C：远端胶囊拉回本机跑（今天：import + 本机运行）

> 同事在远端建了胶囊，我想在本地复现。

1. 收到 `.capsule` 文件或远端导出。
2. Studio →「胶囊」→「导入 .whl/.capsule」→ 本地 store。
3. 走场景 A；回执 `origin` = 远端执行器，`executor` = 本机树。
4. 若资产计划指向远端路径，本机按计划四态核对后只装缺失项，不静默重下全部。

## 3. 为什么是两个入口（设计理由）

- **执行位置是执行器属性**：`run` 的入参若接受任意 `executor`，本机就变成“能指定别人跑”的代理，违背单一执行器所有权。
- **本地 run 无网络、无凭证**：纯执行，不依赖连接服务。
- **远端需要准入**：连接 key、传输配额、`accept_token`、回执签名、审计，全部属于远端通道。
- **安全边界**：本机 API 只读本机 store；远端只读自己的 workspace（`plan_service.py:4-6`）。

因此 `run(mode!="local")` 的报错是**指路**而不是弃用：

```
unknown run mode: 'remote'; submit to a peer through /api/v1/remote/capsules
```

## 4. 接口方式

### 4.1 HTTP（本机）

| 方法/路径 | 用途 | 关键参数 | 实现 |
| --- | --- | --- | --- |
| `POST /api/studio/capsules/{id}/run` | Studio 本机运行 | `execute` | `src/web/studio_api.py:469`（`mode="local"` 写死） |
| `POST /api/v1/capsules/{id}/run` | 公开本机运行 | `execute` | `src/web/capsule_api.py:220` |
| `GET /api/v1/capsules/{id}` | 预检/身份 | — | `capsule_api.py:129` |

### 4.2 HTTP（远端提交）

| 方法/路径 | 用途 | 关键参数 | 实现 |
| --- | --- | --- | --- |
| `POST /api/v1/remote/capsules` | 提交胶囊到对端 | `connection`、`source` 或 `capsule_id`、`plan?`、`plan_id?`、`wait` | `src/web/remote_capsule_api.py:119` |
| `GET /api/v1/remote/capsules/{job_id}` | 任务状态 | `connection` | `:134` |
| `GET /api/v1/remote/capsules/{job_id}/receipt` | 回执 | `connection` | `:130` |
| `GET /api/v1/connections` | 远端 profile 列表/状态 | — | `:61` |

服务端顺序（`RemoteOps.submit_capsule`，`operon/remote_ops.py:304`）：
`preflight → upload_plan（可选）→ check_assets → fetch_assets（缺则下）→ environment → upload_capsule → import_capsule → accept_capsule → run_capsule → receipt`。

### 4.3 RPC（对端 `operon/remote/plan_service.py`）

| 方法 | 入参 | 出参 |
| --- | --- | --- |
| `upload_plan` | `{plan, capsule_id?}` | `plan_id` |
| `check_assets` | `{plan_id}` | `{verified, missing[]}` |
| `fetch_assets` | `{plan_id}` | `{status}` |
| `environment` | `{plan_id}` | `{environment}` |
| `upload_capsule` | `{sha256, bytes}`（分片经 transfer store） | `{upload_id, sha256, size}` |
| `import_capsule` | `{sha256}` | `{capsule_id, imported}` |
| `accept_capsule` | `{capsule_id, note?}` | `{record, capsule_id}` |
| `run_capsule` | `{capsule_id, execute}` | `{job_id, status, receipt}` |
| `receipt` / `capsule_receipt` | `{job_id}` | 回执 JSON |

对端 `_run_capsule`（`:435`）在 `execute=true` 且本工作区有 `application`/`runner` 时执行；否则 `run_unavailable`（409）。

### 4.4 CLI

```
operon capsule run <capsule_id> [--execute] [--remote --connection KEY --plan PLAN]
operon remote submit <capsule_id|archive> [--connection KEY] [--plan PLAN] [--plan-id ID]
operon remote receipt <job_id> [--connection KEY]
```

### 4.5 MCP

`operon mcp --allow-run` 当前**没有胶囊运行工具**（`operon/mcp_server.py` 无 capsule 工具）。若要对齐 UI/CLI，应新增一个工具（建议名 `capsule_run`）：

```
{ capsule_id, target: {kind: "local"} | {kind: "remote", connection: str,
  executor_tree_fp?: str, node_id?: str}, execute: bool }
```

返回 `{run_id, location, status, receipt_url}`；远端分支复用 `RemoteOps.submit_capsule`，不复制逻辑。

## 5. 现状（2026-12-11 13:10 快照）

| 能力 | 证据 | 状态 |
| --- | --- | --- |
| 本机 run（prepare/execute） | `operon/capsule/service.py:2026`；`tests/test_capsule_service.py` 绿 | ✅ |
| 本机 HTTP（Studio + v1） | `studio_api.py:469`、`capsule_api.py:220` | ✅ |
| 远端提交链（API/CLI/RPC） | `remote_capsule_api.py:119`、`remote_ops.py:304`、`plan_service.py:51/408/435` | ✅ 代码在 |
| UI 运行位置选择器 | `CapsulesPage` 只有本机「运行」按钮；Studio 端点写死 `mode="local"` | ❌ |
| `executor_tree_fp` / `node_id` 协商 | HTTP/RPC 入参无此字段；`_accept_capsule:408` 未校验 tree 身份/`sdk_sha256`/score | ❌（协议要求见 `REMOTE-CAPSULE-v1:21-22,50`） |
| 回执 origin/executor 展示 | 回执 JSON 有字段；任务页未展示 | ❌ |
| 真实跨机证据 | 无 D:→172.22.148.93 提交记录 | ❌ |
| 文档口径 | 本文件 + 两份 patch 更正 | ✅ |

补充：`run_capsule()` 包装器（`service.py:2289`）向 `run()` 传 `remote/remote_key`，而 `run()` 不接受这两个参数（`:2026-2034`），当前无调用者所以未爆；属潜在 TypeError，应删参或改为显式 `RemoteNotConfigured`。

## 6. 实现方案（按依赖顺序）

### 6.1 口径修正（0.5 天）
- 本文件；`PATCH-INDEX` 第 11 行、`PATCH-CAPSULE` 不兼容点；`E2E-ACCEPTANCE` §7.4/§7.5 增加 capsule 运行位置两行；报告 §2.4.3（新增）“运行位置与执行器选择”。

### 6.2 协议字段落地（2 天）
1. `POST /api/v1/remote/capsules` 增加 `executor_tree_fp`、`node_id`、`timeout_s`；`RemoteOps.submit_capsule` 透传。
2. `plan_service._accept_capsule` 按 `REMOTE-CAPSULE-v1:19-38` 校验：`executor_tree_fp` 必须等于本树 `tree_fp`；`required_sdk_sha256` 必须命中已装 slot，否则 `needs_slot`；返回本树 `app_version/slot_abi/env_score/compute_score/nodes` 与一次性 `accept_token`。
3. `_run_capsule` 在 `accept_token` 未消费时拒绝（`accept_token_invalid`）；执行走本树 runner。
4. 测试：`tests/test_remote_capsule.py` 增 4 例（错树拒、needs_slot、token 单次、回执 origin/executor）。

### 6.3 CLI 对齐（0.5 天）
`operon capsule run --remote --tree-fp --node`；`operon remote submit --tree-fp --node`；`--json` 输出。

### 6.4 UI（2–3 天）
1. `frontend/src/studio/CapsulesPage.tsx`：详情头部「运行位置」分段控件（本机/远端），远端展开 profile 下拉（`/api/v1/connections`）、对端树（`/api/v1/remote/{key}/trees`）、资产预估。
2. `src/web/studio_api.py` 的 run 端点接受 `target`：`{kind:"local"}` 或 `{kind:"remote", connection, executor_tree_fp?, node_id?}`；远端分支调 `RemoteOps.submit_capsule`（服务端代理，不暴露连接密钥给浏览器）。
3. 任务页：位置徽标、阶段时间线、`origin/executor`、失败一句话 + 详情。
4. 测试：`studioUi.test.tsx` 3 例（切换目标、预检失败、远端提交进度）；`test_studio_api.py` 2 例（target 校验、远端代理 409/403 映射）。

### 6.5 实机验收（1 天）
本机 D: 父树 + 172.22.148.93 执行器，三种方式各 1 次：

| 方式 | 命令 | 证据 |
| --- | --- | --- |
| CLI 本机 | `operon capsule run <id> --execute` | `runs/<id>/run.json`、回执 |
| CLI 远端 | `operon remote submit <id> --connection prod` | 提交 JSON、对端 `run.json`、回执（origin/executor） |
| UI 远端 | Studio 胶囊页选远端提交 | 截图 + 浏览器网络面板 job 链路 |

判定：回执 `origin`=本机 tree_fp、`executor`=远端 tree_fp；本机任务页可读；远端只写 `/public/home/lihj/Operon Studio`；失败注入（断连、缺资产）各 1 次并显示一句话。

## 7. 风险与未决

- **池/网关**：`executor_tree_fp` 未选时按 `compute_score` 排序（`REMOTE-CAPSULE-v1:44-47`），需树心跳带分数；D49 池未接入前先要求显式 tree_fp。
- **回执撤回**：`RECEIPT-STATE-v1` 只有 `failed/cancelled`，无 `withdrawn`；远端 cancel 语义按现有 `cancelled` 记录。
- **资产预检成本**：远端核计划是只读遍历，大计划需分页（`check_assets` 未分页）。
- **UI 权限**：远端提交需要 `run` scope；agent 只读账号不得看到远端运行按钮。

## 8. 与其他文档的关系

- `docs/design/protocols/REMOTE-CAPSULE-v1.md`（规范，本文实现依据）
- `docs/design/protocols/RECEIPT-STATE-v1.md`（回执字段/签名）
- `docs/design/protocols/CAPSULE-MANIFEST-v1.md`（胶囊布局/plan_sha256）
- `docs/patches/PATCH-CAPSULE-2026-12-11.md`（实现差异）
- `docs/design/E2E-ACCEPTANCE-2026-12-11.md`（§7.4 实机证据；本文补 §7.5）
- `docs/design/PRODUCT-FLOW-2026-12-11.md`（§5-G 远端流程）
