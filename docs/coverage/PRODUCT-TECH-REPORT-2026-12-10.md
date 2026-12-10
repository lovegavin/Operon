# Operon 6.0.0 产品技术报告（供 owner 审计）

- 日期：2026-12-10
- 仓库快照：审计基线 commit `39658fa417969277eab43bf26a0405aa3350f010`（完整 40 位 sha 记录在 `docs/coverage/HANDOVER-2026-12-10.md` §0；r12 审计的目标提交）
- 状态：架构与计划已冻结为 2.4，五份协议已冻结；实现从 M1 开始
- 关联文档：`docs/coverage/HANDOVER-2026-12-10.md`、`docs/design/sandbox-capsule.md`、
  `docs/design/protocols/`、`docs/design/test-spec-desktop.md`、`docs/design/test-spec-sandbox.md`、
  `docs/coverage/AUDIT-CLOSURE-2026-12-10.md`

本报告只陈述可核对的事实：每条结论都能在仓库中找到文件与行号，或者被明确标为"计划中"及其里程碑。
不存在"已实现但未验证"的表述。

---

## 1. 产品定位

Operon 是一个面向科研工作流的桌面 + 远端执行平台：用户在图形界面上编排算子图，平台把图、
参数、输入数据与执行环境冻结成一个可复现的"沙箱胶囊"（capsule），在本地或远端执行，并把每一步
的进度、证据与结果以可审计的方式写回。目标用户是需要在多台机器（Windows 桌面 / Linux 服务器）
上重复科研计算、又必须能证明"这次结果确实是这个图、这份环境、这批输入跑出来的"实验室与团队。

6.0.0 的核心变化不是功能数量，而是**契约化**：把"安装/升级/环境/资产/沙箱/回执/远端"六件事
写成可检查的协议与测试规格，再按里程碑实现。旧 6.0.0 产物（payload/installer/tag）已作废，
不作为本次交付。

---

## 2. 五个核心概念

| 概念 | 定义 | 不变量 |
| --- | --- | --- |
| 环境（environment） | 一组依赖的可复现解析结果，落盘为 `environment.lock.json`；EnvironmentStore 有 generation 与 lease | 环境是"锁"而不是 venv；同 generation 的锁文件逐字节一致 |
| 资产仓库（asset store） | 应用外部的 `Operon-assets/`：解释器池、wheel/sdist、模型与数据资源，带签名清单与配额/GC | 池内容只能由签名清单进入；`uv` 与网络安装被禁止 |
| 沙箱胶囊（capsule） | 一张图的冻结执行单元：`manifest.json` + `graph.json` + `inputs/` + `operators/` + `environment.lock.json` | 身份由五摘要派生（`sbx1_…`），胶囊不包含自身哈希；执行前逐项校验 |
| 槽（slot） | `slots/<slot_abi>/<slot_version>/`：执行器代码 + 只读 SDK 切片 + shims + manifest | SDK 归槽所有；缺失或哈希不符即 `needs_slot`，不回退到应用源码 |
| 回执（receipt） | `.operon/receipt/events.log`：单写者 append-only 事件链 + `anchor.json` epoch CAS | 任何写入都要与 anchor 的 `(epoch, head_seq)` 比较；进度只由执行器写 |

---

## 3. 系统架构

```
桌面壳（Electron/React）── HTTP /api/v1 ─┐
CLI（operon ...）─────────────────────────┼── 应用服务（application/control_api）
MCP（operon mcp，能力受控）───────────────┘        │
                                                   ├── 工作流引擎（graph compiler、job runner）
                                                   ├── 环境服务（EnvironmentStore、lease、lock）
                                                   ├── 资产服务（operon/assets，签名、下载、配额）
                                                   ├── 沙箱服务（capsule builder、slot、receipt）
                                                   └── 远端（remote client / server、段传输）
本地执行：每个运行 = 一个沙箱进程（slot_main）       远端执行：远端 executor 持同一份胶囊协议
```

- **能力注册表**（`operon/capabilities/index.json` + 四个适配器，M4 交付；本 checkout 尚无该目录）保证同一能力在 UI / HTTP / CLI / MCP
  的可见性与错误码一致；四端不一致由一个 parity 测试拦截。
- **单一版本轴**：`slot_abi`、`sandbox_schema`、`remote_protocol` 三个 major 协议版本，任何破坏性
  变更必须升 major；冻结文件 `docs/design/protocols/freeze.json` 记录五份协议的 sha256。
- **M1-0 门禁**：`scripts/check_protocol_status.py` 校验协议与设计哈希；它只做哈希比较，签名是人工
  步骤（报告与交接文档均如此声明，不夸大为"自动签名验证"）。

---

## 4. 安装、升级与卸载

### 4.1 目录布局

```
<install parent>/Operon/            APP_ROOT
├── versions/<ver>-<sha12>/         每代程序；升级成功并验证后删除被替换的旧树
├── slots/<slot_abi>/<slot_version>/  槽（M3 起打包）
├── current                         指向当前版本的 junction/switch
└── data/
    ├── installation.json           安装回执（receipt；locator 是 APP_ROOT/.operon-install.json）
    ├── library/                    稳定库（含 environments/）
    └── environments/               环境锁与解包结果
Operon-assets/                     资产仓库（APP_ROOT 之外）
workspace/                         workspace（APP_ROOT 的兄弟）
```

### 4.2 安装与升级语义

- 全新安装：冲突检查（`ValidateConflict`，含 `data`）→ 暂存 `.install-<guid>` → 校验 payload →
  写 locator（含 profile、`workspace`、`home`，M2.5 起）→ 提升 `versions/<ver>-<sha12>` →
  切换 `current` → 快捷方式/注册表/卸载器 → 回执。
- 升级：读旧回执（新路径 → legacy 路径）→ 复制备份到 `data/.installation.previous.json` →
  断开 agent → 准备旧树（**5.x 无回执的 owned 树也保留**，不再先删后装）→ 迁移 library/workspace/
  environments（每个迁移要么完成要么可回滚）→ 冻结新版本 → 失败时恢复回执/locator/current 并
  删除自建暂存；成功后删除被替换的旧版本树（只保留当前版本；失败时才保留旧树回滚）。
- 卸载：默认保留 `data/library`、`data/environments`、workspace 与资产仓库，只删程序；`--purge-data`
  才清数据。迁移环境必须在 `CleanVersion` 之前完成（`InstallEngine.cs:818` vs `:796`），失败即中止，
  不出现"程序已删、数据迁移报错"的顺序错误。

### 4.3 已知缺口（计划中，不是已实现）

- workspace 兄弟化已落到 `installer/InstallEngine.cs:456-469` 与 `operon/installation.py:309-327`；
  `test_sibling_workspace_resolves` 与默认 sibling 解析均已转绿（M2.5）。
- workspace 迁移的备份/标记/重试/回滚在 M2.5 完成；现在只有"计划中"的契约描述。
- stock 5.12.67 升级在代码上改为非破坏升级并在成功后删除替换树；F2b 尚需 Windows 真机回执（`not_run`）。

---

## 5. 算子库与资产

- 算子库使用 v3 协议：字面量代码 + 独立参数 JSON + 邻接 Markdown；模板路由与 sidecar 在
  `library/seed/` 内，应用代码在 `library/seed/` 之外。
- 库的发布是独立版本线（`library-v<version>`），6.0.0 记录精确库源码；库清单带 Ed25519 签名，
  资产仓库只接受签名清单内的条目（密钥轮换/吊销/floor 在 M1）。
- 解释器不再用 `uv`/网络安装：`operon/assets/interpreter.py` 从签名清单解析解压到
  `Operon-assets/interpreters/`，环境由 `environment.lock.json` 绑定到解释器与 wheel 集合。
- 算子切片：按 `manifest.operators` 抽源码 + 参数 + 文档进胶囊 `operators/`，导入审计阻止
  引用应用 `src/`（`tests/test_slot_import_audit.py`，M3 用例）。

---

## 6. 沙箱胶囊协议（CAPSULE-MANIFEST-v1 + RECEIPT-STATE-v1）

### 6.1 胶囊结构与身份

- 单一 plan 树：`manifest.json`（身份、摘要、平台、算子文件清单、输入清单）+ `graph.json`
  （图与参数）；**没有** `sandbox.json`，**没有** `.sha/` 目录（D17）。
- 五个摘要：`plan_sha256`、`content_sha256`、`archive_sha256`、`tree_sha256`、`step_sha256`；
  胶囊 id 由 `plan_sha256`（不变量部分）派生为 `sbx1_` + 完整 64 位十六进制；
  `content_sha256`（实际字节）只记录、不参与身份，避免自指；`sdk_sha256` 是槽/资产摘要，
  不属于胶囊摘要集。
- 导入校验：摘要逐项比对；未在 `manifest.inputs` 中的文件拒绝（`input_undeclared`）；
  路径必须落在 plan 根内（`capsule_path_rejected`）；归档拒绝重复成员、绝对路径、`..`、链接
  与解压炸弹（CAPSULE §5）。
- 信任级别：`built-local`（本机构建）→ `imported`（校验通过）→ `returned`（远端返回，可
  `quarantined`/`repaired`）；级别随证据写入回执，不因来源自动升级。

### 6.2 回执与恢复

- 行格式：`{v, seq, ts, epoch, executed_by, holder, step_id, attempt, state, input_sha256,
  output_sha256, tree_sha256, effect, prev_sha256, sha256}`；step 状态
  `dispatched|started|effect_begin|effect_committed|succeeded|failed|cancelled|interrupted|
  recovery_required|superseded`；run 事件 `run_started|run_completed|run_failed|run_cancelled|
  run_superseded`（`step_id:null`）。
- `anchor.json` 保存 `{capsule_id, epoch, head_seq, head_sha256, holder, updated_at}`；写者以
  `(epoch, head_seq)` CAS 推进；旧 epoch 写入被拒（`receipt_stale_epoch`）。只有当前 holder 写
  事件；本地应用不写步骤事件，仅在接管/取消时写 `run_superseded`。
- 恢复：取"最长一致前缀"；`effect_begin` 未 `effect_committed` 的步骤标 `recovery_required`，
  恢复需显式 `resume_unsafe_effect` 决定（绝不自动重放）；`cancel_requested` 在步骤边界生效，
  取消后仍未写 `effect_committed` 的步骤标记 `cancelled`。

---

## 7. 槽与 SDK（SLOT-ABI-v1）

- 槽目录：`slots/<slot_abi>/<slot_version>/{manifest.json, operon_slot/, sdk/operon_sdk,
  sdk/shims}`；manifest 含 `slot_abi`、`slot_version`、`sdk_version`、`sdk_tree_sha256`、
  `shim_roots`（以及执行要求）。
- 胶囊 `manifest.json` 声明 `sdk.required_sdk_sha256`；执行前比对槽 SDK 的 `sdk_tree_sha256`，
  不一致返回 `needs_slot`（协议错误码为 `needs_slot` 或 `sdk_slice_incomplete`），**绝不**静默回退到应用内 `src/`。
- 兼容层：`sdk/shims/` 提供 `src.*`/`operon.*` 旧导入的最小映射；库 CI 用 SDK 切片对全部算子做
  import 冒烟（M5 门禁）。D14 已删除 `--embed-sdk` 变体，胶囊不携带 SDK。

---

## 8. 远端执行（REMOTE-CAPSULE-v1）

- 胶囊传输：`HEAD` 拿大小 → 计划分段（`size < 32 MiB` 或链路速率 < 4 MiB/s 或 RTT > 300 ms 走单流；
  否则 `segments = clamp(ceil(size / 64 MiB), 2, 8)`，`chunk = ceil(size / segments)`）→
  `PUT ?offset&final` 每段重试/校验，超时重排队；失败细分 `transfer_plan_invalid`、
  `transfer_segment_mismatch`。
- 执行：远端 executor 以槽执行，写自己的回执；返回胶囊时带 `content_sha256` 与回执链；
  应用校验后标记 `returned`，不信任远端自报的进度。
- 能力与矩阵：远端 `sandbox_version`、`slot_abi` 列表必须匹配；环境矩阵覆盖 20 类远端 /
  11 类本地（SBX-110 权威；TC-DSK-143 与它一致）。
- 今天：远端执行代码在（`operon/remote/`），但胶囊协议未实现；6.0.0 不含远端沙箱（M5，6.1.0）。

---

## 9. 安全与完整性门禁（CF-1…CF-22）

CF 的唯一定义、里程碑归属与夹具要求见 `docs/design/sandbox-capsule.md` §17 与
`HANDOVER-2026-12-10.md` §2；本报告不复制表格，避免出现第二份事实。判据是
「期望结果（协议错误码或 OS errno）+ 无部分树」，不是「没有崩溃」。
`scripts/check_protocol_status.py` 只守协议哈希，安全行为由 CF 测试守。

---

## 10. 测试与质量

- 规格：`test-spec-desktop.md` 123 行用例（安装/升级/库/恢复/更新/代理/同版本升级/单实例/拓扑/E2E）；
  `test-spec-sandbox.md` 107 行（90 个基础用例 + 11 行矩阵 + 2 安全 + 1 资产链接 + 3 安全/版本），
  另含攻击矩阵。
- 纪律：先红后绿；红例只作为历史审计证据保留，转绿后由 `AUDIT-CLOSURE` §10 记录；禁止 xfail 掩盖。
- 证据（当前提交 `39658fa41`）：
  - `python3 -m pytest`（assets/capsule/CF/archive/stable-roots/restore/plan/guard 共 19 个文件）→ **107 passed**；
  - `scripts/check_protocol_status.py` → `PASS protocol status 2.4`（approval commit `2a31a6351cdc`，
    design commit `7d6dc31394cb`，分属两个提交）；
  - `scripts/check_version_consistency.py --strict` → `version consistent: 6.0.0` 且
    `protocols consistent: 2.4 (5 frozen)`（五哈希 + 槽集合 + N/N-1）；
  - `scripts/guard_api.py`、`guard_adversarial.py`、`guard_release.py` 均 PASS（r10 提交上实测）。
- 平台限定：所有验收只走平台接口（HTTP/CLI/MCP/UI），不得手工改产物、不得用本地脚本直写
  安装树；错误注入的唯一豁免是桌面 §3.3 的受控故障用例。
- 证据：每次发布把 `docs/evidence/<version>/` 的日志、哈希、回执、截图提交；规格要求
  `command/status/expected/assertions` 四要素。

---

## 11. 6.0.0 范围与门禁（D15，owner 已批准）

| 里程碑 | 内容 | 估算 | 出口门 |
| --- | --- | --- | --- |
| M1 资产与锁 | 资产仓库、签名/吊销/配额、无 uv 解释器池、environment.lock 生成、`versions/<ver>-<sha12>` 解析 | 10–14 dev-days | CF-2/5/8/9/10/11/12/18/19(资产半)/21/22 绿；M1-0 冻结门 PASS |
| M2 胶囊构建 | manifest+graph、五摘要、JCS、`.sha/` 移除、归档安全、输入迁移 | 8–12 | CF-1/4/13；归档测试转绿 |
| M2.5 桌面壳+安装器 | workspace 兄弟迁移、stock 5.12.67 非破坏升级、恢复接口、卸载顺序、单实例/多根拓扑 | 10–14 | TC-DSK-072 + sibling 测试绿；F1/F2/F3/F5/REL-F2b 真机回执绿 |
| 6.0.1 M3 槽/回执 | 槽构建、SDK 切片、回执链/锚、fencing、恢复、效果窗 | 10–14 | CF-6/7/14/15/16/19(步骤半) |
| 6.0.1 M4 本地壳 | 沙箱 UI/API、能力注册表、parity | 12–16 | capability parity；CF-20；F4/F6 不在 6.0.x 门禁（6.1.0 前必须记录 red） |
| 6.1.0 M5 远端 | 远端胶囊、令牌/分段、executor parity、20/11 矩阵 | 15–20 | CF-3/17；远端 E2E |

- F1 安装器中断、F2 升级/回滚、F3 profile 重建、F5 恢复以及 REL-F2b（stock 5.12.67 非破坏升级）是 6.0.0 门禁；F4 远端执行与 F6 磁盘满/并发 operd 是 6.1.0
  门禁，6.0.0 期间必须记录为红，而不是“跳过”。
- 发布标签：旧 `v6.0.0`（7488644）不移动，作为失败线的历史；新 release 由 owner 指定标签（D18）。

---

## 12. 当前状态与风险（诚实清单）

1. **代码状态（HEAD `39658fa41`）**：M1/M2/M2.5 的代码已实现并提交（`7d6dc3139`），不再是骨架——
   `operon/assets/`（签名清单、floor/撤销、配额、GC、解释器、环境锁）、`operon/capsule/`
   （identity、路径、摘要、编码、输入迁移、构建、校验）、`installer/` 的 workspace 迁移、
   升级成功后删旧树、卸载顺序、单实例租约与多根拓扑、`scripts/desktop_fault_harness.py`
   （f1/f2/f2b/f3/f5）、`POST /api/v1/libraries/restore` 均已落盘并有测试。
2. **验证状态**：107 项目标测试通过；协议门与版本一致性 strict 通过；三份 guard 在 r10 提交上 PASS。
   native 安装器套件在 Windows 构建上达到 106 PASS，最终候选发布前需再复跑一次。
3. **审计状态**：r10（doc/plan/test/code）对 `d8024faa3` 全部 REJECT，已由 `7d6dc3139` 逐条修复并
   重新签批；r11 四路审计正在 `39658fa41` 上复核，报告写入 `docs/coverage/audit-*-r11-2026-12-10.md`。
4. **未完成、且不能宣称完成**：
   - 真机 E2E（§4.5 的 TC-DSK-330..338：更新、代理、算子库、MCP、服务器、31 环境、≥5GB link、双端真实任务）；
   - REL-F2b（stock 5.12.67 → 6.0.0）在 Windows 上转绿；F1/F2/F3/F5 的 Windows 真机回执；
   - release payload/setup 构建与 `scripts/verify_published_assets.py`；
   - Ed25519 私钥接入 CI 的签名仪式（当前 keyring/floor/吊销流程已实现并可离线签名）。
5. **旧线产物作废**：`D:\release-assets\6.0.0` 与 `OperonBuild\rel600` 的 payload/installer 是
   r10 之前构建，不再作为发布候选；README 只保留“6.0.0 架构版”事实。
6. **环境矩阵**：20 远端 / 11 本地的矩阵目前是规格定义，尚未实际执行；6.0.0 发布前必须先跑完
   §4.5，E2E 是唯一执行入口。

---

## 13. 如何审阅本报告

1. 对照文件：先看 `HANDOVER-2026-12-10.md` §1–§4 决策与里程碑，再看 `sandbox-capsule.md` §3–§7
   与五份协议，再看两份测试规格与 `AUDIT-CLOSURE`。
2. 复现门禁：`python3 scripts/check_protocol_status.py` 应 PASS 2.4；修改任一协议会变红。
3. 复现红态：`python3 -m pytest tests/test_archive_extraction.py -q` 应 5 failed；
   `tests/test_stable_roots.py` 中 sibling 用例 today red。
4. 检查诚实性：任何"已实现"表述都应能在 `installer/`、`operon/` 找到代码；否则必须带
   "planned/Mx" 标记（本报告与 handover 均按此规则写）。

---

## 14. 附录

### 14.1 决策表 D1–D18

D1–D18 的唯一定义见 `docs/design/sandbox-capsule.md` §22；本报告不复制表，避免编号错位。

### 14.2 术语

- slot_abi / sandbox_schema / remote_protocol：三个 major 协议轴。
- generation：EnvironmentStore 的环境锁代次；同代次锁文件逐字节一致。
- effect window：`effect_begin` → `effect_committed` 的区间；恢复时用于判定重跑或人工处理。
- CF-n：安全/完整性门禁编号；SBX-nnn / TC-DSK-nnn：测试规格用例编号。

### 14.3 文档地图

| 文档 | 作用 |
| --- | --- |
| `HANDOVER-2026-12-10.md` | 新对话开工入口：决策、里程碑、规则、审计状态 |
| `sandbox-capsule.md` + `.zh-CN.md` | 架构主文档（2.4） |
| `protocols/*.md` | 五份冻结协议 |
| `test-spec-desktop.md` / `test-spec-sandbox.md` | 可执行验收规格 |
| `AUDIT-CLOSURE-2026-12-10.md` | 逐 ID 审计闭环台账 |
| `docs/coverage/audit-*`、`arch-review-*` | 历史审计证据 |
