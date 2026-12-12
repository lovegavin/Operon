# Operon 6.0 技术报告

> 版本 6.0.0　编写基准 2026-12-11　适用范围：单机与远端执行
> 本报告描述 Operon 的模型、对象生命周期与协议约束。协议条文的中文全文
> 在 `docs/design/protocols/*.zh.md`，英文冻结件在同目录同名文件中。

## 0. 怎么读这份文档

这份报告只回答三个问题：系统里有哪些对象、一次运行怎样从安装走到删除、
每一步被哪些协议约束住。它不是 API 手册，也不是决定记录。

读法建议：

1. 先读 §1。十三个对象各是什么、身份怎么算、谁拥有它；后面所有章节默认你
   已经知道这些名字。
2. 再按 §2 读一遍生命周期，顺序就是一次真实运行发生的顺序：安装 → 算子库
   → 图 → 胶囊 → 资产 → 远端 → 运行与回执 → 回传与恢复 → 升级与删除。
3. 每节固定六段：目的、前提与输入、动作、协议约束、产物与可见结果、失败与
   当前状态。赶时间可只读后两段。
4. 需要协议原文时看附录 A：十三份协议各自管什么、全文在哪、正文哪一节内联了
   它的约束；正文不重复条文。
5. 需要实现细节看附录 B；需要定位代码看附录 C；术语与图例看附录 D。
6. 正文只写设计与失败路径，不写实现进度。

### 0.1 本书结构

```text
0 怎么读这份文档
一 模型与机制
  1 对象、身份与边界 ───────── 先定义，后使用
  2 生命周期（按一次运行的时间顺序）
    2.1 安装          wheel → 可运行根
    2.2 库与算子      声明、身份、发布
    2.3 图            会话、编辑、校验、提交
    2.4 胶囊          计划树、运行树、摘要
    2.5 资产          资产库、清单、代
    2.6 计划与指令    计划、指令、回应与回执、选树
    2.7 运行与回执    step、events.log、回执
    2.8 回传与恢复    结果胶囊、校验前缀
    2.9 升级与删除    装新树、删树、删根
    2.10 接口面       四个界面、同源动作、自检
  3 横切不变量       失败即拒绝、不回连、复核
附录 A 协议索引       十三份协议各管哪一段、全文在哪
附录 B 实现细节       十五个机制各四句话
附录 C 代码地图       位置 → 符号 → 用途
附录 D 术语与图例     速查表与四种箭头
```

十三份协议不单独成章：每份在本节讲述的生命周期小节末尾以“协议约束”块出现，
只列必须、禁止、失败码与字段不变量；条文全文在 `docs/design/protocols/` 下，
英文正本与中译本并列。协议内部的小节编号（如 `CAPSULE-MANIFEST-v1 §4`）属于
该协议自身，引用时写全协议名。

### 0.2 图例

正文里的图只有四种箭头，含义固定：

- `→` 同步调用，调用方等到返回才继续。
- `⇢` 异步或轮询，发起方不等，按间隔再看。
- `⇠` 回传，数据从执行方流向所有者。
- 实线是同一会话或同一进程；虚线是跨会话、跨机器或跨时间。
- 等宽图是目录树或字段树，缩进表示包含，`/` 结尾表示目录。

同一张图在全书只出现一次，后文用「见 §x.y」引用。

### 0.3 事实基准

- 应用版本 6.0.0；算子库 3.0.0；算子 SDK 协议 4.0；图协议 `operon.graph/1`。
- 十三份协议：五份于 2026-12-10 签署冻结（`APPROVAL-2.5.json`、`freeze.json` 在同
  目录）；`GRAPH-v1`、`PLAN-PUBLISH-v1`、`INSTRUCTION-v1`、`GATEWAY-v1` 为 2026-12-11 的附加协议（后者未冻结），
  在签名集之外；`PROVISION-v1`、`LIBRARY-WHEEL-v1`、`OPERATOR-CATALOG-v1` 仍为草案。
- 报告中的 `file:line` 以 2026-12-11 工作树为准，代码移动后以符号名为准。
- 数字口径：内置算子 1079 个、Reader 111 个、provider 7 个，见附录 C.1。
## 第一部分 模型与机制

### 1. 对象、身份与边界

Operon 里所有能被安装、提交、复制、执行或追责的东西，都是下面十三个对象之一。
每个对象都有一个可以独立计算的身份、一个明确的创建者、一条不可逆的变旧路径。
先记住这张表，后面十节只是把这张表按时序展开。

#### 1.1 十三个对象

| 对象 | 身份 | 创建者 | 可变性 |
| --- | --- | --- | --- |
| 应用 | 版本号（6.0.0）+ 制品 sha256 | 发布流水线 | 每次发布不可变 |
| 树 | `tree_fp` = `"tf-"` + sha256(安装根指纹 + 版本 + 安装时间戳) 前 32 位 | 安装器 | 装完固定；同版本可并存任意多棵，无 current |
| 库 | 名 + 版本 + `library-v<version>` 标签 | 库维护者 | 发布后不可变 |
| 算子 | `code_sha` / `declaration_sha` / `execution_sha` | 算子作者 | 版本提升才变 |
| 图 | `format:"operon.graph/1"` + 修订号 + 节点 pin | 用户 | 可编辑，提交后冻结 |
| 会话 | 会话 id + 修订号 | 应用 | 编辑中递增 |
| 胶囊 | `sbx1_` + `plan_sha256` | 提交动作 | 冻结，永不改写 |
| 资产计划 | `asset-plan/1` + 计划文件 sha256 | 用户或提交动作 | 生成后不可变 |
| 资产条目 | 清单 `id` + `sha256` | 资产签名方 | 清单按 `seq` 递增 |
| 槽 | `slot_abi` + `slot_version` + SDK 摘要 | 应用发布物 | 每个 ABI 冻结 |
| 作业 | `run_id` | 提交动作 | 追加式，不回写 |
| 回执 | `run_id` + `dispatch_id` + 链式 `seq` | executor | 只追加 |
| 远程连接 | 配对 id + 信任级别 | 配对流程 | 可撤销 |

读表时注意三件事。第一，身份都是**算出来的**，不是数据库里的自增号；同一个东西在
两台机器上算出同一个名字，才能互相校验。第二，「可变性」一栏只有图和会话是"可编辑"，
其余要么一次性写入，要么只追加。第三，创建者一栏决定谁能改它——写权限跟着创建者走，
不跟着使用者的方便走。

表外还有一个调度角色：**池网关**（pool gateway）。它**不是被安装或复制的对象**，而是
本根的**唯一外部出口与唯一调度者**：负责起停本根树、接受提交、校验指令并选出执行树；
树与树之间不互连。树对外的能力只有“发布计划”与“发布指令”——抽象交付，不是树发起网络
连接。**每个安装根恒有网关角色**：没有任何显式配置时，默认命令就是 `operon gateway serve`，
按需拉起、空闲退休、任何时刻单实例；进程可以停，但“本根有网关”这个事实不随之消失
（GATEWAY-v1 §0）。用户只面向树操作；需要时可以选择用哪个网关，默认本根（§2.6）。

#### 1.2 身份是怎么算出来的

```text
实现源码 ──归一化──▶ code_sha ─────────────┐
参数 JSON + Markdown ──▶ declaration_sha ──┼─▶ 图节点的 pin
wheel 全部字节 ──▶ execution_sha ─────────┘

图（已提交）+ 环境锁 ──▶ plan_sha256 ──▶ capsule_id = "sbx1_" + plan_sha256

安装根指纹 + 应用版本 + 安装时间戳 ──▶ tree_fp
```

这条链只回答一个问题：**这次执行会不会变**。改文档不该让已保存的图失效，所以
`declaration_sha` 不进 pin；换 wheel 或改依赖必须让旧 pin 明确失配，所以
`execution_sha` 要进。胶囊名由计划摘要派生，意味着同一份计划永远得到同一个名字，
复制、重传、回传都不会产生第二个身份。

三个哈希各自覆盖什么，见附录 B.2；图 pin 与三种 provider 形态的匹配规则也在附录 B.2。
这里只需记住：**pin 匹配执行身份，不匹配描述符**。

#### 1.3 所有权与边界

所有权按源码目录切，不按功能切。同一个目录只属于一个产品，跨产品调用只经过 SDK 契约。

| 所有者 | 源码目录 | 发布物 |
| --- | --- | --- |
| 应用 / 引擎 / CLI / HTTP / MCP / 桌面 | `operon/`、`operon_sdk/`、`src/core/`、`src/task/`、`src/web/`、`frontend/`、`desktop/` | `operon_studio` wheel、Lite/Full 桌面归档 |
| 参考算子与 Reader | `library/seed/src/task/step/steps/`、`library/seed/src/reader/readers/` | `.whl`（整库或单算子；导入只接受它） |
| 工厂元数据与模板 | `library/seed/operon/`、`library/seed/src/web/`、`library/seed/routes/` | `operon_builtin_library` 种子 wheel |

边界由四条不变式守住：

1. 应用代码只依赖 SDK 契约，不 import 具体分析实现；HTTP 服务不 import 任何实现模块。
2. 算子的 v3 入口点名字（如 `src.task.step.steps.<算子>`）是稳定身份的一部分，已保存的图
   pin 按它解析。应用侧 `src/task/step/steps/` 不含实现，运行时把包的 `__path__` 指向已安装
   库（惰性位置桥），旧 import 名因此继续可用。v3 源哈希按文件内容计算，移动库内文件不改变
   它；但 wheel 的分发摘要（`library_sha256`）覆盖载荷路径与内容，改变布局必须发新库版本。
3. 两产品同仓，但版本、标签、发布物与发布节奏独立；库的标签形如
   `library-v<version>`，应用发布记录它构建时用的确切库源码。
4. Reader 与算子共用声明与执行契约，区别只在声明里的 `kind`：Reader 不产出分析结论，
   只把输入文件转成结构化数据。

由此推出两条使用上的结论。装库不会顺带装应用：库是树的乘客，不是树的组成部分。换应用
不会顺带换库：槽与应用同树，库与算子按 `tree_fp` 各自固定。

```mermaid
flowchart LR
  A[应用 6.0.0] -->|内置| T[树<br/>tree_fp]
  L[库 3.0.0] -->|安装进| T
  T -->|声明| O[算子<br/>code/declaration/execution_sha]
  O -->|组装| G[图]
  G -->|提交| C[胶囊 sbx1_plan_sha256]
  C -->|经池派发至| E[目标树]
  E -->|回执+结果胶囊| A
```

这张图只画所有权，不画数据流：应用拥有树，树拥有槽，库以安装记录附着在树上；胶囊
一旦生成就独立于造它的那棵树。

**为什么这样定。** 边界钉在 import 关系上，而不是钉在功能或菜单上，是因为算子的依赖面
（科学计算栈、参考数据、平台二进制）远大于外壳：装一个算子若把整棵分析依赖树带进应用，
卸载与升级就互相牵连。旧入口名保留则是兼容成本最低的做法——文件位置可以整理，已发布
哈希与已保存的 pin 不能失效。

### 2. 生命周期

本节按一次真实使用的时间顺序展开：装一棵树、让库与算子可执行、在会话里编辑图、把一次运行冻成胶囊、准备本机独占的资产、把胶囊送到另一棵树、运行并留痕、把结果带回来、升级与删除。每一小节先按六段讲对象与动作，末尾给该段的协议约束与结构图。

#### 2.1 安装一棵树

**目的。** 在一台机器上装出一份可执行副本，且同一台机器可以并存多份、互不影响、可分别删除。

**前提与输入。** 一个显式给出的安装根（空目录或已存在的合法安装根）、一个应用制品
（wheel 或桌面归档）、一个要装的版本名，以及可选的库清单。安装器不猜测默认路径：
`--prefix` 不写就不装。

```text
<安装根>/
├── versions/<版本>-<tree_fp>/  每次安装一棵，可并存任意多棵
│   ├── operon/                 应用代码
│   ├── slots/<slot_abi>/<slot_version>/   运行槽（含导出的符号与占用标记）
│   ├── installation.json       本树身份：tree_fp、version、install_uuid、payload_sha256
│   └── ...
├── root/                       固定根：跨版本共享，只有卸载才清除
└── workspace/                  用户数据，与 root/ 同级
```

**动作。** 五步，顺序固定：解包到 `versions/.staging-<随机>/` → 校验制品与槽 ABI →
原子改名成 `versions/<版本>-<tree_fp>/` → 写注册表与该树的 `installation.json` → 打印
`tree_fp` 与选择方式（`--tree`）。安装只追加一棵树，不改变任何既有树——注册表里没有
`current` 指针，也没有 `active` 标记。

**同版本多棵树。** 同版本可以并存任意多棵：身份由 `tree_fp`
（`"tf-" + sha256(安装根指纹 + "\n" + 版本 + "\n" + 安装时间戳)[:32]`，安装时间戳为
UTC 微秒）区分，安装根指纹由根路径与根 ID 共同算出，gateway 与树共用同一个根身份；
目录名 `<版本>-<tree_fp>`。同 payload 重装不再去重，而是新装一棵树（时间戳不同），
多棵同等可用、互不覆盖。多棵树可以同时运行，各有自己的租约与端点
`run/<tree_fp>.json`，一个网关同时服务多棵树。需要选树的地方一律显式给
`--tree <tree_fp>`：只有一棵时可省，多棵未指定返回 422 `tree_required` 并列出候选，
未知指纹返回 `tree_unknown`。

**协议约束**（草案 PROVISION-v1；未冻结部分标注为待定）：

- 版本树目录不可原地覆盖：同名的树已存在时拒绝安装，而不是先删后装。
- 安装失败必须清理 `staging`，且不得留下注册项；半棵树与半条注册项都是非法状态。
- `root/` 在安装与删树中只被读取，不被替换、不被删除。唯一删除它的是卸载。
- 安装不把任何既有数据搬进 `workspace/`；工作区内容只由用户与运行产生。
- 树内除 `workspace/` 之外的内容对运行时只读。

**产物与可见结果。** 一棵可启动的树；`trees.json` 里一条记录，与该树 `installation.json`
里的 `tree_fp` 一致。`operon tree list` 列出全部树，没有“当前”列；`operon doctor` 只读
复述这四层的现状，`--repair` 只重建可重建物（注册表、文档、缓存），不搬用户数据、不
改 `tree_fp`。

**失败与恢复。**

- 制品摘要或槽 ABI 校验失败：安装中止，`staging` 被清理，注册表不新增条目，已有树不受影响。
- 同一微秒内重复安装导致指纹碰撞：安装器把记录时间戳顺延微秒，仍得到两棵不同的树。
- 同名目录已存在（没有对应注册记录）：仍拒绝安装（`tree_exists`），不先删后装。
- 安装中途中断：遗留 `staging` 由只读自检报告，清理后可重装；注册表只在原子改名之后写入。
- 目录权限不足：安装前预检，失败发生在动盘之前。
- 删除正在运行的树：默认拒绝（`tree_in_use`），`--force` 强删并警告；强删不承担正在写的运行。

**为什么这样定。** 树是可整体替换的单位：升级是“装一棵新的、显式选它”，所以失败的升级
天然退回旧树，不需要回滚脚本，也不需要“当前树”这个会漂移的指针。固定根被排除在替换与
删除之外，是因为它装的是跨版本仍然有效的东西（代理二进制、缓存、许可证），一旦随树删除，
所有树一起坏。

```
<install root>/
├── versions/<版本>-<tree_fp>/   版本树：代码、库、注册表、installation.json
├── workspace/                   工作区
├── root/                        固定根：跨版本共享，只有卸载才清除
├── state/                       安装记录、托管池准入
└── trees.json                   树清单：{"schema":"operon-trees/1","trees":{tree_fp:record}}
```

条文全文见 `docs/design/protocols/PROVISION-v1.zh.md`（草案；英文正本 `PROVISION-v1.md`，中文译本 `PROVISION-v1.zh.md`）；下列只保留必须、禁止与失败码，不重复条文。

- 必须：`root/` 跨版本共享、删树不碰；槽随树放在 `versions/<版本>-<tree_fp>/slots/`，禁止根级槽。
- 必须：树身份只由 `tree_fp` 决定，解析器读树内 `installation.json`，禁止从目录名推断。
- 迁移：注册表里已有的旧 `tree_fp` 保留原值，不按新公式重算；只有新安装使用根指纹与安装时间戳。
- 必须：树记录只有身份与安装事实（`tree_fp`/`version`/`install_uuid`/`payload_sha256`/`root_fp`/`installed_at`；兼容旧读者另发同值的 `machine_fp`），禁止写入 `state`/`current` 字段；读到旧记录的 `state`/`current` 一律丢弃。
- 必须：`workspace/` 与 `versions/` 并列，安装器只建空目录，禁止搬动、读取或删除既有数据。
- 禁止：同版本互斥（同版本任意多棵可并存、可同时运行）；禁止在版本树内再建 `root/`；禁止把安装根身份简化成单一机器标识（根指纹必须同时含根路径与根 ID）。
- 必须：识别安装根要 `trees.json` 与 `root/installation.json` 同时成立，缺一按新根处理。
- 必须：解包到暂存目录 → 校验 → 原子改名 → 注册；写入一律“临时文件 → fsync → 回读比对 → rename”，失败不留半棵树。
- 删树：除运行中（`tree_in_use`）外可删任意树，含最后一棵；`--force` 可强删运行中的树并警告；删除不重选、不改任何指针。
- 卸载：删除整个安装根，前置是无人运行，`--keep-workspace` 只保留工作区。
- 自检只读，输出 ok/degraded/broken（退出码 0/1/2）；`--repair` 只修可重建项，先 staging 再原子换入。
- 失败码：`install_path_conflict`、`install_root_corrupt`、`tree_in_use`、`tree_required`、`tree_unknown`。


#### 2.2 库与算子：从声明到可执行

**目的。** 让一个算子从源码变成"能被画布找到、被图引用、被提交校验、被执行器加载"的东西，
并且这一步在离线机器上可重复。

**前提与输入。** 一份库源码目录，其中每个算子有四件套：实现代码、参数 JSON、与代码相邻的
Markdown、资产计划（`<module>.asset-plan.json`）。参数 JSON 是唯一授权来源——代码里出现的可调参数，必须在 JSON 里声明；JSON 里没有
的，运行时按默认值处理，且默认值必须与代码一致。

```text
operon_library/<name>/<version>/
├── operators/<operator_id>/
│   ├── impl.py           实现（只 import 白名单）
│   ├── params.json       参数 schema 与默认值
│   ├── <name>.md         与实现相邻的说明
│   └── asset-plan.json   资产计划（发布单元的一部分，缺失则打包失败）
└── readers/<reader_id>/  同结构，kind=reader
```

**动作。** 四条路径共享同一套读法：源码目录 → 打包成 `.whl` → 装进某棵树的库区 →
扫描器读声明、算 `code_sha`/`declaration_sha`/`execution_sha` → 注册表生成索引与文档路由。
画布取算子来自注册表；图引用算子时存 pin（三个摘要 + 目标槽），不存代码。

**协议约束**（OPERATOR-SDK-v4、LIBRARY-WHEEL-v1 草案）：

- `definition` 必须是字面量：扫描器不执行模块顶层代码，只读 AST 与文本。
- 参数 JSON 与字面量不一致、或文档路径越界，扫描期即拒绝，该算子不进注册表。
- 安装面只接受 `.whl`；整库 zip 被拒（`422 wheel_required`）。
- `.whl` payload 必须带 `assets/<id>.asset-plan.json`；安装时注册为库来源计划（`origin.kind=library`），导入即完成资产登记。
- 库以 `library-v<version>` 打标签，发布后不可变；应用发布记录它构建时用的确切库源码。
- 运行只接受 4.0 声明：`protocol_version` 必须是 4；不符合的声明不进入注册表，也不进入
  运行路径。

**产物与可见结果。** 注册表条目（算子 id、摘要、槽要求、参数 schema）、`docs/operators/`
下的文档页、可按库切片的最小安装集。当前参考库 3.0.0：1079 个算子、111 个 Reader，
7 个 provider。

**失败与恢复。**

- 声明非法（非字面量、schema 不符、文档路径越界）：扫描期拒绝该算子，其余算子照常注册。
- 摘要不符：注册表条目与磁盘不一致时报告陈旧，重建后一致。
- 同名不同版本：并存于树内不同路径，图按 pin 选择，不按"最新"选择。
- 整库 zip 安装：安装面拒绝（`422 wheel_required`），只接收 `.whl`。
- 依赖缺失：装库时按 PEP 440 检查，缺依赖即拒绝安装。

**为什么这样定。** 声明必须可静态读取，是因为注册表要在不执行任何第三方代码的前提下建索引：
一旦允许动态声明，`operon registry` 就等于运行了全库。库与算子独立版本、独立标签，是因为
它们的变化频率与风险都不同于应用外壳；把库钉在应用版本里，会让一次算子修复被迫升级整个
应用。

```
operators/<name>/<version>/
├── <name>.py            字面量声明：OPERATOR = {...}
├── <name>.json          参数 schema（独立）
└── <name>.md            节点旁文档（相邻）
```

条文全文见 `docs/design/protocols/OPERATOR-SDK-v4.zh.md`（英文正本 `OPERATOR-SDK-v4.md`）；下列只保留必须、禁止与失败码，不重复条文。

- 必须：`protocol_version = 4`、`protocol_revision = "4.0"`；算子必须有邻接 `<module>.asset-plan.json`，`required_assets` 必填（可为 `[]`）。
- 禁止：`protocol_version` 不是 4 的声明加入注册表或进入运行路径。
- 不变量：描述符形状、`PackageDescriptor`、参数 schema 校验、`code_sha`/`declaration_sha`、Reader 路由与 3.7 相同。
- 失败码：版本与修订号不符即拒绝声明；发布缺邻接计划或 id 缺失即拒绝。

```
<name>-<version>-py3-none-any.whl
└── operon_library/<name>/<version>/
    ├── library.json        库元数据：name、version、api、依赖
    ├── RECORD              文件清单与逐文件摘要
    ├── operators/<op>.py   算子声明（代码 + 参数 JSON + Markdown）
    ├── readers/<r>.py      Reader 声明
    ├── templates/          模板路由
    └── docs/               随库分发的文档切片
```

条文全文见 `docs/design/protocols/LIBRARY-WHEEL-v1.zh.md`（草案；英文正本 `LIBRARY-WHEEL-v1.md`，中文译本 `LIBRARY-WHEEL-v1.zh.md`）；下列只保留必须、禁止与失败码，不重复条文。

- 必须：以 `.whl` 为唯一分发单位；顶层只有一个 `operon_library/<name>/<version>/`，`name`/`version` 与 `library.json` 一致。
- 必须：`RECORD` 逐文件校验，任一不符即拒绝；安装 = 校验 → 暂存 → 原子改名 → 写库清单条目。
- 禁止：覆盖同号产物；标签必须恰好是 `library-v<version>`；升级应用不自动升级库。
- 失败码：`library_record_mismatch`、`library_api_unsupported`、`library_conflict`、`library_requires_unsatisfied`。

```
catalog.json
├── libraries[]   {name, version, api, operators[], docs[]}
├── operators[]   {name, library, version, inputs, outputs, params, summary}
└── docs[]        {id, title, path, library, anchors[]}
```

条文全文见 `docs/design/protocols/OPERATOR-CATALOG-v1.zh.md`（草案；英文正本 `OPERATOR-CATALOG-v1.md`，中文译本 `OPERATOR-CATALOG-v1.zh.md`）；下列只保留必须、禁止与失败码，不重复条文。

- 必须：目录由已安装库与算子声明生成，幂等（输入不变则字节一致）；只读，不参与安装与执行。
- 禁止：手写目录或合并多来源；读取方只按 `name` 定位，禁止依赖数组顺序。
- 不变量：目录与安装记录不一致时，以安装记录为准并重建目录。


#### 2.3 图：会话里的可编辑对象

**目的。** 把"用哪些算子、按什么顺序、传什么参数"变成一份可校验、可提交、可长期保存的数据，
而不是一段只能由作者复述的流程。

**前提与输入。** 一份会话（带修订号），画布上已放置的节点，每个节点绑定一个算子及其参数，
以及节点之间带类型的边。图的校验输入还包括注册表当前状态与目标树的槽 ABI。

```text
operon.graph/1  (schema_version 2 | 3)
├── format / schema_version
├── nodes[]
│   ├── id
│   ├── operator       算子 id（注册表键）
│   ├── params         本次保存的值（不是默认值）
│   ├── pin            code_sha / declaration_sha / execution_sha / slot_abi
│   └── position       仅画布使用
└── edges[]
    ├── from / to
    └── port           类型化端口（不匹配即拒绝）
```

**动作。** 编辑发生在会话里，每次修改递增修订号，并作为一笔可撤销的事务提交（画布写与
撤销栈同一事务，不能只改一半）。保存时按序做三件事：算节点 pin → 校验连边类型 → 写入
��话的独立参数 JSON。执行不是图的属性：图本身不含运行状态，运行由提交动作另起一步。

**协议约束**（GRAPH-v1）：

- `format` 必须是 `operon.graph/1`，`schema_version` 只接受 2 与 3；否则
  `graph_format_unsupported`，拒绝加载而不是尽力猜测。
- 参数值永不被当前默认值替换：图里存的是保存时的值，算子升级后旧值仍按旧值执行，
  直到用户显式改它。
- pin 匹配执行身份而非描述符：只改文档不使已保存的图失配；换 wheel、改依赖或换槽
  ABI 必须显式失配。
- 连边必须落在两端都声明的端口上，类型不符即拒绝；不存在"隐式转换"。
- 节点只能引用注册表里存在的算子；一次性脚本不是合法节点。

**产物与可见结果。** 一份可保存、可导出、可提交的图；一份稳定的节点 pin 列表；提交时
按 pin 解析出确定的执行计划。

**失败与恢复。**

- 格式或版本不支持：`graph_format_unsupported`，拒绝加载。
- 端口类型不符：连线时拒绝，不落盘。
- 引用不存在的算子：加载时报告缺失的算子 id。
- 提交时缺资产或平台不符：409 `resource_missing` 加四个缺失数组。
- 并发写：修订号不符时拒绝整笔事务，不做合并。

**为什么这样定。** 图存值不存引用，是因为"上次跑出什么"必须可复现，而默认值会随升级
漂移。pin 只覆盖执行身份，是因为文档改动不该让全库已保存的图失效——把描述符也算进
身份，等于每次改错别字都要求用户重画。

```
graph.json
├── nodes[]       节点：id、算子 pin、参数引用
├── edges[]       边：源端口 → 目标端口（类型必须匹配）
└── resources[]   资源声明：资产、环境、平台
```

条文全文见 `docs/design/protocols/GRAPH-v1.zh.md`（英文正本 `GRAPH-v1.md`）；下列只保留必须、禁止与失败码，不重复条文。

- 必须：信封 `format = "operon.graph/1"`；写入只产出信封形态，`graph_sha256` 为规范 JCS 摘要。
- 必须：operator 节点带绑定三元组 `{operator, library, library_version}`；严格门禁在 HTTP/API 边界，不在编译器内部。
- 禁止：把执行、胶囊、资产、回执或算子 ABI 的规则写进图文档。
- 失败码（均 422）：`graph_format_unsupported`、`graph_schema_invalid`、`graph_binding_required`、`operator_unknown`、`operator_ambiguous`、`library_not_installed`、`library_version_mismatch`、`graph_digest_mismatch`。
- 机器可读 schema：`graph-v1.schema.json`。


#### 2.4 胶囊：把一次运行变成纯数据

**目的** 胶囊把一次运行固化成可逐字节重算的目录树：计划树在封装那一刻定型，
运行树只随执行增长。摘要全部由内容派生、不由文件携带，因此同一份数据在任何
主机、任何解包路径上都得到同一个 `capsule_id`，身份不需要中心注册表担保。

胶囊自带槽要求：`ecosystem` 写明所需的槽 ABI、`min_slot_version` 与 SDK 摘要，
所以运行时不需要、也不允许外部再指定版本；图的一次“运行”是先自动封装成胶囊，
再走 §2.6 的计划与指令链路。

**前提与输入**

- 一个准备就绪的计划目录：`manifest.json`、`graph.json`、`inputs/**`、
  `operators/**`、`environment.lock.json` 与 `params/**`。
- 每个算子步的声明：`operator_sha256`、`params_sha256`、`inputs_sha256`，
  以及算子目录里的 `effects`（`pure`/`idempotent`/`external`）。
- 目标 slot 的 `slot_abi`、`min_slot_version` 与 `required_sdk_sha256`。
- 环境锁声明的依赖与资源 id，用来生成 `required_dependencies` 与
  `required_resources`。
- 一次登记的准入期望：`slots[]` 取自构建参数，供接收方与本地准入比对。
- 一个可写的控制区 `<workspace>/.studio/capsules/`，身份记录与传输摘要落这里。
- 可选的确定性归档；它只是传输形态，不是胶囊本身。

**动作**

1. 整理计划目录，确认其中没有 `.operon/control.json` 一类控制区文件，然后运行
   `operon capsule build <plan_dir>`（`operon/capsule/cli.py:106`）。
2. 按 CAPSULE-PATH-v1 归一每条相对路径，拒绝链接、设备、ADS、尾点与尾空格
   （`operon/capsule/paths.py:56-80`）。
3. 扫描计划树，把每条 `path\0type\0mode\0sha256` 按路径字节序拼接后取 SHA-256，
   得到 `plan_sha256`（`operon/capsule/digest.py:116`）。
4. 由 `plan_sha256` 派生 `capsule_id = "sbx1_" + plan_sha256`，在需要时生成、
   不写回清单（`operon/capsule/build.py:22-25`）。
5. 原子写身份记录 `<workspace>/.studio/capsules/<capsule_id>/identity.json`
   （`operon/capsule/identity.py:47`；地址口径见 `operon/capsule/verify.py:66`）。
6. 需要资产时先声明再取用：`operon capsule asset-plan` 输出该胶囊的资产需求
   （`operon/capsule/cli.py:152`）。
7. 跨机时 `operon capsule export` 导出归档并登记 `archive_sha256`，到达后
   `operon capsule import` 落盘（`operon/capsule/cli.py:125-134`）。
8. 执行前过四个校验点：身份记录、清单结构、路径与编码、逐步摘要，再
   `operon capsule run`（`operon/capsule/cli.py:156`）。
9. 要把结果带走时 `operon capsule repack` 生成结果胶囊
   （`operon/capsule/cli.py:142`）。

**协议约束**

- 必须让 `capsule_id` 等于 `"sbx1_"` 加 `plan_sha256`（小写 hex），格式受
  `^sbx1_[0-9a-f]{64}$` 约束；与重算值不符即 `capsule_manifest_invalid`
  （CAPSULE-MANIFEST-v1 §2–§3）。
- 禁止在 `manifest.json` 里写 `capsule_id`、`plan_sha256`、`content_sha256`、
  `archive_sha256` 或任何自身摘要：身份靠派生，不靠自述
  （CAPSULE-MANIFEST-v1 §2）。
- 必须让五个摘要各守一职：`plan_sha256` 定身份、`content_sha256` 做观测、
  `archive_sha256` 只描述传输字节、`tree_sha256` 记检查点进度、`step_sha256`
  记单步续跑点（CAPSULE-MANIFEST-v1 §2 的 Authority 列）。
- 必须把两棵树分开：`runs/**` 与 `tmp/**` 属运行树，`.operon/control.json` 与
  `.operon/locks/**` 属控制区、不进胶囊（CAPSULE-MANIFEST-v1 §1）。
- 禁止把签名回执链装进胶囊：锚点留在执行方 `data/history/runs/<run_id>/`，运行树
  至多带一份未签名副本 `runs/<run_id>/receipt.json`，且排除于 `tree_sha256`
  （CAPSULE-MANIFEST-v1 §1、§9）。
- 必须让路径全平台可复算：UTF-8 NFC、无 NUL/反斜杠/盘符/前导斜杠，组件非
  `.`/`..` 且 ≤240 字节、总长 ≤1200 字节，Windows 保留名与尾点尾空格一律拒，
  NFC-casefold 冲突即拒（CAPSULE-MANIFEST-v1 §5）。
- 必须只接受普通文件与目录并归一 mode：文件 0644、目录 0755，可执行位不进身份；
  setuid/setgid/sticky 忽略且不得落地（CAPSULE-MANIFEST-v1 §5）。
- 必须用 JCS 规范编码，重复键即错误 `manifest_duplicate_key`，不得取后者
  （CAPSULE-MANIFEST-v1 §6）。
- 必须让归档只是传输形态：解包后重算的 `plan_sha256` 必须与发送方相等，不等即
  `capsule_identity_mismatch`（CAPSULE-MANIFEST-v1 §4、§6）。
- 禁止把 SDK 放进胶囊：清单只记 `required_sdk_sha256`，接收方没有同哈希 `sdk/`
  树时必须回 `needs_slot`（CAPSULE-MANIFEST-v1 §7；REMOTE-CAPSULE-v1 §2）。
- 必须整包拒绝而非跳过单步：路径违规 `capsule_path_rejected`、返回内容异常
  `capsule_content_violation` 或 `capsule_return_invalid`
  （CAPSULE-MANIFEST-v1 §4–§6、§9）。
- 必须让清单只描述声明、不描述证据：`required_slots`/`required_dependencies`/
  `required_resources` 由构建时参数与环境锁推导，只在准入时校验，沙箱初始化不得
  据此安装任何东西（CAPSULE-MANIFEST-v1 §7）。

**产物与可见结果**

- 胶囊目录与身份记录 `.../identity.json`，含 `trust`（`built-local`/`imported`/
  `returned`）、`slot_abi`、`archive_sha256` 与 `size`。
- `operon capsule show` 打印重算摘要，`operon capsule list` 列出本地胶囊，
  `operon capsule open` 交给本地预览。
- 可选 `.capsule` 归档；结果胶囊的 plan 树与 `capsule_id` 不变，运行树随附回执副本。
- 资产需求清单（`operon capsule asset-plan` 的输出），供
  `assets plan build --from-capsule` 直接消费。
- 身份记录初写为 `trust: "built-local"`；`import` 写 `imported`，结果胶囊在
  接收侧记 `returned`，三个级别不互相降级（CAPSULE-MANIFEST-v1 §3、§9）。

**失败与恢复**


```
operon-capsule/
├── capsule.json          身份：capsule_id、计划摘要、创建者
├── graph.json            图：节点、端口、pin
├── operators/            用到的算子切片（按 id + 版本）
├── inputs/               输入引用清单
├── assets/               asset-plan.json 与已物化文件
└── runs/<run_id>/           运行树：结果、回执、日志
```

条文全文见 `docs/design/protocols/CAPSULE-MANIFEST-v1.zh.md`（英文正本 `CAPSULE-MANIFEST-v1.md`）；下列只保留必须、禁止与失败码，不重复条文。

- 必须：两棵树（计划树不可变、运行树可变）加控制区；摘要恰好五个，`capsule_id = "sbx1_" + plan_sha256` 由推导得出，禁止存储。
- 禁止：`manifest.json` 含自身摘要或 `capsule_id`；`.sha/` 目录（已废除）；计划树出现符号链接、硬链接、设备、ADS、保留名或 `..`。
- 必须：路径文法 CAPSULE-PATH-v1——NFC、casefold 唯一、文件模式常量 0644、目录 0755，摘要与主机无关。
- 必须：JCS 编码，重复键为 `manifest_duplicate_key`；导入与返回后重算摘要，不匹配即拒绝，绝不“带警告接受”。
- 必须：结果胶囊计划树不变、运行树随件；`runs/<run_id>/receipt.json` 是交付副本而非锚点，`trust = "returned"`。
- 失败码：`capsule_identity_mismatch`、`capsule_content_violation`、`capsule_return_invalid`、`capsule_path_rejected`、`manifest_duplicate_key`；返回归档大于 64 MiB 为 `archive_too_large`（HTTP 413）。


#### 2.5 资产：本机独占的资产库

**目的** 资产库是每台主机自己的只读底座：签名清单先到、条目后物化，运行期按 sha
读而不在运行期下载。同一个环境 generation 的字节永远可复现，换环境也不改动已经
封装或正在跑的胶囊。

**前提与输入**

- 一份冻结的资产清单 `asset-manifest/1` 与 keyring（`assets/keys.json`，多 key、
  可撤销）。
- 反回滚下限 `assets/floor.json`，记录已接受的 `{seq, key_id}`。
- 资产库根：默认与 `APP_ROOT` 同级的 `Operon-assets/`
  （`operon/assets/store.py:39`）。
- 环境锁与运行租约：给条目提供引用计数与 `asset_in_use` 判定依据。
- 可选来源：胶囊声明、环境锁、或本地目录与校验过 sha 的 HTTP 镜像（白名单）。
- 平台标签（`win-x64`/`linux-x64`/`darwin-arm64`/`any`）与条目来源列表。

**动作**

1. 从环境锁推导计划：`operon assets plan build --manifest ... --keyring ...
   --lock <env.lock> --out <plan>`（`operon/cli.py:412-421`）。
2. 也可以从胶囊声明推导：`operon assets plan build --from-capsule <staged dir>`
   （`operon/cli.py:417`）。
3. 校验清单：Ed25519 验签、`expires_at` 窗口、`seq` 相对 floor 单调；失败分别是
   `manifest_signature_invalid`、`manifest_expired`、`manifest_stale`
   （`operon/assets/manifest.py:194`）。
4. 核对解释器条目：钉死 standalone CPython，运行期不得出现 `uv`，否则
   `asset_uv_forbidden`（ASSET-MANIFEST-v1 §3「条目类型」）。
5. 下载前做配额与空余空间预检，超限抛 `asset_quota_exceeded`
   （`operon/assets/store.py:53-60`）。
6. 按条目物化到
   `Operon-assets/<interpreters|dependencies|resources>/<id>-<version>`
   （`operon/assets/store.py:46-51`），每个归档先比对 sha 再解包
   （`operon/assets/materialize.py:109`）。
7. 解包时拒绝重复成员、链接、设备、越界成员与超限解压
   （`operon/assets/materialize.py:31-101`）。
8. 物化后扫描 `.pth`、`sitecustomize.py`、`usercustomize.py`，命中未声明路径即
   `asset_untrusted_content`（`operon/assets/store.py:27`）。
9. 把胶囊里的算子计划与共享资产注入本地库：`operon assets plan inject
   --from-capsule <dir>` 或 `--from-library`（`operon/cli.py:431-436`；
   `operon/assets/inject.py:160`）。
10. 清理按引用计数走：`operon assets gc` 只清零引用且超过保留窗口的条目
    （`tests/test_assets_gc.py`）。
11. 镜像下载按白名单 host 依次换源：每个 URL 自带 `sha256` 与 `size`，首字节不符
    即换源，换源用尽仍不符即 `asset_sha_mismatch`（`operon/assets/install.py:138`）。
12. 轮换密钥时先发新 `key_id` 的清单，再把旧 key 写进 `revoked_keys`；随包的
    `assets/keys.json` 只读，轮换不需要改代码（ASSET-MANIFEST-v1 §2）。

**协议约束**

- 必须把资产库放在 `APP_ROOT` 之外的本机独占目录（`Operon-assets/` 或
  `%LOCALAPPDATA%\Operon\assets`），并以只读方式共享给运行；禁止算子写回库
  （ASSET-MANIFEST-v1 §1、§4）。
- 禁止把资产库叫 pool：资产面是 HTTP `assets`（`/api/v1/assets/...`）与
  `operon assets`，`/api/pool` 与 `operon_pool_*` 留给计算调度
  （ASSET-MANIFEST-v1 §1；对照 `operon/action_registry.py:272-281`）。
- 必须先验签名再物化：对 `JCS(envelope_without_signature)` 做 Ed25519 校验，不过
  即 `manifest_signature_invalid`；禁止先下载后验签（ASSET-MANIFEST-v1 §2）。
- 必须拒绝过期与回滚：`expires_at - issued_at` 不超过 30 天，`seq` 小于 floor 即
  `manifest_stale`，未知或已撤销 key 即 `manifest_key_unknown`
  （ASSET-MANIFEST-v1 §2）。
- 必须让链接与模式由清单决定：`mode` 默认 `copy`、`symlink` 只对
  `kind:"resource"` 且仅当清单声明时生效；目标 realpath 必须在库根内，逃逸即
  `asset_link_escape`，目标 sha 不符即 `asset_link_invalid` 且不发布半棵树
  （ASSET-MANIFEST-v1 §3）。
- 必须让每个条目带 `size` 与 `sha256`，落盘后逐字节比对，不符即
  `asset_sha_mismatch`（ASSET-MANIFEST-v1 §2、§4）。
- 禁止运行期调用 `uv`：解释器与依赖层钉死，锁记录 `interpreter_sha256` 与 bundle
  sha，运行路径出现 `uv` 即 `asset_uv_forbidden`（ASSET-MANIFEST-v1 §3）。
- 必须让环境 generation 不可变：已发布 generation 的清单与字节不得重写，换环境只
  产生新 generation，在跑的租约按其绑定 generation 继续
  （ASSET-MANIFEST-v1 §4、§5；`operon/environment_store/service.py:73`）。
- 禁止删除仍被环境锁、运行租约或 pin 的胶囊引用的条目；这类卸载必须回
  `asset_in_use`（ASSET-MANIFEST-v1 §5）。
- 禁止在字节未确认时立新条目：GC 只清零引用且超出保留窗口的条目，ENOSPC 中途只
  留可续传 partial，「有效」条目不因部分下载而出现（ASSET-MANIFEST-v1 §5）。
- 必须让清单一发布即不可变：同 `seq` 不同字节视为签名不匹配，改条目只能出新
  `seq`（ASSET-MANIFEST-v1 §2）。

**产物与可见结果**

- `Operon-assets/` 下的只读条目与 `asset-index/1` 索引
  （`operon/assets/store.py:30`）。
- 资产计划 JSON 与就绪报告 `readiness_report`（`operon/assets/install.py:252`）。
- HTTP 可见：`GET /api/v1/assets/plans`、`GET /api/v1/assets/plans/{identifier}`、
  `POST /api/v1/assets/plans`（`operon/action_registry.py:272-281`；实现见
  `src/web/asset_plan_api.py:136`）。
- 条目安装/校验/预检路由：
  `/api/v1/assets/{status,install,preflight,verify}`
  （`operon/action_routes_generated.py:146-151`）。
- 未就绪条目与缺失依赖由 `readiness_report` 的 `missing[]` 暴露，安装前据此决定
  是否继续（`operon/assets/install.py:252`）。

**失败与恢复**


```
asset-plan.json
├── entries[]     条目：逻辑名、来源、摘要、模式（copy/link）
└── 每项状态：ready | missing | mismatch | stale
```

条文全文见 `docs/design/protocols/ASSET-MANIFEST-v1.zh.md`（英文正本 `ASSET-MANIFEST-v1.md`）；下列只保留必须、禁止与失败码，不重复条文。

- 必须：清单 Ed25519 签名、JCS 编码；`expires_at - issued_at <= 30 天`，`seq` 严格递增，发布即不可变；`assets/floor.json` 防回滚。
- 禁止：把离线资产存储叫“pool”（该名保留给计算调度器）；运行时调用 `uv`（`asset_uv_forbidden`）。
- 必须：物化只读；链接只对 `kind:"resource"` 且解析后必须落在资产根内，逃逸为 `asset_link_escape`。
- 必须：按引用计数回收；被环境锁、运行中租约或胶囊引用时禁止删除（`asset_in_use`）。
- 失败码：`manifest_signature_invalid`、`manifest_stale`、`manifest_expired`、`manifest_key_unknown`、`asset_sha_mismatch`、`asset_untrusted_content`、`asset_quota_exceeded`。


#### 2.6 计划与指令：用户面向树，网关负责调度

**目的** 用户只面向树操作：选一棵树，交给它一个任务。任务以两种形式表达——**计划**（长期、可复用的声明）与**指令**（一次性、小体积的请求）。计划由树发布到网关，指令由客户端发给网关；网关校验、选树、派发，执行树跑完返回**一次性回应**，长期结果留在执行树的运行目录里。树与树之间不互连，网关是唯一外部出口，也是唯一调度者。

**前提：每个根恒有一个网关。** 网关不是可选项：“没配置”不等于“没有网关”——`gateway_command()` 在无配置时返回 `[sys.executable, "-m", "operon", "gateway", "serve"]`，`OPERON_GATEWAY_COMMAND` 或 profile 的 `pool.gateway_command` 只能覆盖启动 argv，不能取消角色。访问网络面前由 `ensure_gateway` 在 `gateway.lock` 内按需拉起；同一根同一时刻最多一个进程（`gateway.json` 记录 pid/pgid），第二个并发调用返回同一个 pid、不再 spawn；进程崩溃或被杀后下一次 `ensure_gateway` 自动清理陈旧记录并重启；空闲超过 `idle_seconds` 由 watchdog 退休，但退休只删进程记录（`state: stopped`），下一次访问照常拉起。网关**无状态**：计划在 PlanStore、运行在树，重启不丢状态；身份 `root_fp` 由网关根目录算出、跨重启不变，`instance_id` 每次启动新。网关只监听回环（`127.0.0.1`/`localhost`/`::1`），非回环绑定直接 `gateway_config_invalid`；树、Studio 与 CLI 都不监听端口，对外传输只由对等网关承担。协议见 GATEWAY-v1。

**前提与输入**

- 已注册并信任的网关（默认本根）：`POST /api/v1/remotes`、`.../{key}/connect`、`.../{key}/trust`（`operon/control_api.py:628-643`）。
- 树侧的槽：`versions/<version>/slots/<abi>/<slot_version>/`，ABI 与版本在装树或装槽时确定（§2.1）。
- 网关侧的槽清单：只记录 `tree_fp`、`slot_abi`、`slot_version`、`sdk_sha256` 与就绪度，不拥有槽。
- 网关侧的计划库（PlanStore）：`(tree_fp, scope)` 到多版本计划的映射。
- 胶囊的 `ecosystem` 声明：槽 ABI、`min_slot_version`、SDK 摘要（§2.4）。
- 指令的幂等键与 TTL 时钟。

**模型：计划。** 计划是长期对象，发布后不可变，身份 = `plan_id` 加 `sha256`。它归属发布它的树；同一个 `(tree_fp, scope)` 允许多个版本并存，默认取最新，指令可以钉住某一个 sha；超过 TTL 即 `plan_stale`。按用途分三类 scope：

- `asset`：资产清单与物化顺序（§2.5）。
- `capsule-init`：把一个已定稿的计划打包成胶囊所需的输入与槽要求。
- `capsule-run`：运行一个胶囊所需的槽版本与资产绑定。

**模型：指令。** 指令是一次性小请求（≤ 4 KiB），引用 `plan_id` 与 `sha256`，由网关校验归属与新鲜度、选树、派发。执行完成返回一次性回应（同步 JSON）；同一幂等键在 24 小时内重复提交，返回同一回应，不重复执行。

**模型：回应不是回执。** 回应是本次请求的同步答复（接受、拒绝或结果引用）；回执是执行侧的长期文件 `runs/<run_id>/receipt.json`，随结果胶囊与运行目录存在，由执行树写、owner 只读拉取（§2.7）。回应不进 `runs/`，也不产生回执。

**模型：协议对称。** 计划与指令都只面向“某个网关”：`publish`/`list`/`get`/`revoke` 与 `issue` 是同一套动词，目标默认 `gateway: current`（网关解析为本根）；显式指定时写网关 id/profile，网关列表里的成员没有“本地/远端”类型之分。网关内部再决定路由到本根树还是对等网关——网络传输的延迟与代价是实现细节，写进运维提示，不进协议语义；协议里没有`target=self`，也没有 `remote_*` 专属动词或第二套 API。

**模型：槽属于树。** 槽装在树里，选槽是树内的事；网关只记录清单，用它匹配指令与计划的要求。因此“指定槽版本”是打包链路能做的事，“指定执行树”两条链路都不能做。

**两条链路。**

| 项目 | 打包（`capsule-init`） | 运行（`capsule-run`） |
| --- | --- | --- |
| 默认网关 | 本根 | 本根，可改选 |
| 可否指定槽版本 | 可以 | **不可以**，版本要求来自胶囊的 `ecosystem`/`slots` |
| 可否指定树 | **不可以** | **不可以** |
| 谁选树 | 网关按指定版本选 | 网关按胶囊要求选 |
| 无匹配时 | `no_capable_tree`，附可用版本，提示“请安装更多树” | `no_capable_tree` |

跨网关打包允许，但劝阻：输入要过网络，损耗大于收益。

```mermaid
flowchart LR
  C[客户端] -->|指令| G[网关]
  T[树] -->|发布计划| G
  G -->|打包 capsule-init| P[本根树，可按版本匹配]
  G -->|运行 capsule-run| E[按槽清单选出的执行树]
```

**时序**

```mermaid
sequenceDiagram
    participant C as 客户端
    participant T as 树
    participant G as 网关
    participant E as 执行树
    T->>G: 发布计划（plan_id + sha256、scope、TTL）
    Note over G: PlanStore 记录；同 (tree, scope) 多版本并存
    C->>G: 指令（plan_id + sha256，≤ 4 KiB，幂等键）
    G->>G: 校验归属与新鲜度（plan_stale）
    G->>E: 按槽清单选树并派发
    E-->>G: 一次性回应（接受 / 拒绝 / 结果引用）
    G-->>C: 回应
    Note over E: 长期结果写 runs/<run_id>/receipt.json
```

**动作**

1. 树发布计划：按 `PLAN-PUBLISH-v1` 提交 `plan_id`、`sha256`、scope、TTL 与归属；网关写 PlanStore 并返回记录。
2. 客户端发指令：小 JSON，带 `plan_id`、`sha256` 与 `idempotency_key`，超过 4 KiB 即 `instruction_payload_too_large`。
3. 网关校验：计划存在、归属正确、sha 匹配、未过期、指令未超限；不合法即拒绝，不改网关状态。
4. 网关选树：按 scope 与胶囊/计划要求匹配槽清单；无匹配回 `no_capable_tree`，附可用版本与缺失项。
5. 执行树执行：在本地按 `RECEIPT-STATE-v1` 推进并向 `runs/<run_id>/` 写结果；网关不执行任务。
6. 回应：同步返回接受、拒绝或结果引用；失败带稳定失败码。

**协议约束**

- 必须：树只“发布计划、发布指令”，不发起树到树的连接；网关是唯一外部出口（§1.1；REMOTE-CAPSULE-v1 §2.1）。
- 必须：计划发布后不可变；同一 `(tree_fp, scope)` 多版本并存，默认最新，指令可钉 sha（PLAN-PUBLISH-v1）。
- 必须：指令 ≤ 4 KiB，带 `plan_id`、`sha256` 与幂等键；24 小时内重复提交回放同一回应（INSTRUCTION-v1）。
- 禁止：运行链路指定槽版本；版本只来自胶囊 `ecosystem`/`slots`（§2.4；SLOT-ABI-v1）。
- 禁止：用户直接指定执行树；选树只由网关做（INSTRUCTION-v1）。
- 必须：计划与指令共用一套面向网关的动词（`publish`/`list`/`get`/`revoke`、`issue`），默认 `gateway: current`；不得出现 `target=self`、`remote_*` 或按“本地/远端”分叉的第二套 API（PLAN-PUBLISH-v1 §0；INSTRUCTION-v1 §0）。
- 必须：计划库落在 `<root>/pool/plans/<tree_fp>/<scope>/`（多版本 + `latest.json`），指令幂等记录落在 `<root>/pool/instructions/<key>.json`；HTTP 面为 `POST/GET /api/pool/plans`、`GET /api/pool/plans/{tree}/{scope}/{sha}`、`POST /api/pool/instructions`，只读查询允许匿名（`src/web/pool_plan_api.py`）。
- 必须：客户端也不直接运行图——`operon run`、画布 Run、MCP 的 run 动作先在服务端把图封装成临时胶囊（`origin.kind=session-run`），再交池派发；绕过胶囊的执行入口返回 422，不回退直接执行（§3；`operon/capsule/session_run.py`、`tests/test_capsule_only_run.py`）。
- 必须：回应与回执分离——回应是同步 JSON，回执只在执行树产生（§2.7；RECEIPT-STATE-v1 §2）。
- 失败码：`plan_not_found`、`plan_stale`、`plan_sha_mismatch`、`no_capable_tree`（附可用槽版本）、`instruction_payload_too_large`、`idempotency_conflict`、`gateway_unreachable`。

**产物与可见结果**

- 计划记录：`plan_id`、`sha256`、scope、TTL 与归属树。
- 指令回应：接受 / 拒绝 / 结果引用，与失败码。
- 回执：执行树 `runs/<run_id>/receipt.json`（§2.7）。

**失败与恢复**

- 网关不可达：客户端拒绝并保留指令，幂等键允许重试；不回退为直连某棵树。
- 网关起不来：`gateway_spawn_failed` / `gateway_exited`；客户端保留请求并重试，下一次 `ensure_gateway` 在锁内重启，同样不回退为直连某棵树。
- 计划过期：`plan_stale`，需重新发布；不自动沿用旧版本。
- 无匹配槽：`no_capable_tree`，列出可用版本与缺失项，提示安装更多树。
- 执行中失败：回应记失败码；回执保留已完成 step，下次从检查点继续（§2.7）。

##### 2.6.1 远程作业台账与运行时轮询

应用运行期间由 `RemoteRuntime`（`operon/remote/runtime.py:308`）在后台线程轮询：
默认 20 秒一次，可用 `operon.remote.poll_seconds` / `OPERON_REMOTE_POLL_SECONDS`
覆盖。每一轮遍历已配置的 remote 连接（`src/web/remote_service.py` 的
`RemoteManager`），未连接时先自动 `connect()`；连接失败只记
`unreachable` 并按 30/60/120/240/300 秒指数退避，不阻塞线程、不忙等。
轮询只调用只读的 `capsule_inventory`（`operon/remote/plan_service.py:497`），
返回胶囊 id、`plan_sha256`、导入时间与 run 状态摘要，不含输入字节、输出或
文件路径。提交后的作业记录在 `<profile_dir>/remote-jobs.json`
（`operon/remote/runtime.py:139` 的 `RemoteJobLedger`）：字段为
`connection, job_id, capsule_id, run_id, submitted_at, last_poll_at,
status(submitted|running|awaiting_pull|pulled|failed|unreachable), last_error,
receipt_path`，临时文件 + `os.replace` 原子写，进程内共享锁串行化追加，
损坏文件先隔离为 `remote-jobs.json.corrupt-<ts>` 再重建。远端 run 完成即标
`awaiting_pull`，同一轮调用 `capsule_archive` 拉回并由
`remote_ops.fetch_capsule` 以 `trust="returned"` 本地导入，校验 plan/run
摘要后标 `pulled` 并写回 `receipt_path`；失败保留 `awaiting_pull` 与
`last_error`，下一轮再试，成功一次后不再重复拉取。

条文全文见 `docs/design/protocols/REMOTE-CAPSULE-v1.zh.md`（英文正本 `REMOTE-CAPSULE-v1.md`）；下列只保留必须、禁止与失败码，不重复条文。

- 必须：两条通道——独立连接上的控制 RPC，加 `TransferStore` 数据通道；不新增 HTTP 端点，胶囊以可续传分段传输，绝不单条 JSON 发送。
- 必须：`capsule.accept` 指名 `executor_tree_fp`（必选树）与 `node_id`；一次性令牌 `session_binding = HMAC-SHA256(session_key, token_id || plan_sha256 || size)`，复用即 `accept_token_invalid`，首段前先预留配额。
- 必须：ADAPTIVE-TRANSFER-v1——`size < 32 MiB`、速率 < 4 MiB/s 或 RTT > 300 ms 用单流，否则 `segments = clamp(ceil(size / 64 MiB), 2, 8)`；无法同时满足则 `transfer_plan_invalid`，在首段前拒绝。
- 禁止：`tar.extractall`；符号链接、设备、ADS、PAX 覆盖一律拒绝；解压限制 200,000 条目、4 倍未压缩、压缩比 100、单文件 1 GiB。
- 必须：返回时校验计划摘要等于提交值，否则 `capsule_content_violation` 并隔离为不可信；兼容性只由协议 major 决定，应用版本差不 gate 执行。
- 失败码：`reservation_conflict`、`transfer_segment_mismatch`、`extraction_limit`、`needs_slot`、`needs_assets`、`holder_lost`、`cancel_unsupported`、`env_score_unsupported`。


#### 2.7 运行与回执

**目的** 一次运行如何以 step 为单位推进，回执在什么位置产生、由谁写，
owner 从哪里只读地取回；以及运行期轮询与单向信道的边界。

**前提与输入**

- 胶囊已 accept：plan tree 在 `workspace/capsules/<capsule_id>/` 下冻结，
  `plan_sha256` 已固定，之后不再改动（`operon/capsule/service.py`）。
- 本次运行独占一棵 run tree：`runs/<run_id>/`，`run_id` 是全局唯一
  UUIDv7，`run.json` 的 schema 为 `capsule.run/1`（见 §2.6.1）。
- executor 的身份在 `trees.json` 里：`tree_fp` 与 `public_key_b64`；
  密钥缺失时回执只能记为未验签，不能记为已验签（附录 B.7）。
- 树的每个子进程登记在 `root/run/processes/<tree_fp>.json`，
  崩溃后由 `terminate_tree` 按进程组清理（附录 B.2）。
- owner 侧连接必须可解析：`operon/remote_ops.py:203` 的
  `ensure_connection` 在任何远端读之前调用，未连接即报错。
- 运行期 owner 可以离线：回执留在 executor 的 run tree 里等下一次拉取，
  executor 不需要 owner 在线也能跑完（REMOTE-CAPSULE-v1 §10）。
- 只有两类结果需要回执：作业结果与资产安装结果；其余是查询，
  由 owner 在运行期轮询，不走回执通道。
- 回应不产生回执：回应是本次请求的同步 JSON；回执只在执行侧产生，
  随结果胶囊与运行目录存在（§2.6）。

**动作**

1. 提交运行：`operon remote submit` 进入 `operon/remote_ops.py:404-497`，
   远端由 `operon/remote/plan_service.py:53-61` 的 `run_capsule` 应答。
2. executor 建 run tree 并写 `run.json`，此后该运行的写入都落在
   `runs/<run_id>/` 内（`operon/capsule/service.py` 的 `CapsuleService.run`）。
3. 每个 step 开始前按声明的输入摘要校验，不符则不执行该 step
   （RECEIPT-STATE-v1 §2；实现见 `operon/capsule/receipt.py`）。
4. 每个 step 的结果追加一行到 `events.log`，同时推进 `control.json`
   的游标与 `anchor.json` 的 `epoch`/`head_seq`/`head_sha256`
   （`operon/run_history.py`）。
5. step 边界同时是检查点：`control.json` 在此推进提交游标，
   进程崩溃后从这里继续（RECEIPT-STATE-v1 §3.1；`operon/run_history.py`）。
6. 运行结束或失败时导出回执：`operon/capsule/service.py:1924`
   的 `write_run_receipt` 写 `runs/<run_id>/receipt.json`，
   schema `capsule-run-receipt/1`，只写在 `runs/` 下、不写 `plan/`。
7. 取消在检查点生效：holder 在步间写 `cancel_requested`，再把胶囊以
   `cancelled` 交回（REMOTE-CAPSULE-v1 §6）；当前无对应路由，见末条。
8. owner 取回执：本地 `runs/<run_id>/receipt.json`，或网关
   `GET pool/receipts/<dispatch_id>`（HTTP 独占项）。
9. 清单类信息不进回执：`operon/remote/runtime.py:431-455` 的
   `poll_connection` 先连接、再读 `capsule_inventory`
   （`operon/remote_ops.py:330-337`），失败按退避重来。
10. 方法名必须在冻结的执行方法列表内：`run_capsule`、
    `capsule_receipt`、`capsule_inventory`；新方法要先进协议再进服务
    （REMOTE-CAPSULE-v1 §4；`operon/remote/plan_service.py:53-61`）。

**协议约束**

- 必须：`events.log` 只追加 JSONL，唯一合法写者是 executor 进程；
  owner 只读拉取，禁止追加、禁止回写（RECEIPT-STATE-v1 §1、§4；
  `operon/run_history.py`）。
- 必须：每行带 `seq`/`epoch`/`prev_sha256`/`sha256`/`signature`，
  首行的 `prev_sha256` 是 64 个零；尾行残缺按截断处理，不按链断处理
  （RECEIPT-STATE-v1 §2；`operon/capsule/receipt.py:105-121`）。
- 必须：租约由 executor 应用签发、按沙箱而不按机器，字段含
  `epoch`/`holder_id`/`executor_tree_fp`/`ttl_seconds`；接管只对
  holder 已消失的 `interrupted` 租约合法，且必须原子地把 `epoch` 加一
  （RECEIPT-STATE-v1 §5）。
- 失败即：读到 `epoch` 低于 anchor 的行必须整行拒收，报
  `receipt_stale_epoch`（RECEIPT-STATE-v1 §5）；该码在当前工作树内
  尚无实现，见本节末条。
- 必须：恢复只取「连续、哈希链完整、epoch 合法且 `seq <= head_seq`」
  的最长前缀；被篡改的段要标记出来，不得静默重跑
  （RECEIPT-STATE-v1 §6；`operon/run_history.py`）。
- 需要回执的只有作业结果与资产安装结果：权威副本是
  `runs/<run_id>/receipt.json`（`operon/capsule/service.py:1924`）
  或网关 `GET pool/receipts/<dispatch_id>`；拉不到即失败或等下一轮，
  禁止 executor 回连，禁止 owner 反向读 executor 的回执文件。
- 不需要回执的是胶囊清单/库存：owner 运行期轮询只读 RPC
  `capsule_inventory`，状态词表固定为
  `prepared/running/completed/failed/cancelled`
  （`operon/capsule/run_model.py:1-10`）；方法名已登记在
  `operon/remote/plan_service.py:53-61`（旧报告称「方法表尚无此项」，
  与当前工作树相反，锚点以工作树为准）。
- 禁止：把回执当防篡改证据。胶囊进程与 executor 同账户，回执与索引
  可被同账户改写（附录 C.6 A5、A20）。

**产物与可见结果**

- 运行树：`runs/<run_id>/` 下的 `run.json`、`events.log`、
  `control.json`、`anchor.json`、`receipt.json`。
- owner 账本：schema `remote-job-ledger/1`
  （`operon/remote/runtime.py:37`），作业在 `awaiting_pull` 与 `pulled`
  之间迁移（`:42-43`），拉取失败留在 `awaiting_pull`。
- 失联可见态：`mark_unreachable` 只标记在途作业，已 `pulled` 的不回退
  （`operon/remote/runtime.py:281-283`）；`last_poll_at` 与
  `last_error` 供 UI 一句话说明连接状态（`:455`）。
- Studio/UI 可见：`capsule_inventory` 的结果按 5 秒缓存展示
  （`operon/remote/runtime.py:53`、`:567-575`）。
- 回执可读性一致：本地 `receipt.json` 与网关
  `GET pool/receipts/<dispatch_id>` 返回同一 schema
  `capsule-run-receipt/1`，字段名与语义相同（附录 B.7）。

**失败与恢复**


```mermaid
stateDiagram-v2
    [*] --> queued
    queued --> running
    running --> succeeded
    running --> failed
    running --> cancelled
    queued --> withdrawn
    succeeded --> [*]
    failed --> [*]
    cancelled --> [*]
    withdrawn --> [*]
```

##### 2.7.1 回执的运行时拉取

回执不再依赖调用方停在 `wait_receipt`：`remote submit` 之后即使无人等待，
运行时线程也会在后续轮询中把远端回执与结果胶囊拉回并更新台账。提交入口在
缺少连接时先 `ensure_connection`（`operon/remote_ops.py:203`），连不上才报
`remote_unreachable`；资产计划检查/下载等远端处理同样先建连、再读 inventory，
本地没有缓存也先连接判断而不是直接拒绝。该路径的离线测试为
`tests/test_remote_runtime.py`（fake client/inventory/archive，不联网）。

条文全文见 `docs/design/protocols/RECEIPT-STATE-v1.zh.md`（英文正本 `RECEIPT-STATE-v1.md`）；下列只保留必须、禁止与失败码，不重复条文。

- 必须：`events.log` 只由执行树写、只对执行树可读；owner 只消费已签名 `receipt_delta`，验证签名后按 `origin == owner.tree_fp` 过滤。
- 必须：每行哈希链加 Ed25519 签名，`seq` 从 1 连续；追加前做 epoch CAS（`receipt_epoch_conflict`），追加用 `O_APPEND` 加单次 `write()` 加 `fsync`。
- 必须：步骤状态与合法前驱按状态表；运行级行 `step_id: null` 且不得与步骤状态同行，运行行之后禁止再出现步骤行。
- 禁止：对 `effects:"external"` 且处于 `interrupted`/`recovery_required` 的步骤自动重跑（`resume_unsafe_effect`），除非显式 `retry_unsafe`。
- 失败码：`receipt_unauthenticated`、`receipt_truncated`、`receipt_stale_epoch`、`receipt_signature_invalid`、`receipt_unknown_executor`、`receipt_origin_mismatch`、`lease_expired`、`state_transition_invalid`。

```
operators/<name>/<version>/
├── operator.json        声明：名称、版本、槽版本、参数 schema
├── implementation.py    入口实现
├── <name>.md            节点旁文档
└── operon-slot.json     槽：ABI 版本、输入/输出签名
```

条文全文见 `docs/design/protocols/SLOT-ABI-v1.zh.md`（英文正本 `SLOT-ABI-v1.md`）；下列只保留必须、禁止与失败码，不重复条文。

- 必须：槽运行时 `operon_slot` 与 SDK 切片 `sdk/` 是两个命名空间，永不合并；槽禁止导入 `src.web.*`、`operon.web` 或任何 HTTP/UI 模块。
- 必须：`step_worker` 只允许 stdlib、`operon_slot`、`operon_sdk`、切片内模块与环境模块，其余绝对导入以 `slot_abi_violation` 失败。
- 必须：计划树只读物化（0444/0555），`runs/<step_id>/` 是唯一可写树，`memory.json` 是不可信数据。
- 必须：SDK 切片随槽；`sdk_tree_sha256` 与胶囊声明的 `required_sdk_sha256` 不等即 `needs_slot`，绝不回退；已发布算子导入落在切片外使发布失败（`sdk_slice_incomplete`）。
- 失败码：`slot_abi_violation`、`needs_slot`、`sdk_slice_incomplete`、`unsupported_platform`。


#### 2.8 回传与恢复

**目的** 把执行方的 run tree 以结果胶囊带回 owner，并让带回的内容
在本地可被重新验证；崩溃或断线之后，从最后一个可验证摘要继续。

**前提与输入**

- 运行已结束或已失败，`runs/<run_id>/receipt.json` 已写出，
  schema 为 `capsule-run-receipt/1`（`operon/capsule/service.py:1924`）。
- 胶囊身份不变：`capsule_id = "sbx1_" + plan_sha256`，加 run 之后
  `plan_sha256` 仍须等于提交前的值（CAPSULE-MANIFEST-v1 §9）；
  前缀 `sbx1_` 以冻结协议为准，不做迁移（附录 C.3 B-1）。
- 归档内路径必须过 `CAPSULE-PATH-v1` 语法，越界或非法成员
  失败即 `capsule_path_rejected`（REMOTE-CAPSULE-v1 §9）。
- 兼容门先过：`capsule.accept` 检查 slot_abi / capsule_schema /
  remote_protocol 的主版本与 `required_assets[]`，应用版本差异
  只记警告并写入 `executed_by`（REMOTE-CAPSULE-v1 §8）。
- owner 侧连接在拉取前已建立（`operon/remote_ops.py:203`）。
- 归档上限 64 MiB，超限报 `archive_too_large`（HTTP 413），
  禁止截断或静默丢 run 内容（CAPSULE-MANIFEST-v1 §9）。
- 本地导入需要 `trust="returned"` 这个信任级
  （`operon/remote_ops.py:643`、`:659`）。

**动作**

1. executor 导出归档：`capsule_archive` 方法
   （`operon/remote/plan_service.py:57`）把 plan tree 与
   `runs/<run_id>/` 一起打包（导出入口见 `operon/capsule/service.py`，
   附录 C.3 B-5 记 `:1916/2220`）。
2. owner 显式拉取：`operon remote capsule-fetch`
   （`operon/remote_ops.py:609-659`，含 `fetch_capsule(capsule_id, run_id)`）。
3. HTTP 入口同一条能力：
   `POST /api/v1/remote/capsules/{capsule_id}/fetch`
   （`src/web/remote_capsule_api.py:142-149`）。
4. `operon remote submit` 默认就在提交后拉取并导入：
   `operon/remote_ops.py:404-497`，docstring 明写归档落在
   `download_dir` 并以 `trust="returned"` 导入（`:419`）。
5. 导入时重算摘要：`tree_sha256` 排除 `receipt.json` 后重算，
   逐个核对 `outputs[]` 的摘要（CAPSULE-MANIFEST-v1 §9）。
6. 记名留痕：把 executor 的名字与 job id 写进导入记录，作为
   审计线索（CAPSULE-MANIFEST-v1 §9；`operon/remote_ops.py:643`）。
7. 回执落位：远端回执记录 `remote-receipt/1` 里给出
   `run_receipt.path`/`tree_sha256`/`outputs` 数量
   （`operon/remote/plan_service.py:471-482`），本地以该路径读 run tree。
8. 复核：`operon remote receipt <job>` 读 anchor 的 `head_seq`，
   与本地账本记录的 `receipt_path` 对照（附录 C.3 C-1）。
9. 崩溃恢复：按 RECEIPT-STATE-v1 §6 取最长可验证前缀，逐 step
   判定跳过或重执行，并在每个检查点重算 `tree_sha256` 与 anchor 比对。
10. 取消后的找回：被回收的胶囊以 `recovery_required` 返回，
   走同一条 fetch 链路落到本地，再按 §6 在本地恢复
   （REMOTE-CAPSULE-v1 §6）。

**协议约束**

- 必须：executor 从不回连 builder；builder 只能拉取
  （`capsule_archive` 后 `remote capsule-fetch`），
  禁止 callback、webhook、反向 SSH（CAPSULE-MANIFEST-v1 §9）。
- 禁止：executor 写 `plan/`；返回归档的 plan 摘要必须等于
  提交前记录的身份值，否则失败即 `capsule_content_violation`
  （CAPSULE-MANIFEST-v1 §9）。
- 必须：每 run 一份交付副本 `runs/<run_id>/receipt.json`，
  字段为 `run_id`/`status`/`outputs[]`/`records`/`tree_sha256`；
  builder 必须排除该文件后重算 `tree_sha256`（CAPSULE-MANIFEST-v1 §9）。
- 必须：run tree 不可验证时失败即 `capsule_return_invalid`，
  不得把未验证的内容以 `trust="returned"` 落库
  （CAPSULE-MANIFEST-v1 §9）。
- 必须：anchor 留在 executor 的 run history；`remote receipt` 读 anchor，
  读不到才回退到交付副本（CAPSULE-MANIFEST-v1 §9；
  RECEIPT-STATE-v1 §1）。
- 必须：owner 逐事件验签 `receipt_delta`，只保留
  `origin == owner.tree_fp` 的行，把 `to_seq` 记为游标；
  禁止读 executor 的回执文件（REMOTE-CAPSULE-v1 §10）。
- 失败即：拉取超时或对端不可达，作业留在 `awaiting_pull`
  并在下一轮重试，禁止把半截归档导入
  （`operon/remote/runtime.py:509-543`）。
- 必须：恢复时 `external` step 的末状态是 `effect_begin` 而无
  `effect_committed` 时不得重跑，除非调用方显式传 `retry_unsafe=true`
  （RECEIPT-STATE-v1 §6）。

**产物与可见结果**

- 结果胶囊：`.capsule` 归档，`archive_sha256` 覆盖 plan 与 run，
  导入后本地多一份 run tree 与一份回执。
- 本地账本：作业从 `awaiting_pull` 迁到 `pulled`，并记
  `receipt_path`、`run_id`、`last_poll_at`
  （`operon/remote/runtime.py:536-543`）。
- 落盘位置：归档写在调用方给的 `download_dir`
  （`operon/remote_ops.py:609-659`），`receipt.json` 留在 run tree 内。
- 测试面：`tests/test_capsule_return.py` 覆盖回传与
  `trust="returned"` 导入。
- 归档摘要：`archive_sha256` 覆盖 plan 与 run，与 `plan_sha256`
  一起进回执，任一与本地重算值不符即拒绝导入
  （CAPSULE-MANIFEST-v1 §9）。

**失败与恢复**

- 拉取回执失败：作业保持 `awaiting_pull`，按退避重试；连接不存在时先 `ensure_connection` 再拉。
- 回传中网络中断：本地 run tree 不受影响，重新 `remote capsule-fetch`；归档分片按摘要重取，坏片不落库。
- `archive_sha256` 或 `plan_sha256` 与本地重算不符：拒绝导入，作业停在 `awaiting_pull` 并记失败原因。
- 导入 `trust="returned"` 失败：不写 run tree，远端回执仍在，可重试取回。

#### 2.9 升级与删除

**目的** 新版本如何进入安装根而不影响旧树；任意一棵树怎样删除；剩零棵树与卸载分别在什么
边界上。

**前提与输入**

- `trees.json`（schema `operon-trees/1`）是树身份的唯一权威；没有 `current` 指针，也没有
  `active`/`retired` 状态。
- `root/` 是跨版本共享的固定根，也是最小不可替换单元：装树、删树都不动它，只有卸载清除
  （§2.1、§2.10）。
- 待装 payload 带摘要；目录名 `<版本>-<tree_fp>` 只作展示，解析器读该树 `installation.json`
  （附录 B.2）。
- 删除前必须确认目标树不在运行：没有 server/endpoint、没有运行中任务、没有租约
  （附录 B.1）。
- `versions/` 下目录不可变：先写 staging，校验摘要后原子改名（附录 B.1）。

**动作**

1. 升级＝装一棵新树：`operon tree install --version <v> --payload <路径>`
   （`operon/tree_cli.py:157-161`）落到 `versions/<版本>-<tree_fp>/` 并写该树的
   `installation.json`（`operon/tree_registry.py`）。
2. 选树：升级后旧树一字节不动，仍是合法目标；下次 `operon run --tree <新指纹>` 就切到
   新树，不存在“改 current”这一步。
3. 降级＝再装一棵旧版本树，然后显式选它；新旧两棵可同时在册、同时运行。
4. 删树：`operon tree remove <tree_fp> --confirm <tree_fp>`
   （`operon/tree_cli.py:162-165`），`--confirm` 必须等于 `tree_fp`，否则 `invalid_request`。
5. 删除前置：只检查是否在运行（endpoint、`run/trees/<tree_fp>.lock`、租约）；运行中默认
   `tree_in_use`，`--force` 强删并给警告（`operon/tree_registry.py:201-227`）。
6. 删最后一棵：允许；删除后不重选、不改任何指针，`trees.json` 的 `trees` 表变空，安装根
   保留。
7. 卸载：删整个安装根（所有树 + `versions/` + `root/` + `assets/` + `pool/` + `run/` +
   `workspace/` + `trees.json`），这是唯一删除安装根的动作（附录 B.1）。
8. 卸载确认：对话框逐项列出将丢失的回执、胶囊、库、环境与工作区；`--keep-workspace`
   只保留 `<install-root>/workspace/`（附录 B.1）。
9. 自检：`operon selfcheck`（`operon/cli.py:228-231`）只读地检查布局、注册表、库与
   generation，输出 `operon.selfcheck/1` 报告（`operon/selfcheck.py:315`）；安装损坏时
   退出码为 2（`operon/__main__.py:28`）。
10. 单树复核：`operon tree verify <tree_fp> [--deep]`（`operon/tree_cli.py:168-170`）检查
    记录、目录、回执与清单。

**协议约束**

- 必须：升级＝装一棵新树再显式选择，禁止原地覆盖 `versions/` 下的既有目录；失败只删
  半成品树，旧树与回执不动（附录 B.1）。
- 必须：树记录不含 `state`/`current`；删除不触发任何“重选”，因为不存在可重选的指针
  （附录 B.2）。
- 必须：删任意树（含最后一棵）都合法，前置只有「不在运行」；零棵树是合法终态，安装根
  保留（§3.2 单一状态源、附录 B.1）。
- 禁止：装树或删树动 `root/`、`assets/`、`pool/`、`workspace/` 与其它树；`root/` 只能由
  卸载清除（附录 B.1）。
- 失败即：自检发现损坏必须显式报 `install_root_corrupt` 并拒绝启动，不得静默继续
  （§2.10 自检段）。
- 禁止：把 `tree_fp` 从目录名解析出来——它必须来自该树的 `installation.json` 与注册表
  记录（附录 B.2）。

**产物与可见结果**

- `trees.json` 新增或删除一条记录；没有指针文件跟着变。
- `versions/<版本>-<tree_fp>/installation.json`：`tree_fp`、`version`、`install_uuid`、
  `payload_sha256`（附录 B.2）。
- 自检报告 JSON：schema `operon.selfcheck/1`，逐项 `status` 与 `repairable` 标记
  （`operon/selfcheck.py:34-35`、`:315`）。
- 卸载后 `Operon-assets/` 与 `workspace/` 作为安装根的兄弟目录保留，`--purge-data` 只清
  `<root>/data`（附录 C.3 A-12）。

**失败与恢复**

- 新树装坏：只删 staging 与半成品，旧树与回执不动；下一次运行仍指向旧树。
- 删树中断：注册表与目录可能各删一半，自检报 `install_root_corrupt` 的可修复项，
  `--repair` 重建；不自动删目录。
- 强删运行中的树：允许（`--force`），正在写的运行按失败处理并标记中断，不假装成功。
- 卸载时有树在运行：拒绝，先停树。

**为什么这样定。** 没有“当前树”，选择就只发生在命令行与作业参数里：一次运行记录一定
指回唯一一棵树，也不会出现“删了 current 之后按什么规则重选”这类隐式行为。多棵树并存
因此是常态而不是例外——验收、回滚、灰度都靠再装一棵树完成，而不是靠切指针。

#### 2.10 接口面、自检与隔离

这一节收束三个横切面：同一套能力怎样从命令行、HTTP、MCP 与界面暴露；坏掉的安装根由谁发现；以及各棵树之间靠什么互不干扰。

```text
动作目录（一份）
├── CLI       operon <verb> <noun>
├── HTTP      POST /api/v1/<verb>/<noun>
├── MCP       operon_<verb>_<noun>
└── Studio    面板 → 同一组动作
```

**目的。** 让“能做什么”只有一个定义，四个界面只是同一份动作目录的四种投影；让坏根在第一次请求时就被拒绝，而不是运行到一半才失败。

**前提与输入。** 已登记的动作目录、树的安装记录、可写的自检结果文件。

**动作。** 动作在 `operon/action_registry.py:606` 登记一次，CLI 与 MCP 由它生成（`operon/action_cli.py:29`）；HTTP 与界面按同一路由表转发。自检 `operon selfcheck`（`operon/cli.py:228`、`operon/selfcheck.py`）核对安装记录、指针、清单与库一致性，并把结论写入 `selfcheck.last.json`，同一结论 60 秒内不重复写。

**协议约束。** 四个界面的动作集合必须同源，禁止手写第二份清单；坏根在首个请求返回 `install_root_corrupt`，不做“降级运行”；自检只读检查，`--repair` 才允许改动，且改动前先写备份。

**产物与可见结果。** 动作目录与生成的路由；`selfcheck.last.json` 与界面的最近自检时间。

**失败与恢复。** 自检失败不阻止已装树的读取，但阻止新的安装与升级；修复失败保留备份；自检结果文件损坏时视为无记录，重跑一次。

**为什么这样定。** 四个界面各写一份动作表，必然漂移成四套语义；把“能做什么”压到一处，漂移就变成生成物比对，而不是语义争论。

**隔离边界。** 一棵树一个写者（租约）；远端执行使用自己的槽与资产库，绝不借用 owner 的；资产按逻辑名与摘要寻址，不跨树共享物理路径。

### 3. 不变量

前面十节按步骤讲了系统怎么运行。这一节倒过来：有六条性质必须在任何步骤里都成立，它们是
设计约束，不是功能。违反其中任何一条，都应当按缺陷处理，而不是当作"某个模块的实现选择"。

执行路径上另有一条流程约束：树不直接运行胶囊，所有任务只由池派发（§2.6）。
它是这六条在运行入口上的投影，不是第七条性质。

客户端同样不直接运行图：`operon run`、画布 Run、MCP 的 run 动作都先在服务端把图封装成临时胶囊（`origin.kind=session-run`），再交给池派发（`dispatch_capsule(target="self")`）。任何绕过胶囊的执行入口（缺库、缺计划、绑定不全时）一律返回 422（`capsule_required`/`capsule_build_failed`），不回退到直接执行。

```mermaid
flowchart TD
  I[六条不变量] --> A[身份先行]
  I --> B[单一状态源]
  I --> C[显式失败]
  I --> D[只读校验]
  I --> E[契约边界]
  I --> F[离线优先]
```

#### 3.1 身份先行

**要求。** 树、胶囊、算子、图节点、回执行都有可独立计算的身份；任何"这是同一个东西"的
判断都必须回到身份，而不是回到路径、名字或时间戳。

**为什么。** 路径可以搬，名字可以重名，时间戳可以改；只有从头算出来的摘要能在两台机器
上得出同一个答案。整根拷贝的树会得到新的 `tree_fp`，改名后的胶囊会 `capsule_identity_mismatch`，
这些都是设计要的结果，不是瑕疵。

**在哪落地。** 树的注册表（§2.1）、胶囊清单（§2.4）、图节点 pin（§2.3）、回执链（§2.7）。

#### 3.2 单一状态源

**要求。** 一个对象的"当前状态"只能有一处权威来源，其余都是它的投影。运行状态来自事件
日志；安装状态来自注册表；资产状态来自清单与磁盘核对；连接状态是派生展示态。

**为什么。** 两份状态一定会漂移，漂移后就只能靠"以哪份为准"的临时约定，而这个约定会
随接口增加而失效。界面、CLI、HTTP、MCP 读同一份服务与同一份日志，是这个不变量的直接
推论。

**在哪落地。** 共享应用服务（§2.10 接口面、自检与隔离）、事件日志
（§2.7）、注册表（§2.1）。

#### 3.3 显式失败

**要求。** 失败必须有一个可枚举的原因码，并且不产生"半成功"的中间态。宁可不执行，
不降级执行、不尽力猜测、不静默重试到成功。

**为什么。** 部分接收、部分安装、部分回传，都会把"缺什么"变成不可判定；一旦引入静默
降级，用户看到的结果就无法再归因。协议的失败码（`resource_missing`、`capsule_path_rejected`、
`manifest_stale`、`slot_abi_violation`）就是这条不变量的具体形态。

**在哪落地。** 提交检查（§2.3）、导入校验（§2.4）、资产四态（§2.5）、握手（§2.6）、
回执链（§2.7）。

#### 3.4 只读优先，修复显式

**要求。** 自检默认只读：只报告、不改动。任何写入型修复必须由用户显式触发，并只重建
可重建物（注册表、文档、缓存），不搬用户数据、不改身份。

**为什么。** 自动修复会在问题被理解之前改变现场，让"为什么坏了"不可复现；而可重建物与
用户数据混在一次修复里，等于用便利换掉证据。

**在哪落地。** `operon doctor` 与 `--repair` 边界（§2.1）、注册表重建（§2.2）、
树身份不被修复改写（§2.1）。

#### 3.5 契约边界

**要求。** 两产品之间只通过 SDK 契约交互；应用不 import 实现，HTTP 不 import 实现；
跨版本兼容只由协议 major、槽 ABI 与 SDK 代际三项决定，不由"尽力适配"决定。

**为什么。** 一次隐式 import 就会把实现细节变成事实契约，之后任何重构都成为破坏性变更。
把兼容判据收敛成三项可检查的数字，则"能不能一起工作"可以在握手时回答，而不是在运行
到一半时才发现。

**在哪落地。** 所有权边界（§1.3）、握手三项检查（§2.6）、槽 ABI（SLOT-ABI-v1）。

#### 3.6 离线优先

**要求。** 安装、提交、执行、校验都不依赖网络；网络只用于分发（下载制品、拉取远端结果）。
离线可完成的事情，不得因为在线服务不可用而失败。

**为什么。** 分析机器的常见形态是隔离网、内网或无外网；把校验或依赖解析放到在线服务上，
等于让最关键的一步依赖最不可控的一环。资产清单、胶囊摘要、注册表都是为此设计的本地
可复验物。

**在哪落地。** 离线资产根（§2.5）、自包含胶囊（§2.4）、安装不联网校验（§2.1）、
结果回传只做拉取（§2.8）。

## 附录 A 协议索引

十三份协议各管一段生命周期，条文全文单独成册，正文只内联“必须 / 禁止 / 失败码”三类约束，不重复条文。

状态分三档。五份（`ASSET-MANIFEST-v1`、`CAPSULE-MANIFEST-v1`、`RECEIPT-STATE-v1`、`REMOTE-CAPSULE-v1`、`SLOT-ABI-v1`）于 2026-12-10 由 owner 签署冻结，记录在 `freeze.json` 与 `APPROVAL-2.5.json`；`GRAPH-v1`（2026-12-11 实现）、`PLAN-PUBLISH-v1` 与 `INSTRUCTION-v1`（2026-12-11 冻结）以及 `GATEWAY-v1`（2026-12-11 实现，未冻结）属 `PROTOCOL-STATUS.md` 的“附加协议”，在签名集之外、不改 `freeze.json`；`PROVISION-v1`、`LIBRARY-WHEEL-v1`、`OPERATOR-CATALOG-v1` 仍为草案，`OPERATOR-SDK-v4` 记录协议 4.0 的声明契约。目录下十三份英文正本与十三份中译本逐份对应，状态以各文件自己的记录为准。

| 协议 | 中文译名 | 一句话 | 正文小节 |
| --- | --- | --- | --- |
| [`PROVISION-v1`](design/protocols/PROVISION-v1.md) | 安装配置协议 | 安装根的布局、安装、删除、卸载与自检。 | §2.1 |
| [`OPERATOR-SDK-v4`](design/protocols/OPERATOR-SDK-v4.md) | 算子 SDK 协议 | 算子与 Reader 的声明契约（协议 4.0）。 | §2.2 |
| [`LIBRARY-WHEEL-v1`](design/protocols/LIBRARY-WHEEL-v1.md) | 算子库包协议 | 库以 wheel 分发、校验、安装与卸载。 | §2.2 |
| [`OPERATOR-CATALOG-v1`](design/protocols/OPERATOR-CATALOG-v1.md) | 算子目录协议 | 已安装库与算子的只读索引。 | §2.2 |
| [`GRAPH-v1`](design/protocols/GRAPH-v1.md) | 图协议 | 图的文档形态、绑定三元组与规范摘要。 | §2.3 |
| [`CAPSULE-MANIFEST-v1`](design/protocols/CAPSULE-MANIFEST-v1.md) | 胶囊清单协议 | 胶囊的两棵树、五个摘要与路径文法。 | §2.4 |
| [`ASSET-MANIFEST-v1`](design/protocols/ASSET-MANIFEST-v1.md) | 资产计划协议 | 资产清单的签名、物化、链接与回收。 | §2.5 |
| [`REMOTE-CAPSULE-v1`](design/protocols/REMOTE-CAPSULE-v1.md) | 远程胶囊协议 | 控制面、数据面、令牌与兼容闸门。 | §2.6 |
| [`PLAN-PUBLISH-v1`](design/protocols/PLAN-PUBLISH-v1.md) | 计划发布协议 | 树的计划如何发布、版本并存、TTL 与过期。 | §2.6 |
| [`INSTRUCTION-v1`](design/protocols/INSTRUCTION-v1.md) | 指令协议 | 一次性请求、幂等键、选树与一次性回应。 | §2.6 |
| [`GATEWAY-v1`](design/protocols/GATEWAY-v1.md) | 网关协议 | 一根一网关、单实例、无状态、只回环；握手、健康、方法索引与退休。 | §2.6 |
| [`RECEIPT-STATE-v1`](design/protocols/RECEIPT-STATE-v1.md) | 回执状态协议 | 执行树上的状态链、签名、租约与恢复。 | §2.7 |
| [`SLOT-ABI-v1`](design/protocols/SLOT-ABI-v1.md) | 运行槽协议 | 槽的命名空间、导入白名单与步骤 I/O。 | §2.7 |

协议内部的小节编号（如 `RECEIPT-STATE-v1 §6`）属于该协议自身，引用时写全协议名。

`PLAN-PUBLISH-v1`、`INSTRUCTION-v1` 与 `GATEWAY-v1` 是本次改造新增的协议，正文按名引用；
三份都在签名集之外，`GATEWAY-v1` 尚未冻结，状态以 `PROTOCOL-STATUS.md` 为准。

## 附录 B 实现细节

本附录按代码段组织，每段只写四件事：它在哪（文件与行号，以工作树为准）、它负责什么、它和其它段怎么接、它对应正文哪一节。不贴源码；需要时只给一行签名级引用。

### B.1 安装根与记录

- **位置。** `operon/installation.py`：`installed_root():42`、`stable_root():71`、`library_root():146`、`workspace_root():299`、`configure_environment():334`。
- **职责。** 从代码所在位置反推安装根，解析记录文件，决定库、工作区、托管池各自落在哪个目录；固定根与安装根分离时由它完成映射。
- **关系。** 被 `tree_registry.py` 与 `library_install.py` 调用；它只读文件系统与记录，不创建目录。
- **对应。** §2.1 安装一棵树。

### B.2 树注册表与租约

- **位置。** `operon/tree_registry.py`：`TreeRegistry:83`、`compute_tree_fp_v2():62`、`tree_name():74`、`require():176`、`remove():399`、`runtime_uses():254`；`operon/run_lease.py`：`acquire():101`、`TreeLease:39`。
- **职责。** 维护树清单与树指纹，提供显式选树（`require`）与安全删除；以租约保证每棵树只有一个写者。
- **关系。** 安装与删除都经过注册表；运行前向租约申请独占，删除前检查租约。
- **对应。** §2.1、§2.9。

### B.3 库安装与环境合成

- **位置。** `operon/library_install.py`：`library_preflight():294`、`install_library():1096`、`uninstall_library():1238`、`_compose_environments():536`、`ensure_environments():560`；`operon/library_wheel.py`、`operon/library_bundle.py`。
- **职责。** 校验 `.whl` 的 `RECORD`、库文档与依赖，处理同名冲突，合成运行环境，原子落盘并写库清单。
- **关系。** 上游是 `library_wheel.py` 生成或外部提供的 whl；下游写树内库目录与注册表条目；`library_pins.py` 在提交图时反向校验 pin。
- **对应。** §2.2 库与算子。

### B.4 图解析与提交

- **位置。** `operon/workflow_spec.py`：`WorkflowLoader:49`、`WorkflowResourceError:22`；`operon/canvas_api.py`、`operon/canvas_plans.py`；`operon/nodes.py`。
- **职责。** 解析图文档、校验端口类型与资源声明、按修订号做整笔事务提交、把计划树写到磁盘。
- **关系。** 读取库注册表里的算子签名；提交结果被胶囊组装与资产计划读取。
- **对应。** §2.3 图、§2.5 资产。

### B.5 胶囊组装与摘要

- **位置。** `operon/capsule/build.py`：`stage_capsule():83`、`capsule_id_for():21`；`operon/capsule/digest.py`：`plan_digest():116`、`run_tree_digest():124`；`operon/capsule/identity.py`：`verify_identity():87`。
- **职责。** 按计划树切出清单、算子切片、输入与资产；分别计算只覆盖计划部分的摘要与覆盖全树的运行摘要；写入并校验身份记录。
- **关系。** 输入来自图提交结果与库注册表；输出被 `service.py` 入队、被 `plan_service.py` 在远端校验。
- **对应。** §2.4 胶囊。

### B.6 胶囊执行与队列

- **位置。** `operon/capsule/service.py`、`operon/capsule/runner.py`、`operon/capsule/cli.py:47`。
- **职责。** 维护队列、冻结执行环境、按步骤调用工具、收集结果与声明式结果。
- **关系。** 从 `build.py` 接过胶囊目录；每步调用 `tool_runner.py`；结束时经 `receipt.py` 写事件。
- **对应。** §2.4、§2.7。

### B.7 回执账本

- **位置。** `operon/capsule/receipt.py`：`append_event():335`、`verify_chain():127`、`owner_merge():234`、`reduce_events():359`、`export_receipt():388`。
- **职责。** 生成带序号、前序摘要与签名的事件；校验链；把执行侧与 owner 侧两份账本合并；把事件折叠成当前状态。
- **关系。** 被 `runner.py` 写、被 `plan_service.py` 读、被 `remote_ops.py` 在拉取后合并。
- **对应。** §2.7（协议约束 `RECEIPT-STATE-v1`）。

### B.8 资产计划与四态

- **位置。** `operon/assets/plan.py`、`operon/assets/store.py`、`operon/assets/manifest.py`、`operon/assets/canonical.py`。
- **职责。** 从图里收集资产需求、生成计划、按摘要与存在性判定四种状态、写规范化清单。
- **关系。** 输入是图与库声明；输出被 `materialize.py` 消费，被胶囊清单引用。
- **对应。** §2.5、§8 资产计划协议。

### B.9 物化：下载、复制、链接、注入

- **位置。** `operon/assets/download.py`、`operon/assets/interpreter.py`、`operon/assets/materialize.py`、`operon/assets/inject.py`、`operon/assets/lock.py`。
- **职责。** 执行 `copy`/`link` 两种模式，处理跨盘与路径逃逸，按逻辑名去重，注入到运行环境。
- **关系。** 只在计划状态为 `missing` 或 `mismatch` 时动作；完成后回写状态，供下一轮计划复算。
- **对应。** §2.5。

### B.10 托管池与网关

- **位置。** `operon/managed_pool.py`：`ensure_pool():131`、`serve():377`、`ManagedPoolClient:189`；`operon/pool_service.py`、`operon/pool_client.py`、`operon/gateway.py`。
- **职责。** 按准入按需启动服务进程、分配端口、建立控制连接、空闲回收。
- **关系。** 上层是 CLI/MCP/界面；下层是工具执行；所有调用走同一份准入状态。
- **对应。** §2.1、§3 不变量（单一状态源）。

### B.11 远端 RPC 服务端

- **位置。** `operon/remote/plan_service.py`：`METHODS:53`、`_capsule_inventory():497`；`operon/remote/provision.py`：`provision():563`、`locate():204`。
- **职责。** 暴露计划、胶囊、清单方法；在远端安装并拉起服务；把服务进程与会话脱离。
- **关系。** 客户端是 `remote_ops.py`；部署产物写远端安装根；清单方法只读，不产生回执。
- **对应。** §2.6（协议约束 `REMOTE-CAPSULE-v1`）、§2.1（`PROVISION-v1`）。

### B.12 客户端操作与轮询

- **位置。** `operon/remote_ops.py`：`:308` 提交后拉取、`:330` 清单、`:926` `capsule-fetch`；`operon/remote/runtime.py`：`RemoteRuntime:308`、`_backoff():67`、`inventory():567`。
- **职责。** 组装请求、维护连接状态、按退避自动重连、缓存清单、对账、拉取已结束 run 的结果并导入本地运行树。
- **关系。** 服务端是 `plan_service.py`；下游写本地账本与 `runs/`；界面通过 `src/web/remote_capsule_api.py:142` 读同一份状态。
- **对应。** §2.6、§2.8。

### B.13 接口面与文档生成

- **位置。** `operon/action_registry.py:606`、`operon/action_cli.py`、`operon/action_mcp.py`、`operon/control_api.py`、`operon/operator_docs.py`、`operon/developer.py`。
- **职责。** 动作、权限与路由的统一登记；由同一目录生成 CLI 与 MCP 入口；生成文档切片与静态注册表。
- **关系。** 所有表面共享同一份动作目录；文档切片与算子声明同源。
- **对应。** §0.3 事实基准、§2.2。

### B.14 界面侧的远端面板

- **位置。** `src/web/remote_capsule_api.py:142`、`src/web/` 下的连接与运行视图。
- **职责。** 把连接状态、清单、运行状态与最近错误暴露给界面；不另建状态副本。
- **关系。** 只读 `runtime.py` 的状态与账本；操作转给 `remote_ops.py`。
- **对应。** §2.6、§2.8。

### B.15 计划、指令与调度

- **位置。** `operon/plan_store.py`（`PlanStore:136`，`publish():225`、`get():160`、`expire():281`）、`operon/instruction.py`（`InstructionService:166`，`issue():207`、`handle():245`）、`operon/dispatch.py`（`select_local_tree():128`、`resolve_target():160`、`dispatch_capsule():257`）、`operon/tree_capability.py`（`capable_trees():116`、`select_executor():129`）、`operon/slot_select.py`（`slot_inventory():241`）。
- **职责。** 计划按 `(tree_fp, scope)` 存多版本并做 TTL 判定；指令校验引用、幂等键与 4 KiB 上限；选树按槽清单匹配。
- **关系。** 上游是 §2.6 的模型与两条链路；下游是 §2.7 的执行与回执；与 `operon/remote/*` 的传输面共用连接。
- **对应。** §2.6；行号以 2026-12-11 工作树为准。

## 附录 C 代码地图

本附录只做定位：每行给出子系统、承载它的模块、可从这里读进去的入口函数，以及行号（以工作树为准）。行号只用于第一次下钻，模块与入口的名字才是稳定标识。

### C.1 安装与树

| 子系统 | 模块 | 入口 | 职责 |
| --- | --- | --- | --- |
| 安装根与固定根 | `operon/installation.py` | `installed_root():42`、`stable_root():71`、`workspace_root():299` | 解析四个根的位置与记录文件，决定代码、库、托管池各自落在哪 |
| 树注册表 | `operon/tree_registry.py` | `TreeRegistry:83`、`compute_tree_fp_v2():62`、`require():176`、`remove():399` | 版本树清单、`tree_fp` 计算、显式选树、删除与归档 |
| 树运行租约 | `operon/run_lease.py` | `acquire():101`、`TreeLease:39` | 每棵树单写者：运行独占，删除前须停 |
| 平台安装 | `operon/install_targets.py`、`operon/installation_maintenance.py` | — | 各平台安装位置与自检修复的入口 |

### C.2 算子库

| 子系统 | 模块 | 入口 | 职责 |
| --- | --- | --- | --- |
| whl 打包与校验 | `operon/library_wheel.py`、`operon/library_bundle.py` | — | 生成 `.whl`、`RECORD` 与库文档；完整库包与模块包两种载荷 |
| 库安装 | `operon/library_install.py` | `install_library():1096`、`uninstall_library():1238`、`library_preflight():294` | 预检、摘要、冲突、环境合成、原子落盘 |
| 库视图与路由 | `operon/library_catalog.py`、`operon/library_pins.py`、`operon/library_location.py` | — | 算子目录、图 pin 校验、库所在位置解析 |
| 源库 | `operon/source_library.py` | — | 从仓库内的库源码构造可安装载荷 |

### C.3 图、计划与工作流

| 子系统 | 模块 | 入口 | 职责 |
| --- | --- | --- | --- |
| 图格式与校验 | `operon/workflow_spec.py` | `WorkflowLoader:49`、`WorkflowResourceError:22` | 图文档解析、端口类型检查、资源声明 |
| 画布与计划 | `operon/canvas_api.py`、`operon/canvas_plans.py` | — | 修订号、事务提交、计划树落盘 |
| 节点与参数 | `operon/nodes.py`、`operon/parameter_values.py` | — | 节点绑定、参数独立 JSON |
| 文档与证据 | `operon/documents.py`、`operon/document_changes.py` | — | 节点旁 Markdown 的读写与变更记录 |

### C.4 胶囊

| 子系统 | 模块 | 入口 | 职责 |
| --- | --- | --- | --- |
| 组装 | `operon/capsule/build.py` | `stage_capsule():83`、`capsule_id_for():21` | 按计划树切出清单、算子切片、输入与资产 |
| 摘要 | `operon/capsule/digest.py` | `plan_digest():116`、`run_tree_digest():124` | 计划摘要只覆盖计划部分，运行摘要覆盖含 `runs/` 的全树 |
| 身份 | `operon/capsule/identity.py` | `verify_identity():87`、`write_identity():47` | `capsule_id` 与计划摘要的绑定，导入时重算 |
| 输入与资产 | `operon/capsule/inputs.py` | `migrate_inputs():35` | 输入引用迁移、链接模式的落点 |
| 执行 | `operon/capsule/service.py`、`operon/capsule/runner.py` | — | 队列、冻结、结果收集 |
| 回执 | `operon/capsule/receipt.py` | `append_event():335`、`verify_chain():127`、`owner_merge():234` | 事件生成、签名、链校验、两份账本合并 |

### C.5 资产

| 子系统 | 模块 | 入口 | 职责 |
| --- | --- | --- | --- |
| 计划与四态 | `operon/assets/plan.py`、`operon/assets/store.py` | — | 计划生成、`ready/missing/mismatch/stale` 判定 |
| 安装与物化 | `operon/assets/install.py`、`operon/assets/materialize.py` | — | 从来源取件、落盘、链接或复制 |
| 规范形态 | `operon/assets/canonical.py`、`operon/assets/manifest.py` | — | 摘要规范化、清单读写 |
| 锁与索引 | `operon/assets/lock.py`、`operon/assets/index.py`、`operon/assets/download.py` | — | 并发保护、在线源索引与下载 |

### C.6 执行与资源

| 子系统 | 模块 | 入口 | 职责 |
| --- | --- | --- | --- |
| 工具执行 | `operon/tool_runner.py` | — | 算子进程、超时、输出捕获 |
| 托管池 | `operon/managed_pool.py`、`operon/pool_service.py`、`operon/pool_client.py` | `ensure_pool():131`、`serve():377` | 控制连接、准入、按需启停 |
| 网关 | `operon/gateway.py`、`operon/gateway_serve.py`、`operon/gateway_app.py` | `gateway serve` | 恒在角色、按需拉起、单实例、只回环 |
| 隔离 | `operon/isolation.py`、`operon/isolated_worker.py` | — | 受限执行与崩溃隔离 |
| 运行历史 | `operon/run_history.py`、`operon/run_log.py` | — | 运行索引与日志 |

### C.7 远端

| 子系统 | 模块 | 入口 | 职责 |
| --- | --- | --- | --- |
| 客户端操作 | `operon/remote_ops.py` | `:308` 提交后拉取、`:330` 清单、`:926` `capsule-fetch` | 远端 RPC 的调用面与本地账本写入 |
| 运行期轮询 | `operon/remote/runtime.py` | `RemoteRuntime:308`、`_backoff():67`、`inventory():567` | 自动连接、清单对账、拉取已结束 run |
| 服务端 | `operon/remote/plan_service.py` | `METHODS:53`、`_capsule_inventory():497` | 计划、胶囊、清单的只读与写入方法表 |
| 托管部署 | `operon/remote/provision.py` | `provision():563`、`locate():204` | 在远端安装并拉起服务，脱离会话 |
| 计划与指令 | `operon/plan_store.py`、`operon/instruction.py`、`operon/dispatch.py` | `PlanStore:136`（`publish():225`、`get():160`、`expire():281`）、`InstructionService:166`（`issue():207`、`handle():245`）、`dispatch_capsule():257` | 计划版本与 TTL、指令校验与幂等回放、选树派发 |
| 选树与槽清单 | `operon/tree_capability.py`、`operon/slot_select.py` | `capable_trees():116`、`select_executor():129`、`slot_inventory():241` | 槽清单、能力匹配与执行树选择 |
| 本地面 | `src/web/remote_capsule_api.py` | `:142` | 浏览器侧的连接、轮询与结果读取接口 |

### C.8 接口面

| 子系统 | 模块 | 入口 | 职责 |
| --- | --- | --- | --- |
| 动作目录 | `operon/action_registry.py` | `:606` | 动作、权限、路由的统一登记 |
| CLI 与 MCP | `operon/action_cli.py`、`operon/action_mcp.py` | — | 由同一目录生成的两种入口 |
| 控制面 | `operon/control_api.py`、`operon/canvas_api.py` | — | 本地 HTTP 接口与修订号 |
| 文档生成 | `operon/operator_docs.py`、`operon/developer.py` | — | 文档切片与静态注册表 |

读代码时的顺序建议：先看 `operon/installation.py` 的四个根，再看 `operon/tree_registry.py` 的清单与 `require()`，然后按本附录各节从“入口”一列下钻。

## 附录 D 术语与图例

### D.1 术语速查

| 术语 | 一句话定义 |
| --- | --- |
| 安装根 | 一棵安装的顶层目录，记录、版本树、工作区、库、托管池都从它派生。 |
| 版本树 | `versions/<name>/` 下的一棵完整安装，含库、代码与自身记录。 |
| 工作区 | 树内面向用户的目录，放图、输入、输出与本地运行记录。 |
| 树指纹 | 一棵树内关键文件内容的摘要，用于判断两棵树是否同源。 |
| 租约 | 一棵树在运行期内的独占写权限，按 run 粒度申请与释放。 |
| 库 | 一组算子、Reader 与模板路由的发行单元，以 `.whl` 分发。 |
| 算子 | 声明了输入、输出、参数与代码的单一计算单元（Operator）。 |
| Reader | 只读取并返回数据的算子同伴，不写工作流状态。 |
| 适配器 | 一个算子的可执行实现（Adapter），绑定具体的运行时与依赖。 |
| 声明 | 算子自带的静态描述，决定它需要哪些资产、资源与依赖。 |
| 图 | 由节点与边组成的工作流描述，带端口类型与资源声明。 |
| 计划树 | 图提交后按修订号落盘的计划目录，是胶囊的输入。 |
| 胶囊 | 一次运行所需的全部输入打包成的目录或 tar，附清单与身份。 |
| 清单 | 胶囊的 `manifest.json`，含文件列表、摘要与身份引用。 |
| 计划摘要 | 只覆盖计划树部分的摘要，用于判断“同一个计划”。 |
| 运行摘要 | 覆盖运行树全部内容的摘要，用于判断“完整的一次运行”。 |
| 运行树 | 一次运行的落地目录 `runs/<run_id>/`，含输入、输出与账本。 |
| 回执 | 运行事件的链式账本，用于证明“跑过、跑的是这份、结果是它产出的”。 |
| 事件 | 回执里的一条记录，带序号、前序摘要、签名与执行者。 |
| 资产计划 | 由算子声明收集出的资产需求清单，每条带逻辑名、来源与摘要。 |
| 逻辑名 | 资产的稳定逻辑标识，与物理路径解耦，供算子引用。 |
| 物化 | 把资产计划落实为磁盘上的副本、链接或环境注入。 |
| 托管池 | 按需启动、空闲回收的进程与端口集合，承载重算子。 |
| 池网关 | 本根恒有的调度角色：按需拉起、空闲退休、单实例；唯一外部出口与唯一调度者，校验指令、选树并派发，树之间不互连（§1.1、§2.6、GATEWAY-v1 §0）。 |
| 网关 | 本根唯一的回环 HTTP 面，负责身份握手、计划/指令写入、健康与退休；不监听外网，树与 Studio 只作为客户端（GATEWAY-v1 §2、§7）。 |
| 执行方 | 接收胶囊并执行的那一侧（executor）。 |
| 所有者 | 拥有图、资产与结果，发起执行并拉取结果的那一侧（owner）。 |
| 信道 | 所有者与执行方之间的连接方式，本报告统一为“单向、owner 发起”。 |
| 轮询 | 所有者按固定间隔主动询问执行方清单的方式。 |
| 退避 | 轮询或重连失败后逐步拉长间隔的策略。 |
| 结算 | 一次运行结束时把产物、回执与状态合并回所有者侧的过程。 |

### D.2 图例

- `→` 同步调用或数据流，调用方等待返回。
- `⇢` 异步或轮询触发的动作，发起方不等待对端回调。
- `⇠` 回传或拉取，数据自执行方流向所有者。
- 实线框内为同一会话内完成；虚线框内为跨会话、跨网或可中断的步骤。
- 状态图里只画状态与迁移，不画实现细节；时序图里只画一次成功路径与一个失败分支。
- 文中 `§` 指本报告章节，`A.x`/`B.x`/`C.x`/`D.x` 指本附录小节。
