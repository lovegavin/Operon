# PRODUCT-FLOW-2026-12-11 — 极简产品流程、可见性分层与协议缺口核验

| 项 | 值 |
| --- | --- |
| 文档类型 | 产品方案 / 架构方案 / 协议核验（设计文档，不含业务代码改动） |
| 日期 | 2026-12-11 |
| 事实口径 | 仓库 HEAD `05ede99d5`；工作树另有 **47 项未提交改动**（含新增 `operon/assets/inject.py`、`operon/assets/install.py`，修改 `plan.py`/`store.py`），非本次产生；本文数字按该工作树统计 |
| 目标读者 | 产品、交互、应用层开发、发布/运维；协议部分给协议维护者 |
| 约束 | 只写文档：不改业务代码、不 commit、不 push、不写 `C:`；文档落 `docs/design/` |
| 写作原则 | 结论只写已核对的事实；没核验的标「未核验」，不夸大 |

本文件回答四个问题：**用户为什么只需要点一次「运行」**、**哪些东西必须藏起来、藏起来后失败时怎么说人话**、**每条端到端流程长什么样（含远端）**、**协议到底缺什么**。

---

## 0. 一页结论

1. **一次点击 = 一个动作**：用户只做「选图/模板 → 填必需参数 → 点运行」。其余（环境、资产、锁、回执、通道、胶囊内部、树）全部由系统承担；用户可见的按钮在画布页**默认只有 3 个**：`运行`、`状态`、`更多`。
2. **可见/不可见的判据不是"技术含量"，而是"用户能否改变结果"**：能改变 → 必须可见（并说明为什么）；不能改变 → 隐藏，但失败时必须给一句话 + 一个「详情」入口。共 14 个隐藏项，见 §4.2。
3. **对象五级 + 一个入口**：算子（原子）→ 图（用户编排）→ 胶囊（发布包）→ 任务 → 回执（证据）；**示例图**不是对象，是"预置整图"入口（graph + parameters + asset-plan + 可选输入），打开即复制成普通图，见 §2。路线（route）本轮从产品模型移除，迁移见 §8。
4. **资产索引协议覆盖"三形态"，但实际数据是空的**：`ASSET-MANIFEST-v1` + 代码同时支持单算子 / 库根 / 并集三种 plan，协议与实现都在；但 1079 个算子的计划条目为 **0**、descriptor 的 `required_assets` 非空者为 **0**，而代码里**有 61 个算子文本引用了 19 个目录资源**（如 `proteinmpnn` 28 个、`vina` 7 个）——声明层与事实层脱节，见 §A.2/§A.3。
5. **回执协议覆盖失败，不覆盖撤回**；**工具索引（tool index）没有协议**；**整库/单算子 wheel 需要 `LIBRARY-WHEEL-v1`**（草案字段见 §A.5）。
6. **三条风险**：声明缺口导致"第一次运行才发现要下几十 GB"、索引/报告无版本导致第三方与审计不可复现、远端流程文档已承诺但网关 0 实现。

---

## 1. 设计原则：把"一次点击"定义清楚

### 1.1 三条产品原则

| 编号 | 原则 | 落地判定 |
| --- | --- | --- |
| P1 | **一个主动作** | 每个页面只有 1 个主按钮；画布页主按钮恒为 `运行`，其余进 `状态`/`更多` |
| P2 | **不可改变即隐藏** | 用户看/改它不会改变结果 → 隐藏；会改变 → 可见且必须解释"为什么需要你" |
| P3 | **失败说人话** | 隐藏项失败 → 一句中文 + 一个动作按钮 + 一个「详情」入口；绝不把栈、路径、锁文件名抛给用户 |

### 1.2 "默认只显示 3 个按钮"规则

画布页顶部（运行态）只保留：

1. `运行`（主按钮，唯一强调色）；
2. `状态`（打开运行面板，含进行中/历史/失败数）；
3. `更多`（下拉：检查、执行计划、流程记录、算子库、Agent、执行位置）。

判定新按钮能不能上顶栏的四问：**用户每天用吗？点了能改变结果吗？失败时用户需要自己处理吗？有替代入口吗？** 任一为否 → 进 `更多` 或运行面板。

### 1.3 商业产品检验（可验收）

- 新用户从「安装完成」到「看到第一个结果」≤ **90 秒**（不含数据下载，下载只显示"准备中 n/m + 一个按钮"）。
- 首次运行前用户**不需要**理解：资产、胶囊、树、通道、回执、签名。
- 任何失败，用户界面文字 ≤ 2 行、不含英文异常名、必带一个可点动作。

---

## 2. 对象模型（五级对象 + 示例图入口）

| 层级 | 对象 | 定义 | 载体 / 关键字段 | 谁创建 | 用户可见 |
| --- | --- | --- | --- | --- | --- |
| L1 原子 | **算子** operator | 单步计算，协议 `operator-sdk/4`：`<id>@<version>.py`（`class XStep(Step)` + `OperatorSpec`）、`.parameters.json`、`.md`（描述）、`.asset-plan.json` | `library/seed/src/task/step/steps/` | 开发者 | 仅在算子库/参数里出现，不单独作为"对象" |
| L2 编排 | **图** graph | 用户当前编排：节点 `kind: "operator"` + 边 + 工作流参数 + revision（编辑用 revision 校验） | 工作流 JSON；`operon/planning/graph_models.py` | 用户 | 可见（画布） |
| L3 发布包 | **胶囊** capsule | 图 + 参数 + 资产计划 + 输入资产的发布包，协议 `capsule-manifest/1`：`library_sha256`、`entrypoints{validate,run}`、端口目录 `<operator_id>@<version>` | 胶囊目录 + 清单；`docs/design/protocols/CAPSULE-MANIFEST-v1.md` | 开发者/管理员（或"打包"按钮） | 隐藏（用户只看到"发布包/版本"） |
| 派生工件 | **资产计划** asset plan | 一份"要哪些文件、从哪来、多大、什么摘要"的清单；scope = 算子级 / 示例图级 / 库根 / 并集；路径 `<store>/asset-plans/<origin>-<id>.json` | `operon/assets/plan.py`（`ASSET_PLAN_DIR="asset-plans"` :41，`publish_plan` :982，`build_library_plan` :468，`ORIGIN_KINDS` :50） | 构建/发布时 | 隐藏（只暴露"就绪/缺几个"） |
| 派生工件 | **回执** receipt | 一次运行的证据：`receipt_id`、`capsule_digest`、`library_sha256`、`input_assets`、`state{status,reason}`、`effects`、`local_estimates_floor_seq` | `docs/design/protocols/RECEIPT-STATE-v1.md` | 运行/发布时 | 隐藏（"已归档"） |
| 运行实例 | **任务** job / run / dispatch | 一次执行：`job_id`、状态机、结果清单；远端场景由 `dispatch_id` 关联到树上的 `runs/<dispatch_id>/<run_id>/` | `operon/tasks`、`operon/jobs`、`pool` | 系统 | 可见（状态/结果） |
| 执行宿主 | **树** tree | 真正跑计算的机器（本机或服务器上的一个安装根） | `pool/`、`operon/pool_broker.py` | 管理员 | 隐藏（只在"执行位置"里以名字出现） |

**每节点绑定（L2）**：图里每个 `kind:"operator"` 节点必须显式携带 `library`（库名）+ `library_version`（库版本）+ `operator`（算子名），算子本身没有独立版本；协议见 `docs/design/protocols/GRAPH-v1.md`（`operon.graph/1`），实现说明见 `docs/design/GRAPH-BINDING-2026-12-11.md`。旧图读取时自动回填唯一可解析的绑定（不回写文件），保存/运行前仍缺字段则 422 `graph_binding_required`。

**示例图（entry，不是对象）**：预置整图示例，内容结构与胶囊同构——`graph`（一批已连好的算子节点 + 端口）+ `parameters`（默认值）+ `asset-plan`（该图的资产并集）+ 可选输入样例。它是**只读模板**：用户点开 = 复制成一张普通图，之后与自绘图完全一致（同样的参数、运行、导出）。与胶囊的区别：示例图随 Studio 预置、只读、不签名，用于"从 0 到能跑"；胶囊可分发、带签名/摘要，用于交付与审计。远端（树/网关）不需要示例图。

**关键关系（一句话）**：图是"用户编辑的那张图"，示例图是"图的一份预置只读副本"（打开即复制），胶囊是"图 + 参数 + 计划 + 输入"的冻结包，任务是"图/胶囊的一次执行"，回执是"这次执行的证据"。路线（route）本轮从产品模型移除，79 条路线在构建期展开为整图示例，见 §8。

**示例图级资产计划 = 展开后内部算子资产计划的并集**——构建期生成，随示例图存放（`examples/<key>/asset-plan.json`，`scope: "example"`）。**当前没有生成**：`library/seed/routes/**` 下 `*asset-plan*` 文件 **0**、`resources.json` **0**（§A.3）。这是"示例图点开即可运行"能否成立的前提，补法见 §8 与 §A.3 类 3。

### 2.1 计划 / 指令 / 回应 / 回执：四种对象的边界

| 对象 | 存活期 | 谁产生 | 谁消费 | 关键规则 |
| --- | --- | --- | --- | --- |
| **计划** plan | 长期，多版本并存 | 树（网关只记录） | 网关校验、指令引用 | 身份 `<tree_fp>/<scope>/<sha[:16]>`；scope ∈ `asset`/`capsule-init`/`capsule-run`；同 (tree, scope) 按 sha 存多版，`latest` 是最新指针；可钉 sha；有 TTL，过期即 `plan_stale` |
| **指令** instruction | 一次性 | 客户端 / 网关 | 网关 | ≤ 4 KiB，引用 `plan_id` + 可选 `plan_sha256`；`idempotency_key` 24 小时内回放同一回应 |
| **回应** response | 一次性 | 网关（执行侧回传） | 调用方 | 同步 JSON：`status` + `result_ref` + `error`；**不是回执**，不进 `runs/` |
| **回执** receipt | 长期 | 执行树 | owner 只读拉取 | 只在执行侧产生：`runs/<run_id>/receipt.json`（RECEIPT-STATE-v1）；客户端不得自造 |

四条不变量（协议层强制，见 `docs/design/protocols/PLAN-PUBLISH-v1.zh.md` 与 `INSTRUCTION-v1.zh.md`）：

1. **协议必须对称**：计划与指令都只面向“某个网关”，默认 `gateway: current`（网关解析为本根）；
   没有 `target=self`、`remote_*` 动词或“本地/远端”两套 API。网关内部再决定落到本根树还是对等网关，
   网络代价只写进运维提示，不进协议语义。
2. **永远路由到树**：网关不持有槽、不执行任务；槽是树自带的
   （`versions/<ver>/slots/<abi>/<slot_version>/`），网关只记录各树上报的槽清单，按清单选树。
3. **运行时不可指定版本**：`capsule.run` 的槽要求来自胶囊 `ecosystem`/`slots`，只由网关选树；
   用户能选网关，不能选树或版本。
4. **打包可钉槽版本、不可钉树**：`capsule.pack` 可指定 `slot_version`（打包面向已知运行时），
   网关据此挑树；无匹配即 `no_capable_tree` 并附可用版本，提示“请安装更多树”，**不静默降级**。

---

## 3. 用户旅程

### 3.1 终端用户（极简，7 步）

| # | 用户动作 | 系统动作（**隐藏**） | 目标时长 | 失败时用户看到 |
| --- | --- | --- | --- | --- |
| 1 | 双击安装包 / 执行一条安装命令 | 解包、装 Python 环境、装库、建快捷方式、写卸载项 | < 3 min | 「安装未完成：缺少网络或磁盘空间不足」+ `重试` / `查看日志` |
| 2 | 打开 Studio | 起本地服务、探测/创建隔离环境、加载算子索引 | < 5 s | 「正在准备运行环境（首次约 1 分钟）」→ 失败：「环境准备失败」+ `修复` |
| 3 | 选库 / 选图 / 选示例图（三选一，默认内置库 + 空白图） | 校验库协议版本、读索引、复制示例整图并生成示例级计划 | 即时 | 「这个库版本太新，请更新 Studio」/「示例缺少 2 个算子，已换成本机可用版本」 |
| 4 | 填参数（**只有必需项**，高级参数折叠） | 参数 schema 校验、默认值合并、类型/范围检查、路径合法性检查 | < 30 s | 「还差 1 个必需参数：输入文件」+ 定位到该框 |
| 5 | 点 `运行` | 图校验 → 资产计划解析 → 逐条就绪核对 → 预检 → 建任务 → 调度 | 点击后 < 1 s 出"已开始" | 见 §4.2 每行"失败一句话"；按钮就地变成 `准备`/`修复`/`重试` |
| 6 | 看状态（运行面板自动展开） | 排队/运行/重试/进度/日志落盘 | 实时 | 「任务失败：<一句话>」+ `查看详情` + `重跑` |
| 7 | 看结果 / 导出 | 结果清单、图表、文件落盘、打包下载 | 即时 | 「结果已生成，导出失败（磁盘满）」+ `换个位置` |

> 设计约束：第 3、4 步允许"空"——用户什么都不选也能点运行（用默认库 + 上一次的参数）。**禁止**在运行前强制用户"先配置环境/先下载资产/先建胶囊"。

### 3.2 管理员 / 开发者旅程（5 步，可 CLI，也可 UI）

| # | 动作 | 命令 / 入口 | 产出 | 失败态 |
| --- | --- | --- | --- | --- |
| 1 | 导入 whl（单算子或整库） | UI `添加算子`（`AddOperators`/`PluginPanel`）；CLI `operon operators import` | 校验签名/摘要 → 落资产库 → 建环境 | 「包校验失败，已拒绝安装」+ 详情（哪个文件、期望/实际摘要） |
| 2 | 建胶囊 | 设计态：`capsule-manifest/1`（`library_sha256` + `entrypoints` + 端口目录）；**当前无独立 CLI/HTTP** | 胶囊目录 + 清单 | 「胶囊内容不符合协议：端口目录缺 version」 |
| 3 | 发布模块 | `operon assets plan publish`（origin 前缀原子发布，`plan.py:982`）；模块发布走库索引/通道 | 计划 + 索引 + 通道记录 | 「发布被拒：库根不可写」 |
| 4 | 打包库（整库 / 单算子） | wheel 构建（见 §A.5）；现有传输层为 `.operon-library.zip` | 可分发的 wheel / bundle | 「wheel 缺少 RECORD 条目」 |
| 5 | 分发与灰度 | 通道（channel）+ 摘要固定；回执归档用于对账 | 版本可追溯 | 「通道摘要与发布摘要不一致」 |

---

## 4. "看得见 / 看不见"分层

### 4.1 可见层（8 项，全部有明确"为什么可见"）

| 可见项 | 呈现形式 | 为什么必须可见 |
| --- | --- | --- |
| 图 | 画布节点/连线 | 用户唯一的心智模型，改它才改结果 |
| 参数 | 表单（必需项 + 折叠高级项） | 用户能改变结果的最小集合 |
| 运行按钮 | 主按钮 | 唯一主动作 |
| 状态 | 运行面板状态行（排队/运行/成功/失败/取消） | 用户需要知道"要不要等" |
| 结果 | 结果区（文件/图/指标） | 交付物 |
| 错误摘要 | ≤ 2 行中文 + 1 个动作 | 用户需要决定"重试/修复/换参数" |
| 资产就绪状态 | 一句"就绪 / 缺 3 个（12.4 GB）" | 这是唯一"必须等"的原因，必须提前说 |
| 示例图库 | 新建页第一屏的示例卡（缩略预览 + 名称 + 一句话 + 需要下载量） | 新用户从 0 到能跑的唯一入口；点开即复制成普通图，之后完全可见可改 |

### 4.2 隐藏层（15 项）

| # | 隐藏项 | 为什么隐藏 | 失败时用户看到的一句话 | 如何查看详情（高级/诊断） |
| --- | --- | --- | --- | --- |
| 1 | 资产计划（plan 文件、scope、origin、条目） | 用户关心"能不能跑"，不关心清单格式 | 「还差 3 个文件（共 12.4 GB），点「准备」开始下载」 | 运行面板 → `详情` → 计划条目（只读表） |
| 2 | 资产库（store 路径、CAS、锁、gc） | 纯实现；用户改路径只会更糟 | 「资产库不可写：请换一个位置或让管理员授权」 | 设置 → 执行 → 资产库位置；`operon assets plan list` |
| 3 | 下载 / 校验（http/rsync/scp/git、sha256、断点续传） | 过程无决策点 | 「下载中断，已重试 2 次；检查网络后点「重试」」/「文件损坏，已自动重新下载」 | 详情 → 每个条目的 状态/进度/来源 |
| 4 | 锁（store 锁、任务锁、单写者租约） | 用户无法干预，看到只会焦虑 | 「另一个任务正在使用这份数据，已排队（前面 1 个）」 | 详情 → 占用者任务名 + 排队位次 |
| 5 | 回执（receipt、归档、幂等键、floor_seq） | 审计概念，不是操作概念 | 「结果已生成；回执归档失败，结果文件仍可导出」 | 记录页 → 某次运行 → `回执`（只读 JSON 摘要） |
| 6 | 胶囊内部（清单、端口目录、entrypoints、digest） | 发布者概念 | 「发布包与当前库不匹配（库已更新），已用当前库重打包」 | `更多` → 发布信息；CLI `operon assets`/胶囊清单 |
| 7 | 树（远端主机、安装根、唤醒、绑定） | 用户只认"服务器名" | 「服务器上找不到可用的运行环境，请在设置里重新选择」 | 设置 → 服务器 → 该服务器的 状态/安装根 |
| 8 | 远端通道（连接、版本协商、心跳、重传） | 传输细节 | 「与服务器的连接中断，正在重连（第 2 次）…」 | 运行面板状态行点开 → 连接诊断 |
| 9 | 身份 / 签名校验（发布者、库签名、allowlist、portable mode） | 安全策略，不该让用户"选是否校验" | 「发布者签名校验失败，已阻止安装」 | 详情 → 签名主体 / 期望指纹 |
| 10 | 安装目标（本机/服务器、安装根、可写性） | 只需选一次，之后记住 | 「该安装根不可写：换一个目录，或让管理员授权」 | 设置 → 执行 → 安装根（下拉，不浏览文件系统） |
| 11 | 缓存（算子索引缓存、缩略图、环境缓存、下载缓存） | 可随时重建 | 通常无感；异常时「缓存损坏，已自动重建」 | 设置 → 外观/存储 → `清理缓存` |
| 12 | 环境（Python/conda、依赖解析、repair） | 用户不该装包 | 「缺少运行依赖：<一句话>」+ `修复` | 运行面板 → 环境依赖检查（`ReadinessChecks`） |
| 13 | 日志 / 堆栈 / 路径 | 无行动价值，且有隐私与路径泄漏风险 | 不展示；只在详情里 | 详情 → `打开日志`（脱敏、绝对路径折叠） |
| 14 | 示例图内部（资产计划条目、预置输入样例、来源摘要） | 用户只需要知道"点开能不能跑"，不需要看示例的清单 | 「示例自带的 2 个文件缺失，首次运行会自动准备」 | 运行面板 → 详情 → 示例资产计划（只读） |

| 15 | 子进程与网关（任务/serve/网关进程、网关的空闲退出） | 归属与闲置是运行时细节，用户只需知道“树关，进程就都关” | 通常无感；异常时「该树仍有进程未退出，可点「全部停止」」 | 设置 → 服务器 → 该树 → `进程`；CLI `operon tree processes` / `operon pool gateway status` |

> 与现有实现的对应：`ReadinessChecks`（环境依赖/运行前检查）、`LargeResourceSection`（大资源就绪）、`RuntimeStatusPanel`、`TaskManager` 已经承载了 1/3/4/12 的"一句话 + 详情"雏形；本文件把它们的**文案与层级固定下来**，不新增技术面。

### 4.3 从隐藏升级为可见的唯一规则

只有当"用户的信息或操作能改变结果"时才升级：

- 安装根：**可见一次**（首次连服务器），之后隐藏并记住；
- 资产就绪：**只显示汇总 + 一个动作**，条目表进详情；
- 权限/签名失败：**必须可见**（用户能换目录/找管理员）；
- 其余一律留在详情里。

---

## 5. 端到端流程（A–G）

图例：`可见` = 用户能看到/能操作；`隐藏` = 后台完成；每条都给失败态文案。

### 5.1 A 开发者发布（算子 → 库 → whl → 签名/摘要）

| # | 步骤 | 动作 | UI 可见 | 失败态 |
| --- | --- | --- | --- | --- |
| A1 | 写算子 | `<id>@<version>.py` + `.parameters.json` + `.md` + `.asset-plan.json`（`operator-sdk/4`） | 可见（编辑器） | 「声明不合法：缺少 OperatorSpec」 |
| A2 | 声明资产 | `.asset-plan.json` 条目（`id/kind/platform/unpack/sources`）；**当前 1079 个全为空**（§A.3） | 隐藏（构建期） | 「资源 `proteinmpnn` 未在 resources.json 声明」 |
| A3 | 生成算子级计划 | `build_library_plan` / `sync_operator_plans`（文本引用 + `required_assets` 双来源，`plan.py:631/691`） | 隐藏 | 「计划条目与库声明冲突，已收敛」 |
| A4 | 重建索引 | `operator_index.json` / `reader_index.json` / `builtin_packages.json`（`protocol_version: 4`） | 隐藏 | 「索引重建后条目数下降」→ 阻断发布 |
| A5 | 打包 wheel | 单算子 wheel 或整库 wheel（**协议缺，见 §A.5**） | 可见（构建输出） | 「wheel 缺 RECORD / 缺 license」 |
| A6 | 签名 + 摘要 | 库 `library_sha256`、wheel 摘要、发布者签名 | 隐藏 | 「签名与摘要不匹配，拒绝发布」 |
| A7 | 发布 | 通道 + 摘要固定（不可变） | 可见（发布记录） | 「通道已存在同版本不同摘要，禁止覆盖」 |

### 5.2 B 从示例图新建（B0）/ 安装与导入（B1–B5）

**B0 从示例图新建**（新建页第一屏；示例只在本机，远端不需要也不接收示例）

| # | 步骤 | 动作 | UI 可见 | 失败态 |
| --- | --- | --- | --- | --- |
| B0-1 | 选示例 | 示例卡：缩略图 + 名称 + 一句话 + "需要下载 3.2 GB"标签 | 可见 | 「示例暂不可用：缺少 2 个算子」 |
| B0-2 | 复制整图 | 只读副本 → 普通图：复制 graph + parameters 默认值 + 生成示例级资产计划（=内部算子计划并集） | 隐藏（瞬时） | 「示例内容损坏，已用空白图代替」 |
| B0-3 | 按示例资产计划判就绪 | 逐条四态核对（`ready/missing/mismatch/stale`，与普通图同一套规则） | 一句汇总 | 「还差 2 个文件（3.2 GB），点「准备」开始准备」 |
| B0-4 | 点运行 | 进入 C 流程，与自绘图完全一致 | 可见（主按钮 `运行`） | 同 C |

| # | 步骤 | 动作 | UI 可见 | 失败态 |
| --- | --- | --- | --- | --- |
| B1 | 选择 whl | **本地文件选择**（见 §5.9 硬规则 1） | 可见（文件对话框） | 「不是有效的 Operon 包」 |
| B2 | 校验 | 摘要 / RECORD / 签名 / `protocol_version` / 平台 | 隐藏 | 「包校验失败，已拒绝安装」+ 详情 |
| B3 | 落资产库 | 解包到 store、CAS 去重、写 manifest（`ASSET-MANIFEST-v1`） | 隐藏 | 「资产库空间不足（还差 2.1 GB）」 |
| B4 | 建环境 | 隔离环境 + 依赖解析 + 注册算子/Reader | 隐藏（进度条） | 「依赖安装失败：<一句话>」+ `修复` |
| B5 | 刷新索引 | 算子库刷新、示例图出现 | 可见（算子库新增） | 「算子已安装但索引未刷新，点「刷新」」 |

### 5.3 C 运行（图校验 → 资产计划解析 → 预检 → 任务 → 状态 → 结果）

```mermaid
flowchart TD
    A["用户点「运行」"] --> B["图校验: revision / 端口 / 必需参数"]
    B -->|失败| E1["一句话: 还差 1 个必需参数 / 端口未连接"]
    B --> C["解析资产计划: 算子级 + 示例图级(构建期) 并集"]
    C --> D["逐条就绪核对: ready / missing / mismatch / stale"]
    D -->|missing| E2["一句话: 还差 3 个文件 共 12.4 GB · 按钮「准备」"]
    D -->|mismatch| E3["一句话: 1 个文件校验不一致 · 按钮「重新下载」"]
    D -->|stale| E4["一句话: 数据已过期(库已更新) · 按钮「刷新」"]
    D -->|ready| F["预检: 环境 / Reader / 权限 / 安装根"]
    F -->|失败| E5["一句话: 缺少依赖 / 无写权限 · 按钮「修复」或「换目录」"]
    F --> G["建任务 job_id, 进运行面板"]
    G --> H{"状态"}
    H -->|成功| I["结果区: 文件 / 图 / 指标 + 导出"]
    H -->|失败| J["错误摘要 + 查看详情 + 重跑"]
    H -->|取消| K["已取消(可续跑)"]
    I --> L["回执归档 receipts/"]
```

| # | 步骤 | 可见 | 隐藏 | 失败态 |
| --- | --- | --- | --- | --- |
| C1 | 图校验（revision、端口映射、必需参数） | 定位到节点/参数框 | 校验规则 | 「还差 1 个必需参数：输入文件」 |
| C2 | 资产计划解析（算子级 + 示例图级并集） | 仅"准备中" | plan 读取/合并/去重 | 「资产计划不可读，已按库默认生成」 |
| C3 | 逐条就绪核对（**四态**，见 §5.9） | 一句汇总 | 每条目的比对 | 见上图 E2/E3/E4 |
| C4 | 预检（环境、Reader、权限、安装根） | 一句 + 动作 | 探测 | 「缺少运行依赖」/「该目录不可写」 |
| C5 | 建任务与调度 | 状态行 | 队列/租约/单写者 | 「已有任务在跑，已排队」 |
| C6 | 运行与进度 | 进度/日志尾部 | 子进程/内存/临时目录 | 「任务失败：<一句话>」 |
| C7 | 结果与导出 | 结果区 | 落盘/打包 | 「导出失败：磁盘满」 |
| C8 | 回执归档 | "已归档"（可关） | receipt 写入/幂等 | 「回执归档失败，结果仍可导出」 |

### 5.4 D 回执与审计（receipt 归档、发布者交换）

| # | 步骤 | 可见 | 隐藏 | 失败态 |
| --- | --- | --- | --- | --- |
| D1 | 生成回执 | 隐藏 | `receipt-state/1` 全字段（`capsule_digest`/`library_sha256`/`input_assets`/`effects`/`floor_seq`） | 「回执生成失败：缺 capsule_digest」 |
| D2 | 归档 | 记录页可见 | `receipts/<receipt_id>.json`，幂等 | 「回执已存在但内容不同，已保留旧版」 |
| D3 | 发布者交换 | 隐藏 | 发布者/审计方拉取（**当前 `receipt_url` 恒空、无推送通道**，§A.4） | 「回执未送达（网络）；已本地留存待重传」 |
| D4 | 对账 | 隐藏 | 摘要比对（库/胶囊/回执三摘要一致） | 「对账不一致：库已升级（预期内）」 |

### 5.5 E 离线 / 迁移（导出胶囊 + 输入 + 回执）

| # | 步骤 | 可见 | 隐藏 | 失败态 |
| --- | --- | --- | --- | --- |
| E1 | 导出包 | 可见（一个按钮/一条命令） | 胶囊 + 输入 + 回执 + 计划 打包、摘要清单 | 「导出中断：磁盘满」 |
| E2 | 传输（U 盘/内网） | 用户自理 | 摘要清单随包 | — |
| E3 | 目标机导入 | 可见（选本地包） | 校验摘要链 → 落 store → 建环境 | 「包不完整：缺 1 个输入资产」 |
| E4 | 离线运行 | 可见 | 计划只在本地解析，**不联网** | 「该资产需要联网下载，离线模式不可用」 |
| E5 | 回执回带 | 隐藏 | 回执随包回传 | 「回执缺失，无法对账」 |

### 5.6 F 更新与卸载（过期依赖、旧版本保留）

| # | 步骤 | 可见 | 隐藏 | 失败态 |
| --- | --- | --- | --- | --- |
| F1 | 检查更新 | 可见（设置→更新） | 通道查询、版本比较 | 「检查更新失败（离线）」 |
| F2 | 应用更新 | 可见（一个按钮） | 下载/校验/切版本、保留旧版本 | 「更新失败，已回滚到上一版本」 |
| F3 | 依赖过期 | 可见（一句提示） | 依赖解析、repair | 「2 个算子需要重新加载，点「修复」」 |
| F4 | 卸载 | 可见 | 保留用户数据/回执；清环境与缓存 | 「卸载未完成：文件被占用，重启后重试」 |

### 5.7 G 远端运行（网关/pool）——完整流程

> 用户要求：文件选择一律本地；就绪按计划逐条核对；远端只能用计划查询。以下 9 步逐条给"可见/不可见 + 失败文案 + **当前实现状态**"。当前状态基于代码与既有核验文档，未实现的**标为缺口**，不当作已具备能力。

> **2026-12-11 更新**：直传资产计划（G3）与直接提交胶囊（G6）的通道，在协议层由
> **计划 + 指令**取代：树用 `publish` 把 `asset`/`capsule-init`/`capsule-run` 计划发布到网关，
> 客户端只发 `issue(op, plan_id, sha?)`，网关按槽清单选树、执行，返回一次性回应；回执仍只在
> 执行树产生。打包可钉槽版本、不可钉树；运行链路不可钉版本。实现见 `operon/plan_store.py`、
> `operon/slot_select.py`、`operon/instruction.py`，HTTP 见 `src/web/pool_plan_api.py`，
> 流程说明见 `docs/design/PLAN-INSTRUCTION-2026-12-11.md`。下表保留当时的通道核验记录。

```mermaid
sequenceDiagram
    participant U as 用户
    participant S as Studio(本机)
    participant G as 网关(pool)
    participant T as 树(服务器)
    U->>S: 选服务器 + 选安装根(下拉,不浏览)
    S->>G: 连接 / 版本协商
    G->>T: 唤醒 / 绑定树
    S->>G: 上传资产计划(按摘要去重)
    G->>T: 注入计划, 按计划下载/校验
    S->>G: 仅用计划查询资产/环境
    S->>G: 提交胶囊(图+参数+计划+输入)
    G->>T: 落盘校验: 摘要/内容/输入策略
    T-->>G: 接受 或 拒绝(理由码)
    G-->>S: accepted / rejected
    T-->>G: 回执(receipt-state/1)
    G-->>S: 回执回传(幂等,可重传)
```

| # | 步骤 | 用户可见 | 隐藏实现 | 失败文案（一句话） | 当前状态 |
| --- | --- | --- | --- | --- | --- |
| G0 | 发布计划 / 发指令（协议层替代直传） | 仅一句状态（“正在准备/已提交”） | `publish` 计划多版本 + `latest`；`issue` 校验、选树、幂等；回应不是回执 | 「计划已过期，请重新发布」/「没有可用执行树：请安装更多树」 | **已实现（2026-12-11）**：`operon pool plans publish\|list\|get\|revoke`、`operon pool instruction issue`、`POST/GET /api/pool/plans`、`POST /api/pool/instructions`；G3/G6 的直传路由仍未实现 |
| G1 | 连接服务器 / 网关(pool) | 服务器名 + 圆点（在线/离线） | 握手、版本协商、仅回环监听、身份 | 「连不上服务器：地址/凭据无效」 | **部分**：有"执行位置/服务器"入口；`operon/pool_gateway.py` **不存在**（`E2E-ACCEPTANCE-2026-12-11.md:131` 记"网关唤起树 ❌ 无实现"） |
| G2 | 选安装根 | 下拉选一个已授权根（**不浏览远端文件系统**） | 可写性/容量/glibc 探测 | 「该安装根不可写，请换一个或让管理员授权」 | **无**：无远端安装根协议（`REPORT-GAP-MATRIX` R26） |
| G3 | 上传资产计划 | 一句"正在上传计划"（可跳过） | 计划序列化、按摘要去重、断点续传 | 「计划上传中断，正在重试」 | **本机有、远端通道无**：`assets plan publish`（`plan.py:982`）、`import/inject`（`operon/assets/inject.py`，190 行，schema 校验后原子落 assets root）、`/api/v1/assets/plans` 均存在；**无远端上传路由** |
| G4 | 远端按注入计划下载/校验 | 只显示"准备中 n/m" | 下载器、摘要校验、落 store、锁 | 「服务器下载失败：2 个文件不可达」 | **本机有、远端无**：`operon/assets/install.py`（195 行）按计划顺序装字节（local 走 symlink/hardlink/copy，http 下载+摘要校验，rsync/scp/git 返回 `transport_unavailable`）；**树上无执行器**（`E2E-ACCEPTANCE:200` 记"无资产下载"） |
| G5 | 仅用计划查询远端资产/环境 | 就绪汇总（四态） | 查询接口只接受 plan 条目，禁止裸路径探测 | 「服务器缺少 1 个必需文件」 | **部分**：本地 plan 查询有 HTTP；远端查询无路由 |
| G6 | 提交胶囊 | "提交中" | 胶囊打包、内容校验、输入白名单 | 「提交被拒：缺少 2 个必需资产」 | **无 HTTP**：`action_registry.py:298` 自述 `blocked="no HTTP route exposes capsules"`（R11） |
| G7 | 接受 / 拒绝 | 接受→转运行；拒绝→一句理由 + 详情 | `REMOTE-CAPSULE-v1` 状态码（`capsule_content_violation`/`needs_assets`/`holder_lost` 等） | 「服务器拒绝了这份发布包：<理由一句话>」 | **仅协议**：有状态码表，无实现/路由 |
| G8 | 回执回传 | "结果已归档" | 幂等重传、断点、归档 | 「回执未回传，已本地留存待重传」 | **部分**：回执模型/本地归档有；`receipt_url` 恒空、无推送（R18/R30） |
| G9 | 断线重连 / 权限冲突 | 顶部横幅 + 一个动作 | 重连状态机、epoch/租约、错误分类 | 断线：「连接中断，正在重连（第 2 次）…」；权限：「没有权限在此安装根运行，请让管理员授权」 | **无**：无重连状态机；SSH 单点（`E2E-ACCEPTANCE:200`） |

### 5.8 状态词汇表（全流程统一，不允许各页自造词）

| 域 | 状态 | 用户措辞 |
| --- | --- | --- |
| 就绪 readiness | `ready` / `missing` / `mismatch` / `stale` | 就绪 / 缺文件 / 校验不一致 / 已过期 |
| 任务 job | `queued` / `running` / `succeeded` / `failed` / `cancelled` | 排队中 / 运行中 / 成功 / 失败 / 已取消 |
| 胶囊 | `accepted` / `rejected`（+ 理由码） | 已接受 / 被拒绝 |
| 回执 | `queued` / `running` / `succeeded` / `failed` / `cancelled`（+ `reason`） | 已归档 / 未归档 |
| 连接 | `connected` / `reconnecting` / `offline` / `unauthorized` | 已连接 / 重连中 / 离线 / 无权限 |

### 5.9 三条硬规则（写进验收）

1. **文件选择一律本地**：所有"选文件/选目录"都是本机文件对话框；胶囊初始化 = 本地文件初始化；远端只允许"选已登记的安装根"，**不提供远端文件浏览**。
2. **就绪按计划逐条核对**：`ready/missing/mismatch/stale` 四态，逐条目比对（摘要/大小/版本），**禁止用"文件是否存在"判断就绪**。
3. **远端只用计划查询**：远端资产/环境查询只接受计划条目（id/摘要/平台），禁止按路径探测；查询结果回填同一份计划的四态。

---

## 6. UI 信息架构

### 6.1 五个主页面 + 一个运行面板

| 页面 | 目的 | 默认可见 | 说明 |
| --- | --- | --- | --- |
| P1 画布（工作区） | 看图、填参数、点运行 | `运行` `状态` `更多` | 唯一主页面；默认打开上次项目；空态第一屏给示例图卡（+ 空白图） |
| P2 库（算子库 / 示例图） | 找算子、找示例图、导入包 | `添加` `刷新`（次级） | 示例图与算子分区；搜索框常驻 |
| P3 记录（运行与导出） | 历史、结果、回执、导出 | `打开` `导出` | 一次运行一行；回执在行内"详情" |
| P4 设置 | 服务器/执行、外观/语言、更新/关于 | `保存` | 收敛为 3 组，避免"各类配置" |
| P5 帮助与诊断 | 自检、日志、资产就绪总览 | `运行自检` `打开日志` | 所有"详情"的最终落点（`operon selfcheck` 已有） |
| + 运行面板 | 状态/结果/错误/就绪 | 抽屉（右侧，可折叠） | 不属于页面；`状态` 按钮开关它 |

### 6.2 运行面板（5 个区，自下而上）

1. **状态行**：`排队中 / 运行中 42% / 成功 / 失败` + 已用时 + `取消`；
2. **就绪核对**：一句汇总 + `准备`/`重新下载`/`刷新`（仅四态非 ready 时出现）；
3. **进度**：步骤列表（当前步高亮）+ 日志尾部（脱敏）；
4. **结果**：文件/图/指标 + `导出`；
5. **错误摘要**：≤ 2 行 + `重试` / `修复` / `查看详情`。

### 6.3 三按钮与渐进披露矩阵

| 入口 | 默认 | `更多` 里 | 详情/诊断 |
| --- | --- | --- | --- |
| 运行 | ✅ 主按钮 | — | — |
| 状态 | ✅ | — | 连接/锁/回执细节 |
| 更多 | ✅ | 检查、执行计划、流程记录、算子库、Agent、执行位置 | — |
| 资产/环境 | — | — | 运行面板 → 详情 |
| 胶囊/回执/签名 | — | — | 记录页 → 详情 / CLI |

### 6.4 现有界面 → 目标 IA（折叠映射）

| 现有入口（`frontend/src/App.tsx`） | 目标位置 |
| --- | --- |
| `检查`、`执行计划`(PlanPanel)、`路线运行与导出记录`（现有标签；新 UI 改名「运行与导出记录」）、`任务` | `更多` / 运行面板 |
| `执行位置`（本机/服务器） | 设置 → 服务器；画布页仅在"服务器"时显示一个名字 |
| `Agent`（CLI/MCP 连接） | `更多`（开发者向） |
| `算子库` 侧栏、`添加算子`、`已删除` | P2 库 |
| `SettingsPage` 的 6 段（服务器/输出与查看器/执行/外观/语言/更新） | P4 三组：连接与执行、外观与语言、更新与关于 |
| 现有 `resources` 设置段（类型里有、页面没渲染） | 合并进"连接与执行 → 资产库位置" |

---

## 7. 命名与术语表（面向用户的中文用词）

| 用户看到的中文 | 内部名 | 一句话定义 | 用户可见 |
| --- | --- | --- | --- |
| 算子 | operator / step | 一步计算 | 可见（库/参数） |
| **示例图** | example | 预置的整图示例（只读），点开即复制成普通图，可直接运行 | 可见（新建页第一屏） |
| 图 / 工作流 | graph / workflow | 用户当前画的那张图 | 可见 |
| 参数 | parameters | 图的输入值（只显示必需项） | 可见 |
| **发布包（胶囊）** | capsule | 图 + 参数 + 资产 + 输入 的冻结包 | 隐藏（说"发布包"） |
| **资产计划** | asset plan | 要哪些文件、多大、什么摘要的清单 | 隐藏（说"准备数据"） |
| **输入资产** | input assets | 用户提供的数据文件 | 可见（选文件处） |
| **就绪核对** | readiness | 按计划逐条比对：就绪/缺文件/不一致/已过期 | 可见（一句汇总） |
| **回执** | receipt | 一次运行的证据（谁、什么包、什么输入、结果） | 隐藏（"已归档"） |
| **树 / 执行机** | tree | 真正跑计算的机器 | 隐藏（"服务器"） |
| **安装根** | install root | 服务器上允许安装与运行的一个目录 | 可见一次（下拉） |
| **网关** | gateway (pool) | 本机与服务器之间的调度入口 | 隐藏 |
| **环境** | environment | 跑算子需要的依赖集合 | 隐藏（"运行环境"） |
| **库** | library | 算子 + 示例图 + 索引的整体 | 可见（"算子库"） |

用词规则：面向用户**不出现** capsule/plan/receipt/tree/gateway/store/CAS/digest 等英文内部词；出现即视为文案缺陷。

---

## 8. 砍掉路线的迁移说明

**决策**：本轮产品模型移除「路线（Route）」一级（用户 2026-12-11 决定：先砍结构、后续再扩展），用「预置整图示例」替代。理由：路线把"接口 + 版本快照 + 参数文件 + 嵌套"四件事带进用户可见模型；示例图只是"整图的一份只读副本"，打开即普通图，**不新增对象、不新增运行路径**。

**现有 79 条路线的去处**：构建期把 `library/seed/routes/<key>/`（`route.json`、`task.yaml`、`parameters.json`、`README.md`）展开为整图示例：

| 产物 | 内容 | 生成时机 |
| --- | --- | --- |
| `examples/<key>/graph.json` | 展开后的普通图（只有 `kind:"operator"` 节点 + 边 + 端口），**不出现 `kind:"route"` 节点** | 构建期（发布库时） |
| `examples/<key>/parameters.json` | 由 `task.yaml` / `parameters.json` 复制的默认值 | 构建期 |
| `examples/<key>/asset-plan.json` | 展开后内部算子资产计划的并集（`scope: "example"`）；当前 0 份（§A.3 类 3） | 构建期 |
| `examples/<key>/inputs/`（可选） | 示例输入样例（体积小的才随包） | 构建期 |

**代码保留、UI 不露出**：`operon/planning/graph_models.py` 的 `RouteDefinition`/`RouteInterface`、`operon/planning/route_expansion.py` 的 `require_route`/`expand_routes`、以及 `src/web/api.py` 的 `/api/routes/*`（`import-archive`、`GET /api/routes`、`invalid`、`register`、`library_api.py` 的 `import-collection`）**全部保留**；新 UI **不提供**路线入口（无"模板/路线"按钮），画布不再创建 `kind:"route"` 节点。旧工作流若含 route 节点，打开时一次性展开为普通图（与示例展开同一逻辑）。

**恢复条件**：未来要恢复路线这一级（接口/版本/嵌套/路线级资产计划）时，示例图退化为"示例入口"，路线作为复合算子重新进入对象模型；`ASSET-PLAN-v1` 的 `scope` 同时保留 `route` 与 `example` 两个值，避免二次改名。

**为什么不是"只藏不删"**：藏而不删会让 UI、协议、资产计划三处继续背着 route 语义（用户看不到，但代码与协议仍在长），与本轮"UI 不可见的技术实现越少越好"冲突；展开成整图示例后，route 只存在于构建期，运行期不再有第五种节点。

---

# 附录 A：协议缺口核验报告

## A.1 方法与口径

- 仓库 HEAD `05ede99d5`；**工作树不干净**：47 项未提交改动（含 `operon/assets/inject.py`、`install.py` 新增，`plan.py`/`store.py` 修改），均非本次产生。本文数字与行号按该工作树统计；复现前请先对齐工作树。只读核验，未改任何业务文件。
- 逐项读取：`docs/design/protocols/` 6 份（`ASSET-MANIFEST-v1.md`、`CAPSULE-MANIFEST-v1.md`、`OPERATOR-SDK-v4.md`、`RECEIPT-STATE-v1.md`、`REMOTE-CAPSULE-v1.md`、`SLOT-ABI-v1.md` + `STATUS-2026-12-11.md`）、`library/seed/operator_index.json`、`reader_index.json`、`asset-plan.json`、`library/seed/src/task/step/steps/*/`
- `STATUS-2026-12-11.md` 明确：**2.5 协议冻结**（冻结于 2026-12-08T07:19:49Z），新修订走新名（如 `OPERATOR-SDK-v5`、`SLOT-ABI-v2`）——所以本报告的"缺口"应作为**下一版协议输入**，不是对 v1 的违规指责。
- 统计脚本见 §A.9；`ops_grep`/`grep` 在 UNC 路径会超时，仓库级扫描用 Python 线程池。

## A.2 数字表

| # | 指标 | 数值 | 证据 |
| --- | --- | --- | --- |
| 1 | 算子总数（索引） | **1079** | `library/seed/operator_index.json`（裸数组，见 A.4-3） |
| 2 | 算子 `.py` 文件数 | **1238** | `steps/*.py`（含约 159 个非算子辅助模块） |
| 3 | 有 descriptor 的算子 | **1079 / 1079** | `library/seed/builtin_packages.json`（`kind=="operator"`，`protocol_version: 4`） |
| 4 | descriptor 带 `code_sha` / `declaration_sha` | **1079 / 1079** | 同上 |
| 5 | 有 `parameters_schema` 的 descriptor | **1079** | 同上 |
| 6 | 有 `.parameters.json` 的算子 | **1079** | `steps/*.parameters.json` |
| 7 | 有 `.md` 文档的算子 | **1079** | `steps/*.md` |
| 8 | 有 `.asset-plan.json` 的算子 | **1079** | `steps/*.asset-plan.json` |
| 9 | **asset-plan 非空条目** | **0**（1079 份全空） | 逐文件统计 |
| 10 | descriptor `required_assets` 非空 | **0 / 1079** | descriptor 扫描 |
| 11 | 库根并集 plan（operators / entries） | **1079 / 0** | `library/seed/asset-plan.json`（`library-operators`） |
| 12 | `resources.json` 资源 / 被文本引用 / 引用它的算子 | **20 / 19 / 61** | 资源目录 + 线程池扫描 1079 个 `.py` |
| 13 | 有 `file_artifact` 输入的算子（metadata 非空） | **76（0）** | 端口声明扫描（`SlotSpec(metadata=...)` 全空） |
| 14 | Reader 索引条目 / 含扩展名或格式字段 | **111 / 0** | `reader_index.json` |
| 15 | `platforms.json`（`SLOT-ABI-v1` §6 要求） | **0 个** | `library/**/platforms.json` |
| 16 | 路线（route）数 / 路线级资产计划 | **79 / 0** | `library/seed/routes/*/route.json`；`routes/**/*asset-plan*` = 0；路线在构建期展开为示例图（§8） |

## A.3 缺失清单（示例 + 总数）

**类 1：声明缺口（资产）**——计划条目 0、`required_assets` 0，而代码文本引用 61 个算子 / 19 个资源：

| 资源 | 引用算子数 | 示例算子 |
| --- | --- | --- |
| `proteinmpnn` | 28 | `proteinmpnn_design`、`proteinmpnn_interface_design`、`proteinmpnn_bias_scan`、`antibody_cdr_redesign` |
| `vina` | 7 | `vina_dock`、`vina_dock_batch`、`vina_pose_cluster`、`ligand_pdbqt_prepare` |
| `alphafold2` | 5 | `alphafold2_predict`、`alphafold2_batch_predict`、`colabfold_predict` |
| `ligandmpnn` | 4 | `ligandmpnn_design`、`ligandmpnn_score`、`ligandmpnn_active_site_design` |
| `pfam` | 3 | `pfam_architecture`、`hmmer_domains`、`antismash_bgc` |
| `boltz` / `antifold` / `prodigal` / `esm2` | 3 / 2 / 2 / 2 | 对应算子族 |
| 其余 10 个（`alphafold2_code`、`amrfinder`、`antismash`、`colabfold`、`colabfold_msa`、`esmfold`、`openfold`、`rfam`、`rfdiffusion`、`ccd`） | 各 1 | — |

**总数**：61 个算子缺声明（示例已列 12 个代表性 id；其余为同类，按资源 id 在算子 `.py` 中搜索即可定位）。**注**：这 61 个是"代码里有事实依赖、协议里没声明"，属声明缺口，不是运行错误。

**类 2：平台/ABI 缺口**——`platforms.json` 缺（0 个算子有），`SLOT-ABI-v1` §6 要求"按平台筛算子"，当前无载体；`file_artifact` 输入 76 个算子但 `metadata` 全空，Reader 路由无法按声明判定（只能靠运行前补查，`ReadinessChecks` 里已有"未选择 Reader 的输入将在运行前补查"）。

**类 3：示例图（原路线）级资产计划缺口**——79 条路线，0 份计划；每条路线内含算子资产需求，构建期展开为整图示例（§8）时计划必须一并生成，否则示例"点开即可运行"不成立（当前只能靠"算子级并集 + 运行前补查"兜底）。

## A.4 四个判断

| 问题 | 结论 | 依据 |
| --- | --- | --- |
| ① `ASSET-MANIFEST-v1` 是否覆盖 **单算子 / 库根 / 并集**？ | **覆盖三形态**（协议 + 代码都有）：单算子 `steps/<id>.asset-plan.json`；库根 `library/seed/asset-plan.json`（`library-operators`，1079 算子）；并集有 `operon assets plan union` 命令、`build_library_plan`（`plan.py:468`）与 origin 前缀发布（`plan.py:982`，`ORIGIN_KINDS` :50）。**但缺"示例图/路线"这一 scope**（79 条无计划；route scope 随本轮砍路线推迟，示例图计划见 §8），且实际数据全空（§A.2 #9/#10）。 | 协议文档 + `plan.py` + `routes/**` 扫描 |
| ② `RECEIPT-STATE-v1` 是否覆盖 **失败 / 撤回**？ | **失败覆盖**（`status: failed\|cancelled` + `reason` + `effects` + `local_estimates_floor_seq`，且"取消仅在本地成立、传输层断了也照样落账"）。**撤回不覆盖**：无 `withdrawn`/`revoked` 状态、无 `supersedes`/`published_at`、无"按 receipt 撤回已发布制品"的语义；`ASSET-MANIFEST-v1` 只有 `revoked_keys`（撤销签名密钥，不是撤销制品/计划/回执）。**拒绝（rejected）**在 `REMOTE-CAPSULE-v1` 有理由码，但无 per-asset 明细字段。 | `RECEIPT-STATE-v1.md` 字段表；`ASSET-MANIFEST-v1.md:17/31/36` |
| ③ **工具索引（tool index）是否有协议**？ | **没有**。`docs/design/protocols/` 6 份里无工具/算子索引协议；`operator_index.json`、`reader_index.json` 是**裸数组、无 schema/version/字段约束**（`docs/README.md:36`、`OPERON_TECH_REPORT.md:1148` 称其为"文档索引"）；`builtin_packages.json` 有 `protocol_version: 4`，但口径是"包"不是"索引"。**结论**：索引存在、协议缺失。 | `protocols/` 目录清单；`head operator_index.json`；`grep LIBRARY-WHEEL` = 0 |
| ④ 单算子 wheel 与整库 wheel 是否需要 `LIBRARY-WHEEL-v1`？ | **需要**。`ASSET-MANIFEST-v1` 只描述"清单条目"，明确"digest identifies a manifest, not a built artifact"（:37），无 `scope`、无 wheel/RECORD 概念；`CAPSULE-MANIFEST-v1` 的 `library_sha256` 描述的是"构建所依赖的库"，不是 wheel 制品。现有传输层 `.operon-library.zip`（`operon/library_bundle.py`）只是打包信封，无协议名/无字段契约。 | 两份协议 + `library_bundle.py` |

## A.5 `LIBRARY-WHEEL-v1` 必需字段草案

用于**单算子 wheel** 与**整库 wheel** 共用一套制品协议（`scope` 区分），对 `ASSET-MANIFEST-v1` 是"制品层"补充，不替代它。

```json
{
  "protocol": "library-wheel/1",
  "name": "operon-library",
  "version": "3.0.0",
  "scope": "library",
  "operator_id": null,
  "library_sha256": "…",
  "wheel_sha256": "…",
  "RECORD": "…/WHEEL",
  "platforms": ["linux-x86_64", "windows-x86_64", "macos-arm64"],
  "requires": {"operon": ">=4.0,<5", "python": ">=3.10"},
  "entrypoints": {"operators": "operators.json", "routes": "routes/"},
  "assets": {"manifest": "asset-manifest/1", "plan": "asset-plans/library-operators.json"},
  "signatures": [{"key_id": "…", "alg": "ed25519", "sig": "…"}],
  "created_at": "2026-12-11T00:00:00Z"
}
```

| 字段 | 必需 | 说明 |
| --- | --- | --- |
| `protocol` | ✅ | 固定 `library-wheel/1`；与 `asset-manifest/1`、`capsule-manifest/1` 并列 |
| `name` / `version` | ✅ | wheel 名与语义版本；与 descriptor / 库根的 `version` 对齐 |
| `scope` | ✅ | `operator` \| `library`（未来可加 `example`/`route`）；决定 `operator_id` 是否必填 |
| `operator_id` | 条件 | `scope=="operator"` 时必填，且必须与 wheel 内唯一算子一致 |
| `library_sha256` | ✅ | 构建输入的库摘要（与 `CAPSULE-MANIFEST-v1.library_sha256` 同口径），用于"包 ↔ 库"对账 |
| `wheel_sha256` | ✅ | 制品自身摘要（`ASSET-MANIFEST` 明确不含此语义，故必须新增） |
| `RECORD` | ✅ | 指向 wheel 内 `*.dist-info/RECORD`（文件级摘要清单），用于离线完整性与"只解已声明文件" |
| `platforms` | 建议 | 与 `SLOT-ABI-v1` §6 的 platform 枚举一致；缺省 = `any` |
| `requires` | 建议 | 运行版本约束（operon / python / 系统库） |
| `entrypoints` | 建议 | 算子索引/示例图目录入口（对应 §A.4-3 的"工具索引缺口"） |
| `assets` | 建议 | 关联的 manifest/plan（`scope=="library"` 时为库根并集计划） |
| `signatures` | 建议 | 与 `ASSET-MANIFEST-v1.revoked_keys` 同一撤销模型 |

**单算子 vs 整库的差异**：`scope` + `operator_id` + `entrypoints` 三项；其余字段共用，避免两套协议。

## A.6 缺失协议清单（3 条）

1. **`LIBRARY-WHEEL-v1`**（新）：单算子/整库 wheel 的制品协议（§A.5 字段草案），补 `ASSET-MANIFEST-v1` 无 `scope`/无制品摘要的空档。
2. **`OPERATOR-CATALOG-v1`（工具/算子/Reader 索引协议）**（新）：把 `operator_index.json`、`reader_index.json`、`builtin_packages.json` 统一成**带版本、带 schema、带 Reader 扩展名映射、带 `platforms` 维度**的索引；`OPERATOR-SDK-v4` 只定义单个算子的文件形态，不定义"索引"。
3. **`ASSET-PLAN-v1`（正式化）**：把当前只有补丁文档的 plan 形态正式成协议——`scope`(operator/example/library/union；route 保留为未来扩展)、`entries[]`（含 `platform`/`unpack`/`sources`）、`readiness` 四态（`ready/missing/mismatch/stale`）、示例图级并集生成规则（由路线展开而来，§8）。

> 附带（不计入新增协议，属现有协议修订）：`RECEIPT-STATE-v1.1` 增加 `withdrawn` 终态 + `supersedes` + 拒绝的 per-asset 明细；`SLOT-ABI-v2` 让 `platforms.json` 成为构建产物。

## A.7 风险（3 条）

| # | 风险 | 影响 | 依据 | 缓解 |
| --- | --- | --- | --- | --- |
| R1 | **声明缺口**：1079 份计划全空、`required_assets` 全空，61 个算子有文本事实依赖 | 用户第一次点运行才发现要下几十 GB，或直接 `needs_assets` 失败；"90 秒首次运行"承诺不可达 | §A.2 #9/#10/#12 | 构建期强制 `sync_operator_plans` 非空校验；示例图级并集计划（原路线级）；发布门禁"计划条目数 = 资源引用数" |
| R2 | **索引/报告无版本 + 文档漂移** | 第三方按索引开发会失配；审计不可复现 | `operator_index.json` 裸数组；`OPERON_TECH_REPORT.md:1224` 写 1073（实际 1079）；`REPORT-GAP-MATRIX` R36 声称无 selfcheck（实际 `cli.py:201` 有）、R27 声称无 `assets plan import`（实际 `cli.py:380` 有） | 索引加 `protocol`/`version`；报告加"核验日期 + HEAD"；CI 校验"文档数字 = 代码统计" |
| R3 | **远端流程"文档已承诺、实现为零"** | 用户按 UI 预期选"服务器"运行会失败在 G2/G4/G6；`pool_gateway.py` 不存在、无资产下载、无胶囊 HTTP、无回执推送 | `E2E-ACCEPTANCE-2026-12-11.md:131/200`；`action_registry.py:298`；R11/R14/R18/R26 | 对外先隐藏"服务器"执行位置（或标 Beta + 明确限制）；按 G1→G9 逐条补齐并加验收 |

## A.8 未核验（明确不写结论的部分）

- `platforms.json` 是否在构建脚本里动态生成（**未核验**，仓库内文件数 0，但生成器可能在 CI）。
- 159 个非算子 `.py` 与 descriptor `code_sha` 的覆盖关系（**未核验**）。
- wheel 现有构建是否已写入 `RECORD`/摘要（**未核验**；只核到 `.operon-library.zip` 信封）。
- 远端网关的设计细节（`OPERON_TECH_REPORT` D49 / `TEST-SPEC-6.0.md:80-84` 为计划项，**未核验实现**）。
- `frontend/` 是否存在未提交的本地改动（**未核验**，本次未跑 `git status`）。

## A.9 复现命令

```bash
# 1) 索引与 descriptor 计数
python - <<'EOF'
import json
idx=json.load(open('library/seed/operator_index.json',encoding='utf-8'))
pk=json.load(open('library/seed/builtin_packages.json',encoding='utf-8'))
ops=[p for p in pk.get('packages',[]) if p.get('kind')=='operator']
print('operators',len(idx),'descriptors',len(ops),
      'nonempty required_assets',sum(1 for p in ops if p.get('required_assets')))
plan=json.load(open('library/seed/asset-plan.json',encoding='utf-8'))
print('library plan entries',sum(len(p.get('entries',[])) for p in plan.get('plans',[])))
EOF

# 2) 空计划与路线（→示例图）计划
python - <<'EOF'
import json,glob
empty=sum(1 for f in glob.glob('library/seed/src/task/step/steps/*.asset-plan.json')
          if not json.load(open(f,encoding='utf-8')).get('entries'))
print('empty operator plans', empty)
print('routes', len(glob.glob('library/seed/routes/*/route.json')),
      'route plans', len(glob.glob('library/seed/routes/**/*asset-plan*',recursive=True)))
EOF
```

## 附录 B：与既有文档的关系

- `docs/design/protocols/STATUS-2026-12-11.md`：2.5 协议冻结；本文缺口是**下一版输入**，不是对 v1 的返工要求。
- `docs/design/REPORT-GAP-MATRIX-2026-12-11.md`：可用作缺口索引，但**有与 HEAD 矛盾的条目**（R27/R36），引用前以代码为准。
- `docs/design/ASSET-LINK-UI-2026-12-11.md`：资产链接 UI 的既有设计；本文 §4/§6 与其一致（"就绪一句 + 详情"），差异是把"四态"与"示例图级计划"补进来。
- `docs/design/E2E-ACCEPTANCE-2026-12-11.md`：远端/网关现状的权威证据来源（本文 G 列引用其行号）。
- `docs/design/USER-ACTION-MATRIX-2026-12-11.md`：同样核验用户动作，但其快照写 `HEAD 2df7c77f` + "工作树干净"，与本文件口径（`05ede99d5` + 47 项未提交改动）不一致；引用其数字前先对齐工作树。
