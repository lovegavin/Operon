# Operon 6.0 技术报告（自包含版）

**本文回答**：Operon 6.0 的设计、协议、测试与当前状态是什么。
版本：2026-12-11 · 适用：Operon 6.0.0 / 6.0.1 · 读者：合作方、外部集成者、内部实现与测试负责人

本报告是 Operon 6.0 的**单份完整技术文档**（含 2.5 冻结行为规范全文 §3.6）：设计、裁决、线上协议、测试规格与当前状态都在这里，
不需要再翻任何其它文档。文中不再用"详见某某文档"把读者支走；所有规范取值、路径、摘要公式、
错误码、计数与验收矩阵都直接写在正文里。

## 0. 关于本报告

### 0.1 结构

| 部分 | 内容 | 回答的问题 |
| --- | --- | --- |
| 第一部分 | 设计总览 | 系统长什么样、各部分如何协作 |
| 第二部分 | 裁决 D28–D50 | 为什么这样定、放弃了哪些替代方案；节号沿用历史编号 1–27，节首标 D 号 |
| 第三部分 | 冻结协议（5 份）与 2.5 行为规范 | 线上字节格式、摘要链、握手与校验的精确规则；行为规范全文 |
| 第四部分 | 测试规格 | 怎么验证、每个 CF 项落在哪、门禁怎么算过 |
| 第五部分 | 当前状态 | 现在能跑什么、还差什么、风险在哪 |

### 0.2 三个不变量

1. **胶囊可重放**：同一份胶囊在任何装有兼容槽的机器上产生一致结果；结果与回执都留在胶囊/执行方，
   不依赖构建机。
2. **回执只前进**：回执是每行带 `prev_sha256` 的哈希链；旧 epoch 的写者被拒（`receipt_stale_epoch`），
   截断可被检测，读也要授权。
3. **数据不跟应用绑定**：`root/`（安装记录、环境、资产库、运行历史）独立于 `versions/`；
   升级、删树、换槽都不动它，卸载整根才清除。

### 0.3 一页事实（2026-12-11 实测）

- 冻结门禁：`scripts/check_protocol_status.py` **PASS 2.5**（设计 `b74fcf99f`、批准 `e5e25afc`、
  摘要 `0b96b1fd…`；`freeze.json` 已刷新）。
- 测得的适配器规模：HTTP 133 条路由、MCP 151 个工具、CLI 32 个可见子命令 + 1 个隐藏 `tree`。
- 测试基线：单元 146 passed、native 106 passed、guard 133 passed；E2E 未运行。
- 六路审计（协议一致性、可实现性、安全、数据模型、适配器覆盖、文档质量）终轮全部 PASS；
  剩余为 2.6 内容变更的重新签署与实现工作。
- 6.0.0 交付范围：M0（冻结）+ M1（资产/环境/安全）+ M2（胶囊/回执）+ M2.5（树/注册表/UI）；
  6.0.1 追加 M3（回执/租约/slot）与 M4（能力/池）；M5（跨机执行）是 6.1.0 增量。

### 0.4 术语（规范性）

| 词 | 定义 | 存放位置 | 是否参与评分 |
| --- | --- | --- | --- |
| 计算资源 compute | 硬件容量：CPU 核、内存、GPU、磁盘余量、最大并行数 | 运行时事实：查询期采样，不入档（D44） | 是，唯一评分来源 |
| 依赖 dependency | **Python 包**及版本闭包（名称、版本约束、wheel 摘要） | `root/environments/blobs/sha256/<digest>/`（平铺，按摘要去重） | 否，准入前置条件 |
| 环境 generation | 按某个 lock 从 blobs 物化出的 venv + `environment.lock.json`；可重建、只按引用回收 | `root/environments/generations/<gen_id>/` | 否 |
| 资源 resource | **业务数据**：数据库、模型权重、参考基因组等，带 id/digest | `root/resources/<resource_id>/` | 否，准入前置条件 |
| 槽 slot | SDK ABI 包 `operon_sdk`（ABI、版本、digest） | `versions/<name>/slots/<slot_id>/` | 否，准入前置条件 |
| 资产 asset | 发行物：算子 provider wheel、解释器构建、清单、内置种子 | `assets/`（只读）与 `root/library/` | 否 |
| 树 tree | 一次安装的完整应用（shell + 槽 + 解释器） | `versions/<app_version>-<tree_fp>/` | 否 |
| 删除 remove | 删掉一棵安装过的树；唯一条件是这棵树不在运行 | `versions/<name>/` 与其 `run/` 记录 | 否 |
| 卸载 uninstall | 安装根下那个程序清除整个安装根（所有树 + `root/` + `assets/` + `workspace/`） | `<install-root>/` 整体 | 否 |
| 安装根 install root | 安装时指定的根：下列一切的容器；可有多份（各自独立安装、互不共享），不建议 | `<install-root>/` | 否 |
| 应用根 app root | 装载应用树：每棵树是其中一个不可变条目 | `<install-root>/versions/` | 否 |
| 固定根 fixed root | 稳定数据根：安装不替换、删除不删；只有卸载整根才随根一起清除 | `<install-root>/root/` | 否 |
| 工作区 workspace | owner 工作区与胶囊 | `<install-root>/workspace/` | 否 |
| 可变根 variable root | 运行时可变状态：pool 派发网关与每棵树的 endpoint/heartbeat/lock | `<install-root>/pool/`、`<install-root>/run/` | 否 |
| owner / executor | 分别为"提交 capsule 的树"与"执行 step 的树"，是一次请求中的角色，不是产品角色 | 无固定目录 | 否 |
| 胶囊 capsule | 一次运行的不可变内容包：本地为 `workspace/capsules/<capsule_id>/` 目录实例，跨机为同一内容的归档 | `workspace/capsules/<capsule_id>/` | 否 |
| provider | 有唯一名字的算子/Reader/路由发布单元 | `providers/<name>/<version>/` | 否 |

**"环境评分 / 依赖评分 / 资源评分"不存在**：评分只有 `compute_score`；依赖、资源、槽是
"能不能当代理"的布尔准入事实，不参与排序。

### 0.5 怎么读

- 想接入或评估：读 §0、第一部分 §1–§2.4、第二部分 D42/D46/D47/D48/D49、第五部分。
- 要写胶囊/算子：第一部分 §2.5–§2.8、§3，第三部分 §3.1–§3.3、§3.6，第四部分 §3–§4。
- 要维护安装/升级/排障：第一部分 §2.1–§2.4、§2.9–§2.15，第五部分 §5.2–§5.3。
- 要签协议或改协议：第二部分 §14（重签清单）、第三部分全文、第四部分 §5–§6。

## 0.6 全文目录

- **0. 关于本报告**
  - 0.1 结构
  - 0.2 三个不变量
  - 0.3 一页事实（2026-12-11 实测）
  - 0.4 术语（规范性）
  - 0.5 怎么读
- **第一部分 设计总览**
  - 1. 产品结构：两个独立产品 + 一个协议面
  - 2. 应用设计
  - 3. 算子库设计
  - 4. 两者交界：需求如何从算子声明推导
  - 5. 现状、差距与待统一
- **第二部分 裁决与理由（D28–D50）**
  - 0. 裁决总表
  - 1. D28 安装记录：一份记录回答一个问题
  - 2. D29 槽只存在于树内
  - 3. D30 评分只有 compute_score，准入不是分数
  - 4. D31 一个错误码：resource_missing
  - 5. D32 库版本号单一来源
  - 6. D33 树身份与运行记录：一个解析器、一个记录、一个发布者
  - 7. D34 卸载作用域必须是显式的 tree_fp
  - 8. D35 回执：写者、读者、权限
  - 9. D36 执行器密钥：一个生成点、一个存储
  - 10. D37 库安装产物：wheel 装、zip 恢复
  - 11. D38 文档里的数字与示例由生成物提供
  - 12. D39 稳定数据根改名：`data/` → `root/`
  - 13. D40 运行历史按树分区
  - 14. 2.6 重签清单（只有十三句）
  - 15. 审计发现 → 裁决映射
  - 16. 验证矩阵（本次裁决新增/改写的测试）
  - 17. 仍需你拍板的
  - 18. D41 树生命周期：任意树可删、`current` 自动改选、五个名词定名
  - 19. D42 删除与卸载的分界（修订 D41 第 3、4 条）
  - 20. D43 自检与修复（integrity check）
  - 21. D44 余量是查询期采样，同树自执行与跨树同源
  - 22. D45 名词统一：只保留 capsule（胶囊）
  - 23. D46 资产库治理：本机独占目录、只读共享、连接方式定能力
  - 24. D47 远程安装与升级：本机作源，SSH 推送，只装一棵最新的树
  - 25. D48 权限模型：只认文件权限，不设管理员与第二套认证
  - 26. D49 池改为派发网关：owner 不选树，胶囊经网关落到共享工作区
  - 27. D50 资产安装清单：先发布清单，再预置库（库根/单写者/CF 映射）
- **第三部分 冻结协议（5 份）与 2.5 行为规范**
  - 3.1 清单 CAPSULE-MANIFEST-v1
  - 3.2 回执 RECEIPT-STATE-v1
  - 3.3 槽 ABI SLOT-ABI-v1
  - 3.4 远程胶囊 REMOTE-CAPSULE-v1
  - 3.5 资产清单 ASSET-MANIFEST-v1
  - 3.6 冻结行为规范（2.5 capsule contract）
- **第四部分 测试规格**
  - 1. 分层与运行
  - 2. 夹具
  - 3. 必须新增的用例（按审计缺口）
  - 4. CF-1…CF-22 验收用例表
  - 5. 门禁映射
  - 6. 已知红项与处理
- **第五部分 当前状态**
  - 5.1 门禁与签署
  - 5.2 验证现状
  - 5.3 已知缺口
  - 5.4 建议实现顺序（按依赖）

## 第一部分 设计总览

### 1. 产品结构：两个独立产品 + 一个协议面

| 产物 | 版本通道 | 源码 | 发布物 |
| --- | --- | --- | --- |
| 应用 / 引擎 / CLI / HTTP / MCP / 桌面 | `vX.Y.Z`（当前 6.0.0） | `operon/`、`operon_sdk/`、`src/core/`、`src/task/`、`src/web/`、`frontend/`、`desktop/` | `operon_studio` wheel、Lite/Full 桌面归档 |
| 参考算子与 Reader | `library-v<version>`（或日历版本） | `library/seed/src/task/step/steps/`、`library/seed/src/reader/readers/` | 原生 `.operon-library.zip` |
| 工厂元数据与模板 | 随库 | `library/seed/operon/`、`library/seed/src/web/`、`library/seed/routes/` | `operon_builtin_library` 种子 wheel |

- 应用 wheel 不含任何分析实现、参数 sidecar、算子索引或工厂路由图；没有 seed 时以空库启动，
  可安装 provider bundle。
- 算子改动不需要新安装包，应用修复不需要重建库；每个已发布版本（含旧安装包与其工厂种子）
  保持不可变，保留其被测过的确切源码。
- 两产品之间**只由协议 major 决定兼容性**：`SLOT_ABI`、`CAPSULE_SCHEMA`、`REMOTE_PROTOCOL`。
  应用版本与库版本不 gate 执行；应用版本不一致只告警并记录 `executed_by`。

```text
        应用 shell (tree)                     算子库 (library releases)
   HTTP /api/v1 · MCP · CLI · UI         providers/<name>/<version>/ + sidecars
            │                                        │
            └──── 构建时：算子切片 + 环境锁 ────────┘
                            │
                     capsule（纯数据，自包含）
                            │
              任意兼容的 slot（同应用，另一棵树/远端）执行
```

### 2. 应用设计

#### 2.1 安装根与目录布局

```text
<安装根 install-root>/            例：%LOCALAPPDATA%\Programs\Operon Studio
  trees.json                        # 树注册表（身份的权威；含 current 指针）
  current -> versions/<name>        # junction/symlink，便于查找，不是身份
  versions/<app_version>-<tree_fp>/ # 树目录（应用根 `versions/` 下的一棵树）：动产，不可变，每次安装新增一棵
    operon/ src/web/ payload/ scripts/
    slots/<slot_abi>/<slot_version>/  # operon_slot/ + sdk/ + manifest.json
    installation.json               # 本树身份记录（tree_fp、install_uuid，见 D28）
    operon-install.json             # locator（{schema_version, isolated, profile_id, product, home}）
  root/                             # 固定根：不动产，稳定数据，安装不替换、删除不删
    installation.json               # 机器级安装记录（见 D28）
    library/                        # 已安装 operator provider（wheel 安装结果）
    environments/                   # 环境库：blobs/sha256/* 依赖平铺 + generations/<gen_id>/ 物化 venv
    resources/<resource_id>/        # resource.json {id,kind,digest,files} + 数据
    history/<tree_fp>/<run_id>/     # 回执：events.log + anchor.json（按树分区，D40；租约在胶囊里，见 §2.7）
    keys/<tree_fp>.ed25519          # 执行器签名密钥（见 D36）
    machine_id                     # 安装根创建时生成的随机标识（准入与 tree_fp 用，A9）
    layout.json                    # 安装器写入的布局清单（§2.12 自检基准）
    selfcheck.last.json            # 最近一次自检结果缓存（可删）
    logs/
  assets/                           # 只读发行资产（payload 解出，见 §2.3 安装步骤）
  pool/                             # 可变根①：机器级 pool 派发网关（state.json、secret、logs、staging/）
  run/trees/<tree_fp>.json          # 可变根②：运行记录 endpoint + heartbeat（见 D33）
  run/trees/<tree_fp>.lock          # 运行锁（见 D33）
  workspace/                        # 工作区：owner 工作区与胶囊；身份记录在 .studio/capsules/<id>/（派生，可删重建）
```

规则：

- 同一安装根下所有树共享 `root/`；依赖与资源因此是**根级**的；槽随树（`versions/<name>/slots/`）。
  要隔离就换另一个安装根（另一份安装），而不是在树内再建 `root/`；一台机器可以有多个安装根，
  但**不建议**——每个安装根就是一份独立安装，依赖、资源、库互不共享。
- 根下**没有** `slots/`：槽只随树（`versions/<name>/slots/<abi>/<ver>/`），不设根级槽、
  不为旧布局保留任何兼容路径；旧版的 `data/slots/` 全部删除（D29）。
- `versions/`（**应用根**）只放应用树：代码与发行资产；`root/`（**固定根**）是安装不替换、删除不删的部分——名字即语义：机器级的根事实，不随版本变动（“不动产”，见 D39）。
  `workspace/`（**工作区**）不在这里、也不在 `root/` 内：它与 `versions/` 并列（`<install-root>/workspace`，D16）；
  `pool/` 与 `run/`（**可变根**）同理，只放运行期状态，不属于任何一棵树。
- 安装根识别：`<install-root>/trees.json` **与** `<install-root>/root/installation.json` **同时存在**，
  才视为**用过的合法安装根**（树注册表 + 存储记录都在 = 结构完整），直接在它下面装树（安装更多树 /
  升级），次级项按既有结构使用；只有其中一个、或两个都没有，一律按**新安装根**处理，走下面的准入检查，
  由安装器创建整套默认结构
  （`trees.json`、`current`、`versions/`、`root/`、`assets/`、`pool/`、`run/`、`workspace/`），
  再把 payload 内置资产落到 `assets/`，然后启动第一棵树。服务启动做同样的 probe/create，`root/` 缺失时补齐空目录。
- **新安装根的准入是硬条件，任一不满足即中止**（错误「安装路径不可用」`install_path_conflict`）：
  1. **路径只含 ASCII 且非 UNC**：安装根路径含中文（或任何非 ASCII 字符）一律拒绝——编码、长路径与外部工具链在非 ASCII 路径上不可靠；**拒绝 UNC 网络路径**（`\\`、`//`、`\\?\UNC\`），`current` 也不得指向网络卷（§2.10）；向既有安装根装树同样检查。
  2. **次级名一个都不能冲突**：`trees.json`、`current`、`versions`、`root`、`assets`、`pool`、`run`、
     `workspace` 这八个名字，在该目录里只要已存在任何一个（不论是文件还是目录），整个安装根即不可用——
     不合并、不复用未知目录、不改名，也不"就地接管"别人的 `root/`。半成品目录（只有 `trees.json`
     没有 `root/installation.json`，或反过来）也落在这条上：不是"用过的合法根"，就是冲突。
- **不支持任何 6.0.0 之前的版本**：旧目录（`data/` 等）不识别、不读取、不迁移、不转换；安装器只建
  自己的结构，从不移动、改名或删除既有文件。用过的安装根（两份记录都在）不再做次级名冲突检查。
- 资产库不在安装根内：位置在初始化安装根时指定、可以是任意外部目录，卸载不删（§2.9）；安装根里的 `assets/` 只是只读发行资产。
- 槽属于**应用树**、不属于资产库：一棵树可带多个 ABI major，每个 major 取最高 minor；
  同一 major 内只允许增量变化，capsule 可 pin 一个 minor，缺失 pin 即报错。

#### 2.2 树身份与注册表

`machine_id` 在安装根创建时生成并持久化在 `root/machine_id`（准入与 `tree_fp` 都读它）；`install_uuid` 每次安装生成。
**整根拷贝会连 machine_id 一起带走**，拷贝出的根与原根 `tree_fp` 相同（离线拷贝本身不可检）；检测点在跨机握手与回执合并：握手与 `pool/dispatch` 都带 `{tree_fp, public_key_b64}`，与对端 `trees.json` 记录比对，不一致即 `tree_identity_conflict`（不支持"拷贝冒充同一棵树"）。

```text
tree_fp = "tf-" + sha256("tree-v1\n" + machine_id + "\n" + install_uuid)[:32]
```

`tree_fp` 是唯一身份；目录名 `<app_version>-<tree_fp>` 只作展示，解析器读树的
`installation.json`，不读目录名。没有 machine fingerprint / application fingerprint 等第二身份。
同一版本在同一机器上装两次是两个不同的树（`install_uuid` 不同）。

```text
{schema:"operon-trees/1", host_id, install_root, machine_id, current_tree_fp,
 trees:{<tree_fp>:{tree_fp, path, version, state, os, arch, installed_at,
   node_ids:[], public_key_b64, exposed_port,
   capacity:{cpu_cores, mem_mb, gpu_count, parallel}, capacity_sampled_at,
   updated_at, last_used_at}}}
```

- **余量不入档**：CPU/内存/GPU/磁盘/并行余量是动态测量，不是树的状态——`trees.json`
  与 `run/trees/<tree_fp>.json` 都不存动态余量，但**硬件总量可入档**：树记录带
  `capacity:{cpu_cores,mem_mb,gpu_count,parallel}`（安装动作里由 installer 探测主机硬件写入、不启动进程；此后每次 start 刷新一次，`capacity_sampled_at` 记时刻），只用于 stopped 树初选；无 capacity（老记录或探测失败）的 stopped 树不参与静态初选，dispatch 时先 start 再复测；`compute`/`headroom`（free_*）仍不落盘；只在 owner 发起查询时向目标树
  实时采样一次（`GET /api/v1/compute/nodes`、树查询），结果带 `sampled_at` 且只用于本次选型，
  不写回任何文件（D44）。
- `current` 是安装根级指针（`trees.json` 的 `current_tree_fp` + 安装根下的 `current` 链接），不是 per-tree 状态；
  它可以是任意 `tree_fp`，零棵树时为 `null`。`installed_at` 只用于同版本重选的“最近安装”判定。
- `state ∈ installed | revoked`；没有 `active`/`retired`——“退役”只是 `current` 不指向它，随时可切回（D41）。
- `state=revoked` 只由执行器身份密钥被吊销产生（CF-10），与 `current` 无关。
- `current` 只由一条规则产生：`elect(trees)` = 版本号最高者，同版本取 `installed_at` 最新者。
  安装与删除两种变更后都在同一事务里重算，没有第二条“直接切 current”的路径——
  因此装一棵**旧版本**树不会抢走 `current`，删掉 `current` 也只是让 `elect` 在剩下的树里重选。
- 不含 `compute`/`headroom`：余量是动态测量，只在 owner 查询时实时采样、不入档（D44）；
  也不含 capabilities、依赖/资源/槽字段——那些在提交时通过 readiness 检查确认（§2.5）。
- 没有任何能力开关（D26）：拥有胶囊、执行胶囊、服务 pool、跑桌面壳都是同一个应用；
  某段代码能否在本机运行由调用点尝试发现（Linux 无显示就是普通平台错误），不是能力位、
  不是第二种模式，也不是预声明标志。
- 一台机器通常只有一个安装根；可以有多个（各是一份独立安装，依赖/资源/库不共享），但不建议。
  `host_id` 只用于远端池去重，不参与身份。

#### 2.3 安装、安装更多树、删除、卸载

- **安装一棵树**：识别安装根（`trees.json` **和** `root/installation.json` 都在=用过的根；否则=新根）
  → 新根先过 §2.1 准入，不通过
  就失败、一个字节都不落盘；用过的根只补缺失的次级项、不动既有的 → 建/确认 `root/` 结构 →
  写 payload 到 `assets/` → 解压到 `versions/<name>` → 生成 `install_uuid` 与 `tree_fp` →
  写本树 `installation.json` →
  注册 `trees.json` → 按 `elect` 规则重算 `current`。不启动、不杀任何进程。
- **"升级"不是动作，"安装更多树"才是**：新版本 = 再装一棵树。旧树目录一个字节不动、仍可运行、
  可随时切回；`current` 由同一个 `elect` 规则（版本号最高、同版本最近安装）决定——**装一棵旧版本树
  不会抢走 `current`**。运行中的树不受影响（D19）。失败的安装删掉半成品树，`current`、旧树与回执不动。
- **版本从哪来**：UI/CLI 的版本选择器只列**最新 major** 的发行物（最新为 `6.0.1` 时只列 `6.0.0`、
  `6.0.1`），默认选最新稳定版，也允许直接填版本号或用本地安装包。发行物发现复用
  `operon/github_release.py` 的 GitHub Releases 客户端（HTTPS 白名单、ETag 缓存、`SHA256SUMS.txt`
  或 `digest` 强校验、断点续传），不另建网络栈；`updates/check` 响应增加 `available_versions`，
  **不新增 HTTP 路由**。
- **删除**（`operon tree remove <tree_fp>`）：唯一前置条件是**这棵树不在运行**——没有 server/endpoint、
  没有运行中的任务、没有对外连接（pool 成员、胶囊租约、回执写者租约）；否则以 `tree_instance_running`
  拒绝并列出仍在运行的东西。除此之外**任意树都可删**：不问是不是 `current`、不问是不是最后一棵、
  不弹"是否删除安装根"。顺序：停该树的 server / MCP adapter / endpoint → 摘启动器、快捷方式、注册表项 →
  删 `run/trees/<tree_fp>.{json,lock}` → 删 `versions/<name>` → 摘 `trees.json` 记录。`root/`、`assets/`、
  `pool/`、`workspace/` 与其它树都不动。
- **删后重选**：remaining = 已注册树 − 目标；若目标是 `current`，在 remaining 中按 `elect` 选出新
  `current` 并原子写回 `trees.json`。remaining 为空时 `current = null`，安装根保留（`root/`、`assets/`、
  `workspace/` 仍在），不询问、不删根。空安装根是合法终态（D42）。
- **卸载**（`operon uninstall` / 安装器）：安装根下那个程序的整装清除动作——删除**整个安装根**：
  所有树 + `versions/` + `root/` + `assets/` + `pool/` + `run/` + `workspace/` + `trees.json` + `current`。
  前置条件：该安装根下没有任何树在运行（否则拒绝并列出）。必须经过一次确认对话框，逐项列出将丢失的
  回执、胶囊、库、环境与工作区；`--keep-workspace` 只保留 `<install-root>/workspace/`，其余照删。
  卸载不是"删一棵树"的变体，也不是删除的权限扩张（D42）。
- **并发**：每棵树独立启动；同一棵树重复启动被 `run/trees/<tree_fp>.lock` 拒绝
  （`tree_instance_running`）；没有机器级锁。同一胶囊的并发由 §2.7 的 per-capsule lease 阻止。
- **workspace 位置**（D16）：6.0 的 workspace 固定在 `<install-root>/workspace`，安装器**只创建空目录**，
  从不搬动、读取或删除既有数据（TC-DSK-072）。
- **schema 版本**：capsule 的 `CAPSULE_SCHEMA` 新于本 shell 时明确拒绝，永不静默降级。

#### 2.4 胶囊：一次运行的完整内容包

胶囊是用户可见的工作单元，不是隐藏 job 目录：`workspace/capsules/<capsule_id>/` 冻结一个图
的输入、参数、算子切片与环境锁。slot 运行它，胶囊自身不启动任何东西；删除或安装应用不影响
已有胶囊。

```text
capsules/<capsule_id>/
  manifest.json          steps、摘要、slot 需求、sdk 需求、lock 摘要
  graph.json             图结构（nodes, edges, ports）
  environment.lock.json  每个 step lock 用到的解释器 + 依赖 + 资源
  operators/<pkg>/       算子源码与 sidecar，一份，平台中立
  params/<step>/         冻结参数
  inputs/<node>/         Reader 输入（构建时复制）+ inputs.json
  runs/<dispatch_id>/<run_id>/<NN>-<op>/  outputs/, result.json, memory.json（`run_id` 全局唯一 UUIDv7，见 §2.7）
  tmp/
  .operon/control.json   cancel_requested/epoch/reason/updated_at（应用写）
```

`manifest.json` 是唯一的 plan 身份文档：

```text
{schema:"capsule-manifest/1",
 graph_sha256:..., steps:[{step_id, operator, operator_sha256, params_sha256,
 inputs_sha256, effects:"pure"|"idempotent"|"external"}],
 slots:[{slot_abi, min_slot_version, platform}], sdk:{required_sdk_sha256},
 environment_lock_sha256}
```

`environment.lock.json` 是 EnvironmentStore generation lock 的物化：
`{lock_id, interpreter:{id,sha256,python}, dependencies:[{name,version,wheel_sha256}],
resources:[{id,sha256}], platforms}`。6.0.0 **没有** `capsule.json`，仍在使用它的文档是过时的。

capsule 不存自身期望哈希、不含回执区、不含 SDK：SDK 在 slot 里，capsule 声明
`manifest.sdk.required_sdk_sha256`，slot 的 `sdk/` 树哈希必须相等，否则 `needs_slot`（绝不静默回退）。

**五个摘要**（CAPSULE-MANIFEST-v1）：

| 摘要 | 计算对象 | 存放 | 权威 |
| --- | --- | --- | --- |
| `plan_sha256` | plan tree（CAPSULE-MANIFEST-v1 §6 字节序） | `identity.json`（capsule 外） | 身份 |
| `content_sha256` | plan tree（同 §6），在观察时重算 | `identity.json` | 观察 |
| `archive_sha256` | 磁盘上的 tar.gz 字节 | `identity.json`、传输 | 仅传输 |
| `tree_sha256` | plan tree + run tree（检查点，同 §6 规则） | receipt/anchor | 进度 |
| `step_sha256` | 单个 step 声明的输出 | receipt `output_sha256` | 恢复 |

**plan tree 成员（以 CAPSULE-MANIFEST-v1 §1 为准）**：`manifest.json`、`graph.json`、`inputs/**`、`operators/**`、
`environment.lock.json`、`params/**`——整棵树、不按字段排除；按 2.6 修订后的 CAPSULE-MANIFEST-v1 §7（本报告 §14 第 13 项），`manifest.json` 不再含 `capsule:{created_by, created_at, tool_version}` 段：`created_by`/`created_at` 记在 `identity.json`，`tool_version` 记在构建记录 `<workspace>/.studio/capsules/<id>/build.json`（纯信息、不进摘要、不承担身份），schema 校验不要求该段；`smoke.py` 归外部冒烟、不属于 plan tree（要纳入须先改协议 §1）；按
CAPSULE-MANIFEST-v1 §6 的摘要：`H("CAPSULE-MANIFEST-v1\n" ‖ ...)`，entries **按 path 字节序**排序，每条 `path\0type\0mode\0sha256(content)\n`（`type∈{f,d}`，`mode∈{0644,0755,0755d}`，目录条目 `d:<count>`）；小写排序只用于碰撞检测（`paths.py:check_collisions` 一致），`plan_sha256` 的定义权归该协议 §6。
**排除**任何时间戳与日志（manifest 的易变字段在构建期就不进入被摘要的字节，见上）。因此 `plan_sha256`
不含构建时间、构建者与工具版本：升级后重建、换账户重建，`capsule_id` 不变（A6 的根因是这条规则此前缺位，
不是实现 bug）。输入文件名冲突以 sha256 去重。

`capsule_id = "cap1_" + plan_sha256`（D45 目标值；2.6 签署前构建器输出 `sbx1_`，签署后切换常量）。身份是推导出来的，不自声明。验证点（fail closed）：
打开 capsule 执行前、每个 step 前（重算 `operators/<pkg>`、`params/<step>`、`inputs/<step>` 与
lock 内容的 plan 摘要）、`import_capsule` / `capsule.return` 之后。不匹配 →
`capsule_identity_mismatch`；返回的 capsule 与发送方记录的 plan 摘要不同 →
`capsule_content_violation` 并隔离为不可信；identity 缺失或不可解析 → `capsule_untrusted`（2.6 前暂用 `capsule_identity_mismatch`，与本报告 §14 同源）。

`identity.json` 位于 `<workspace>/.studio/capsules/<capsule_id>/`：
`{schema:"capsule-identity/1", capsule_id, plan_sha256, archive_sha256, size, created_at,
created_by, trust:"built-local"|"imported"|"returned", slot_abi}`；导入或返回之后 `trust` 永不回到
`built-local`。

**identity 合并单调**：信任等级 `built-local=2 > imported=1 > returned=0`，写入取 `min(旧, 新)`（只降不升），
已存在记录永远不回 `built-local`；`import_capsule` 先写 identity（staging + rename）再发布 capsule。校验函数分工：`verify_capsule_content(capsule_dir)` 只算内容摘要（不要求 identity，供 staging 导入与新建胶囊用）；`verify_capsule(capsule_dir, require_identity=True)` 才读 identity 判定身份，正常执行、回执与复用一律用它，仅导入途中允许 `require_identity=False`。identity 缺失或
schema 不符 → `capsule_untrusted`（2.6 前暂用 `capsule_identity_mismatch`，列入本报告 §14）。

**输入迁移**：对冻结图中每个 Reader 输入，按用户选定一次的 input root 解析路径，把文件或目录
复制进 `inputs/<node>/`；符号链接按内容解析。复制时计算 sha256 并写 `inputs.json`
（origin、size、sha256）。上游 artifact 不复制（在胶囊内产生）。根外路径拒绝，不静默复制。
`storage/inputs.py` 现有的只比较 mtime+size 的检查不得用于此。

#### 2.5 提交与代理准入

创建（owner 动作）：`POST /api/v1/capsules` 物化 plan tree、建 run 树、写 requirements，
状态 `prepared`。创建阶段**只声明，不校验**——owner 可能没有任何槽/依赖/资源，这不是错误。

capsule 元数据（`operon/capsule/build.py` 生成）：

| 字段 | 含义 | 元素 |
| --- | --- | --- |
| `required_slots` | SDK ABI 需求 | `{abi, min_version, sdk_sha256}` |
| `required_dependencies` | Python 包需求 | `{name, version_spec, wheel_sha256}` |
| `required_resources` | 业务数据需求 | `{resource_id, digest, bytes}` |
| `required_compute` | 硬件需求（可选） | `{cpu_cores, mem_mb, gpu_count, parallel}` |

提交是 owner → 网关（D49）的请求；`executor_tree_fp` 由网关在转发给目标树时填入、由目标树校验，owner 不填（选树规则见 §2.6）。executor 按
**固定顺序**检查，全部通过才接收：

1. **槽**：每个 `required_slots` 都能在 `versions/<name>/slots/` 找到 `abi` 与 `min_version`
   满足、`sdk_sha256` 匹配的槽 → 否则 `slot_missing` / `operator_abi_unsupported`。
2. **依赖**：每个 `required_dependencies` 都能由本地已物化 environment 满足（名称+版本约束在
   lock 内、wheel 摘要一致）→ 否则 `dependency_missing`（列出缺项）。
3. **资源**：每个 `required_resources` 都在 `root/resources/<id>/` 且 digest 匹配 →
   否则 `resource_missing`（列出 id/digest）。
4. **计算资源**：`required_compute` 不超过当前余量（cpu/mem/gpu/parallel）→ 否则
   `compute_insufficient`；这一步只决定"现在能不能跑"，不参与排序。

任一步失败都由 `pool/dispatch` 返回 409，带 `missing_slots`、`missing_dependencies`、`missing_resources`、`compute`
四个数组（可为空），不传输、不落盘、不部分接收。全部通过则记录 admitted snapshot
（slot/dependency/resource 的 digest 集合），运行期不再解析或降级。

**准备代理**：目标代理缺槽/依赖/资源时，用户在**指定代理的安装根**准备，而不是回退到别的代理：

- `POST /api/v1/executor/prepare/slots` `{abi, version, digest}` → 从 payload/资产落槽；
- `POST /api/v1/executor/prepare/environments` `{environment_lock}` → 从 blobs 物化 generation（venv）
  并校验；同 `gen_id` 已存在则直接复用；
- `POST /api/v1/executor/prepare/resources` `{resource_id, digest, files}` → 落
  `root/resources/<id>/` 并校验摘要。

这些端点属于 executor 本地面（local API / 所有者授权的 agent token），不在公网池路由上。
准备完成后重新提交。

#### 2.6 评分与代理选择

代理评分**只有** `compute_score`：

```text
compute_score = 100 * min(free_cpu/required_cpu, free_mem_mb/required_mem_mb,
                          gpu_free/required_gpu, free_parallel/required_parallel)
```

饱和到 0–100；`required_*` 来自 `required_compute`，缺省 1 核 / 1 GB / 0 GPU / 1 并行。
没有依赖、资源、槽的分数。`free_*` 不读注册表：读快照时由网关向候选树实时采样一次，`sampled_at` 只用于本次（D44、D49）：只采样 running 树；stopped 树用 `trees.json` 的静态总量 `capacity`（核/内存/GPU 总数/并行上限）按 `100*min(capacity/required)` 参与初选，选中后先 `start` 再复测，不达标释放 reservation 并回退次优；**无可评分候选时的兜底**：若所有候选都无 `capacity` 或评分不达标，按 `installed_at` 最新、再 `tree_fp` 字典序，最多选 2 棵无 `capacity` 的 stopped 树 `start` 后复测，仍不达标返回 `compute_insufficient`（`missing_compute[]`）并提示先启动一次；readiness 对无 `capacity` 的树回 `compute_score:null`；readiness 每树超时 200ms，不可达记 `state:unreachable`、`compute_score:null`，返回部分结果。

选择由网关做（D49），owner 不指定树；**readiness 也由网关算、由 owner 判断**：owner 发起前带 capsule
的 `required_*` 调 `GET pool/readiness`，网关逐项返回布尔与缺失数组——**根级一次**（环境锁、资源、资产库，
同一安装根下所有树共用）与**树级槽表**（`versions/<name>/slots/`），并同时回每棵树的 `compute_score`。全绿才 `dispatch`；不满足就在 UI 提示
缺什么并给准备入口。快照带 `sampled_at`/`epoch`，`dispatch` 时网关按实测再校验一遍（409 带同样四个数组），
既不信任旧快照、也不静默降级。排序在 `dispatch` 内做：`compute_score` 最大者，同分取最近成功，再同分取
`tree_fp` 字典序；owner 自己只在同树自执行时被用到。

**同树自执行与跨树同源**：`executor_tree_fp == owner tree_fp` 时（owner 与 executor 是同一次
安装的同一棵树），执行走完全相同的状态机、槽校验、回执与租约代码，不降级、不走旁路；差异只在
传输与回执归属：同树是进程内/本机直连（无握手、无池、无 owner 侧拉取），回执由该树以 executor
身份写 `root/history/<tree_fp>/`、owner 视图直接读同一目录（`origin == executor == tree_fp`，
只有一份物理副本）；跨树/跨机才用 `REMOTE_PROTOCOL`（TLS + 连接方 token）与 D25 的签名增量
拉取及 owner 侧 `merge`。`executor_tree_fp` 两种情况都必须显式给出。

#### 2.7 执行、回执、租约与恢复

**单步执行**（SLOT-ABI-v1）：读 `manifest.json` + `graph.json` 解析该 step 的算子/锁/平台 →
验证 capsule → 从资产库物化环境（缺失即 `dependency_missing` 或 `resource_missing` 快速失败）→ step 入口是只 import
标准库、`operon_slot` 与 slot `sdk/` 的独立 `slot_main.py`（`sdk/` 树哈希必须等于
`required_sdk_sha256`）→ 解出算子源码到临时工作目录并给 `params/<step>/` 与输入 →
在 slot 的隔离解释器执行（import audit 生效）→ 写 outputs/`result.json`/`memory.json`、
计算 `step_sha256`、追加回执行 →
失败记 `failed` 并停止。进度在 step 首尾原子写入。

**回执**：executor 的 `root/history/<tree_fp>/<run_id>/events.log`（D40 目标路径；2.6 第 5 句签署后生效，之前沿用 `data/history/runs/<run_id>/`），append-only JSONL；行字段以 `RECEIPT-STATE-v1 §2` 为准：
`v,seq,ts,epoch,run_id,origin,executor,node_id,executed_by,holder,step_id,attempt,state,input_sha256,output_sha256,
tree_sha256,effect,prev_sha256,sha256,signature`。`body = utf8(JCS(line 去掉 sha256 与 signature))`；`sha256 = hex(SHA256(body ‖ utf8(prev_sha256)))`；
`signature = base64(Ed25519(executor 私钥, utf8(JCS(line 去掉 signature))))`；`prev_sha256` 是 64 位小写 hex，
`‖` 是字节串接。两式排除集不同是刻意的：签名覆盖含 `sha256` 的整行，哈希只覆盖不含 `sha256`/`signature`
的 body。首行 `prev_sha256` 是 64 个 0，缺失摘要记空串。
`origin` 是提交方 tree_fp，`executor` 是执行方 tree_fp，`node_id` 是执行方选的计算节点（整机路径为空），
`executed_by` 是执行方自己的 app 版本与槽构建（`run_started` 与每个终态 step 行必填），`holder` 是 executor
侧运行进程的运行时 id；签名密钥在装树时生成，公钥发布在 `trees.json` 的 `tree_fp` 下。
step 状态：`dispatched, started, effect_begin, effect_committed, succeeded, failed, cancelled,
interrupted, recovery_required, superseded`；run 级事件：`run_started, run_completed, run_failed,
run_cancelled, run_superseded`（`step_id:null`）。
**按树分区**（D40）：回执目录是 `root/history/<tree_fp>/<run_id>/`，目录名即归属——同一安装根上并存的树各自写自己的子目录，`run_id` 全局唯一（UUIDv7，由产生该 run 的 executor 生成），owner 侧合并写入也不会与执行侧抢同一个目录。本地读取用本树 `tree_fp`；跨树读取必须走该树的 endpoint（D25），不绕过端点直接读文件。删树只删它自己的 `history/<tree_fp>/`，`history/` 本身是引擎不变量。

**信任边界**：签名与哈希链只对"跨机/跨账户"的读者提供证据；6.0.0 的胶囊与执行器同账户（L1），同账户进程可读
`root/keys/` 与 `history/`、可重算哈希并用执行器私钥重签，因此**同机回执不是防篡改取证证据**——它防的是并发写坏、
误操作与跨机丢失，不是同账户恶意进程。把执行器降到独立账户并只读 `root/` 是 L2（§2.13）的事。私钥固定落在
`root/keys/<tree_fp>.ed25519`（0600，执行器独占）。

**anchor 与租约**：`anchor.json` 记录 `capsule_id, epoch, holder, head_seq, head_sha256, updated_at`；追加前在锁内做
`(epoch, head_seq)` CAS，`head_seq` 必须与文件尾一致，事件文件短于 anchor → `receipt_truncated`，
不静默修复。executor 持有该胶囊的 lease（`<capsule>/.operon/lease.json`，首次 `O_CREAT|O_EXCL` 创建、接管在 FileLock 内 CAS 后原子 rename，
每胶囊一把 `FileLock`），期间没有其它树可执行同一胶囊；
lease 持有者心跳，接管时冻结旧 epoch、校验链、把 run 标 `interrupted`；每行携带 epoch，
低于 anchor 的行被拒（`receipt_stale_epoch`）。同一时刻最多一个活跃 epoch。lease 是
per-capsule，不是 per-machine。`lease.json` 字段 `{schema,capsule_id,tree_fp,epoch,holder,fence,acquired_at,
heartbeat_at,ttl_s}`；心跳 ≤ ttl/3（默认 ttl 600 s）；接管算法：FileLock 内读 `heartbeat_at/ttl_s`（未过期 → `lease_held`；已死 → 继续）→ 冻结旧 epoch → 校验链 → 写 `run interrupted` →
新 epoch 首行；旧 epoch 追加一律 `receipt_stale_epoch`。

**owner 侧副本**：owner 通过 `GET /api/v1/receipts/{run_id}?since_seq=` 拉签名增量，按 `origin == 自己 tree_fp`
过滤后写入 `root/history/<owner_tree_fp>/<run_id>/origin_replica.jsonl`，**保留原 `seq`/`prev_sha256`、不做链校验**
（过滤后必然有空洞，链的唯一权威是 executor 的 `events.log`）。**seq 由 anchor 持有者（executor）唯一分配**，
按 run 内全局递增；owner 不 append 进 `events.log`。executor 从不回调 owner（D21a/D25）。
签名不合法 → `receipt_signature_invalid`，不推进状态。**任务存活不靠"没有新回执"
推断**：安静轮询只表示没有新事件，executor 用显式 heartbeat
`{run_id,state,last_seq,updated_at}` 报状态；只有 heartbeat 缺失超过三个广播间隔或传输失败，
owner 才把 run 视为未知，绝不把沉默转成 `failed`。

**恢复**：启动时 `running` 回执转 `interrupted`，先校验 anchor head（`tree_sha256`,`head_seq`）。
从最长一致验证前缀恢复（连续——**仅对 executor 的权威 `events.log`**；哈希链、epoch 合法、
`seq <= anchor.head_seq`；owner 副本不参与链校验）；其后的 step 标
`unverified` 重跑、永不删除；`output_sha256` 与重算一致的 step 跳过，不一致是
`capsule_content_violation` 而不是静默重跑。重跑前从 `params/` 与 `memory.json` 重建 step 内存；
运行期缓存与 artifact 不在 `memory.json`，所以恢复总是从 step 边界重放，绝不 step 中途重放。
`effects:"external"` 的 step 若在 `effect_begin` 与 `effect_committed` 之间中断，需要显式
`retry_unsafe` 决策（`resume_unsafe_effect`），绝不自动重放。

**取消**：只有 lease 持有者写 `cancelled`；本地取消写 `cancel_requested`，持有者不可达时**绝不**
写 `cancelled`，下次接触时对账；持有者已消失时应用写 `superseded`。

#### 2.8 远端执行与 pool

远端**工作节点**只需要同样的 slot 实现、可写资产存储与 capsule 存储；不需要算子库，但**需要 workspace**
（D16）存放胶囊与草稿。
和在远端整机安装应用是两回事：安装器照常建 `<install-root>/workspace`（D16），与本地安装无差别；
算子库在两种情况下都可以先不装——运行靠胶囊自带的算子与锁，库只在编辑、构建新胶囊时才需要。

1. **握手**：`{protocol_major, capsule_schema, slot_abi, required_sdk_sha256, app_version,
   capsule_id, plan_sha256, archive_sha256, size, entries, required_assets[], expires_at}`；
   回答 `ready / unavailable（附 missing_slots / missing_dependencies / missing_resources / compute 四数组）/ incompatible`；绝不从 capsule import SDK 代码。
2. **预留**：`{token_id, capsule_id, plan_sha256, archive_sha256, size, max_segments, chunk_plan,
   expires_at, session_binding}`；32 字节随机、TTL ≤ 10 分钟、单次使用、绑定 capsule sha 与字节长度、
   常量时间比较、永不记日志；staging 路径留在服务端。
3. **传输**（ADAPTIVE-TRANSFER-v1）：先探 1 MiB 样本；`size < 32 MiB` 或探测速率 < 4 MiB/s 或
   RTT > 300 ms 走单流；否则 `segments = clamp(ceil(size/64 MiB), 2, 8)`、
   `chunk = ceil(size/segments)`。每段 sha256 校验、组装按 `archive_sha256` 校验，只重取失败段。
   唯一适配规则：每 2 s 采样每条活道；连续两次低于中位数 30% 或 10 s 无进展，就用 HTTP
   `Range` 续传已校验范围、只重排未校验尾部；剩余尾部 < 4 MiB 的道关闭；段计划（含 `segments`）
   封在 accept token 里，重排范围不得改动它，不匹配即 `transfer_plan_invalid`。
   整包单个 JSON 消息禁止（128 MiB 限制只针对 JSON 控制消息）。
4. **安全解压**：拒绝绝对路径、`..`、符号链接、硬链接、设备节点、setuid 位与 PAX 覆盖；
   写入前先查压缩/展开上限；解到 `tmp/<token_id>/` 后原子 rename。
5. **执行**：远端 executor 持有 lease，是回执的唯一写者；每行带 epoch；本地只读。
6. **返回**：完成或取消的 capsule 经同一预留流程返回并原子替换本地副本；发送方校验返回的
   plan 摘要。
7. **资产同步**：发送方不推资产库；目标机库里有就跳过，缺的由目标机自己 `assets install`
   （或共用同一合法库）；capsule 永不提供 asset URL。

**pool 是唯一派发入口（数据面网关，D49）**：一个安装根一个网关（新建 `operon/pool_gateway.py`，承接现有只做资产准入的
`operon/pool_broker.py` 的网关职责；broker 只保留资产准入/租约）。网关只管**同主机、同安装根、同文件系统**上的树；跨机节点是独立安装根 + 自己的网关
（owner 用 `ssh -L` 分别连；NFS/SMB 不在范围内）。对外只有
`<install-root>/pool/` 一个端口，是 `pool/state.json` 的唯一写者
（`{schema:"operon-pool/1", epoch, trees:{...endpoint/state/reservations/warm}, staging:{...}, updated_at}`）。
写侧密码 `pool_state_token`（0600，M4 实现），`POST /api/v1/pool/trees` 只能本机调用。

派发前先取快照：`GET pool/readiness?required_*` 返回
`{sampled_at, epoch, root:{environments:{ok,missing[]}, resources:{ok,missing[],free}, assets:{ok,missing[]}},
trees:[{tree_fp, state, slots, compute_score, missing_slots[], missing_dependencies[], missing_resources[],
missing_compute[]}]}`
——根级一次算，树级只差槽表，每项带布尔与缺失数组，**同时回每棵树的 `compute_score`**。owner 用它
在本地判断能不能发、缺什么；**选树权在网关**（D49），owner 不指定树——分数供人/UI 判断
"这棵树扛不扛得动这活"，不改变派发目标的自动选择。
`compute_score` 是 `slot_manager.compute_score` 的唯一实现（D27），readiness 与 dispatch 用的是同一个数。

一次远端派发只有一条路径：owner `POST pool/dispatch {capsule_id, plan_sha256, archive_sha256, size, max_unpacked_bytes,
required_slots, required_dependencies, required_resources, required_compute}` → 网关按 §2.6 选树
（不满足任何一项直接 409 带四数组）→ 网关**按需唤起已装的树**（未运行就 `start`，等 endpoint 就绪，
超时报错并回滚登记；网关不装树、不改树）→ 同事务为该树记一条 **reservation**（`{schema,dispatch_id,tree_fp,capsule_id,plan_sha256,required_compute,expires_at,state}`，
只防并发派发、不参与 fencing；按 `capsule_id` 唯一，在全局准入锁内扣减；`state ∈ reserved|running|released|expired`，`expires_at=now+max(ttl_s,2×预计时长)`，网关轮询 `run.json`/回执释放（树不主动上报，见 §2.8 连接边界），启动时对账清孤儿）→ 返回
`{dispatch_id, tree_fp, reservation_id, upload_url, admit_token, receipt_url, expires_at}` → owner 把归档传到 `upload_url`
（沿用 ADAPTIVE-TRANSFER-v1：预留 token、分段、每段 sha256、`transfer_plan_invalid`）
→ 网关校验 `archive_sha256` 后安全解压进**本安装根共享的 `workspace/capsules/<capsule_id>/`**
（只落一份：网关不缓存字节、不复制第二份）→ 网关在解压校验通过后调该树回环 `POST /api/v1/runs` 触发执行（**唯一的网关→树反向例外**：loopback token；请求体 `{dispatch_id, capsule_id, plan_sha256, tree_fp, reservation_expires_at}`，超时重试按同一 `dispatch_id` 幂等——树在 spawn 前于胶囊锁内**先分配 `run_id`**，再以 `O_CREAT|O_EXCL` 原子写 `runs/<dispatch_id>/.claim`（内容 `{run_id, started_at, tree_fp}`），已存在则回 `{run_id, already_started:true}`；`.claim` 在但 `run.json` 与 run 目录尚未写出时回 `{run_id, already_started:true, state:"starting"}`，由树续写；先查 `.claim`（同 dispatch 幂等），仅新建 claim 时才可能查 `reservation_expires_at` 并回 410）；token 是树记录 `run/trees/<tree_fp>.json` 的 `loopback_token` 字段（0600，树在 endpoint 就绪前原子写入、每次 start 轮换；网关读同一文件；同账户可读，只防本机其它账户与跨机，见 A5/A20），树校验 `dispatch_id` 对应的 capsule 目录与 `tree_fp` 一致、`reservation_expires_at` 未过期，否则 `409 reservation_missing` / `410 reservation_expired`；树按本地口径启动执行（owner 不直连树）。

数据面不经 owner、也不经树的公网端口；执行、回执、租约归属仍在**树**上
（`root/history/<tree_fp>/<run_id>/`）；owner 取回执只经网关代拉 `GET pool/receipts/<dispatch_id>`（不直连树；
D25 的回执读权限仅保留给同主机网关的受信只读例外与同树自执行）；同主机网关可直接只读 `root/history/<tree_fp>/...` 作为受信例外，须过 anchor/epoch 校验，树停止时返回 `tree_stopped`/`receipt_unavailable`，owner 不得直读。同树自执行仍然绕开网关（进程内直连）。网关从不执行任务，
自己的解释器只跑管理逻辑；日志写 `pool/logs/`；环境安装状态由安装器/树写在 `root/environments/`，网关**直接只读**该目录、不落副本
（网关不改树状态，`state.json` 仍是它唯一的写文件）。

**网关实现契约**（审计 A10–A13 的落点，缺一不可）：

- **只绑回环**：监听 `127.0.0.1:<pool_port>`（POSIX 与 Windows 相同——`ssh -L` 只转发 TCP）；
  远程 owner 一律经 `ssh -L <local>:127.0.0.1:<pool_port>` 转发。Windows named pipe 只给本机管理 CLI，不作为远程入口。网关不做第二套认证层（D48）；`pool_state_token` 只保护
  `state.json` 的写，不是请求认证。
- **单写者与 epoch**：`state.json` 由网关进程独占（`FileLock`）；启动时 `boot_id=random()`、`epoch+=1`，
  所有 staging 令牌绑定 `(epoch, boot_id, dispatch_id)`；旧 epoch 的令牌一律 `token_stale_epoch`。
- **staging schema**：`staging:{archive_key:{capsule_id, archive_sha256, size, offset, part_path,
  receipt_path, max_unpacked_bytes, token_id, expires_at, state}}`，`archive_key = "<sha256>:<size>"`；
  `dispatch_id` 只是别名。续传按 `archive_key` 认领已存在的 `.part`（网关重启后新令牌绑定旧 offset，
  不因 `epoch+=1` 丢进度）；`receipt.json` 记 `{dispatch_id, archive_sha256, size, offset, updated_at}`。
  `expires_at` 过期删 `.part`，清理有宽限期，不与新令牌抢同一路径。
- **解压**：`extract_capsule(archive, staging, expected_sha256, max_unpacked_bytes)` 先落；网关取
  `min(owner 声明值, 策略上限)`，超限 `capsule_too_large` 且在写盘前拒绝；
  上传的 `.part` 在 `pool/staging/<archive_key>.part`（Windows 把 `:` 换成 `_`；边写边算 sha256），解包临时目录在
  `<workspace>/.staging/<dispatch_id>/`，解包后在 staging 上先做**内容校验** `verify_capsule_content(staging)`（只看 capsule 自身、不读 identity：算 plan 摘要并核对 `capsule_id` 后缀、核对 `archive_sha256` 与上传声明一致），通过后在 staging 目录内写 `identity.json`（`trust=imported`、`created_by:"pool"`、记 `plan_sha256`/`archive_sha256`/`size`/`slot_abi`），再以 `verify_capsule(require_identity=True)` 做身份校验，通过才原子 rename 到 `workspace/capsules/<capsule_id>/`；任一不符 → `capsule_identity_mismatch` 并删 staging；`.part` 与 `receipt.json`
  按 `archive_key` 单份保存，网关重启或重派后新令牌按 `archive_key` 认领续传；目标已存在时先比较其
  `identity.json.archive_sha256` 与本归档：不一致 `capsule_conflict`；一致且
  `verify_capsule` 通过才复用（只凭 `capsule_id` 不判等；identity 缺失 → `capsule_untrusted`）；
  每个 capsule 一把 `FileLock` 串行；失败保留 `.part` 与 staging 状态，启动按 `expires_at` 清理。
- **run 映射（无回调）**：树在执行开始时创建 `workspace/capsules/<capsule_id>/runs/<dispatch_id>/<run_id>/`
  并写 `run.json {dispatch_id, run_id, tree_fp, started_at}`；网关按 `dispatch_id` 精确匹配（缺 → `run_not_found`），
  `run_id` 全局唯一（UUIDv7；保持 "executor 不主动连、不推送"）。同树自执行没有远端派发：`dispatch_id = local-<uuidv7>`，`run.json` 加 `origin:"local"`。胶囊内容只读；可写集仅 `.operon/`（control、lease）与 `runs/`（各自加锁写入）。owner 取回执用 `GET pool/receipts/<dispatch_id>`（网关才知道该找谁）；
  dispatch 响应里的 `receipt_url` 仅作提示；`POST /api/v1/runs` 成功回 `{run_id, started_at}`，同一 `dispatch_id` 重试返回同一 `run_id`（`.claim` 幂等）；树侧缺少该 dispatch 的胶囊目录或 `tree_fp` 不符回 `409 reservation_missing`，请求的 `reservation_expires_at` 已过回 `410 reservation_expired`。

**连接边界**（动词即权限）：只有 owner 发起连接（网关→树唯一的反向例外是 `POST /api/v1/runs`，loopback token，只用于唤起执行）——`GET` 查询（pool/status、pool/query、run 状态、
capabilities）与 `POST` 动作（`pool/dispatch`、`pool/transfer/<id>`、runs、start|cancel）。executor 从不
主动连 owner、从不推送（D21a/D25，RECEIPT-STATE §4.1）；它要告诉 owner 的事只有一件——把状态写进
自己的树记录与回执，由 owner 来取。关闭会话即撤销授权。

**SSH 传输面：本机是安装与升级的源。** 远程装应用只走 SSH（复用 `operon/remote/client.py` 的固定 host key 的 SFTP 与 `operon/remote/transfers.py` 的续传），远端不解析上游 URL、不拉清单：**install/升级推的只有整树 payload**；资产库不在推送范围内，
由目标机自己装（§2.9.5）。
唯一例外是 `remote update --apply`（目标机自连 GitHub 取树）：它受签名清单、host key 固定与
失败回退保护，能力登记里单列一条（§2.17）。
`operon remote install <target> --root <path> --assets-root <path>` 的流程是 probe（版本、OS/架构、Python、
磁盘、路径可写）→ plan（确切命令、传输文件与 sha256、体积）→ 传输（bundle = `tar` + `SHA256SUMS`；**bundle 签名与目标原子写尚未实现**，见 §2.16 A18，M2.5 补，
断点续传）→ 校验 → 解到 `versions/<name>.staging` 后原子 rename → 登记注册表 → 按 D41 选 `current` →
`remote selfcheck`。选哪棵：每条命令装一棵；不带 `--tree-version` 时在本机可推送的树里用 `version_key()` 取最高
（与 elect 同一个函数），带着则装指定版本。`current` 永远按 D41 的 elect 规则选已装最高版本，
装旧树不抢 `current`。升级 = 同一个流程：`operon remote upgrade <target>` 比较本机最高版本与远端已装版本，
落后则推、相等则 no-op、本机更低则拒绝 `remote_source_older`（`--allow-downgrade` 只留给测试）。旧树保留
不删，回退就是切 `current`。传输中断留 `.part` 可续；校验或解包失败不动现有树；selfcheck 失败报
`remote_selfcheck_failed` 并给出回退命令。同一远端目标单租约，重复调用返回 in-progress。凭据只用 ssh-agent
或密钥文件，host key 固定；本机记审计，远端日志落 `root/logs/`。

**远程树级操作与本地同义**：`remote install-tree <target> --tree-version <v>` 在已初始化的安装根上
再装一棵（可重复执行装多棵，与本地 `tree install` 同一份 payload 与校验）；`remote remove-tree
<target> --tree <name|fp>` 删一棵（前置检查与本地 `tree remove` 一致：有运行中的胶囊或租约则拒绝
`tree_instance_running`（§2.3）；删 `current` 后按 elect 自动改选）；`remote upgrade` 装本机最高版本并重新 elect。
**唯独不提供卸载**（删整个安装根）：卸载只在目标机本地做（D42），远程命令表里没有这个动词。

**远程操作的能力面**（一项能力、三个适配器，同参同校验；HTTP 一侧是本机回环管理接口，跨机由 SSH 或 `ssh -L` 到达）：

| 能力 | CLI | MCP 工具（函数名即工具名） | HTTP（回环） |
| --- | --- | --- | --- |
| 安装树 | `remote install <target> --root --assets-root` | `remote_install` | `POST /api/v1/remotes/{key}/install` |
| 装更多树 | `remote install-tree <target> --tree-version` | `remote_install_tree` | `POST /api/v1/remotes/{key}/trees` |
| 删树 | `remote remove-tree <target> --tree` | `remote_remove_tree` | `DELETE /api/v1/remotes/{key}/trees/{tree}` |
| 升级 | `remote upgrade <target>` | `remote_upgrade` | `POST /api/v1/remotes/{key}/upgrade` |
| 资产缺口 | `remote assets plan <target> --for` | `remote_assets_plan` | `POST /api/v1/remotes/{key}/assets/plan` |
| 装资产 | `remote assets install <target> --lock` | `remote_assets_install` | `POST /api/v1/remotes/{key}/assets/install` |
| 自检 selfcheck/repair | 无 | 无 | 无 | 无 | 6.0 待补（§2.12，A17） |
| 状态 | `remote status <target>` | `remote_status` | `GET /api/v1/remotes/{key}/status` |

UI 是 HTTP 适配器的调用方：以上八项都在“连接管理”面板有入口，长任务返回 job id 并走事件流。**卸载不在
此表**（D42，只在本机做）。远端也可以完全不推：`remote update <target> --apply` 让远端自己连 GitHub 拉树。

**连接方式总表**（谁能连到这台机器、各自能做什么；能力由"最后落在哪个 OS 账户的进程"决定，不由协议名决定）：

| 通道 | 落到 | 能力 | 备注 |
| --- | --- | --- | --- |
| 本机进程（终端 / MCP stdio） | 应用进程（HTTP） | 全能力 | 与直接改目录等价（D48） |
| SSH（含 SFTP、`ssh -L` 转发） | 目标机 shell / 本机 socket | 全能力 = 该账户的文件权限 | 装树、装库、删树都走它（D47） |
| HTTP REST | 对端 server 进程 | 全能力（含资产写） | 以应用账户执行；默认仅回环监听 |
| MCP over HTTP | 同上 | 同上 | 工具面，与 REST 同能力（**未实现**：`mcp_server.py` 只 `transport="stdio"`，A22，M3） |
| REMOTE_PROTOCOL | 远端 pool 网关 | 只做派发与执行 | owner 只连网关；胶囊经网关落到共享工作区（D49） |
| 共享文件系统（NFS/SMB 挂载安装根） | 直接读写目录 | = owner 账户的文件权限 | 不做：绕过接口，租约/审计/自检全部失效 |
| RDP/VNC 远程桌面 | 人在远端 | 全能力（人操作） | 不是 Operon 通道，不设计 |
| SLURM/K8s 调度器 | 调度器分配的节点 | 只有执行语义 | 收编进 pool + REMOTE_PROTOCOL |

规则：**不新增认证层**。能不能改由 OS 账户权限回答，网络可达性由监听地址与防火墙回答；
HTTP 默认只绑回环，对外暴露是部署选择（D48）。

#### 2.9 资产库与环境

先分清两样东西：`assets/`（安装根内，只读发行资产与内置种子）与**资产库**（安装根外，算子侧依赖与资源的仓库，由具备写权限的本机进程预装）。
本节讲后者。

##### 2.9.1 资产库根：必填配置，不靠猜

- 位置在**建安装根时直接指定**：交互式安装器要求输入/确认路径，非交互式用 `--assets-root <path>`。不读任何
  环境变量，也没有可依赖的默认值；未给出就直接失败 `assets_root_required`，不用默认值猜。
- **初始化只在建安装根时发生一次**：指针写进 `root/installation.json`（D28 的存储记录），此后装新树、启停应用
  都只读这份记录、**永不重新询问**——"装树"不是"初始化资产库"，装树时指错库在结构上不可能发生。
- **认库不认路径**：库根里有 `store.json`（`store_id`、`store_schema`、`created_at`）。初始化时目标已是一个
  合法库就直接采用（adopt）：不重建、不清空、不动库里的任何记录；目录非空但不是库 → 拒绝
  （`assets_root_not_store`），只有空目录才建新库。指错一个已有库会被当场认出，指错一个空目录是换了个新库，
  两种都不会悄悄产生"半库"。
- 初始化成功后路径就写在这条记录里，之后每次启动都从它读，不依赖 shell 环境、也不存在覆盖项。
- 写错可修：`tree set <name> --assets-root <path>` 改指针，幂等；资产内容寻址，换库只触发重新下载，不损坏数据。
  同一台机器允许多个安装根指向同一个库（共享合法，但共享方必须同 OS 账户；跨账户共享不受支持），也允许各用各的。
- 跨盘、网络挂载都只是普通路径：没有"根集合"、没有只读搜索路径、没有跨盘自动复制。

##### 2.9.2 权限只有一层：文件权限

- 目录归运行 Operon 的应用账号独占（POSIX 0700；Windows ACL 仅服务账号），别的 OS 账户不通过应用碰不到。写入前应做 EACCES 预检与同账户误配检查，不做 uid 白名单（D48；当前未实现，A23）。
- **能操作文件就是管理者**：以该账户运行的进程——本机终端 CLI、MCP stdio、应用自身、SSH 会话——读、写、删
  都一样，没有"只读访客""管理员"之分。Operon 不设 token、密钥、邀请码、角色，也不做 IPC 对端校验。
- 网络客户端（HTTP REST；MCP over HTTP 未实现，A22）调用的就是应用进程：应用以自己的 OS 账户执行，能力与命令行一致，资产
  写能力与读能力走同一套适配器（§2.11、D48）。默认只监听回环；要不要对外由部署决定（服务器通常只开内网），暴露后目前没有额外鉴权层
  ——这一层留作后续扩展（D48）。
- 唯一不是权限的约束：写操作在应用进程内**串行执行**（单写者）。配额、租约、journal、回收都在一个进程里
  排队，避免并发写坏库；这是正确性，不是身份。
- **写命令只认登记的库**：`assets install|gc|delete` 不接受路径或 `--store` 参数，库根一律从
  `root/installation.json` 读。同一账户下有多个库时，一个安装根的写只会落到它自己登记的那个；换目标
  必须显式跑 `tree set --assets-root <path>`（合法库 adopt 或空目录初始化，二者之一，写审计），
  脚本误传路径写不进去，也就不会把别的库写串。

##### 2.9.3 连接方式与能力

- **本机**：终端里的 CLI、MCP stdio、应用自身、SSH 登录后的 shell——同一个 OS 账户，能直接操作库目录。
- **网络**：HTTP REST 调用的是本机应用进程（MCP over HTTP 未实现，A22），能力等于应用账户的文件权限；默认只监听回环。
- **远端**：REMOTE_PROTOCOL 只执行胶囊；要给远端装库，SSH 登上去跑 `assets install`（D47）。
- 三者区别只在"请求从哪来"，不在"被允许做什么"：没有角色、token、白名单。要按人区分就分 OS 账户，
  审计记账户 + pid + 命令。

##### 2.9.4 签名清单与来源

- 所有可下载物共用一份条目 schema（`interpreter | dependency-set | resource`，含 id/version/platform/size/
  sha256/urls/unpack）。
- 清单由应用 keyring 的 Ed25519 密钥签名，校验 JCS 规范形；重复键、未知/吊销密钥、过期清单、`seq` 低于
  `floor.json` 一律拒绝（`manifest_stale` 等）。
- 镜像可以换主机，永不能改字节；下载先落 `.part`、用前验 sha256，半成品永不标记有效（续传尚未实现，A18）。
- 多源下载：先按会话探测（HEAD / 小 Range），选最快源，失败依次切换；字节校验不因选源改变。
- **谁是权威**：清单由库发布者签名（自研库用自研密钥，不需要中心权威），下载按 sha256 校验；本机库 owner
  决定装不装。算子代码本身就是任意 Python，清单签名的目的不是"防算子作者"，而是可复现（同锁同字节）、
  传输完整（镜像可以换主机，不能换字节）、归属明确（写谁机器的盘由谁决定）。
- **下载路径由谁定义**：算子作者在 sidecar 里声明的是"要什么"（依赖 id、资源名），具体 URL 由库发布流水线
  写进签名清单；运行期只从清单取址，`mirror_origin` 只换主机、不换字节。开发者给的地址不可信，因为：
  sidecar 是普通文件、安装后可改（自研库、第三方库都能改）；没有签名把它绑到发布者；地址常缺校验值或
  校验值陈旧（旧 `resources.json` 41 条下载只有 2 条 sha256）；地址可指向任意或已下架主机。信任来自
  "清单签名 + 载荷 sha256"：URL 只是取字节的提示，字节对不上即拒（`asset_checksum_mismatch`），与是谁
  给的链接无关；自研库的信任锚是 owner 自己配置的 keyring，不是中心权威。
- **清单是发布产物，不是运行时生成**：算子 sidecar 只声明 `dependencies`、`dependency_imports` 与
  `resources.json`，发布流水线解析成 entry（补 urls 与备选）、整份签名；发布期对算子做 AST import 扫描，
  代码里 import 了却没有声明即构建失败。
- 装算子库只**查表**：命中就下载或跳过，缺条目报"需更新清单到 seq N"，**绝不按算子包自带的地址下载**。

##### 2.9.5 本机预装，运行期只读

- 装库是**库 owner 在目标机上做的动作**，不是运行期行为：`assets plan build --lock <lock>|--from-capsule <manifest>` 算出缺少的条目，
  `assets plan prepare <plan_id> --check` 只回报状态；`assets install --lock <environment.lock.json>`（或安装器
  `--with-assets`）才真正把依赖与资源装进库。
- 运行期**永不下载**：建胶囊、执行 step 都只读库；缺什么就 `dependency_missing` 或 `resource_missing` 快速失败，附精确清单和一条可直接
  复制到服务器终端执行的命令，不阻塞、不重试、不偷偷联网。
- 网络会话与本机会话只差**请求从哪来**，能力同为应用账户的文件权限（D48）；写库只需要该账户的文件权限，
  不需要登录网络服务。`assets plan|install|status` 是本机工具（服务器上以库 owner 账户执行）；HTTP 触发是 M5
  目标，当前没有 `/v1/assets` 路由。本轮实现的写命令以 `--store <root>` 显式给出库根；
  `root/installation.json` 的 `assets_root` 记录与读取器留 M2（§5.3 缺口 6），届时写命令不再接路径。
- 写库串行由库根 `flock` 保证：CLI、HTTP、MCP 都经同一 store 适配器取锁，不引入本地 IPC 旁路；单写者是正确性
  约束，不是权限模型（D48）。
- "想装什么"记在本地索引（`asset-index/1`，写在 `root/`），不进共享库；"库里有什么"由内容寻址决定，
  因此只读资产库也能正常工作。
- 应用自身依赖在发行前打包进安装包，安装即用，不走运行期下载；资产库只服务算子侧。
- **跨机同理，但资产库不搬**：远程装树与升级只推整树 payload（§2.8「SSH 传输面」）。目标机的库由目标机
  自己装——本机发 `remote assets install <target> --lock …`（SSH 在远端执行 `assets install`），或人工登上去
  装，或两台机器指向同一个合法库（`store.json` adopt）。远端也可以自己连 GitHub 拉树：`remote update --apply`
  等价于在远端跑 `updates/apply`，其资产同样由远端自己装。
- **清单可以先发布，再预置**（D50）：`assets plan build` 把要装的条目抽成 `plans/<plan_id>.json`（`asset-plan/1`）。
  plan 只存引用与选择器：`manifest.key_id`/`seq` 与条目 id/version/kind/platform/sha256/size/unpack，**不复制 urls**；
  `plan_id = sha256(JCS(文档去掉 plan_id 与 created_at))`，同输入重建恒等。稳序、原子写、发布后只读。
- **信任边界不变**：prepare 按 `manifest.key_id`/`seq` 重新从已签名清单取地址与校验值（§2.9.4），plan 不是信任根；
  签名钥变更或 seq 回退 → `plan_stale`（首版按 key_id/seq 判定；`floor.json` 持久化随 M2/A19 启用）。
- **发布与预置**：`assets plan publish <plan>` 写入本机库 `plans/`；`remote assets plan publish <target> --from-lock|--file`
  经 SSH 控制通道送到目标端 `assets plan import`（随 M5/6.1.0，D15）。plan 是管理面元数据，属 D47「只推整树
  payload、资产库不推」的显式例外，资产字节仍由目标机自己装。`assets plan prepare --check` 只核对并回报
  `plan_ready|plan_missing|plan_entry_mismatch|plan_stale`，这组状态是冻结词 `needs_assets` 的细分（缺失即
  `needs_assets`），不下载。
- **发布前核对旧目录**：`assets plan verify-catalog --manifest <file> --keyring <file>
  --catalog <file|dir>` 只读核对旧 `resources.json` 与 `environments.json` 的每个 id：签名清单要有同名
  条目、已声明的 sha256/bytes 要一致；缺条目、未消化下载（无校验值）分别记 `missing`/`undigested`，
  整体不 ok 时退出 1。它不参与运行期，也不下载。
- **胶囊到达即派生**：接收侧可用胶囊 manifest 的 `required_dependencies`/`required_resources` 派生
  `plans/cap-<capsule_digest>.json`（`capsule.accept` 请求里的 `required_assets[]` 是另一层字段，不进 plan）；
  不自动发现资源、不设 TTL，回收沿用 §2.9.8 的 LRU。

###### 2.9.5.1 库级并集：每个算子一张计划，构建即校验

每个算子随源码交付四份文件：`<op>.py`、`<op>.<Class>.md`、`<op>.<Class>.parameters.json`、
`<op>.asset-plan.json`。计划只写作者自己负责的资产（下载地址、sha256、size、kind、unpack、
requires、links）与所属环境（`environment.name/python/requirements/weights`），不写目标机路径。
其中 `sha256` 与 `size` 由作者按需声明：**不写就视为"作者只给地址"，构建、合并与下载都接受
（无 sha256 时下载不校验）**；由签名清单覆盖的资产始终以清单为准。

- **构建期校验**：库构建（`build_builtin_packages.py --refresh`/`--library-version`）先跑
  `verify_operator_plans`——索引里的每个算子必须有计划、可解析、`source.operator` 与 id 一致；
  缺计划或计划无效**直接构建失败**（`asset_plan_incomplete`），不允许“有算子没计划”的库出包。
- **库级并集**：校验通过后写 `<library>/asset-plan.json`（`source.type=library`），聚合
  `operators`（算子→条目键）、`environments`（算子→环境记录）与去重后的 `entries`。同一 id/size/
  kind/unpack 出现不同声明时构建失败（`asset_plan_conflict`）；`sha256`/`size` 一方缺省时取另一方
已声明的值，只有双方都声明且不等才冲突；urls 取并集去重。
- **单一入口**：UI/HTTP/MCP 只读库最上层的这一个 `asset-plan.json`，按它提前下载；计划里不存
  URL 权威副本，`prepare` 仍按 §2.9.4 从已签名清单重取地址与校验值。
- **CLI**：`operon assets plan sync --library-root <dir>`（为缺计划的算子生成声明骨架，不覆盖已有
  文件）、`operon assets plan union --library-root <dir> [--out <file>]`、`assets plan prepare
  <plan_id> --store <dir>` 支持库级计划。

##### 2.9.6 环境模型只有一套

环境模型**只有一个**：EnvironmentStore generation lock（`operon/environment_store/service.py`），即
`environment.lock.json`。落盘是"平铺 + 物化"两层，不是两套模型：

- `root/environments/blobs/sha256/<digest>/`：依赖（wheel、解释器构件）按内容寻址**平铺**、跨 lock 去重、
  只增不删，是唯一事实来源；
- `root/environments/generations/<gen_id>/`：按某个 lock 从 blobs **物化**出的 venv，
  `gen_id = sha256(requirement identity)`（`service.py:156`）；已存在就复用，生命周期由 `references/`、`leases/`、`pins/` 三张表管（`references/<gen>.json` = `{gen_id, owner_kind: capsule|lease|pin, owner_id, created_at}`，`prepare` 写、租约接管；GC 判据 = 三者皆空），
  只按"无引用"回收（`service.py:260`），删掉也能从 blobs 重建。**pin 对象**：
`root/environments/pins/<gen_id>·<pid>.json`（`{gen_id,pid,created_at}`）由 `prepare` 落盘、`acquire`
成功后由租约接管、启动时对账清理孤儿 pin（pid 不存在即删）；GC 前查 lease、pin 与运行中胶囊。
**损坏即无引用**：`generations/<g>/manifest.json` 不可读视为损坏、可清，不计引用，也不阻塞 GC。

所以 `environments/` 是**物化缓存**，不是第二套包管理：一个 capsule 可引用多个 lock，每个 step 各自指定，
执行器在 step 开始时按该 step 的 lock 请求物化（物化是写，由写者做，执行器只读结果）。lock 记录解释器 id 与构建 sha256、python tag、完整依赖指纹
（name/version/wheel sha256）与资源 sha；只写 python tag 的 lock 在执行时拒绝。运行期代码路径永不使用 `uv`
（开发工具不算），无清单的 `uv` 安装路径是 CF-22 失败。资产库物化后只读（POSIX `chmod -R a-w`；Windows **只用 ACL deny-write**，不用只读位，见 §2.10）；声明 `exec_bits` 之外的 `.pth`、`sitecustomize.py`、`usercustomize.py` 是致命的
（`asset_untrusted_content`）。

##### 2.9.7 链接与跨盘

- 资源条目可声明 `mode:"symlink"`（不复制、省空间）或 `copy`；只有 `kind:"resource"` 且清单声明才有效。
- **不做逃逸审查**：链接目标写哪都行。读不到就是普通 I/O 或权限错误——进程能读到说明本来就有读权限，
  OS 权限就是边界，不需要第二层白名单。
- 物化时仍逐条校验：目标存在且 `sha256(target) == target_sha256`，否则 `asset_link_invalid` 且不发布半个树；
  解除链接只删库内引用，**绝不删宿主文件**。
- 跨盘同理：硬链接由文件系统拒绝，符号链接与普通路径按 OS 语义工作。

##### 2.9.8 配额、保留与回收

- 三档，优先级不同：
  1. **硬性保存，永不自动清**：签名清单、`floor.json`、keyring、胶囊里的 lock、回执与 lease、pinned 胶囊引用的
     generation 与 blobs；
  2. **可重建，随时可清**：`generations/`（无引用时）、`staging/`、`trash/`、超期的 `.part`；
  3. **按配额 LRU 清**：`blobs/sha256/*` 原件，只在配额压力且零引用时删——generations 可从 blobs 重建，
     blobs 删了只能重新下载，所以清理顺序永远先集装箱、后仓库。
- 清理前查 lease、pinned、运行中胶囊（`asset_in_use` 则跳过，不报错）。
- 配额默认每 workspace 50 GB 软 / 60 GB 硬、全局 200 GB、低水位触发 GC；检查点是：下载前预检（单条目上限 +
  剩余空间）、构建/安装/物化前硬预检、下载中 ENOSPC 留 `.part` 且永不标记有效（续传见 A18）、卸载前查引用。

#### 2.10 平台适配层

平台差异只允许出现在以下边界，业务状态机不分支：

- 桌面壳（窗口、托盘、WebView）、`ui` 相关错误在调用点返回普通平台错误；
- 路径与文件系统（junction/symlink、只读位、大小写）；
- 进程与信号（终止、等待、子进程树）；

**Windows 事实（不要写成伪能力）**：只读属性位不阻止在目录内创建/改写文件，"物化后只读"必须靠 ACL，
不靠 readonly 位；创建 symlink 需要 `SeCreateSymbolicLinkPrivilege`（或开发者模式），失败一律降级为 `copy`
并记 warning，不报致命错误；名字比较一律 `normcase`（大小写不敏感），并拒绝保留名（`CON`、`AUX`、`NUL`、
`COM1`…）与尾点/尾空格；`current` 优先 junction，只能指向本地卷，UNC/网络安装根上降级为指针文件；
禁止 UNC 安装根（准入拒绝），长路径统一走 `io_path()`（UNC 用 `\\?\UNC\`）。
- 快捷方式/注册表（仅 Windows）；
- 本地端口与代理注入。

同一套路由、协议、状态机在 Windows/Linux/macOS 运行；Linux 有 UI 或 Windows 无桌面时，代码路径
相同、只是调用结果不同。没有"server build"，也没有引擎的平台分支。

#### 2.11 接口面

- **HTTP 路由**（数量以生成物为准，D38）：`version`、`compute/nodes`、`envs`、`libraries`、`plugins/install`（仅 .whl）、
  `capsules`、`pool/readiness|dispatch|transfer/<id>|status|receipts/<dispatch_id>`（唯一派发入口，D49）、`runs`（网关→树的唯一反向调用）、`trees`、`receipts/*`、`settings/network`、`updates/check|apply`、
  `large-resources/*`、`maintenance/selfcheck`（只读）与 `maintenance/selfcheck/repair`（§2.12）。
  **资产写能力同样挂薄适配器**（§2.9.3、D48）：HTTP/CLI/MCP 同一 id、能力一致；无额外鉴权层，默认只监听回环。
- **MCP 151 工具**；**CLI 32 个可见子命令 + 1 个隐藏 `tree`**；`selfcheck` 与 `remote`（`install|upgrade|status`，走 SSH）是 6.0.0 设计新增、尚未实现（见 §2.16）。
- **本地运维面**：`tree list|install|activate|set|remove`（`remove` 只要求树不在运行，可删 `current` 与最后一棵）、
  `uninstall`（清整个安装根）、`selfcheck [--full] [--repair]`（§2.12）、`executor/prepare/*`（§2.5）。
- **能力注册表**（单一事实源）：`operon/capabilities/index.json`，必需键
  `id,title,scope,args,errors,http,cli,mcp,ui,ssh,idempotent`（`ssh` 声明该能力在远程 SSH 目标上是否可用），
  schema 在 `capabilities/index.schema.json`；
  缺任一 adapter 绑定即 parity 测试失败。业务逻辑在 service 层，HTTP/CLI/MCP/UI 都是同一 id 的薄适配器。
  `tests/test_capability_parity.py` 必须对每个条目断言参数一致、各入口 smoke 调用、并含未授权负例。
  资产写能力与其它能力一样，HTTP/CLI/MCP 都挂同一个 id 的薄适配器（§2.11、D48）；目前没有鉴权层（默认仅回环，
  后续可在 HTTP 层加鉴权），写操作由应用进程串行执行（D48）。

#### 2.12 自检与修复

目的：文件或目录被误删、被半截写入、被外部工具/杀软污染、被磁盘错误改写之后，**不能带病启动**，
也不能悄悄把用户数据改坏。

四条原则：

1. **自检只读**：默认不动任何一个字节，只产出 finding。
2. **清单驱动**：安装器写入 `root/layout.json`（结构清单：期望的目录、关键文件、schema 版本），自检先
   与清单比对存在性，再校验内容；清单本身不可解析即视为根损坏。
3. **内容寻址即校验**：凡是按 sha256 命名的（`assets/blobs/sha256/<digest>`、`environments/blobs/...`）
   直接按文件名哈希逐字节校验；物化产物（`environments/generations/<gen>`）对照其 `environment.lock.json`
   的哈希；库包对照发布清单哈希。
4. **写入即校验、删除靠白名单**：安装/升级/解压落地的每一步都是"写临时文件 → fsync → 回读比对哈希 →
   原子 rename"，比对不过即中止并按 CF 的 `assert_no_partial` 处理，不留半棵树；应用自身只允许删除
   `run/`、`pool/`、`environments/{staging,trash}`，以及 `root/history/<tree_fp>/`（**仅当该 `tree_fp` 已不在
`trees.json`**）；这几个白名单位置，且路径解析后必须落在已知根内、
   不含 `..`——**没有任何代码路径会递归删除 `root/` 以外的用户目录**。

**两级检查**

| 级别 | 何时 | 检查内容 | 代价 |
| --- | --- | --- | --- |
| 快检 | 下面「自动触发点」列出的每个事件 | 清单比对：`trees.json`、`root/installation.json`、`layout.json`、`root/machine_id`（64 hex 且等于 `trees.json.machine_id`，缺失记 `machine_id_missing`、`repairable:false`、`broken`）的存在 + 可解析 + `schema_ver`；每棵树 `versions/<name>/{installation.json,ENV.json}` 与 `slots/<abi>/<ver>/slot.json`；`current` 必须命中未 retired 的树；`run/`、`pool/`、`workspace/` 可写 | < 1s |
| 全检 | `operon selfcheck --full`（手动/每日） | 全部内容寻址 blob 的 sha256、generation 对照 lock、库包文件、回执 `events.log` 的 `prev_sha256` 链（只读校验） | 与数据量成正比 |

结果固定为 `{"status":"ok|degraded|broken","findings":[{check,path,expected,actual,repairable}]}`；
退出码 `0`=ok、`1`=degraded、`2`=broken。

**自动触发点（强制，全部只跑快检）**

| 事件 | 时机 | 结果处理 |
| --- | --- | --- |
| 安装一棵树 / 安装更多树 | payload 落地后、启动该树之前 | 安装完成前必过；`broken` 中止安装并回滚本次落地 |
| 删除一棵树（`tree remove`） | 删除落地后（`current` 已重选） | 记录 finding；`broken` 只告警不阻止（目标树已删除） |
| 卸载整个安装根 | 确认清单后、开始删除前 + 删除完成后 | 删除前 `broken` 仅影响"可保留的证据"，不阻止卸载 |
| 应用启动 | 服务 bind 端口之前 | `broken` 拒绝启动（`--force-start` 只跳过 `repairable` 项）；`degraded` 正常起、UI 标黄 |
| HTTP API 连接 | 每个新客户端会话的首个请求（进程内首次请求必跑） | `broken` → 该请求返回 `503 install_root_corrupt`；`degraded` 正常响应 |
| MCP 连接 | 每次 MCP 会话建立（`initialize`） | `broken` → 会话以 `install_root_corrupt` 错误结束，不进入工具面；`degraded` 正常建立 |

**快检另查** `root/history/` 分区：某 `tree_fp` 已不在 `trees.json` 时记 `orphan_history`
（`repairable:true`，可删该分区）；`root/keys/<tree_fp>.ed25519` 同样按孤儿处理但只报告不删。

**去抖**：同一安装根 60 秒内复用 `root/selfcheck.last.json` 的结果；安装、删除、升级、卸载、
`--repair` 一律**强制失效**缓存立即重跑。连接类触发只影响本次会话的准入判断，不改变已运行的其他会话。

**修复边界（`--repair`）**

- 可修（都能从更可信来源重建）：缺的空目录、`staging/` 与 `trash/` 残留、失效的 `current`（走 §2.2
  elect 重选）、缺失/损坏的 generation（从 blobs 重建）、`selfcheck.last.json` 本身。
- 不可修，只报：`trees.json` 不可解析、`trees.json` 与磁盘树目录不一致、`root/installation.json` 冲突、
  payload/库/回执/`root/keys`/用户数据被改。修复走"先 staging 再原子换入"，失败整体回滚，**永不删除
  用户数据**。

**失败语义**

- 快检 `broken` → 启动拒绝，报 `install_root_corrupt` 并附 findings，提示 `operon selfcheck --repair`；
  只有 `--force-start` 能越过，且仅跳过 `repairable: true` 的 finding——损坏的树绝不带病跑起来。
- 每次安装/升级/删除/卸载之后自动跑快检，结果写 `root/selfcheck.last.json`（含时间、版本、findings），
  供 UI 与支持排障使用。

**入口**：CLI `operon selfcheck [--full] [--repair] [--json]`；HTTP `GET /api/v1/maintenance/selfcheck`
（只读）与 `POST /api/v1/maintenance/selfcheck/repair`（本地运维权限）；MCP 同 id 工具；能力注册表
`maintenance.selfcheck`。自检不触碰任何冻结协议，**不需要 2.6 重签**。

#### 2.13 隔离与 CF 守卫集

- **L1（6.0.0）**：隔离解释器、净化环境变量、胶囊工作目录、不继承应用状态。
  **L1 不是对抗不可信 capsule 的安全边界。**
- **L2（多租户远端前必须，M5 gate）**：OS 级隔离（Windows AppContainer/job object、Linux namespaces）
  + 默认拒绝的文件系统与网络权限，或专用低权限账号。
- **L3（更晚）**：容器或同一 capsule 契约下的专用远端执行器。

CF-1…CF-22 是本文档与两份 test-spec 唯一的编号，历史测试规格 必须映射到这些 id，
不得出现第二套编号。6.0 的验收用例以 《本报告·第四部分》 为权威（CF-1…CF-22 全表），
`test-spec-*.md` 仅作 5.x 参考。每个 CF 的契约是
`tests/fixtures/protocols/<CF-id>/fixture.json`（`expected` 编码为 `protocol:<code>` 或 `os:<errno>`，
`assert_no_partial: true` 要求失败不留半棵树），没有 fixture 的 CF 是 `not_run`，永远不是 `pass`。
当前已有 14 个 fixture（CF-1/2/4/5/8/9/10/11/12/13/18/19/21/22），其余随里程碑提交补齐。

#### 2.14 失败语义与不变量

1. 安装不停止、不杀、不碰运行中的树；删除只终止被删的那棵树，且只在该树不在运行时执行。
2. 已安装的树不被隐式删除；`tree remove <tree_fp>` 可删任意**未在运行**的树（含 `current`、
   含最后一棵），删前按 `elect` 改选 `current`，剩零棵时 `current = null`、安装根保留。
   只有**卸载**（安装根的程序）会删除安装根（D41/D42）。
3. 提交全有或全无：缺槽/依赖/资源/计算任一即 409，无部分接收。
4. （协作写入者假设下）回执只追加；截断拒绝；epoch 冲突拒绝；签名/链任一失败即拒绝该段。
5. `root/` 是最小不可替换单元：安装不替换、删除不删；只有卸载整根才随根清除（D42）。
6. 评分只有 `compute_score`；依赖、资源、槽是准入事实，不是分数。
7. 平台差异只在适配层；没有能力开关，没有第二种运行状态。
8. 自检**只读**；`--repair` 只修能从可信来源重建的项（空目录、缓存 generation、失效 `current`），
   永不改 payload、库、回执、`root/keys` 与用户数据；检测到损坏一律显式报 `install_root_corrupt`，
   不静默继续（§2.12）。

#### 2.15 决策记录

| 决策 | 内容 |
| --- | --- |
| D1 | 资产库位置在初始化安装根时显式指定（无环境变量、无默认值，未指定即 `assets_root_required`）；在安装根外、卸载保留；权限见 §2.9 与 D46；"pool" 名留给计算调度器 |
| D2 | 6.0 安装包内嵌一份基础库（当前行为），保证离线机可装、首启不依赖网络；首启联网再装只作降级路径。纯 shell 包（不带库）留到 M5 再定，不影响 6.0.0 产物 |
| D3 | 6.0.0 必须捆绑哪些 slot ABI major（建议：每个受支持 major 的最高 minor，至少 ABI 1） |
| D4 | 6.0.0 接受单租户可信远端而不上 L2；L2 是开启不可信租户的 M5 gate |
| D5 | 默认配额：workspace 50 GB 软 / 60 GB 硬、全局 200 GB、保留 pinned + 最近 20 个完成 capsule |
| D6 | 协议冻结 2.5 是 M0 第一交付物；签署记录在 `APPROVAL-2.5.json`，内容一改即失效 |
| D7 | SDK slice 方案（已被 D11 取代） |
| D8 | 资产库命名：store `Operon-assets/`、HTTP `assets`、MCP `operon_assets_*` |
| D9 | 签名依赖 `cryptography` 进运行时依赖与 constraints，版本一致性与 release-guard 覆盖 keyring/floor |
| D10 | 自适应分段传输（REMOTE-CAPSULE-v1 §3），禁止整包 JSON |
| D11 | SDK 归 slot 所有：`slots/<abi>/<ver>/sdk/` 冻结 `operon_sdk` + 兼容 shim + `manifest.json` |
| D12 | step 进程内 `<slot>/sdk` 优先于任何应用路径；超级进程永不 import capsule 内容 |
| D13 | ABI 权威源是 `manifest.json.slots[]`；`steps[]` 只引用 `operator`；`graph.json` 是唯一图结构 |
| D14 | capsule 携带 SDK（已删除）：无 `--embed-sdk`，长期重放用归档 slot 与其 `sdk/` |
| D15 | 发布范围：6.0.0 = M0+M1+M2+M2.5（F1/F2/F3/F5）；6.0.1 = M3+M4；M5 远端 = 6.1.0 |
| D16 | workspace 是 `APP_ROOT` 的兄弟（`<install-root>/workspace`，不进 `root/`）；安装器只建空目录，不搬任何既有数据 |
| D17 | `tests/test_archive_extraction.py` 当前断言与协议相反，必须改写为 CF-4 fixture（红到 M2） |
| D18 | 标签自 2.4 起不可变；失败的 `v6.0.0`（7488644）是历史，永不移动 |
| D19 | 多树布局：安装只增不删；多树可同时运行；删除按 D41/D42（任意未运行的树可删、`current` 自动改选、零棵不询问） |
| D20 | owner/executor/proxy：owner 不选树（走网关，D49）；executor 用自己的槽与解释器；回执只由 executor 读；owner 轮询签名批次；评分只有 `compute_score`，来自查询期实时采样（不落盘，D44）；pool 懒触发且不执行 |
| D21 | 每个安装根一个 broker，是 `pool/` 唯一写者；admission 按内容摘要幂等；lease 防 GC（D49 起它同时是派发网关） |
| D21a | 通道由 owner 驱动：owner 用 GET 查询/拉回执、POST 动作；executor 不主动连 owner；存活靠显式 heartbeat，不靠"没有新回执"；关闭会话即撤销 |
| D22 | provider 是发布单元；capsule 自包含；创建不校验、提交校验；admitted 后不重解析 provider |
| D23 | provider name 与 version 独立，多版本共存且不可变；capsule 需求是必填 PEP 440 范围；路由库无库级版本，`id+version` 在 provider 内唯一 |
| D24 | 单一运行状态：任何安装、任何机器、任何路径跑同一应用与同一状态机；无 owner/executor build 或角色标志 |
| D25 | 回执全靠 owner `GET /api/v1/receipts/{run_id}?since_seq=`；executor 从不回调 |
| D26 | 无能力声明、无能力开关；平台可用性在调用点发现；`trees.json` 只发布调度用环境事实 |
| D27 | 术语与准入顺序：依赖=Python 包、资源=业务数据、计算资源=硬件；评分只算 `compute_score`；槽→依赖→资源→计算依次检查；缺项只能到指定代理的安装根准备 |

> D28–D50 的逐条裁决（证据、落点、是否重签）见本报告 §2.15–§2.17 与 §27（`DESIGN-DECISIONS-2026-12-10.md` 已按 §4.5 删除，git 历史可查）。

#### 2.16 实现差距（文档与代码的已知距离）

审计基线 `2b6e998f0` + 工作树，证据与全部 P1/P2 见 《本报告·第五部分》。
下表只列"按当前代码无法实现或会毁数据"的项；每项都标了归属里程碑，未完成的不得宣称已支持。

| # | 问题 | 证据 | 归属 |
| --- | --- | --- | --- |
| A1 | 冻结门禁曾 FAIL：受保护设计文件与 `freeze.json` 摘要漂移（已关闭：2.5 重新签署后 PASS） | `scripts/check_protocol_status.py:17`；2.5 冻结行为规范 = `0b96b1fd…` | 已关闭 |
| A2 | `/api/agent/connect` 按调用方自选 `scopes` 签发 token，可放大到 run/plugins 与 SSH 远端装树 | `operon/bridge.py:82-90` | M2.5 |
| A3 | `gc` 在根目录被解析为自身时可 `rmtree` 整个资产库根 | `operon/assets/store.py:98-132` | M1 |
| A4 | HTTP `local_boundary` 以 `Host` 判断本机，可伪造；`/api/v1/*` 与 `/api/agent/*` 不受检查 | `src/web/api.py:101-108` | M2.5 |
| A5 | 胶囊代码与 executor 同账户同权限：能读私钥、改回执与索引；"同机同账户"下回执不是审计证据 | §2.7「信任边界」段（本行即工单） | L2（多租户前必须） |
| A6 | `created_at` 进 plan 树并被 `plan_digest()` 覆盖 → 同一 plan 两次构建 `capsule_id` 不同；2.6（§14 第 13 项）删 manifest `capsule` 段后由 `build.py:45` 停写 `capsule.*` 关闭，在此之前属已知限制 | `operon/capsule/build.py:45` | M2 |
| A7 | 环境指针锁内读、`binding()` 锁外装配；`collect` 可并发删除 → `environment_corrupt` 无重建路径 | `operon/environment_store/service.py:108-111`、`259-277` | M1 |
| A8 | 回执 seq 两套语义：receipt 按 `origin` 各从 1 计，`run_history` 按全文件线性计；`run_id` 不进链 | `operon/capsule/receipt.py:107-121`、`operon/run_history.py:108-118` | M3（2.6 行 schema 定 run 级全局 seq） |
| A9 | `machine_id` 落在 `data/` 且缺失即静默重建 → `tree_fp` 漂移，整根拷贝可冒充同一棵树 | `operon/tree_registry.py:33-41` | M2.5 |
| A10 | D49 网关没有代码落点：`pool_broker.py` 只是本机资产准入 broker，无 `pool/state.json`、无五条路由 | `operon/pool_broker.py:5-6,10,196` | M4（新建 `operon/pool_gateway.py`） |
| A11 | 远程 dispatch 无独立认证；若监听非回环，任何主机可上传归档并触发解压 | 设计推论（§2.8 已定只绑回环 + SSH 隧道） | M4 |
| A12 | `append` 无锁、无 epoch/holder 比对；`receipt_stale_epoch` 不存在；lease 600 s 不续租、释放无条件删 | `operon/run_history.py:70-104` | M3 |
| A13 | 胶囊无归档解压入口；`build_capsule` 目标非空即拒，失败留半目录后不可重试 | `operon/capsule/`（无 archive 模块）、`build.py:86-87` | M4 |
| A14 | 无 identity 时静默按 `built-local` 信任 → 删 identity 即洗白来源 | `operon/capsule/verify.py:69-72` | M2 |
| A15 | 能力注册表只有 5 条，2 条指向不存在的入口，缺 §2.11 的 11 个必需键；parity 测试与 schema 不存在 | `operon/capabilities/index.json` | M4 |
| A16 | 树注册表用目录名 `'data'` 猜根，Windows 大小写不敏感下会产生两套注册 | `operon/control_api.py:1231-1233` | M1 |
| A17 | §2.12 整节未实现：无 `selfcheck`、无 `layout.json`、无损坏拒启；证据 `grep -rn selfcheck operon/ src/` 零命中 | 设计缺口（非代码 bug） | M1 |
| A18 | 远端 bundle 无签名且目标写入非原子（`cat staging/* \| base64 -d > target`），失败留半棵树 | `operon/remote/provision.py:161-170` | M2.5 |
| A19 | manifest floor 未持久化（无 `floor.json`），`manifest_stale`/`manifest_replay` 永不触发 | `operon/assets/manifest.py:159-178` | M1 |
| A20 | 同账户信任边界：胶囊进程与执行器同账户，可写 `root/history`、`root/keys`；回执不防同账户篡改 | §2.7「信任边界」；§2.13 L2 | M3（独立 uid）/M5（L2） |
| A22 | MCP over HTTP 未实现：`mcp_server.py:1467` 只起 stdio，§2.8 连接方式表与 §2.9.3 已按"网络客户端=MCP over HTTP"描述 | `operon/mcp_server.py:1467`、DESIGN §2.8 | M3 |
| A21 | 能力计数无生成物：`gen_doc_facts.py` 与 `generated/counts.md` 不存在，`guard_api.py` 只打印不与文档比对 | `scripts/guard_api.py:60`、《本报告·第四部分》 | M2.5 |
| A23 | 资产库 owner/EACCES 预检未实现：写入路径无 store 属主断言；0700 误配成 0777/ACL 放行时，库可被本地其它用户替换而后被应用执行 | `operon/assets/store.py` | M4 |

#### 2.17 能力地图（四适配器覆盖）

**计数事实**（以生成物为准，D38）：HTTP 133 条唯一路由、MCP 151 个工具（`operon_` 前缀，`operon/mcp_server.py`）、
CLI 32 个可见子命令 + 1 个隐藏 `tree`（`operon/cli.py`）。这三个数会随实现变化，**唯一权威是生成物** `generated/counts.md`（生成物）（由 `scripts/gen_doc_facts.py` 生成，M2.5 落地，见 §2.16 A21）；本段数字是当前实测快照，CI 以生成物为准。

| 能力族 | CLI | MCP | HTTP | UI | 现状与里程碑 |
| --- | --- | --- | --- | --- | --- |
| 作业与画布 | 有 | 有 | 有 | 有 | 5.x |
| 算子库与构建 | 有 | 有 | 有 | 有 | 5.x |
| 库安装/升级 | 有 | 有 | 有 | 有 | 5.x（UI 多库向导在 M2.5 改造） |
| 环境 | 有 | 有 | 有 | 有 | 5.x |
| 树注册表（list/state/activate/forget） | 有（`list`/`forget`，`state` 待补） | 无 | 有（`/trees/*`，`state` 仅 HTTP） | 无 | M2.5（D41/D42） |
| 卸载整根 | 无 | 无 | 无 | 无 | M2.5（§2.4，6.0 待补） |
| 胶囊 create/dispatch/cancel/import/export | 无 | 无 | 无 | 无 | M1–M4（§2.4、§2.8；`/api/v1/capsules` 0 条） |
| 资产库 plan/install/status/gc | 无 | 无 | 无 | 无 | M1–M2.5（§2.9；`operon/assets/store.py` 只有库级 gc，无适配器） |
| 回执（本树/跨树） | 无（6.0 新增） | 无 | 有（`GET receipts/{run_id}`、`GET receipts/delta`、`POST receipts/delta` 3 条） | 无 | 5.x 局部，M2/M4 |
| 池 readiness/dispatch/transfer | 有（query/submit） | 有（`pool_status`/`pool_stop` 2 个） | 有（`pool/status`、`pool/query`、`pool/admit` 3 条；dispatch/transfer 待补） | 无 | M4（§2.8，D49；A10） |
| 远程 SSH（install/upgrade/install-tree/remove-tree/assets/selfcheck） | 无 | 有（17 个 `remote_*`；install 与 upgrade 共用一个工具，缺 remove-tree/assets/selfcheck） | 有（36 条 `/remotes/*`） | 无 | M2/M2.5（D47；CLI 无 `remote` 子命令） |
| 自检 selfcheck/repair | 无 | 无 | 无 | 无 | 6.0 待补（§2.12，A17） |
| 更新 check/apply | 无 | 有（4 个 `updates_*`） | 有 | 无 | 5.x 仅 HTTP；6.0 统一四入口 |
| 偏好设置（settings/network 等） | 无 | 有（`preferences`/`preferences_save`；`settings/network` 无） | 有 | 有 | 5.x 部分；6.0 统一四入口（MCP 2 / HTTP / UI 有） |

单入口能力（四列不全绿的行必须进 §2.16 或在里程碑补齐，否则 CI FAIL）：HTTP 独占 `receipts/*`、
`trees/{fp}/state`、`settings/network`、`library/manage|state`；CLI 独占 `bootstrap`、`registry`、`migrate`、
`schema`、`servers`、`mcp`、`viewers`；MCP 独占 `remote_status`（`/remotes/summary`，语义是目标列表）。

> 表中"有"是**目标态要求**：迁移到 6.0 的能力族必须在四个入口都登记；M4 之前 UI 未完成的项，
> 能力注册表对应条目标 `ui: pending`，对外一律不宣称"已支持"（parity 测试会失败）。
> **现状列未注明"待补"的行即已登记**；标"无"的入口是该入口尚未实现，里程碑列给出落地点。
规则：每个能力先在 `capabilities/index.json` 声明 `id,title,scope,args,errors,http,cli,mcp,ui,ssh,idempotent`，
再写薄适配器；parity 测试逐条断言参数一致、各入口 smoke、含未授权负例（§2.11）。

### 3. 算子库设计

#### 3.1 边界与所有权

| 所有者 | 源码 | 发布物 |
| --- | --- | --- |
| 应用 / 引擎 / CLI / HTTP / MCP / 桌面 | `operon/`、`operon_sdk/`、`src/core/`、`src/task/`、`src/web/`、`frontend/`、`desktop/` | `operon_studio` wheel、Lite/Full 桌面归档 |
| 参考算子与 Reader | `library/seed/src/task/step/steps/`、`library/seed/src/reader/readers/` | 独立原生 `.operon-library.zip` |
| 工厂元数据与模板 | `library/seed/operon/`、`library/seed/src/web/`、`library/seed/routes/` | `operon_builtin_library` 种子 wheel |

- 应用代码只依赖 SDK 契约，不 import 具体分析实现；HTTP 服务不 import 任何实现模块。
- `library/seed/` 内的旧 Python 入口点名字是**有意的兼容标识**，移动文件本身不改变哈希。
- 旧的两个实现命名空间只保留惰性位置桥；新增实现一律进 seed。
- 两产品同仓（`main` 是当前集成源分支），但版本、标签、发布物、发布节奏独立。

#### 3.2 协议 v3 与 SDK 3.7 的声明模型

线协议 major 仍是 3；当前 SDK 3.7.0。新声明写 `protocol_revision: "3.7"`，且必须同时声明
`data_formats.inputs` 与 `data_formats.outputs`（Reader 的 inputs 与只出报告的算子 outputs 用显式空数组）。
逻辑类型与物理表示保持分离；旧 v3/v3.5/v3.6 声明维持原契约，不静默加入转换。

**授权单元是"代码 + 自带参数 JSON + Markdown"三件套**：

```text
pca.py                    # 实现 + 字面量 definition
pca.parameters.json       # 参数 schema、默认值、UI 提示
pca.md                    # 科学说明
```

- `definition` 必须是字面量数据：无函数调用、无 import、无计算值；维护工具读 AST 与 JSON，
  **永不执行模块顶层代码**。
- `definition` 有用字段：`protocol_version`（恒为整数 3）、`id/version/kind/title`、`contracts`、
  `resources`（`memory_modes`、`supports_cuda`、可选 stream/disk 协议）、
  `inputs_arity/outputs/output_parameter`、`extensions`/兄弟与压缩字段/`file_input`、
  `dependencies`（PEP 508）与 `dependency_imports`、`category/icon/preview`、
  `documentation`（路径/内容哈希/摘要/章节索引，需 SDK 3.1）。
- 参数 JSON 是参数类型、默认值、校验边界与 UI 提示的**唯一授权来源**；不得在实现类上重复
  `parameters_schema`/`ui_defaults`。默认值不是必填参数，必填写进 schema 的 `required`。
- 参数 JSON 是 **schema**，不是工作流的可变值文件：保存路由时把每个节点的有效值冻结进各自的
  参数 JSON，每次 job 另存实际值；后来改默认值只影响新值或未指定值。
- Markdown 说明科学目的、假设、参数选择与结果解读；扫描优先 `<module>.<Class>.md` 再
  `<module>.md`（包用 `__init__.md`），显式 `documentation_file` 覆盖约定；路径必须在实现目录内，
  绝对路径、父级穿越、非 Markdown 一律拒绝。文档可选（旧声明仍有效），新算子应带。
- 可选 v3.5 语言包：类上加 `localization_file = "localization.json"`，`minimum_sdk: "3.5.0"`；
  语言包只描述名称/说明/枚举标签，**永不**描述参数默认值或执行契约。
- 依赖声明：`definition.dependencies` 用字面量 PEP 508，`dependency_imports` 给 import 名；
  包级需求作用于每个入口，冲突需求留在各自算子上；加载器用一个 Python 可执行文件，
  兼容入口共享依赖，冲突走私有目录与子进程。

#### 3.3 身份与更新语义

| 身份 | 哈希对象 | 用途 |
| --- | --- | --- |
| `code_sha` | 归一化后的实现/辅助 Python 源码字节（**不含**参数 JSON 与图标） | 图 pin 匹配 |
| `declaration_sha` | 规范描述符，除去两个哈希与安装态字段；含解析后的参数 JSON 与冻结图标 | 审计/完整性 |
| `execution_sha` | wheel 全部字节，除去经校验的 Markdown/参数 JSON、其生成元数据与 RECORD 校验和 | 新 wheel pin 的执行身份 |
| wheel `sha256` | 制品来源 | 旧 pin 精确匹配 |

图 pin 匹配的是**执行身份**，不是 `declaration_sha`：

| provider 形态 | 匹配字段 |
| --- | --- |
| 新装 wheel | package、package version、`execution_sha`、`code_sha` |
| 无 `execution_sha` 的旧 wheel pin | package、package version、归档精确 `sha256`、`code_sha` |
| 内置 v3 源 | package、package version、`code_sha` |

- 纯文档更新复用 code/dependency 目标，即使在新 profile 里也能匹配已保存路由；旧式 pin 仍要求精确归档。
- 内置库把两棵实现树一起哈希（保守地让跨模块辅助代码互相失效）；`sha256` 覆盖生成的索引与源码字节，
  是缓存/来源指纹，有 `code_sha` 时不是图兼容键。
- 不兼容的 schema/端口变化需要算子 major 版本 + 包版本提升才能发布；版本变化必须走
  refresh/安装事务，不走纯元数据更新 API。
- job 的冻结锁不同于可移植的图 pin：worker 同时校验代码与声明完整性，执行 job 锁里存的完整描述符；
  新的图解析永不改写旧 job 锁、默认值或依赖路径。
- 安装时用执行 Python 的 `unchecked-hash` 字节码模式预编译代码与依赖目标后再发布；
  worker 禁用字节码写入；桌面完整包用自带 Python 3.11 编译，Lite 不带解释器相关字节码。
- `operon registry check` 校验 schema/契约、检查字面量参数读取是否对应 JSON 属性、比对生成的索引；
  未知字面量键是错误，动态键与转交 helper 的参数是告警；这是保守静态检查，不是任意 Python 执行的证明。

#### 3.4 provider 与路由库

- **provider/package**：名字 `^[a-z0-9][a-z0-9._-]{1,63}$`（`operon/*` 保留），版本独立于名字
  （PEP 440，像 Python distribution：`numpy` 2.1 与 2.2 是同一名字的两个版本）。
  安装 name+version 在 `providers/<name>/<version>/` 下加一条**不可变**条目；多个版本共存，
  capsule 需求选择一个版本，算子 id 在 `(provider, version)` 内唯一、跨 provider 可重复。
  capsule 把 `provider`、`operator` 与被选 `version` 记为溯源；需求是**非空 PEP 440 范围**
  （精确版本写 `==x.y.z`），永不允许省略版本或隐式 latest。解析取满足范围的最高已安装版本，
  记录该精确版本与内容摘要，后续安装不能把一次运行悄悄漂到别的版本。
- 每个外部引用都限定为 `provider/operator`；外部 provider 用命名空间 id（如 `lab.scale`）。
- **路由库（`.oproute`）**：包文件含 `operon-route.json`（schema 1，`provider` 必填，**无库级版本**）
  与 `operators/<id>/operator.json`（id、`version`、`kind: route`、entry）以及保存的路由图、参数与文档。
  导入把每个 route operator 摊平到 provider 下；同一 provider 内 `id + version` 唯一（同一 id 可有
  多个版本），冲突时报告 provider、id、版本与来源文件。route operator 是保存的图，不是 provider wheel；
  引用它的工作流与 capsule 一样记录 `provider/operator/version`。路由图的每个 step 各自绑定
  provider/operator，没有 route 级库字段。
- 构建胶囊或运行之前，已安装库会与 capsule/工作流需求比对，按名字报告每一个缺失的
  `provider/operator/version`。

#### 3.5 注册表与文档生成

- `library/seed/operon/builtin_packages.json` 与 profile 的 `plugins/registry.json` 都是**生成**的索引：
  把每个类声明与它的参数 JSON 合成快照描述符；前端、图编译器、契约检查器、内存规划器、CLI 与 MCP
  都消费同一份描述符。**不要**编辑生成索引来改算子——改它自己的文件再重建注册表。
- `library/seed/operator_index.json`、`library/seed/reader_index.json` 是文档索引；
  `scripts/build_operator_docs.py` 维护生成文档并保留人工撰写的页面。
- 维护命令：`python -m operon registry build`、`python -m operon registry check`、
  `python scripts/build_operator_docs.py`；这些命令都不 import 算子模块。
- 文档元数据（`documentation`）带 `path/sha256/summary/sections/status/minimum_sdk`，
  Markdown 不复制进每个目录响应；安装与刷新在 profile 插件目录保留不可变的内容寻址副本，
  新 Markdown 摘要用 UTF-8 + LF，使 Windows 编辑器与干净 checkout 产生同样描述符。
- 所有传输（HTTP、CLI、MCP、agent）都走 `operon.operator_docs.OperatorDocs` 做渐进发现：
  只取所需 schema 与 Markdown 章节，而不是整库进上下文。

#### 3.6 发布标准

`library/release.json` 是版本元数据的**单一事实源**：

```json
{"version": "2.6.24", "minimum_application": "5.12.78", "build_application": "5.12.78"}
```

`scripts/release_library.py` 强制：

- 三个值都是规范版本；通常 `minimum_application == build_application`，这一对指向**实际测过**的最老应用；
- **forward-minimum** 发布可以只把 `minimum_application` 抬高（新应用还没出），构建时设
  `OPERON_FORWARD_MINIMUM=1` 并用 `--allow-forward-minimum` 校验确切字节；报告必须记
  `forward_minimum_compatibility` 并把"新应用运行时验收"列为显式发布后门槛；
- 注释标签必须恰好是 `library-v<version>`，其它标签拒绝；
- 发布提交把 `library/release.json` 与 `library/pyproject.toml` 改成同一版本；
- `发行记录/library-v<version>.md` 就是 GitHub release 正文。

发布前置条件：从 `main`/`library/**`/库维护分支发布；工作树干净且 `tests/test_library_release.py` 通过；
seed 注册表、算子索引、Reader 索引与相邻文档已重建并提交；没有算子/Reader/provider/路由/参数 schema
被删除或改名而不升库版本；凭据、运行 job、私有数据、模型权重、平台二进制永不提交。

验证（Windows + Ubuntu 双 runner，Python 3.11）：装匹配 `build_application` 的**已发布应用 wheel** +
分析/测试依赖 → `python -I -m pytest tests/test_library_release.py -q` →
`python -I scripts/release_library.py --tag library-v<version> --output build/library`（拒绝源码 checkout
import，校验已装应用版本）→ `scripts/verify_library_release.py --bundle <bundle>` 在全新 library home
导入、检查冻结路由并端到端跑一个 worker → Linux 上构建可移植 seed wheel 并写 `SHA256SUMS-seed.txt` →
断言 bundle 含 `sources/operon/environments.json` 且 `library.json` 重复 `minimum_application` →
`venv_shared: true` 的环境必须在**干净 profile 安装出的 bundle** 上、用创建出的解释器逐个 import
声明的模块（源码树 `prepare()` 只是预检，不是 L5 验收）→ 冻结制品必须在发布说明点名的每个应用版本
与 OS 上过 L5（干净安装、环境准备、跑一条路由），写 `verification/release-acceptance-<version>.json`
并用 `scripts/check_release_acceptance.py` 校验，退出码 0 才可推标签。

产物：`Operon-Library-v<version>-<Windows|Linux>.operon-library.zip`、
`operon_builtin_library-<version>-py3-none-any.whl`、`SHA256SUMS.txt`、
`Operon-Routes-v<version>.zip`、`Operon-Quickstart-v<version>.zip`、`Operon-Operator-Audit-v<version>.zip`、
`QUICKSTART.md`/`QUICKSTART.zh.md`、安装脚本、`verification-*.json` 与 `library-build.json`。
发布用 `gh release create ... --latest=false`（库更新不得顶掉最新软件 release）。
标签一旦产生过已发布资产即不可变；从未产生产物的标签可以纠正。

#### 3.7 分发、切片与安装

- 冻结图决定需要哪些算子包；构建器只把这些包与 sidecar 复制进 capsule 的 `operators/`，并把每个文件
  的 sha256 记进 plan 摘要。算子源码平台中立，只存一份。
- 平台规则只出现在三处：`operators/<pkg>/platforms.json`、`environment.lock.json` 的 `platforms`、
  `manifest.json` 的 `slots[].platform`。平台专用二进制、原生依赖与数据放在按 tag + sha256 寻址的资产库。
  无法服务某 step 的 slot 报 `unsupported_platform`，绝不静默跳过；仅 Linux 的算子跑到 Linux 远端，
  Windows shell 报告限制并提供远端路径。
- 库以 sha256 固定的归档、按自己的节奏发布，声明
  `requires: {slot_abi, capsule_schema, platforms, python_tags, sdk_generation}`。
  shell 经应用代理与镜像列出可用发布、按宿主平台标签过滤、校验 sha256、装进 `root/library` 并记录溯源。
  切换活动库永不触碰 capsule。
- 安装面：`POST /api/v1/libraries/install` 接受 provider `.whl`；整库 `.operon-library.zip` 路径在收口
  （见 §5.2 P1-6）。F5 恢复 `POST /api/v1/libraries/restore` 是 6.0.0 要求：
  body `{library_id?, version?}`；200 `{restored:true, library_id, version, base_zip_sha256}`；
  `library_not_found` 404、`base_zip_missing` 409、`restore_failed` 500；切换原子且不碰环境。
- 用户 profile 保留自己的 provider 世代、禁用状态与可编辑副本；应用更新不覆盖显式安装的库。
  未改动的刷新只比对可编辑工厂副本与已装种子并复用编译好的注册表，不重建 wheel、不重装、
  不重编译、不改 workflow pin；一旦可编辑源码变化，就走既有事务性快照/安装路径并把这些 provider
  从工厂库分离。

#### 3.8 当前库内容盘点（仓库实测）

| 项 | 数量 | 说明 |
| --- | --- | --- |
| 内置 provider 包 | 7 | `operon-core`、`operon-microbiome`、`operon-hic`、`operon-plots`、`operon-expression`、`operon-genetics`、`operon-readers` |
| 算子条目 | 1073 | `library/seed/operator_index.json` |
| Reader 条目 | 108 | `library/seed/reader_index.json` |
| 算子参数 JSON / Markdown | 1080 / 1079 | `library/seed/src/task/step/steps/*.json|*.md` |
| 路由目录 / 路由 JSON | 79 / 192 | `library/seed/routes/` |
| seed 版本（`library/release.json`） | 2.6.24 | 最低/构建应用 5.12.78 |
| seed 版本（`library/pyproject.toml`） | 2.6.19 | 与 release.json **不一致**，见 §5.3 |

`export_results` 仍是唯一参数化的输出算子（中间分支、原生文件复用、CSV/TSV/NPY/FASTA/PDB/mmCIF 导出）；
结构预测、Flye 组装、Vina pose、LigandMPNN 打包、PDBQT 准备都注册自己的原始文件；FASTA 形态与
FASTA Reader 携带 `info.sequences`。流式、磁盘 Reader、内存准入与紧急 spill 继续走同一引擎接口。

### 4. 两者交界：需求如何从算子声明推导

1. 每个算子的 `definition.resources`/`dependencies` + 选中的 environment lock → capsule 构建期推导出
   `required_slots`、`required_dependencies`、`required_resources`、`required_compute`。
2. 这四项写进 capsule 元数据并由 capsule status 返回；它们是**契约，不是 gate**：创建时不校验。
3. 提交时 executor 按 §2.5 顺序校验；通过后记录 admitted snapshot，运行期不再解析 provider、
   不再降级。provider 只作为溯源记录。
4. 因此库可以独立更新而不影响已构建的 capsule；capsule 也可以在没有安装算子库的机器上运行
   （只要 slot、环境锁与资源齐备）。
5. 声明与清单在发布期闭合：算子只声明依赖与资源，发布流水线把它们编译成签名清单的 entry，并对算子做
   AST import 扫描——代码里 import 了却没有声明的包，构建失败，不产出清单。

### 5. 现状、差距与待统一

#### 5.1 已验证（在审计 pin `2e9681a58`）

- `scripts/check_protocol_status.py` → PASS 2.5；`check_version_consistency.py --strict` → PASS；
- `guard_api` 133 路由 PASS；`guard_adversarial` 50 passed；`guard_release` PASS；
- 原生安装器套件 `PASS: 106 native installer checks`（合成 `--upgrade-host`，无 stock-5.12.67 案例）；
- 聚焦套件 `test_receipt_chain/test_run_history/test_tree_registry/test_tree_api/test_tree_cli` → 22 passed。

#### 5.2 未实现（6.0.0 不宣称）

REMOTE 提交/回执/取消线协议（6.1）；回执写侧接线与 owner 拉取客户端；安装器生成 executor 密钥；
`env_score` 旧字段在代码中清除；整库旧 ZIP 内部 import 路径删除；9 条真实 E2E（需 5.13 宿主与
v6.0.0 release）。

代码审计 R22 结论 **FAIL：2 P0 / 8 P1 / 8 P2**：

| 级别 | 问题 |
| --- | --- |
| P0-1 | 根卸载器 `TerminateAgents(root)` 杀掉根下**所有**运行中的树，与"卸载只删调用树"矛盾 |
| P0-2 | `tree remove` 的 lease 检查读 `run/<tree_fp>.json`，但运行时用的是 `run/trees/<version>-tf-….lock`，且无人发布 endpoint，因此可删运行中的树 |
| P1-1 | `tree_fp` 从目录名 `rsplit("-",1)[1]` 取得裸摘要（少了 `tf-`），与 registry/installer 的 `tf-…` 不一致；安装回执无 `tree_fp`，未写每树 `installation.json` |
| P1-2 | executor 签名密钥从未生成（`public_key_b64=""`），`set_public_key` 无调用者，headless 的 `ensure_identity` import 不存在 |
| P1-3 | 回执生产与传输未接线（`RunHistory.append/sign_event/lease` 只在测试里），无 delta 传输 |
| P1-4 | 任意已认证调用者可读 executor 回执行，与"只有 executor 可读"矛盾 |
| P1-5 | 回执追加无锁、无 `(epoch,head_seq)` CAS；owner 侧 `merge` 反而写 anchor；`events` 不比对 anchor 的 `head_seq`，无法检测截断 |
| P1-6 | wheel-only 界面被反转：`libraries/install` 仍收整库 ZIP，而 plugin API 只收 `.whl` |
| P1-7 | 树到树 / REMOTE-CAPSULE 线协议缺失（无 `tree_rpc`、无 capsule/execution.start/env_score/cancel/resume 路由） |
| P1-8 | 无宿主事实 heartbeat 与 endpoint 发布；`publish` 只被 `activate` 调用且发布存储的 endpoint |
| P2 | 回执行 `executed_by` 过严、错误码 `receipt_signature_missing` 与冻结表 `receipt_signature_invalid` 不符、首行 `prev_sha256` 未校验 64 个零、`public_key=None` 时跳过验签、尾行残缺被误判 `receipt_truncated`、只比最后一行 epoch、lease schema 缺字段、pool 路由用通用 `read/edit` scope 而未做 capsule 准入 |

#### 5.3 文档待统一（下一修订要改的地方）

> 本节 6 条已逐条裁决，见 《本报告·第二部分》（D28–D50）；冲突时以裁决文为准。

| # | 冲突 | 现状 | 应采取 |
| --- | --- | --- | --- |
| 1 | 槽的位置 | 6.0 设计基线 §1/§6 写 `<install-root>/data/slots/`；2.5 冻结行为规范 §4 写 `versions/<name>/slots/` | 以 `versions/<name>/slots/` 为准（HANDOVER §9 已指定），改 baseline 文档两处 |
| 2 | `environment_score` | 2.5 冻结行为规范 §4.6（约 214–216 行）仍写 `environment_score` 参与选择排序；同文 §7.4（约 378 行）写 `compute_score` 是唯一评分 | 2.5 已冻结，改文需重新签署：把 §4.6 改为"readiness + compute_score"；在此之前按 D27/§7.4 执行 |
| 3 | 资源缺失错误码 | `resource_missing`（baseline §6）、`resource_unavailable`（D22）、四数组名 `missing_resources`（§7.5） | 冻结协议已定数组名；错误码统一为 `resource_missing`，在重签时一并落定 |
| 4 | `installation.json` 位置 | baseline §2 写"写入该树的 `versions/<name>/installation.json`"，同一句又括注"是根级 data 里的 installation.json"；2.5 冻结行为规范 §7.4 probe 读 `data/installation.json`；代码 `operon/build_info.py:33` 注明 6.0 仍在 `<app>/data/installation.json`，`operon/installation.py:75` 注明 version 目录会被升级替换 | 已裁决为 D28：根级 `root/installation.json` = 存储记录，树级 = 身份记录，字段不重叠；改 baseline §2、§7.4 probe 与代码 |
| 5 | 库版本号 | `library/release.json` 2.6.24、`library/pyproject.toml` 2.6.19、`library/README.md` 写 "v5.0.0"、库发布标准 以 8.0.6 为例、`发行记录/` 有 `library-v2026.11.*` 日历版本 | 发布提交必须让 release.json 与 pyproject 同版；README 与标准文档的示例版本更新为当前体系 |
| 6 | 计数与引用 | 现役代码实测 133 路由 / 151 MCP / 32 可见 + 1 隐藏 CLI；6.0 新增自检与 remote 后数字会变，按生成物刷新（D38）；部分文档引用行号/文件已随重构漂移 | 数字改由 `gen_doc_facts` 生成（D38），每次重签前跑 `check_protocol_status.py` + 一次引用抽查 |

#### 5.4 里程碑与验收

**M0 冻结（无代码）**：签 2.5 五份协议；五份齐全、设计自洽（摘要表、plan 格式、命名、CF 表）、
发布分支无待定 schema 变化。**M1-0 gate**：`check_protocol_status.py` 打印 PASS。

**6.0.0 = M0 + M1 + M2 + M2.5**：

1. **M1 资产与锁**：签名清单与 keyring、floor/吊销、配额/GC、解释器来自签名清单（禁 `uv`）、
   环境锁唯一模型、资产库迁到 `APP_ROOT` 外、`build_sdk_slice.py` 落地。
   Gate：CF-2/5/8/9/10/11/12/18/19(资产半)/21/22 + 版本一致性。
2. **M2 capsule 构建器**：`manifest.json` + `graph.json` + `environment.lock.json`、算子切片、
   带 sha256 的输入迁移、平台声明、安全归档与解压、身份记录与 `cap1_` id。
   Gate：CF-1/4(本地)/13 + `test_capsule_{identity,paths,encoding,inputs,build}`、`test_archive_extraction`。
3. **M2.5 桌面壳集成与安装器**：多树布局与注册表、`trees.json`、安装只增不删、旧树可运行可切回、
   每树 endpoint、`tree remove`（只要求树不在运行；删 `current` 后重选；零棵不询问，TC-DSK-076）、
   `POST /api/v1/libraries/restore`（F5）、不搬动既有数据（TC-DSK-072）、`operon selfcheck`
   （启动快检 + `--full` + 受限 `--repair`，`install_root_corrupt`，TC-DSK-077）、
   卸载清整根（`--keep-workspace`）、版本选择器（只列最新 major）、资产/树/restore/selfcheck 的能力注册表条目。
   Gate：TC-DSK-072/075/076/077、F1/F2/F2b/F3/F5，`guard_api`、`guard_release` PASS。

**6.0.1 = M3 + M4**，M5 随 6.1.0：

4. **M3 slot 与回执**：`slot_main.py`、`operon_slot/`、slot manifest、SDK slice 只读、执行前校验、
   import audit、lease/fencing、`events.log` 链与 anchor CAS、最长前缀恢复、取消。
   Gate：CF-6/7/14/15/16/19(step 半)。
5. **M4 本地壳与远端准备**：能力注册表与 parity 测试、UI 条目、卸载规则与 pinned 胶囊保护、
   F5 集成测试。Gate：CF-20、F5 端到端、能力 parity。
6. **M5 远端执行**：握手、预留、自适应传输、安全解压、资产同步、L2 隔离、回执锚定、F4。
   Gate：CF-3/17 与其余全部 CF。

验收（2.5 冻结行为规范 §20）：capsule 在 A 机构建、B 机无算子库可运行；中途杀死 slot 能从未验证前缀恢复，
被篡改的 step 被检出并标记而非静默重跑；取消远端运行会返回 capsule 并留下可恢复回执；
缺资产快速失败 `resource_missing` 后同步成功；平台受限 step 在 Windows 报 `unsupported_platform` 并在
Linux 远端跑通；能力 parity 全绿；CF-1…22 按里程碑 gate 全绿；6.0.0 发布 gate F1/F2/F3/F5 绿。


## 第二部分 裁决与理由（D28–D50）

### 0. 裁决总表

| # | 主题 | 裁决 | 影响冻结协议 |
| --- | --- | --- | --- |
| D28 | 安装记录放哪 | 根级 `root/installation.json` = 存储记录；树级 `versions/<name>/installation.json` = 身份记录；两者字段不重叠 | 否 |
| D29 | 槽放哪 | 只在树内 `versions/<name>/slots/` | 是（1 句） |
| D30 | 代理评分 | 只有 `compute_score`；准入是布尔过滤，不是分数 | 是（1 段） |
| D31 | 资源缺失错误码 | `resource_missing`，删除 `resource_unavailable` | 是（错误表 1 行） |
| D32 | 库版本号 | `library/release.json` 单源，`pyproject.toml` 动态读取 | 否 |
| D33 | 树身份与运行记录 | 一个解析器、一个运行记录、一个发布者 | 否 |
| D34 | 终止作用域 | 必须显式传 `tree_fp`，`root` 作用域删除（卸载语义已被 D42 取代） | 否 |
| D35 | 回执的写者/读者 | 写者=租约持有者且在追加路径内 CAS；读者=owner 且 `origin==self` | 否 |
| D36 | 执行器密钥 | 唯一生成点 `ensure_identity`，唯一存储 `root/keys/<tree_fp>.ed25519` | 否 |
| D37 | 库安装产物 | `.whl` 走 install，整库 zip 只走 restore | 否 |
| D38 | 文档里的数字与示例 | 由生成物提供，禁止手写 | 否 |
| D39 | 稳定数据根改名 | `data/` → `root/`（不动产）；同机可有多个安装根但不建议 | 是（probe 1 句） |
| D40 | 运行历史按树分区 | `root/history/<tree_fp>/<run_id>/`；目录即归属，`run_id` 全局唯一（UUIDv7） | 是（7 处路径） |
| D41 | 树生命周期与五个名词 | 任意树可删（含 `current`、含最后一棵），删前 `elect` 重选；零棵树 `current=null`、安装根保留 | 是（capsule §4.5/§4.6/§14） |
| D42 | 删除与卸载的分界 | 删除：任意树，唯一条件是不在运行；卸载：安装根的程序清整个安装根 | 是（capsule §14 一句） |
| D43 | 自检与修复 | 只读自检 + 受限 `--repair`；`root/layout.json` 结构清单；`install_root_corrupt`；损坏不静默 | 否 |
| D44 | 余量与自执行 | 余量只在 owner 查询时实时采样、不落盘；同树自执行与跨树同一状态机、同一回执目录 | 否 |
| D45 | 名词统一 | 只保留 `capsule`（胶囊）：`sandbox_id`→`capsule_id`、`SANDBOX_SCHEMA`→`CAPSULE_SCHEMA`、`/api/v1/sandboxes`→`/api/v1/capsules`、`workspace/sandboxes/`→`workspace/capsules/`、`sbx1_`→`cap1_` | 是（7 处以上） |
| D46 | 资产库治理 | 位置在初始化安装根时显式指定（无环境变量、无默认值）；目录归应用独占；读写删一律＝文件权限，HTTP/CLI/MCP 适配器能力一致（D48）；链接不审逃逸；本机预装 + 三档回收 | 是（`ASSET-MANIFEST-V1` 2 处） |
| D47 | 远程安装与升级 | 只走 SSH；本机作源，**只推整树 payload，资产库不推**（目标机自己装）；一次一棵、取 `version_key()` 最高；不降级；旧树保留；远端可自连 GitHub 拉树 | 否 |
| D48 | 权限模型 | 只有文件权限：能操作库目录（同 OS 账户）就是管理者，读/写/删一样；不设 token、角色、IPC 校验；网络客户端以应用账户执行、默认仅回环；写操作在应用进程内串行 | 否 |
| D49 | 池改为派发网关 | 池是安装根唯一的远端入口：接 capsule → 选树 → 唤起已装的树 → 收字节 → 安全解压进共享 `workspace/capsules/` → 通知执行；owner 不再选树、不再直连树投递胶囊 | 是（`REMOTE_PROTOCOL` 入口与 dispatch/transfer 消息） |
| D50 | 资产安装清单 | 新增 `asset-plan/1`（`plans/<plan_id>.json`）：先发布清单、远端预置回报 `plan_ready|plan_missing|plan_entry_mismatch|plan_stale`；条目只引用签名清单（不复制 urls），状态归入 `needs_assets`，验收复用 CF-2/8/18 | 否 |

除 §14 十三处所涉裁决外，其余裁决都不改冻结文本，先把代码与基线文档对齐；
共十三处（十二处决策 + 一处协议修订），涉及 D29/D30/D31/D39/D40/D41/D42/D45/D46/D49（D30、D31 各占两行，D49 是 §14 第 9 项），D40 落到 7 行路径字符串、D41/D42 落到 capsule 的 `state`、§14 与删除措辞，
汇总成一次 2.6 重签，见 §14。D43（自检）与 D44（余量/同树自执行）只动应用侧，不触及冻结协议，无需重签。

---

### 1. D28 安装记录：一份记录回答一个问题

**矛盾。** 6.0 设计基线 §2 写"写本树 `versions/<name>/installation.json`"，同句又括注
"是根级 `data/` 里的 installation.json"；2.5 冻结行为规范 §7.4 的安装探测读
`data/installation.json`；代码里 `operon/updates.py:437` 把权威路径定为 `<root>/data/installation.json`，
而 `operon/installation.py:220-223` 同时列出 `stable/installation.json`、`layout/installation.json`、
`root/installation.json` 三个候选，`operon/installation_maintenance.py:78-81` 又是另一套"谁拥有
installation.json"的判断。

**证据（代码现状，pin `2e9681a58`）。**

| 位置 | 行为 |
| --- | --- |
| `operon/updates.py:429-437` | 写 `<root>/data/installation.json`；旁边可能有 5.x 旧文件，6.0 起不再读 |
| `operon/updates.py:441` | 从该文件读"已安装版本" |
| `operon/build_info.py:33-37` | 注释：回执留在稳定数据根 `<app>/data/installation.json`；读取时父目录与 `data/` 都试 |
| `operon/installation_maintenance.py:67-81` | "拥有 installation.json 的目录"，同样两处候选 |
| `operon/remote/handshake.py:118-121`、`remote/installation.py:52`、`remote/provision.py:222` | 远端握手/供给都按 `<app>/data/installation.json` 找 |

**裁决。** 两份记录，各答一个问题，字段不重叠：

```jsonc
// <install-root>/root/installation.json —— 存储记录（不动产，跨树、安装不变）
{"schema": "operon-store/1", "fixed_root": "...", "machine_id": "...", "store_rev": 1,
 "created_at": "...", "last_install": {"tree_fp": "tf-…", "app_version": "6.0.0", "at": "..."},
 "version": "6.0.0"}   // 兼容别名，恒等于 last_install.app_version

// <install-root>/versions/<name>/installation.json —— 树身份记录（随树走）
{"schema": "operon-tree/1", "tree_fp": "tf-…", "install_uuid": "…", "machine_id": "...",
 "app_version": "6.0.0", "installed_at": "...", "slots": [{"abi": 1, "version": "1.2.3"}]}
```

- 读者规则：问"装了什么版本"读**存储记录**（`updates.py:441` 保持原样）；问"我这棵树是谁"读**自己的树记录**；
  禁止交叉读（不得从树记录取版本给 updater，也不得从存储记录反推 tree_fp）。
- 写者规则：一次安装在**同一事务**内写两份；不变量
  `store.last_install.tree_fp == current 树的 tree_fp` 且 `store.last_install.app_version == 该树的 app_version`。
  启动时比对，不一致报 `store_record_drift`，**不自动改写**。
- 为什么不是一份：`root/` 被同根的所有树共享，天然无法标识"某一棵树"；树记录随 `tree remove` 消失是正确的；
  而所有树都被删除后，存储记录仍必须存在（机器已安装过、`machine_id`、`store_rev` 都靠它）。

**落点。** `operon/installation.py`（探测/写入改为两记录）、`operon/updates.py:429-441`（读存储记录的兼容别名）、
`operon/build_info.py:33-37`、`operon/installation_maintenance.py:67-81`、`operon/remote/{handshake,installation,provision}.py`；
文档改 6.0 设计基线 §2（删括注，写成两条记录）与 2.5 冻结行为规范 §7.4 的 probe 描述。

**影响 / 重签。** 冻结的 §7.4 probe 读的仍是 `data/installation.json`，语义不变 → **不需要重签**。
新增测试：`test_store_record_drift`、`test_tree_record_identity`（安装后两记录一致；删树后存储记录仍在）。

---

### 2. D29 槽只存在于树内

**矛盾。** 三份文档给两个位置：

| 出处 | 说法 |
| --- | --- |
| `protocols/SLOT-ABI-v1.md:8`（冻结） | `versions/<ver>-<tree_fp>/slots/<slot_abi>/<slot_version>/` |
| §3.6（原 :67,106）（冻结） | `versions/<APP_VERSION>-<tree_fp>/slots/<slot_abi>/<slot_version>/` |
| §3.6（原 :430）（冻结） | 准入第 1 步"在 `data/slots/` 找到" |
| 旧设计稿 :13,37,114（已被本报告取代） | `data/slots/`、`<install-root>/data/slots/<slot_id>/` |

**裁决。** 槽属于**树**：`versions/<name>/slots/<slot_abi>/<slot_version>/`，全局只有这一处。
`data/slots/` 的说法全部删除。

理由：槽是"这棵树的 shell 能执行什么"的一部分，与 SDK slice 的权限（`sdk/` 只读、step 进程内优先）绑在一起；
放到共享 `data/` 会让一次安装改变旧树实际执行的 SDK——与 D19"安装不改变运行中的树"直接冲突。
槽是纯 Python，按树重复的代价可以接受（`operon_sdk` 量级），换来的是每棵树自证其执行能力。

**落点。** 旧设计稿 :13,37,114 三处改写；§3.6（原 :430） 改一句（→ `versions/<name>/slots/`）；
代码 `scripts/build_sdk_slice.py` 目标目录、准入检查读取路径同步。

**影响 / 重签。** 冻结协议里 1 句（§3.6（原 :430））→ 入 2.6。DA 检查器可加断言：
文档中不得再出现 `data/slots`。

---

### 3. D30 评分只有 compute_score，准入不是分数

**矛盾。** 2.5 冻结行为规范 §4.6（约 214–216 行）仍写 `environment_score` 参与选择排序，
同文 §7.4 写 `compute_score` 是唯一评分；D27 与 6.0 设计基线 §7.4 一致取后者。
代码目前实现的是前者：

```
operon/scheduling.py:30   def environment_score(executor, requirement):
operon/scheduling.py:58   readiness = environment_score(executor, requirement)
operon/scheduling.py:65   key=lambda item: (-environment_score(item, requirement), -item.compute_score, ...)
operon/scheduling.py:119  "environment_score": fraction,          # 对外字段名
```

**裁决。** 两段式，且两段语义不同：

1. **准入 = 布尔过滤**：槽、依赖、资源三项对 capsule 是**不变量**，只在提交时检查一次，
   不参与打分、不参与排序。不满足 → 409 + `{missing_slots, missing_dependencies, missing_resources}`，不入队。
2. **排序 = `compute_score`**：

```text
compute_score = 100 * min(free_cpu/req_cpu, free_mem_mb/req_mem_mb,
                          gpu_free/req_gpu, free_parallel/req_parallel)   # 饱和到 0–100
```

   平局规则：同分取最近一次成功，再同分取 `tree_fp` 字典序。**本机与远端同权**，不引入"优先本机"这类新策略。

为什么不在准入里放 `environment_score`：它是"缺什么"的连续化，而准入的必要性恰恰是**离散**的——
少一个 wheel 就是跑不了，不存在"80% 能跑"。把它折成分数会制造两个问题：一是 0.8 分的代理被选中后才失败
（部分接收），二是同一 capsule 在不同负载下会落到不同代理，回执与溯源变得不可复现。

**落点。** `operon/scheduling.py:30/58/65` 删除 `environment_score`，改为
`admitted(executor, requirement) -> (bool, missing)` + `rank(candidates) -> sorted(...)`；
`:119` 对外字段 `environment_score` **删除**（审计 §5.2 的"旧字段清除"项），替换为
`admission: {admitted, missing_slots, missing_dependencies, missing_resources}`；
2.5 冻结行为规范 §4.6 整段替换；6.0 设计基线 §6/§7.5 保持不动。

**影响 / 重签。** 冻结 1 段（§4.6）→ 2.6。测试：`test_admission_is_boolean`（缺一个 wheel → 409 而非低分）、
`test_selection_deterministic`（同一候选集两次排序结果相同）。

---

### 4. D31 一个错误码：resource_missing

**矛盾。** 三处三个名字：`resource_missing`（基线 §6）、`resource_unavailable`（D22 与
`operon/control_api.py:256` 的 `CommandError('resource_unavailable', ...)`）、
数组名 `missing_resources`（§7.5 与冻结 409 载荷）。

**裁决。** 错误码 = `resource_missing`；资源缺失详情放在 409 载荷的 `missing_resources` 数组里。
`resource_unavailable` 删除，D22 文案里的同义词替换。

理由：错误码回答"哪一步失败"（四步准入之一），数组回答"缺哪些"（可枚举、可操作）。
两个名字是同一个事实的两种说法，保留两个就会有两套客户端分支。

**落点。** `operon/control_api.py:256` 改码；D22 文案；2.6 错误表新增一行
`resource_missing | 409 | missing_resources[]`。

**影响 / 重签。** 错误表 1 行 → 2.6。测试：`test_admission_error_codes`（四步各一个 409，码与数组一一对应）。

---

### 5. D32 库版本号单一来源

**矛盾。** `library/release.json` = 2.6.24，`library/pyproject.toml` = 2.6.19，`library/README.md` 写
"v5.0.0"，库发布标准 举例 8.0.6，`发行记录/` 里还有 `library-v2026.11.*` 日历版本。

**裁决。** `library/release.json` 是唯一版本源；`pyproject.toml` 不再手写版本，改为

```toml
[project]
dynamic = ["version"]
[tool.setuptools.dynamic]
version = {attr = ...}   # 或一个读取 release.json 的构建钩子
```

其余三处一律不写具体版本号：README 用"当前版本见 `library/release.json`"，
发布标准文档的示例改成 `X.Y.Z` 占位；`发行记录/` 的日历版本只作为历史保留，标注"legacy 命名，
不再新增"。

理由：手写两份版本号这件事，历史上已经错过一次（2.6.24 vs 2.6.19），`test_library_release.py` 只能事后发现。
让它结构上不可能不一致，比加检查更省。

**落点。** `library/pyproject.toml`、`library/README.md`、库发布标准、
`scripts/release_library.py`（去掉"改写 pyproject 版本"这一步，改为断言二者相等——动态版本下是恒真断言）。

**影响 / 重签。** 不涉及协议。测试：`test_library_version_single_source`。

---

### 6. D33 树身份与运行记录：一个解析器、一个记录、一个发布者

**矛盾。** 审计 P1-1/P0-2 的根因是同一个：`tree_fp` 与运行记录在两个组件之间用两种方式推导。

| 位置 | 现状 |
| --- | --- |
| `operon/tree_cli.py:72` / `tree_registry.py:158` | `tree remove` 用 `run/<tree_fp>.json` 判断在跑 |
| `operon/run_lease.py:3` | 运行锁实际在 `<fixed root>/run/trees/<tree_fp>.lock` |
| `tree_registry.py:215` | `publish(tree_fp, port, capabilities, headroom, pid=None)` —— 发布带 `capabilities` |
| 审计 P1-1 | 目录名 `rsplit("-",1)[1]` 得到裸摘要（丢 `tf-`），且安装回执里没有 `tree_fp` |

**裁决。**

1. **一个解析器。** `tree_fp` 的唯一字符串形式是 `tf-[0-9a-f]{32}`，唯一来源是树记录字段；
   新增 `operon/tree_identity.py`：`parse(value) -> str`（只接受规范形式，其它一律 `tree_record_invalid`）、
   `from_tree_dir(path)`（读 `installation.json`，不读目录名）、`path(fixed_root, tree_fp)`。
   仓库内其它任何地方**不得**用 `rsplit`/`split` 从目录名取 `tree_fp`；`tree_registry` 加载时逐个校验，
   非法条目隔离（不删除）并报 `tree_record_invalid`。
2. **一个运行记录。** `<fixed root>/run/trees/<tree_fp>.json`：

```jsonc
{"schema": "operon-tree-runtime/1", "tree_fp": "tf-…", "pid": 1234, "port": 6428,
 "url": "http://127.0.0.1:6428", "os": "linux", "arch": "x86_64", "platform_tags": ["linux-x64"],
 "started_at": "...", "heartbeat_at": "...", "state": "listening", "signing_key_id": "tf-…"}
```

   同目录 `<tree_fp>.lock`（`run_lease.py:3` 已如此）。**写者只有这棵树自己**；记录不含版本号
   （版本是展示信息，进树记录），不含能力布尔量（D26）；`state ∈ listening | stopping`，停止时删除记录。
   心跳陈旧（超过 3 个间隔）= `stale`，不是"正在运行"。
3. **一个发布者。** `publish()` 签名去掉 `capabilities`，不写 `headroom`/`compute`：余量是查询期采样，不落盘（D44）；
   `endpoints()` 只读记录，不读注册表里的历史字段。

为什么把 `run/<tree_fp>.json` 直接删掉而不是修：路径里带版本号（`run/trees/<version>-tf-….lock` 的旧形态）
就一定会随版本漂移；运行事实只与 `tree_fp` 绑定，与版本无关。

**落点。** 新增 `operon/tree_identity.py`；改 `tree_registry.py:131,158,199-215,268`、`tree_cli.py:72`、
`run_lease.py`、`run_history.py`（安装回执写入 `tree_fp`）、安装脚本（写树记录、生成 `install_uuid`）。

**影响 / 重签。** 应用内部，不涉及冻结协议。测试：`test_tree_fp_single_parser`（构造非法目录名，
必须 `tree_record_invalid` 而不是给出裸摘要）、`test_runtime_record_roundtrip`、`test_remove_refuses_running`（TC-DSK-076）。

---

### 7. D34 卸载作用域必须是显式的 tree_fp

**矛盾。** 审计 P0-1：根卸载器 `TerminateAgents(root)` 会杀掉根下**所有**运行中的树，
与 D19"卸载只删调用它的那棵树"直接矛盾。

**裁决。** 终止接口改成必填作用域：

```text
terminate_agents(scope="tree", tree_fp="tf-…")   # 唯一允许的形式
```

- `scope="root"` 从接口里删除，不保留"全根"便捷方法；卸载器启动时先用自己的树记录解析出 `tree_fp`，
  再调用。拿不到自己的 `tree_fp` → 拒绝卸载（`tree_record_invalid`），而不是回退到全根。
- 判定"是否在跑"只读 D33 的运行记录，不读进程列表、不读注册表历史字段。
- **卸载语义已被 D42 取代**：卸载＝清整个安装根（删所有树，并删 `root/`、资产库、`pool/`、`run/`、`workspace/`、`trees.json`、`current`）。本节保留的只是“终止谁”的作用域约束（`terminate_agents` 必须显式 `tree_fp`）。

**落点。** 安装器 `TerminateAgents` 调用点、`operon/installation_maintenance.py`、`tree_cli.py`。

**影响 / 重签。** 否。测试：`test_uninstall_scope`（两棵树同时运行，卸载其一，另一棵 pid 与 endpoint 不变）。

---

### 8. D35 回执：写者、读者、权限

**矛盾。** 冻结语义是"executor 持有租约期间是唯一写者、owner 拉取自己提交的运行"，但实现把
"谁能读"和"谁能写"都留成了全局：审计 P1-3（生产端未接线）、P1-4（任意已认证调用者可读回执行）、
P1-5（追加无锁、无 `(epoch, head_seq)` CAS，owner 侧 `merge` 反而写 anchor，`events` 不比对 anchor 的 `head_seq`）。

**裁决（只把冻结语义落到三处边界，不新增语义）。**

| 边界 | 规则 | 现状要改的地方 |
| --- | --- | --- |
| 写 | 只有 lease 持有者；CAS 在**追加路径内部**完成（per-run 文件锁 + `(epoch, head_seq)` 比对），不是调用方先检查 | `run_history.append` 加锁与 CAS；`head_seq` 必须等于文件尾 |
| 写 | 首行 `prev_sha256` = 64 个 `0`；尾行残缺只丢弃不完整尾巴，不算 `receipt_truncated`；`head_seq` 短于 anchor 才是 `receipt_truncated` | 追加与加载两处 |
| 读 | 只有 `origin == 本树 tree_fp` 的 owner 能读该 run；`pool:control` 授予的调用者只读已准入 run；其余已认证调用者 403 | `control_api.py` 回执路由加 origin 过滤 |
| 合并 | owner 只写**自己的**历史与 anchor，永不写 executor 的 anchor | `merge` 拆成 `owner_merge`（写本地）与 executor 侧无此操作 |
| 验签 | `public_key` 缺失 → 拒绝（`receipt_signature_invalid`），不得跳过验签 | 验签分支 |
| 错误码 | 统一 `receipt_signature_invalid`，删除 `receipt_signature_missing` | 错误表与代码 |

**影响 / 重签。** 语义未变，只是把冻结文本里的"唯一写者/签名校验"实现出来 → 否。测试：
`test_receipt_single_writer`（两个 append 并发，一个必须 `receipt_stale_epoch`）、
`test_receipt_truncation_detection`（截断文件 vs 残缺尾行行为不同）、`test_receipt_read_authority`。

---

### 9. D36 执行器密钥：一个生成点、一个存储

**矛盾。** 审计 P1-2：`public_key_b64` 恒为空、`set_public_key`（`tree_registry.py:131`）无调用者。
当前 main 已有 `operon/run_history.py:177 ensure_identity(code_root, tree_fp, root=None)`，
并由 `operon/headless.py:46-49` 调用——但 `ensure_identity` 自己直接写注册表（`run_history.py:203`），
与 `set_public_key` 构成第二个写者。

**裁决。** 密钥路径 `<install-root>/root/keys/<tree_fp>.ed25519`（私钥 0600、与树同生命周期）；
**唯一生成点** `ensure_identity`（安装时调用一次，服务启动时缺失则懒补）；**唯一写者**
`tree_registry.set_public_key`（在注册表文件锁内），`ensure_identity` 不再直接改 `trees.json`。
注册表同时记录 `signing_key_id = tree_fp`，回执头带它。

**落点。** `run_history.py:177-207`、`tree_registry.py:131`、安装脚本、`headless.py:46-49`。

**影响 / 重签。** 否。测试：`test_executor_key_generated`（安装后注册表有公钥、私钥权限 0600）、
`test_single_registry_writer`。

---

### 10. D37 库安装产物：wheel 装、zip 恢复

**矛盾。** 审计 P1-6：`POST /api/v1/libraries/install` 仍收整库 `.operon-library.zip`，
而插件 API 只收 `.whl`；F5 又要一个 `libraries/restore`。三个入口对同一份资产给出三种语义。

**裁决。**

| 入口 | 接受 | 语义 |
| --- | --- | --- |
| `POST /api/v1/libraries/install` | **只收 provider `.whl`** | 加一个不可变 `providers/<name>/<version>/` |
| `POST /api/v1/libraries/restore` | `{library_id?, version?}` | 按发布清单**重放**已 pin 的 provider 安装；切换原子、不碰环境 |
| `POST /api/v1/plugins/install` | 只收 `.whl` | 与 install 同一实现 |

整库 `.operon-library.zip` 不再是安装格式，只作为"离线镜像包"（清单 + 一组 wheel）被 restore 消费。
这样"恢复"等价于"按清单重放安装"，不需要第二条安装代码路径。

**影响 / 重签。** 否。测试：`test_libraries_install_rejects_zip`、`test_restore_replays_manifest`（F5）。

---

### 11. D38 文档里的数字与示例由生成物提供

**矛盾。** 6.0 设计基线 §11 手写 133 路由 / 151 MCP / 32 CLI；`library/README.md` 手写 "v5.0.0"；
发布标准文档手写 8.0.6 示例。审计已经证明手写值会漂（也已经被漂过）。

**裁决。** 计数与版本示例一律不出现在手写正文：`generated/counts.md`（生成物） 由
`scripts/check_protocol_status.py`（或新的 `scripts/gen_doc_facts.py`）生成并纳入 CI 比对；
文档里只写"见 generated/counts.md"。示例版本一律写 `X.Y.Z`，需要真实值的写"当前值见 `library/release.json`"。

**影响 / 重签。** 否。测试：生成文件与实现不一致即 CI 失败（复用 `guard_api` 的枚举逻辑）。

---

### 12. D39 稳定数据根改名：`data/` → `root/`

**来源。** 目录名 `data/` 与"树内 `data/`"在文档和代码里反复混用，光看名字判断不了它能不能删；
而它承载的恰恰是全文最强的一条语义：安装不替换、删除不删、跨版本稳定——即"不动产"。

**裁决。**

- 安装根下的稳定数据根改名为 `root/`：
  `<install-root>/root/{installation.json, library/, environments/, resources/, history/<tree_fp>/, keys/, logs/}`。
- `workspace/` 不进 `root/`：它留在安装根下、与 `versions/` 平级（`<install-root>/workspace`，见 D16）。
- 名字即语义：`versions/` 是**动产**（每棵树一份完整应用，可装、可并存、可整棵删除）；`root/` 是**不动产**
  （机器级的根事实，任何一次安装都不替换它）。两者并置在安装根下，一眼可辨。
- 一台机器可以有多个安装根（每个安装根 = 一份独立安装：应用与依赖各一份；资产库可共享但须同 OS 账户，见 DESIGN §2.9.1），但**不建议**：
  需要隔离就再部署一个安装根，而不是在树内建第二份 `root/`。
- **修订（同日，用户裁定）：安装器只新建 `root/`，不做任何数据搬迁；6.0.0 之前的版本一律废除、不做兼容。**
  不把 `data/` 重命名为 `root/`，也不移动、删除、读取任何既有目录——无从判断里面是否用户特有的数据。
- **安装根准入（修订）。** 识别看两个文件**同时存在**：`trees.json` 与 `root/installation.json` 都在，
  才是"用过的合法安装根"，直接装树；只有其一或都没有，一律按"新安装根"走准入——半成品目录因此会在
  下面的次级名冲突检查里被判为不可用。
  新根必须同时满足两条，否则报「安装路径不可用」（`install_path_conflict`）并中止：路径只含 ASCII
  （含中文即拒，向既有根装树同样检查）；`trees.json`、`current`、`versions`、`root`、`assets`、`pool`、
  `run`、`workspace` 八个次级名一个都不存在。不合并、不复用、不改名。

**落点。** `operon/updates.py:429-441`、`operon/build_info.py:33-37`、`operon/installation.py:220-223`、
`operon/installation_maintenance.py:67-81`、`operon/remote/{handshake,installation,provision}.py` 的路径常量；
安装器脚本与 6.0 设计基线 §1/§2 里所有 `data/` 路径（改为 `root/`，不做搬迁）；
2.5 冻结行为规范 §7.4 的 probe 一句。

**影响 / 重签。** 冻结的 §7.4 probe 写的是 `data/installation.json`，改名后这句失效 → 重签清单加第 4 项。

---

### 13. D40 运行历史按树分区

**矛盾。** 2.5 的 `history/runs/<run_id>/` 平铺在安装根下，目录本身不带归属，归属只靠 `anchor.json.tree_fp`
事后校验；owner 侧合并写入与执行侧追加在同一安装根上时，还会抢同一个 `run_id` 目录。

**证据。** `operon/run_history.py:31-33` 把回执根写死为 `data/history/runs`，`tree_fp` 只落在 `anchor.json`；
`operon/control_api.py:144-146` 的 `_receipt_reader` 因此必须先读 anchor 再比对 `tree_fp` 才能判断归属；
2.5 冻结行为规范 §1 与 §7.2 都写 `<executor tree>/data/history/runs/<run_id>/events.log`。

**裁决。** `root/history/<tree_fp>/<run_id>/{events.log,anchor.json,lease.json}`。

- 目录名即归属，`run_id` 全局唯一（UUIDv7），与 `run/trees/<tree_fp>.json` 同一命名习惯。
- 只有 owner 与 executor 各自的树写自己的子目录；本地读取用本树 `tree_fp`，跨树读取走该树 endpoint（D25），
  不绕过端点直接读文件。
- 删树只删 `history/<tree_fp>/`，`history/` 本身是引擎不变量；两棵树并存在同一安装根时互不相干。

**落点。** `operon/run_history.py:31-33`（构造函数加 `tree_fp`）、`operon/control_api.py:145,1339,1371,1389`
（四处在端点内构造 `RunHistory` 时传本树 `tree_fp`，`_local_tree_fp(root)` 已存在）、
`operon/capsule/receipt.py:184`（docstring 路径）、`tests/test_run_history.py:27,42,57,65`（四处构造点）。
capsule §4.6/§7.2 的 `origin` 是**操作位置**语义（`{tree_fp,root}`），不随本裁决改动。

**影响 / 重签。** 冻结文本里 7 处回执路径要改（capsule 4 + 协议 3）→ 重签清单加第 5 项。

---

### 14. 2.6 重签清单（只有十三句）

2.5 已签署，下面十三处内容变化（十二处决策 + 一处协议 §7 修订）必须走 2.6 并按 《本报告·第三部分》 流程重新签署。
除此之外本文档的裁决都不改冻结文本。

| # | 文件与位置 | 现在 | 改为 |
| --- | --- | --- | --- |
| 1 | 2.5 冻结行为规范 §4.6（约 214–216 行） | `environment_score` 参与选择排序 | 准入为布尔过滤（槽/依赖/资源），排序只用 `compute_score`；删除 `environment_score` |
| 2 | 2.5 冻结行为规范 §6（第 430 行） | "`data/slots/` 找到" | "`versions/<name>/slots/` 找到" |
| 3 | `CAPSULE-MANIFEST-v1.md` §7、2.5 冻结行为规范 §13/§14 错误表 | `needs_slot`/`dependency_not_available`/`resource_unavailable` 三套并存 | 删旧名，统一四码：`slot_missing`/`dependency_missing`/`resource_missing`/`compute_insufficient`（`409`，各带 `missing_slots[]`/`missing_dependencies[]`/`missing_resources[]`/`missing_compute[]`）；再加 `capsule_untrusted`（identity 缺失或不可解析，2.6 前用 `capsule_identity_mismatch`） |
| 4 | 2.5 冻结行为规范 §7.4 | probe 读 `data/installation.json` | probe 读 `root/installation.json`；默认结构 `data/{library,slots,environments,resources,workspace,history}` 改为 `root/{...}`（不含 `slots`） |
| 5 | 2.5 冻结行为规范 §1/§4/§6/§7.2（4 处）、`RECEIPT-STATE-v1.md` §1（2 处）、`CAPSULE-MANIFEST-v1.md` §1（1 处） | 回执路径 `…/data/history/runs/<run_id>/` | `…/root/history/<tree_fp>/<run_id>/`；归属写进目录名 |
| 6 | 2.5 冻结行为规范 §4.5、§4.6、§14 | `state` 的 `active`/`retired`；"uninstall never deletes a tree it did not install"；§14 标题 `Install, upgrade, uninstall` | `state ∈ installed\|revoked` + `current` 指针；§14 改为"删树 / 卸载清整根"两个不同动作，卸载确实删所有树 |
| 7 | 2.5 冻结行为规范 §1/§6/§7.2、`RECEIPT-STATE-v1.md`、`CAPSULE-MANIFEST-v1.md` §1、`REMOTE-CAPSULE-v1.md` 等 | `sandbox` / `sandbox_id` / `sandboxes/` / `sbx1_` / `SANDBOX_SCHEMA` / `/api/v1/sandboxes` | `capsule` / `capsule_id` / `capsules/` / `cap1_` / `CAPSULE_SCHEMA` / `/api/v1/capsules`；文件改名 2.5 冻结行为规范→`capsule-spec.md`、`test-spec-sandbox.md`→`test-spec-capsule.md` |
| 8 | `ASSET-MANIFEST-v1.md` §3（link 模型）与 §1（库位置） | 资源 symlink 必须落在库根内，逃逸报 `asset_link_escape`；库位置写死为 `Operon-assets/`（推荐）；§3 有两处同名编号 | 取消逃逸审查与 realpath 限制（保留 sha256 校验、不删宿主文件）；位置在初始化安装根时显式指定，无默认值；修正重复编号并把 `links[]` 补进 entry schema |
| 9 | `REMOTE_PROTOCOL`（2.5 冻结行为规范 §6、`REMOTE-CAPSULE-v1.md` 的入口与握手） | owner 直连树 endpoint 投递胶囊；§53 排序含 `env_score`；§145 写"executor 推回执" | owner 只连 `<install-root>/pool`：`POST pool/dispatch` 选树并唤起，`POST pool/transfer/<id>` 上传；新增 `pool/receipts/<dispatch_id>` 代拉；排序删 `env_score`；§145 改为"executor 不推，owner 或网关拉"；同时删 `REMOTE-CAPSULE-v1.md` §2 accept 响应 `env_score`、§3 树列表 `env_score`、§10 整节（`env_score_query`/`answer`/`env_score_unsupported`），2.5 冻结行为规范 §6 提交段改为"提交给网关，网关选树"（行为而不只是引用）；REMOTE §1 增加网关→树唯一反向例外 `POST /api/v1/runs`（loopback token） |
| 10 | `RECEIPT-STATE-v1.md` §1–§2（行 schema 与链规则） | 行内无 `run_id`；§2 的 sha256 预像按字段逐一枚举（缺 `run_id`）；`seq starts at 1 and is contiguous` 未定分配者 | 行 schema 与预像枚举同步增加 `run_id`（DESIGN §2.7 字段表已加）；明写"`seq` 由 anchor 持有者（executor）唯一分配、run 内全局递增"。预像按 UTF-8 串接、`prev_sha256` 为 64 字符小写 hex、输出小写 hex；per-origin 计数是代码缺陷（A8），不在协议里改 |
| 11 | `CAPSULE-MANIFEST-v1.md` §2 的三个 `required_*` | `required_dependencies` 是字符串 id 列表，`required_slots:[{slot_abi,min_slot_version,platform}]`、`required_resources:["<id>"]` | 三者全部对象化并对齐 DESIGN §2.5：`required_dependencies:[{name, version_spec, wheel_sha256}]`、`required_slots:[{abi,min_version,sdk_sha256}]`、`required_resources:[{resource_id,digest,bytes}]`；§2 的推导说明同步（`required_dependencies` 由 lock 推导） |
| 12 | 2.5 冻结行为规范 §380 行 | 引 `env_score_query (REMOTE §6)` | 该句随 §10 整节一并删除（见第 9 项），不另指新章节 |
| 13 | `CAPSULE-MANIFEST-v1.md` §7 | manifest 必含 `capsule:{created_by, created_at, tool_version}` 段，其中 `created_at` 进 §6 字节摘要 → 同 plan 两次构建 `capsule_id` 不同（A6） | 移除该段：`created_by`/`created_at` 归 `identity.json`、`tool_version` 归构建记录 `build.json`（纯信息，均不进摘要）；§1 的 plan tree 成员与 §6 摘要公式不变；schema 校验不再要求该段 |

签署产物（四步，缺一 `check_protocol_status.py` 不会 PASS 2.6）：① 五份协议状态行 `frozen at 2.5` → `frozen at 2.6`；
② `PROTOCOL-STATUS.md` 加 `| 2.6 |` 行；③ 新建 `APPROVAL-2.6.json`；④ 脚本 `VERSION` 改 `2.6` 后 `--write` 刷新
`freeze.json` 全部 6 个键（design + 5 协议）。**不允许**用 `--write` 跳过签署。

### 15. 审计发现 → 裁决映射

| 审计项 | 由哪个裁决关闭 | 剩余工作 |
| --- | --- | --- |
| P0-1 卸载杀全根 | D42（D34 仅保留终止作用域） | 改调用点 + `test_uninstall_scope` |
| P0-2 tree remove 可删运行中树 | D33（路径统一）+ D34 | 改 `tree_registry.remove` + TC-DSK-076 |
| P1-1 tree_fp 取裸摘要、无 per-tree 记录 | D28 + D33 | 新增 `tree_identity.py`、写树记录 |
| P1-2 密钥未生成 | D36 | 接线三处 |
| P1-3 回执未接线 | 工程项（无歧义） | 接 `run_history.append` 到执行路径 |
| P1-4 回执越权读 | D35 | 路由加 origin 过滤 |
| P1-5 无锁无 CAS、anchor 被错写 | D35 | `append` 内 CAS + merge 拆分 |
| P1-6 wheel-only 反转 | D37 | 三个入口收敛 |
| P1-7 树间/ REMOTE 线协议缺失 | 6.1 范围（D15） | 6.0.0 只冻结接口形状 |
| P1-8 无 heartbeat / endpoint 发布 | D33 | server 启动即写记录、定时心跳 |
| P2 六项（错误码、首行 0、验签跳过、尾行误判、末行 epoch、lease schema、pool scope） | D31 + D35 | 逐项测试 |
| 基线/代码里的 `data/` 路径 | D39 | 改常量与安装器脚本（只新建 `root/`，不搬迁旧数据） |
| 回执目录不带归属、同根两树抢 `run_id` | D40 | 改 `run_history` + 四处端点构造点 |
| 删除/卸载边界、`retired` 当状态用、术语混用 | D41 + D42 | 一条 `tree remove`（只要求不在运行）+ `elect` 重选；卸载清整根不询问；术语统一为安装根/应用根/固定根/工作区/可变根 |

### 16. 验证矩阵（本次裁决新增/改写的测试）

| 测试 / fixture | 覆盖 | 里程碑 |
| --- | --- | --- |
| `test_store_record_drift` / `test_tree_record_identity` | D28 | M2.5 |
| `test_slot_path_per_tree`（断言无 `data/slots`） | D29 | M2.5 |
| `test_admission_is_boolean` / `test_selection_deterministic` | D30 | M2.5 |
| `test_admission_error_codes` | D31 | M2.5 |
| `test_library_version_single_source` | D32 | M0（发布流程） |
| `test_tree_fp_single_parser` / `test_runtime_record_roundtrip` | D33 | M2.5 |
| `test_uninstall_scope` | D34 | M2.5 |
| `test_receipt_single_writer` / `_truncation_detection` / `_read_authority` | D35 | M3 |
| `test_executor_key_generated` | D36 | M2.5 |
| `test_libraries_install_rejects_zip` / `test_restore_replays_manifest` | D37 | M2.5 |
| `gen_doc_facts` CI 比对 | D38 | M0 |
| `test_receipt_partitioned_by_tree`（两树同根互不覆盖、跨树读 404） | D40 | M3 |
| `test_remove_current_reelects`（按最高版本/最近安装重选） / `test_remove_last_tree_keeps_install_root`（零树不询问、`current=null`、根保留） / `test_remove_refuses_running` | D41/D42 | M2.5 |
| `test_uninstall_clears_install_root`（含 `--keep-workspace` 负例） / `test_version_picker_latest_major` | D42 | M2.5 |

| `test_selfcheck_fast_layout`（清单缺失/JSON 损坏/`current` 悬空 → 对应 status+finding） | D43 | M2.5 |
| `test_selfcheck_detects_corrupted_blob`（改一个字节 → 全检 broken、repairable=false） | D43 | M2.5 |
| `test_selfcheck_repair_reelects_current`（`current` 指向 nonexistent → repair 后重选合法树） | D43 | M2.5 |
| `test_selfcheck_never_touches_user_data`（payload/回执/workspace 被改 → 只报不改） | D43 | M2.5 |
| `test_selfcheck_blocks_start_when_broken`（broken → 拒绝启动，`--force-start` 只跳过 repairable） | D43 | M2.5 |

CF 集（CF-1…22）编号与数量不变；D34/D33 的两条不变量已有对应桌面用例（TC-DSK-076），
不新增 CF 编号，避免与已冻结的映射表冲突。

### 17. 仍需你拍板的

1. **2.6 何时签**：可以现在就把 §14 的清单一次签掉（改动都很小，但阻塞 D29/D30/D31 的落地），也可以等 M3 的 slot/回执条款一起签。
   我建议现在签——否则 D30 的代码只能先"文档写一套、代码跑另一套"。
2. **D28 的树记录是否也承载 `slots` 清单**（当前建议带，便于 `tree remove` 与 `restore` 交叉校验）；
   若你希望树记录保持最小，就只留 `{tree_fp, install_uuid, machine_id, app_version}`。
3. **D37 的整库 zip**：是彻底退出安装面（只在 restore 内部消费），还是保留为"离线导入"入口并内部转换为 wheel 安装。
   当前裁决取前者，理由是一只入口一种语义。
4. **`data/`→`root/` 是否必须在 6.0.0 发布前完成**：若来不及，代码先双读一个版本，但文档与目录一旦对外就该一次到位。
5. **D3（捆绑哪些 slot ABI major）** 与 **D2（是否内嵌基础库）** 仍未定，它们影响 M2.5 的安装器产物体积，
   不影响本文档任何裁决。

### 18. D41 树生命周期：任意树可删、`current` 自动改选、五个名词定名

**矛盾。** 现设计把"卸载"与"删除"拆成两条路径：卸载只允许删"调用它的那棵树"（D19/D34）；删除旧树
要求 `state=retired`、非 current、无 endpoint/lease。但 `retired` 根本不是生命周期状态：
《本报告·第三部分》§3.6 §4.5 明写 retired 树 "stays on disk, remains runnable and can be
re-activated by switching `current`"——旧树随时会被 `current` 切回。于是"删 retired"实际等于
"删任何非 current 树"，而"current 不可删"没有任何证据，只是把指针当成了状态。

**证据。**
- 《本报告·第三部分》§3.6 §4.5（retired 可被 `current` 重新激活）、§4.6（tree record 的 `state`）、
  §14（"uninstall never deletes a tree it did not install"）——三处把"谁装的"写成了删除前提。
- 6.0 设计基线 §4：卸载只删调用树；无相反规则。
- 代码 `operon/tree_cli.py:72`、`operon/tree_registry.py:158`：`forget` 把"非 current"当硬条件；
  `installer/InstallEngine.cs:767-836`：卸载作用域绑在被调用树上（D34 修的是"杀全根"，不是"哪棵能删"）。

**裁决。**
1. **一个删除原语**：`operon tree remove <tree_fp>`，任意树可删——包括 `current`、包括最后一棵。
   "哪棵能删"不再有平台判断；`state=retired` 与"非 current"两个前置条件删除。
2. **`current` 只有一个产生方式**：`elect(trees)` = 版本号最高、同版本 `installed_at` 最新。安装与删除两种变更后都在同一事务里重算——**装一棵旧版本树不会抢走 `current`**。删除时先算
   remaining = 已注册树 − 目标，再 `elect(remaining)`；remaining 非空则删除照常结束，不再询问。
3. **零棵树才碰安装根**：remaining 为空（这是最后一棵）时，删除在删文件**之前**停下，询问是否删除
   整个安装根（`versions/ root/ assets/ pool/ run/ workspace/ trees.json current`）；默认只删这棵树、
   保留空安装根，非交互必须显式 `--delete-install-root`。提示必须列出将丢失的回执、胶囊、库与环境。
4. **卸载 = 整装形态**：删 `current` 树 + 摘 OS 集成（启动器/快捷方式/ARP/注册表/endpoint），
   然后走同一条零树询问；不额外获得"删别棵树"的权力。
5. **五个名词**（与 DESIGN §0 术语表逐字一致）：**安装根** install root = 安装时指定的根，
   即 `<install-root>/`；**应用根** app root = `versions/`，装载应用树；**固定根** fixed root = `root/`，
   稳定数据；**工作区** workspace = `workspace/`；**可变根** variable root = `pool/` 与 `run/`。
6. **`state` 收窄**：`state ∈ installed | revoked`；`active`/`retired` 删除（"退役"= `current` 不指向它），
   `unregistered` 删除（记录随树一起消失，没有"留记录不删目录"的中间态）。

> **同日修订（D42）**：本节第 3 条作废——删最后一棵树不再询问、直接删，`current` 变 null、安装根保留；
> 第 4 条改为"卸载 = 清整个安装根"。见 §19。

**落点。** `operon/tree_cli.py`（新增 `remove` 取代 `forget`）、
`operon/tree_registry.py:131,158,199-215,268`（`remove` 不做身份筛选、做 `current` 重选、写 `installed_at`）、
`operon/tree_identity.py`（树记录字段与 `state` 取值）、`installer/InstallEngine.cs:767-836`
（按 D42 修订：卸载清整个安装根，`--keep-workspace` 可选）。

**影响 / 重签。** 停用 `retired`/`active` 与"uninstall 只删自己装的树"是冻结语义：
2.5 冻结行为规范 §4.5、§4.6、§14 的措辞随 2.6 重签（见 §14 第 6 句）。
测试（D42 后）：`test_remove_current_reelects`、`test_remove_last_tree_keeps_install_root`、
`test_remove_refuses_running`（仍在跑的树拒绝删除，TC-DSK-076）、`test_uninstall_clears_install_root`。
### 19. D42 删除与卸载的分界（修订 D41 第 3、4 条）

**用户裁定。** "任何树都能随便删除，只要树不在运行，没有运行中的任务和对外的连接。卸载指的是在安装根下的一个程序，把整个安装根包括所有树都清除了。"

**裁决。**
1. **删除的唯一条件是不在运行**：目标树没有 server/endpoint、没有运行中的任务、没有对外连接
   （pool 成员、胶囊租约、回执写者租约）。其余一概不判断：不看是不是 `current`、不看是不是最后一棵、
   不询问是否删安装根（**D41 第 3 条作废**）。
2. **删到零棵树**：`current = null`，安装根保留（`root/`、`assets/`、`workspace/` 不动）。空安装根是合法
   终态——用户之后可以继续安装更多树，或走卸载。
3. **卸载 = 清整个安装根**：`operon uninstall` / 安装器删除所有树 + `versions/` + `root/` + `assets/`
   + `pool/` + `run/` + `workspace/` + `trees.json` + `current`。前置条件：该根下没有任何树在运行。
   必有一次确认对话框，逐项列出将丢失的回执、胶囊、库、环境与工作区；`--keep-workspace` 只留工作区。
4. **两者不是同一动词的强弱两档**：删除作用于一棵树，卸载作用于安装根；卸载不获得"删别棵树"的额外权力，
   删除也永远不触及安装根本身。

**与冻结文本冲突（2.6 重签）。** 《本报告·第三部分》§3.6 §14 的 "uninstall never deletes a tree it
did not install" 与新语义相反——卸载现在删**所有**树。§14 标题 `Install, upgrade, uninstall` 与这句必须
改写；§4.5/§4.6 的 `state` 仍按 D41 收窄为 `installed | revoked`。

**落点。** `operon/tree_cli.py`（`remove`：只校验运行中的树，删最后一棵不询问，移除 `--delete-install-root`）、
`operon/tree_registry.py`（`remove` 后 `elect(remaining)`，空集写 `current: null`）、
`installer/InstallEngine.cs`（卸载分支清整根，失败从备份回滚，支持 `--keep-workspace`）。

---

### 20. D43 自检与修复（integrity check）

**目标。** 文件/目录被误删、半截写入、外部工具污染、磁盘错误改写后，安装根不能带病启动，也不能
在"修复"名义下改坏用户数据。

**检查项（快检 = 启动与每次安装/升级/删除/卸载之后；全检 = `--full`）。**

| 检查 | 对象 | 失败含义 |
| --- | --- | --- |
| 清单存在与可解析 | `root/layout.json`、`trees.json`、`root/installation.json` | 根结构损坏 |
| schema 版本 | 上述三份 + 每棵树的 `installation.json`/`ENV.json`/`slot.json` | 写入被截断或版本不匹配 |
| 注册表 ↔ 磁盘 | `trees.json` 每一项 ↔ `versions/<name>/` | 手工删目录或被外部工具搬走 |
| `current` 有效 | 必须是未 retired 且存在的树 | 指针悬空 → 可 repair 重选 |
| 可写性 | `run/`、`pool/`、`workspace/` | 权限或只读挂载 |
| 内容寻址哈希（全检） | `assets/blobs/sha256/<digest>`、`environments/blobs/...` | 字节被改/截断 |
| 物化产物（全检） | `environments/generations/<gen>` ↔ 其 `environment.lock.json` | 缓存损坏 → 可从 blobs 重建 |
| 回执链（全检） | `events.log` 的 `prev_sha256` 链 | 只报不改，按 D35 语义 |

**自动触发点（强制快检）。** 安装（树落地后、启动前，broken 中止安装）／删除树（落地后，只告警）／
卸载整根（删除前 + 完成后）／应用启动（bind 前，broken 拒绝启动，`--force-start` 只跳过 repairable）／
每个新 HTTP 客户端会话的首个请求（broken → `503 install_root_corrupt`）／每次 MCP 会话建立
（broken → 会话以该错误结束，不进入工具面）。同一根 60s 内复用 `root/selfcheck.last.json`，
安装/删除/升级/卸载/修复强制失效缓存。

**判定与修复。** `ok` 直接起；`degraded` 可起但 UI 标黄（只含 `repairable: true`）；`broken` 拒绝启动并
告 `install_root_corrupt`。`--repair` 只做：补空目录、清 `staging/`+`trash/` 残留、按 elect 重选
`current`、从 blobs 重建 generation、重写 `selfcheck.last.json`；其余一律只报。修复先落 staging 再原子
换入，失败回滚，全程不删用户数据、不改 payload/库/回执/密钥。

**落点。** 新模块 `operon/selfcheck/`（`layout.py` 清单模型、`checks.py` 快检/全检、`repair.py` 受限修复）；
`operon/installation.py` 写 `root/layout.json`；`operon/control_api.py` 两条路由；`operon/cli.py` 子命令；
`operon/capabilities/index.json` 加 `maintenance.selfcheck`；服务启动前置钩子调快检。

**不重签。** 只碰应用侧运维面与错误码，不改 `SLOT_ABI`/`CAPSULE_SCHEMA`/`REMOTE_PROTOCOL`，2.6 重签清单不变。

### 21. D44 余量是查询期采样，同树自执行与跨树同源

**余量不落盘。** CPU/内存/GPU/磁盘/并行余量是动态测量，不是树的状态。因此 `trees.json` 的树记录
与 `run/trees/<tree_fp>.json` 的运行记录都不含 `compute`/`headroom`；readiness 查询由网关对目标树
现场采样一次（`/proc`、cgroup、`nvidia-smi`、磁盘用量），结果带 `sampled_at` 只用于本次选型，
不写回任何文件、不跨请求缓存。理由：落盘的余量在下一次读取时必然过期，会同时污染选择与审计；
瞬时值只属于发起查询的那一刻。

**同树自执行与跨树同源。** `executor_tree_fp == owner tree_fp` 是合法且常见路径（owner 自己也是候选）：
状态机、槽校验、回执与租约代码完全相同，没有 owner/executor 角色分支（D24）；区别只有传输
（进程内/本机直连 vs `REMOTE_PROTOCOL` TLS + token）与回执归属（同树时 `origin == executor ==
tree_fp`，回执与 owner 视图是同一个 `root/history/<tree_fp>/<run_id>/`，只有一份物理副本，不做
owner 侧 `merge`）。`executor_tree_fp` 两种情况都必须显式给出，不因"同机"而省略。

**不重签。** 只改注册表/运行记录的字段与说明，不改 `SLOT_ABI`/`CAPSULE_SCHEMA`/`REMOTE_PROTOCOL`。

### 22. D45 名词统一：只保留 capsule（胶囊）

**矛盾。** 同一个东西有两套名字：设计文档说"沙箱是目录实例、胶囊是其可移植归档"，而冻结规范
§3.6（原 :206） 直接写 "The *sandbox* is a capsule directory under
`workspace/sandboxes/<sandbox_id>/`"；身份协议用 `capsule_id = sbx1_ + plan_sha256`
（`CAPSULE-MANIFEST-v1.md:31`）、schema 串是 `capsule-identity/1` 与 `capsule-manifest/1`，
API 面却是 `/api/v1/sandboxes` 与 `SANDBOX_SCHEMA`，目录是 `workspace/sandboxes/`，
identity 记录又在 `<workspace>/.studio/capsules/<capsule_id>/`。

**证据。** 规范自己承认两者是同一个目录对象；`sandbox_id` 与 `capsule_id` 是同一个派生值。

**裁决（用户 2026-12-10）。** 只保留 **capsule（胶囊）**，不再出现 sandbox/沙箱：

- 胶囊 = 一次运行的不可变内容包。本地形态是 `workspace/capsules/<capsule_id>/` 目录实例；
  跨机形态是同一份内容的归档（`archive_sha256`、`size`）。不存在第二层"沙箱"对象。
- `sandbox_id` → `capsule_id`；`SANDBOX_SCHEMA` → `CAPSULE_SCHEMA`；`/api/v1/sandboxes` →
  `/api/v1/capsules`；`workspace/sandboxes/` → `workspace/capsules/`；身份前缀 `sbx1_` → `cap1_`
  （只改标签，不改 `capsule_id = 前缀 + plan_sha256` 的派生方式）。

**落点。** 本设计文档与本文档全篇已改；代码与 wire 面：`operon/control_api.py` 的路由与 schema
校验、capsule 相关模块、MCP 工具名与前端路由表、相关测试；冻结文件改名 2.5 冻结行为规范 →
`capsule-spec.md`、`test-spec-sandbox.md` → `test-spec-capsule.md`。

**影响 / 重签。** 新增 2.6 第 7 句（§14 第 7 行）：`CAPSULE-MANIFEST-v1.md:31` 的 `sbx1_` 前缀、
`capsule-identity/1` 串、2.5 冻结行为规范 §1/§6/§7.2、`RECEIPT-STATE-v1.md` 的 `sandbox_id`
与 `workspace/sandboxes/` 路径、`REMOTE-CAPSULE-v1.md` 等协议中出现的 sandbox 措辞，以及两个
文件改名（签名清单记录路径）。

### 23. D46 资产库治理：本机独占目录、只读共享、连接方式定能力

**矛盾。** §2.9 原稿把资产库写成 `APP_ROOT` 旁的固定目录（D1），既没回答多用户服务器共享、跨盘、权限边界、
删除凭证，也没回答"资产由谁装、清单从哪来"；冻结协议 `ASSET-MANIFEST-v1.md` §3 还对符号链接做 realpath
逃逸审查（`asset_link_escape`），与现实（资源本来就在别的挂载点）冲突。

**裁决（用户 2026-12-10）。**

1. **位置在初始化时指定**：装安装根时显式给出（`--assets-root` 或交互输入），写进 `root/installation.json`；
   不读环境变量、没有默认值，未给出即 `assets_root_required`。跨盘与网络挂载都是普通路径：不设根集合、
   只读搜索路径或自动复制。
   **初始化只在建安装根时一次**，指针进 `root/installation.json`，装新树只读不询问；**认库不认路径**——
   库根有 `store.json` 即采用、非空非库即拒绝（`assets_root_not_store`）、非交互无配置即失败
   （`assets_root_required`）；写错用 `tree set --assets-root` 改指针，内容寻址所以换库只重下不损坏。
2. **归属**：目录归应用账号独占（POSIX 0700；Windows ACL 仅服务账号），本机其他用户不经应用无法读写——
   不经过应用，动不了文件夹。
3. **权限两档**：读对所有会话与执行进程开放（executor 与 slot 只读）；写与删就是在服务器上以库 owner 账户
   执行的本机进程（终端、SSH、MCP stdio），权限即文件系统权限，写不了就是 `assets_read_only`。
   **写命令只认登记的库**：`assets install|gc|delete` 不接路径或 `--store` 参数，库根只从
   `root/installation.json` 读；换目标只有 `tree set --assets-root` 一条显式且写审计的路。
4. **不要管理员身份系统**（D48 取代本节“HTTP 只读”的旧口径）：没有 token、密钥、邀请码、注册表，也没有 uid 比对。
   HTTP、CLI、MCP 都是应用进程的适配器，能力一致；网络客户端只是“别人恰好也能连上同一个应用进程”。
5. **接口**（D48 取代）：HTTP/CLI/MCP 挂同一套薄适配器，能力一致；默认只监听回环。
6. **清单来源**：算子只声明 `dependencies`/`dependency_imports`/`resources.json`，发布流水线编译成签名清单并
   对算子做 AST import 扫描（import 了却没声明即构建失败）；装算子库只查表，缺条目报"需更新到 seq N"。
7. **本机预装**：`assets plan` 看缺口、`assets install` 装库，都是库 owner 在目标机上的本机动作；运行期永不
   下载，缺资产即 `needs_assets` + 精确清单 + 可复制命令；网络会话与本地会话能力一致（D48），能否装库只取决于该账户的文件权限；本地索引 `asset-index/1` 写
   `root/`，应用自身依赖发行前打包、安装即用。
8. **链接不审逃逸**：删除 `asset_link_escape` 与 realpath 限制——能读到说明本来就有权限，OS 权限即边界；
   保留物化时的 sha256 校验（`asset_link_invalid`）与"解除链接不删宿主文件"。
9. **回收三档**：硬性保存（清单/floor/keyring/lock/回执/pinned 引用）永不自动清；generations、staging、trash、
   超期 `.part` 随时可清；blobs 只在配额压力且零引用时按 LRU 清。清理前查 lease/pinned/运行中胶囊。

**落点。** DESIGN §2.9 整节重写（根与初始化、归属与权限、两种连接方式、清单与来源、预装与只读、环境模型、
链接与跨盘、配额与回收）；§2.2 加"资产库不在安装根内"；§2.11 路由与能力；§4 加发布期闭合条；§2.15 更新 D1。
代码：`operon/assets/store.py`（根只从 `root/installation.json` 解析，不接受路径参数）、
`operon/assets/manifest.py`、`operon/control_api.py`
（assets 只读路由与能力注册表守卫）、发布流水线的 import 扫描器。

**影响 / 重签。** 新增 2.6 第 8 句：`ASSET-MANIFEST-v1.md` §3 删除 `asset_link_escape` 与 realpath 逃逸审查
（保留 sha 校验与不删宿主文件），§1 的库位置措辞改为"由初始化安装根时显式指定（无默认值）"。其余条款是应用侧
实现，不改冻结协议。

### 24. D47 远程安装与升级：本机作源，SSH 推送，只装一棵最新的树

**矛盾。** §2.8 的远端只覆盖"把 capsule 送到远端执行"，没定义"在远端装一棵树"；§2.9 的资产库模型又要求
目标机自己联网预装。用户决定：远程安装与升级都由本机资产推送完成，远端不承担下载。

**证据。** `operon/remote/client.py` 已有固定 host key 的 SFTP 与命令执行（`operon/remote/`，5.x 现状）；`version_key()` 是 D41 选
`current` 用的版本比较；安装器侧已有整树 payload、`SHA256SUMS` 与签名。全部是应用侧，无冻结协议改动。

**裁决。**

1. **通道只有 SSH**：复用 `operon/remote/client.py` 与 `operon/remote/transfers.py`，不新增网络协议；HTTP 与 MCP over HTTP 的读写能力与 CLI 一致（D48 取代旧“只读”口径）。
2. **本机是唯一的源，但只推树**：解析上游 URL 的是本机，远端不解析清单。材料 = 整树 payload（`SHA256SUMS` +
   签名）；**资产库不推送、不复制、不同步**——那是每台机器自己的库（D46），由目标机 `assets install` 装。
3. **一次一棵、可装多棵**：每条命令装一棵；不带 `--tree-version` 时在本机可推送的树里用
   `version_key()` 取最高（与 D41 elect 同一个函数）。`current` 永远按 elect 取已装最高版本，
   装旧树不抢 `current`；可重复执行装多棵，命令之间互不并行。
4. **安装流程**：probe（版本、OS/架构、Python、磁盘、路径可写）→ plan（命令、文件、sha256、体积）→ 传输
   （断点续传 `.part`）→ 校验 → 解到 `versions/<name>.staging` → 原子 rename → 登记注册表 → 按 D41 选
   `current` → `remote selfcheck`。失败不留半棵树，不动现有树。
5. **升级 = 同一条路径**：比较本机最高版本与远端已装版本；落后则推、相等 no-op、本机更低 → `remote_source_older`
   （`--allow-downgrade` 只留给测试）。旧树保留、retire 不删，回退 = 切 `current`。
6. **两个路径都由人给**：`--root` 与 `--assets-root` 必须显式；资产库按 D46 在初始化时确定。远端库的写入只在
   目标机上发生（`assets install` / `remote assets install`），推送流程不碰库。
7. **幂等与租约**：同一远端目标单租约；重复调用返回 in-progress；bundle 内容寻址，重传可跳过已校验块。
8. **凭据与审计**：只用 ssh-agent 或密钥文件，不存私钥或密码；host key 固定；本机记命令审计，远端日志落
   `root/logs/`。
9. **远程只做树级、不做卸载**：`remote install-tree`、`remote remove-tree`（前置检查与本地 `tree remove`
   相同：运行中的胶囊/租约拒绝 `tree_busy`；删 `current` 后按 elect 改选）与 `remote upgrade` 与本地同义；
   **不提供卸载**（删整个安装根），卸载只在目标机本地做（D42）。

**落点。** DESIGN §2.8 新增「SSH 传输面」、§2.9.5 补跨机一条、§2.11 能力注册表加 `ssh` 键（该能力在远程 SSH 目标上是否可用）与
`remote install|upgrade|install-tree|remove-tree|status|selfcheck` 子命令。代码：复用 `operon/remote/client.py`、`operon/remote/transfers.py`，在 `operon/remote/` 新增 probe/plan/install 模块，`operon/cli.py` 加 `remote …` 子命令与
`operon/capabilities/index.json` 条目。

**影响 / 重签。** 不重签：`REMOTE_PROTOCOL` 不变（远端执行仍走它），`ASSET-MANIFEST` 不变（bundle 只是打包
已有条目）。新增能力只走 CLI/本地量面与 SSH，不进 HTTP 路由表。


### 25. D48 权限模型：只认文件权限，不设管理员与第二套认证

**矛盾。** 设计一度分成"读人人有、写删要本机/SSH、网络只读"三档，并引出本地管理 IPC、对端校验、管理员
身份一整套机制。用户裁决：不要这一层——**能操作文件就是管理者**，全部开放，复杂度留给后续扩展。

**证据。** 用户 2026-12-10 明确："不要管这些权限不权限的了，全部开放得了，只要你有权限操作文件一律视为
管理者。后续扩展再说吧。" 而 §2.9.2 已规定库目录 0700 归应用账户，OS 账户本身就是边界。

**裁决。** 6.0.0 的执行进程与管理员同账户（L1），因此它在账户层就是管理者；把执行器降权到独立账户、
对 `root/` 只读属 L2（DESIGN §2.13；边界见 §2.7「信任边界」与 §2.16 A20）。多租户远端必须等 L2。
1. **只有一层权限：文件权限。** 库目录归应用账户独占；以该账户运行的进程（终端 CLI、MCP stdio、应用自身、
   SSH 会话）读、写、删相同。不设"管理员/只读访客"角色。
2. **不设第二套认证。** 没有 token、密钥、邀请码、uid 白名单、IPC 对端校验，也不做 `admin_*` 判别。
3. **网络客户端不做区别对待。** HTTP、MCP over HTTP 调用的就是应用进程，能力等于应用账户的文件权限，资产写
   路由照常开放（取消"路由表里没有资产写"）。默认只监听回环；是否对外由部署决定，当前不加鉴权层——需要时在
   HTTP 层加，属于后续扩展。
4. **单写者只是正确性约束。** 写操作在应用进程内串行（配额、租约、journal、回收同一队列），不是权限模型；
   CLI、MCP、桌面壳都走同一 HTTP API，不引入本地 IPC 旁路。
5. **保留的正确性约束不变**：写命令只认登记的库（不接受路径参数）；内容寻址只读落盘；quota/inode 预检。
6. **审计照旧**：写操作记账户 + pid + 命令摘要到 `root/logs/`，用于事后追溯，不用于准入。

**落点。** DESIGN §2.9.2（改为"只有文件权限"）、§2.9.3（能力只由能否操作文件决定）、§2.8 连接方式总表
（HTTP/MCP 为全能力）、§2.11（去掉 `http` 绑定必须为空的约束）；删除草拟的 `run/admin.sock`、
`operon-admin-ipc/1` 与 `operon/admin_ipc.py`。代码：资产写路由按能力注册表直接暴露，`mcp_http_parity.md`
保持"同一 HTTP 通道"的表述。

**影响 / 重签。** 不重签；不新增 wire 协议；删掉的是本地通道设想，不涉及冻结文本。后续若要受限访客，在 HTTP
层加鉴权即可，不影响本裁决。

### 26. D49 池改为派发网关：owner 不选树，胶囊经网关落到共享工作区

**矛盾。** §2.8 把 pool 写成"准入服务"（校验 capsule、安排下载与解压、分配槽），§2.6 又让 owner
自己选 `tree_fp` 并直连该树投递胶囊。两段合起来读不出"胶囊从哪里进服务器"：owner 得先知道树、
再连树、再传字节；而池只发租约不接数据。远端真正暴露的入口于是成了每棵树各自的 endpoint，
安装根没有单一入口，扩容/重启/换树都要 owner 配合。

**裁决。**

1. **池是安装根唯一的远端入口，且是数据面网关（不是控制面发票据）。** owner 只连
   `<服务器>/pool`；胶囊字节经网关转发，owner 不直连任何树传胶囊。tree endpoint 只接受"开始执行"。
2. **owner 不选树。** `POST pool/dispatch` 携带 capsule 摘要与 `required_*`（§2.5 的四个数组），
   网关按 §2.6 选树；候选不足直接 409，不静默降级。
3. **网关按需唤起已装的树**（`start` 并等 endpoint 就绪，超时回滚登记），但**不装树、不改树、
   不代管安装、不执行任务**。没装树时 dispatch 返回 `no_matching_tree` 并提示 SSH 安装（D47）。
4. **胶囊在同一安装根里只落一份**：网关校验 `archive_sha256` 后解压进共享
   `workspace/capsules/<capsule_id>/`，不缓存字节、不复制第二份；网关崩溃后 `staging` 按 `archive_key` 与 `expires_at` 清理；执行侧 `lease.json` 按 §2.7 的 epoch/fence
   接管。两者不是同一个对象：网关侧叫 reservation，树侧才叫 execution lease（`lease.json`）。
5. **传输沿用 `ADAPTIVE-TRANSFER-v1`**：`pool/transfer/<id>` 的预留 token、分段、每段 sha256、
   `transfer_plan_invalid` 语义不变，只把目的地从"树"改成"网关"。
6. **回执仍在执行树上**（`root/history/<tree_fp>/<run_id>/`），owner 可经 `GET pool/receipts/<dispatch_id>`
   代拉；owner 不直连树（D25 的回执读权限仅保留给同主机网关的受信只读例外）。
7. **同树自执行绕开网关**（进程内直连，D44）；网关只在跨树/跨机时出现。
8. **readiness 是网关给的快照，判断在 owner。** 发起前 `GET pool/readiness`（带 capsule 的
   `required_*`）：根级（环境锁、资源、资产——同一安装根下所有树共用）算一次，树级只差槽表
   （`versions/<name>/slots/`），并同时回每树 `compute_score`（供人/UI 判断可行性；**选树权在网关**，owner 不指定树）。
   owner 全绿才 `dispatch`，否则 UI 提示缺什么并给准备入口。
   `dispatch` 仍按实测再校验一遍（快照可能过期），409 只是兜底，不是唯一反馈。
   **静态总量可入档**：树记录带 `capacity:{cpu_cores,mem_mb,gpu_count,parallel}`（start 时采样一次），供 stopped 树初选；`free_*`/headroom 等动态余量一律不入档。

**落点。** `operon/pool_gateway.py`（新建：`dispatch`、`transfer`、`wake`、`staging`、`receipts`，state 含
`warm`/`staging`/`reservations`）、`operon/control_api.py`（`/api/v1/pool/dispatch|transfer/<id>|status|receipts/<dispatch_id>`）、
`operon/remote/transfers.py`（目的地改成网关）、`operon/cli.py`（`pool dispatch|status|receipts`）、
`desktop/OperonStudio`（"运行"只填服务器地址，不再选树）。

**影响/重签。** 冻结文本的 `REMOTE_PROTOCOL` 入口与握手（2.5 冻结行为规范 §6、
`REMOTE-CAPSULE-v1.md`）从"owner→树"改为"owner→池→树"；`CAPSULE-MANIFEST-V1` 的
`archive_sha256` 语义不变。列入 §14 第 9 句。审计 P1-3 的"回执未接线"仍需在网关代拉路径上再验一次。

> **历史冲突提示。** 本节第一次落地时误把网关写成了"控制面"（池发 `admit_token`、owner 仍直连树传胶囊），
> 与本节第 1 条冲突；以本节为准，控制面表述作废。

### 27. D50 资产安装清单：先发布清单，再预置库

**矛盾。** §2.9.5 要求库 owner 在目标机上提前装好，但"要装哪些"只存在于 capsule 或 lock 里；远端在胶囊
到达前既不知道清单版本与条目集合，也无法回报缺口，预置只能人肉对 lock。

**裁决。** 新增 `asset-plan/1`（`plans/<plan_id>.json`）：由已签名清单 + lock，或胶囊 manifest 的
`required_dependencies`/`required_resources` 派生（`capsule.accept` 的 `required_assets[]` 不进入 plan）。
条目只存引用与选择器（id/version/kind/platform/sha256/size/unpack 与 `manifest.key_id`/`seq`），**不复制
urls**；`plan_id = sha256(JCS(文档去掉 plan_id 与 created_at))`。`assets plan build|publish|list|show|remove|prepare|verify-catalog`
本地（写命令以 `--store` 指定库根）；`remote assets plan publish` 与目标端 `assets plan import` 随 M5。
prepare 从签名清单重新解析地址并逐条断言；状态 `plan_ready|plan_missing|plan_entry_mismatch|plan_stale`（`floor.json` 判定待 A19），缺失与过期归入
冻结语义 `needs_assets`。不新增 CF 编号（§18 约束）：验收复用 CF-2（签名）、CF-8（污染）、CF-18（计划新鲜度）。
协议字节不变；plan 是管理面元数据，属 D47 的显式例外；落盘走库根 `flock` 单写者。

理由：把"要什么"从运行期胶囊提前抽出来，远端才能在 owner 到来前预置并回报缺口；地址与校验值留在清单里，
plan 只引用不复制，信任边界不变。前置（当前无代码）：`installation.json.assets_root` 记录与读取器、
`store.json` 认库、store 锁，随 M1c 一起补（§5.3 缺口 6）。
## 第三部分 冻结协议（5 份）与 2.5 行为规范

### 3.1 清单 CAPSULE-MANIFEST-v1


Status: frozen at 2.5 (owner sign-off 2026-12-10, D6). Normative language: MUST / MUST NOT / SHOULD.
Scope: capsule identity, path grammar, canonical encoding and verification expectations.
No implementation may start until this spec, RECEIPT-STATE-v1, SLOT-ABI-v1,
REMOTE-CAPSULE-v1 and ASSET-MANIFEST-v1 are signed (design doc section 22).

#### 1. Two trees

A capsule has exactly two trees.

- **Plan tree (immutable).** Everything the step runtime needs: `manifest.json`,
  `graph.json`, `inputs/**`, `operators/**`, `environment.lock.json`, `params/**`.
  Steps MUST NOT write here. The SDK is not part of the plan tree: it is slot-owned
  (SLOT-ABI-v1 section 1) and the manifest records only its required digest.
- **Run tree (mutable).** `runs/**` (step outputs, step memory), `tmp/**`.
- **Control area (not content).** `.operon/control.json`, `.operon/locks/**`. A capsule
  MUST NOT contain a receipt area; signed receipts and their anchor live in the executing
  tree's `data/history/runs/<run_id>/` (RECEIPT-STATE-v1 §1).

#### 2. Digests (exactly five, with precedence)

| Name | Computed over | Stored where | Authority |
| --- | --- | --- | --- |
| `plan_sha256` | plan tree, CAPSULE-PATH-v1 rules | outside capsule | identity |
| `content_sha256` | plan tree, recomputed at observation time | identity record | observation |
| `archive_sha256` | tar.gz bytes on disk | identity record, transfer | transport only |
| `tree_sha256` | plan + run tree (checkpoints) | receipt/anchor | progress |
| `step_sha256` | one step's declared outputs | receipt | resume |

`capsule_id` MUST be the string `sbx1_` followed by `plan_sha256` (lowercase hex); it is derived, never stored.

`manifest.json` MUST NOT contain `capsule_id`, `plan_sha256`, `content_sha256`,
`archive_sha256` or any digest of itself. Identity is derived, never self-declared; the
identity record (section 3), owned by the creating application, holds the expected values.

#### 3. Identity record (expected values live outside the capsule)

The application writes `<workspace>/.studio/capsules/<capsule_id>/identity.json`
(atomically) at build or import time:

```
{schema:"capsule-identity/1", capsule_id, plan_sha256, archive_sha256, size,
 created_at, created_by, trust:"built-local"|"imported"|"returned", slot_abi}
```

Verification compares a recomputed `plan_sha256` with this record. `.sha/` directories are
abolished: no expected value may be stored inside the capsule.

#### 4. Verification points (fail closed)

1. Before the capsule is opened for execution.
2. Before each step executes: recompute the plan digest of that step's operator slice,
   `params/<step>` and `inputs/<step>`; mismatch -> `capsule_identity_mismatch`.
3. After `import_capsule` / `capsule.return`: recompute; a `returned` capsule whose plan
   digest differs from the sender's recorded value MUST be rejected
   (`capsule_content_violation`), never "accepted with a warning".

Trust levels are honest: `built-local` is the only level that can be trusted without
external authentication. `returned` is untrusted input; `imported` requires explicit user
confirmation and is recorded as such.

#### 5. CAPSULE-PATH-v1 (path grammar)

Every entry name MUST satisfy all of:

- UTF-8, NFC normalised, no NUL, no backslash, no drive prefix, no leading `/`;
- components not `.` or `..`; no empty component; at most 240 bytes per component and
  1200 bytes total;
- no name that is reserved on Windows (`CON`, `PRN`, `AUX`, `NUL`, `COM1..9`, `LPT1..9`)
  with or without extension, no trailing dot or space, no `:` in any component;
- no entry whose NFC-casefolded path collides with another entry (checked on all entry
  kinds, including on Windows where the filesystem is case-insensitive);
- regular files and directories only. Symlinks, junctions, hard links, devices, sockets,
  sparse files and alternate data streams are rejected (`capsule_path_rejected`);
- file modes normalised to 0644, or 0755 when the entry is declared executable in the
  manifest; setuid/setgid/sticky bits are ignored and MUST NOT be materialised.

#### 6. Canonical encoding

Manifests and identity records use RFC 8785 JCS. Duplicate keys are an error
(`manifest_duplicate_key`). Digests are SHA-256 lowercase hex.

The plan digest is:

```
H( "CAPSULE-MANIFEST-v1\n" ||
   concat( for entry in entries sorted by path bytes:
             path || "\0" || type || "\0" || mode || "\0" || sha256(content) || "\n" ) )
```

where `type` is `f` or `d`, mode is `0644`/`0755`/`0755d`, directories carry the digest of
their child listing entry (`d:<count>`), and the sort is byte-wise on the NFC-encoded path.

#### 7. manifest.json (no digests of itself)

```
{schema:"capsule-manifest/1", capsule:{created_by, created_at, tool_version},
 graph_sha256, steps:[{step_id, operator, operator_sha256, params_sha256,
 inputs_sha256, effects:"pure"|"idempotent"|"external"}],
 slots:[{slot_abi, min_slot_version, platform}], sdk:{required_sdk_sha256},
 environment_lock_sha256,
 required_slots:[{slot_abi, min_slot_version, platform}],
 required_dependencies:["<dependency id>"], required_resources:["<resource id>"]}
```

`effects` is declared by the operator catalogue and copied here at build time; the receipt
machine (RECEIPT-STATE-v1) uses it. `required_sdk_sha256` is a requirement, not a shipped
tree: the receiver must present a slot whose `sdk/` tree hash equals it, otherwise
`needs_slot`. `required_slots`, `required_dependencies` and `required_resources` are the
capsule's declared requirements (D22): build derives them from the slots argument and
`environment.lock.json`; admission validates them at submission time and rejects with
`needs_slot` / `dependency_not_available` / `resource_unavailable`. They are declarations,
not evidence of the executor's installation: sandbox init never validates them.

#### 8. Test vectors (required in `tests/fixtures/protocols/`)

- V1: empty manifest + one 0644 file -> stable digest on Windows and Linux.
- V2: two entries `A.txt` / `a.txt` -> `capsule_path_rejected` on every platform.
- V3: macOS-created NFD name -> normalised then accepted, digest equal to NFC-built twin.
- V4: PAX long name with `..` -> `capsule_path_rejected`.
- V5: modified operator, unchanged `.sha`-less capsule -> `capsule_identity_mismatch`.

### 3.2 回执 RECEIPT-STATE-v1


Status: frozen at 2.5 (owner sign-off 2026-12-10, D19/D20). Companion to CAPSULE-MANIFEST-v1.

#### 1. Files

- `<executor tree>/data/history/runs/<run_id>/events.log` — append-only JSONL, written
  only by the executing tree, and **readable only by the executing tree**. The owner never
  polls this file through the executor's HTTP surface; it never receives an unsolicited
  manager (REMOTE-CAPSULE-v1 §10).
- `<fixed-root>/workspace/sandboxes/<id>/.operon/control.json` — written by the owning application
  only: `{cancel_requested, epoch, reason, updated_at}`. Replaced atomically.
- `<executor tree>/data/history/runs/<run_id>/anchor.json` `{capsule_id, epoch, head_seq,
  head_sha256, holder, updated_at}`. The sandbox keeps only `control.json`. The
  capsule's `identity.json` record lives under
  `<fixed-root>/workspace/.studio/capsules/<capsule_id>/` (CAPSULE-MANIFEST-v1); it is
  not part of the receipt directory. Executor public keys live in
  `<fixed-root>/trees.json`.

#### 2. Line schema

```
{v:1, seq, ts, epoch, origin, executor, node_id, executed_by, holder, step_id, attempt,
 state, input_sha256, output_sha256, tree_sha256, effect, prev_sha256, sha256, signature}
```

`sha256 = SHA256(JCS({v,seq,ts,epoch,origin,executor,node_id,executed_by,holder,step_id,
attempt,state,input_sha256,output_sha256,tree_sha256,effect,prev_sha256}) || prev_sha256)`.
`signature = base64(Ed25519(executor_private_key, JCS(the same line minus signature)))`;
the key pair is generated at tree install and the public key is published in `trees.json`
under the executor's `tree_fp`. `seq` starts at 1 and is contiguous; the first
`prev_sha256` is 64 zeros. Missing digests are the empty string.

`origin` is the owner `tree_fp` that submitted the sandbox; `executor` is the tree that
executed it; `node_id` is the compute node chosen by the executor (empty for the
whole-machine path). `executed_by` names the app release and slot build that produced the
step result (the executor tree's own release/slot, never the owner's); it is required on
`run_started` and on every terminal step line. `holder` is the executor tree's runtime id
for the owning process.

Reader rule (normative): the receipt file is read only by its `executor` tree. An owner
tree consumes the executor's signed stream instead: it verifies `signature` against the
executor's key in `trees.json`, keeps only lines whose `origin` equals its own `tree_fp`,
and ignores other lines. A missing or invalid signature is `receipt_signature_invalid`; an
executor absent from `trees.json` is `receipt_unknown_executor`; an owner that tries to
open the file is `receipt_reader_not_executor`.

#### 3. State table

Step states (each line carries `step_id`):

| State | Writer | Legal predecessors | Terminal |
| --- | --- | --- | --- |
| `dispatched` | holder | none | no |
| `started` | holder | dispatched | no |
| `effect_begin` | holder | started | no |
| `effect_committed` | holder | effect_begin | no |
| `succeeded` | holder | started, effect_committed | yes |
| `failed` | holder | started, effect_begin, effect_committed | yes |
| `cancelled` | holder | dispatched, started | yes |
| `interrupted` | holder | started, effect_begin | yes |
| `recovery_required` | holder | effect_begin without committed | yes |
| `superseded` | application | any non-terminal | yes |

##### 3.1 Run-level events

Run-level lines carry `step_id: null` and never mix with step states in one line:

| State | Writer | Meaning |
| --- | --- | --- |
| `run_started` | holder | first line; carries `executed_by`, `epoch`, and the capsule `plan_sha256` in `input_sha256` |
| `run_completed` | holder | after the last step succeeded; carries the final `tree_sha256` |
| `run_failed` | holder | terminal failure; `effect` records the failing step id |
| `run_cancelled` | holder | honours `cancel_requested` at a safe point |
| `run_superseded` | application | written instead of `run_cancelled` when the holder is gone |

A run line is terminal for the whole run and MUST NOT be followed by step lines. Resume
ignores run-level lines except `run_completed` and `run_failed`, which end the run.

A step with `effects:"external"` that reaches `interrupted`/`recovery_required` MUST NOT be
re-executed automatically: resume returns `resume_unsafe_effect` and requires explicit
`retry|abandon|inspect`.

#### 4. Writer discipline

- Open `events.log` with `O_APPEND`; each append is one `write()` of one complete line,
  then `fsync(file)`; after a batch, `fsync(dir)`.
- Before appending, the holder MUST perform the epoch CAS: re-read `anchor.json`; if
  `epoch != my_epoch` or `head_seq != last_seq` -> `receipt_epoch_conflict`, abort.
- The executor advances `anchor.json` after it appends and fsyncs a line. The anchor is the
  truncation detector for the file and is maintained by the executor only. The owner keeps
  its own history state from the verified stream; it never writes this anchor.
- The executor signs a line only after its `prev_sha256` and `sha256` are fixed; a line
  written without a valid signature is invalid regardless of its position.
- A reader ignores a trailing partial line; if `anchor.head_seq >` last parsed `seq`, the
  receipt is `receipt_truncated` and resume MUST use the anchor head only.

#### 4.1 Transport to the owner

The owner issues `GET /api/v1/receipts/{run_id}?since_seq=<n>` and the executor answers
`receipt_delta{origin, executor, node_id, from_seq, to_seq, events[]}` (only this sandbox's lines) from
n+1; the executor never pushes and never calls back; there is no slot-state stream. The same delta is the only occupancy signal; there is no separate `slot_state` message. `events[]` contains the same signed lines
the executor stored. The owner applies a delta only if the executor's signature verifies and
`origin` equals its own `tree_fp`; it records the acknowledged `to_seq` as its history
cursor. A reconnect resumes at the owner's cursor; the executor replays from its own store.
The owner's run history records `sandbox_id`, `origin`, `executor`, `node_id`, started/ended
times, final state and the last acknowledged `seq`.

#### 5. Lease and fencing

Leases are issued by the executor application, never by the holder process:
`{capsule_id, epoch, holder_id, executor_tree_fp, issued_at, ttl_seconds, control_epoch}`
persisted in the executor tree's run history (`lease.json` next to `events.log`). A lease is per sandbox,
not per machine: different trees run different sandboxes concurrently. Takeover increments
`epoch` (atomic replace under a lock file) and is only legal for an `interrupted` lease
whose holder is gone. Every line carries the epoch; readers MUST reject any line whose
epoch is lower than the anchor's epoch (`receipt_stale_epoch`). A restarted copy of the
capsule therefore cannot append: its epoch is stale when a takeover happened, and its
`head_seq` check fails when it did not.

`cancel_requested` is honoured by the holder at safe points: between steps and before
`succeeded`, never mid-write. `cancelled` is written by the holder; if the holder is gone,
the application writes `superseded` instead.

#### 6. Resume algorithm (normative)

1. Load anchor; if absent and the capsule came from another domain: `receipt_unauthenticated`.
2. Take the longest prefix of lines that is contiguous, hash-chained and epoch-valid, and
   whose `seq <= anchor.head_seq`.
3. For each step in graph order: if the prefix ends in a terminal `succeeded` whose
   `output_sha256` matches a recomputation of the declared outputs -> skip; else execute.
4. Recompute `tree_sha256` at every checkpoint and compare with the anchor head.
5. Never re-run an `external` step whose last state is `effect_begin` without
   `effect_committed` unless the caller passed an explicit `retry_unsafe=true`.

#### 7. Errors

`receipt_unauthenticated`, `receipt_truncated`, `receipt_epoch_conflict`,
`receipt_stale_epoch`, `receipt_signature_invalid`, `receipt_unknown_executor`,
`receipt_origin_mismatch`, `resume_unsafe_effect`, `lease_expired`,
`state_transition_invalid`.

#### 8. Tests

CF-14 (forged receipt; also a valid line signed by a different executor key),
CF-15 (kill between effect_begin/committed), CF-16 (two writers, one stale epoch),
CF-17 (process restart during a step: `dispatched` without `started` resumes; `started`
without effect never resumes an `external` step), CF-24 (executor-only readability: a tree
other than the executor cannot read `events.log`; the owner applies a signed
`receipt_delta`, filters `origin`, rejects a forged signature), plus torn-line and
fsync-order tests per platform.

### 3.3 槽 ABI SLOT-ABI-v1


Status: frozen at 2.5 (owner sign-off 2026-12-10, D6). Companion to CAPSULE-MANIFEST-v1.

#### 1. Two namespaces, never merged

- **`operon_slot`** — the slot runtime, shipped inside every slot
  (`versions/<ver>-<tree_fp>/slots/<slot_abi>/<slot_version>/`). It provides `Step`, `Base`,
  `Form`, `FileArtifact`, `Context`, `StepError`, `Reader`, encoders and the step
  request/result codec. It is frozen per `slot_abi`; it is not application source and MUST
  NOT import `src.web.*`, `operon.web`, or any HTTP/UI module.
- **`sdk/`** — the slot's operator-facing code slice: a frozen `operon_sdk/` plus the
  compatibility shims for the legacy import roots operators use (`src.core`,
  `src.core.forms`, `src.task.step.base`, `src.task.context`, `operon.*`). It ships with
  the slot and is trusted application code; capsules only declare
  `sdk.required_sdk_sha256` (see section 5).

The slot host process (`slot_main`) imports only `stdlib` + `operon_slot`. It spawns one
fresh interpreter per step (`step_worker`) whose `sys.path` is, in order:
`<slot>/operon_slot`, `<slot>/sdk`, `<environment>/Lib/site-packages`, `<environment>/lib/python3.11/site-packages`. Application `src/` and `operon/` MUST NOT appear on that path.

#### 2. Import allowlist

`step_worker` installs an import hook and records every top-level module imported after the
step starts. Allowed: stdlib, `operon_slot`, `operon_sdk`, modules resolvable inside
`<slot>/sdk`, and modules from the materialised environment. Any other absolute import
(including `operon.*` engine modules and `src.web.*`) fails the step with
`slot_abi_violation`. The audit result is one receipt line (`state:"failed"`,
`error_code:"slot_abi_violation"`).

#### 3. Step I/O (STEP-IO-v1)

Request (JSON, stdin or request file):

```
{schema:"step-io/1", step_id, attempt, epoch, operator, params_path,
 inputs:[{name, path, sha256}], output_dir, memory_in}
```

Result: `{schema:"step-io/1", status, outputs:[{name, path, sha256, media_type}],
memory_out, events:[{at, level, message}], error:{code,message,traceback}}`.

Both shapes are the frozen forms of `operon/env_worker.py` `request/result`; divergences
found in `operon/isolated_worker.py` are retired or wrapped, not merged silently.

#### 4. Filesystem exposure

- `manifest.json`, `graph.json`, `params/**`, `inputs/**`, `sdk/**`, `operators/**` are
  materialised read-only (0444/0555; Windows: read-only attribute + ACL deny-write for the
  slot user). Writes fail with `EACCES`; a check after the step records any hash change.
- `runs/<step_id>/` is the only writable tree; `tmp/` is per-step and purged on success.
- `memory.json` is untrusted data produced by a step: validated against a schema, never
  used as a resume oracle, never trusted to reconstruct decision state.

#### 5. SDK slice (decision D11, slot-owned)

The SDK is built once per application release by `scripts/build_sdk_slice.py`, which computes
the static closure of `library/seed/operators/**` and writes
`slots/<slot_abi>/<slot_version>/sdk/` plus `sdk/manifest.json`
(`{slot_abi, slot_version, sdk_version, sdk_tree_sha256, shim_roots, files{path,sha256}}`).
The slice ships inside the slot, never inside a capsule. A capsule records
`sdk.required_sdk_sha256`; the slot computes the tree hash of its own `sdk/` and refuses
a step with `needs_slot` unless it equals that value. Absent or unmatched requirements fail
with `needs_slot`, never with a silent fallback. The slice MUST pass
`python -I -c "import sdk_closure_check"` against a clean interpreter with no application
checkout, and MUST NOT contain `src/web`, `operon/web`, `operon/dependencies.py` or any
module that opens sockets/HTTP. A shipped operator whose imports fall outside the slice fails
the library release with `sdk_slice_incomplete`.

Rationale: operators today import `src.core.forms`, `src.task.context`,
`src.task.step.base`; the `operon_sdk` export list is insufficient (audit P0-01), so the slot
carries the curated slice and its shims, and library CI imports every operator against it
with no application `src/` on `sys.path`. Long-term replay never embeds SDK code in a capsule: a pinned capsule keeps the
`sdk_tree_sha256` of the slot build that produced it, and that slot build is retained with
the application release (section 1). A capsule whose slot build is gone is not resumable
and answers `needs_slot`; it is never silently re-run against a different SDK.

#### 6. Platform declarations

Each operator ships `platforms.json`; binaries under `operators/**` MUST be declared by
platform and sha256. A step whose declared platforms do not include the execution host fails
before materialisation with `unsupported_platform`.

#### 7. Tests

- The audit fixture: a clean venv + capsule runs every shipped operator (all 20) with no
  application checkout on `sys.path`.
- Import-audit: an operator that imports `src.web.service` fails with `slot_abi_violation`.
- Read-only: a step writing `params/` or `inputs/` fails; hash unchanged.
- Two-ABI: `env_worker` fixture and `isolated_worker` fixture produce the same STEP-IO-v1
  result for the same step.

### 3.4 远程胶囊 REMOTE-CAPSULE-v1


Status: frozen at 2.5 (owner sign-off 2026-12-10, D19/D20). Companion to CAPSULE-MANIFEST-v1, RECEIPT-STATE-v1, SLOT-ABI-v1 and ASSET-MANIFEST-v1.

#### 1. Transports (both channels already exist; no new HTTP endpoints)

- **Control channel** — short request/response over the existing framed RPC
  (`operon/remote/protocol.py`, `VERSION=1`), on its own connection so a multi-hour `run`
  cannot block cancellation (`remote/client.py` serial bridge is not used for control).
- **Data channel** — the existing `TransferStore` (`operon/remote/transfers.py`):
  `transfer_begin{sha256,size,max_bytes,expires_at}` -> `transfer_put(offset,bytes)` ->
  `transfer_store`. No 8 GiB single message; parts stay within the frame limit.

The capsule is an ordinary archive transferred as one or more resumable segments. Remote
`run` never receives a capsule through one JSON message.

#### 2. Handshake and accept token

`capsule.accept` request: `{protocol_major, capsule_schema, slot_abi, required_sdk_sha256,
app_version, capsule_id, plan_sha256, archive_sha256, size, entries, required_assets[],
executor_tree_fp, node_id, expires_at}`. `executor_tree_fp` selects the executing tree
explicitly (the receiver must be that tree); `node_id` selects a compute node on it or is
empty for the whole-machine path. The executor answers with its own tree identity,
`tree_fp`, `app_version`, `slot_abi`, `slot_version`, `sdk_sha256`, `env_score`,
`compute_score` and the node list it published in `trees.json`; the owner never supplies
slots or interpreters. The receiver must already hold a slot whose `sdk/` tree hash equals
`required_sdk_sha256`; otherwise it answers `needs_slot` and never imports SDK code from the
capsule.
The receiver answers with a single-use token:

```
{token_id, capsule_id, plan_sha256, archive_sha256, size, max_segments,
 chunk_plan, expires_at, session_binding}
```

`session_binding = HMAC-SHA256(session_key, token_id || plan_sha256 || size)`; it is visible
to the caller but only verifiable by the peer holding the session key, on the same
authenticated session, single-tenant trusted remote. Tokens are consumed when the last
segment is stored; a second use is `accept_token_invalid`.

Reservation: before the first segment the receiver reserves `size` bytes and the inode
estimate in its quota ledger (persisted, swept by expiry). Over-quota ->
`reservation_conflict`.

##### 2.1 Proxy execution and scores

A call is a proxy execution when the submitting application (the owner) is not the
executing tree. The owner fetches peer trees through the platform API (tree list with
`tree_fp`, `app_version`, `env_score`, `compute_score`, `nodes`) and submits
`capsule.accept` naming `executor_tree_fp` and optional `node_id`; the executor uses its
own slots, interpreter and asset store, never the owner's. When the owner does not name an
executor, it applies the order in design section 7.4 (highest `compute_score`, then
`env_score`, then most recent success).

`env_score` is `100 * ready/target` environments of that tree (0 when target is 0);
`compute_score` is the highest single-node headroom or the whole-machine headroom, 0–100,
computed from free CPU/memory/disk against the sandbox's declared needs. Scores are
published with the tree heartbeat and are advisory: the executor re-checks capacity
before accepting and answers `reservation_conflict` when the node is full.

Receipts produced by the executor carry `origin` = owner tree_fp, `executor` = executor
tree_fp, optional `node_id`, and the executor's signature; the owner filters by its own
`origin` and verifies the signature (RECEIPT-STATE-v1 section 2). The pool is an admission
service only: it validates capsules, schedules downloads/extraction through the executor,
allocates slots/queues, and serves status; it never executes tasks and its interpreter runs
management logic only.

#### 3. ADAPTIVE-TRANSFER-v1

1. Probe: `transfer_probe` returns a 1 MiB sample and the receiver's measured rate.
2. Plan: single stream when `size < 32 MiB`, measured rate < 4 MiB/s or RTT > 300 ms.
   Otherwise `segments = clamp(ceil(size / 64 MiB), 2, 8)` and
   `chunk = ceil(size / segments)`. The segment plan (including `segments`) is sealed in the accept token: the receiver
   allocates at most `max_segments` lanes and exactly `size` bytes. A plan that cannot
   satisfy both constraints is rejected before the first segment (`transfer_plan_invalid`),
   never by silently exceeding the frame limit.
3. During transfer, each open segment is sampled every 2 s. A segment below 30 % of the
   median rate for two consecutive samples, or with zero progress for 10 s, has its unread
   tail re-queued (`range` resume); the fastest idle lane picks it up. Lanes are closed when
   the remaining tail is smaller than 4 MiB.
4. Every segment is verified by sha256 at store time; the assembled archive by
   `archive_sha256`. A mismatch re-fetches only the failing segment.
5. Resume: the receiver persists a segment map; a resumed transfer reopens the missing
   ranges (`Range`/offset), never the whole archive.

Rationale and limits are documented from the NDM-style dynamic segmentation model:
2-4 lanes from slow start, more only when measured throughput is per-connection limited;
too many lanes lose to TCP slow start and per-IP throttling.

#### 4. Extraction (adapts the existing safe-extract rules)

The receiver extracts into `tmp/<token_id>/` and only then atomically renames. Required:

- `CAPSULE-PATH-v1` (CAPSULE-MANIFEST-v1 section 5): NFC, casefold-unique, no reparse
  points, no links/devices/ADS; reject duplicates and PAX overrides;
- dirfd-relative `openat(O_NOFOLLOW)`, one component at a time; never `tar.extractall`;
- limits: entries <= 200,000; uncompressed <= 4x declared size; ratio <= 100; per-file
  <= 1 GiB; total <= `max_bytes` from the reservation;
- verify the extracted plan digest equals `plan_sha256`; a mismatch deletes the quarantine
  directory and fails `capsule_identity_mismatch`.

#### 5. Return and content verification

The receiver recomputes and returns `{plan_sha256, content_sha256, tree_sha256,
receipt_events}` with the capsule. The sender MUST verify the returned plan digest equals
its original; a difference is `capsule_content_violation` and the capsule is quarantined
untrusted. A returned capsule is `trust:"returned"` and MUST NOT execute locally until the
user confirms and the plan digest matches the local identity record.

#### 6. Cancel

`capsule.cancel{capsule_id, holder_id, epoch}` on the control channel. The holder writes
`cancel_requested` at its next safe point between steps and answers `cancelled` with the
capsule. No answer within 2x TTL -> `holder_lost`; the sender increments epoch and may
reclaim; the returned capsule is then `recovery_required` for local resume.

#### 7. Asset entries required by the capsule

The capsule lists required asset ids only. The receiver resolves them from its own signed
`ASSET-MANIFEST-v1` entries; anything not in its manifest is `needs_assets` (never fetched
from a URL in the capsule). Hash of the sealed image is reported for the compatibility table
(matrix row `image sha`).

#### 8. Compatibility gate (replaces build_id equality)

`capsule.accept` checks slot_abi / capsule_schema / remote_protocol majors and required
assets. App version differences are accepted with a warning and recorded as `executed_by`;
a remote protocol minor mismatch is accepted only if the feature set is a superset, and the
negotiated set is returned and recorded.

#### 9. Errors

`accept_token_invalid`, `reservation_conflict`, `transfer_segment_mismatch`, `transfer_plan_invalid`,
`extraction_limit`, `capsule_path_rejected`, `capsule_identity_mismatch`,
`capsule_content_violation`, `needs_slot`, `needs_assets`,
`holder_lost`, `cancel_unsupported`.

#### 10. Owner/executor queries and receipt transport

`env_score_query{requirement:{platforms[], interpreters[], dependencies[], resources[]}}`
-> `env_score_answer{tree_fp, env_score, missing[], computed_at}`. The executor computes the
answer from its own asset store at query time; the owner never caches it and never treats a
stale answer as a capability.

`receipt_delta{origin, executor, node_id, from_seq, to_seq, events[]}` is pushed
by the executor after each acknowledged batch; there is no separate slot-state message. The
owner verifies `signature` on every
event, keeps only `origin == owner.tree_fp`, records `to_seq` as its history cursor and
never reads the executor's receipt file.

Errors: `env_score_unsupported` (the candidate cannot evaluate the requirement),
`receipt_reader_not_executor`, and the errors of section 9.

### 3.5 资产清单 ASSET-MANIFEST-v1


Status: frozen at 2.5 (owner sign-off 2026-12-10, D6). Companion to CAPSULE-MANIFEST-v1, RECEIPT-STATE-v1 and SLOT-ABI-v1.

#### 1. Naming (removes the collision with the compute pool)

The offline asset store is **not** called "pool" in code, wire or docs. Reserved names:

- asset store on disk: `Operon-assets/` next to `APP_ROOT` (recommended) or
  `%LOCALAPPDATA%\Operon\assets`;
- HTTP capability: `assets` (`/api/v1/assets/...`), MCP: `operon_assets_*`;
- compute scheduler keeps `/api/pool` and `operon_pool_*`.

#### 2. Signed manifest

```
{schema:"asset-manifest/1", key_id, seq, issued_at, expires_at, revoked_keys[],
 mirror_origin, entries:[entry]}
entry = {id, kind:"interpreter"|"dependency-set"|"resource", version,
         platform:"win-x64"|"linux-x64"|"darwin-arm64"|"any",
         size, sha256, urls:[{url, sha256, size}], unpack:"zip"|"tar.gz"|"none",
         requires:[asset-id], entry:"path", exec_bits:[paths], interpreter:{python:"3.11",
         abi_tag:"cp311", standalone:true, sha256}}
```

Rules: RFC 8785 JCS; duplicate keys rejected; `expires_at - issued_at <= 30 days`;
`seq` strictly increasing per key; manifest is immutable once published (a new seq).

Signature: Ed25519 over `ed25519-sign(JCS(envelope_without_signature))`; `key_id` names the
key. The application ships `assets/keys.json` (read-only, multi-key, rotation by `key_id`,
revocation by `revoked_keys`). Signing/verification adds one dependency to the runtime
(`cryptography`); the release gate CF-21 installs from the locked constraints and proves a
tampered manifest is rejected.

Anti-rollback: the installer keeps `assets/floor.json {seq,key_id}`; a manifest with
`seq < floor` is `manifest_stale`. Expired -> `manifest_expired`; unknown or revoked key ->
`manifest_key_unknown`. Mirror origins are allow-listed and pinned; a mirror may change host
but never bytes or signature.

#### 3. Link and mode model (normative)

A resource entry may be materialized as a link instead of a copy:

```
links = [{path, target_sha256, mode:"symlink"|"copy"}]
```

- `mode` defaults to `copy`; `link` is only valid for `kind:"resource"` and only when the
  manifest declares it.
- A `symlink` target MUST resolve (after realpath) inside the asset store root for the
  platform. Escape, relative `..`, or a target outside the root is `asset_link_escape`.
- At materialization every link is verified: target exists, `sha256(target) ==
  target_sha256`, and the resolved path is under the root; failure is
  `asset_link_invalid` and no partial tree is published.
- Unlinking removes only the store reference; the host file is never deleted.
- CF-11 covers link escape; `tests/fixtures/protocols/CF-11/` carries the escaping and
  valid cases.

#### 3. Entries

- **interpreter**: pinned standalone CPython build, `sha256` of the archive, no `uv` at
  execution time. Unpacked to `assets/interpreters/<id>/`; recorded in the environment lock
  as `interpreter_sha256`. `uv` may exist for development only; a runtime code path that
  invokes it is a CF-22 failure.
- **dependency-set**: a wheel/tree bundle with `wheels.json` (per-file sha), installed by
  the environment builder into a read-only layer; the lock records the bundle sha.
- **resource**: operator resources (`resources.json` entries), with mirror list and pinned
  sha; `resources/<id>/` materialised read-only.

#### 4. Read-only materialisation and hygiene

Materialised asset roots are read-only (POSIX `chmod -R a-w`; Windows read-only attribute
plus ACL deny-write for the running user). After extraction the loader scans for
`.pth`, `sitecustomize.py`, `usercustomize.py`, and any `*.pth` content outside the declared
`exec_bits`; a hit without a manifest declaration is fatal (`asset_untrusted_content`).
An environment layer used by a step is hashed before use and compared with the lock.

#### 5. Lifecycle and quota

Refcounts, not clocks: an asset is live while referenced by an environment lock, a running
lease, or a pinned capsule. GC only removes assets with zero references older than the
retention window, in that order; uninstall refuses to delete assets referenced by a running
lease (`asset_in_use`). Quotas: per asset-store byte cap and per-entry max size, with a
pre-download free-space check; ENOSPC mid-download leaves a resumable partial, never a
"valid" entry.

#### 6. Errors

`manifest_signature_invalid`, `manifest_stale`, `manifest_expired`, `manifest_key_unknown`,
`asset_sha_mismatch`, `asset_untrusted_content`, `asset_readonly`, `asset_in_use`,
`asset_quota_exceeded`, `asset_uv_forbidden`.

### 3.6 冻结行为规范（2.5 capsule contract）


Status: revision 2.5 (2026-12-10). Normative protocol companions live in
《本报告·第三部分》; the five specs are frozen as M0. Implementation of M1/M2/M2.5
may start after sign-off in section 22. The document is normative for behaviour; where it
and a protocol disagree, the protocol wins until this document is revised.

What changed in 2.4 (addresses audit-doc P0-1…P0-5 and audit-plan P0-01…P0-13): one plan
format (`manifest.json` + `graph.json`, `sandbox.json` is retired); one digest taxonomy
(five digests, section 7); asset store naming (`Operon-assets/`, `needs_assets`); one CF
set (CF-1…CF-22, section 17); transfer arithmetic restated with one adaptation rule
(section 13); capsule-carried SDK removed (D14 deleted); release scope split into 6.0.0
and 6.0.1 (D15); workspace relocation is an installer migration with rollback (D16).

Related: 历史交接材料 (sections 1, 6), 历史桌面测试规格,
历史胶囊测试规格, 代理工作规则.

#### 0. Scope

The application ("shell") ships the UI, HTTP, CLI and MCP entries, the library and asset
management, the sandbox receipt and the run slot. The operator library is a separate
product with its own releases. A capsule is pure data; a run slot executes it locally or
remotely and does not need the operator library installed.

Compatibility between any two parties is decided by three protocol majors only
(`SLOT_ABI`, `SANDBOX_SCHEMA`, `REMOTE_PROTOCOL`). Application version and operator-library
version never gate execution.

#### 0.1 Normative protocol companions

Five protocol specifications are normative and signed together with this document:

- `protocols/CAPSULE-MANIFEST-v1.md` — capsule identity, path grammar, canonical encoding, plan tree (sections 5–7).
- `protocols/RECEIPT-STATE-v1.md` — receipt line schema, states, lease, fencing, resume (sections 11–12).
- `protocols/SLOT-ABI-v1.md` — slot runtime, slot-owned SDK slice, step I/O (section 11).
- `protocols/REMOTE-CAPSULE-v1.md` — accept, reservation, adaptive transfer, return (section 13).
- `protocols/ASSET-MANIFEST-v1.md` — signed asset store (formerly called the pool), interpreters, dependency sets, resources (section 10).

#### 1. Terms

| Term | Meaning |
| --- | --- |
| Shell | This code: API entries, asset store, receipts, run slots. |
| Run slot | Trusted host component shipped inside an application version tree; materializes environments and executes steps. |
| Operator library | Independently released operator packages, sidecars and declarations. |
| Sandbox / capsule | Directory tree holding one graph's frozen inputs, parameters, operator sources, environment lock and outputs; a capsule is its portable archive. |
| Plan tree | Immutable capsule content: `manifest.json`, `graph.json`, `inputs/**`, `operators/**`, `environment.lock.json`, `params/**`. |
| Receipt | the executor tree's run history (`data/history/runs/<run_id>/events.log`): the only progress channel; the capsule keeps only `control.json`. |
| Environment lock | The exact interpreter, dependencies and resources for one step. |
| Asset store | Content-addressed store of interpreters, dependency sets and resources shared by capsules. |
| Trust domain | The set of parties allowed to exchange sandboxes. Default: one operator; multi-tenant requires L2 isolation (section 17). |

#### 2. Version vectors

| Vector | Plain meaning | Declared by | On mismatch |
| --- | --- | --- | --- |
| `APP_VERSION` | Version of the shell | Installer | Warning only |
| `SLOT_ABI` (major) | Plug shape: how operators are called, the `operon_sdk` symbol table, form/memory transfer, artifacts, errors, logging | Slot declares; capsule requires | Refuse: `needs_slot` |
| `SANDBOX_SCHEMA` (major) | Container format: `manifest.json`, `graph.json`, `environment.lock.json`, receipt `events.log` | Capsule writes; slot reads | Refuse: `schema_mismatch` |
| `REMOTE_PROTOCOL` (major) | Handshake, reservation, transfer, polling, cancel | Both ends | Refuse: `incompatible` |
| `SDK_VERSION` | Minor API version of `operon_sdk` | Slot-owned SDK slice | Diagnostic; its major is folded into `SLOT_ABI` |

**Slots are part of the application, never of the asset store.** One version tree may carry
several slot ABIs so old capsules keep running after an upgrade:

```
<APP_ROOT>/versions/<APP_VERSION>-<tree_fp>/slots/<slot_abi>/<slot_version>/
```

An installation bundles every ABI major it still supports, with the highest minor per
major. Within one major, slot changes are additive only; a capsule may pin a preferred
minor for reproducibility, and a missing pinned minor is an error.

All five protocol values live in one source (`operon/version.py`, present since M1, exposed through
`operon_version`). `scripts/check_version_consistency.py` covers five application places
today; it gains the five protocol values, the slot set and the N/N-1 compatibility matrix in
M1 (audit P1-07). `scripts/check_protocol_status.py` is the M1-0 gate for the freeze itself.

#### 3. Goals, non-goals, trust model

Goals: capsules are self-contained; any compatible slot can run them; the shell observes
progress only through receipts; local and remote share layout, receipt format and
transport; slots, libraries and the asset store version independently of the shell.

Non-goals: container-grade isolation in 6.0.0; replacing the operator-library release
process; retaining every run (retention is explicit and capped, section 10).

Trust model:

| ID | Asset | Trust | Threat | Primary control | Gate |
| --- | --- | --- | --- | --- | --- |
| T1 | Capsule contents | Untrusted | Malicious `operators/` executes host code | Pre-execution digest verification, import audit, slot runs capsule code only in the operator subprocess; L2 before untrusted tenants | M2/M5 |
| T2 | Asset artifacts and manifest | Semi-trusted | Proxy/mirror substitutes artifact or hash | Ed25519-signed manifest, embedded keyring, TLS, host allowlist, downgrade floor, revocation | M1 |
| T3 | Remote accept token | Secret | Leak/replay | 32-byte random token, TTL ≤ 10 min, single use, bound to capsule sha and byte length, constant-time compare, never logged | M5 |
| T4 | Archive extraction | Hostile bytes | Path traversal, symlink, device, bomb | Safe extractor, absolute-path and `..` rejection, no links, compressed and expanded limits | M2/M5 |
| T5 | Receipt | Integrity | Forged progress, split brain | Lease with fencing token and heartbeat, epoch CAS anchor, `prev_sha256` chain, optional signed header and local anchor | M3 |
| T6 | Disk/CPU | Shared | Exhaustion | Per-workspace and global quotas, low-water GC, ENOSPC precheck, bounded concurrency | M1 |
| T7 | Versions | Deployed state | Silent downgrade | Newer schema than shell refused, pinned trees never pruned | M2.5 |

#### 4. Local layout

```
<fixed root>/                      e.g. %LOCALAPPDATA%\Programs\Operon Studio
  versions/<APP_VERSION>-<tree_fp>/
    operon/ ...                    shell code of this tree
    slots/<slot_abi>/<slot_version>/   operon_slot/ + sdk/ + manifest.json
    interpreter/                   verifier-only Python owned by this tree
  current -> versions/<APP_VERSION>-<tree_fp>
  trees.json                       tree registry (authority for tree identity)
  installation.json                fixed-root identity: machine_id, install_uuid
  data/library/  data/environments/  data/logs/
  assets/                          shared content store (survives uninstall)
    interpreters/ dependency-sets/ resources/ index/ assets/floor.json assets/keys.json
  pool/                            admission service state (queues, slots, reservations)
  pool/logs/<task>.log             pool interpreter runtime log (visible to every tree)
  pool/state/<env>.json            environment install state/progress (visible to every tree)
  run/<tree_fp>.json               endpoint of a running tree (dynamic port)
  workspace/                       user data, never touched by install/upgrade/uninstall
    sandboxes/<sandbox_id>/
      runs/ tmp/                   (no receipts here: the executor tree owns them,
                                    under its data/history/runs/<run_id>/)
    .studio/
```

The fixed root is the shared data plane: every tree under one root shares `data/`,
`assets/`, `pool/`, `workspace/`, `trees.json` and the fixed-root identity. A machine may
host several fixed roots (one per user); roots never share state. A *tree* is one installed
application version: it carries its own shell code, slots, interpreter and MCP adapter and
never shares interpreters or MCP processes with another tree.

Tree directory names are `<APP_VERSION>-<tree_fp>`, with `tree_fp` the authoritative
identity (section 7.4); the directory name is only a human-readable index. Versions are
additive: install and upgrade add a tree and atomically switch `current`, and **no tree is
deleted by an upgrade**. A retired tree stays on disk, remains runnable and can be
re-activated by switching `current`; deletion happens only through an explicit
`tree forget --delete` (section 14). Different trees may be installed and **run concurrently**: each running tree holds its
own lease (`run/trees/<tree_fp>.lock`) and publishes its endpoint in `run/<tree_fp>.json`
(dynamic port); only the same tree started twice fails with `tree_instance_running`.
Install and upgrade never stop, touch or kill a running tree, and uninstall removes only
the tree that invoked it. A desktop shell, its MCP adapter and proxy execution run
inside one of those instances, one per tree.

##### 4.5 One application on every platform

The application tree is identical on every platform: the same `operon` package, the
same `/api/v1` HTTP surface, the same MCP server, the same fixed-root layout
(`versions/<APP_VERSION>-<tree_fp>/`, `data/`, `assets/`, `pool/`, `run/`,
`workspace/`) and the same protocol revisions. There is no "server build" and no
platform fork of the engine.

Platform differences are declared as tree capabilities, never as different code:

| Capability | Windows | Linux | macOS |
| --- | --- | --- | --- |
| `ui` | true (WebView2 shell + frontend) | false (headless; same HTTP/MCP) | false |
| `installer` | `OperonSetup.exe` | tar/zip tree + `operon setup` | tar/zip tree + `operon setup` |
| `service` | per-user launcher | systemd user unit (optional) | launchd (optional) |

A Linux tree is therefore the same application with `ui: false`: every operator,
sandbox, capsule, environment, receipt, proxy and pool behaviour is available; the
operator library ships unchanged. `operon mcp serve`, `operon tree`, `operon run`
and the HTTP API are the platform-neutral entry points. The desktop shell is a
consumer of the `ui` capability, not a separate product.

##### 4.6 The tree network

A fixed root is a **host**, not an application: it owns the shared data plane
(`data/`, `assets/`, `pool/`, `run/`, `workspace/`, `trees.json`). Every tree under
`versions/<APP_VERSION>-<tree_fp>/` is an **independent application** with its own code,
its own interpreter, its own slots, its own HTTP/MCP endpoint and its own lifecycle state
(`active` or `retired`). No tree loads another tree's modules or touches another tree's
receipt file; the shared root only carries data that must outlive one tree.

```
                       fixed root  (host, shared data plane)
   ┌──────────────────────────────────────────────────────────────┐
   │ trees.json   data/   assets/   pool/   run/<tree_fp>.json     │
   │ workspace/sandboxes/<sandbox_id>/  ← capsule lives here       │
   └───────▲──────────────────────▲───────────────────▲───────────┘
           │ run endpoint         │ run endpoint      │ pool state/logs
   ┌───────┴───────┐      ┌───────┴───────┐    ┌──────┴──────────┐
   │ tree A        │      │ tree B        │    │ pool service    │
   │ owner +       │◄────►│ executor /    │    │ admission only  │
   │ executor      │ HTTP │ proxy         │    │ (no tasks)      │
   │ ui:true       │      │ ui:false      │    └─────────────────┘
   └───────┬───────┘      └───────┬───────┘
           │  capsule transfer    │  remote peer (1:1 per owner)
           └──────────► remote fixed root / peer tree
```

**Tree-to-tree communication.** A tree that owns a submission (`origin = tree A`) may run
it locally or dispatch it to another tree (`executor = tree B`) — same fixed root, another
fixed root on the host, or a remote fixed root. The wire is the ordinary authenticated
`/api/v1` HTTP surface plus the REMOTE-CAPSULE protocol: capability/score queries, capsule
transfer, `execution.start`, cancel and resume, plus the owner-driven receipt poll
(`GET /api/v1/receipts/{run_id}?since_seq=`). No slot-state list is
writes its own `events.log`; the owner never reads that file. The owner receives signed
fetched receipt batches, verifies the executor's key and the chain, keeps only events whose
`origin` is its own and projects the merged stream into its run history; there is no
history. Every frame carries `origin`, `executor`, optional `node_id` and `signature`; the
only shared, read-only cross-tree data is the pool's environment state/logs and the
published endpoints in `run/`.

**Sandbox server relationship.** "Sandbox server" is not a second product: it is the HTTP
surface of an executing tree (`ui:false` on Linux is the same tree without the desktop
shell). The *sandbox* is a capsule directory under `workspace/sandboxes/<sandbox_id>/`;
the *server* is whichever tree the owner selected as executor. The executor supplies the
interpreter, the slot ABI, the operator slice and the per-sandbox lease; the pool never
executes a task. The owner may be its own executor (local run), another local tree, or a
remote peer — the protocol and the receipt semantics are identical in all three cases.

**Selection and lifetime.** The owner queries published capabilities; `environment_score`
is computed against the *sandbox's declared requirement* (the union of operator-dependency
and resource bytes) as installed-bytes/required-bytes, and `compute_score` is the momentary
headroom sample. Selection is a total order: highest `environment_score`, then highest
`compute_score`, then the most recent successful run; the owner itself is a candidate.
A lower-readiness executor is still eligible because its pool prepares exactly the missing
bytes (`missing_bytes`) — readiness is reported, not used as a hard gate. Trees are added by install, switched by `current`, and never deleted by
install/upgrade/uninstall; a retired tree keeps its endpoint out of `run/` but stays
runnable and re-activatable.

#### 5. Workspace and sandbox

The workspace is the user-visible working area and the home of `.studio/` (jobs,
submissions, workflows, configuration). A sandbox is not a hidden job directory: it is
`workspace/sandboxes/<sandbox_id>/`, freezing one graph's inputs, parameters, operator
slice and environment locks. The slot runs it; the capsule starts nothing. Deleting or
upgrading the application leaves existing sandboxes runnable.

#### 6. Capsule directory and plan format

```
sandboxes/<sandbox_id>/
  manifest.json          steps, digests, slot requirements, sdk requirement, lock digest
  graph.json             graph structure (nodes, edges, ports)
  environment.lock.json  interpreter + dependencies + resources for every step lock used
  operators/<pkg>/       operator sources and sidecars, one copy, platform-neutral
  params/<step>/
  inputs/<node>/         Reader inputs copied at build time + inputs.json
  runs/<NN>-<op>/        outputs/, result.json, memory.json
  tmp/
  .operon/               control.json only; progress/receipts live in the executor tree's history
  .operon/control.json   cancel_requested, epoch (written by the application only)
```

`manifest.json` is the only plan identity document (schema in CAPSULE-MANIFEST-v1 §7):

```
{schema:"capsule-manifest/1", capsule:{created_by, created_at, tool_version},
 graph_sha256:..., steps:[{step_id, operator, operator_sha256, params_sha256,
 inputs_sha256, effects:"pure"|"idempotent"|"external"}],
 slots:[{slot_abi, min_slot_version, platform}], sdk:{required_sdk_sha256},
 environment_lock_sha256}
```

`environment.lock.json` is the EnvironmentStore generation lock
materialized for every lock referenced by a step: `{lock_id, interpreter:{id, sha256,
python}, dependencies:[{name, version, wheel_sha256}], resources:[{id, sha256}],
platforms}`. There is no `sandbox.json` in 6.0.0; any document that still uses it is stale.

A capsule never stores an expected hash of itself and never contains a receipt area.
The `identity.json` record lives in `<workspace>/.studio/capsules/<capsule_id>/`;
the signed `events.log`, `anchor.json` and `lease.json` live in the executor tree's
`data/history/runs/<run_id>/` (CAPSULE-MANIFEST-v1 §1/§3, RECEIPT-STATE-v1 §1). The SDK is not capsule content: it ships inside the slot, and the
capsule declares the exact SDK build it requires (sections 7 and 11).

#### 7. Identity, receipt, lease and resume

Normative: `protocols/CAPSULE-MANIFEST-v1.md` (identity, five digests) and
`protocols/RECEIPT-STATE-v1.md` (line schema, states, lease, resume).

##### 7.1 Identity and the five digests

| Digest | Computed over | Stored where | Authority |
| --- | --- | --- | --- |
| `plan_sha256` | plan tree (section 6) with CAPSULE-PATH-v1 ordering | `identity.json` (outside capsule) | identity |
| `content_sha256` | plan tree, recomputed at observation time | `identity.json` | observation |
| `archive_sha256` | tar.gz bytes on disk | `identity.json`, transfer | transport only |
| `tree_sha256` | plan tree + run tree at checkpoints | receipt/anchor | progress |
| `step_sha256` | one step's declared outputs | receipt field `output_sha256` | resume |

`capsule_id` is `sbx1_` followed by `plan_sha256`. Identity is derived, never
self-declared; `manifest.json` contains no digest of itself. `identity.json`:
`{schema:"capsule-identity/1", capsule_id, plan_sha256, archive_sha256, size, created_at,
created_by, trust:"built-local"|"imported"|"returned", slot_abi}`; `trust` never becomes
`built-local` after import or return. The receipt's resume digest for a step is
`output_sha256 = step_sha256` of that step's declared outputs; there is no separate
per-step tree hash in 6.0.0.

Verification points (fail closed): before opening a capsule for execution; before every
step (recompute the plan digest of `operators/<pkg>`, `params/<step>/`, `inputs/<step>`,
including `environment.lock.json` content); after `import_capsule`/`capsule.return`.
Mismatch -> `capsule_identity_mismatch`; a returned capsule whose plan digest differs from
the sender's recorded value -> `capsule_content_violation`, quarantined untrusted. The
slot's `sdk/` tree hash must equal `manifest.sdk.required_sdk_sha256`; otherwise
`needs_slot` (never a silent fallback).

##### 7.2 Receipt, states, lease, fencing

Receipt: `<executor tree>/data/history/runs/<run_id>/events.log`, append-only,
one event per line, chained by `prev_sha256`; `control.json` carries `cancel_requested` and
the current `epoch`. It is executor-local state: **only the executing tree reads or writes
it**. The owner tree never mounts or reads this file, even when it shares the same fixed
root; it receives the executor's signed event stream (filtered by `sandbox_id`, section
7.4, REMOTE-CAPSULE-v1 §6). Every line records both identities: `origin` is the owner
`tree_fp` (the tree that submitted the sandbox) and `executor` is the executing tree's
`tree_fp`, with an optional `node_id` when a compute node is selected. Line schema, digest
formula and signature are RECEIPT-STATE-v1 §2; step states are RECEIPT-STATE-v1 §3
(`dispatched`, `started`, `effect_begin`, `effect_committed`, `succeeded`, `failed`,
`cancelled`, `interrupted`, `recovery_required`, `superseded`).

Every line is signed by the executor's tree key (Ed25519, generated at tree install time;
RECEIPT-STATE-v1 §2). The executor's network manager forwards `receipt_delta` messages with
new lines; the owner verifies each executor
signature against `trees.json`, accepts only lines whose `origin` equals its own `tree_fp`,
and applies them to its own history and anchors. An invalid signature is
`receipt_signature_invalid` and never advances state; a line for another origin is dropped.
The executor-local anchor is the truncation detector for the file; the owner-side anchor
advances only on the verified stream and cannot see unshipped bytes.

Run-level events are exactly RECEIPT-STATE-v1 §3: `run_started`, `run_completed`,
`run_failed`, `run_cancelled`, `run_superseded`, with `step_id:null` in the common line format.
`run_started` records `executed_by {app_version, slot_abi, slot_version, sdk_sha256}` (field
defined in RECEIPT-STATE-v1 §2). The owner advances `anchor.json` after acknowledging a line;
the anchor is the only truncation detector. The owner may consume the same receipt from any
of its processes, and the executor never reads another tree's receipts.

Lease and fencing: the executing tree holds the sandbox lease for the duration of the run;
no other tree may execute the same sandbox concurrently. `anchor.json` advances `epoch`
with an `(epoch, head_seq)` compare-and-set (it retains `head_sha256` for chain
verification), so a stale epoch cannot commit. Every line carries the epoch; readers reject
a line whose epoch is lower than the anchor's epoch (`receipt_stale_epoch`). A live holder
heartbeats; takeover freezes the old epoch, verifies the chain and marks the run
`interrupted`. At most one epoch is active at a time; the lease is per sandbox, not per
machine, so different trees run different sandboxes concurrently.

##### 7.3 Resume and cancel

Resume from the longest consistently verified prefix (contiguous, hash-chained,
epoch-valid, `seq <= anchor.head_seq`); steps after it are marked `unverified` and re-run,
never deleted, so a validated step is never repeated because a later one broke. A step with
`effects:"external"` interrupted between `effect_begin` and `effect.committed` requires an
explicit `retry_unsafe` decision (`resume_unsafe_effect`); it is never auto-replayed.
Cancellation: only the lease holder writes `cancelled`; a local cancel writes
`cancel_requested` and never `cancelled` when the holder is unreachable, and reconciles on
next contact. If the holder is gone, the application writes `superseded` instead.

##### 7.4 Trees, registry, scoring and proxy selection

**Probe and create.** The installer probes the fixed root before writing: it looks for
`trees.json`, `data/installation.json` and the locator, and treats only a root carrying one of
them as an existing root. A missing root is created with the default structure — `versions/`,
`current`, `trees.json` (`operon-trees/1`, empty `trees` map), `data/{library,slots,environments,resources,workspace,history}`,
`assets/`, `pool/`, `run/` — and the bundled default assets (operator-library seed, asset
manifests, interpreter manifests) are materialized from the payload into `assets/` before the
first tree starts. The same probe/create runs at service start, so a root whose `data/` was
removed is repaired instead of failing. The fixed root owns a machine identity and an install
identity:
`machine_id` is generated when the fixed root is created and survives reinstalls;
`install_uuid` is generated per tree install. The tree fingerprint is
`tree_fp = "tf-" + sha256("tree-v1\n" + machine_id + "\n" + install_uuid)[:32]`, stored in the tree's
`installation.json` and in `<fixed-root>/trees.json`. `tree_fp` is the only identity: there
is no separate machine fingerprint, application fingerprint or session fingerprint. Because
`install_uuid` is per install, two installs of the same version on the same machine are
distinct trees with distinct `tree_fp`s.

`trees.json` is the registry and the lookup authority:

```
{schema:"operon-trees/1", host_id, fixed_root, machine_id,
 trees:{<tree_fp>:{tree_fp, path, version, state, os, arch,
  compute:{free_cpu, free_mem_mb, gpu_count, disk_free_mb, max_parallel},
  node_ids:[], public_key_b64, exposed_port, updated_at, last_used_at}}}
```

`state` is `active`, `retired`, `revoked` or `unregistered`. Installation location, machine and path imply nothing: every tree is equivalent and runs the same application with the same state machine. **There are no capability flags at all.** Owning sandboxes, executing capsules, serving the pool and running the desktop shell are all the same application; whether a piece of code can run on a host is discovered by attempting it, and a platform that lacks it (a Linux host without a display, for example) produces an ordinary platform error at the call site — not a capability, not a different mode, and not a pre-declared flag. `platforms`, `interpreters`, `dependencies` and resource headroom remain environment facts reported on the heartbeat so `env_score` can answer questions; they do not gate code paths. Some Linux systems do have a UI and some Windows sessions do not: the tree's behaviour is the same, only the run result differs (D26).

`compute_score` is the only score: `100 * min(free_cpu/required_cpu, free_mem_mb/required_mem_mb, gpu_free/required_gpu, free_parallel/required_parallel)`, saturated to 0-100 and refreshed on every publish; it measures computing resources only. Dependencies, business resources and slots are **admission facts**, never scores: a tree that cannot satisfy the capsule's required_slots, required_dependencies or required_resources is not a candidate at all, so it cannot be ranked.

Submission: any tree may submit; the submitter names `executor_tree_fp` explicitly and optionally `node_id`. If it does not, it sends an `env_score_query` (REMOTE-CAPSULE-v1 §6) with the sandbox requirement to each reachable candidate, skips candidates that cannot satisfy it, then prefers the highest `compute_score` and the most recent successful run; the submitter itself is a valid candidate. "Owner" and "executor" below denote only the submitting and executing tree for one request; they are not product roles.

The pool (section 13.1) is an admission service only: it validates capsules, schedules
downloads and extraction *through the executor*, allocates slots/queues and answers status.
Pool state is written by one broker process per fixed root (D21, `operon/pool_broker.py`); trees call `/api/v1/pool/{status,query,admit}` and never write `pool/` directly.
It never executes tasks and its own interpreter runs only management logic.

##### 7.5 Packages, capsules and admission

**Package/provider.** A provider is a package of operators, readers and routes with a
unique name (`^[a-z0-9][a-z0-9._-]{1,63}$`, `operon/*` reserved) and a version independent
of that name (PEP 440, like a Python distribution: `numpy` 2.1 and 2.2 are different
versions of the same name). Installing a name+version adds an immutable entry under
`providers/<name>/<version>/`; several versions coexist, one version is selectable by a
capsule requirement, and operator ids are unique within `(provider, version)` and may be
repeated across providers. A capsule records `provider`, `operator` and the selected
`version` as provenance; the requirement is a non-empty PEP 440 version range (an exact
version is written `==x.y.z`), never an omitted version or an implicit latest.

**Route library (`.oproute`).** A route library is a package file with
`operon-route.json` (schema 1, `provider` required, no library version) and
`operators/<id>/operator.json` (id, `version`, `kind: route`, entry) plus each saved
route graph, parameters and documentation. Import flattens every route operator under its
provider; inside one provider `id + version` is unique (same id may have several
versions), and a conflict fails with the provider, operator id, version and source file.
Route operators are saved graphs, not provider wheels, and a workflow that references a
route operator records its `provider`, `operator` and `version` the same way a capsule
does. Each step of a route graph binds its provider/operator individually; there is no
route-level library field.

**Requirements.** Capsule build derives three declarations from operator definitions and
the environment lock: `required_slots` (slot ABI and minimum slot version per operator),
`required_dependencies` (Python package name, version range and wheel digest),
`required_resources` (business-data id, digest and bytes) and `required_compute` (cpu,
memory, gpu, concurrency). They are recorded in the capsule metadata and returned by sandbox
status; they are a contract, not a gate.

**Owner initialisation.** `POST /api/v1/sandboxes` materialises the capsule, creates its
run tree, and publishes the requirements. It MUST NOT verify slots, dependencies or
resources: the owner may be unable to run the capsule, and its absence of a slot is not an
error. The resulting state is `prepared`.

**Dependency and resource.** `required_dependencies` are Python packages (name, version
range, wheel digest) satisfied by a materialised environment under
`<fixed-root>/data/environments/<env_id>/`; `required_resources` are business data
objects (database files, model weights, reference data; id and digest) under
`<fixed-root>/data/resources/<resource_id>/`. Neither is scored.

**Executor admission.** Submitting a prepared sandbox to an executor validates, in fixed
order: (1) every `required_slots` entry has a matching slot ABI and minimum version under
`data/slots/`; (2) every `required_dependencies` entry is satisfied by a local
environment lock with matching wheel digests; (3) every `required_resources` entry exists
with a matching digest; (4) `required_compute` does not exceed current headroom. A failure
rejects the whole submission before any download or queueing with 409 and four arrays:
`missing_slots`, `missing_dependencies`, `missing_resources`, `compute`, naming the
missing item. A tree missing any of the first three is not an eligible executor and is
never silently replaced: the user prepares the designated executor's fixed root through
`POST /api/v1/executor/prepare/{slots,environments,resources}` and resubmits. Admission is all-or-nothing
for the capsule and records the admitted slot/dependency snapshot; the run phase never
re-resolves or downgrades it (it may re-assert the snapshot cheaply before start).

#### 8. Input migration

For every Reader input in the frozen graph, the shell resolves the path against the input
root chosen once by the user and copies the referenced file or directory into
`inputs/<node>/`. Symlinks are resolved by content. The copy computes sha256 (the existing
`storage/inputs.py` check compares only mtime and size and must not be used) and writes
`inputs.json` with origin, size and sha256. Upstream artifacts are not copied; they are
produced inside the sandbox. Paths outside the input root are rejected rather than silently
copied. Legacy inputs use the same resolution during migration, so there is no separate
"provenance" heuristic.

#### 9. Operator slicing and platforms

The frozen graph determines the operator packages needed. The builder copies only those
packages and sidecars into `operators/` and records each file's sha256 in the plan digest.
Operator sources are platform-neutral and stored once.

Platform rules appear in three places: `operators/<pkg>/platforms.json`,
`environment.lock.json` `platforms`, and `manifest.json` `slots[].platform`.
Platform-specific binaries, native dependencies and data live in the asset store addressed
by tag and sha256. A slot that cannot serve a step fails with `unsupported_platform`; it
never silently skips the step. Linux-only operator releases run on a Linux remote; the
Windows shell reports the limitation and offers the remote path.

Adding `platforms` changes the task manifest schema, the catalog and `require_files`
validation; that work belongs to M2 and must ship with migration for existing manifests.

#### 10. Asset store, signed manifests, locks, quotas

Normative: `protocols/ASSET-MANIFEST-v1.md`.

The store is `Operon-assets/` next to `APP_ROOT`; HTTP/MCP names are `assets` and
`operon_assets_*`. The name "pool" is reserved for the compute scheduler (`/api/pool`).

Every downloadable artifact shares one manifest entry schema:

```json
{"kind": "interpreter|dependency-set|resource", "id": "...", "version": "...",
 "platform": "win-x64|linux-x64|any", "size": 0, "sha256": "...",
 "urls": [{"url": "...", "sha256": "...", "size": 0}], "unpack": "zip|tar.gz|none"}
```

Manifest integrity: the manifest is Ed25519-signed by a key in the application keyring;
canonical JCS is verified before any URL is used; duplicate keys, unknown/revoked keys,
expired manifests and `seq` below the signed floor are rejected. `urls` are
host-allowlisted, TLS enforced, HTTPS proxies only through the application proxy. Mirrors
may change host but never bytes or signature. Downloads stage into `.part`, resume, verify
sha256 before use and never mark a partial entry valid.

Environment model: exactly one definition of a healthy environment — the EnvironmentStore
generation lock (`operon/environment_store/service.py`), surfaced as
`environment.lock.json`. The existing `data/environments/<name>` venv plus `receipt.json`
becomes a compatibility adapter, not a second model. A capsule may reference several locks;
each step names its own. A lock records interpreter id and build sha256, python tag, the
full dependency fingerprint (name, version, wheel sha256) and resource shas; a lock that
only names a python tag is rejected at execution time.

Interpreters come from the signed manifest and are unpacked read-only; `uv` is never used
on a runtime code path (development-only tooling is out of scope). Reusing
`environment_store/acquisition.py` for lock generation is allowed, but the actual install
must verify the signed entry and sha256; a manifest-less `uv` install path is a CF-22
failure. The asset store is read-only after materialisation (POSIX `chmod -R a-w`; Windows
read-only attribute plus ACL deny-write); `.pth`, `sitecustomize.py`, `usercustomize.py`
outside declared `exec_bits` are fatal (`asset_untrusted_content`).

Quotas and retention: defaults are a per-workspace byte and inode cap, a global asset-store
cap, a low-water mark that triggers GC, and a hard precheck before any build or install.
Running and pinned sandboxes are never collected; completed capsules default to "keep
pinned plus the last N (N=20)" and are configurable. ENOSPC fails a build with an
actionable error, never a partial capsule.

#### 11. Single-step execution

Normative: `protocols/SLOT-ABI-v1.md`.

The slot never lives inside the capsule and never injects application code into it.

1. Read `manifest.json` and `graph.json`, resolve the step's operator, lock and platform.
2. Verify the capsule (section 7), then materialize the environment from the asset store;
   missing entries fail fast with `needs_assets`.
3. The step entry point is a standalone `slot_main.py` that imports only the standard
   library, `operon_slot` and the slot's `sdk/` (`operon_sdk` plus its `src.*`/`operon.*`
   shims); the slot refuses a step unless its `sdk/` tree hash equals
   `manifest.sdk.required_sdk_sha256`, and must pass its ABI test in a clean environment
   with no application `src/` on `sys.path`.
4. Extract the operator sources to a temporary work directory; provide `params/<step>/`
   and inputs (Reader inputs and upstream outputs).
5. Execute in the slot's isolated interpreter; import audit applies (SLOT-ABI-v1 §2).
6. Write outputs, `result.json`, `memory.json`; compute `step_sha256` over the declared
   outputs and append a receipt line with `output_sha256 = step_sha256`, `tree_sha256`
   checkpoint and the advanced cursor.
7. A failed step records `failed` and stops the run.

Progress is written at step start and step end, atomically. The slot's `sdk/` is loaded
read-only inside the operator subprocess only; the application supervisor never imports
capsule content, and a capsule never supplies SDK code.

#### 12. Resume and cancel

- On startup a `running` receipt becomes `interrupted`. Verify the anchor head
  (`tree_sha256`, `head_seq`) before resuming.
- Resume from the longest consistently verified prefix; only `unverified` steps re-run.
  A step whose `output_sha256` still matches a recomputation of its declared outputs is
  skipped; a mismatch is a `capsule_content_violation`, not a silent rerun.
- Before re-running, rebuild step memory from `params/` and `memory.json`. Runtime caches
  and artifacts are not in `memory.json`, so a resumed capsule replays from a step
  boundary, never mid-step; operators with non-idempotent external effects must declare
  them.
- Cancellation: only the lease holder writes `cancelled`. A local cancel asks the remote
  holder to cancel; if the remote is unreachable, local writes `cancel_requested` (never
  `cancelled`) and reconciles on the next contact.

#### 13. Remote execution

Normative: `protocols/REMOTE-CAPSULE-v1.md`.

The remote needs the same slot implementation, writable asset storage and capsule storage.
It does not need the operator library or a workspace.

1. Handshake: `{protocol_major, capsule_schema, slot_abi, required_sdk_sha256,
   app_version, capsule_id, plan_sha256, archive_sha256, size, entries,
   required_assets[], expires_at}`; the remote answers `ready`, `needs_assets`,
   `needs_slot` or `incompatible`. It never imports SDK code from the capsule.
2. Reservation: `{token_id, capsule_id, plan_sha256, archive_sha256, size, max_segments,
   chunk_plan, expires_at, session_binding}`, single-use, TTL ≤ 10 min, bound to the capsule
   sha and byte length, compared in constant time and never logged; staging paths stay
   server-side.
3. Transfer (ADAPTIVE-TRANSFER-v1): probe a 1 MiB sample; single stream if `size < 32 MiB`
   or probe rate < 4 MiB/s or RTT > 300 ms; otherwise
   `segments = clamp(ceil(size / 64 MiB), 2, 8)` and `chunk = ceil(size / segments)`.
   Every segment is sha256-verified; the assembly is verified by `archive_sha256`; only a
   failing segment is re-fetched. One adaptation rule (REMOTE-CAPSULE-v1 §3): sample each open lane every 2 s; when a
   lane is below 30% of the median for two consecutive samples, or makes no progress for 10 s,
   resume verified ranges with HTTP `Range`/offset and requeue only the unverified tail; lanes whose
   remaining tail is under 4 MiB close;
   the segment plan (including `segments`) is sealed in the accept token: re-queuing ranges never changes it, and a plan that no longer matches fails `transfer_plan_invalid`.
   A whole-archive single JSON message is forbidden (128 MiB limit applies to JSON control
   messages only).
4. Safe extraction: reject absolute paths, `..`, symlinks, hard links, device nodes, setuid
   bits and PAX overrides; enforce compressed and expanded limits before writing; extract
   into `tmp/<token_id>/` and rename atomically.
5. Execution: the remote executor holds the lease and is the single writer of the receipt.
   Every line carries the epoch; the local side only reads during execution. A local cancel
   is a request to the holder, never a write.
6. Return: completed or cancelled capsules return through the same reservation flow and
   replace the local copy atomically; the sender verifies the returned plan digest.
7. Asset sync: the sender pushes missing entries by sha256, or the remote resolves them
   from its own signed manifest; a capsule never supplies a URL for an asset.

##### 13.1 Proxy execution and the pool

A tree may execute a sandbox for another tree (proxy execution):

1. Tree A publishes its tree list and capabilities through its platform API; tree B (the
   owner) fetches that list and either names an executor explicitly or sends the sandbox's
   environment requirement as `env_score_query` to the candidates whose `compute_score` can
   host it. Environment scores are query results, not published state, and are never cached.
2. B submits with `executor_tree_fp` and optional `node_id`. The executor validates the
   capsule (`needs_slot`, `needs_assets`, `incompatible` as in section 13) using its own
   slots and interpreters; the owner never supplies them.
3. The executor writes receipts with `origin=B.tree_fp`, `executor=its own tree_fp`, and
   serves signed receipt batches (this sandbox only) to the owner's poll; it never
   opens a connection to the owner.
   B verifies the executor signature, keeps only `origin == B.tree_fp`, and applies the
   state; the receipt file itself is read by the executor only. A malformed or forged line
   is rejected and surfaced.
4. Endpoints are per tree (`run/<tree_fp>.json`); a peer reconnect uses the registry entry,
   never a machine-global address.

The pool interpreter writes its runtime log to `<fixed root>/pool/logs/` and the live
installation state/progress of every environment to `<fixed root>/pool/state/<env>.json`;
any tree may read them (read-only) to see which environments are installing and when they
become ready. The pool (a service of the fixed root, not a tree) is lazy: it downloads, admits and
evicts assets, performs static environment assembly tests and queues runs, but only when an
application tree explicitly asks it to. It never executes tasks, its interpreter runs
management logic only, and execution always happens in the executor tree's interpreter.
Owner history records `sandbox_id`, `origin`, `executor`, `node_id`, start/end times, final
state and the last acknowledged receipt sequence.

**The boundary of a connection.** Each side exposes a small API to the other, and the
allowed verbs define the direction of authority:

- Owner to executor: `GET` for queries (`/pool/status`, `/pool/query`, run state,
  capabilities) and `POST` for actions (`/pool/admit`, `/pool/prepare`, `/pool/lease`,
  `/pool/release`, `/pool/gc`, `/runs`, `/runs/{id}/start|cancel`).
- Executor to owner: `POST` only, to the owner's callback endpoints (`/peer/receipts`,
  `/peer/runs/{id}/events`, `/peer/runs/{id}/artifacts`, `/peer/runs/{id}/error`,
  `/peer/heartbeat`). A `GET` there is rejected with 405, and the owner exposes no other
  read surface to the executor.

A verb is authority, not transport: the executor's POSTs must reach the owner over the same
session (or an authenticated reverse stream), so the connection itself is bidirectional.
Executor POSTs carry signed receipts, run state and artifacts for the owner's sandboxes
only; they never gain the owner's pool, trees or data. Closing the session revokes both
directions.

#### 14. Install, upgrade, uninstall

- Directory naming is `<fixed-root>/versions/<APP_VERSION>-<tree_fp>`; `tree_fp` is the
  authoritative identity, and the resolver reads the tree's `installation.json`, never the
  directory name. New installs write only this scheme. Trees installed with the earlier
  `<APP_VERSION>-<sha12>` names are read-only legacy: their `installation.json` is
  completed if needed and they are never rewritten.
- Install adds a tree, validates it, registers it in `trees.json` and atomically switches
  `current`. Upgrade does the same and marks the replaced tree `retired`; the old tree and
  its files stay on disk and remain runnable. A failed install or upgrade removes the
  half-installed tree and leaves `current`, the previous tree and every receipt untouched.
- Uninstall is scoped to the tree that invoked it: it stops that tree's server and MCP
  adapter, removes its launchers, shortcuts, registration and endpoint, drops it from
  `trees.json`, deletes only that tree's own version directory, and removes the `current`
  link when it points at that tree. Every other tree, `data/`, `assets/`, `pool/` and
  `workspace/` stay untouched, so an uninstall never strands receipts, sandboxes, libraries
  or environments. Deleting any other tree requires an explicit
  `tree forget --delete <tree_fp>`; uninstall never deletes a tree it did not install.
- Because several trees may run on one host, each running tree publishes `run/<tree_fp>.json`
  with its endpoint; there is no machine-wide single-instance lease. Concurrent execution of
  the *same* sandbox is prevented by the per-sandbox lease in section 7.2, not by a host lock.
- Topology: one fixed root may host many trees; a machine may host several fixed roots; a
  remote host is just another fixed root (it may run several trees and sandboxes). A local
  application links to any number of peer applications and proxies: each peer exposes its
  tree list, scores and nodes, and submits name `executor_tree_fp` explicitly.
- The workspace migration (`data/workspace` -> `<fixed-root>/workspace`) is versioned:
  pre-migration backup, migration marker, retry-safe move and rollback on failure; it is
  covered by TC-DSK-072 and is a 6.0.0 gate. `workspace_root` reads the locator/receipt
  (`operon/installation.py:299-325`); editing the installer alone remains a no-op for
  capsules.
- A capsule whose `SANDBOX_SCHEMA` is newer than the shell is refused with an explicit
  error; the shell never silently downgrades.
- F5 restore (`POST /api/v1/libraries/restore`) is a 6.0.0 requirement. Contract (M2.5):
  body `{library_id?, version?}`; 200 `{restored: true, library_id, version,
  base_zip_sha256}`; `library_not_found` 404, `base_zip_missing` 409, `restore_failed` 500;
  the swap is atomic and never touches environments; TC-DSK-082 turns green only through
  this route.
- Library release policy is decision D2 (section 22).

#### 15. Operator library distribution

- A release is a sha256-pinned archive published on its own cadence, declaring
  `requires: {slot_abi, sandbox_schema, platforms, python_tags, sdk_generation}`.
- The shell lists available releases through the app proxy and mirrors, filters by host
  platform tag, verifies sha256 and installs the chosen release into `data/library`,
  recording provenance. Switching the active library never touches capsules.
- Whether the installer payload embeds a base library is decision D2; the current 6.0
  payload does embed one.

#### 16. Capability parity

One capability registry is the single source of truth. M4 adds the settings capability
(`network.proxy`) for the desktop shell and `operon/capabilities/index.json` (required keys: `id`, `title`, `scope`, `args`, `errors`,
`http`, `cli`, `mcp`, `ui`, `idempotent`) with a JSON schema at
`capabilities/index.schema.json`; a capability without all four adapter bindings fails
the parity test. The registry is the single source of truth:

```json
{"id": "sandbox.create", "args": ["graph", "input_root"],
 "scope": "workspace", "errors": ["invalid_graph", "input_outside_root"],
 "idempotency": "none", "versions": {"min_shell": "6.0.0"},
 "http": {"method": "POST", "path": "/api/v1/sandboxes"},
 "cli": ["sandbox", "create"], "mcp": "operon_sandbox_create", "ui": "workspace/sandbox"}
```

Business logic lives in the service layer; HTTP, CLI, MCP and UI are thin adapters for the
same ids. The registry includes assets (`/api/v1/assets/*`, `operon_assets_*`) and keeps
the compute scheduler under `/api/pool`. `tests/test_capability_parity.py` is an M4
deliverable: it asserts every capability exists with identical arguments on every
applicable entry, runs a smoke call per entry and includes unauthorized negative cases.
Missing entries are recorded in the registry rather than discovered by users.

#### 17. Isolation and the CF guard set

- L1 (6.0.0): isolated interpreter, sanitized environment variables, sandbox working
  directory, no inherited application state. **L1 is not a security boundary against
  untrusted capsules.**
- L2 (required before multi-tenant remotes, M5 gate): OS sandbox (Windows AppContainer /
  job object, Linux namespaces) with deny-by-default filesystem and network permissions,
  or a dedicated low-privilege account.
- L3 (later): containers or dedicated remote executors behind the same capsule contract.
- Remote hosts are single-tenant trusted infrastructure unless L2 is deployed; this must be
  stated in the remote configuration and the UI.

One CF set is normative for this document and for both test specs; 《本报告·第四部分》 must map to these ids (no second numbering, no invented cases).

| CF | Attack / failure | Gate |
| --- | --- | --- |
| CF-1 | Tampered capsule (manifest/graph/operators/params/inputs changed) | M2 |
| CF-2 | Unsigned or wrongly signed asset manifest | M1 |
| CF-3 | Accept-token replay / second use | M5 |
| CF-4 | Extraction attack (traversal, link, device, bomb) | M2/M5 |
| CF-5 | Disk full / ENOSPC during download or materialization | M1 |
| CF-6 | Crash and resume from a verified prefix | M3 |
| CF-7 | Split-brain write by a stale epoch | M3 |
| CF-8 | Asset pollution (`.pth`, `sitecustomize`, undeclared exec bits) | M1 |
| CF-9 | Silent downgrade of a schema or an asset | M1 |
| CF-10 | Revoked key or revoked artifact | M1 |
| CF-11 | `link` resource escaping its approved root | M1 |
| CF-12 | Quota exhaustion (workspace, asset store, inodes) | M1 |
| CF-13 | Forged identity record or capsule plan swap | M2 |
| CF-14 | Forged receipt / cross-domain resume without anchor | M3 |
| CF-15 | Kill between `effect_begin` and `effect_committed` | M3 |
| CF-16 | Two writers with the same token, one restored copy | M3 |
| CF-17 | Remote extraction matrix (100k entries, 10 GiB decoded from 10 MiB) | M5 |
| CF-18 | Manifest replay, expired manifest, unknown key, duplicate-key JSON | M1 |
| CF-19 | `sitecustomize.py`/`.pth` written by step 1 mutating step 2 | M1/M3 |
| CF-20 | Uninstall/purge with a running slot and a pinned sandbox | M4 |
| CF-21 | Install from locked constraints; tampered manifest rejected | M1 |
| CF-22 | Any runtime path that invokes `uv` or network installs | M1 |

Each CF row's fixture is `tests/fixtures/protocols/<CF-id>/fixture.json`; the fixture, not
this prose, is the contract. It is a JSON object with:

- `id` and `guard`: the CF id; `scenario`: the primary scenario name; `protocol`: the frozen
  protocol the guard derives from; `milestone`: the first milestone that must pass it.
- `expected`: the expected kind and code, encoded as `protocol:<code>` for a stable protocol
  error (for example `protocol:manifest_replay`) or `os:<errno>` for an OS error (for example
  `os:ENOSPC`). `assert_no_partial: true` requires that the failure leaves no partial tree.
- optional `cases[]`: per-scenario entries `{id, protocol, expected, scenario}` for a CF that
  covers several vectors (CF-18 and CF-22); the case-level `protocol` is the derived protocol
  code named by `expected`, and the top-level fields describe the primary case.

The fixture root is `tests/fixtures/protocols/<CF-id>/`, with `capsules/`, `keys/`,
`archives/`, `environments/` and `hosts/` as subdirectories (empty subdirectories carry a
`.gitkeep`); the directory name is the CF id the fixture exercises, and each fixture is
authored by the first milestone whose exit gate names that CF. A CF without a fixture is
`not_run`, never `pass`. The fixture tree is committed: 14 CFs
(CF-1/2/4/5/8/9/10/11/12/13/18/19/21/22) have a `fixture.json`; the remaining CFs land
with their milestone commits.

CF-18 is the worked example: its `cases` are `duplicate_key`
(`protocol:manifest_duplicate_key`), `unknown_key` (`protocol:manifest_key_unknown`),
`expired` (`protocol:manifest_expired`) and `replay` (`protocol:manifest_replay`), and
`tests/test_assets_cf.py:213-271` exercises each against the real manifest verifier.

The M1 gate runs the CF subset listed by the milestone table using the fixture in
`tests/fixtures/protocols/`; each CF test asserts its exact error code, and asserts no
partial tree remains. A milestone passes only when its CF subset is green; the subset
mapping is repeated in section 19.

#### 18. Compatibility matrix

| Local | Remote / capsule | Result |
| --- | --- | --- |
| slot_abi 1, schema 1, remote 1 | same three majors, assets ready | Accept |
| same majors | assets missing | `needs_assets`; sync or remote fetch |
| same majors | no slot for the required SDK/ABI | `needs_slot`; the tree is too old |
| any major differs | — | Refuse and name which side must upgrade |
| app version differs | three majors equal | Accept; warn; record `executed_by` |
| app build differs, three majors equal, strict deployment | — | Reject unless `require_exact_build` is off |
| capsule schema newer than shell | — | Refuse; no silent downgrade |
| asset manifest `seq` below floor | — | `manifest_stale`; refresh the manifest |

#### 19. Milestones

**M0 freeze (no code).** Sign this document at revision 2.5 and the five protocols:
CAPSULE-MANIFEST-v1, RECEIPT-STATE-v1, SLOT-ABI-v1, REMOTE-CAPSULE-v1,
ASSET-MANIFEST-v1. Gate: all five signed; this file and the protocols agree (the audit
checks the digests table, the plan format, the naming and the CF table); the release
branch has no pending schema change.

**M1-0 gate (added 2.4).** `python3 scripts/check_protocol_status.py` must print PASS: the
five protocol files, 《本报告·第三部分》 and `PROTOCOL-STATUS.md` agree on
version 2.5 and on one sha256 per file. Any drift stops M1; the 2.4/2.5 mismatch in this
round is exactly what the gate prevents.

**6.0.0 = M0 + M1 + M2 + M2.5.**

1. **M1 assets and locks.** The existing locks stay as they are until M1 converges them:
   `environment_store/service.py:40,122` and `packages.py:79` hold store/prepare/package
   locks, interpreters still use `operon/environments.py`, and the remote lane uses
   `flock .../environment.lock` (`provision.py:695`). "Single model" means the
   `environment.lock.json` contract, not that one mutex exists today. `operon/assets/{manifest,index,download,interpreter,lock,
   materialize}.py`, signed manifest and keyring, floor/revocation, quotas/GC, interpreter
   from the signed manifest (no `uv`), environment lock as the single model, layout move
   (asset store outside `APP_ROOT`), keyring/first-run
   packaging. Gate: CF-2, CF-5, CF-8, CF-9, CF-10, CF-11, CF-12, CF-18, CF-19 (asset
   half), CF-21, CF-22; `scripts/check_version_consistency.py` validates the five
   protocol values (an M1-added `tests/test_version_consistency.py` extends it to the shell);
   `scripts/build_sdk_slice.py` lands here (capsules consume the slice read-only); slot packaging (`slot_main.py`, `operon_slot/`, `slots/<abi>/<ver>/`) is M3.
2. **M2 capsule builder.** `manifest.json` + `graph.json` + `environment.lock.json`,
   operator slicing, input migration with sha256, platform declarations in the manifest
   schema, safe archive and extractor, identity record and `sbx1_` id. Gate: CF-1, CF-4
   (local), CF-13; executable nodes `tests/test_capsule_identity.py`, `tests/test_capsule_paths.py`,
   `tests/test_capsule_encoding.py`, `tests/test_capsule_inputs.py`, `tests/test_capsule_build.py`
   and `tests/test_archive_extraction.py` (green).
3. **M2.5 desktop shell integration and installer.** Multi-tree layout and registry:
   `<version>-<tree_fp>` names, `trees.json`, no delete on upgrade, retired trees runnable,
   per-tree endpoints, uninstall keeps every other tree, explicit `tree forget --delete`
   (TC-DSK-076), tree topology cases TC-DSK-075/076 updated to multi-tree coexistence and
   proxy selection, `POST /api/v1/libraries/restore` (F5), workspace migration with
   rollback (TC-DSK-072), stock 5.12.67 non-destructive upgrade, `--keep-data` semantics,
   capability registry entries for assets, trees and restore. Gate: `TC-DSK-072`,
   `TC-DSK-075`, `TC-DSK-076`, F1/F2/F2b/F3/F5 green via
   `python3 scripts/desktop_fault_harness.py --scenario f1,f2,f2b,f3,f5` (harness committed
   with M2.5); REL-F2b is harness scenario `f2b` on the stock-5.12.67 host (non-destructive;
   a successful upgrade retires rather than deletes the replaced tree). The native installer
   suite runs as `dotnet run --project tests/native_setup -c Release -- <fresh-host-dir>` and must print `PASS: 106 native installer checks`;
   it proves promotion and upgrade lifecycle on synthetic `--upgrade-host` instances but has
   no stock-5.12.67 case. `python3 -m pytest tests/test_stable_roots.py
   tests/test_libraries_restore.py tests/test_receipt_chain.py -q`; `python3
   scripts/guard_api.py` PASS and `python3 scripts/guard_release.py` PASS.

**6.0.1 = M3 + M4.** M5 ships as 6.1.0.

4. **M3 slot and receipt.** `slot_main.py`, `operon_slot/`, slot manifest
   (`slot_abi`, `slot_version`, `sdk_version`, `sdk_tree_sha256`, `shim_roots`), SDK slice
   consumed read-only, pre-execution verification, import audit, lease/fencing,
   `events.log` chain and anchor CAS, resume longest prefix, cancel. Gate: CF-6, CF-7,
   CF-14, CF-15, CF-16, CF-19 (step half).
5. **M4 local shell and remote prep.** Capability registry plus parity test, UI entries,
   uninstall rules and pinned sandbox protection, F5 integration test. Gate: CF-20, F5
   end-to-end, capability parity.
6. **M5 remote execution.** Handshake, reservation, adaptive transfer, safe extraction,
   asset sync, L2 isolation, receipt anchoring, F4. Gate: CF-3, CF-17, all remaining CF.

#### 20. Acceptance tests

- A capsule built on machine A runs on machine B with no operator library installed.
- Killing the slot mid-step and restarting resumes from the last verified digest; a
  tampered step is detected and marked, never silently rerun.
- Cancelling a remote run returns the capsule and leaves a resumable receipt.
- Missing asset entries fail fast with `needs_assets`; sync then succeeds.
- A platform-limited step fails with `unsupported_platform` on Windows and runs on a Linux
  remote.
- Capability parity passes for every registered capability.
- CF-1…CF-22 pass per milestone gate (section 19), with `tests/fixtures/protocols/`.
- The 6.0.0 release gate (F1/F2/F3/F5) is green before the release branch is cut.

#### 21. Deferred

- OS-level isolation for local runs (L2/L3).
- Multi-host scheduling and slot federation.
- Parallel lanes beyond the adaptive transfer plan; multiplexing several capsules over one
  connection.
- Signed receipt headers/anchors beyond the M3/M5 minimum.
- `sandbox export --embed-sdk` (deleted in 2.4; the slot owns the SDK).

The 2.5 follow-up records the owner's simplification: receipts and progress are written
into the executor tree's own run history (`data/history/`) instead of a fixed-root
sandbox receipt; the slot-state list is removed. The owner reads only verified,
sandbox-filtered deltas over the network.

##### D26 No capability flags (decided 2026-12-10, owner-approved)
There is no capability declaration and no capability registry entry that gates behaviour:
owning, executing, pool serving and the desktop shell are the same application, and platform
availability is discovered at the call site (a missing display yields an ordinary platform
error). `trees.json` publishes only environment facts (platforms, interpreters, dependencies,
resources) for scheduling queries. The installer probes the fixed root and creates it, with
the bundled assets, when absent.

#### 22. Decisions

- D1 Asset store location (resolved 2.4): `Operon-assets/` next to `APP_ROOT`; survives
  uninstall; name "pool" reserved for the compute scheduler.
- D2 Library bundling: keep a base library inside the 6.0 payload (current behaviour) or
  ship the shell only and install the library from a signed release on first run.
- D3 Slot set: which ABI majors an installation must bundle at 6.0.0 (proposed: latest
  minor of every supported major, at least ABI 1).
- D4 Remote trust: accept single-tenant trusted remotes without L2 for 6.0.0, with L2 as
  the M5 gate for enabling untrusted tenants.
- D5 Default quotas: per-workspace 50 GB soft / 60 GB hard, global 200 GB, keep pinned plus
  last 20 completed capsules.
- D6 Protocol freeze (resolved 2.5; the 2026-12-10 2.5 correction fixed the receipt paths/streams
  without renumbering): five protocols — CAPSULE-MANIFEST-v1,
  RECEIPT-STATE-v1, SLOT-ABI-v1, REMOTE-CAPSULE-v1, ASSET-MANIFEST-v1 — are the first M1
  deliverable (M0). Owner approval for revision 2.5 is recorded in
  `protocols/APPROVAL-2.5.json`; any content change invalidates it.
- D7 SDK slice (superseded by D11).
- D8 Asset store naming (resolved 2.4): store `Operon-assets/`, HTTP `assets`, MCP
  `operon_assets_*`; compute scheduler keeps `/api/pool` and `operon_pool_*`.
- D9 Signing dependency (resolved): `cryptography` enters runtime dependencies and
  constraints files; version-consistency and release-guard cover keyring and floor.
- D10 Transfer (resolved): adaptive segmented transfer per REMOTE-CAPSULE-v1 §3; segment
  count formula in section 13; no whole-archive JSON message.
- D11 SDK ownership (decided): slot-owned. `slots/<slot_abi>/<slot_version>/sdk/` holds a
  frozen `operon_sdk/` plus compatibility shims for `src.core`, `src.core.forms`,
  `src.task.step.base`, `src.task.context`, `operon.*`; `sdk/manifest.json` carries
  `slot_abi`, `slot_version`, `sdk_version`, `sdk_tree_sha256`, `shim_roots`,
  `files[{path, sha256}]`. Capsules never carry the SDK; `manifest.json` declares
  `sdk.required_sdk_sha256`.
- D12 Path precedence (decided): inside a step process `<slot>/sdk` precedes every
  application path on `sys.path`; the application supervisor never imports capsule content.
- D13 ABI source of truth (resolved 2.4): `manifest.json.slots[]` is normative; `steps[]`
  reference `operator`, never an ABI literal; `graph.json` is the only graph structure.
- D14 Capsule-carried SDK (deleted 2.4): no `--embed-sdk` variant; long-term replay uses
  the archived slot and its own `sdk/` from the asset store.
- D15 Release scope (decided 2.4, owner-approved 2026-12-10): 6.0.0 = M0+M1+M2+M2.5
  (F1/F2/F3/F5); 6.0.1 = M3+M4; M5 = remote execution in 6.1.0;
  F4/F6 are 6.1.0 gates and are recorded red for 6.0.0. The approval record is
  HANDOVER §2 plus `APPROVAL-2.5.json` (attestation, not a cryptographic signature);
  a narrower scope requires re-baselining §19 by explicit owner decision.
- D16 Workspace relocation (decided 2.4): workspace is a sibling of `APP_ROOT`; existing
  `data/workspace` is moved by the installer with backup, marker, retry and rollback
  (TC-DSK-072), never silently.
- D17 Archive tests (decided 2.4): `tests/test_archive_extraction.py:38-45,:58-75` assert
  the opposite of CAPSULE-MANIFEST-v1 §5; they must be rewritten as CF-4 fixtures (red
  until M2), not left green.
- D18 Tag policy (decided 2.4, owner-owned): tags are immutable from now on; the failed
  `v6.0.0` (7488644) is legacy and is never moved; the 6.0.0 release takes a new tag chosen by
  the owner, recorded in the release notes; after that,
  tags are immutable.

- D19 Multi-tree layout (decided 2.5, owner-approved 2026-12-10): one fixed root holds a
  registry of trees named `<APP_VERSION>-<tree_fp>`; installs and upgrades add trees and
  never delete them; uninstall removes only the tree that called the uninstaller and
  keeps the other trees and their data. `tree forget --delete` removes one tree from the CLI.
  Several trees may run on one host, each published at `run/<tree_fp>.json`. This replaces
  the 2.4 single-instance rule; the per-sandbox lease (section 7.2) is the only mutual
  exclusion.
- D20 Owner/executor/proxy, receipts and queries (decided 2.5, owner-approved 2026-12-10):
  the owner submits with `executor_tree_fp` (+ optional `node_id`); the executor uses its
  own slots and interpreter; receipts are readable only by the executor, and the owner
  polls the signed receipt batches (this sandbox only), verifying the
  executor signature and filtering by `origin`. `env_score` is a query-time answer to the
  sandbox's environment requirement; `compute_score` is derived from the published headroom
sample (free cpu/mem/concurrency at publish time, never a static node count);
  capabilities are still checked before submit. The pool is lazy and triggered only by
  application tasks (section 13.1); it never executes tasks.

- D21 Pool broker (decided 2.5, owner-approved 2026-12-10): one broker process per fixed root is
  the only writer of `pool/` (index, leases, logs). It is started on demand by any tree, holds a
  single-instance lock and serves `status`, `query`, `admit`, `lease`, `release` and `gc` over a
  local socket; trees reach it through `/api/v1/pool/*`. Admission is idempotent per content
  digest, leases keep in-use assets from GC, and a query answers whether an operator,
  dependency or resource is usable in this fixed root (returning the missing entries). The
  broker never executes tasks.

- D21a The channel is owner-driven: the owner uses `GET` (queries, receipt polling,
  artifact fetch) and `POST` (pool actions and run control) on the executor; the executor
  never initiates a connection to the owner, so its "POST" exists only as the response to an
  owner `GET`. The owner records every run it starts in its own history with `origin` = its
  own tree (the owner is the initiator) and polls `GET /api/v1/receipts/{run_id}?since_seq=` to
  ingest signed events and show progress. Task liveness is **not** inferred from the absence
  of new receipts: a quiet poll only means no new events. The executor owns the authoritative
  run state and reports it as an explicit heartbeat (`{run_id,state,last_seq,updated_at}`);
  the owner treats a run as unknown only when the heartbeat is missing for more than three
  advertised intervals, or when the transport fails, and never converts silence into
  `failed`. A poll TTL on the executor only reclaims an orphaned run after the owner stops
  polling; it is a reclamation policy, not the failure signal. There are no executor-initiated
  callbacks, no `receipt_delta` push and no reverse `GET` from a peer. Closing the session
  stops polling and revokes the run.

- D22 Packages, capsules and admission (decided 2.5, owner-approved 2026-12-10; versioning
  amended by D23): a *provider* is a publishing unit with a unique name; operator ids are
  unique inside a provider and may repeat across providers, and
  every reference outside a provider is qualified `provider/operator`. A capsule is
  self-contained: building it writes the operator sources, params, dependency lock and the
  declared `required_slots`, `required_dependencies` and `required_resources` into the plan
  tree; the provider is recorded only as provenance and is never resolved at runtime.
  Sandbox initialisation is an owner action and MUST NOT check availability (the owner need
  not be able to run the capsule); it materialises the tree and publishes the requirements.
  The executor validates them on submission, before download or queue: slot ABI, dependency
  and resource availability, failing with `slot_missing`, `operator_abi_unsupported`,
  `dependency_missing` or `resource_unavailable`. The lifecycle is
  prepared(owner) -> submitted -> admitted|rejected(executor) -> running; once admitted a run
  uses the admitted snapshot and never re-resolves a provider.
- D23 Provider and route versions (decided 2.5, owner-approved 2026-12-10): provider
  *name* and *version* are independent, as with Python distributions; several provider
  versions coexist, each immutable, and a capsule requirement selects `name + version` at
  build time with a required PEP 440 range (for example `>=0.3,<0.4`, or `==0.3.1` for an
  exact pin). Resolution picks the highest installed version satisfying the range and records
  that exact version plus its content digest as provenance, so a later install cannot
  silently drift a run to a different version; an empty or unsatisfiable range is rejected.
  A route library has no library version: `.oproute` flattens its route operators under
  the provider and every route operator carries its own `version`; inside one provider
  `id + version` is unique (same id may have multiple versions), and a conflict reports
  provider, id, version and source file. Before a sandbox build or run, the installed
  libraries are checked against the capsule/workflow requirements and every missing
  `provider/operator/version` is reported by name.

- D25 Receipt pull (decided 2.5, owner-approved 2026-12-10): every received event is
  fetched by an owner `GET /api/v1/receipts/{run_id}?since_seq=`; the executor never calls
  back. Owner-started runs are recorded in the owner's history as initiator so the channel
  itself is observable and progress is shown from the owner's record.
- D24 Single running state (decided 2.5, owner-approved 2026-12-10): every installation,
  on any machine and at any path, runs the same application and the same state machine;
  there is no owner build, executor build or role flag. Capabilities are host facts
  discovered at publish time (platforms, interpreters, dependencies, resource headroom,
  presence of a desktop shell) and may be unavailable because of the OS (for example `ui`
  on headless Linux). A missing capability is reported as a capability, never as a
  different mode; all trees are otherwise equivalent peers.


## 第四部分 测试规格

### 1. 分层与运行

| 层 | 目录 | 运行 | 通过标准 |
| --- | --- | --- | --- |
| 单元 | `tests/` | `pytest -q tests -p no:cacheprovider` | 全绿，禁止 skip 无理由 |
| 原生 | `tests/test_native*.py` | 同上 | Windows 与 POSIX 都跑 |
| 契约 | `tests/test_guard*.py`、`tests/test_protocols.py` | 同上 | 路由/工具/命令计数与冻结文本一致 |
| 集成 | `tests/test_integration_*.py` | 同上 | 起真实安装根，跑真进程 |
| E2E | `tests/e2e/` | `pytest -q tests/e2e` | 桌面壳 + HTTP + MCP 三条路径 |
| 跨机 | 手工或 CI 两台 | `pytest tests/test_remote*.py`（`operon remote` 子命令 M5 前不存在） | SSH 装树/升级/删树全绿 |

基线（2026-12-11 实测）：单元 146 passed、native 106、guard 133；E2E 未运行；`check_protocol_status.py` PASS 2.5（重签后）。

### 2. 夹具

- `install_root(tmp_path)`：建 `<root>/{versions,root,workspace,pool}`，写 `root/installation.json`（含 `store_id`）。
- `assets_store(tmp_path, root)`：建 `assets/`（`store.json`、`blobs/`），与安装根同级。
- `tree(tmp_path, root, version="6.0.0")`：装一棵无算子库的树，带 `tree_dir`、`endpoint`。
- `capsule(tmp_path, workspace)`：生成最小胶囊（1 op、空环境锁、1 个输入）。
- `fake_ssh(tmp_path)`：记录调用参数的 SSH 替身，用于远程路径的单元测试（不连网）。
- 时间：所有测试用 `freezegun` 或注入 clock，禁止 `sleep` 超过 50 ms。

### 3. 必须新增的用例（按审计缺口）

#### 资产与库

- `test_gc_refuses_store_root`：`gc` 路径解析为库根时抛 `ContractError`，库根存在且内容不变（A3）。
- `test_gc_only_blob_shapes`：只接受 `blobs/<2hex>/<sha256>`、`index.json`、`trash/`，其余拒绝。
- `test_index_concurrent_update`：两个进程并发登记，条目不丢（P1）。
- `test_materialize_mismatch`：物化前 payload 摘要不符即拒，不产生半目录。
- `test_link_escape_allowed_by_design`：符号链接指向库外是允许的（D46），不是崩溃也不是拒绝。

#### 胶囊与执行

- `test_capsule_id_deterministic`：同一 plan 构建两次 `capsule_id` 相同；plan 树成员按 CAPSULE-MANIFEST-v1 §1（含 `manifest.json`，不含 `smoke.py`）；易变字段构建期不写入被摘要的字节（A6）。
- `test_capsule_identity_required`：无 identity 时 `capsule_untrusted`（2.6 前 `capsule_identity_mismatch` 亦可），不再默认 `built-local`（A14）。
- `test_extract_capsule_atomic`：解压中途失败 → 目标目录不存在，`staging` 保留 `.part`，重试成功（A13）。
- `test_extract_rejects_traversal`：`..`、绝对路径、链接、设备节点、PAX 覆盖全部 `capsule_path_rejected`。
- `test_extract_limits`：成员数、单成员、总解压三上限，超限即拒且不落盘。
- `test_dispatch_idempotent`：同 `dispatch_id` 重复上传返回同一 offset；完成后重复返回 `already_complete`。
- `test_dispatch_run_dir_mapping`：网关不等待回调——树建 `workspace/capsules/<capsule_id>/runs/<dispatch_id>/<run_id>/` 并写 `run.json {dispatch_id, run_id}`；网关按 `dispatch_id` 精确匹配，无需扫描或取最新；缺 `run.json` → `run_not_found`。
- `test_dispatch_archive_key_resume`：断点续传以 `archive_key="<sha256>:<size>"` 为键，`dispatch_id` 重启后重用；`sha256` 不符即 `transfer_bad_bytes`。

#### 回执与租约

- `test_receipt_run_level_seq`：两个 origin 的步骤汇入同一 run，seq 全局递增，两套校验器一致（A8）。
- `test_receipt_rejects_stale_epoch`：旧 epoch 追加返回 `receipt_stale_epoch`，anchor 不变，拒绝行进 `events.rejected.log`。
- `test_append_locked`：两进程并发 append，链不断、序不重（A12）。
- `test_lease_renew_and_takeover`：lease 每次 append 续租；失联 2× 心跳后接管写 `epoch+1` 与 `takeover` 行。
- `test_cancel_sets_control`：`cancel` 写 `control.json` 的 `cancel_requested` 并 bump epoch，执行器轮询后退出。

#### 环境

- `test_env_pin_survives_gc`：`resolve` 到 `acquire` 窗口内 GC 不回收（A7）。
- `test_env_corrupt_recovers`：损坏 generation 可被 GC 删除，下次 prepare 重建（A7）。
- `test_env_reconcile_spawning`：启动对账把"pid 不存在/超时"的 `spawning` 标 `orphaned`。
- `test_env_generation_deterministic`：同一锁两次 prepare 得同一 `generation_id`。

#### 树与注册表

- `test_machine_id_required`：`machine_id` 缺失即拒绝启动，不静默重建（A9）。
- `test_copied_root_collides_detected`：整根拷贝后 `tree_fp` 相同（`machine_id` 随根走）；握手与 `pool/dispatch` 都带 `{tree_fp, public_key_b64}`，与 `trees.json` 记录比对，不一致即 `tree_identity_conflict`。
- `test_current_resolves_after_remove`：移除 `current` 后按 elect 规则重指最新最高版本（D41）。
- `test_remove_last_tree_no_ask`：删最后一棵树不询问、`current=null`、安装根保留（D41/D42）；`tree state` 显示 `current` 为空。

#### 安全

- `test_bridge_scopes_server_side`：`/api/agent/connect` 忽略请求里的 `scopes`，只用服务端配置（A2）。
- `test_local_boundary_bind_loopback`：绑定非回环时 `local_boundary` 拒绝；伪造 `Host` 无效（A4）。
- `test_peer_token_not_in_query`：回执读不再接受 `?peer_token=`，仅 header（P1）。
- `test_pool_socket_peercred`：socket 抢注被 `SO_PEERCRED`/对端校验拒绝（P1）。
- `test_remote_provision_atomic`：SSH 安装写临时目录 + rename，校验 bundle 签名，失败不留半成品。

#### 池网关（D49）

- `test_gateway_state_rebuild`：删 `pool/state.json` 能从磁盘重建（树、staging、租约）。
- `test_gateway_epoch_increment`：重启后 `epoch+1`，旧 `admit_token` 复用返回 `token_stale_epoch`。
- `test_gateway_loopback_only`：网关只监听 127.0.0.1；非回环请求被拒。
- `test_readiness_shape`：根级 `{environment,resources,assets}` 三数组 + 每树 `{state,compute_score,slots,sampled_at}`；
  stopped 树 `eligible:false`；readiness 不触发 `start`。
- `test_dispatch_orders_by_score`：同 readiness 下 `dispatch` 按 `compute_score` 降序（§2.8）。

#### 能力与适配器

- `test_capability_registry_complete`：每个条目具 11 个必需键；缺失即失败（A15）。
- `test_capability_parity`：每个 id 在 HTTP/CLI/MCP 各存在，参数一致，含未授权负例。
- `test_counts_generated`：`generated/counts.md`（生成物） 由 `scripts/gen_doc_facts.py` 生成，文档引用它（D38）。

#### Windows

- `test_windows_imports`：`import operon.pool_broker`、`operon.remote.server` 在 Windows 不因 `fcntl`/`AF_UNIX` 崩。
- `test_windows_long_path`：>260 字符路径经 `io_path()` 可用。
- `test_windows_private_dir`：`private_dir()` 在 Windows 设置 DACL 仅当前 SID。

#### 树生命周期与卸载（D41/D42）

- `test_tree_activate_elect`：`activate` 不满足 elect 规则时拒绝（`tree_activation_rejected`），满足则 `current` 指向它。
- `test_uninstall_clears_root`：D42——卸载**不要求**空根（已装未运行的树允许）；有运行中树 → `tree_busy`；无树 → `already_uninstalled`；删后根不在、资产库与 `--keep-workspace` 保留。
- `test_uninstall_concurrent_two_trees`：两棵树同时 uninstall，锁串行，只有一个执行删除，另一个返回 `already_uninstalled`。
- `test_uninstall_keeps_assets`：卸载后 fixture 注入的 `<assets-root>`（非默认名）与共享库完好，审计留 `uninstall.json`。
- `test_remote_tree_ops`：`remote install`/`install-tree`/`upgrade`/`remove-tree` 四个动作经 SSH 执行且参数符合 §2.8；`remote uninstall` 在 CLI 与 MCP 中都不存在。

#### 胶囊传输与导入导出

- `test_capsule_export_deterministic`：同一胶囊两次 export，归档字节相同（固定 mtime、顺序、权限）。
- `test_capsule_import_roundtrip`：export→import 得同 `capsule_id`，`trust=imported`，identity 记录不回降。
- `test_capsule_trust_monotonic`：先 imported 后本地重建同 plan，identity 不得变回 `built-local`（A14）。
- `test_receipt_cross_tree_401`：非授权树读别的 `root/history/<tree_fp>/` 回执 → 401。
- `test_pool_transfer_chunked`：分段上传、`transfer_plan_invalid`，网关重启后按 `archive_key` 认领续传。

#### 自检（§2.12）

- `test_selfcheck_no_repair_of_registration`：缺 `root/installation.json` 时只报 `root_registration_missing`（需重初始化），不补写。
- `test_selfcheck_orphan_history`：`tree_fp` 已不在 `trees.json` 时 `root/history/<tree_fp>/` 报 `orphan_history` 且 `repairable:true`。
- `test_selfcheck_pool_rebuild`：`pool/state.json` 损坏时重建或终止网关，不静默清空树状态。
- `test_selfcheck_journal_reconcile`：中断的资产写残留 journal 被补账或回滚，配额计数一致。
- `test_selfcheck_triggers`：安装/删树/卸载/启动/HTTP 首请求/MCP `initialize` 六个触发点各跑一次快检，结果写 `selfcheck.last.json`。
- `test_install_root_corrupt_refuses_http_503`：`broken` 时启动拒绝、HTTP 首请求 503 `install_root_corrupt`、MCP 会话被拒。

#### 配置与更新

- `test_settings_network_git_policy`：`GET/PUT /api/v1/settings/network` 校验 `git-deny`/`git-allow` 枚举，写审计。
- `test_updates_check_states`：`GET /api/v1/updates/check` 覆盖无更新/需升级/缺依赖三态；有作业时 `apply` 被拒。

#### UI 面板（M2.5）

- §2.17 中 UI 列为 `ui:*` 的条目必须有面板级用例：一次点击 → 一次对应 HTTP 调用 → 返回体渲染，错误态显示错误码。
  参数化写法：`@pytest.mark.parametrize("capability_id", UI_CAPABILITIES)`，缺失即失败；`UI_CAPABILITIES` 取
  `capabilities/index.json` 中 `ui != pending` 的 id（A15 是该用例的前置）。

### 4. CF-1…CF-22 验收用例表

编号的唯一来源是 历史胶囊测试规格 §7.6 的 Design guard map；本表是 6.0 的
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

### 5. 门禁映射

| 里程碑 | 必须通过的用例组 | 附加 |
| --- | --- | --- |
| M0 | 冻结门禁：`check_protocol_status.py` PASS | 五份协议 + 设计摘要一致 |
| M1 | 资产/环境/安全（gc、index、materialize、env_*、bridge、local_boundary） | CF-2/5/8/9/10/11/12/18/19(资产半)/21/22 |
| M2 | 胶囊/回执/环境（capsule_*、receipt_* 的构建侧、env_generation*） | CF-1/4/13 |
| M2.5 | 树/注册表/卸载/Windows | TC-DSK-072/075/076、F1/F2/F2b/F3/F5 |
| M3 | 回执/租约/slot（receipt_*、lease_*、cancel_*） | CF-6/7/14/15/16/19(step 半) |
| M4 | 能力/池/UI（capability_*、gateway_*、readiness_*） | CF-20、能力 parity |
| M5 | 跨机（remote_*、dispatch 远端、传输） | F4 |

### 6. 已知红项与处理

- `check_protocol_status.py`：已于 2026-12-11 重签 PASS 2.5（`APPROVAL-2.5.json` 更新 `design_sha256` + `freeze.json` 刷新）。2.6 内容变更仍须按签署流程另行签署。
- E2E 未运行：桌面壳依赖构建产物；先跑 `tests/e2e --collect-only` 确认收集，再由 M2.5 补齐。
- 禁止用"文档写了"代替"测试通过"；每个 CF 项在测试里有唯一可追溯的用例名。

## 第五部分 当前状态

### 5.1 门禁与签署

| 项 | 状态（2026-12-11） |
| --- | --- |
| 协议状态机 | **PASS 2.5**（`approved 2026-12-10T17:00:00Z by owner`） |
| 运行版设计 | commit `b74fcf99f`（设计总览：固定根由 `data/` 改 `root/`、准入三事实、compute-only 排序） |
| 批准记录 | `APPROVAL-2.5.json`（commit `e5e25afcf`，对运行版设计重签，非密码学签名） |
| 摘要 | `freeze.json`（commit `558bbe8fa`）；设计 sha256 `0b96b1fd…` |

注意：协议**字节**仍是 2.5 冻结的旧字节；内容变更（第三部分列出的 2.6 立项）不在本报告内，
需要先按第二部分 §14 的流程签出新版本，再改字节。

### 5.2 验证现状

| 层 | 结果 |
| --- | --- |
| 单元测试 | 146 passed |
| native/bindings 测试 | 106 passed |
| guard 测试 | 133 passed |
| E2E（桌面/真机/远程） | **未运行**（无 GUI 环境，且 2.6 行为尚未实现） |
| 适配器规模 | HTTP 133 条路由、MCP 151 个工具、CLI 32 个可见子命令 + 1 个隐藏 `tree` |

E2E 用例编号与判定条件见第四部分 §4（CF-1…CF-22 验收表）与 §3（按审计缺口的新增用例）；未跑之前不能声称
"6.0 已验收"。

### 5.3 已知缺口

1. **文档—代码差距**：本报告按 6.0 目标写；仓库代码仍处于文档描述的"现状"（D38 的生成计数尚未落地、
   HTTP/MCP/CLI 计数未生成、部分 2.6 行为未实现）。实现顺序见第五部分下方。
2. **D38 未落地**：§2.17 的 133/151/32 是生成物；实现时应由 `scripts/export_*_catalog.py` 生成，
   测试按生成文件比对，禁止手写漂移。
3. **2.6 内容变更**：第二部分 §14 列出的 13 项（含 remote executor 运行时激活、临时 staging、
   新增 trust 级 `capsule_untrusted`）都要求新版本签署；未签前保持"不实现、不宣传"。
4. **M5 跨机执行**：属于 6.1.0 增量，详见 §2.16 A14；6.0.1 的池只做数据面网关（D49）。
5. **远程回执**：远端只写本地回执（`receipt_url` 为空），6.1.0 再补回传。
6. **D50 部分实现**：本地部分已落地（`operon/assets/plan.py`、`assets` CLI 组、
   `tests/test_assets_plan*.py`：build/publish/list/show/remove/prepare/verify-catalog）；库级并集已落地（§2.9.5.1：`<op>.asset-plan.json` 四件套、构建期 `asset_plan_incomplete`
   校验、`<library>/asset-plan.json` 并集与 `assets plan sync|union`）。未落地的是
   `installation.json.assets_root` 记录/读取器与 `store.json` 认库（写命令暂用 `--store` 指定库根）、
   `floor.json` 持久化（`plan_stale` 首版按 `manifest.key_id`/`seq` 判定）、远端 `assets plan import` 与
   `remote assets plan publish`（M5/6.1.0）。
### 5.4 建议实现顺序（按依赖）

1. 固定根与资产库（D46/D39）：`root/` 骨架、`--assets-root` 认库、`store.json`、预装只读。
2. 安装记录与树（D28/D29/D40/D41）：`installation.json`、`versions/<name>/slots/`、history 分层。
3. 自检与身份（D43）：`selfcheck.last.json`、`root/machine_id`、三档慢路径。
4. 胶囊与回执（D44/D45）：`cap1_` 命名、`run.json`、回执哈希链、租约。
5. 池（D49）：`pool/` 四件套、readiness 采样、自动唤起；再接 M5 远程。
6. 生成计数（D38）与 §2.17 能力地图的自动校验。

每一步的验收条件都落在第四部分 §1–§6，不另开标准。
