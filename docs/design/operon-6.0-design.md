# Operon 6.0 运行设计

状态：6.0.0 设计基线（2026-12-10）。与 `sandbox-capsule.md`（2.5）冲突时，以其修订版为准；
本文件把“固定根、依赖、资源、槽、代理、准入”的定义收敛到一处，供实现与审计引用。

## 0. 名词（规范性定义，全文只用这套词）

| 词 | 定义 | 存放位置 | 是否参与评分 |
| --- | --- | --- | --- |
| 计算资源 compute | 硬件容量：CPU 核、内存、GPU、磁盘余量、最大并行数 | 运行时事实，来自 heartbeat | 是，唯一评分来源 |
| 依赖 dependency | **Python 包**及其版本闭包（名称、版本约束、wheel 摘要），由 `environment.lock.json` 固定 | `<fixed-root>/data/environments/<env_id>/`（venv + lock） | 否，准入前置条件 |
| 资源 resource | **业务数据**：数据库文件、模型权重、参考基因组等用户数据对象，带 id/digest | `<fixed-root>/data/resources/<resource_id>/` | 否，准入前置条件 |
| 槽 slot | SDK ABI 包 `operon_sdk`（ABI、版本、digest） | `<fixed-root>/versions/<name>/slots/<slot_id>/` | 否，准入前置条件 |
| 资产 asset | 发行物：算子 provider wheel、解释器构建、清单、内置种子 | `<fixed-root>/assets/`（只读）与 `data/library/` | 否 |
| 环境 environment | 解释器 + 依赖闭包 + 槽的组合，具名 | `data/environments/<env_id>/` | 否 |
| 代理 executor | 接收 capsule 并执行 step 的树；任何树都可以是代理 | 无固定目录 | 否 |
| 所有者 owner | 创建 sandbox、提交 capsule 的树 | 无固定目录 | 否 |
| 沙箱 sandbox | 一个 capsule 的运行实例 | `data/history/runs/<run_id>/` | 否 |
| 回执 receipt | 执行事件流 + anchor | run 目录下 `events.log` / `anchor.json` | 否 |

“环境评分/依赖评分/资源评分”这些词在本设计里不存在。评分只有 `compute_score`
（计算资源余量），依赖、资源、槽是**能不能当代理**的准入事实。

## 1. 固定根

固定根是**机器上的一个应用根**，不同固定根互相隔离（多装即多根）。

```
<fixed-root>/
  trees.json                    # 树注册表（唯一权威）
  current -> versions/<name>    # junction / symlink，便于查找，不是身份
  versions/<app_version>-<tree_fp>/   # 每棵树一份完整应用（不可变，升级新增）
  assets/                       # 发行资产：算子包 wheel 缓存、解释器构建、清单、内置种子
  data/                         # 所有树共享的稳定数据根（安装/升级不替换）
    (本树安装记录见 versions/<name>/installation.json)
    library/                    # 已安装的 operator provider（wheel 安装结果）
    slots/<slot_id>/operon_sdk/ # 槽：operon_sdk 包 + slot.json {abi, version, digest}
    environments/<env_id>/      # 依赖：venv + environment.lock.json + interpreter.json
    resources/<resource_id>/    # 资源：resource.json {id, kind, digest, files} + 数据文件
    workspace/                  # owner 工作区（隔离根默认指向它）
    history/runs/<run_id>/      # 回执：events.log + anchor.json
  pool/                         # 机器级 pool broker 状态（state.json、secret）
  run/                          # 运行态：<tree_fp>.endpoint.json、<tree_fp>.lock
```

规则：

- 同一固定根下所有树共享 `data/`；因此依赖、资源、槽是**根级**的，不是每棵树各一份。
  要隔离就使用另一个固定根（另一份安装），而不是在树内再建 `data/`。
- `versions/<name>` 只放代码与发行资产，`data/` 是安装/升级绝不替换的部分。
- 安装器探测固定根：存在 `trees.json`、`ersions/<name>/installation.json` 或 locator 才视为已存在；
  缺失则创建上表默认结构，并把 payload 内置资产（算子库种子、资产清单、解释器清单）落到
  `assets/`，然后才启动第一棵树。服务启动做同样的 probe/create，`data/` 缺失时补齐空目录。
- locator `<APP_ROOT>/operon-install.json` 只写 `{schema_version:1, isolated:true,
  profile_id, product, home}`；数据位置永远由固定根决定，locator 不含路径。

## 2. 树身份

`machine_id` 在固定根创建时生成并持久化；`install_uuid` 每次安装生成，写入该树的
`ersions/<name>/installation.json`（注意：是根级 data 里的 installation.json，记录“本次安装”）。

`tree_fp = "tf-" + sha256("tree-v1\n" + machine_id + "\n" + install_uuid)[:32]`

`tree_fp` 是唯一身份；`versions/` 下的目录名是 `<app_version>-<tree_fp>`，仅作展示，
`trees.json` 的 `path` 才是权威。没有 machine fingerprint、application fingerprint 等第二身份。

## 3. trees.json

```
{schema:"operon-trees/1", host_id, fixed_root, machine_id,
 trees:{<tree_fp>:{tree_fp, path, version, state, os, arch,
   compute:{free_cpu, free_mem_mb, gpu_count, disk_free_mb, max_parallel},
   node_ids:[], public_key_b64, exposed_port, updated_at, last_used_at}}}
```

- `state` ∈ `active | retired | revoked | unregistered`。
- `compute` 是最近一次 heartbeat 的余量快照；没有依赖/资源/槽字段，那些通过
  `readiness` 查询在提交时确认（§6）。
- 一个固定根一台机器；`host_id` 用于远端池去重，不参与身份。

## 4. 安装、升级、卸载

- **安装**：探测/创建固定根 → 建 `data/` 结构 → 写 payload 到
  `assets/` → 解压到 `versions/<name>` → 生成 `install_uuid` 与 `tree_fp` → 写根级
  `ersions/<name>/installation.json` → 注册到 `trees.json` → 切 `current`。不启动、不杀任何进程。
- **升级**：同上新增一棵树；旧树标 `retired`，目录保留；`current` 指向新树。运行中的树
  不受影响（D19）。
- **卸载**：只删除“调用它的那棵树”——终止该树 `versions/<name>` 下的进程，删该树目录、
  `trees.json` 条目、其 shortcuts/注册表项；`data/`、其它树、`assets/` 不动。
- **删除旧树**：`tree forget --delete <tree_fp>` 是唯一入口，要求 `state=retired`、路径在
  `versions/<name>`、非 current、无 endpoint/lease、无运行进程；否则 409/404。
- 并发：每棵树独立启动；同一棵树重复启动被 `run/<tree_fp>.lock` 拒绝
  （`tree_instance_running`）。没有机器级锁。

## 5. 沙箱构建（owner）

`POST /api/v1/sandboxes`（本地）从 capsule 物化 plan 树、建 run 树、写 requirements，
状态 `prepared`。创建阶段**只声明，不校验**：owner 可能没有任何槽/依赖/资源。

Capsule 元数据（由 `operon/capsule/build.py` 生成）：

| 字段 | 含义 | 元素 |
| --- | --- | --- |
| `required_slots` | SDK ABI 需求 | `{abi, min_version, sdk_sha256}` |
| `required_dependencies` | Python 包需求 | `{name, version_spec, wheel_sha256}` |
| `required_resources` | 业务数据需求 | `{resource_id, digest, bytes}` |
| `required_compute` | 硬件需求（可选） | `{cpu_cores, mem_mb, gpu_count, parallel}` |

## 6. 提交与代理准入

提交是 owner → executor 的显式请求（`executor_tree_fp` 必填；自动选择见 §7）。
executor 按**固定顺序**检查，全部通过才接收：

1. **槽**：`required_slots` 每一项都能在 `versions/<name>/slots/` 找到 `abi` 与
   `min_version` 满足、`sdk_sha256` 匹配的槽。失败 → `slot_missing` / `operator_abi_unsupported`。
2. **依赖**：`required_dependencies` 每一项都能由本地已物化的 environment 满足
   （名称+版本约束在 lock 内、wheel 摘要一致）。失败 → `dependency_missing`（列出缺项）。
3. **资源**：`required_resources` 每一项都在 `data/resources/<id>/` 且 digest 匹配。
   失败 → `resource_missing`（列出 id/digest）。
4. **计算资源**：`required_compute` 不超过当前余量（cpu/mem/gpu/parallel）。失败 →
   `compute_insufficient`；这一步只决定“现在能不能跑”，不参与排序。

任一步失败都返回 409，带 `missing_slots`、`missing_dependencies`、`missing_resources`、
`compute` 四个数组（可为空），不下载、不入队、不部分接收。全部通过则记录
admitted snapshot（slot/dependency/resource 的 digest 集合），运行期不再解析或降级。

**准备代理**：当目标代理缺少槽/依赖/资源时，用户通过接口在**指定代理的固定根**准备，
而不是回退到别的代理：

- `POST /api/v1/executor/prepare/slots` `{abi, version, digest}` → 从 payload/资产落槽。
- `POST /api/v1/executor/prepare/environments` `{environment_lock}` → 在 `data/environments/`
  建 venv 并校验。
- `POST /api/v1/executor/prepare/resources` `{resource_id, digest, files}` → 落
  `data/resources/<id>/`，校验摘要。

这些端点是 executor 本地面（local API / 所有者授权的 agent token），不在公网池路由上。
准备完成后重新提交即可。

## 7. 评分与代理选择

- 代理评分**只有** `compute_score`：
  `compute_score = 100 * min(free_cpu/required_cpu, free_mem_mb/required_mem_mb, gpu_free/required_gpu, free_parallel/required_parallel)`，
  饱和到 0–100；`required_*` 来自 `required_compute`，缺省时用 1 核/1 GB/0 GPU/1 并行。
  没有依赖、资源、槽的分数。
- 选择顺序：先按 §6 的 readiness **过滤**（不满足的候选直接不可选），再取
  `compute_score` 最大者，同分取最近成功，再同分取 `tree_fp` 字典序。
- 候选不足时 UI 明确提示“没有满足槽/依赖/资源的代理”，并提供 §6 的准备入口；
  不静默降级到 owner 本机或其它代理。
- 远端池的 `tree_info` 只返回 `compute_score` 与 `os/arch/node_ids`，不返回依赖/资源清单；
  readiness 由提交时的 409 详情给出。

## 8. 回执

- executor 每个 step 结束追加签名事件到 `data/history/runs/<run_id>/events.log`；
  字段：`v,seq,ts,run_id,sandbox_id,stage,node_id,attempt,state,epoch,input_sha256,
  output_sha256,tree_sha256,prev_sha256`；`signature` 覆盖 `JCS(event minus signature)`。
- `anchor.json` 记录 `capsule_id,epoch,holder,head_seq,hash`；追加前在锁内做 epoch CAS，
  `head_seq` 必须与文件尾一致，事件文件短于 anchor → `receipt_truncated`，不静默修复。
- owner 通过 executor 的 `receipt_query`（POST）按 `from_seq` 拉取 `receipt_delta`，
  按 `origin == owner.tree_fp` 过滤后写入自己的 run 历史；executor 不回读 owner 文件。

## 9. pool 与授权

- 每个固定根一个 broker（`operon/pool_broker.py`），是 `pool/state.json` 唯一写者：
  `{schema:"operon-pool/1", epoch, trees:{tree_fp:{endpoint:{host,port,token}, state,
  leases, aliases}}, assets:{asset_id:{digest, path}}, updated_at}`。
- owner 的写侧密码在 `pool_state_token` 文件（0600），启动时抄给 broker；`POST
  /api/v1/pool/trees` 用该密码（local only）。
- `pool:control` 是 network grant（D21a/D25）：owner 显式授予某个连接方后，该方可对
  owner 的 pool 做 `query/admit/logs`；只读查询、准入不执行，默认无权限。

## 10. 平台适配层

平台差异只允许出现在以下边界，业务状态机不分支：

- 桌面壳（窗口、托盘、WebView）、`ui` 相关错误在调用点返回普通平台错误；
- 路径与文件系统（junction/symlink、只读位、大小写）；
- 进程与信号（终止、等待、子进程树）；
- 快捷方式/注册表（仅 Windows）；
- 本地端口与代理注入。

同一套路由、协议、状态机在 Windows/Linux/macOS 上运行；Linux 有 UI 或 Windows 无桌面时，
代码路径相同，只是调用结果不同。

## 11. 接口面

- HTTP 133 路由：`version`、`compute/nodes`、`envs`、`libraries`、`plugins/install`
  （仅 .whl）、`sandboxes`、`pool/*`、`trees`、`receipts/*`、`settings/network`、
  `updates/check|apply`、`large-resources/*`。
- MCP 151 工具；CLI 32 个可见子命令（`tree` 隐藏）。
- 本地运维面：`tree list|activate|set|forget`、`executor/prepare/*`（§6）。

## 12. 失败语义与不变量

1. 安装/升级不停止、不杀、不碰运行中的树；卸载只终止被卸载树。
2. 已安装的树不被隐式删除；只有 `tree forget --delete` 能删 retired 且确认无运行。
3. 提交全有或全无：缺槽/依赖/资源/计算任一即 409，无部分接收。
4. 回执只追加；截断拒绝；epoch 冲突拒绝；签名/链任一失败即拒绝该段。
5. `data/` 是最小不可替换单元：升级不替换，卸载不删。
6. 评分只有 compute_score；依赖/资源/槽是准入事实，不是分数。
7. 平台差异只在适配层；没有能力开关，没有第二种运行状态。

## 13. 决策记录

- D19 多树共存、升级不删旧树、卸载只删调用树、无机器级锁。
- D21 pool broker 单写者、pool_state_token、`pool:control` network grant（D21a 存活语义）。
- D22 胶囊三声明（slot/dependency/resource）+ compute 需求；创建不校验、提交校验。
- D24 单运行状态，无角色分支。
- D26 无能力声明，平台支持在调用点发现。
- D27（本文件）术语与准入顺序：依赖=Python 包、资源=业务数据、计算资源=硬件；
  代理评分只算 compute_score；槽→依赖→资源→计算依次检查；缺项只能到指定代理的固定根准备。

## 14. 6.0.0 未实现（不宣称）

REMOTE 提交/回执/取消线协议（6.1）；回执写侧接线与 owner 拉取客户端；安装器生成
executor 密钥；`env_score` 旧字段在代码中清除；整库旧 ZIP 内部 import 路径删除；
9 条真实 E2E（需 5.13 宿主与 v6.0.0 release）。
