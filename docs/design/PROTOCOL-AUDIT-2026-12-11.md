# PROTOCOL-AUDIT-2026-12-11 — 重要对象、协议完备性与边界审计

| 项 | 值 |
| --- | --- |
| 文档类型 | 独立协议审计（只读核验，不改业务代码、不改冻结协议正文） |
| 日期 | 2026-12-11 |
| 基线 | 仓库 HEAD `05ede99d5`；工作树 166 项未提交改动（`git status --porcelain` 计数，见 §7） |
| 事实口径 | 本轮亲自读取的协议原文、实现源码、索引/清单文件；引用既有核验处显式标「未复算」 |
| 冻结基线 | freeze 2.5（`PROTOCOL-STATUS.md:3-5,9`，`freeze.json` 哈希见 §7） |
| 约束 | 仅新增本文件；`docs/design/protocols/README.md` 不存在，故未改任何协议目录文件 |
| 读者 | 协议维护者、应用层、发布/运维、需要签字的 owner |

**结论先行**：冻结的 2.5 五件套（ASSET / CAPSULE / RECEIPT / REMOTE / SLOT）+ `OPERATOR-SDK-v4` 覆盖了「单次执行 + 回执 + 传输」的骨架，**但没有覆盖“对象身份”这一层**：图、算子库制品、示例图、资产计划、索引五类对象目前都只有实现或设计散文，没有可冻结的协议。矩阵统计见 §2.2；最关键的 10 个 MUST 缺口见 §4.3；6 个核心场景的判定见 §5，其中**只有“单机跑一张图”和“审计回执（本机）”能在协议层站住**，其余 4 个场景都需要新协议或修订。

**证据等级**：`[冻结]` 冻结协议原文；`[代码]` 本轮读到的实现；`[设计]` 设计文档且当前未实现；`[未复算]` 引用既有核验、本轮未重跑。

---

## 0. 审计方法与判定词

- 先枚举对象，再逐对象问三件事：**谁定义它、谁给它身份、谁给它版本**；三者只要有一样没有协议，就记为 partial/missing。
- 判定词：`covered`＝协议正文有该对象的字段/规则且实现可对应；`partial`＝协议只覆盖一部分字段，或实现与协议不一致；`missing`＝没有协议正文（实现有没有另记，见 §4.2）；`–`＝该对象与该协议无关（不构成缺口）。
- 协议缺失与实现缺失**分开记**：前者要新版本/新协议，后者要代码与测试；同一行可以两者都缺。
- 行号一律写 `文件:行`，可在 §7 复算。
- 只读：本轮没有修改任何业务文件，没有 commit/push。

---

## 1. 对象清单

### 1.1 一览表

| # | 对象 | 定义文件（权威） | 负责协议 | 身份规则 | 版本规则 | 生命周期 | 持久化位置 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| O1 | 算子 / Reader | `library/seed/src/task/step/steps/<module>.py`、`.md`、`.parameters.json`、`.asset-plan.json`；Reader 在 `library/seed/src/reader/readers/` | `OPERATOR-SDK-v4`（唯一冻结的单对象协议） | `provider` + descriptor `id`（如 `operon-core` + `acf`）；文件名不带版本 | `protocol_version:4`、`protocol_revision:'4.0'`、算子自身 `version:'1.0.0'`（三轴） | 源扫描 → registry → `builtin_packages.json` → `operator_index.json` → 图 pin | 源文件 + 两份索引（`builtin_packages.json` 5.8MB、`operator_index.json` 412KB） |
| O2 | 算子库（whl） | `library/seed/` + `library/release.json`；wheel 实现在 `operon/library_wheel.py` | **无**（`LIBRARY-WHEEL-v1` 未落盘；SDK-v4 只定义单算子） | 库名 + `library_sha256`（wheel 元数据）+ PEP 427 分发名 | `release.json.version=3.0.0`（库轴）vs SDK `protocol_version=4`（协议轴）vs wheel `format_version`（格式轴） | 构建（`scripts/build_builtin_packages.py`、`build_library_index.py`、`build_sdk_slice.py`）→ wheel → 安装 → registry | `library/seed/`、wheel 归档、安装后的库目录 |
| O3 | 图（workspace 图 / 保存的工作流） | `operon/planning/graph_models.py`（`Graph:103-114`、`SavedWorkflow:124-131`、`Workspace:172-183`）；`src/web/models.py` 是 `sys.modules` 转发 shim（:1-4） | **无**（`GRAPH-v1` 未落盘） | 保存态 `id` 匹配 `route_[a-f0-9]{12}`（`graph_models.py:125`）；编辑态靠 document revision（`operon/documents.py:1-6`） | `Graph.schema_version ∈ {2,3}`（:104，默认 2）；`SavedWorkflow.version` 整数 CAS（:126） | 编辑（revision+CAS）→ 保存 → 编译 manifest（`graph_compiler.py`）→ 运行 / 进胶囊 | workspace 文档 JSON；`route_*.json`（例 `examples/quickstart/vhh_interface.route.json`）；胶囊 `plan/graph.json` |
| O4 | 示例图 | **无定义文件**；只在 `docs/design/PRODUCT-FLOW-2026-12-11.md:67,370-379` 有设计 | **无** | `key`（如 `assembly_qc`，来自 79 条路线 key）；无 id、无摘要、无签名 | 无 | 构建期由路线展开（**未实现**）→ 用户打开时复制成普通图 | 设计为 `examples/<key>/{graph.json,parameters.json,asset-plan.json,inputs/}`；**当前 0 个 `examples/*/graph.json`** |
| O5 | 胶囊 | `operon/capsule/{build,service,digest,identity,paths,verify,receipt,runner,cli}.py`；`src/web/capsule_api.py` | `CAPSULE-MANIFEST-v1`（冻结）+ `capsule-service/1` 等内部 schema（**未冻结**） | `capsule_id = "sbx1_" + plan_sha256`（`build.py:21-25`；`CAPSULE-MANIFEST-v1.md:31`）+ `identity.json` | `schema:"capsule-manifest/1"`；service 侧另有 `capsule-service/1`（`service.py:86`）、`capsule-preview/1`、`capsule-acceptance/1`、`capsule-source/1`、`capsule-results/1`、`capsule-run/1`（:87-92） | build → inspect/open → accept/reject → run → export/import → repack → remove | `<store>/<capsule_id>/plan/...` + `results/` + `identity.json` + `source.json` + `acceptance.json` + `runs/<run_id>/run.json`（`service.py:8-19`） |
| O6 | 资产计划 | `operon/assets/plan.py`；库级 `library/seed/asset-plan.json`；算子级 1079 份 `<op>.asset-plan.json` | **无**（`ASSET-PLAN-v1` 未落盘；只有 `docs/patches/PATCH-ASSET-PLAN-2026-12-11.md` 草案） | `plan_id = sha256(JCS(去 plan_id 与 created_at))`（草案 `PATCH:86`）；库级文件**已有** `plan_id`（`0387accd…c1fc`）与 `created_at`，缺 `origin` | `schema:"asset-plan/1"` | 构建（lock / capsule / library）→ publish → prepare → install | 实现写 `<store>/plans/`；设计写 `<data>/asset-plans/<origin>-<id>.json`（`PATCH:93-117`，**未实现**） |
| O7 | 回执 | `docs/design/protocols/RECEIPT-STATE-v1.md`；实现 `operon/capsule/receipt.py`、`operon/control_api.py`、`operon/run_history.py` | `RECEIPT-STATE-v1`（冻结） | `(executor tree_fp, run_id, seq)` + executor Ed25519 签名 + `origin`（owner tree_fp） | 行内 `v:1` | 追加 events.log → 推进 anchor → owner 按 since_seq 拉取 → 归档 | executor `data/history/runs/<run_id>/{events.log,anchor.json,lease.json}`（`RECEIPT:7-18,111-123`） |
| O8 | 任务 / 树 | `operon/run_history.py`、`run_lease.py`、`tree_registry.py`、`tree_cli.py`、`pool_broker.py`、`remote/*` | **无**（`REMOTE-CAPSULE-v1` 只定胶囊传输；任务/树本身无协议） | `job_id`/`run_id`、`tree_fp`、`machine_id`、`dispatch_id` | 无 | 排队 → 租约 → 执行 → 历史；树注册/退役 | `<fixed-root>/data/history/runs/`、`trees.json`、`pool/broker/` |
| O9 | 环境与 SDK slot | `docs/design/protocols/SLOT-ABI-v1.md`；`scripts/build_sdk_slice.py`（存在）；`operon/capsule/identity.py:24-43,76-77`（`slot_abi` 整数） | `SLOT-ABI-v1`（冻结） | `slot_abi`(int) + `slot_version` + `tree_fp` + `sdk_tree_sha256` | slot ABI 1；SDK `protocol_version=4` | app release 构建 slot → 树安装 → 胶囊声明 `required_slots`/`required_sdk_sha256` → admission `needs_slot` | 设计 `versions/<ver>-<tree_fp>/slots/<slot_abi>/<slot_version>/`；**`operon/slots/` 不存在** |
| O10 | 动作目录（UI/CLI/MCP） | `operon/action_registry.py`（`ACTIONS` + `ROUTE_ACTIONS`:612-622）、`action_routes_generated.py`（242 条生成 Action）、`action_cli.py`、`action_mcp.py`；`docs/design/ACTION-CATALOG-2026-12-11.md` | **无**（`ACTION-CATALOG` 设计文档自称 implemented 2026-12-11，但不是协议、无版本号） | action `id`（如 `studio.cancel`）；`blocked` 标记 | 无 | `--sync-routes` 生成 → `--check` 平价门 | 代码生成物 + HTTP 路由表 |

### 1.2 逐对象要点

**O1 算子 / Reader**：`OPERATOR-SDK-v4.md:15-22` 要求每个算子同目录必须有 `<module>.asset-plan.json`、`required_assets` 必填（可空）、`data_formats` 必填；`acf` 目录实测正是 4 个文件（`acf.py`、`acf.AcfStep.md`、`acf.AcfStep.parameters.json`、`acf.asset-plan.json`）。但 **1079 个算子的 `required_assets` 全为 `[]`，非空者为 0**（§7 命令实测）——协议要求的“声明”已经落地成空壳，`OPERATOR-SDK-v4` 没有“声明必须与事实一致”的门槛（对比 `PATCH-ASSET-PLAN` §R1 的建议）。另：`PRODUCT-FLOW:59` 写的“`<id>@<version>.py`”与实测命名不符，算子身份不含文件名版本。

**O2 算子库**：`operon/library_wheel.py:1-24` 的 docstring 已经定义了一个完整制品：PEP 427 zip + `WHEEL`/`RECORD` + `operon-library.json`（format/format_version/name/version/scope/operator/protocol_version/library_sha256/payload/summary，:818-830）+ `manifest.json`（算子/Reader 清单与写入路径，:637-660）+ `assets-plan.json`。`SCOPE_OPERATOR="operator"`、`SCOPE_LIBRARY`（:68,685）。也就是说 **`LIBRARY-WHEEL-v1` 的实现几乎齐全，缺的是协议正文**：字段没有冻结、`format_version` 与 `protocol_version` 谁管兼容没有写、wheel 与 SDK/slot 的兼容声明没有。

**O3 图**：`Graph.schema_version` 是 `Literal[2, 3]`（`graph_models.py:103-104`），而 `graph.json` 在胶囊里被当作不透明字节、摘要钉在 `manifest.graph_sha256`（`CAPSULE-MANIFEST-v1.md:97-105`、`service.py:787-813`）。`graph_check` 尝试从 `payload.graph.schema`（**字符串**，`service.py:800`）读图版本，与 planning 的 `schema_version`（**整数**）是两套字段。保存态工作流 id 仍是 `route_[a-f0-9]{12}`（:125），即路由对象已从产品模型移除（`PRODUCT-FLOW:20,368`），但**图的身份命名仍继承 route 命名空间**。

**O4 示例图**：`examples/` 13 个子目录里**没有任何 `graph.json`**（§7 命令），只有 `quickstart/vhh_interface.route.json` 这种保存工作流。79 条 `library/seed/routes/<key>/` 各含 `route.json`（内容仅 `{key,name}`，如 `assembly_qc/route.json`）、`task.yaml`、`parameters.json`、`README.md`；展开逻辑在 `operon/planning/route_expansion.py`（`require_route`/`expand_routes`），但没有构建期入口把 79 条落成示例图。

**O5 胶囊**：`stage_capsule`（`build.py:74`）写 `graph.json`(:93)、`inputs.json`(:121)、可选 `asset-plan.json`(:123)、`manifest.json`(:177)、`identity.json`(:183-190)；`build_manifest`(:40-72) 与 `CAPSULE-MANIFEST-v1.md:97-105` 基本一致（graph_sha256/steps/slots/sdk/environment_lock/required_*）。`service.py` 是共享实现（CLI、HTTP、MCP 都调它，:1-3），但它的 plan tree 还接受 `steps.json`、`parameters.json`、`slots.json`、`sdk.json`（:671-694、:412-432），这些文件**在冻结协议的 plan tree 列表里没有**（`CAPSULE-MANIFEST-v1.md:10-19`）。

**O6 资产计划**：`library/seed/asset-plan.json` 顶层是 `{schema:"asset-plan/1", source:{type:"library"}, platform:"any", manifest:null, entries[20], operators[1079], environments[1079], bytes_total:0, plan_id:"0387accd…c1fc", created_at:"2026-12-11T02:52:51Z"}`：**有 `plan_id`/`created_at`，缺 `origin`/`scope`**；20 条资产条目承载 1079 个算子映射（条目与算子非一对一），与 `PATCH:47-54` 草案的 `origin` 段不一致；每条的 `sources[]` 是 URL 数组而非草案的“五类传输源”对象（`PATCH:56-84`）。设计说库级计划由 `sync_operator_plans` 生成，但 1079 份算子级计划与库级计划的对应关系没有协议约束（`PATCH:164-174` 只说“展开/并集”）。

**O7 回执**：协议本身最完整（状态表、写者纪律、锚点、租约、resume、错误码都有），但实现只到“能验链”为止：`receipt.py:107-121` 的 `verify_chain` 以 `origin` 作为链头键（per-origin seq），而协议要求同一 run 单链、seq 连续（`RECEIPT:23-32,86-96`）——**链域与写入方不一致**（`REPORT-GAP-MATRIX:15 R15`，本轮读代码确认）。另外协议禁止胶囊含回执区（`CAPSULE:10-19`），但胶囊 store 自己写 `runs/<run_id>/run.json`（`service.py:14,183`），`run.json`（`capsule-run/1`）在协议里无定义、无归属。

**O8 任务 / 树**：`tree_registry.py` 有 tree_fp 与 404（`REPORT-GAP-MATRIX:48 R48` 记 ✅），但 `tree_cli.py:82-86` 只有 list/activate/retire/forget，没有 install/remove-tree；`pool_gateway.py` 不存在（`PRODUCT-FLOW:271`）。任务与树的**状态机在协议层没有名字**：`RECEIPT-STATE-v1` 只管回执行，REMOTE 只管胶囊 accept，`run_lease.py`/`run_history.py` 的租约字段（`{run_id,holder,epoch,expires_at}`，`REPORT-GAP-MATRIX:16 R16`）与协议要求的 `lease.json` 字段（`RECEIPT:111-115`）不是同一套。

**O9 环境与 SDK slot**：`SLOT-ABI-v1.md` 定义了两命名空间、STEP-IO、import 审计、SDK 切片、平台；`scripts/build_sdk_slice.py` 存在（§7），`identity.slot_abi` 是整数（:24,43）。但 **`operon/slots/` 目录不存在**，`slot_main`/`step_worker` 没有实现，`needs_slot` 这条路径在当前代码里产生不出来（`capsule/errors.py` 只有 `GRAPH_*`/`LIBRARY_*`，没有 `NEEDS_SLOT`）。此外 `SLOT-ABI-v1.md:56-68` 说切片源是 `library/seed/operators/**`，实际算子在 `library/seed/src/task/step/steps/**`（该目录不存在）——协议里的路径已过时。

**O10 动作目录**：`action_registry.py` 自述“新增动作=新增 ACTIONS 条目，HTTP 生成互不手写”（:6-16），`action_routes_generated.py:1` 头注释声明由 `--sync-routes` 生成、禁止手改，实测 242 条生成 Action（§7）。`ACTION-CATALOG-2026-12-11.md:1-40` 已把三条 surface 的规则写清并标 implemented，但**没有版本号、没有 schema、没有错误码清单**；`blocked` 动作（如 `action_registry.py:298` 的 “no HTTP route exposes capsules”）在文档里存在，但 blocked 与协议缺口没有编号映射。

---

## 2. 协议矩阵

### 2.1 矩阵（对象 × 协议）

C=covered，P=partial，M=missing，–=不适用。

| 对象 ↓ / 协议 → | ASSET-MANIFEST-v1 | CAPSULE-MANIFEST-v1 | RECEIPT-STATE-v1 | REMOTE-CAPSULE-v1 | SLOT-ABI-v1 | OPERATOR-SDK-v4 | GRAPH-v1（缺） | LIBRARY-WHEEL-v1（缺） | OPERATOR-CATALOG-v1（缺） | ASSET-PLAN-v1（缺） |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| O1 算子 / Reader | – | C | P | P | P | C | M | P | M | M |
| O2 算子库（whl） | P | M | – | P | P | P | M | M | M | M |
| O3 图 | – | P | P | P | – | – | M | – | – | M |
| O4 示例图 | – | P | – | – | – | – | M | – | – | M |
| O5 胶囊 | P | C | P | C | C | P | P | – | – | C |
| O6 资产计划 | P | C | – | – | – | P | – | P | – | M |
| O7 回执 | – | P | C | C | P | P | M | – | – | – |
| O8 任务 / 树 | – | P | C | P | – | – | M | – | – | – |
| O9 环境与 SDK slot | C | P | P | P | C | P | – | M | – | M |
| O10 动作目录 | – | – | – | – | – | – | – | – | – | – |

### 2.2 矩阵统计

本轮按上表逐格计数（§7 给了复算命令）：

- **covered 12**（12%）：`O1×CAPSULE`、`O1×SDK`、`O5×CAPSULE`、`O5×REMOTE`、`O5×SLOT`、`O5×ASSET-PLAN`、`O6×CAPSULE`、`O7×RECEIPT`、`O7×REMOTE`、`O8×RECEIPT`、`O9×ASSET`、`O9×SLOT`。
- **partial 28**（28%）：集中在 ASSET/CAPSULE/RECEIPT 的交叉行（清单条目 vs 计划条目 vs 回执 step_id）以及 SDK/胶囊/库三者之间的“声明字段”。
- **missing 17**（17%）：**全部落在四份未落盘协议（GRAPH / LIBRARY-WHEEL / OPERATOR-CATALOG / ASSET-PLAN）与 O2 的 CAPSULE 交点**——这不是笔误，是矩阵告诉我们的事：缺口不在“单对象定义”，而在“制品与索引”。
- **不适用 43**（43%）。

读法：冻结协议对“一次执行”的内部一致性较好（RECEIPT/REMOTE/SLOT 三行 O5、O7 多为 C/P），**一旦跨到“制品（库/whl/示例）或索引（catalog）就掉成 M**。这正是 6 个场景里 4 个站不住的原因。

### 2.3 同名不同物

#### 2.3.1 `version` 的七个含义

| 出现处 | 字段 | 值/类型 | 实际含义 | 冲突 |
| --- | --- | --- | --- | --- |
| 算子 descriptor | `version` | `'1.0.0'`（`acf.py` definition） | 算子作者声明的产品版本 | 与 D22“包=内容摘要代数、无语义版本”冲突（`APPROVAL-2.5.json` D22） |
| 库根 | `release.json.version` | `3.0.0` | 库发布版本 | SDK 协议版本是 4，二者不是同一轴 |
| SDK | `protocol_version` / `protocol_revision` | `4` / `'4.0'` | 声明协议 | 名字像“版本”，实为协议契约号（`OPERATOR-SDK-v4.md:49-52`） |
| 索引条目 | `version` | `'1.0.0'`（`operator_index.json` 每条） | 复制算子声明 | 与库版本无关，但字段同名 |
| 包清单 | `builtin_packages.json.packages[].version` | `'1.0.0'` | 包版本 | 与 descriptor 版本重复 |
| wheel 元数据 | `format_version` + `protocol_version` + `version` | 三字段并存（`library_wheel.py:818-830`） | 格式/协议/制品 | 没有文档说清谁管兼容 |
| 资产条目 | `entries[].version` | 资源版本字符串 | 外部资源版本 | 与上述全部无关 |

结论：**“version”这个词在仓库里有 7 个含义，没有任何协议定义它们的关系**。`GRAPH-v1` 与 `LIBRARY-WHEEL-v1` 必须先各自声明自己的版本轴。

#### 2.3.2 `scope` 的三套枚举

| 出处 | 字段 | 值域 | 状态 |
| --- | --- | --- | --- |
| `PRODUCT-FLOW:62` | 计划 scope | operator / example / library / union（未来 + route） | 设计散文，**schema 里没有 scope 字段** |
| `PATCH:47-54` | `source.type` | capsule / library / operator / lock / manual | 草案 |
| `PATCH:47-54` | `origin.kind` | capsule / library / manual / external | 草案 |
| `library_wheel.py:68,685` | wheel `scope` | `operator` / 库级 | 实现 |
| `ASSET-MANIFEST-v1.md:17-24` | entry `kind` | interpreter / dependency-set / resource | 冻结 |

三层枚举（scope / source.type / origin.kind）互不映射，且实现里的计划文件（`library/seed/asset-plan.json`）**一个都没有**。`route` 已随产品模型砍掉（`PRODUCT-FLOW:368`），但设计要求未来同时保留 `route` 与 `example`（`PRODUCT-FLOW:381`）——这条要等 `ASSET-PLAN-v1` 冻结时一次定，否则以后改两次名。

#### 2.3.3 `graph.json` 的四个生产者

| 生产者 | 产物 | 形状 | 证据 |
| --- | --- | --- | --- |
| 工作区保存 | `route_*.json`（SavedWorkflow） | `{id, version, updated_at, graph, parameters_file, execution_file}` | `graph_models.py:124-131` |
| 胶囊 | `plan/graph.json` | 不透明 `graph` 文档，`graph_sha256` 钉住 | `build.py:93`、`CAPSULE:97-105` |
| 示例图（设计） | `examples/<key>/graph.json` | 纯图（只含 `kind:"operator"` 节点） | `PRODUCT-FLOW:374` |
| 路线（遗留） | `library/seed/routes/<key>/task.yaml` | 图定义内嵌在任务 YAML | `route_expansion.py` |

`service.py:787-813` 的 `graph_check` 只验字节与 `schema` 字符串，**不验节点/绑定/端口**；`validate_bindings`（:817-880）要先 import `operon.libraries.binding`，且**模块缺失时返回 `ok:true, skipped:true`**（:822-829）——即“失败开放”。`operon/libraries/binding.py` 存在，但胶囊层把它当可选。

#### 2.3.4 `manifest.json` 的三份不同 schema

| 位置 | 内容 | 协议 |
| --- | --- | --- |
| 胶囊 `plan/manifest.json` | capsule-manifest/1（五摘要、steps、slots、sdk、environment_lock、required_*） | 冻结 |
| wheel 内 `manifest.json` | 算子/Reader 清单 + 写入路径（`library_wheel.py:19,637-660`） | 无 |
| 资产 `asset-manifest/1`（网络文档，非文件） | assets 条目 + 签名 + seq | 冻结 |

同名文件、三套 schema、没有交叉引用规则。

#### 2.3.5 “需要什么资产”的三种说法

| 层 | 字段 | 证据 |
| --- | --- | --- |
| 算子声明 | `required_assets: []` | `OPERATOR-SDK-v4.md:15-22`（实测 1079/1079 空） |
| 胶囊声明 | `required_resources: []`、`required_dependencies: []` | `CAPSULE-MANIFEST-v1.md:97-105` |
| 计划条目 | `entries[]`（id/kind/platform/sha256/size/unpack/sources） | `PATCH:47-54`；库级文件实测 |

三者**没有一致性校验规则**：胶囊的 `required_resources` 是声明不是证据（协议明说），计划是唯一可执行清单（`PATCH:12-33`），算子声明目前全空。谁向谁收敛没有写。

#### 2.3.6 `open` 的两种语义

| 对象 | “打开”做什么 | 副作用 | 证据 |
| --- | --- | --- | --- |
| 胶囊 | 只读预览：`open_preview` 明确 “no run, no accept, no library install” | 无（可能顺带 import 归档到本地 store） | `service.py:1252-1257` |
| 示例图（设计） | 复制成一张普通图，之后可改可跑 | 新建工作区文档 | `PRODUCT-FLOW:67` |

同一个动词，一个是“看”，一个是“创建”。UI/CLI/MCP 若共用 `open` 会出现语义歧义。

#### 2.3.7 `inputs` 的两种形态

`CAPSULE-MANIFEST-v1.md:10-19` 的 plan tree 只有 `inputs/**` 目录；`build.py:121` 却写 `inputs.json`（清单）。协议没有 `inputs.json`，实现也没在 `CAPSULE` 的摘要规则里给它位置（`digest` 只按目录树走）。

#### 2.3.8 `library_sha256` 是否存在于胶囊

`PRODUCT-FLOW:61` 声称胶囊 manifest 有 `library_sha256`；冻结的 `CAPSULE-MANIFEST-v1.md:97-105` **没有**该字段（只有 `sdk.required_sdk_sha256`、`environment_lock_sha256`、`required_*`）。`library_sha256` 实际出现在 wheel 元数据（`library_wheel.py:825`）。这是设计文档与冻结协议的直接冲突，且胶囊要“带走复现”就必须回答“用哪个库”的问题——目前协议层无答案。

---

## 3. 边界冲突检查（重点）

每条给：现状证据 → 冲突点 → 判定 → 建议动作。

### C1 图 vs 胶囊：谁拥有 `graph.json`

- 证据：胶囊把图当不透明字节、摘要进 manifest（`CAPSULE:97-105`；`build.py:93`；`service.py:787-813`）；工作区图有 `schema_version`、`interface`、`plugin_lock`、`position` 等字段（`graph_models.py:57-114`），而胶囊只钉字节。
- 冲突：**没有任何规则规定胶囊里的图必须与工作区图同 schema**，也没规定 UI 专属字段（position/zoom）是否随胶囊走。`graph_check` 只报 `graph_sha256` 与一个自由字符串 `schema`。
- 判定：**归属已定（胶囊拥有 plan tree 的副本），但“副本的合法形状”没有协议**。partial。
- 建议：`GRAPH-v1` 定义“可冻结图”子集（节点/边/参数/绑定/端口，禁止 UI 字段），胶囊 manifest 的 `graph_schema` 从字符串改为该协议的版本号。

### C2 示例图 vs 胶囊：open 与运行语义

- 证据：示例“同构胶囊”（`PRODUCT-FLOW:67`）但“只读、不签名、随 Studio 预置”；胶囊有 identity/trust/signature；`open_preview` 只读、`run` 需 accept（`service.py:1677,1733`）。
- 冲突：示例图如果“同构胶囊”，为什么不签名、不走 accept？如果不同构，`asset-plan`/`graph`/`parameters` 的复用规则是什么？**目前示例图只是产品文档里的一个词，没有对象、没有协议、没有文件。**
- 判定：**missing（对象与协议都缺）**。且“示例图不是对象”的论断（`PRODUCT-FLOW:20`）与“需要身份/版本/来源”的实际需求矛盾——一旦要“点开即跑”，就必须有构建期生成的图与计划。
- 建议：把示例图定义为 `GRAPH-v1` 的一个 profile + `ASSET-PLAN-v1` 的 `origin.kind:"example"`，不新增第五级对象；复制语义写成“instantiate”，与胶囊 `open/inspect` 区分。

### C3 资产计划 scope：权威枚举缺失，route 已砍

- 证据：设计文本三套枚举（§2.3.2）；实现文件有 `plan_id`/`created_at`（`0387accd…c1fc` / `2026-12-11T02:52:51Z`），但无 `scope`/`origin`（`library/seed/asset-plan.json` 实测）；代码 `publish_plan` 写 `<store>/plans/` 而非设计的 `<data>/asset-plans/`（`PATCH:178-190` 自述未落地）；`route` 已从产品模型移除（`PRODUCT-FLOW:368`）。
- 冲突：**没有权威枚举**，且设计希望“同时保留 route 与 example”（:381），等于让未来的协议背一次改名债。
- 判定：**missing**；`scope` 目前是文档变量，不是协议字段。
- 建议：`ASSET-PLAN-v1` 冻结时只定义**一个**维度（`origin.kind`：operator/library/example/capsule/manual/external，`route` 作为 reserved 值），**不要再引入 `scope`**；库级计划补 `origin`（`plan_id`/`created_at` 已有）。

### C4 回执 vs 胶囊：run tree 证据归属

- 证据：协议禁止胶囊含回执区（`CAPSULE:10-19`），回执在 executor `data/history/runs/<run_id>/`（`RECEIPT:7-18`）；但胶囊 store 写 `runs/<run_id>/run.json`（`service.py:14,183`），schema `capsule-run/1`（:92）**未在任何协议出现**。
- 冲突：三个“运行记录”——胶囊 `run.json`、executor `events.log`、`anchor.json`——谁是谁的权威？`run.json` 不签、不入链；`events.log` 才是协议证据。若要“带走复现”，胶囊必须能证明“这次 run 用了这个胶囊”，而当前 `run.json` 没有摘要链，回执里也没有 `capsule_id` 字段（`RECEIPT:23-32` 行 schema 只有 `step_id`，`capsule_id` 只在 `anchor.json`）。
- 判定：**partial 且有实质缺口**：胶囊运行记录无协议，回执与胶囊的关联靠 anchor 文件而非行内字段。
- 建议：`RECEIPT-STATE-v1` 的 `run_started` 行已把 `plan_sha256` 放进 `input_sha256`（`RECEIPT:65-78`），应升级为显式 `capsule_id` 字段；`run.json` 要么并入 run tree 协议，要么删除。

### C5 SDK slot vs 算子库：SDK 能否进 whl

- 证据：`SLOT-ABI-v1.md:7-16` 说 `sdk/` 属 slot、**永不进胶囊**；`library_wheel.py` 的成员列表（:1-24）**不含 `sdk/`**；`operon_sdk` 是独立包；算子源码 import `src.core`/`src.task.*` 再经 shim 解析（`acf.py:1-12`；`SLOT:56-68`）。
- 冲突：如果 SDK 只能在 slot 里，那么**把库 wheel 装到一台没有匹配 slot 的树上，算子不可运行**——但 wheel 元数据没有任何 `required_slot`/`required_sdk_sha256` 声明，`LIBRARY-WHEEL-v1` 也没有。反过来，若允许把 SDK 打进 whl，就违背 slot 的“SDK 由 slot 拥有”原则，且两个 SDK 副本会漂移。
- 判定：**协议缺失（wheel 侧无兼容声明）+ 语义冲突（SDK 归属）**。
- 建议：`LIBRARY-WHEEL-v1` 增加 `required_sdk_tree_sha256`/`min_slot_abi`（与胶囊同构）；明确“wheel 永不携带 sdk，slot 由树提供”，并在安装器里强制 `needs_slot`。

### C6 catalog vs 索引文件：`operator_index`/`reader_index` 的权威性

- 证据：两个索引是**裸数组**（`operator_index.json` 元素 `{id,kind,title,category,version,description,doc,status}`；`reader_index.json` 同形），无 schema、无版本、无生成器声明；`builtin_packages.json` 有 `protocol_version:4` 且带完整 descriptors（5.8MB）；生成器实测有 `scripts/build_library_index.py`、`build_builtin_packages.py`、`export_index_catalog.py`、`verify_library_index.py`，但**索引文件本身不记录由谁生成、什么版本、什么摘要**。
- 冲突：同一批算子在三处出现（算子源、builtin_packages、operator_index），字段重叠（id/version/title/category/description/doc），**没有优先级规则**；第三方或审计无法判断“哪份是权威”。
- 判定：**protocol missing**（`OPERATOR-CATALOG-v1` 未落盘），实现存在但不可复现。
- 建议：新协议把索引定义成“带 schema/version/generator/digest 的清单”，并规定 `builtin_packages` 是 descriptor 权威、`operator_index` 是轻量投影（或反之，二选一并写死）。

### C7 whl manifest vs `builtin_packages.json` 字段重叠

- 证据：wheel `operon-library.json`（format/format_version/name/version/scope/operator/protocol_version/library_sha256/payload/summary，`library_wheel.py:818-830`）与 `builtin_packages.json`（protocol_version/packages[name,title,version,origin,descriptors[]]，实测头）**有一半字段同名**（name/version/protocol_version/package list），但语义不同：前者是分发制品元数据，后者是运行时 registry。
- 冲突：没有“wheel 安装后如何生成/合并 builtin_packages”的规则；也没有“descriptor 列表的内容摘要”，所以无法证明“装上的包与 wheel 里的一致”。
- 判定：**missing**（协议），实现 partial（wheel 有 RECORD 可校验成员，但 registry 侧无对照）。
- 建议：`LIBRARY-WHEEL-v1` 定义 `descriptor_digest`（对 descriptors 列表做 JCS 摘要），安装器写入 registry 时保留该摘要；registry 条目增加 `source: {wheel_name, wheel_version, descriptor_digest}`。

### C8 版本轴互不认账

- 证据：SDK `protocol_version=4`（`OPERATOR-SDK-v4.md:49-52`）；库 `3.0.0`（`library/release.json`）；胶囊 `capsule-manifest/1`；图 `schema_version ∈ {2,3}`；计划 `asset-plan/1`；wheel `format_version` + `protocol_version`；回执行 `v:1`；remote `protocol_major`；slot `slot_abi:int`。
- 冲突：没有任何一处声明“这些轴之间的兼容关系”，安装器/胶囊/远端各自比较各自的主版本（`REMOTE:125-129` 只比较 slot_abi/capsule_schema/remote_protocol 主版本）。
- 判定：**协议缺失**（兼容矩阵）。
- 建议：一份 `PROTOCOL-COMPATIBILITY` 表（或各协议 `compatibility` 段）声明：SDK 4 ↔ slot_abi 1 ↔ capsule 1 ↔ remote 1 ↔ 库 3.x，以及“库 3.x 只接受 SDK 4”。

### C9 图 schema 双轨

- 证据：`Graph.schema_version: Literal[2,3]`（`graph_models.py:104`）vs 胶囊 `graph_check` 读 `payload.graph.schema` 字符串（`service.py:800`）；`GraphNode.kind` 仍含 `route`/`script`（:59），而产品模型已移除 route 节点（`PRODUCT-FLOW:379`）；保存工作流 id 前缀仍是 `route_`（:125）。
- 冲突：图协议若叫 `GRAPH-v1`，与现有整数 2/3 形成第三个轴；不处理就会“协议 v1、文件 v2、语义 v3”。§8-D1 裁决接受三轴并存，但要求 `GRAPH-v1` 写明映射表。
- 判定：**missing**；命名已由 §8-D1 定（`GRAPH-v1` 家族名），缺的是文档本身。
- 建议：见 §8-D1（`operon.graph/1` + 三轴映射表）。

### C10 回执传输：push 还是 pull（协议内部冲突）

- 证据：`RECEIPT-STATE-v1.md:100-107` 明确 “never pushes and never calls back”，owner 用 `GET /api/v1/receipts/{run_id}?since_seq=`；`REMOTE-CAPSULE-v1.md:145-152` §10 却写 `receipt_delta` “is pushed by the executor after each acknowledged batch”；`APPROVAL-2.5.json` D25 也是 pull。
- 冲突：两份冻结协议直接矛盾；任何远端实现都会二选一，另一份即成废纸。
- 判定：**协议内部冲突，必须裁定**（不是“实现没做”）。
- 建议：以 RECEIPT + D25 为准（pull），修订 REMOTE §10；同时在 REMOTE 定义 owner 侧拉取端点与 `origin` 过滤（现在只在 RECEIPT 有）。

### C11 回执可读性 vs owner 消费

- 证据：`RECEIPT:41-46` “回执只由 executor 树读”，但同一节又说 owner 消费签名流并验签；CF-24 还要求“executor-only 可读 + owner 用签名 delta 过滤 origin”。
- 冲突：“物理上只有 executor 能读”与“owner 收到 delta 后能验签”靠什么传输语义成立？如果 delta 是 executor 主动拉给 owner，就和 C10 矛盾；如果是 owner 连到 executor 读文件，又违反“只由 executor 树读”。
- 判定：**表述需要澄清**（partial）：物理可读性 vs 传输语义混写在一句里。
- 建议：改写为“events.log 只由 executor 写；owner 只能通过签名 delta 获得行，禁止直接读文件”。

### C12 环境锁没有协议

- 证据：胶囊 manifest 有 `environment_lock_sha256`（`CAPSULE:97-105`），`operon/assets/lock.py` 存在，`environment.lock.json` 在 plan tree 里（`CAPSULE:10-19`），但**没有任何协议定义它的字段**；`ASSET-MANIFEST-v1` 只定义“资产条目”，不定义“环境”。
- 冲突：依赖自动就绪（§5 S4）的判据全部落在环境锁上，而它无 schema。
- 判定：**protocol missing**（被 ASSET-PLAN/环境协议的空档连带）。
- 建议：要么并入 `ASSET-PLAN-v1`（作为 `kind:"dependency-set"` 的派生视图），要么单开 `ENVIRONMENT-LOCK-v1`；推荐前者。

---

## 4. 完备性缺口

### 4.1 协议缺失（MUST，需要新协议或新 freeze 版本）

| # | 缺口 | 为什么 MUST | 建议载体 | 建议字段/错误码 |
| --- | --- | --- | --- | --- |
| G1 | 图协议（身份、版本、绑定、step 稳定性） | 图是用户唯一心智模型，也是胶囊/回执/示例的公共输入；当前三个 `graph.json` 生产者互不认账（C1/C9） | `GRAPH-v1`（家族名；文档内必含 format/协议/schema 三轴映射表） | `graph_schema`、`nodes[].binding{provider,operator,version}`、`step_id` 稳定规则、`ui` 字段排除清单、`graph_schema_unsupported`、`graph_binding_required`、`graph_sha256_mismatch` |
| G2 | 资产计划协议（scope/origin/plan_id/多源/就绪四态） | 唯一入站控制面（`PATCH:12-33`），`plan_id`/`created_at` 已有，缺 `origin`/`scope` 与多源/四态；实现路径与设计不一致 | `ASSET-PLAN-v1` | `plan_id`、`created_at`、`origin{kind,name,ref}`、`sources[]{type,url,commit,mode}`、`readiness`、`plan_missing`/`plan_entry_mismatch`/`plan_stale`/`plan_ready` |
| G3 | 算子/Reader 目录协议 | 两个裸数组 + 一份 5.8MB 重复清单，第三方无法复现（C6） | `OPERATOR-CATALOG-v1` | `schema`、`catalog_version`、`generated_by`、`entries[]{id,kind,version,doc,platforms,extensions,digest}`、`catalog_digest` |
| G4 | 库 wheel 制品协议 | 实现已完整（`operon.library.wheel/1` + RECORD + operon-library.json），但无冻结字段与兼容声明（C5/C7） | `LIBRARY-WHEEL-v1` | `format`、`format_version`、`scope`、`library_sha256`、`descriptor_digest`、`required_sdk_tree_sha256`、`min_slot_abi`、`library_wheel_invalid`/`..._unsupported` |
| G5 | 回执传输裁定 | 两份冻结协议矛盾（C10），不裁定无法实现远端 | 修订 `REMOTE-CAPSULE-v1`（新 freeze 版本） | 删 push 表述；owner 端点 `GET /receipts/{run_id}?since_seq`；`origin` 过滤规则 |
| G6 | 胶囊 plan/run tree 布局收敛 | `inputs.json` 未定义、`run.json` 无协议、`steps.json`/`slots.json` 越界（C4/C7/§2.3.7） | `CAPSULE-MANIFEST-v2`（或勘误） | 明确 `inputs/**` 与 `inputs.json` 二选一；`run.json` 移到 run tree 并定义 schema |
| G7 | 示例图入口协议 | 没有对象就没有“从 0 到能跑”的路径（S1/S2 的入口） | `GRAPH-v1` profile + `ASSET-PLAN-v1` origin.kind=example | `example.json{schema,key,graph,parameters,asset_plan,copy_semantics}` |
| G8 | 兼容矩阵 | 8 条版本轴互不认账（C8） | `PROTOCOL-COMPATIBILITY`（或各协议 compatibility 段） | SDK4↔slot1↔capsule1↔remote1↔library3.x |
| G9 | 环境锁 | 依赖就绪与环境复现的判据无 schema（C12） | 并入 `ASSET-PLAN-v1` | `environment.lock{schema,platform,interpreter_sha256,dependencies[],resources[]}` |
| G10 | 图→manifest 编译契约 | `step_id` 是回执/resume 的主键，但由谁生成、是否稳定没有写（`CAPSULE:97-105`；`RECEIPT:127-134`） | `GRAPH-v1` + `CAPSULE` 勘误 | `step_id = f(node_id, occurrence)`；重排/改参数后 step_id 变化规则 |

### 4.2 实现缺失（MUST，代码与测试）

| # | 缺口 | 证据 | 影响 |
| --- | --- | --- | --- |
| I1 | slot 运行时不存在 | `operon/slots/` 缺失；`slot_main`/`step_worker` 无实现；`needs_slot` 无产点 | SLOT-ABI 全协议不可执行；胶囊“带走复现”在无 slot 的树上必失败 |
| I2 | 远端执行器不存在 | `pool_gateway.py` 缺失（`PRODUCT-FLOW:271`）；`remote/server.py` 无 capsule accept/transfer 路由 | REMOTE-CAPSULE 全部场景不可用（S5） |
| I3 | 胶囊未接生产运行链路 | `stage_capsule` 无生产调用方（`PATCH:U103`）；`service.run` 需注入 runner | 胶囊只能建、不能跑；“带走复现”断在最后一米 |
| I4 | 回执写入端缺失/验链域错 | `receipt.py:107-121` per-origin 链头；无 writer 产生 run_started/步行 | 审计追溯只能在测试里成立（S6） |
| I5 | 图绑定校验 fail-open | `service.py:822-829` 缺模块时 `ok:true, skipped:true`；`_binding_module` 静默吞异常（:733-745） | 声明了绑定的胶囊可以“跳过校验”通过，与“fail closed”原则相反 |
| I6 | 算子资产声明全空 | 1079/1079 `required_assets: []`；0 个非空（§7） | 依赖自动就绪无输入，S4 不可能成立 |
| I7 | 示例图未生成 | `examples/*/graph.json` 0 个；79 条 route 无展开构建步骤 | 新用户入口不存在（S1/S2） |
| I8 | `inputs.json` 与协议不一致 | `build.py:121` 写 `inputs.json`；`CAPSULE:10-19` 无此文件 | 胶囊 plan tree 与协议不兼容，第三方实现会拒 |
| I9 | 库安装绕过计划 | `library_install.py:1034` 消费 `environments.json`（`REPORT-GAP-MATRIX` §5） | S3 即使有 wheel 协议，安装链也不按计划走 |

### 4.3 MUST 缺口 Top 10（按风险排序）

1. **G1 图协议缺失**（连带 C1/C9，阻塞 S1/S2/S6 的“step 身份”）。
2. **I5 绑定校验 fail-open**（安全性质，已实现但等于没校验）。
3. **G5 回执 push/pull 矛盾**（两份冻结协议冲突，远端实现无法开工）。
4. **G2 资产计划未冻结**（唯一入站面，schema 缺 4 字段，实现路径与设计不一致）。
5. **I1 slot 运行时缺失**（SLOT-ABI 全部字段悬空，胶囊在异机不可跑）。
6. **G4 库 wheel 无协议**（实现齐全但字段/兼容未冻结，S3 无法验收）。
7. **G3 目录/索引无协议**（第三方与审计不可复现，双索引无权威）。
8. **I4 回执写入端缺失 + 链域错**（S6 只能测试态成立）。
9. **G6 胶囊布局/`run.json` 越界**（`inputs.json` 破坏协议兼容；`run.json` 无归属）。
10. **I6 算子资产声明全空**（协议要求的声明层空转，S4 无输入）。

---

## 5. 核心功能判定（6 场景）

判定口径：**协议足够**＝该场景需要的对象/字段/规则在冻结协议里有名字；**实现状态**＝本轮读代码能看到的生产路径（不是测试、不是设计）；两者分开写，结论不写“应该可以”。

| # | 场景 | 协议是否足够 | 当前实现状态 | 判定依据 |
| --- | --- | --- | --- | --- |
| S1 | 单机运行一张图 | **不足**：图无协议（身份/step_id/绑定），环境锁无 schema；SDK/参数/执行有协议 | **部分可用**：画布→`graph_compiler`→engine 的路径存在（`documents.py`、`graph_compiler.py`），但胶囊/示例入口未接 | 图能跑是因为“实现自己一致”，不是协议保证；换实现/换版本无据可依 |
| S2 | 带走复现（胶囊） | **不足**：CAPSULE 覆盖 plan tree/五摘要/identity，但缺 `inputs.json` 规则、`run.json` 归属、`library_sha256`（C4/C7），且 `capsule_id` 前缀曾计划 `cap1_`（D45），已裁决不采纳（冻结协议 `sbx1_` 优先） | **部分可用**：build/open/export/import/accept/reject + HTTP 路由都在（`capsule_api.py:92-168`），`run` 需注入 runner（`service.py:1733`） | 能建包、能检查、不能独立证明“这份包可复现”，也不含库身份 |
| S3 | 库分发安装（whl） | **不足**：`LIBRARY-WHEEL-v1` 缺失；wheel 元数据未冻结；无 SDK/slot 兼容声明（C5/C7） | **部分可用**：`operon/library_wheel.py` 能构建/校验 PEP 427 wheel（含 RECORD/`operon-library.json`），但安装侧走 `environments.json` 而非计划 | 制品能造，契约不能签；安装不可审计 |
| S4 | 依赖自动就绪 | **不足**：ASSET-MANIFEST 有资产条目，但计划协议缺 scope/origin/sources/就绪四态；环境锁无 schema（C3/C12） | **不可用**：1079 份算子计划 `required_assets` 全空（0 非空），库级计划有 `plan_id`/`created_at`（20 条条目、1079 个算子映射）但无 `origin`/`scope`；`prepare_plan`/`install` 存在但无输入 | “第一次运行才发现要下几十 GB”的根因未解（引用 `PRODUCT-FLOW:21`，未复算其 GB 数） |
| S5 | 远端提交 | **不足**：REMOTE 覆盖 accept/token/传输/解压，但与 RECEIPT 的 push/pull 冲突（C10），且无 task/tree 协议 | **不可用**：无 `pool_gateway.py`、无 capsule accept 路由、无 slot | 协议自相矛盾 + 无执行器，双缺 |
| S6 | 审计追溯（回执） | **部分足够**：RECEIPT 有状态表/链/锚点/租约/resume/错误码；缺 `capsule_id` 行内字段与 run.json 关联（C4） | **部分可用**：`receipt.py` 能验链（但有 per-origin 域错），`control_api.py` 有 `/receipts/delta`、`/receipts/{run_id}`；无 writer、无导出/交换入口 | 本机测试态可验；生产态缺写入与交换 |

一句话：**6 个场景里 0 个“协议足够 + 实现完整”，1 个（S1）实现可用但协议不足，4 个（S2/S3/S4/S6）协议与实现各缺一半，1 个（S5）双缺。**

---

## 6. 结论与决策点（需要 owner 签字）

### D1 图协议的名字与版本轴

> **owner 裁决（§8-D1）**：维持 `GRAPH-v1` 家族名，图格式字符串固定 `operon.graph/1`，`schema_version:3` 为语义版本，文内给三轴映射表；**不采用**本节选项 B 的 `GRAPH-v3`。以下保留为分析记录。

- 选项 A：叫 `GRAPH-v1`，图内保留 `schema_version: 3`，协议版本与文件版本**分轴**。
- 选项 B（推荐）：叫 `GRAPH-v3`，协议名直接对齐整数 `schema_version`，`2` 降为 legacy；胶囊 manifest 的 `graph_schema` 从自由字符串改为 `3`。
- 理由：现有实现已经在写 `Literal[2,3]`（`graph_models.py:104`），再引入字符串 `v1` 会出现“协议 v1 / 文件 v2 / 语义 v3”的三轴（C9）；B 只留一个轴，迁移成本最低。若选 A，必须在协议里写死 `protocol_revision ↔ schema_version` 映射表，否则审计无法判断“这份图能不能被这个版本打开”。

### D2 算子唯一性与版本语义的作用域

> **owner 裁决（§8-D2）**：唯一性作用域 = `(library, version)` 内的算子 id；算子无独立版本；身份 = `library + version + id`。以下保留为分析记录。

- 选项 A：全局唯一 `id`，`version` 是 semver，可并存多版本（会破坏现有目录布局：一个 `<module>.py` 只能放一个版本）。
- 选项 B（推荐）：**`provider + id` 内唯一，`version` 只是人类标签，身份用内容摘要**（与 `APPROVAL-2.5.json` D22 一致）；目录不允许同 id 多版本并存，同 id 新内容=新摘要、新包。
- 理由：D22 已定“包是唯一命名 provider + 内容摘要代数、无语义版本”，但算子 descriptor 仍写 `version: '1.0.0'` 且索引按 id 去重（`operator_index.json`），两者未对齐；若选 A，要改目录布局、索引主键、wheel 分发名（`library_wheel.py:168-200`）与胶囊步骤 pin，代价最大。建议在 `OPERATOR-CATALOG-v1` 冻结时一并定“主键=provider+id，version=label，digest=identity”。

### D3 示例图是否独立协议

> **owner 裁决（§8-D3）**：不单开协议；示例图 = `operon.graph/1` 的 `profile:"example"` + `ASSET-PLAN-v1` 的 `origin.kind:"example"` + instantiate 语义。

- 选项 A：单开 `EXAMPLE-v1`（新对象、新身份、新目录）。
- 选项 B（推荐）：不单开协议；示例图 = `operon.graph/1` 的 `profile:"example"`（`graph.json` + `example.json`）+ `ASSET-PLAN-v1` 的 `origin.kind:"example"`，复制语义写进 `GRAPH` 的 “instantiate” 操作。
- 理由：产品已明确“示例图不是对象”（`PRODUCT-FLOW:20,67`），单开协议等于把第五级对象请回来；但必须有“构建期生成 + 只读 + 复制 + 计划并集”四条规则，否则“点开即跑”不成立（I7）。

### D4 胶囊 plan tree 布局与 `run.json` 归属

- 选项 A：保留实现现状（`inputs.json` 清单 + `runs/<run_id>/run.json` 在胶囊内），修订 `CAPSULE-MANIFEST-v1`。
- 选项 B（推荐）：**按冻结协议收敛**——`inputs/**` 目录（删除 `inputs.json` 或降级为可选派生视图），`run.json` 移出 plan tree、并入 run tree，并在 `RECEIPT` 的 `run_started` 行加显式 `capsule_id`。
- 理由：协议已冻结“plan tree 只含 inputs/**”（`CAPSULE:10-19`），实现加了协议外文件（`build.py:121`），第三方实现会拒；`run.json` 不签、不入链，放在胶囊里既不能证明也不能审计（C4）。选 A 需要新 freeze 版本并说明兼容性，选 B 只改实现。

### D5 回执传输与远端语义

- 选项 A：保留 REMOTE §10 的 push（executor 主动推 `receipt_delta`）。
- 选项 B（推荐）：**以 RECEIPT §4.1 + D25 为准（pull）**，删 REMOTE §10 的 push 表述；同时补 owner 侧端点与 `origin` 过滤规则。
- 理由：两份冻结协议冲突（C10），D25 是最近一次 owner 决策；pull 也让“executor 只写不读、owner 只读不写”的边界成立（C11）。

> 签字建议：D1/D2 影响冻结协议命名与索引主键，必须在 `GRAPH-v1`、`OPERATOR-CATALOG-v1` 冻结前定；D3 影响是否新增对象；D4/D5 是勘误与实现收敛，可随下一 freeze 版本一次解决。

---

## 7. 可复算命令

全部在仓库根执行（Windows Git Bash / WSL 均可；UNC 路径下 `grep -r` 可能较慢，命令已尽量限定目录）。

```bash
# 0) 基线与工作树
git rev-parse --short=9 HEAD          # 期望 05ede99d5
git status --porcelain | wc -l        # 本文件写作时 166

# 1) 冻结协议文件清单与哈希
ls -l docs/design/protocols/
sha256sum docs/design/protocols/*.md docs/design/sandbox-capsule.md
python scripts/check_protocol_status.py   # 期望 PASS protocol status 2.5

# 2) 四份未落盘协议的证明（应为 0 文件）
ls docs/design/protocols/ | grep -Ei 'graph|wheel|catalog|asset-plan' || echo "0 files"

# 3) 对象规模
ls library/seed/src/task/step/steps/*.asset-plan.json | wc -l        # 期望 1079
find library/seed/src -name '*.py' | wc -l                          # 期望 1360
ls library/seed/routes | wc -l                                      # 期望 79
find examples -name graph.json | wc -l                              # 期望 0
ls operon/slots 2>/dev/null || echo "operon/slots missing"
ls scripts/build_sdk_slice.py scripts/build_library_index.py        # 期望都存在

# 4) 算子资产声明空转
grep -rl "'required_assets': \[\]" --include=*.py library/seed/src/task/step/steps | wc -l   # 1079
grep -rl "'required_assets': \[[^]]" --include=*.py library/seed/src/task/step/steps | wc -l # 0

# 5) 索引形状（裸数组 vs 带版本）
head -c 400 library/seed/operator_index.json
head -c 200 library/seed/asset-plan.json
head -c 300 library/seed/operon/builtin_packages.json

# 6) 版本轴与图 schema
grep -n "schema_version" operon/planning/graph_models.py
grep -n "payload.get("graph").*schema\|graph_schema" operon/capsule/service.py
cat library/release.json

# 7) 胶囊布局与路由
grep -n "inputs.json\|graph.json\|manifest.json\|run.json" operon/capsule/build.py operon/capsule/service.py
grep -n "@app\.\(get\|post\)" src/web/capsule_api.py

# 8) 动作目录规模
grep -c "Action(id=" operon/action_routes_generated.py     # 期望 242
python -m operon.action_registry --check                    # 平价门

# 9) 矩阵计数（本文 §2.1 表格，逐格单字符 C/P/M/–）
grep '^| O[0-9]' docs/design/PROTOCOL-AUDIT-2026-12-11.md | tr '|' '\n' | sed 's/ //g' | sort | uniq -c
# 期望输出包含：12 C、28 P、17 M、43 个“–”（本轮实测；本轮 awk 因 UNC 代码页对多字节字符报错，故用 grep 管道）
```


## 8. 负责人裁决（lead decisions, 2026-12-11）

本节是 owner 对 §6 五个决策点的最终裁决，**效力高于 §6 的分析与推荐**；§6 原文保留，用于记录“为什么这样定”，不再代表结论。

### 8.1 裁决内容

| 编号 | 裁决 | 与 §6 的关系 |
| --- | --- | --- |
| D1 图协议 | 图格式字符串固定 `operon.graph/1`；`schema_version:3` 表示语义版本；协议文档名 `GRAPH-v1` 是**家族名**，文档内必须给出“协议 v1 ↔ format 1 ↔ schema_version 3”三轴映射表。**不改名 `GRAPH-v3`。** | 取代 §6-D1 选项 B |
| D2 算子唯一性 | 唯一性作用域 = `(library, version)` 内的 operator id；**算子无独立版本**；身份 = `library + version + id` 三元组。 | 取代 §6-D2（provider 维度改为 library 维度） |
| D3 示例图 | 不单开协议：归 `operon.graph/1` 的 `profile:"example"` + `ASSET-PLAN-v1` 的 `origin.kind:"example"` + instantiate 语义。 | 与 §6-D3 一致（名称由 `GRAPH-v3` 改为 `operon.graph/1`） |
| D4 胶囊布局 | 按 frozen `CAPSULE-MANIFEST-v1` 收敛：`inputs/**`；`run.json` 移出 plan tree；`run_started` 行带 `capsule_id`。 | 与 §6-D4 一致 |
| D5 回执传输 | 以 pull 为准（`RECEIPT-STATE-v1` §4.1 + `APPROVAL-2.5.json` D25）；删除 `REMOTE-CAPSULE-v1` §10 的 push 表述；回执链为**单链 ledger**；`withdrawn` 作为加法扩展。 | 与 §6-D5 一致 |

### 8.2 裁决的连带影响

| 受影响条目 | 裁决前的判断 | 裁决后的状态 |
| --- | --- | --- |
| §3-C1（图归胶囊） | 图协议缺失，`graph_schema` 是自由字符串 | 形状由 `operon.graph/1` 定义，`graph_schema` 改记 `operon.graph/1`；胶囊仍只钉字节 |
| §3-C3（计划 scope） | 三套枚举、无权威 | `scope` 不再引入；只保留 `origin.kind`（含 `example`），`route` 为 reserved |
| §3-C9（图 schema 双轨） | 可能形成“协议 v1 / 文件 v2 / 语义 v3” | 三轴并存被接受，映射表写入 `GRAPH-v1` 即闭合；`schema_version:2` 降 legacy |
| §4-G1 | missing | 内容已定、**文档未落**，仍是 missing（变为“只差写文档”） |
| §4-G2 | missing（缺 4 字段） | 收窄为缺 `origin`/`scope` + 多源/四态；仍 missing |
| §4-G4 | missing | D2 给出库/版本/算子身份规则，`LIBRARY-WHEEL-v1` 仍需写；仍 missing |
| §4-G6 | 协议与实现双缺 | 布局按 frozen 收敛 → 协议侧只需在 RECEIPT 加法定义 `capsule-run/1`；降为“实现对齐 + 一次加法修订” |
| §3-C10（push/pull） | 两份冻结协议矛盾 | 裁决为 pull，单链 ledger；REMOTE 需勘误，矛盾在决策层已闭合 |

### 8.3 裁决后 §4/§5 复算

| 条目 | 裁决前判定 | 复算 | 是否变化 |
| --- | --- | --- | --- |
| G1 图协议 | missing | missing（待落 `GRAPH-v1`；三轴表已定） | 否 |
| G2 资产计划 | missing（缺 4 字段） | missing（缺 `origin`/`scope`；`plan_id`/`created_at` 已有） | 否（表述收窄） |
| G4 库 wheel | missing | missing（身份规则已由 D2 给出） | 否 |
| G6 胶囊布局 | 协议+实现双缺 | 实现对齐 + RECEIPT 加法（`capsule_id`、`capsule-run/1`） | 降级，但不构成“协议足够” |
| S1 单机运行 | 协议不足 | 协议不足（图协议文档未落） | 否 |
| S2 带走复现 | 协议不足 | 协议不足（库身份规则已定、未入协议正文） | 否 |
| S3 库分发安装 | 协议不足 | 协议不足（wheel 文档未落；D2 只解决作用域） | 否 |
| S4 依赖自动就绪 | 协议不足、实现不可用 | 同左（`required_assets` 仍 1079 份全空） | 否 |
| S5 远端提交 | 协议不足、实现不可用 | 同左（REMOTE 需勘误，实现仍缺） | 否 |
| S6 审计追溯 | 协议部分足够、实现部分可用 | 同左（pull/单链已裁决，实现仍 per-origin 且无 writer） | 否 |

**复算结论：6 个场景判定 0 变化；§4 表中 1 行降级（G6）、2 行表述收窄（G2、S4 证据），其余不变。裁决不改变任何场景的“足够/不足”结论，只把“缺什么”写死。**

### 8.4 与 operator 库 / 协议冻结表的对照

冻结表 = `freeze.json` 的 6 个哈希键（5 份协议 + `design`）；`OPERATOR-SDK-v4` 是独立 revision，不在 `freeze.json` 哈希集内（它随 library 3.0.0 冻结，改它等于发 SDK 新 revision）。

| 决策 | 需改 frozen 2.5 文档？ | 需改 SDK / 新建协议？ | 只是实现对齐 | 具体动作 |
| --- | --- | --- | --- | --- |
| D1 | **否**（`CAPSULE-MANIFEST-v1` 只钉 `graph_sha256`；仅当要把 `graph_schema` 写进 manifest 才需 2.6 勘误） | 新建 `GRAPH-v1`（家族名 + 三轴表） | 是 | `service.graph_check` 改读 `operon.graph/1` + `schema_version:3`；`graph_models.py:104` 保留 3、2 降 legacy |
| D2 | **否**（step pin 用摘要，不依赖算子版本） | `OPERATOR-SDK-v4` → 新 revision（`version` 语义 = 库版本；id 作用域 = `(library,version)`）；新建 `OPERATOR-CATALOG-v1` | 是 | registry 主键/绑定三元组；`library_wheel.py` 分发名与元数据；索引条目加 `library`+`version` |
| D3 | **否** | `GRAPH-v1` 增 `profile`；新建 `ASSET-PLAN-v1`（`origin.kind:"example"`） | 是 | 构建期生成 `examples/<key>/{graph.json,example.json,asset-plan.json}`（I7） |
| D4 | **部分**：`CAPSULE-MANIFEST-v1` 不改（`runs/**` 已在 run tree 可变区）；`RECEIPT-STATE-v1` 加法（`run_started.capsule_id`、`capsule-run/1`）→ 需要 2.6 | 无新协议 | 是 | `build.py:121` 去 `inputs.json`；`service.py:14,183` 的 `run.json` 归 run tree 并给 schema；receipt writer 写 `capsule_id` |
| D5 | **是**：`REMOTE-CAPSULE-v1` 删 §10 push；`RECEIPT-STATE-v1` 增 `withdrawn` → 同一次 2.6 | 无新协议 | 是 | `receipt.py:107-121` 改单链（去 per-origin 键）；owner 侧 pull + `origin` 过滤；删 callback 表述 |

**一句话**：D1/D3 是“新协议 + 实现对齐”，不动 frozen 2.5；D2 是“SDK 新 revision + 新目录协议 + 实现”，也不动 2.5；**D4/D5 必须动 frozen 文档（一次 2.6 加法 freeze：RECEIPT 两处 + REMOTE 一处）**。

---

## 9. 修订记录（本版）

| 修订 | 位置 | 内容 |
| --- | --- | --- |
| R1 | §1.1 O6 行、§1.2 O6 段、§3-C3、§4.1 G2、§5 S4 | 事实纠正：库级 `asset-plan.json` **有** `plan_id`（`0387accd…c1fc`）/`created_at`，缺的是 `origin`/`scope`；20 条条目对应 1079 个算子映射 |
| R2 | §6 D1/D2/D3 | 加 owner 裁决注记，指向 §8 |
| R3 | §8 | 新增五条裁决、连带影响、§4/§5 复算、与冻结表对照 |
| R4 | §9 | 本修订记录 |

---

## 附录 A：与既有文档的差异（旧结论已被工作树推翻的部分）

| 旧结论 | 出处 | 本轮观察 | 结论 |
| --- | --- | --- | --- |
| “没有 `/api/v1/capsules`、无 capsule delete” | `REPORT-GAP-MATRIX` R11 | `src/web/capsule_api.py:92-168` 有 list/create/import/get/open/asset-plan/export/archive/accept/reject；`api.py:82-85` 还挂了 remote capsule | R11 已过期（删除接口仍未见到，需另行确认） |
| “没有 `POST /api/v1/runs`，胶囊运行无入口” | `REPORT-GAP-MATRIX` R14、`PATCH:U104` | `service.run`（`service.py:1733`）与 `capsule_api` 的 run 路由存在，但需注入 runner；`run.json` 由 service 写（:14） | 部分过期：入口有了，执行器仍缺 |
| “`run.json` 缺失” | `REPORT-GAP-MATRIX` R9 | `build.py` 不写，但 `service.py:14,183` 写 `runs/<run_id>/run.json`（`capsule-run/1`） | 断言过宽：build 缺、service 有、协议无 |
| “无 `scripts/gen_doc_facts.py`、无 generated/counts.md” | `REPORT-GAP-MATRIX` R43 | 脚本存在（§7 第 3 项实测） | 已过期 |
| “wheel 只有 `.operon-library.zip` 信封、无格式名/无字段契约” | `PRODUCT-FLOW:444` | `library_wheel.py:1-24,59,818-830` 有 `operon.library.wheel/1`、RECORD、`operon-library.json` 字段 | 部分过期：格式有，协议无 |
| “工具索引无协议” | `PRODUCT-FLOW:443` | 仍然成立：两个裸数组 + 5.8MB `builtin_packages.json` | 维持 |
| “示例图 0 份计划、0 个 graph.json” | `PRODUCT-FLOW:71` | 实测 `examples/*/graph.json` = 0 | 维持 |
| “1079 份计划全空、`required_assets` 非空者 0” | `PRODUCT-FLOW:21` | 实测 1079 份 `required_assets: []`、0 非空 | 维持（本轮复算） |

## 附录 B：证据索引（按文件）

- `docs/design/protocols/PROTOCOL-STATUS.md:3-5,9,18-24,26-27`
- `docs/design/protocols/CAPSULE-MANIFEST-v1.md:10-19,23-29,31,33-35,39-45,50-61,63-77,79-93,97-105,116-122`
- `docs/design/protocols/RECEIPT-STATE-v1.md:7-18,23-32,34-39,41-46,50-63,65-78,80-82,86-96,100-107,111-123,127-134,138-141,145-151`
- `docs/design/protocols/REMOTE-CAPSULE-v1.md:7-15,19-28,30-39,47-53,61-66,70-89,92-101,104-108,111-115,118-122,125-129,132-136,145-152`
- `docs/design/protocols/SLOT-ABI-v1.md:7-16,18-20,24-29,33-41,48-53,56-68,80-82,86-90`
- `docs/design/protocols/ASSET-MANIFEST-v1.md:9-12,17-24,29-33,35-38,40-57,59-68,71-77,80-85,89-91`（:40 与 :59 章号重复）
- `docs/design/protocols/OPERATOR-SDK-v4.md:3-11,15-22,26-31,35-45,49-52`
- `operon/planning/graph_models.py:57-73,103-114,117-131,159-183`
- `operon/capsule/build.py:21-25,40-72,74-80,93,121,123,177,183-190`
- `operon/capsule/service.py:1-24,86-92,100,733-745,757-772,774-784,787-813,817-880,1173-1240,1252-1340,1733`
- `operon/library_wheel.py:1-24,59,62,68,637-660,818-830,1073-1130`
- `src/web/capsule_api.py:41-46,92-168`；`src/web/api.py:82-85`
- `library/seed/asset-plan.json`（实测头）；`library/seed/operator_index.json`（裸数组）；`library/seed/reader_index.json`（裸数组）；`library/seed/operon/builtin_packages.json`（protocol_version 4）；`library/release.json`（3.0.0）
- `docs/design/PRODUCT-FLOW-2026-12-11.md:20,59-63,67-71,269-279,368-381,441-444,488-490`
- `docs/patches/PATCH-ASSET-PLAN-2026-12-11.md:3-8,12-33,47-54,56-84,86-91,93-117,147-162,178-190,194-257`
- `docs/design/REPORT-GAP-MATRIX-2026-12-11.md`（R08/R09/R11/R14/R15/R16/R31/R36/R39/R43）
- `docs/design/ACTION-CATALOG-2026-12-11.md:1-40`；`operon/action_registry.py:6-16,612-622`
