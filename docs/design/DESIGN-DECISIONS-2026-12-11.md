# 设计决策记录（D1–D50，历史材料）

> **来源与性质**：本文件从技术报告迁出，是历史材料。原文是 `docs/OPERON_TECH_REPORT.md`
> 的"第二部分 裁决与理由（D28–D50）"、§2.15 决策表与冻结行为规范第 22 节。2026-12-11
> 按用户指令把决策记录从技术报告中剥离：报告正文改为只讲设计、协议与测试，逐条裁决、
> 证据盘点、"仍需拍板"清单与验证矩阵全部移到此处归档。
>
> **读法**：D 编号是稳定的历史标号，后文只在追溯时引用。技术报告正文不再出现 D 编号；
> 需要看某条结论的证据与落点时回到本文件。冲突时以冻结协议原文为准（见报告第三部分）。
>
> **状态**：D1–D27 为 2.5 冻结期间的决定（多数已被协议文本吸收）；D28–D50 为 2026-12-11
> 这一轮的设计决定，其中 D41–D50 是对 D28–D40 的补充与修订。2.6 重签清单见第 3 部分
> 第 14 节，只有十三句。

## 索引

### D1–D27（2.5 冻结期间）

逐条内容见第 1 部分表格；展开叙述见第 2 部分（冻结行为规范第 22 节原文）。

### D28–D50（2026-12-11）

| 编号 | 主题 | 本节位置 |
| --- | --- | --- |
| D28 | 安装记录：一份记录回答一个问题（根级存储记录 / 树级身份记录） | 第 3 部分 §1 |
| D29 | 槽只存在于树内（`versions/<name>/slots/`） | 第 3 部分 §2 |
| D30 | 评分只有 `compute_score`，准入不是分数 | 第 3 部分 §3 |
| D31 | 一个错误码：`resource_missing` | 第 3 部分 §4 |
| D32 | 库版本号单一来源 | 第 3 部分 §5 |
| D33 | 树身份与运行记录：一个解析器、一个记录、一个发布者 | 第 3 部分 §6 |
| D34 | 卸载作用域必须是显式的 `tree_fp` | 第 3 部分 §7 |
| D35 | 回执：写者、读者、权限 | 第 3 部分 §8 |
| D36 | 执行器密钥：一个生成点、一个存储 | 第 3 部分 §9 |
| D37 | 库安装产物：wheel 装、zip 恢复 | 第 3 部分 §10 |
| D38 | 文档里的数字与示例由生成物提供 | 第 3 部分 §11 |
| D39 | 稳定数据根改名：`data/` → `root/` | 第 3 部分 §12 |
| D40 | 运行历史按树分区 | 第 3 部分 §13 |
| — | 2.6 重签清单（只有十三句） | 第 3 部分 §14 |
| — | 审计发现 → 裁决映射 | 第 3 部分 §15 |
| — | 验证矩阵（本轮新增/改写的测试） | 第 3 部分 §16 |
| — | 仍需拍板 | 第 3 部分 §17 |
| D41 | 树生命周期：任意树可删、`current` 自动改选、五个名词定名 | 第 3 部分 §18 |
| D42 | 删除与卸载的分界（修订 D41 第 3、4 条） | 第 3 部分 §19 |
| D43 | 自检与修复（integrity check） | 第 3 部分 §20 |
| D44 | 余量是查询期采样，同树自执行与跨树同源 | 第 3 部分 §21 |
| D45 | 名词统一：只保留 capsule（胶囊） | 第 3 部分 §22 |
| D46 | 资产库治理：本机独占目录、只读共享、连接方式定能力 | 第 3 部分 §23 |
| D47 | 远程安装与升级：本机作源，SSH 推送，只装一棵最新的树 | 第 3 部分 §24 |
| D48 | 权限模型：只认文件权限，不设管理员与第二套认证 | 第 3 部分 §25 |
| D49 | 池改为派发网关：owner 不选树，胶囊经网关落到共享工作区 | 第 3 部分 §26 |
| D50 | 资产安装清单：先发布清单，再预置库 | 第 3 部分 §27 |

---

## 第 1 部分 D1–D27 索引（原技术报告 §2.15）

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

## 第 2 部分 2.5 冻结期间的决定（冻结行为规范第 22 节原文）

> 这是 2.5 签署时写进规范正文的决定列表。它与第 1 部分的索引表同源，展开程度不同；
> 两处并存只为保留原文。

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

---

## 第 3 部分 D28–D50 逐条（原文）

> 以下沿用旧报告第二部分的节号与措辞：§0 裁决总表、§14 2.6 重签清单、§17 仍需拍板
> 都原样保留。证据里的行号以当时的工作树为准，文件结构若已移动，以代码为准。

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
| D45 | 名词统一 | 只保留 `capsule`（胶囊）：`sandbox_id`→`capsule_id`、`SANDBOX_SCHEMA`→`CAPSULE_SCHEMA`、`/api/v1/sandboxes`→`/api/v1/capsules`、`workspace/sandboxes/`→`workspace/capsules/`、`sbx1_` 保持不变（D45 迁移不采纳） | 否 |
| D46 | 资产库治理 | 位置在初始化安装根时显式指定（无环境变量、无默认值）；目录归应用独占；读写删一律＝文件权限，HTTP/CLI/MCP 适配器能力一致（D48）；链接不审逃逸；本机预装 + 三档回收 | 是（`ASSET-MANIFEST-V1` 2 处） |
| D47 | 远程安装与升级 | 只走 SSH；本机作源，**只推整树 payload，资产库不推**（目标机自己装）；一次一棵、取 `version_key()` 最高；不降级；旧树保留；远端可自连 GitHub 拉树 | 否 |
| D48 | 权限模型 | 只有文件权限：能操作库目录（同 OS 账户）就是管理者，读/写/删一样；不设 token、角色、IPC 校验；网络客户端以应用账户执行、默认仅回环；写操作在应用进程内串行 | 否 |
| D49 | 池改为派发网关 | 池是安装根唯一的远端入口：接 capsule → 选树 → 唤起已装的树 → 收字节 → 安全解压进共享 `workspace/capsules/` → 通知执行；owner 不再选树、不再直连树投递胶囊 | 是（`REMOTE_PROTOCOL` 入口与 dispatch/transfer 消息） |
| D50 | 资产安装清单 | 新增 `asset-plan/1`（`<assets_root>/asset-plans/<origin.kind>-<origin.name>-<plan_id 前 16 位>.json`）：先发布清单、远端预置回报 `plan_ready|plan_missing|plan_entry_mismatch|plan_stale`；条目只引用签名清单（不复制 urls），状态归入 `needs_assets`，验收复用 CF-2/8/18 | 否 |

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
| `POST /api/v1/libraries/install` | **只收 `.whl`（整库或单算子 wheel）** | 解包到 staging，复用既有 install/source identity 登记 |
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
| 7 | 2.5 冻结行为规范 §1/§6/§7.2、`RECEIPT-STATE-v1.md`、`CAPSULE-MANIFEST-v1.md` §1、`REMOTE-CAPSULE-v1.md` 等 | `sandbox` / `sandbox_id` / `sandboxes/` / `sbx1_` / `SANDBOX_SCHEMA` / `/api/v1/sandboxes` | `capsule` / `capsule_id` / `capsules/` / `sbx1_`（前缀不变，D45 不采纳） / `CAPSULE_SCHEMA` / `/api/v1/capsules`；文件改名 2.5 冻结行为规范→`capsule-spec.md`、`test-spec-sandbox.md`→`test-spec-capsule.md` |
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
  `/api/v1/capsules`；`workspace/sandboxes/` → `workspace/capsules/`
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

**裁决。** 新增 `asset-plan/1`（`<assets_root>/asset-plans/<origin.kind>-<origin.name>-<plan_id 前 16 位>.json`）：由已签名清单 + lock，或胶囊 manifest 的
`required_dependencies`/`required_resources` 派生（`capsule.accept` 的 `required_assets[]` 不进入 plan）。
条目只存引用与选择器（id/version/kind/platform/sha256/size/unpack 与 `manifest.key_id`/`seq`），**不复制
urls**；`plan_id = sha256(JCS(文档去掉 plan_id 与 created_at))`。`assets plan build|publish|list|show|remove|prepare|verify-catalog`
本地（写命令以 `--store` 指定库根）；`remote assets plan publish` 与目标端 `assets plan import` 随 M5。
prepare 从签名清单重新解析地址并逐条断言；状态 `plan_ready|plan_missing|plan_entry_mismatch|plan_stale`（`floor.json` 判定待 A19），缺失与过期归入
冻结语义 `needs_assets`。不新增 CF 编号（§18 约束）：验收复用 CF-2（签名）、CF-8（污染）、CF-18（计划新鲜度）。
协议字节不变；plan 是管理面元数据，属 D47 的显式例外；落盘走库根 `flock` 单写者。

理由：把"要什么"从运行期胶囊提前抽出来，远端才能在 owner 到来前预置并回报缺口；地址与校验值留在清单里，
plan 只引用不复制，信任边界不变。前置（当前无代码）：`installation.json.assets_root` 记录与读取器、
`store.json` 认库、store 锁，随 M1c 一起补（§5.3 A-2）。
