# Operon 6.0 技术报告（主文档）

Status: descriptive master report for 6.0.0. 正文以 `docs/DESIGN-2026-12-10.md`（6.0 设计）为准；
裁决索引见 `docs/DESIGN-DECISIONS-2026-12-10.md`（D28–D48）。冻结协议的优先级仍最高（现役 2.5），
本报告与协议冲突时以协议为准，并在 2.6 重签后回写（重签清单见裁决文档 §14）。
`docs/design/sandbox-capsule.md` 是 2.5 的冻结设计正文，其术语与路径由 §0.1 的对照表过渡。

## 0. 本文档的地位

- 本文件是 6.0 技术事实的唯一文本入口（single text entry point）：读者先读这里，再按 §15
  进入规范（协议/设计）、测试规范（test-spec）与交接（HANDOVER）。
- 规范优先级：frozen protocols > `DESIGN-2026-12-10.md`（6.0 设计）> test-spec > 本报告。
  本报告汇总并派生表述，不覆盖规范；发现矛盾以规范为准，本报告是 bug。
- 6.0.0 以下全部废弃：不兼容 5.x 宿主，不迁移 5.x 工作区与整库；只保留协议级兼容（major 相同即可执行）。
- 派生方向：本报告 → 设计文档（表述与决策索引）→ test-spec → HANDOVER/PRODUCT → 审计。

### 0.1 术语与路径对照

| 2.5 冻结文本 | 6.0 设计 | 依据 |
| --- | --- | --- |
| `data/`（稳定数据根） | `root/`（固定根，不动产） | D39 |
| `sandbox` / `sandbox_id` / `sandboxes/` / `sbx1_` | `capsule` / `capsule_id` / `capsules/` / `cap1_` | D45 |
| `…/data/history/runs/<run_id>/` | `…/root/history/<tree_fp>/<run_id>/`（按树分区） | D40 |
| 安装根内 `assets/` 为资产库 | 资产库在安装根外，位置在初始化安装根时显式指定 | D46 |
| `state: active\|retired` + "永不删除树" | `state: installed\|revoked` + `current`；树可删 | D41 |
| `uninstall` 只删自己装的树 | `uninstall` = 清整个安装根；删树是另一个动作 | D41/D42 |

## 1. 单运行状态（D24）

6.0 只有一个运行状态：**Operon 树**（installed tree）。同一份安装产物、同一个安装根布局、
同一组 HTTP 路由、同一个树注册表；没有 owner 模式与 executor 模式的区分。

- 每棵树都能被要求承担不同角色：own（创建/运行胶囊）、execute（执行胶囊）、serve_pool
  （池准入）、bridge（代理远端）。角色是**请求时的授权与能力**，不是启动模式。
- 能力差异只来自授权（`trees.json` 的 caps/grants）与宿主条件（OS/硬件/资产）。同一台 Windows
  主机可以既是 owner 又是 executor；远端 Linux 树默认只有 execute+serve_pool。
- 限制的呈现：端点返回 403/能力清单显示不可用；不会切换成另一种运行状态。

## 2. 可执行面

- Python 包 `operon`（CLI + HTTP API），桌面壳 `desktop/OperonStudio`（C# WinForms + WPF）。
- HTTP：`/api/v1` 133 条路由（干净归档上 `guard_api` 计数；**数量以生成物为准**，D38）。
  2.5 新增的树/池/回执三组：`/api/v1/trees*`、`/api/v1/pool/dispatch|transfer|status|receipts`、`/api/v1/receipts/{run_id}`；
  6.0 设计同时使用 `/api/v1/capsules`（列表是查询，不是索引，D44）。
- MCP 151 工具（`guard_api` 报告）；CLI 可见子命令数量以生成物为准（`tree` 隐藏），
  设计新增 `selfcheck`（D43）与 `remote install|upgrade|status`（D47）。
- 机器人（本地 UI 代理）与远程桥（`operon bridge run`）都只是客户端。
- **连接方式**（能力由"最后落在哪个 OS 账户的进程"决定，不由协议名决定）：

| 通道 | 落到 | 能力 |
| --- | --- | --- |
| 本机进程（终端 / MCP stdio） | 应用进程（HTTP） | 全能力 |
| SSH（含 SFTP、`ssh -L`） | 目标机 shell | 全能力 = 该账户的文件权限 |
| HTTP REST / MCP over HTTP | 对端 server 进程 | 全能力（含资产写）；默认仅回环 |
| REMOTE_PROTOCOL | 远端工作节点 | 只做执行 |
| 共享文件系统 / 远程桌面 / 批处理调度 | — | 明确不做或不属于 Operon 通道 |

## 3. 安装根、固定根与树生命周期

```text
<安装根 install-root>/            例：%LOCALAPPDATA%\Programs\Operon Studio
  trees.json                        # 树注册表（权威；含 current 指针）
  current -> versions/<name>        # junction/symlink，便于查找，不是身份
  versions/<app_version>-<tree_fp>/ # 应用根：动产，每棵树一份完整应用
  root/                             # 固定根：不动产（installation.json、library/、environments/、
                                    #   resources/、history/<tree_fp>/、keys/、logs/）
  assets/                           # 只读发行资产（随包）
  pool/  run/                       # 可变根：pool broker 状态与 per-tree endpoint/lease
  workspace/                        # 工作区（与 versions/ 并列，D16）
```

- `tree_fp = "tf-" + sha256(machine_id + "\n" + install_uuid)[:32]`；目录名 =
  `<版本>-<tree_fp>`，身份由 `trees.json` 的 `path` 指向，与目录名无关。
- `trees.json`（`operon-trees/1`）记录 `tree_fp/path/version/state/platforms/interpreters/
  dependencies/resources/node_ids/headroom/public_key_b64`；`state` ∈ `installed|revoked`。
- 安装**只新增树**并切换 `current`；旧树保留、可运行，不自动删除。
- **删除树**（D41）：任何不在运行的树都可删，包括 `current`；删 `current` 前先用
  `version_key()` 取"最新安装的最高版本树"当新 `current`，没有树了就询问"是否删除整个安装根"。
  没有"最后一棵树不能删"的特殊规则，最后一棵 = 整个安装根。
- **卸载 = 清整个安装根**（D42）：删所有树、`root/`、`pool/`、`run/` 与注册表条目；要求先没有
  运行中的树。工作区与资产库不在安装根内，默认保留。
- 资产库位置（D46）在**初始化安装根时**指定一次并写进 `root/installation.json`；安装新树只读
  这个指针，不再询问。`trees.json` 与 `root/installation.json` 都只当"已存在"的检测标记。
- 每树端点：`run/trees/<tree_fp>.json`；per-tree 租约 `run/trees/<tree_fp>.lock`，重复启动返回
  `tree_instance_running`。
- 工作区：`<workspace>` 默认是 `versions/` 的兄弟目录（D16），迁移失败只删半成品，不删源。
- **自检**（D43）：安装、升级、树安装、应用启动、HTTP 监听、MCP 连接后各跑一次，失败只报告
  不自动修（修由 `selfcheck repair` 显式触发）；已知失败记 `known_failures` 并以退化为结果
  继续（D44），不再让用户等检查跑完。

## 4. 跨机协作：谁连谁、能做什么、结果怎么回来

先定义两个角色（是一次请求里的身份，不是两种软件，D24）：

- **发起方 owner**：要跑胶囊的那棵树。它提交、它轮询、它验签。
- **执行方 executor**：真正跑 step 的那棵树。它执行、它签名写回执、它不主动找发起方。

**为什么只有一个方向**：发起方常在外网或笔记本，执行方在机房或 NAT 后面；让执行方主动连回来既不
可靠也不安全。所以所有交互都由发起方发起（D21a）。执行方要告诉发起方的事只有一件——把状态写进
自己的树记录与回执，等发起方来取。

一次跨机运行的四步：

1. **提交**：发起方把胶囊（架构、清单、sha256）发给指定的执行方。
2. **执行**：执行方用自己的槽、解释器、资产库跑；它是这次运行唯一的写者，逐行签名写入自己的历史
   （`root/history/<tree_fp>/<run_id>/`），每行带 epoch，防止两个人同时写。
3. **取结果**：发起方定期问 `GET /api/v1/receipts/{run_id}?since_seq=n`，执行方返回增量。执行方
   从不推送、从不回调（2.5 协议 §4.1）。发起方只接受 `origin` 等于自己的行，验签通过才落盘。
4. **判断还活着**：不能靠"没收到新回执"推断失败——安静只表示没有新事件。执行方把心跳写进自己的
   树记录，发起方去查；只有心跳超过三个间隔或传输失败，才把这次运行标为"未知"，绝不静默写成失败。

**连接不等于权限**：连接只是管道，能做什么由授权决定。

| 连接方 | 默认能做什么 | 额外授权后 |
| --- | --- | --- |
| 本机进程、SSH 会话 | 全部（受文件系统权限约束） | — |
| 远程连接应用 | 派发：把胶囊交给 `pool/dispatch`（默认无池控制权） | 可查询池状态与本次运行状态 |

授权是**能力票据**：限定胶囊子集、有效期，只能收窄、不能提权；关闭会话即撤销。

**同一棵树上跑不需要网络**：本树执行自己构建的胶囊时走进程内/本机直连，没有握手、没有传输、
没有轮询，回执就写在同一个目录里（D44）。

## 5. Provider、算子与胶囊

- provider = 发布单元：唯一 `name` + PEP 440 `version`；算子 id 在 provider 内唯一、跨 provider
  可重复，引用一律 `provider/operator`。
- 库（whole library）是内置 provider 的集合；第三方 provider 以 wheel 安装，只收 `.whl`，
  不再接受整库 ZIP（旧入口 410）。
- 算子定义（v3）：Python `defn` + 参数 JSON + 邻接 Markdown + `parameters_file`；作者不写胶囊
  manifest、索引、槽文件；可选声明 `capabilities`。
- 胶囊是自包含构建产物：绑定确切算子文件、参数、输入、环境锁、SDK 摘要；声明
  `required_slots`、`required_dependencies`、`required_resources`、`required_compute`（D22，构建时
  从 slots 与 environment.lock 派生）。胶囊 id = `cap1_` + `plan_sha256`（D45）。
- 创建胶囊只物化与声明，**不做平台/槽校验**；校验发生在提交给 executor 时（admission），按固定
  顺序：槽 → 依赖 → 资源 → 计算余量，失败 409 并带 `missing_slots` / `missing_dependencies` /
  `missing_resources` / `compute` 四个数组（错误码 `slot_missing`、`dependency_missing`、
  `resource_missing`、`compute_insufficient`）。因此"在哪个平台能不能跑"是执行时的结果。

## 6. 执行器与槽

- 执行器（任何安装了 SDK 槽的树）提供 `/api/v1/execution/*`；槽 `versions/<name>/slots/`
  的 ABI 摘要必须等于 capsule 的 `required_sdk_sha256`，否则不运行。
- **同树自执行**（D44）：本树执行本机构建的胶囊就是"owner 自己"，不需要任何远端端点；选型时
  owner 自己也是候选。
- 执行前 admission：槽、依赖（environment.lock 与资产库）、资源、平台；执行中按回执状态机推进
  （queued/running/verifying/committing/done/failed/cancelled）。
- 运行历史：`root/history/<tree_fp>/<run_id>/{events.log,anchor.json,lease.json}`（D40）；executor
  本地签名追加，owner 轮询取回并验证，按 origin 过滤。断流/截断必须显式报 `receipt_truncated`。

## 7. 池

- 一个安装根一个 pool 网关（`operon/pool_broker.py`），`pool/state.json` 唯一写者；写侧密码在
  `pool_state_token`（0600），`POST /api/v1/pool/trees` 只能本机调用。
- **池是唯一的远端派发入口（D49）**：owner 只连 `<服务器>/pool`，`POST pool/dispatch` 带 capsule 摘要与
  `required_*`；网关按 §2.6 选树（不满足 409 四数组），按需唤起**已装的**树（不装树、不改树），
  记租约，回 `upload_url`；owner 传归档到 `pool/transfer/<id>`（`ADAPTIVE-TRANSFER-v1`），
  网关校验 `archive_sha256` 后解压进共享 `workspace/capsules/<capsule_id>/`，通知该树执行。
- 字节不经 owner、也不经树的公网端口；执行与回执仍是树的（`root/history/<tree_fp>/<run_id>/`），
  owner 可经 `GET pool/receipts/<run_id>` 代拉。同树自执行绕开网关。
- **readiness 由网关算、owner 判断**：发起前 `GET pool/readiness` 拿根级（环境/资源/资产）与树级（槽）
  的布尔与缺失数组，**同时回每棵树的 `compute_score`**（展示用，选择仍由网关做）；全绿才 dispatch，
  dispatch 时再按实测校验一遍。
- 网关从不执行任务；日志写 `pool/logs/`，环境安装状态写 `pool/state/<env>.json`。

## 8. 资产库与库安装（D46）

- 资产库在安装根外，位置在**初始化安装根时**由用户指定（无默认值；非交互且未配置则
  `assets_root_required`），写进 `root/installation.json`；装新树只读指针，不再询问。
- 认库不认路径：库根 `store.json`（`store_id`/`store_schema`/`created_at`）合法即接管，非空且非
  库则拒绝（`assets_root_not_store`），空目录才初始化；多个安装根可共享同一库。
- 权限只有一层：文件权限。库目录归应用账户所有；以该账户运行的进程（CLI、MCP stdio、应用自身、
  SSH 会话）都能读、写、删，没有管理员角色、token 或第二套认证（D48）。网络客户端调用的是应用进程，
  能力与命令行一致；默认只监听回环，对外暴露是部署选择。
- 写命令只认登记的库：`assets install|gc|delete` 不接受路径参数，库根只从 `root/installation.json`
  读；换目标只能显式改指针，所以同一账户下的多个库不会被脚本误写串。
- 写操作在应用进程内串行（单写者），这是正确性约束不是权限：配额、租约、journal、回收在同一队列。
- 内容寻址、只读落盘、quota/inode 预检、拒绝符号链接、exec-bit 白名单。
- 安装走**预装**（D46）：本机安装时按签名目录装好；运行期不再联网下载，缺资产即失败并列出缺项。
- 库（operator provider）与资产库分开：库装进 `root/library`，资产（wheels/资源）进资产库；
  6.0 不做 5.x 整库的原地迁移。

## 9. 环境

- 环境库 `root/environments/`：`blobs/sha256/*` 平铺依赖 + `generations/<gen_id>/` 物化 venv；
  `gen_id = sha256(identity)`，同 identity 复用同一 generation；另有 `staging/`、`references/`、
  `journal/`、`leases/`、`locks/`、`trash/`。
- GC 只删显式无引用的 generation，不做按龄回收；`references/` 删空后由 GC 清 generation。
- 缺环境时只报 `not_installed`/`needs_assets`，不自动下载；物化（建 venv）属于写，只有库的
  owner 能做，执行进程只读结果。
- 解释器：Windows 用 `python-build-standalone`，Linux 用系统 python 或 standalone；
  `operon/interpreter.py` 选 3.11，不依赖 `uv`。

## 10. 远端

- 远端树（`operon bridge run`）以 owner 身份连到服务器；服务器只做目录/会话/转发，不伪造消息。
  跨机执行仍由 executor 签发回执、owner 验签。
- **远端执行**走 `REMOTE_PROTOCOL`（握手 → 预留 → 自适应传输 → 安全解压 → 执行 → 回执）；
  远端工作节点只需要槽、可写资产存储与胶囊存储，不需要算子库与 workspace。
- **远端安装/升级只走 SSH**（D47）：只推整树 payload（probe → plan → 传输 → 校验 → staging 原子 rename →
  登记 → 选 `current` → `remote selfcheck`）；**资产库不推**，目标机自己装（`remote assets install` 或人工）。
  一次装一棵、可重复装多棵，`current` 按 elect 取已装最高；升级比较本机最高版本与远端已装版本，本机更低则
  拒绝（`remote_source_older`）；旧树保留，回退 = 切 `current`。远端可直接连 GitHub 拉树（`remote update --apply`）。
  远程树级操作与本地同义（再装树、删树、升级），**唯独不提供卸载**（删整个安装根只在目标机本地做）。
- 连接权限：连接默认无池控制权；派发只走 `pool/dispatch`，由网关选树；授权只授予能力，不提升
  身份，不授予 owner 的树与私钥。
- 单写者：trunk（owner）由安装/升级切换；服务器只读 trunk 的安装树。

## 11. 安全与权限矩阵

| 资源 | 本机进程 / SSH | 连接应用（HTTP/MCP） | executor |
| --- | --- | --- | --- |
| 派发/查询池 | 本树授权 | 可 dispatch（网关按规则选树） | 只读自身运行 |
| 树注册表 | 读写本安装根 | 只读（如授权） | 只读自身 |
| 回执/历史 | 读写本树 | 按胶囊子集 | 只写本树 |
| 资产库 | 读、写、删 | 读、写、删（同一进程，默认回环） | 只读 |
| 安装/升级/删树/卸载 | 允许 | 不允许 | 不允许 |

拒绝一律 403；错误码固定（`pool_permission_required`、`tree_instance_running`、
`receipt_truncated`、`needs_slot`、`assets_root_required` 等），测试按码断言。

## 12. 版本与门禁

- 版本：APP 6.0.0；协议 revision 2.5 现役；槽集合 `3.11/3.12`；Python ≥3.11。
- 2.5 已冻结；设计中的 8 处变化（D27/D29/D30/D31/D39/D40/D41/D45/D46 的表述）需一次 2.6 重签，
  清单见 `docs/DESIGN-DECISIONS-2026-12-10.md` §14；签署前实现按设计、表述按协议。
- 门禁：`check_protocol_status.py`、`check_version_consistency.py --strict`、`guard_api.py`、
  `guard_release.py`、`guard_adversarial.py`、`test_plan_contract.py`、native 106 checks、`release_gate.py`。
- 审批链：A 内容/设计提交 → B approval（重算哈希）→ C freeze；HANDOVER §0 只记录 A/B/C。

## 13. 测试与证据

- Python：`146 passed`（2026-12-10 记录），覆盖资产、胶囊、回执链、树注册/CLI、pool、调度、
  隔离安装、归档解压。已知环境性失败：`test_desktop*`（缺 `frontend/dist`）、
  `test_environment_install_lock.py` 会挂死、`test_isolated_install*`（既有 profile 问题）。
- native：`dotnet run --project tests/native_setup`，PASS 106（installer_sha256 `8248a358…`）。
- 门禁：`check_protocol_status` PASS（approval/design 分提交）、`check_version_consistency --strict`
  PASS、`guard_api` 133 PASS、`guard_release` PASS、50 条对抗用例。
- E2E（9 例 TC-DSK-330..338）：**全部 not_run**——缺 5.13 宿主、无 v6.0.0 release、远端 srv 无 python3；
  不得写成通过。本地 6.0.0 已验证 `/api/v1/version`、libraries、settings。
- 审计：r22 四审计均 FAIL（doc 0 P0/19 P1、code 2 P0/8 P1、test 0 P0/4 P1、plan 2 P0/8 P1）；
  P0 修复已提交，P1 清单见审计报告与台账。

## 14. 已知缺口（诚实清单）

1. 9 条 E2E 未执行；F1–F6 的 Windows 真机回执未取得。
2. 回执写侧（step → `sign_event`）未接线；owner 侧 `receipt_delta` 拉取未实现；REMOTE 提交/回执/
   取消仍是"协议已冻结、实现未接线"（目标 6.1.0）。
3. 安装器不生成 executor 密钥（服务启动时补）。
4. 资产库治理（D46）、自检（D43）、远程安装（D47）为设计已定、待实现项。
5. `env_score` 已从设计删除，代码路径仍在（属于 2.6 清理项）。
6. `pool:control` 跨应用授权已建模，代码路径未全部打通（能力借用不在 6.0 设计内，已从本报告移除）。

## 15. 派生文档

| 文档 | 角色 | 关系 |
| --- | --- | --- |
| `docs/design/protocols/*`（五协议） | frozen 2.5 | 最高优先级；本报告必须服从，2.6 重签后回写 |
| `docs/DESIGN-2026-12-10.md` | 6.0 设计（基线） | 本报告 §1–§11 的表述来源 |
| `docs/DESIGN-DECISIONS-2026-12-10.md` | 裁决索引（D28–D48） | 每条冲突的裁决与重签清单（§14） |
| `docs/design/sandbox-capsule.md` | 2.5 冻结设计正文 | 与 6.0 设计的差异见 §0.1；等 2.6 更名 |
| `docs/design/test-spec-desktop.md` | 桌面用例 | 从本报告 §2/§3/§10 派生 |
| `docs/design/test-spec-sandbox.md` | 胶囊用例 | 从 §4–§7 派生 |
| `docs/coverage/HANDOVER-2026-12-10.md` | 交接与身份 | 从本报告 §12–§14 派生 |
| `docs/coverage/PRODUCT-TECH-REPORT-2026-12-10.md` | 产品报告 | 本报告的产品化版本 |
| `docs/coverage/audit-*.md` | 审计 | 只读证据；结论以 §13 为准 |

变更顺序：本报告 → 设计/协议（改重签）→ test-spec → HANDOVER/PRODUCT → 审计。
