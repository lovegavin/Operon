# 安装配置协议 v1（草案）

> **6.0.0 停用**：安装/部署不是线协议，归入技术报告部署章；本文件保留为历史记录。

## 结构图

```
<install root>/
├── root/                固定根：跨版本共享，安装不替换、删树不删除
├── assets/              随包资产（根级共享）
├── versions/<name>/     版本树：代码、库、注册表；可多棵并存，彼此平等
├── workspace/           工作区：不属于任何一棵树
├── pool/                唯一的池网关目录与状态（每个安装根只有一个网关）
├── run/                 运行登记与租约：
│                        run/processes/<tree_fp>.json
│                        run/trees/<tree_fp>.lock
└── trees.json           树的身份与安装记录（无 state、无 current）
```

拓扑是一条链，网关唯一、树不是网络端点：

```
客户端（CLI / Studio / 远端操作）
        │
        ▼
pool 网关（每个安装根唯一一个，目录为 pool/，状态为 pool/gateway.json）
        │  按 tree_fp 路由到执行者
        ▼
执行树（同根多棵，平等，可同时运行）
```

树之间**不互连**：不支持树与树直接连接，也不支持绕过网关直连某个树进程。同根多棵树
在同一个网关下各自建立执行者、租约与工作目录，互不排斥。

> 状态：草案，中文首次成文，尚无英文冻结件；不作为冻结规范依据，条款待与实现核对后定稿。
> 起草日期：2026-12-11　依据：`docs/OPERON_TECH_REPORT.md` §2.1 与附录 A.1–A.3、附录 C。

本文约定一次安装在磁盘上的归属与生命周期：装在哪、怎么装、怎么删、坏了怎么查。文中「报告」
均指 `docs/OPERON_TECH_REPORT.md`；报告未写明、本草案无法核实的条款一律标「待定」，不填推测值。

## 1. 范围

- 管：安装根的布局——固定根 `root/`、版本树 `versions/<name>/`、工作区 `workspace/`（与 `versions/` 并列）、唯一的池网关 `pool/`、运行登记 `run/`，以及注册表 `trees.json` 的多树记录。
- 管：树目录的删除、安装根的整体搬移与卸载（删整个安装根）。
- 不管：`current` 链接。安装器的 junction 属于另一个产品，本协议不定义、不改选、不依赖它；树无「当前」概念。
- 不管：算子语义与算子声明迁移（见算子 SDK 协议 `OPERATOR-SDK-v4.md`）。
- 不管：槽内文件布局、导入白名单与 step I/O（见运行槽协议 `SLOT-ABI-v1.md`）。
- 不管：胶囊内部布局、计划与回执链（见胶囊清单与回执状态协议）。

## 2. 术语

- 安装根（installation root）：用户指定的一个目录，一次安装的全部内容都在它下面，从安装到卸载为一个生命周期（报告 §2.1）。
- 固定根（fixed root，`root/`）：安装根内跨版本共享的部分，安装不替换、删树不删除，只有卸载才清除（报告 §2.1、A.1）。
- 版本树（version tree，`versions/<app_version>-<tree_fp>/`）：一份可执行的应用副本，装一份存一份、可多棵并存（报告 §2.1）。
- 工作区（workspace，`workspace/`）：用户数据所在层，与 `versions/` 并列、不属于任何一棵树，安装器只创建空目录（报告 §2.1、A.3）。
- 注册表（registry，`trees.json`）：树身份与安装信息的权威记录；每棵树的记录只有身份与安装信息（`tree_fp`、`name`、`root_fp`、`version`、`payload_tag`、`payload_sha256`、`path`、`created_at`、`installed_at`、`source`、`bytes`），没有状态字段，也没有指向「当前树」的字段（报告 A.1、A.2）。
- 树指纹（tree_fp）：树的唯一身份，按 `tree_fp = "tf-" + sha256(安装根指纹 + "\n" + 应用版本 + "\n" + 安装时间戳)[:32]` 算出，安装时间戳为 UTC ISO-8601 微秒。安装根指纹按 `"root:" + sha256("root-v1\n" + 规范化根路径 + "\n" + 根 ID)[:32]` 算出，由根路径与根 ID 共同决定，gateway 与树共用同一个根身份；根 ID 存于 `<root>/data/root_id`，旧根若只有 `data/machine_id` 则沿用其值、不重新生成。同一版本因此可在同一根下装多棵：时间戳不同，`tree_fp` 就不同，同 payload 不再去重。`install_uuid` 仍写入 `installation.json` 作审计字段，但不再参与 `tree_fp`（报告 A.2）。
- 池网关（pool gateway）：每个安装根**唯一**的调度与准入入口，目录为 `pool/`，状态为 `pool/gateway.json`；客户端只连它，不连树。
- 运行绑定（run binding）：一次 run/heartbeat/回执显式记录 `tree_fp`；树不是可选项之外的路由来源，禁止「按版本」或「按当前树」决定路由。

## 3. 布局与不变量

- `root/` 必须是安装不替换、删树不碰的部分，报告称其为「最小不可替换单元」；禁止在版本树内再建 `root/`——要隔离就换另一个安装根（报告 A.1）。
- 版本树名必须唯一：同一安装根下每个 `versions/<name>` 只对应一棵已注册的树；树的身份是 `tree_fp` 而不是目录名，解析器必须读树内的 `installation.json`，禁止从目录名推断身份（报告 A.2）。
- **树全方面平等**：已安装的树没有 `active`/`retired` 之类的状态，也没有「当前树」；任意一棵都必须能被列出、校验、运行、删除，同一版本的多棵树**同时存在且可同时运行**，互不排斥（报告 §2.1）。
- 同一版本重打 payload 的两棵树必须由 `tree_fp` 区分并允许并存；重复安装同一 payload 不是幂等复用，而是新装一棵树（新的安装时间戳产生新的 `tree_fp`），多棵同等可用、互不覆盖（报告 §2.1）。
- 运行必须绑定一棵树：`operon run … [--tree <tree_fp>]`，HTTP/Web 运行接口在 body 里给 `tree_fp`；只装一棵树时可省略（自动选唯一一棵），装了多棵而没有给 `--tree` 时必须报 `tree_required` 并列出可用树。禁止再出现「版本/当前树决定路由」的写法。
- 运行时必须隔离到树：进程登记 `run/processes/<tree_fp>.json`、租约 `run/trees/<tree_fp>.lock` 按 `tree_fp` 分开；网关内部执行者、租约、工作目录与准入记录按 `(tree_fp, run_id)` 区分。同版本两棵树因此不会互相覆盖 worker、工作目录或准入。
- 网关必须唯一：一个安装根只有一个 `pool/` 网关，禁止「每棵树一个网关」或树与树直连；树不是网络端点。
- 派发选树按能力、不按状态：`target=self`（发到本根网关）时，由网关按槽 ABI、环境与资产就绪从本根可执行的树中选一棵，并把选中的 `tree_fp` 显式写进回执与作业记录；派发到网关自身时不出网。显式 `--tree`/body `tree_fp` 优先于能力选择，两者不得混淆。
- 工作区必须不随版本树替换而丢失：`workspace/` 与 `versions/` 并列；安装器必须以「只建空目录」的方式处理它，禁止搬动、读取或删除既有数据（报告 §2.1、A.3）。
- 安装根可整体搬移：旧树保留原 `tree_fp`，不因根路径变化重算；搬移后的新装树用新根路径算出的根指纹。搬移后注册表里 `path`、`install_root` 字段如何重写——待定（报告 A.2）。
- 固定根必须跨版本共享：同一安装根下所有树共用同一个 `root/`，依赖与资源因此是根级的；槽必须随树（`versions/<name>/slots/`），禁止设根级槽（报告 A.1）。
- 安装根识别必须两事实同时成立：`trees.json` 与 `root/installation.json` 都在才算「用过的合法安装根」；只有其一或都没有，必须按新安装根处理（报告 A.1）。

## 4. 安装流程

报告 A.3 的顺序；安装不得启动或终止任何进程。

1. 识别安装根：`trees.json` 与 `root/installation.json` 都在 = 用过的根，否则 = 新根（报告 A.1、A.3）。
2. 新根必须先过准入，任一不满足即中止，错误为 `install_path_conflict`（「安装路径不可用」）：路径只含 ASCII 且非 UNC；`trees.json`、`versions`、`root`、`assets`、`pool`、`run`、`workspace` 七个次级名一个都不能已存在（报告 A.1）。
3. 建/确认 `root/` 结构，把随包的 payload 资产落到 `assets/`（报告 A.1、A.3）。
4. 解包到暂存目录 → 校验 → 原子改名成 `versions/<name>/`（报告 §2.3）；暂存目录的路径、命名与清理时机——待定。
5. 计算 payload 摘要、安装时间戳（UTC 微秒）、安装根指纹与 `tree_fp`，生成 `install_uuid` 作审计字段，写本树 `installation.json`（报告 A.3）。
6. 注册 `trees.json`：只追加这棵树的身份与安装记录，不写 state/current，也不改选任何指针。读旧 `trees.json` 时必须忽略 state/current 字段，不迁移、不报错（报告 A.2、A.3）。
7. 失败必须不留半棵树、不留「装了一半」的注册项；写入必须走「写临时文件 → fsync → 回读比对哈希 → 原子 rename」，比对不过即中止（报告 §2.3、A.13）。除准入错误 `install_path_conflict` 外，各步失败码——待定。

## 5. 删除与卸载

- 删一棵树（`operon tree remove <tree_fp> --confirm <tree_fp>`）：任何树都可删，不要求 retired，也不存在「删完重选 current」。若该树仍有存活进程、租约或未完成 run，默认必须以一句话拒绝并列出仍在运行的东西；`--force` 才允许删除，并必须记录一条警告。
- 删树的顺序必须为：停该树的 server / MCP adapter / endpoint → 摘启动器与快捷方式 → 删 `run/processes/<tree_fp>.json`、`run/trees/<tree_fp>.lock` → 删 `versions/<name>` → 摘 `trees.json` 记录；`root/`、`assets/`、`pool/`、`workspace/` 与其它树必须不动（报告 A.3）。
- 删最后一棵树：必须允许；剩余为空时安装根必须保留（`root/`、`assets/`、`workspace/`、`pool/` 仍在），禁止询问或连带删根（报告 A.3）。
- 卸载（`operon uninstall` / 安装器）：必须删除整个安装根（所有树 + `versions/` + `root/` + `assets/` + `pool/` + `run/` + `workspace/` + `trees.json`）；前置条件是该安装根下没有任何树在运行，否则拒绝并列出；必须经过一次确认对话框，逐项列出将丢失的回执、胶囊、库、环境与工作区；`--keep-workspace` 只保留 `workspace/`（报告 A.3）。
- 卸载不是「删一棵树」的变体，也不是删除的权限扩张；其作用域必须显式给出（报告 §2.3、A.3）。

## 6. 自检

- 默认自检必须只读：不动任何一个字节，只产出 finding（报告 A.13）。
- 自检必须以 `root/layout.json` 为基准：先比对存在性，再校验内容；清单本身不可解析即视为根损坏（报告 A.13）。
- 结果必须是 `{"status":"ok|degraded|broken","findings":[...]}`，退出码 `0`=ok、`1`=degraded、`2`=broken；`broken` 必须在启动时拒绝并报 `install_root_corrupt`（报告 A.13）。
- `--repair` 可修（都必须能从更可信来源重建）：缺的空目录、`staging/` 与 `trash/` 残留、缺失或损坏的 generation、`selfcheck.last.json` 本身（报告 A.13）。
- `--repair` 不可修，只报：`trees.json` 不可解析、`trees.json` 与磁盘树目录不一致、`root/installation.json` 冲突、payload/库/回执/`root/keys`/用户数据被改（报告 A.13）。
- 修复必须走「先 staging 再原子换入」，失败整体回滚，禁止删除用户数据（报告 A.13）；修复的退出码与重复执行的幂等性——待定。

## 7. 兼容性

- 兼容性必须只由协议 major 决定：`SLOT_ABI`、`CAPSULE_SCHEMA`、`REMOTE_PROTOCOL` 三个版本标识界定协议面；升级任一侧不必同步另一侧，只要双方声明的协议 major 相同（报告 §1.2）。
- 协议 major 不一致：不得执行；具体在哪个检查点拒绝、用什么失败码——待定。
- 槽 ABI 不一致：按运行槽协议 `SLOT-ABI-v1.md` 的既有错误码 `slot_abi_violation` 记录；本草案不复述其判定条件。
- SDK 代际不一致：胶囊不携带 SDK，槽自带 SDK 切片；v4 描述符上声明的语言包保持 `minimum_sdk: "3.5.0"`（`OPERATOR-SDK-v4.md`）。SDK 代际与槽 `slot_version` 不一致时的行为——待定。
- 应用版本不一致不得 gate 执行：只告警并记录 `executed_by`（报告 §1.2）。
- 槽必须随树、禁止根级槽；旧布局（`data/slots/`）必须不识别、不迁移（报告 A.1）。

## 8. 未定条款

1. 暂存目录的路径、命名与清理时机（§4 第 4 步）。
2. 安装各步（解包、校验、改名、注册）失败时的对外失败码清单，除 `install_path_conflict` 外一律待定（§4 第 7 步）。
3. 安装根整体搬移后，`trees.json` 中 `path`、`install_root` 字段是否重写（§3）。
4. 同一安装根上并发安装两棵树时的互斥方式，以及 `trees.json` 写入的原子性保证（报告 A.3 只写「同一事务」，未写锁）。
5. 删树时除 `run/processes/<tree_fp>.json`、`run/trees/<tree_fp>.lock` 外，`run/`、`pool/` 下其它关联记录的清理边界（§5）。
6. `--repair` 的退出码与重复执行的幂等性（§6）。
7. 协议 major、槽 ABI、SDK 代际三者不一致时的失败码与提示文案（§7）。
8. 术语分歧：本草案 §3 沿用报告 §2.1 与 A.1 的「固定根 / 最小不可替换单元」，初稿曾把 `root/` 写作「最小可替换单元」，定稿前必须统一（§3）。
9. 多安装根并存时，产品如何发现并列出其它安装根（报告只说「可以有多个、不建议」，未写发现机制）。
10. 树指纹对外的展示与校验入口（报告只给算式，未给查询接口）。
11. 能力派发（§3）的排序与回退规则：多棵可执行树同时满足能力时按什么排序、选中的 `tree_fp` 是否允许调用方审计后重排——待定。
