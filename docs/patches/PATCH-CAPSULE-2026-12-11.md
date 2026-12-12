# 补丁：胶囊 open/inspect/repack、运行门禁与 `sbx1_` 命名裁决

- 状态：**主体已落地；命名迁移（`cap1_`）已裁决不采纳（2.5 冻结协议 `sbx1_` 优先）**
- 基线：`docs/patches/PATCH-ASSET-PLAN-2026-12-11.md`（HEAD `05ede99d5`，2026-12-11 10:45）
- 范围：基线之后未提交工作树
- 依赖：图协议（`PATCH-GRAPH-v1-2026-12-11.md`）、算子库 wheel（`PATCH-LIBRARY-WHEEL-2026-12-11.md`）

## 1. 动机

1. 胶囊是"带走复现"的单位：一个已验收的资产计划 + 输入 + 算子库身份，必须能脱离当前工作区被检查、导出、重新打包和运行。旧实现只有 `build`，没有服务层、没有 HTTP、没有"只看不跑"的 open。
2. 胶囊一旦被运行就会产生 `results/`。如果把"带结果的胶囊"和"干净胶囊"混为一谈，复现证明就失去意义。因此运行前必须做**洁净性检查**，带结果只能 repack 后再跑。
3. 计划是胶囊的一部分，但资产计划在来源侧可能缺失或过期；构建/open 时需要能注入或覆盖 `asset-plan.json`，且覆盖不能写回原胶囊。
4. 胶囊身份前缀：D45 曾计划改为 `cap1_`，但 2.5 冻结协议 `CAPSULE-MANIFEST-v1` §1 已固定 `sbx1_`；裁决为**不采纳迁移**（冻结协议优先），代码保持 `sbx1_`。

## 2. 涉及文件

| 文件 | 类型 | 要点 |
| --- | --- | --- |
| `operon/capsule/service.py` | 新增 2116 行 | 构建/检查/open/导出/导入/验收/repack/run 的服务层 |
| `operon/capsule/cli.py` | 新增 | `operon capsule` 子命令与分发 |
| `operon/capsule/runner.py` | 新增 | 胶囊执行适配器（application runner、产物复制） |
| `operon/capsule/build.py` | 修改 | `capsule_id_for()`（:21-25）、构建入口 |
| `operon/capsule/identity.py` | 修改 | 身份记录 `capsule-identity/1` |
| `operon/capsule/receipt.py` | 修改 | 运行回执 |
| `operon/capsule/errors.py` | 修改 | 错误码（含 `CAPSULE_HAS_RESULTS`、`CAPSULE_RUN_FAILED`） |
| `src/web/capsule_api.py` | 新增 | 本地胶囊 HTTP 面 |
| `src/web/remote_capsule_api.py` | 新增 | `/api/v1/remote/capsules` 远端面 |
| `src/web/studio_api.py` | 修改 | `:381-459` 胶囊与库打包的 studio 路由 |
| `tests/test_capsule_build.py` | 修改 | `:88` 断言 `sbx1_` + plan_sha256 |
| `tests/test_capsule_identity.py` | 修改 | `:55` 非法前缀/派生校验 |
| `tests/test_capsule_paths.py`、`tests/test_capsule_encoding.py`、`tests/test_capsule_inputs.py` | 修改 | 路径/编码/输入规则 |
| `tests/test_studio_api.py` | 新增 123 行 | 胶囊 HTTP 流程 |

## 3. 行为变化

### 3.1 存储布局与身份

`operon/capsule/service.py` 模块 docstring（:1-30）定义：

```
<store>/<capsule_id>/
├── plan/                 # 只读计划树（graph.json、parameters.json、asset-plan.json、inputs/…）
├── results/              # 运行产物（可为空）
├── results.json
├── identity.json         # 身份记录，位于 plan 之外，故 plan_sha256 不会被身份写入破坏
├── source.json
├── acceptance.json       # accept/reject 决策
└── runs/<run_id>/run.json
```

- `CAPSULE_ID_PATTERN = ^sbx1_[0-9a-f]{64}$`（service.py:100）。
- `identity.make_identity()`（identity.py:22-30）执行两条硬校验：前缀必须是 `sbx1_`；`capsule_id[5:]` 必须等于 `plan_sha256`。身份是**派生**的，不接受自声明。
- `build.capsule_id_for()`（:21-25）：`sbx1_ + sha256(plan tree)`。`tests/test_capsule_build.py:88` 把这条规则锁死。
- 发布用 staging 目录写完后原子改名；`identity.json` 在 plan 目录外，保证重新写身份不会改变 `plan_sha256`。

### 3.2 服务方法与命令面

`CapsuleService`：`build`（:1345）、`inspect`（:1413）、`asset_plan`（:1416）、`open_preview`（:1424）、`list`（:1540）、`remove`（:1584）、`export`（:1593）、`import_`/`import_archive`（:1668/:1673）、`repack`（:1785）、`accept`（:1863）、`reject`（:1902）、`run`（:1919）；模块级包装 `:2086-2170`。

`operon/capsule/cli.py`（:99-160）子命令：`build`、`list`、`show`、`open`、`export`、`import`、`accept`/`reject`、`repack`、`remove`、`asset-plan`、`run`；`execute_capsule()`（:47）负责分发。

### 3.3 open / inspect / 计划注入

- `inspect` 返回身份、manifest、检查报告、验收记录与运行列表；`open_preview` 在**不写盘**的前提下模拟"打开后会发生什么"，允许覆盖 `graph`、`steps`、`environment_lock`、`slots`、`asset_plan`、`files`、`remove`（service.py:676-745 的 overlay 允许列表）。
- 计划注入：构建时若来源目录有 `asset-plan.json` 则复制进 plan 树（service.py:447-453），并做 payload 校验（`:177`）；manifest 记录该计划摘要。`asset_plan()`（:1416-1420）只读返回 plan 内的计划。
- 覆盖（overlay）只在内存/预览层生效；要落盘必须重新 build/repack——这是"计划不可变、身份可推导"的保证。

### 3.4 repack

`repack(capsule_id, *, results_policy=...)`（:1785-1861）：

- 支持 `strip`/`keep` 两种结果策略；`manifest["provenance"] = {"repacked_from": capsule_id, "results": policy}`（:1827）；
- 若计划与结果策略都未变，返回 `repacked: false, unchanged: true`（:1833），避免无意义新身份；
- 否则产出新胶囊并返回 `repacked: true, results_policy`（:1861）。

### 3.5 仅"干净"胶囊可运行

`_checks`（service.py:1200-1243）汇总 `runnable = not refusals`，其中结果检查在胶囊带 `results/` 时拒绝：

```python
"code": CAPSULE_HAS_RESULTS,
"detail": "capsule carries results; repack with --strip-results before running"
        if has_results else "no results attached",
```

（service.py:1206-1208）→ 带结果的胶囊必须 `operon capsule repack --strip-results` 后才能运行。

`run()`（:1919 起）：

1. 只接受 `mode="local"`，其他模式报 `CAPSULE_RUN_FAILED`，消息指向 `/api/v1/remote/capsules`（:1944-1947）；
2. `report["runnable"]` 为假时抛首个失败检查的 code/detail（:1957-1961）；
3. 逐步重算 `verify_step()` 摘要，输入取 manifest 声明的 `inputs/`（兼容旧 `inputs.json`）；
4. 写 `runs/<run_id>/run.json`：`schema=RUN_SCHEMA`、`status="prepared"`、`executed=false`、`has_results`、`manifest_sha256`；`execute=True` 时交给 `runner`，状态转 `submitted`，失败转 `failed`。

`runner.application_runner()`（runner.py:62-79）：通过应用服务提交作业，检查回执 `status=="succeeded"`，把产物复制回胶囊并返回 `{"status": "completed", ...}`。

### 3.6 HTTP 面

- `src/web/capsule_api.py`：列表/构建/导入/检查/open/asset-plan/导出/下载归档/accept/reject/repack/run/remove；`graph_sha256_mismatch` → 409（:32）。
- `src/web/remote_capsule_api.py`：`/api/v1/remote/capsules` 提交面，转 `RemoteOps.submit_capsule`（计划/资产/环境/上传/接受/运行/回执）；本机 `CapsuleService.run` 不跨机，口径与缺口见 `docs/design/CAPSULE-RUN-MODES-2026-12-11.md`。
- `src/web/studio_api.py:381-459`：studio 的胶囊路由（`/api/studio/capsules`、`{id}`、`accept`、`reject`、`export`、`import`、`build`、`/library/build`）。

## 4. 协议与兼容性影响

- 胶囊包格式与 §2.5 冻结的 CAPSULE-MANIFEST 兼容：plan/results 分离、manifest 记录打包策略；新增的 `provenance` 只在 repack 后出现，旧胶囊读取不受影响。
- **不兼容点**：本机 `run` 只执行 local，传远端模式得到指路错误；远端运行必须走 `/api/v1/remote/capsules`（`operon remote submit`），不在 `run` 内转发。带结果胶囊不能直接运行（行为收紧，之前无门禁）。
- 身份前缀：**已裁决保持 `sbx1_`**（D45 的 `cap1_` 迁移不采纳，冻结协议优先）。全仓库代码为 `sbx1_`（service.py:100、identity.py:26-27、build.py:22），文档已按裁决统一：
  - `docs/design/REPORT-GAP-MATRIX-2026-12-11.md:19` R08 已改为"—（不采纳：冻结协议 `sbx1_`）"，优先级 n.a.；
  - `docs/design/E2E-ACCEPTANCE-2026-12-11.md:113`：改为 `capsule_id = "sbx1_" + plan_sha256`；
  - `docs/OPERON_TECH_REPORT.md:354/380/770`：已改为"规范=实现=`sbx1_`，无缺口"，B-1 标"不采纳"。
  → 重命名会同时改 identity 目录名与全部历史胶囊，属于破坏性迁移，未做。
- 洁净性语义：设计文档用"clean 胶囊"表述，代码判定条件是"plan 不含 results"，不存在单独 `clean` 字段；`has_results` 进入 run.json 以便审计。

## 5. 测试证据

本轮实测（WSL，Python 3.12）：

```bash
python3 -m pytest tests/test_capsule_build.py tests/test_capsule_identity.py tests/test_capsule_paths.py tests/test_action_parity.py -q
# 33 passed, 4 failed（4 个失败全部来自 test_action_parity.py，与胶囊无关）
```

覆盖点：

- `tests/test_capsule_build.py:88`：`capsule_id == "sbx1_" + plan_sha256`；
- `tests/test_capsule_identity.py:55`：非法前缀/派生不一致被拒；
- `tests/test_capsule_paths.py`：`..`/绝对路径/软链接拒绝；
- `tests/test_studio_api.py`：胶囊 HTTP 列表/检查路径（与 36-passed 集合一起跑过）。

未跑：`tests/test_capsule_open.py`、`test_capsule_repack.py`、`test_capsule_run.py`（若存在）、HTTP 全链路 E2E。

## 6. 未完成项与缺口（2026-12-11 15:20 复核更新）

1. ~~`cap1_` 迁移~~ **不采纳**：冻结协议使用 `sbx1_`，代码与协议一致，无迁移脚本。
2. ~~`run 仅 local`~~ **已不成立**：`remote submit` 走 `submit_capsule`，对端执行后由构建方 `capsule_archive` 取回并 `trust=returned` 导入；本地/远端同一条 RPC 面（`PATCH-CAPSULE` §8）。真实双机会话证据见 E2E §7.4/§7.6。
3. **runner 依赖应用服务**：`application_runner` 需要进程内 `application`；独立沙箱进程未做（与 `sbx1_` 的 sandbox 语义仍有差距）。
4. **计划注入只在 build 期**：open/预览可覆盖，但没有“改计划后重签”的正式流程；repack 只处理 results 策略。
5. **验收门禁是人工的**：`accept` 记录决策，不校验签名/来源；`trust` 默认 `built-local`，无远端信任链。
6. **无 GC**：`runs/` 只增不减，`remove` 是显式删除。
7. **CLI/HTTP 参考页**：仍只有设计文档；帮助来自 `--help`。
8. **图参数浮点**：`operon/assets/canonical.py` 原先拒绝 float，导致含 `0.5` 等参数的图无法封装（`capsule/build.py:100` 用 `canonical_bytes` 序列化 graph）。已改为接受有限 float（`repr` 最短往返）、拒绝 `inf/nan`，并新增 `tests/test_canonical_floats.py`（2 passed）；资产协议本身仍不产生 float，既有摘要不变。

## 7. 复现命令

```bash
python3 -m pytest tests/test_capsule_build.py tests/test_capsule_identity.py tests/test_capsule_paths.py -q
python3 -m operon capsule --help
python3 -m operon capsule build --help && python3 -m operon capsule repack --help
grep -rn "sbx1_" operon/capsule/ | head
```

## 8. 结果胶囊回传闭环（2.5a，2026-12-11 追加）

- 执行方导出：`plan_service._capsule_archive`（`operon/remote/plan_service.py:496`）与 64 MiB 上限（`:48`）；`_run_capsule` 执行后写 `runs/<run_id>/receipt.json` 并导出 `exports/<capsule_id>-<run_id>.capsule`，执行方 jobs 回执同源。
- 构建方取回：`RemoteOps.capsule_archive`（`operon/remote_ops.py:457`）、`fetch_capsule`（`:498`）、`submit_capsule(fetch=True)`（`:308`）、无远端时回执回落胶囊副本（`:436`）；CLI `remote submit --fetch/--no-fetch --download-dir` 与 `remote capsule-fetch`（`:782`、`:832`）；HTTP `POST /api/v1/remote/capsules/{capsule_id}/fetch`（`src/web/remote_capsule_api.py:141`）。
- 服务层：`export_result`（`operon/capsule/service.py:1955`）、`write_run_receipt`（`:1923`）、锚 + 交付副本双写（`:1289`）、`run()` 终态写副本（`:2528`、`:2544`）、`_verify_returned_runs` fail-closed（`:719`）、`import_archive` returned 升级（`:2072`）。
- 协议：`CAPSULE-MANIFEST-v1.md` §1 控制区条款改写（run tree 可含回执交付副本，锚仍在执行方）、§4 新增 returned 校验点、新增 §9 结果胶囊、末尾修订说明 2.5a；RECEIPT-STATE-v1 未改。`CAPSULE-IMPLEMENTATION-2026-12-11.md` 新增 §1.1，并把 §1 的旧注记改为已裁决结论。
- 测试：`python3 -m pytest -q tests/test_capsule_return.py tests/test_capsule_service.py` → **19 passed**；`tests/test_capsule_return.py` 单独 8 passed（往返身份/回执副本、篡改 run → `capsule_return_invalid`、64 MiB → `archive_too_large`、fake `submit --fetch`、plan tree 前后哈希一致、零出站、CLI 端点、回执回落）。
- 未做：真实 SSH 双机会话演示（本机用 `LocalGatewayTransport` 桩验证同一条 RPC 面）；`remote capsule-fetch` 的 MCP 工具面；执行方 jobs 回执与胶囊副本的逐字节一致性断言（当前为同源写入，靠测试间接覆盖）。

## 9. 会话运行胶囊化："客户端不直接运行图"（2026-12-11 追加）

问题：`POST /api/agent/sessions/{session}/run`（`operon/bridge.py:454`）直接 `application.jobs.submit(graph)`，
`operon run`（`operon/cli.py:1018`）、MCP `operon_run`（`operon/mcp_server.py:868`）、画布 Run
（`frontend/src/api.ts` → `src/web/api.py:536`）都汇到这条绕过胶囊的路径。

改法：

- 新增 `operon/capsule/session_run.py`：`launch_graph_as_capsule()` / `submit_payload_as_capsule()` 把会话图
  冻结成临时胶囊（`Application.compile_plan()` 产出 prepared graph + 当前库绑定；`library_wheel` 内嵌算子源；
  参数默认值；库 `asset-plan.json` 存在时一并冻结），`origin.kind=session-run`；随后
  `dispatch_capsule(root, capsule_id, target="self", pool=capsule_service, runner=_submitting_runner, tree_fp=resolve_tree_identity()[1])`。
- `operon/application.py`：`TaskService.launch/submit` 在无胶囊来源时改走上述封装；`_launch/_submit`
  首行 `provenance.require(...)` 内部闸；进程内直接执行（计划执行 `operon/execution/runner.py:106`）用
  `capsule_execution("plan:<id>")` 标注来源。外部 API 无法伪造。
- `operon/bridge.py`：run 端点保留原 job/response 形状，作业附加 `capsule = {id, run_id, tree}`；
  无 `application` 时返回 422 `capsule_required`，不再回落 `executions.launch/service.launch`。
- 失败口径：缺库/缺计划/绑定不全/库参数缺失 → 422 `capsule_build_failed`（含 `detail`），零执行。

测试：`tests/test_capsule_only_run.py`（5 passed）——run 端点→建胶囊→dispatch 被调用、直接执行器未被调用、
构建失败 422 且零执行、内部闸（`jobs._launch` 无来源拒绝）、`operon run` 端到端（TestClient）。

未做/风险：胶囊在 `data/.studio/capsules/` 只增不删（无 GC）；`origin` 暂未写进 manifest schema
（只经 receipt/run 记录暴露）；`operon run` 一次运行会产生一颗临时胶囊，长会话会累积。
