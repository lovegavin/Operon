# Operon 6.0 技术报告（主文档）

Status: descriptive master report for 6.0.0, revision 2.5. Normative sources remain the
frozen protocols and `docs/design/sandbox-capsule.md`; this report describes them and must be
corrected when it disagrees. Derived documents are listed in §15.

## 0. 本文档的地位

- 本文件是 6.0 技术事实的唯一文本入口（single text entry point）：读者先读这里，再按 §15
  进入规范（协议/设计）、测试规范（test-spec）与交接（HANDOVER）。
- 优先级：frozen protocols > `sandbox-capsule.md`（设计主体）> test-spec > 本报告 >
  HANDOVER/PRODUCT。任何处矛盾，以协议为准，本报告是 bug。
- 文档链：本报告 → 设计文档（设计主体、协议）→ 测试文档（test-spec-desktop /
  test-spec-sandbox）→ 交接（HANDOVER）与产品报告（PRODUCT）。更新必须单向：先改本报告
  对应章节，再改设计与测试文档，最后更新 HANDOVER 的身份与轮次。

## 1. 单运行状态（D24）

6.0 只有一个运行状态：**Operon 树**（installed tree）。同一份安装产物、同一个固定根布局、
同一组 HTTP 路由、同一个树注册表；没有 owner 模式与 executor 模式的区分。

- 每棵树都能被要求承担不同角色：own（创建/运行沙箱）、execute（执行胶囊）、serve_pool
  （池准入）、bridge（代理远端）。角色是**请求时的授权与能力**，不是启动模式。
- 能力差异只来自授权（`trees.json` 的 caps/grants）与宿主条件（OS/硬件/资产）。同一台 Windows
  主机可以既是 owner 又是 executor；远端 Linux 树默认只有 execute+serve_pool。
- 限制的呈现：端点返回 403/能力清单显示 unavailable；不会切换成另一种运行状态。

## 2. 可执行面

- Python 包 `operon`（CLI + HTTP API），桌面壳 `desktop/OperonStudio`（C# WinForms + WPF）。
- HTTP：`/api/v1` 133 条声明路由（`scripts/guard_api.py` 计数）。树/池/回执三组是 2.5 新增：
  `/api/v1/trees`、`/api/v1/trees/{tree_fp}`、`/api/v1/trees/register|publish|activate|state|forget`、
  `/api/v1/pool/{status,query,admit,assets,logs}`、`/api/v1/receipts/{run_id}`（GET，按 `since_seq`）。
- MCP 151 工具（`tests/test_mcp_server.py`）。CLI 32 个可见子命令（另含隐藏 `tree`）。
- 机器人（本地 UI 代理）与远程桥（`operon bridge run`）都只是客户端。

## 3. 安装与固定根

- 安装器 `installer/OperonSetup.exe`，默认 `%LOCALAPPDATA%\Programs\Operon Studio`；CLI：
  `--quiet --cli --install-dir --payload --result --no-register --force --keep-data --purge-data`。
- 固定根：`versions/<APP_VERSION>-<tree_fp>/`（当前 junction `current` 指向它）、`trees.json`、
  `data/`（library/workspace/environments/history/identity）、`assets/`、`pool/`、`run/`、`workspace/`。
- 安装/升级只**新增**树并切 current；旧树标记 `retired` 永不自动删除；`tree forget --delete`
  显式删除；`uninstall` 只移除调用它的树与自身注册，其他树保留。
- 每树端点：`run/<tree_fp>.json`（host/port/token/pid/started）；per-tree 租约
  `run/trees/<tree_fp>.lock`，同一棵树重复启动返回 `tree_instance_running`。
- 工作区：`<workspace>` 默认是固定根的兄弟目录（可由 locator `data/installation.json`
  指定），首次安装迁移旧 workspace 与 library，迁移失败只删半成品，不删源。

## 4. 信道、能力与联邦（D21a/D25）

- 信道是 **owner 驱动**：owner 在 executor 上 `GET`（查询/回执/产物）与 `POST`（池动作、
  运行控制）；executor **从不**主动连接 owner，因此 peer 的 “POST” 只作为 owner GET 的响应
  存在（轮询），没有回调、没有心跳推送、没有 `receipt_delta` push。
- owner 把自己发起的每次运行记录在本机运行历史（`origin` = owner 树），用于展示进度与观察
  信道活跃；owner 用 `since_seq` 轮询回执，静默超过 poll TTL 时 executor 把该运行标 orphan。
- 连接与授权（D21）：连接是手动/带外建立；`pool:control` 需显式授予，连接默认不带池控制权；
  授权是能力授予（identity/scope/capsule 子集/expiry），永不提升身份。
- 能力借用（D24 族，尚未实现）：对端可把某种能力作为服务发布（如 Windows UI 执行），
  借用方仍需执行对端签发的 capsule 并验签；不复制、不伪造身份。

## 5. Provider、算子与胶囊

- provider = 发布单元：唯一 `name` + PEP 440 `version`，同一 provider 的多个版本可在同一
  安装共存；算子 id 在 provider 内唯一、跨 provider 可重复，引用一律 `provider/operator`。
- 库（whole library）是内置 provider 的集合；第三方 provider 以 wheel 安装：
  固定为仅 `.whl`（`operon plugin build/install`），不再接受整库 ZIP。
- 算子定义（v3）：Python `defn` + 参数 JSON + 邻接 Markdown + `parameters_file`；作者不写
  胶囊 manifest、索引、槽文件；可选声明 `capabilities`。`.oproute` 是路线包（zip 容器，
  `operon-route.json` + `operators/<id>/...`），不参与 6.0 安装。
- 胶囊是自包含构建产物：绑定确切算子文件、参数、输入、环境锁、SDK 摘要；声明
  `required_slots`、`required_dependencies`、`required_resources`（D22，build 从
  slots 与 environment.lock 派生）。**沙箱初始化只物化与声明，不校验**；校验发生在提交
  到执行器时（admission），不合格返回 `needs_slot` / `dependency_not_available` /
  `resource_unavailable`。capsule id = `sbx1_` + plan_sha256。

## 6. 执行器与槽

- 执行器（任何安装了 SDK 槽的树）提供 `/api/v1/execution/*`；槽 `slots/<platform>/<major.minor>`
  的 ABI 摘要必须等于 capsule 的 `required_sdk_sha256`，否则不运行。
- 执行前 admission 校验：槽 ABI、依赖（environment.lock 与资产存储）、资源、平台；
  执行中按 receipt 状态机推进（queued/running/verifying/committing/done/failed/cancelled）。
- 运行历史：`data/history/runs/<run_id>/{events.log,anchor.json}`；executor 本地签名追加，
  owner 通过轮询取回并验证，owner 侧按 origin 过滤。断流/截断必须显式报
  `receipt_truncated`，不得静默返回部分链。

## 7. 池

- 每个固定根一个 broker（`operon/pool_broker.py`），是 `pool/` 的唯一写入者；树通过
  `/api/v1/pool/*` 读写。池只做**准入与定位**，不执行、不缓存工作区状态。
- 评分：`compute_score` = min(空闲 cpu/mem/concurrency 采样) 的 headroom；
  `environment_score` 是 owner 向 executor 发起的查询，不缓存。选择顺序：先环境满足，
  再 compute headroom，再最近成功，最后 tree_fp 字典序。
- 消费池 = 任意授权的树；准入门槛由能力/资源决定，不看运行模式。

## 8. 资产与库

- 资产（M1）：`operon/assets` 的 manifest/lock/index/store/download/materialize；
  内容寻址、只读落盘、quota/inode 预检、拒绝符号链接、exec-bit 白名单、未信任区。
- 库（M5）：`operon/libraries`/`environment_install`，默认从 GitHub releases 拉
  `main-v2.2.5` 等标签；安装走平台接口 `POST /api/v1/libraries/install|restore`，
  校验 sha256/size/entry 安全性；安装结果落 `data/library`。
- 兼容性：6.0 不做 5.x 库的原地迁移；按 provider wheel 重新安装。

## 9. 环境

- 环境（M4）：`environments/<name>/` 的 interpreter + deps + resources 描述；
  Windows 宿主支持 native Python 3.11/3.12 环境；Linux 环境只在 Linux 树。
- 缺环境时只报 `not_installed`，不自动下载；安装走平台接口并记录 lock。
- 环境矩阵由真实 E2E 验证；当前有 19 个内置环境，全部 local `missing`（未安装）。

## 10. 远端

- 远端树（`operon bridge run`）以 owner 身份连到服务器；服务器只做目录/会话/转发，
  不伪造消息。跨机执行仍需 executor 签发 capsule 与回执，owner 验签。
- 连接权限：连接默认无池控制权；`pool:control` 显式授予后，连接的应用可查询/准入池；
  授权只授予能力，不提升身份，不授予 owner 的树/私钥。
- 单写者：trunk（owner）由 install/upgrade 切换；服务器只读 trunk 的安装树。

## 11. 安全与权限矩阵

| 资源 | owner 本机 | 连接应用 | executor |
| --- | --- | --- | --- |
| 运行/查询池 | 本树授权 | 需 `pool:control` | 只读自身运行 |
| 树注册表 | 读写本根 | 只读（如授权） | 只读自身 |
| 回执/历史 | 读写本树 | 按 capsule 子集 | 只写本树 |
| 安装/升级/卸载 | 本树 | 不允许 | 不允许 |

拒绝一律 403；错误码固定（`pool_permission_required`、`tree_instance_running`、
`receipt_truncated`、`needs_slot` 等），测试按码断言。

## 12. 版本与门禁

- 版本：APP 6.0.0；协议 revision 2.5；五协议 frozen；槽集合 `3.11/3.12`；Python ≥3.11。
- 门禁：`check_protocol_status.py`（六哈希 + approval/design 分提交）、
  `check_version_consistency.py --strict`、`guard_api.py`、`guard_release.py`、
  `guard_adversarial.py`、`test_plan_contract.py`、native 106 checks、`release_gate.py`。
- 审批链：A 内容/设计提交 → B approval（重算哈希）→ C freeze；HANDOVER §0 只记录 A/B/C，
  不引用自身提交。当前：A=46cfb670b、B=73e6e7cc0、C=1b1a6f6ad（PASS）。

## 13. 测试与证据

- Python：`pytest tests/test_*.py`；本轮 146 passed（另含 CF/协议夹具）。套件包括
  capsule/assets/receipt/tree/pool/install/maintenance/API 契约；已知前置失败
  `test_desktop*`（构建产物）与 `test_isolated_install*`（StudioProfile）不计入 6.0 门禁。
- native：`dotnet run --project tests/native_setup -c Release -- <fresh-dir>`；PASS 106；
  证据 `tests/native_setup/last-run.json`（installer_sha256 `fdef5280…`，2026-12-10T09:33Z）。
- E2E（9 例 TC-DSK-330..338）：全部 `not_run`——缺 5.13.x 宿主、v6.0.0 GitHub release、
  带 python3 的远端主机；不得写成通过。
- 审计：r21 四审计均 FAIL（doc 17 P1、code 8 P1、plan 8 P1、test 3 P1）；本报告与
  owner-polling 改动待下一轮审计。

## 14. 已知缺口（诚实清单）

1. E2E 9 例未执行；F1–F6 的 Windows 真机回执未取得。
2. 运行历史/回执轮询的 owner 侧进度展示尚未接 UI；poll TTL orphan 标记未接执行器。
3. `env_score` 选择链未接入生产路径（admission 仍只按 compute）。
4. provider 多版本共存：注册表/存储已建模，真实升级/回滚演练未做。
5. 能力借用、`pool:control` 跨应用授权已建模，代码路径未全部打通。

## 15. 派生文档

| 文档 | 角色 | 关系 |
| --- | --- | --- |
| `docs/design/sandbox-capsule.md` | 设计主体（D19–D25） | 本报告 §1–§11 的规范来源 |
| `docs/design/protocols/*`（五协议） | frozen 2.5 | 最高优先级；本报告必须服从 |
| `docs/design/test-spec-desktop.md` | 桌面 126 用例 | 从 §2/§3/§10 派生 |
| `docs/design/test-spec-sandbox.md` | 沙箱 112 用例 | 从 §4–§7 派生 |
| `docs/coverage/HANDOVER-2026-12-10.md` | 交接与身份 | 从本报告 §12–§14 派生 |
| `docs/coverage/PRODUCT-TECH-REPORT-2026-12-10.md` | 产品报告 | 本报告的产品化版本 |
| `docs/coverage/AUDIT-*.md` | 审计 | 只读证据；结论以 §13 为准 |

变更顺序：本报告 → 设计/协议（改重签）→ test-spec → HANDOVER/PRODUCT → 审计。
