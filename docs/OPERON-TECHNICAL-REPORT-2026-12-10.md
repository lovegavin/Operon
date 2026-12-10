# Operon 6.0 技术报告（单文件版，2026-12-10）

> 用途：给外部评审、同事和你自己审的一份完整技术说明。文中尽量给出文件路径与函数名，
> 便于逐条核对；实现与设计不一致处在 §18 明确列出，不美化。
> 版本：Operon 6.0.0；协议 2.5（2026-12-10 重签）；设计文档 `docs/design/sandbox-capsule.md`。
> 本文是**描述性汇总**，规范上游永远是设计文档与五份冻结协议；本文不产生规范效力，
> 也不声称被设计文档反向引用（此前的派生关系声明由文档审计指出不成立，已不再沿用）。
> 本文取代 `docs/OPERON_TECH_REPORT.md` 与 `docs/PRODUCT-TECH-REPORT-2026-12-10.md`
> 作为对外单文件技术报告。

## 0. 结论先行

1. Operon 6.0 是「一台机器一套应用，装一次可跑多棵树」的形态：安装器在固定根下创建
   `versions/<版本>-<tree_fp>/`，每棵树是同一应用的独立安装实例。
2. **只有一种运行状态**：所有树跑同一个二进制、同一组路由、同一个状态机；没有
   owner/executor 模式开关。角色是「一次请求里的提交方/执行方」，由请求参数与宿主能力
   决定。宿主缺的能力（如 Linux 无桌面）表现为 capability=false，不是另一种状态。
3. 安装/升级只新增树并切 `current`；旧树标 `retired`，不会被安装/升级/卸载删除。唯一
   删除命令是 `operon tree forget --delete <tree_fp>`，只允许删 retired、无运行中
   endpoint/lease、非 current 的树。
4. 同一棵树重复启动被拒（`tree_instance_running`）；不同树可并发，包括安装/升级期间
   （安装器不停、不杀、不触碰其他树）。
5. 通道 owner 驱动：owner→executor 用 `GET`（查询/取回执）+ `POST`（pool/运行控制）；
   executor→owner 只能 `POST` 回调，对 owner 的 `GET` 返回 405。
6. 任务存活由 **executor 权威状态 + 显式心跳**判定；owner 轮询“安静”不等于任务死亡
   （§10.3，设计 D21a 的旧措辞正在修正）。
7. 交付面：算子库只有 **provider wheel** 一种安装形式；整库 ZIP 的构建/安装/注册在
   6.0 已删除。
8. 现状：Python 套件 155+ 通过、native 106 PASS、协议/版本门禁 PASS；四类审计 r22 仍
   FAIL（§19），E2E 九例 `not_run`（§16）。**不是可发布状态**。

## 1. 产品形态：一种状态，能力受限

### 1.1 为什么不是 owner/executor 两种应用

两种角色拆成两个产品会导致两套安装、升级、审计、E2E；同机既提交又执行时要装两份。
6.0 的选择：

- 一个安装产物：Windows 安装器 / Linux 目录安装的是同一个应用。
- 一棵树一个运行实例：树是「安装单元 + 数据根」，不是角色。
- 能力是宿主事实：`platforms`、`interpreters`、`dependencies`、资源 headroom、是否有
  桌面 shell，启动后探测并发布到 `trees.json`（心跳，write-then-rename）。
- 角色是请求属性：一次 capsule 执行，发起方是 owner，接收方是 executor；下次可反过来。

### 1.2 能力清单

| 能力 | 含义 | 典型取值 |
| --- | --- | --- |
| `ui` | 有桌面 shell | Windows/macOS=true；headless Linux=false |

**只有 `ui` 一个能力**。创建/调度 sandbox、接收执行 capsule、提供 pool 准入，对所有树
一律可用，没有 `own`/`execute`/`serve-pool` 开关。平台、解释器、依赖、资源余量是环境
事实（heartbeat 发布的 `platforms/interpreters/dependencies/resources`），由 `env_score`
查询时回答，不是限制代码路径的能力。安装器探测固定根，缺失时创建默认结构并落内置资产
（算子库种子、资产清单、解释器清单）。

### 1.3 与「两个实例」的区别

- 同树第二个进程：拒绝（同一数据根、端口、lease）。
- 同机两棵树：允许并发，数据隔离。
- 安装/升级另一棵树：不停机、不杀进程、不清 pool。

## 2. 总体架构

```
固定根 fixed root（如 C:\Users\<u>\AppData\Local\Programs\Operon Studio）
├── versions/
│   ├── 6.0.0-tf-<hex>/        # 一棵树 = 完整应用 + 自己的 data/
│   └── 6.0.1-tf-<hex2>/       # 升级新增，旧树保留并标 retired
├── current -> versions/6.0.0-tf-<hex>
├── trees.json                  # 树注册表
├── data/                       # 共享数据（locator、profile、安装回执）
│   ├── installation.json
│   ├── installation.previous.json
│   └── library/ environments/  # 6.0 迁移目标
├── run/                        # 端点 run/<tree_fp>.json、锁 run/trees/<fp>.lock
├── pool/                       # broker 状态/日志/准入/租约（D21）
└── workspace/                  # 可选
```

进程与端口：桌面应用 = 前端 + 本地 Python 服务（默认 8765 或随机端口），token 由启动器
写入；同树重复启动由 `operon/run_lease.py` 的 per-tree 锁拒绝；启动后写
`run/<tree_fp>.json`（port/pid/token，0600）供发现。

## 3. 关键概念

| 概念 | 定义 | 代码 |
| --- | --- | --- |
| provider | 发布单元：唯一 `name` + PEP 440 `version`；算子 id 在 provider 内唯一、跨 provider 可重名 | wheel 的 `operon.json` |
| operator | 一个算子：definition + parameters | 注册表 / wheel |
| capsule | 一次执行的自包含包：plan tree + identity + 五摘要 | `operon/capsule/` |
| plan tree | 不可变：manifest、graph、inputs、operators、environment.lock、params | CAPSULE-MANIFEST-v1 |
| run tree | 可变：runs/、tmp/；控制区 `.operon/` | 同上 |
| asset | 可寻址资产，按摘要锁进 environment.lock | `operon/assets/` |
| environment | 解释器+依赖+资源的锁文件环境 | `operon/environments.py` |
| tree | 一次安装实例，`tree_fp = tf-<hex>` | `operon/tree_registry.py` |
| fixed root | 所有树共享的安装根 | `operon/installation.py` |
| workspace | 用户数据目录；6.0 为 `<APP_ROOT>/data/workspace` | `operon/installation.py` |

### 3.1 tree_fp 与 trees.json

- `tree_fp = "tf-" + sha256("tree-v1\n" + machine_id + "\n" + install_uuid)[:32]`；
  目录名 `<APP_VERSION>-<tree_fp>`。
- schema：`{"schema":"operon-trees/1","app_root":...,"trees":{"<fp>":{version,path,state,
  public_key_b64,capabilities,host_id,endpoint,created_at,retired_at?}}}`；C# 与 Python
  写同一种 map；Python 读侧兼容旧的 list-of-objects，写侧只有 map。

## 4. 算子与开发

### 4.1 两条产出线

1. 算子库（provider wheel）：
   ```
   operon plugin init mylib
   operon plugin check mylib
   operon plugin test mylib
   operon plugin build mylib        # dist/*.whl
   operon plugin install mylib/dist/*.whl
   ```
   约束：`dependencies=["operon-studio>=6.0,<7"]`、入口点 `operon.operators`、
   `operon.json` 内嵌算子清单与 capability 声明。
2. 路线包 `.oproute`：`zip { operon-route.json, operators/<id>/{operator.json,
   workflow.json,parameters.json,README.md} }`；仅作路线示例，不是库安装格式。

### 4.2 作者只写这些

- 一个 `definition()`：从 `ctx` 取输入，返回本次声明属性；
- 参数文件（通常 `<算子id>.parameters.json`）；
- 可选 capability 声明（平台/依赖/资源），供执行端准入；
- 不写 capsule manifest、索引、依赖解析、环境锁——构建器/解析器负责。

### 4.3 安装与注册

- `POST /api/v1/plugins/install?filename=<name>.whl`（multipart）安装并注册；
  `GET /api/v1/plugins` 列出。
- `/api/v1/libraries/install` 的整库 ZIP 形态已移除（410/404）；legacy 5.x zip 导入
  函数仅保留在 `operon/library_api.py` 供历史数据，6.0 UI 不再暴露。
- 同名 provider 按版本并存（D23）；同版本重装幂等；算子 id 冲突按 provider 作用域隔离。

## 5. 路线包 .oproute

```
operon-route.json   { "format": "operon-route/1", "provider": "main", "version": "..." }
operators/<id>/operator.json / workflow.json / parameters.json / README.md
```

导入接口 `POST /api/v1/routes/import`（admin 路由组）。6.0 文档只把它当路线示例包。

## 6. 协议族（v2.5）

| 协议 | 内容 | 文件 |
| --- | --- | --- |
| CAPSULE-MANIFEST-v1 | 五摘要、plan/run/control 三区、required_slots/dependencies/resources | `docs/design/protocols/CAPSULE-MANIFEST-v1.md` |
| RECEIPT-STATE-v1 | 回执行字段、哈希链、epoch/holder、截断、合并 | `RECEIPT-STATE-v1.md` |
| SLOT-ABI-v1 | SDK 归槽、slot ABI、执行端准入 | `SLOT-ABI-v1.md` |
| REMOTE-CAPSULE-v1 | 连接、树信息/能力、动词权限 | `REMOTE-CAPSULE-v1.md` |
| ASSET-MANIFEST-v1 | asset 清单、密钥轮换/撤销/序号 | `ASSET-MANIFEST-v1.md` |

### 6.1 动词边界（安全模型）

- owner→executor：`GET`（树信息、能力、回执增量、状态）+ `POST`（pool、运行控制、取消）。
- executor→owner：仅 `POST` 回调（回执、事件、产物、错误、心跳）；对 owner 的 `GET`
  一律 405。
- 传输双向、权限单向；关闭连接即撤销 token。6.0 实现了 owner 侧读取与 pool 路由；
  REMOTE 的 peer 回调/传输（capsule 推送、execution.start）未接线（§18）。

### 6.2 回执

- 行：`{v,seq,ts,epoch,executed_by,holder,step_id,attempt,state,input_sha256,
  output_sha256,tree_sha256,effect,prev_sha256,origin,capsule_id,signature}`；
  `sha256=SHA256(JCS(fields)||prev_sha256)`；签名对 `JCS(line minus signature)`。
- executor 写 `data/history/runs/<run_id>/events.log` + `anchor.json`
  （head_seq/head_sha256/epoch/holder/capsule_id，CAS）。
- owner 走 `GET /api/v1/receipts/{run_id}?since_seq=` 增量拉取，按 origin 过滤，自维护
  anchor；读取与 anchor 比较，缺行即 `receipt_truncated`，不静默返回。

## 7. 数据模型与磁盘

### 7.1 固定根

- `data/installation.json`：{owner,version,current,versions[],profile,shortcuts,root}；
  `.previous.json` 回滚备份。
- `locator.json`（APP_ROOT）：{schema_version,isolated,profile_id,product,home}；不写
  workspace（审计修正过）。
- `trees.json`（§3.1）；`run/<tree_fp>.json` 端点；`run/trees/<fp>.lock` 锁；
  `pool/`（state/logs/admission/lease）；`data/identity/<fp>.ed25519` 树私钥。

### 7.2 树内

- `versions/<v>-<fp>/`：app、frontend、卸载器、`data/`。
- `data/library|environments|workspace`：6.0 迁移的共享数据。
- `data/history/runs/<run_id>/{events.log,anchor.json}`。
- `.operon-setup.json` / legacy `installation.json`：安装器识别根。

## 8. 安装 / 升级 / 卸载

### 8.1 Windows 安装器

- 项目 `installer/OperonSetup.csproj`（.NET 8）。
- 参数：`--quiet --cli --install-dir --payload --result --profile-root --no-register
  --force --keep-data --uninstall --purge-data --uninstall-worker`。
- 退出码 0/1/2；失败写 `--result` JSON。
- 流程：校验 payload + sha256 → 单实例 lease → staging `.install-<guid>` → 原子 rename →
  写 tree receipt/locator → 迁移 library/workspace/environments（失败回滚）→ 切 current
  junction → 启动器/快捷方式 → 卸载项 → `trees.json`（旧 current 标 retired）→ 删 staging。
- 升级：新版本目录 + current 切换，旧树保留 retired，不停止运行中的树；只清
  `.install-*` 残留（`operon/installation_maintenance.py`）。
- 卸载：`--uninstall` 默认删调用它的树及其注册表项/快捷方式/端口；其他树、共享 data、
  profile 保留；`--purge-data` 才清 data/profile。

### 8.2 Linux / 开发机

- `operon` CLI：`serve/web/desktop/mcp/plugin/tree/...`；`desktop_server.py` 用于无
  桌面 E2E（headless app + uvicorn）。
- 树目录以安装器为准。

### 8.3 迁移与回滚

- 迁移 workspace（`.migration-complete`）、environments、external、versions/*/library
  （`.migrated-from`）；失败回滚 receipt/locator/current/注册表/快捷方式，workspace 移回。
- 5.x（无 6.0 回执）升级保留旧树文件，不删不杀；旧树由 `tree forget` 手动清。

## 9. 运行时 API

约 128–133 条路由（`guard_api` 口径为 133），按组：

| 分组 | 例子 | 鉴权 |
| --- | --- | --- |
| tree | `GET /api/v1/trees`、`GET/POST /api/v1/trees/{fp}[/state|/forget]` | bearer context |
| receipt | `GET /api/v1/receipts/{run_id}`、`/delta` | owner token / peer token |
| pool | `GET /api/v1/pool/{status,query}`、`POST /admit` | bearer run |
| environment | `/api/v1/environments...` | bearer edit |
| assets/resource | `/api/v1/assets/*`、`/api/v1/large-resources/*` | bearer |
| update | `GET /api/v1/updates/check`、`POST /install` | bearer |
| settings | `/api/v1/settings/network`、`/proxy` | bearer edit |
| library/plugins | `/api/v1/libraries/*`、`/api/v1/plugins/*` | bearer edit |
| mcp | `/api/v1/mcp/*` | bearer |
| bridge | Agent/bridge token | bridge secret |

鉴权：本地 bearer（context/edit/run/plugins/admin scope）+ bridge secret。能力限制体现
在 scope；注意 `authorize(request,"read")` 是无效 scope（应为 context/edit/run/plugins），
r22 审计仍会报（§18）。

## 10. 执行通道与存活语义

### 10.1 owner 驱动

owner 提交 step → executor 执行并写本地回执 → owner 轮询增量、验签、按 origin 过滤。

### 10.2 为什么不是 executor 主动推

D21a 边界：传输入口在 executor，但连接由 owner 发起。安全上不需要 executor 反向访问
owner 的任意端口；传输可双向（同一条 TCP），语义上回调只有 POST。

### 10.3 存活语义（修正中的关键点）

**问题**：D21a 旧措辞写「a quiet poll is the liveness signal」。这不对——长任务可以
几分钟没有新回执，安静不等于死亡；executor 活着也不等于任务在推进。

正确模型：

1. 任务状态是 executor 的权威状态：每次心跳报告 run 的
   `{run_id,state,last_seq,updated_at}`。
2. 进程/链路存活用显式心跳或传输错误：owner 只把「心跳超过 N 个间隔未更新」或「连接
   被重置」当失联，而不是「没有新回执」。
3. owner 不从沉默推断任务死亡：沉默只表示没有新事件，UI 显示 running + last_event_at；
   失败由 executor 显式 failed 事件或失联判定给出。
4. 兜底：executor 可配置 poll TTL（owner 停止后 run 变 orphaned），这是回收策略，不是
   判定任务生死的常规路径。

待改：design D21a 与 test-spec 改成「心跳/失联」而不是「轮询安静」，并加用例：长任务
5 分钟无新事件仍 running；心跳停止 3 个间隔 → owner 标 unknown（不是 failed）。当前
executor 心跳推送未接线，相关 E2E `not_run`。

### 10.4 回执完整性

- `verify_chain` 校验 seq 单调、prev_sha256 链接、签名。
- `read_executor_receipts` 要求事件数与 anchor.head_seq 一致，否则 `receipt_truncated`。
- owner 合并：增量从 cursor+1 开始、prev 对齐、只接受自己 origin。
- anchor 写持锁 + epoch CAS，防旧 holder 覆盖新 holder。

## 11. 调度、池与资产

- `operon/scheduling.py`：候选过滤 → `compute_score`（free cpu/mem/并发 headroom 取
  min）→ 选最高分；`env_score` 是 owner 向 executor 的查询，不是缓存值。
- `operon/pool_link.py` + `pool_broker.py`：固定根下一个 broker 进程，唯一写 `pool/`；
  `POST /api/v1/pool/admit` 按 content digest 幂等，lease 防 GC；`pool/query` 回答缺什么。
- `operon/assets/`：manifest（Ed25519 轮换/撤销/序号）、lock、store（quota/inode/
  precheck/GC/readonly/untrusted_content）、download（sha+原子）、materialize（exec bits）。
- `operon/environments.py`：解释器/资源安装、锁校验、profile_root。

## 12. 配置

| 配置 | 作用 | 入口 |
| --- | --- | --- |
| profile | 用户档；默认 `%USERPROFILE%\.operon\profiles\<id>` | 启动器 / `--profile-root` |
| network | 代理、镜像源 | `PUT /api/v1/settings/network` |
| hosts | 远端服务器（host/token/别名） | `/api/v1/servers` |
| updates | GitHub release 通道 | `GET /api/v1/updates/check` |
| assets | 资源根/缓存/镜像 | `/api/v1/settings/storage` |

代理验证：`GET /settings/network` 回显；`updates/check` 无代理返回 `offline`，代理可达
时返回版本信息。

## 13. 安全

- 安装器：路径规范化、拒绝 reparse point/junction 逃逸、payload sha256、回执 attestation。
- 运行期：per-tree lease、bridge secret、bearer token、peer token、端点 0600、回执
  Ed25519 树密钥。
- 路径：zip/tar 解压拒绝绝对路径/`..`/symlink（Python 3.12 `filter="data"`）。
- 传输：owner→executor 只读取 executor 暴露的端点；executor 不反向连接。
- 未接线：REMOTE peer 回调、capsule 传输、execution.start（§18）。

## 14. 可观测性

- 结构化日志：`<data>/logs/*.log`、`pool/logs/`、`run/`。
- 审计事件：安装/升级/卸载写 receipt 与 trees.json；运行事件写回执链。
- 诊断：`operon doctor`、`GET /api/v1/health`、`/version`、`/compute/nodes/self`。
- E2E 取证：`scripts/e2e_desktop.py`（部分场景；九例未全部实现）。

## 15. 测试体系

| 层 | 内容 | 证据 |
| --- | --- | --- |
| 协议契约 | 12 个 `tests/test_*_contract.py` | 12 passed |
| 单元/接口 | assets/capsule/receipt/tree/pool/install/settings/update/plugins | 159–160 passed |
| 门禁 | `check_protocol_status`、`check_version_consistency --strict`、`guard_api`（133 路由/50 对抗）、`guard_release` | PASS（native 证据手工重跑，P1 见 §19） |
| native 安装器 | `tests/native_setup` 106 cases | 106 PASS（digest 见 §19） |
| CF 夹具 | CF-1..CF-22，14 目录，37 fixture 测试 | passed |
| 桌面用例 | `test-spec-desktop.md` 126 行（含 §3.24 E2E、§3.25 pool） | 规范完整 |
| sandbox 用例 | `test-spec-sandbox.md` 112 行 | 规范完整 |
| MCP | 151 tools，47 测试 | passed |

已知环境相关失败：`test_desktop.py`（需前端构建产物）、`test_isolated_install.py`
（`StudioProfile.profile_id`），不属于 6.0 回归；不宣称全绿。

## 16. E2E 现状（如实）

九例 TC-DSK-330..338 全部 `not_run`。阻碍：

| 阻碍 | 证据 |
| --- | --- |
| 无 5.13 旧安装包 | 本机无旧安装；GitHub `updates/check` 只到 5.13.5，v6.0.0 release 不存在 |
| 远端缺 python3 | `ssh srv` 可连（Linux 3.10 el7），`python3 -V` 不存在，无法部署 executor |
| 无真实代理 | 8899 被防火墙拒绝；代理配置可写/回显，外部下载验证受限 |
| 桌面 UI 未驱动 | E2E driver 仅 health/version/trees，缺 UI 操作与截图 |

已完成真实证据（本地 Windows）：6.0.0 服务（8765，`/api/v1/version`=6.0.0）；安装
`main-v2.2.5`（1079 operators/110 readers/19 envs，环境全 missing）；`updates/check`
代理清空后 `up_to_date, latest=5.13.5`；`PUT/GET /settings/network` 成功；树/池接口在
新服务可用。

未做：真实 capsule 执行、远端 executor、5GB link、双端真实任务。

## 17. 容量与性能

- 4.7 万/1 亿是 A 股回测容量口径，不是 Operon 并发数；Operon 侧受 CPU/内存/资产缓存/
  解释器数量限制，`compute_score` 即为此设计。
- 池准入按 digest 幂等，同一 capsule 固定根内只解包一次；lease 防 GC。
- 大资源 chunk + sha256，失败保留 incomplete 可续。
- 前端构建 4–5 分钟；Python/安装器构建数秒到一分钟。

## 18. 已知缺口（设计 vs 实现）

1. REMOTE 未接线：tree_rpc、capsule 传输、execution.start、receipt_delta 推送、
   cancel/resume 无实现；当前只有同根 pool 与本地回执读取。M5 已收窄为「连接+托管」。
2. 执行端身份：安装器写 `public_key_b64=""`；运行期 `ensure_identity` 生成 Ed25519 并
   回写（本轮已加），安装器本身未生成。
3. 回执写侧未接线：`RunHistory.append/sign_event/lease` 有实现无生产调用者。
4. owner 读取鉴权：本轮加 peer-token 门禁，多树同根时需保证只有对应 executor 可读。
5. 卸载杀伤面：已改为只终止 `versions/<被卸载树>` 下进程；root 级调用需回归。
6. forget 与运行中服务：`_ensure_deletable` 依赖 `run/<tree_fp>.lock`；服务启动已写锁
   与端点，仍需统一 publish 的回归。
7. ZIP 安装残留：`/api/v1/libraries/install` 已 410，`operon/plugins.install` 仍保留
   legacy zip 分支给 5.x 导入。
8. 文档一致性：HANDOVER/PRODUCT/AUDIT-CLOSURE 计数、基线、CF-24、CLI 47/32 未完全
   对齐（doc-r22 19 P1）。
9. E2E 九例 not_run（§16）。

## 19. 审计台账（r22）

| 审计 | 结论 | 主要问题 |
| --- | --- | --- |
| doc-r22 | FAIL 0 P0/19 P1 | §4.6 与 D19 矛盾、D22 字段未落码、Ed25519 未生成、计数 126=123、CF-24 不存在、基线不一致、CLI 47 vs 32 |
| plan-r22 | FAIL 2 P0/8 P1 | D22 required_* 未实现、HANDOVER 声称已修与实际不符、r21 报告缺失、§9 只到 r13 |
| test-r22 | FAIL 3 P1 | C-DSK-25 未定义、SBX-043 引 CF-24、CF-8 映射错 |
| code-r22 | FAIL 2 P0/8 P1 | 卸载 fleet-wide kill、forget 可删运行中树；`_local_tree_fp` 缺 tf- 前缀、公钥空、回执无生产写者/传输、回执跨树可读、anchor 无 CAS、ZIP 仍可达、REMOTE 缺失、能力心跳缺发布 |

已修（本轮）：库 ZIP 路由 410、`RunHistory` 身份/head_seq 校验、`desktop_server` 真实
tree_fp + 端点发布、卸载只杀本树、per-tree lease、tree_registry schema 统一、forget
唯一受保护实现、contract 12 passed。待修：§18 第 1–6 条与文档 19 P1。

审批链（每轮 design 变更必须重签）：

```
A 内容提交（design+代码+文档）
B 审批提交 APPROVAL-2.5.json（design_sha256=A 的 design hash）
C 冻结提交 freeze.json（--write 生成）
HANDOVER §0 记录 A/B/C
```

`check_protocol_status.py` 校验六哈希、A/B 不同提交、A 为 B 祖先、revision 2.5。

## 20. 自查方式

- 仓库：`\\wsl.localhost\Ubuntu-24.04\home\gavin\Operon`；Windows 侧 `dotnet` 构建安装器
  （`-p:EnableWindowsTargeting=true`），WSL 侧 `python3 -m pytest`。
- 门禁：
  ```
  python3 scripts/check_protocol_status.py
  python3 scripts/check_version_consistency.py --strict
  python3 scripts/guard_api.py --report artifacts/api-routes.json
  python3 scripts/guard_release.py
  ```
- native：`dotnet run --project tests/native_setup -c Release -- <fresh-root>`。
- 本地 E2E：`C:\OperonE2E\app` 的 `e2e_serve.py`（headless app + uvicorn），token 在
  `C:\OperonE2E\agent_token.txt`。

### 20.1 推荐审阅顺序

1. §1–§3：一种状态、能力受限、树模型；
2. §6–§10：协议与通道（重点 §10.3 存活语义）；
3. 跑 §20 门禁 + native；
4. 对照 §18/§19 抽查 `operon/run_history.py`、`operon/tree_registry.py`、
   `operon/control_api.py`、`installer/InstallEngine.cs`；
5. E2E 按 §16 阻碍逐条确认，不把 not_run 当通过。

## 21. 术语表

| 术语 | 解释 |
| --- | --- |
| fixed root | 安装根，所有树的锚点 |
| tree / tree_fp | 一次安装实例 / 指纹 `tf-<hex>` |
| capsule | 自包含执行包 |
| receipt | 签名事件链，执行进度的事实 |
| anchor | 回执头 head_seq/head_sha256/epoch/holder/capsule_id |
| provider wheel | 算子库的唯一交付形态 |
| .oproute | 路线示例包（zip 结构，仅示例） |
| pool broker | 固定根内唯一的池写者/准入服务 |
| compute_score | 宿主剩余算力 headroom |
| capability | ui/own/execute/serve-pool 等宿主事实 |
