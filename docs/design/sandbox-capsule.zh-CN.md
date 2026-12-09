# 沙箱胶囊与执行协议（Operon 6.0.0 设计）

状态：第 2.4 版（2026-12-10）。SDK 归槽（D11）。规范配套文件在 `docs/design/protocols/`；签署前实现保持暂停。

2.1 的改动：新增哈希覆盖规范（第 7.1 节）；槽入口独立（`slot_main.py`，`sys.path` 不含应用源码）；回执带 fencing 写者与 `cancel_requested` 路径；恢复改为“最长一致前缀”，已验证步骤绝不重跑；传输有大小与停滞限制；`link` 资源不可移植；环境锁记录解释器与依赖指纹；兼容矩阵新增 build 严格性与池版本行；M1 以五份协议 2.4 版冻结开始（D6）。

关联：docs/coverage/HANDOVER-2026-12-09.md（第 5、7 节）、docs/design/agent_working_notes.md。

## 0. 范围

应用（“壳”）包含 UI、HTTP、CLI、MCP 入口，算子库与池管理，沙箱回执与运行槽。算子库是独立产品、独立发版。胶囊是纯数据；运行槽在本地或远端执行它，不需要安装算子库。

任何两端之间的兼容性只由三个协议 major 决定；应用版本与算子库版本都不构成门槛。

## 0.1 配套的规范文件

五份协议规范与本文件同时签署：

- `protocols/CAPSULE-MANIFEST-v1.md` — 身份、路径语法、规范化编码（第 5–7 节）
- `protocols/RECEIPT-STATE-v1.md` — 回执、租约、fencing、恢复（第 11–12 节）
- `protocols/SLOT-ABI-v1.md` — 槽运行时、SDK 切片、步骤 I/O（第 11 节）
- `protocols/REMOTE-CAPSULE-v1.md` — 接收、预留、自适应传输、回传（第 13 节）
- `protocols/ASSET-MANIFEST-v1.md` — 资产仓库（由“池”更名）、签名、解释器（第 10 节）

冲突时以协议为准，直到本文件下一次修订。

## 1. 术语

| 术语 | 含义 |
| --- | --- |
| 壳 | 本代码：API 入口、池、回执、运行槽。 |
| 运行槽 | 随应用版本树发行的可信宿主组件，负责物化环境并执行步骤。 |
| 算子库 | 独立发行的算子包、sidecar 与声明。 |
| 沙箱 | 保存一张图的冻结输入、参数、算子源码、环境锁与输出的目录树。 |
| 胶囊 | 沙箱的可移植归档。 |
| 回执 | `events.log`：唯一进度通道。 |
| 环境锁 | 某一步所需的精确解释器、依赖与资源。 |
| 池 | 解释器、依赖、资源的内容寻址仓库，由多个胶囊共享。 |
| 信任域 | 允许交换沙箱的参与者集合；默认单操作者，多租户需要 L2 隔离（第 17 节）。 |

## 2. 版本向量

| 向量 | 通俗含义 | 谁声明 | 不匹配时 |
| --- | --- | --- | --- |
| `APP_VERSION` | 壳的版本 | 安装包 | 只告警 |
| `SLOT_ABI`（major） | 插头形状：算子如何被调用、`operon_sdk` 符号表、form/内存传递、artifact、错误、日志 | 槽声明支持；沙箱声明需要 | 拒绝：`needs_slot` |
| `SANDBOX_SCHEMA`（major） | 集装箱规格：`manifest.json`、`events.log`、`.sha/` 字段 | 沙箱按它写；槽按它读 | 拒绝：`schema_mismatch` |
| `REMOTE_PROTOCOL`（major） | 握手、预约、传输、轮询、取消 | 两端各声明 | 拒绝：`incompatible` |
| `SDK_VERSION` | `operon_sdk` 的 API 小版本 | SDK 快照或槽 | 仅诊断；major 已折进 `SLOT_ABI` |

**槽属于应用，不属于池。** 一棵版本树可携带多个 ABI major，使升级后老胶囊仍可运行：

```
<APP_ROOT>/versions/<APP_VERSION>-<sha12>/slots/<slot_abi>/<slot_version>/
```

安装包带上仍支持的全部 ABI major，每个 major 带最高 minor。同一 major 内槽的变化必须可加（additive）；沙箱可为复现锁定 preferred minor，缺失即报错。

四个协议值只有一份来源（`operon/version.py`，经 `operon_version` 暴露），`scripts/check_version_consistency.py` 覆盖它们并校验 N/N-1 兼容矩阵。

## 3. 目标、非目标与信任模型

目标：胶囊自包含；任何兼容槽都能运行；壳只通过回执观察进度；本地与远端共用布局、回执格式与传输；槽与库独立于壳的版本节奏。

非目标：6.0.0 做容器级隔离；取代算子库发行流程；永久保留每次运行（保留策略显式且有上限，见第 10 节）。

信任模型：

| 编号 | 资产 | 信任假设 | 威胁 | 主要控制 | 门禁 |
| --- | --- | --- | --- | --- | --- |
| T1 | 胶囊内容 | 不可信 | `operators/`、`sdk/` 携带恶意代码执行宿主命令 | 执行前哈希校验、sdk 只读白名单、槽仅在算子子进程内运行胶囊代码；多租户前必须 L2 | M3/M5 |
| T2 | 池制品与元数据 | 半可信 | 代理/镜像同时替换制品与哈希 | Ed25519 签名清单、应用内置公钥、强制 TLS、主机白名单、降级下限、吊销列表 | M1 |
| T3 | 远端 accept token | 秘密 | 泄露/重放 | 32 字节随机、TTL ≤10 分钟、一次性、绑定胶囊 sha 与字节数、恒定时间比较、不落日志 | M5 |
| T4 | 归档解包 | 恶意字节 | 路径穿越、符号链接、设备节点、炸弹 | 安全解包器、拒绝绝对路径与 `..`、禁止链接、压缩与解压双重限额 | M2/M5 |
| T5 | 回执 | 完整性 | 伪造进度、双写 | 带 fencing token 与心跳的租约、单调 seq、逐步 sha 链、可选签名头与本地锚点 | M3 |
| T6 | 磁盘/CPU | 共享 | 资源耗尽 | 单工作区与全局配额、低水位 GC、ENOSPC 预检、并发上限 | M1 |
| T7 | 版本 | 已部署状态 | 静默降级 | 新 schema 的胶囊被旧壳拒绝；运行中的树不被裁剪 | M4 |

## 4. 本地布局

```
<安装父目录>/
  Operon/                         APP_ROOT（可删除）
    versions/<APP_VERSION>-<sha12>/
    current -> versions/...
    data/installation.json
    data/library/
    data/environments/<name>/environment.lock.json
    data/logs/
  Operon-assets/                    池（卸载默认保留）
    interpreters/<tag>/<build>/
    dependencies/<ecosystem>/<name>/<version>/<sha256>/
    resources/<name>/<sha256>/
    index/
  workspace/                      用户数据（安装/升级/卸载都不动）
    sandboxes/<sandbox_id>/
    .studio/
```

池必须放在 `APP_ROOT` 之外：胶囊和运行中的槽依赖它，删除应用不能把运行能力一起带走。安装器默认目标 `%LOCALAPPDATA%\Programs\Operon Studio`；`--install-dir` 可移动 `APP_ROOT`，池随同一父目录。

升级只切换 `current`；默认保留上一棵版本树用于回滚；正在被槽使用的树会被 pin，绝不裁剪。

## 5. 工作区与沙箱

工作区是用户可见的工作区域，也是 `.studio/`（任务、提交、工作流、配置）的所在。沙箱不是隐藏的任务目录，而是 `workspace/sandboxes/<sandbox_id>/`，冻结一张图的输入、参数、算子切片与环境锁。槽运行它；胶囊本身不启动任何东西。删除或升级应用不影响已有沙箱。

## 6. 胶囊目录

```
sandboxes/<sandbox_id>/
  manifest.json           计划：图、步骤、槽引用、环境锁、sdk 摘要
  operators/<pkg>/       算子源码与 sidecar，平台中立
  params/<step>/
  inputs/<node>/         Reader 输入（构建期复制）+ inputs.json
  runs/<NN>-<op>/        outputs/、result.json、memory.json
  tmp/
  .operon/receipt/       events.log（追加式，唯一进度事实）
  .operon/control.json   cancel_requested、epoch（只由应用写）
```

`manifest.json` 字段：`schema`、`graph`、`steps[]`（`id`、`operator`、`slot_id`、`environment`、`platforms`、`params`）、`slot_refs`、`environments{lock_id: {name, python_tag, dependencies[], resources[], platforms}}`、`operator_release{name, version, sha256}`、`protocol{sandbox_schema, required_slot_abis[], required_sdk_sha256, remote_protocol, asset_manifest_seq}`、`assets{name: sha256}`、`created_at`。它不含自身哈希，也不含回执。SDK 不属于胶囊内容：随槽提供，胶囊只声明所需构建（第 7、11 节）。

## 7. 身份、回执、租约与恢复

规范：`protocols/CAPSULE-MANIFEST-v1.md`（身份）与 `protocols/RECEIPT-STATE-v1.md`（事件、租约 epoch、恢复）。

身份在胶囊之外。应用按固定顺序对 `manifest.json`、`operators/`、`params/`、`inputs/` 计算 `plan_sha256`（排除 `runs/`、`tmp/`、`.operon/`，见 CAPSULE-PATH-v1）；`capsule_id = "sbx1_" + plan_sha256`。胶囊不存自己的期望哈希，自指死结消失。回传胶囊记录观测到的 `content_sha256`：仍等于 `plan_sha256` 时所有已记录哈希继续有效，否则以 `capsule_content_violation` 隔离，绝不静默改写身份。身份与信任记录（`local-built`/`imported`/`returned`/`repaired`）、`anchor.json`、`lease.json` 与本地回执分片位于 `<workspace>/.studio/capsules/<capsule_id>/`。

校验发生在执行前：执行器在每一步前重算 `operators/`、`params/<step>/`、`inputs/<step>` 的计划摘要，不一致以 `capsule_identity_mismatch` 拒绝；同时校验槽的 `sdk/` 树哈希必须等于 `protocol.required_sdk_sha256`，否则 `needs_slot`。6.0.0 没有“每步树哈希”；进度与完成都是回执事件，唯一的执行哈希是 `result_sha256`（规范 `result.json` 载荷的 sha256，见 RECEIPT-STATE-v1）。2.1 版的 `HASH-COVERAGE-v1` 撤回。

回执：`.operon/receipt/events.log`，追加式，每行一个事件，用 `prev_sha256` 串联；`control.json` 保存 `cancel_requested` 与当前 `epoch`。应用是唯一写者，槽通过执行器请求追加。事件：`capsule.initialized`、`run.queued`、`run.started|interrupted|resumed`、`step.started`、`step.finished|failed|skipped`、`run.cancelling|cancelled|failed|completed`、`capsule.returned`、`capsule.quarantined`、`capsule.repaired`、`capsule.pruned`，以及声明外部副作用时的 `effect.begin|committed`。

租约与 fencing：每个 epoch 单写者。`anchor.json` 以 `(state, epoch, events_sha256)` 比较并推进 `epoch`，过期 epoch 不能再提交。持有者心跳；接管是显式迁移：冻结旧 epoch、校验链、把运行转为 `interrupted`。同一时刻最多一个活跃 epoch。

状态：`initialized`、`queued`、`running`、`interrupted`、`waiting`、`cancelling`、`cancelled`、`failed`、`completed`、`quarantined`。

恢复：从最长一致前缀继续；其后步骤标 `unverified` 并重跑，不删除，已验证步骤绝不因后面断裂而重跑。声明了外部副作用的步骤若停在 `effect.begin` 与 `effect.committed` 之间，绝不自动重放，必须显式 `resume_unsafe_effect`。取消：活跃 epoch 的执行器追加 `run.cancelling` 并保证其后不再出现 `step.finished`；本地取消向远端持有者发请求，远端不可达时应用只写 `cancel_requested`，绝不写 `cancelled`。

`run.started` 记录 `executed_by {app_version, slot_abi, slot_version, sdk_sha256}`，审计可回答“谁跑了什么”。该链只证明内部一致性；外部锚点是 M5。

## 8. 输入迁移

对冻结图中的每个 Reader 输入，壳按用户一次性选定的输入根解析路径，把被引用的文件或目录复制到 `inputs/<node>/`；符号链接按内容解析。复制时计算 sha256（现有 `storage/inputs.py` 只比较 mtime 与大小，不能当摘要用），并写 `inputs.json` 记录来源、大小与 sha256。上游 artifact 不复制，在沙箱内产生。输入根之外的路径直接拒绝，不静默复制。旧工作区输入在迁移时走同一套解析，因此不存在单独的“来源判定”启发式。

## 9. 算子切片与平台

冻结图决定需要哪些算子包。构建器只把这些包与 sidecar 复制进 `operators/`，并记录每个文件的 sha256。算子源码平台无关，只存一份。

平台规则出现在三处：`operators/<pkg>/platforms.json`、`environments[lock].platforms`、`steps[].platforms`。平台相关二进制、原生依赖与数据放在池里，按 tag 与 sha256 寻址。槽无法支持的步骤以 `unsupported_platform` 失败，绝不静默跳过。仅 Linux 的算子发行可在 Linux 远端运行；Windows 壳报告限制并提供远端路径。

增加 `platforms` 会改动任务清单 schema、catalog 与 `require_files` 校验；这项工作属于 M2，必须随旧清单迁移一起交付。

## 10. 资产仓库（原“池”）、签名清单、锁与配额

规范：`protocols/ASSET-MANIFEST-v1.md`。

所有可下载制品共用一份清单：

```json
{"kind": "interpreter|dependency|resource",
 "id": "...", "version": "...", "tag": "cp311|cp310",
 "platforms": ["windows-x64", "linux-x64"],
 "urls": ["official", "mirror"],
 "sha256": "...", "proxy": "app"}
```

清单完整性：清单由应用内置公钥验证的 Ed25519 签名保护，使用任何 URL 前先校验其规范化 JSON 签名。`urls` 必须命中主机白名单，全程强制 TLS，HTTPS 代理只能走应用代理；签名清单带降级下限与吊销列表，拒绝更旧或已吊销的制品。`link` 资源只能指向算子批准的根目录，并用 `realpath` 包含检查。它不可移植：引用它的胶囊会记录 `requires_host_paths`，目标机器没有同一路径时以 `unsupported_resource` 失败，而不是静默解析。需要跨机传输时，先把链接数据物化为内容寻址的资源。

下载走应用代理，按 `urls` 顺序尝试，尽量续传，使用前校验 sha256，先落到 `.part`。

环境模型：健康环境只有一种定义——EnvironmentStore 的 generation lock（`operon/environment_store/service.py`），对外表现为 `environment.lock.json`。现有 `data/environments/<name>` venv + `receipt.json` 变成兼容适配器，不构成第二套语义。一个胶囊可引用多个锁，每步指定自己的锁，因此一张图可混用解释器与依赖集。每个锁记录解释器 id 与构建 sha256、python tag、完整依赖指纹（名称、版本、轮子 sha256）与资源 sha；只写 python tag 的锁在执行时直接拒绝。

配额与保留：默认单工作区字节与 inode 上限、全局池上限、触发 GC 的低水位，以及构建/安装前的硬预检。运行中与 pin 住的沙箱永不被回收；完成的胶囊默认“保留 pin + 最近 N 个（N=20）”，可配置。ENOSPC 必须以可操作的错误失败，绝不留下半成品胶囊。

## 11. 单步执行

规范：`protocols/SLOT-ABI-v1.md`。

槽永远不在胶囊内，也不向胶囊注入应用代码。

1. 读 `manifest.json`，解析该步的算子、锁与平台。
2. 校验胶囊（第 7 节），再从资产仓库物化环境；缺条目立即失败。步骤入口是独立的 `slot_main.py`，只依赖标准库、`operon_slot` 与槽自带的 `sdk/`（`operon_sdk` 及其 `src.*`/`operon.*` shim）；槽在自身 `sdk/` 树哈希等于 `protocol.required_sdk_sha256` 前拒绝执行，且必须通过“干净环境、`sys.path` 无应用 `src/`”的 ABI 测试。
3. 把算子源码解到临时工作目录。
4. 提供 `params/<step>/` 与输入（Reader 输入及上游输出）。
5. 在槽的隔离解释器中执行算子。
6. 写回 outputs、`result.json`、`memory.json`；计算 `step_sha256` 与累计胶囊哈希；追加链并推进游标。
7. 失败写 `step_failed` 并停止，后续步骤不执行。

进度在每步开始与结束各原子写一次。槽的 `sdk/` 只允许在算子子进程内以只读方式加载；应用监督代码永不 import 胶囊内容，胶囊也绝不提供 SDK 代码。

## 12. 恢复与取消

- 启动时 `running` 回执转为 `interrupted`。槽在续跑前校验全部已记录的 `sandbox_sha256` 与每个 `steps/*/.sha256`。
- 从“最长一致前缀”续跑。之后的步骤标 `unverified`，不删除，只重跑这些步骤；已经一致的步骤绝不因为后面断裂而重跑，避免重复已确认的副作用。
- 重跑前从 `params/` 与 `memory.json` 重建步骤内存。运行期缓存与产物不在 `memory.json` 中，因此续跑从步骤边界重放，绝不从步骤中途续；有非幂等外部副作用的算子必须声明。
- 取消：只有租约持有者能写 `cancelled`。本地取消向远端持有者发请求；远端不可达时本地只写 `cancel_requested`（绝不写 `cancelled`），下次连通再对账。

## 13. 远端执行

规范：`protocols/REMOTE-CAPSULE-v1.md`。

远端需要：同样的槽实现、可写的池存储、胶囊存储。不需要算子库，也不需要工作区。

1. 握手：`{app_release, slot_abi, required_sdk_sha256, sandbox_schema, remote_protocol, required_assets[], capsule_sha256}`；远端应答 `ready`、`needs_assets`、`needs_slot` 或 `incompatible`。
2. 预约：接收方返回 `{accept_id, accept_token, max_bytes, expires_at}`。token 为 32 字节随机、一次性、TTL 不超过 10 分钟、绑定胶囊 sha 与字节数、恒定时间比较、绝不落日志；staging 路径留在服务端。
3. 传输：自适应分段传输（REMOTE-CAPSULE-v1 第 3 节）。发送方先做一次短计时探测，按实测带宽选择 2–8 个大小相近的并行分段（下限 64 MiB）；吞吐变化超过 30% 或某段停滞时重排分段计划；每段用 HTTP `Range` 在既有分块 `TransferStore`（offset、`chunk_sha256`）上续传。每段带自己的 sha256，整包带 `archive_sha256`；禁止整包单消息传输。每次接收都强制 `max_bytes`、停滞超时、失败清理 `.part`，并以 `archive_sha256` 为键做幂等重试。128 MiB 限制仍只约束 JSON 控制消息。
4. 安全解包：拒绝绝对路径、`..`、符号链接、硬链接、设备节点与 setuid 位；写入前同时校验压缩与解压限额。
5. 执行：远端执行器持有租约，是回执的唯一写者。每行回执携带写者 fencing token；读者用 `run.lock` 校验。执行期间本地只读。本地取消是向持有者发请求，绝不直接写。
6. 回传：完成或取消的胶囊按同一预约流程发回，并原子替换本地副本。
7. 池同步：本地按 sha256 推送缺失条目，或远端通过配置的清单与镜像、经应用代理自行拉取。

## 14. 安装、升级、卸载

- 版本命名全局唯一规则：`versions/<APP_VERSION>-<sha12>`；M1 里把 `operon/installation.py` 的解析对齐（它目前接受 `versions/<version>`）。
- 安装与升级写入新树、校验通过后才切换 `current`；上一棵树保留用于回滚，且在有槽运行时被 pin。
- 胶囊的 `SANDBOX_SCHEMA` 比壳新时明确拒绝；壳绝不静默降级。
- 卸载默认删除 `APP_ROOT` 及其回执，保留 `workspace/` 与 `Operon-assets/`。库、环境、池内容与胶囊只有显式清除参数才删除。胶囊回执在胶囊内部，卸载应用不会丢失恢复元数据。
- 算子库是否随安装包内置是决定 D2（第 22 节）。

## 15. 算子库发行

- 发行是 sha256 固定的归档，按自己的节奏发布，声明 `requires: {slot_abi, sandbox_schema, platforms, python_tags}`。
- 壳通过应用代理与镜像列出可用发行，按宿主平台标签筛选，校验 sha256 后装入 `data/library` 并记录来源。切换活动库不触碰胶囊。
- 安装包是否内置 base library 是决定 D2；当前 6.0 payload 内置一份。

## 16. 能力对齐

一份能力注册表是唯一事实源：

```json
{"id": "sandbox.create", "args": ["graph", "input_root"],
 "scope": "workspace", "errors": ["invalid_graph", "input_outside_root"],
 "idempotency": "none", "versions": {"min_shell": "6.0.0"},
 "http": {"method": "POST", "path": "/api/v1/sandboxes"},
 "cli": ["sandbox", "create"], "mcp": "operon_sandbox_create", "ui": "workspace/sandbox"}
```

业务逻辑只在服务层；HTTP、CLI、MCP、UI 都是同一组能力 id 的薄适配器。`tests/test_capability_parity.py` 是 M4 交付物：断言每个能力在所有适用入口存在且参数一致，对每个入口跑一次冒烟调用，并覆盖未授权负例。缺失入口登记在注册表里，而不是等用户发现。

## 17. 隔离与威胁控制

- L1（6.0.0）：隔离解释器、净化环境变量、沙箱工作目录、不继承应用状态。**L1 不是对抗不可信胶囊的安全边界。**
- L2（多租户远端的前置条件，M5 门禁）：OS 沙箱（Windows AppContainer / 作业对象、Linux namespaces），文件与网络默认拒绝，或使用独立低权限账户。
- L3（以后）：容器或专用远端执行器，沿用同一胶囊契约。
- 远端主机在未部署 L2 时只能是单租户可信基础设施；这必须写进远端配置与 UI。

胶囊安全 guard 把第 3 节的 T1–T7 转成可复现测试 CF-1..CF-12（篡改胶囊、不可信签名、token 重放、解包攻击、磁盘满、崩溃续跑、双写、池污染、降级、吊销制品、link 越界、配额耗尽）。每个里程碑必须通过其对应子集。

## 18. 兼容矩阵

| 本地 | 远端/胶囊 | 结果 |
| --- | --- | --- |
| slot_abi 1、schema 1、remote 1 | 三 major 相同、池就绪 | 接受 |
| 三 major 相同 | 池缺条目 | `needs_assets`，同步或远端自取 |
| 任一 major 不同 | - | 拒绝并指出哪一侧要升级 |
| 应用版本不同 | 三 major 相同 | 接受、告警、记录 `executed_by` |
| 应用 build 不同、三 major 相同、严格部署 | - | 除关闭 `require_exact_build` 外拒绝 |
| 胶囊所需 ABI 无对应槽 | - | `needs_slot`，应用树太旧 |
| 胶囊 schema 比壳新 | - | 拒绝，不静默降级 |
| 池清单比胶囊所需旧 | - | `needs_assets`，先同步 |

## 19. 里程碑

1. **M1 池与锁。** `operon/assets/{manifest,index,download,interpreter,lock,materialize}.py`、签名清单、配额/GC、基于 `environment_store/acquisition.py` 的解释器池、环境 lock 统一、布局迁移（池移出 `APP_ROOT`、`versions/<ver>-<sha12>` 解析）。门禁：CF-1/CF-8/CF-9 子集、池测试，以及五份冻结协议规范与测试向量：CAPSULE-MANIFEST-v1、RECEIPT-STATE-v1、SLOT-ABI-v1、REMOTE-CAPSULE-v1、ASSET-MANIFEST-v1。
2. **M2 胶囊构建器。** `manifest.json`、算子切片、带 sha256 的输入迁移、`.sha/`、清单 schema 的平台声明、安全归档。门禁：CF-2、CF-4。
3. **M3 槽与回执。** 以 `env_worker` request/result 为步骤 ABI、执行前校验、带 fencing 的租约、sha 链、内存快照、恢复与取消。门禁：CF-1、CF-5、CF-6、CF-7。
4. **M4 本地壳集成。** 当前树选槽、能力注册表与对齐测试、安装/升级/回滚/卸载规则、UI 入口。门禁：CF-10、CF-11。
5. **M5 远端执行。** 握手、预约、复用传输+单流快路径、安全解包、池同步、L2 隔离、回执锚点。门禁：全部 CF，含 CF-3、CF-12。

## 20. 验收测试

- 机器 A 建成的胶囊，在未安装算子库的机器 B 上可运行。
- 步骤中途杀掉槽并重启，从最后校验通过的 sha 续跑；被篡改的步骤能被发现并重跑。
- 取消远端运行会回传胶囊，并留下可续跑的回执。
- 池缺条目时快速失败；`assets/sync` 后成功。
- 平台受限步骤在 Windows 上以 `unsupported_platform` 失败，在 Linux 远端可运行。
- 能力对齐测试对每个注册能力通过。
- 每个里程碑门禁的 CF-1..CF-12 子集通过。

## 21. 6.0.0 不做

- 本地运行的 OS 级隔离（L2/L3）。
- 多主机调度与槽联邦。
- 自适应分段之外的并行多通道；一条连接上多胶囊复用。
- 超出 M3/M5 最小集的签名回执头/锚点。

## 2.4 的改动（2026-12-10）

- 胶囊元数据统一为 `manifest.json` + `graph.json`；`sandbox.json`、`receipt.jsonl`、`.sha/` 作废。
- 摘要固定五个（`plan_sha256`/`content_sha256`/`archive_sha256`/`tree_sha256`/`step_sha256`），键名统一无尾下划线。
- 回执行 schema 加 `executed_by`，并新增 run 级事件表；租约 fencing、最长一致前缀、`effect_begin/committed`、`cancel_requested` 保持。
- CF-1..CF-22 固定编号（替换旧 CF-1..CF-16），门禁值：CF-10 一致，CF-21/CF-22 单列。
- 资产仓库统一命名 `Operon-assets/`、`operon/assets/`、`/api/v1/assets`、`operon_assets_*`；协议改名为 ASSET-MANIFEST-v1。
- D14（胶囊携带 SDK）删除；D15（6.0.0 范围）、D16（workspace 迁移 = M2.5）、D17（工作流纳入门禁）、D18（标签策略）新增。
- 里程碑：M0 设计冻结、M1 资产与锁、M2 胶囊、M2.5 插件封装、M3 槽与回执、M4 本地壳 = 6.0.0；M5 远端 = 6.0.1。

## 22. 待决事项

- D1 池位置：`Operon-assets/` 与 `APP_ROOT` 同级（推荐），或 `%LOCALAPPDATA%\Operon\pool`；两者都需在卸载后保留。
- D2 库内置：6.0 payload 继续内置 base library（现状），还是只发行壳、首次运行从签名发行版安装。
- D3 槽集合：6.0.0 安装包必须携带哪些 ABI major（现提案：仍支持每个 major 的最高 minor，至少 ABI 1）。
- D4 远端信任：6.0.0 是否接受未部署 L2 的单租户可信远端，把 L2 作为开放不可信租户的 M5 门禁。
- D5 默认配额（提案）：保留 pin + 最近 20，单工作区软 50 GB / 硬 60 GB，全局 200 GB。
- D6 M1 前冻结协议：把 CAPSULE-MANIFEST-v1、RECEIPT-STATE-v1、SLOT-ABI-v1、REMOTE-CAPSULE-v1 与 ASSET-MANIFEST-v1 作为 M1 第一交付物，并连同主文档第 2.4 版一起冻结（建议：是；触碰胶囊布局的代码等它们定稿）。

### 已定事项（按版本）

- D7 SDK 切片（被 D11 取代）：SDK 随槽发布，不随胶囊；“胶囊携带 sdk/”的原决定撤回，P0-01 由槽自带切片与 `src.*` shim 解决。
- D8 资产仓库命名（已定）：离线资产仓库目录为 `Operon-assets/`，HTTP/MCP 命名空间为 `assets` 与 `operon_assets_*`；`/api/pool` 只保留给计算调度。
- D9 签名依赖（已定）：`cryptography` 加入运行依赖与 constraints；版本一致性与发布 guard 覆盖 keyring 与 floor 文件。
- D10 传输（已定）：按 REMOTE-CAPSULE-v1 第 3 节，在现有帧式 RPC 与 TransferStore 上做自适应分段传输；禁止整包单消息传输。
- D11 SDK 归属（已定）：SDK 归槽。`slots/<slot_abi>/<slot_version>/sdk/` 放冻结的 `operon_sdk/` 与历史导入根的兼容 shim（`src.core`、`src.core.forms`、`src.task.step.base`、`src.task.context`、`operon.*`），`manifest.json` 记录 `slot_abi`、`slot_version`、`sdk_version`、`sdk_tree_sha256` 与 shim 根。胶囊绝不携带 SDK，只在 `manifest.json.protocol.required_sdk_sha256` 声明所需构建。库发行声明 `requires.sdk_generation`，其 CI 必须在无应用 `src/` 的 `sys.path` 下用该切片 import 全部算子。
- D12 路径优先级（已定）：步骤进程内槽的 `sdk/shims` 优先于任何应用路径；应用监督进程绝不 import 胶囊内容。
- D13 ABI 事实源（拟）：以 `manifest.json.protocol.required_slot_abis[]` 为准；`steps[]` 只引用 `slot_id`，不重复写 ABI 版本。
- D15 发布范围（拟，待 owner 签署）：6.0.0 = M0+M1+M2+M2.5（F1/F2/F3/F5）；6.0.1 = M3+M4（含 F4/F6）；M5 = 远端执行。
- D16 workspace 迁移（已定）：workspace 为 `APP_ROOT` 兄弟；现有 `data/workspace` 由安装器带备份、标记、重试与回滚迁移（TC-DSK-072），绝不静默。
- D17 archive 测试（已定）：`tests/test_archive_extraction.py:38-45,:58-75` 断言与 CAPSULE-MANIFEST-v1 §5 相反，必须改写为 CF-4 夹具并在 M2 前保持 red（xfail），不得留绿。
- D18 标签策略（已定）：本修订之前 `v6.0.0` 已被移动三次；发布时允许最后移动一次并记入 release notes，此后标签不可变。

- D15 6.0.0 范围（已定）：M0–M4 = 6.0.0；远端胶囊执行（M5）在 6.0.1。
- D16 workspace 迁移（已定）：`data/workspace` 迁到 `APP_ROOT` 兄弟目录，属于 M2.5，先探测、带回滚，不冻结进行中运行。
- D17 工作流纳入门禁（已定）：`workflows_wrap`/`workflows_validate`/工具 `build` 不计入 6.0.0 门禁；T118 单步发布用于验收，工作流属 M7（6.1）。
- D18 标签策略（已定）：6.0.0 与 library-v9.2.0 分别打 `v6.0.0`、`library-v9.2.0` 的 annotated 标签；已发布 tag 不移动，新提交只追加新 tag。
