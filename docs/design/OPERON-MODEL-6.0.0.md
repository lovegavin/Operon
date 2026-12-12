# Operon 6.0.0 最终模型（设计指导）

- 状态：最终版，用户已确认；安全审计修订版
- 日期：2026-12-12
- 配套：`docs/design/OPERON-E2E-6.0.0.md`、`docs/OPERON-TECH-REPORT-6.0.0.md`

本文是 6.0.0 的唯一模型来源。实现、UI、MCP、协议和测试不得偏离。

## 1. 产品模型

三个产品，版本轴独立：

| 产品 | 是什么 | 版本 | 发行物 |
|---|---|---|---|
| 根（root） | 用户程序：Web UI、CLI、MCP、网关、账号、日志、安装/升级/卸载 | 6.0.0（本发行） | 三端安装器 |
| 槽（slot） | 版本化执行容器：代码、清单、入口、配置；**不含算子** | 1.0.0（本发行 `protein-design`） | `.zip` 槽包 |
| 算子库 | 算子唯一来源：算子、外壳、模板、计划 | 1.0.0（本发行 `operon-singlecell`） | `.whl` |

关系：

- 图节点只存 `{library, library_version, operator}`；建图 UI/CLI 只让用户选“库:版本 + 算子”，槽与槽版本由算子声明自动确定。
- 算子 manifest 的 `slot` 块是**权威声明**（归属槽名与槽版本）；胶囊头 `slot_version` 由节点算子声明自动写入，用户不选槽。
- 胶囊头固定 `slot_version`（由节点算子声明确定，构建时校验图内一致后写入）与 `asset_plan`；头部不含 `slot_name`。
- 资产计划属于图/胶囊，随图保存；库编译不生成整库计划。
- 根、槽、库独立安装、升级、卸载。
- 槽、库、网络都是**外置解释器**，由根连接（本机进程或远端根）；根不实现其业务逻辑，换槽/换库/换网络路径不改根代码。

## 2. 根

### 2.1 目录布局（安装目录 `$ROOT` 可自定义）

```
$ROOT/
├─ bin/ lib/ static/ web/ gateway/
├─ $SECRETS/            0700，根密钥、会话签名密钥、保底密码哈希；不导出、不列目录（portable 即 secrets/）
├─ $DATA/                数据根（portable 即 data/；安装模式见下表）
│  ├─ accounts/          账号、角色、会话索引、令牌哈希（不含保底哈希）
│  ├─ remote/            远程档案令牌（每 OS 用户加密，0600，不进导出/备份）
│  ├─ workspaces/<account>/ 账号工作区（资产本地来源限定于此）
│  ├─ assets/store/      资产内容、计划、索引
│  ├─ libraries/         已装库 <name>/<version>/
│  ├─ slots/             已装槽 <name>/<version>/
│  ├─ plans/             资产计划、图、胶囊
│  ├─ receipts/          task / ipc / import / asset
│  ├─ logs/<account>/    <module>/<version>/<plan_id>/console.txt
│  ├─ runs/<run_id>/
│  ├─ tmp/               临时文件（根与模块的 TEMP/TMP 指向此）
│  └─ audit/             追加写、哈希链
├─ cache/ releases/      current / rollback
├─ root-manifest.json
└─ installation.json
```

数据根 `data_root` 与秘密根 `secrets_root` 在安装时写入 `installation.json`，之后不可改；由安装器创建并授权：

| 安装模式 | `$ROOT`（程序，只读） | `$DATA` | `$SECRETS` |
|---|---|---|---|
| portable/user-level（默认） | 用户目录或自定义目录，可写 | `$ROOT/data` | `$ROOT/secrets` |
| macOS `.pkg`（用户级，默认） | `~/Applications/Operon`（安装器可选目录，可写） | `~/Library/Application Support/Operon` | `$DATA/secrets` |
| Linux deb/rpm | `/opt/operon`，只读 | 服务 OS 用户的 `~/.local/share/operon` | `$DATA/secrets` |
| 系统级安装（超级用户） | Linux `/opt/operon`、Windows `%ProgramFiles%/Operon`，只读 | Linux `/var/lib/operon`、Windows `%ProgramData%/Operon` | `$DATA/secrets` |

- 目录树里的 `data/` 只是 portable 模式下的 `$DATA` 占位；下文一律写 `$DATA`/`$SECRETS`。
- 两者不可混用；`$SECRETS` 权限 0700，不导出、不列目录；安装器临时解包例外写 `$DATA/tmp`。
- 同一台服务器可同时运行多个根（各自 `$ROOT`/`$DATA`/`$SECRETS` 与端口），**没有全局单例锁**；回环监听只绑 `127.0.0.1`，端口随机或安装时指定。

### 2.2 根命令

```
operon login / logout / profile
operon account list|create|disable|enable|reset|delete|unlock
operon account password|reset
operon root status|update|uninstall|mode|backup|restore
operon module list|help|describe
operon mailbox put|ls
operon receipt ls|show|wait
operon remote add|remove|list
operon grant add|list|revoke
operon help
```

- 业务命令没有根级捷径：算子/槽/库/胶囊只能投递模块邮箱。
- 四入口（UI、CLI、MCP、HTTPS API）共用同一服务层与权限模型，但命令面不同；MCP 只暴露下行受限命令面，且需先有 scoped 会话（见 2.4）。
- 模块：`slot-installer`、`slot-build`、`library-installer`、`library-build`、`asset`、`graph`、`capsule-build`、`run`、`run-remote`、`capsule-import`，各带版本。
- `module describe <name> <version>` 只返回目标模块信息，避免全量读文档。
- MCP 暴露有限根命令面：`root_status`、`root_update`、`root_mode`、`remote_add/list/remove`、`mailbox_put/ls`、`module_list/help/describe`、`receipt_ls/show/wait`、`account_list/create/disable/enable/reset/delete`；`account unlock`、`root backup/restore`、login/logout、`root uninstall` 只在 UI/CLI；模块业务统一经 `mailbox_put`。
- `mailbox put --remote NAME` 只对远程档案生效；本地与远程同一计划格式。

### 2.3 账号与权限

- 首次安装生成管理员，16 位随机密码（CSPRNG，字母数字符号，≥96 bit），只显示一次，不可再取。
- 角色：`admin`、`user`。`desktop` 角色本版不实现。
- 管理员：应用内最高权限（账号、库、槽、根升级/备份/恢复、数据维护），**这些操作不需要系统管理员**（系统管理员只兜底网络层，见 §10.1、§12）；安装槽/库=以根 OS 用户执行第三方代码，应用层不提供沙箱，此边界写入文档。
- 普通账号：建图、胶囊、运行、查看本人结果与日志、连接已授权根；不可装槽/库、不可管理账号、不可升级/卸载根。
- 每账号数据隔离；管理员可读全部数据与日志（明确声明，不隐含）。
- 主密码修改：`operon account password`（本人、需当前密码、审计）；管理员 `account reset` 改主密码并撤销会话；任何主密码变更都删除保底密码，`reset` 永不重建。
- 保底密码：每个管理员创建时生成 `[legacy fallback password]` 的 scrypt 哈希，存 `$SECRETS/fallback/`（0700）；**任何 UI/CLI/MCP/API/导出/日志/列表都不可见**；与真实密码同等权限；`recovery-login` 写审计并告警；首次主密码修改后删除；被删除后 `reset` 不得重新生成；禁止把 `[legacy fallback password]` 设为新主密码；recovery 不加额外限制，风险与后果在 2.6 显式登记。
- 登录失败节流：每账号+来源指数退避，锁定期由管理员 `operon account unlock` 解除（需 CLI/OS 访问，写审计），15 分钟自动解锁；唯一管理员被外部锁定的 DoS 记为风险 11；恢复登录必须显式告警。

### 2.4 认证与连接

四通道：回环、HTTPS、VPN、SSH。同一账号权限。

- 登录必须密码；会话默认空闲 24h / 绝对 7d，`disable`/`delete`/`reset`/改密立即撤销；会话记录带签名，根进程持有签名密钥（`$SECRETS/`）。
- 远程访问一律经本地根；**浏览器不得直连远端根**。非回环监听只暴露根到根 API，默认使用**根密钥签名握手**（每请求带 root_id、nonce、时间戳、签名，拒绝重放）；mTLS 为可选加强（安装时自签 CA，客户端证书经签名通道签发，固定 CA 指纹）；禁用 cookie 登录、静态资源和 UI 路由。发现端点 `GET /root-id` 不认证、只返回指纹与协议版本，不建会话、不返回秘密。`--channel vpn` 只是操作者声明的网络标签，控制与 https 相同（不校验流量是否真过 VPN）。开启非回环监听需显式确认并警告。
- `remote add` 顺序固定：(1) A 向 B `GET /root-id` 取回并展示指纹（SSH 通道用主机公钥）；(2) 用户经带外通道确认指纹；(3) 确认后才提交密码并固定指纹；(4) B 首次握手校验 `(A root_id, B 账号)` 的 grant，通过才返回 `grant_id`，A 把 grant_id 与 root_id 存入档案。**首绑不需要 A、B 先有信任关系，但 B 管理员必须先建 grant**：对 A 的 `root_id`（A 用 `operon root status` 显示）执行 `operon grant add --peer-root <A-root_id> --account <B账号> [--ttl]`，记录存 B 的 `$DATA/accounts/grants.json`；无 grant 硬失败 `grant_required`、不建档案。grant 的列出/吊销在 B，每次使用校验有效期与吊销状态。档案归属创建者，令牌 `$DATA/remote/<profile>.token` 用每 OS 用户密钥封装（DPAPI/Keychain/libsecret）；无 keyring 时回退 `$DATA/remote/store.key`（0600/ACL），令牌、密钥与 grant 均不进导出/备份；服务端只存令牌哈希；令牌 TTL 24h、可刷新、每次校验版本；`disable/delete/reset` 立即失效。
- **root_id = 根密钥指纹**：`remote add` 交换并固定公钥；每次响应签名校验；不一致硬失败、不自动重登记；私钥在 `$SECRETS/root-key`，不导出、不复制迁移；备份见 §10.2。
- SSH：本地根为每个档案生成密钥对（`$SECRETS/ssh/<profile>.key`，0600），公钥打印给用户；授权二选一：手工追加到远端账户 `~/.ssh/authorized_keys`，或 `remote add --install-key` 用一次系统 ssh 认证（密码只用于本次、绝不存储）追加并去重；随后以 `-i … -o IdentitiesOnly=yes -o BatchMode=yes` 校验，失败则档案不可用。每档案 known_hosts；主机/端口/用户严格白名单字符，拒绝 `-` 开头与空白；argv 数组传参；隧道监听 127.0.0.1 随机端口；**不存远端密码**（sshpass 禁止）。
- MCP：凭证是“scoped 会话密钥”（默认 7 天，可轮换/撤销），不是长期明文根密码；生命周期与代码执行命令（create/reset/delete/uninstall/update/slot-install/library-install/mode）需在 UI/CLI 输密码后签发 ≤10 分钟、一次性、单用途 elevated token，MCP 调用须携带，否则拒绝；elevated token 在 `mailbox put` 提交时校验并绑定 `plan_id`、单次消费，drain 信任已盖章的特权标记；7 天 scoped 密钥只代表账号身份、不能替代它；不得把密码写进 MCP 客户端配置。
- 跨根只允许一跳，**hop 由服务端从传输推导**，不接受计划字段；B 拒绝携带远端目标字段的指令。
- 传输实现范围（6.0.0）：`ssh` 与 `loopback` 已实现；`https`/`vpn` 档案与命令保留，客户端传输在 6.1 提供，调用失败码 `remote_unsupported_channel`。

### 2.5 日志与审计

- 每条命令原始控制台：`$DATA/logs/<account>/<module>/<version>/<plan_id>/console.txt`，stdout+stderr 原文、带时间戳；目录按账号 0700/ACL。
- 写入前做密钥脱敏（已知令牌/口令/私钥模式）；提交的密码永不落日志；控制台按账号子树隔离，管理员可读全部。
- 保留：每账号/模块/版本 1 万条或 100MB、30 天，先到先清；删除≠截断；回执保存日志摘要在删除后仍可查。
- `$DATA/audit/`：追加写、哈希链、应用内不可删；`recovery-login`、登录失败、账号/根生命周期、日志清除均记；清日志需二次认证并写审计。

### 2.6 刻意风险（显式接受，不隐藏）

| # | 风险 | 接受理由与后果 |
|---|---|---|
| 1 | `[legacy fallback password]` 是公开通用管理员口令 | 用户明确要求保留；读到本仓库的任何人在管理员首次改密前可登录；后果=可装代码/连远端；检测仅告警；对外文档必须写明 |
| 2 | 仅密码、无 MFA | 6.0.0 范围；四通道同强度；非回环监听根密钥签名必选（mTLS 可选加强）+ 节流 |
| 3 | 会话空闲 24h/绝对 7d 单因素 | 依赖吊销与 TTL；设备失窃风险 |
| 4 | 装槽/库=以根 OS 用户执行任意代码 | 应用层无沙箱；OS 隔离不在 6.0.0 范围 |
| 5 | 本地管理员持远端令牌可冒用远端账号 | 本机管理员≠服务器根管理员，天花板明示 |
| 6 | 管理员可读全部数据/日志 | 隔离只对非管理员成立 |
| 7 | 首次 `remote add` 为 TOFU | 已改先取指纹再提交密码；带外确认前的连接仍未经认证 |
| 8 | 日志保留 1 万条/100MB/30 天会删证据 | 回执保摘要；验收控制台证据须另存 |
| 9 | 允许显式非回环监听 | 否则 HTTPS/VPN 无意义；代价=风险 1、2 暴露到网络 |
| 10 | 保底哈希离开 `$SECRETS/` 可离线确认 | 固定字符串；控制=不进导出/备份 |
| 11 | 登录限流可被外部用来锁定唯一管理员 | 无在线恢复；`account unlock` 需 CLI/OS 访问并审计；15 分钟自动解锁 |
| 12 | 同一 OS 用户的任意进程等同根 | 可读 `$SECRETS/`、伪造会话戳、装槽；按账号隔离只对应用层调用者成立 |
| 13 | 管理员级 7 天 scoped MCP 密钥被盗=该管理员权限 | 含装槽/升级；elevated token 在 `mailbox put` 绑定 plan_id 并单次消费，7 天 scoped 密钥不能替代 |
| 14 | 静默安装的 `admin-password.txt` 首登前可读 | 仅当前用户 ACL/0600；不导出/备份；N22 断言删除 |
| 15 | 非回环信任依赖 TOFU+手动确认 | 无 PKI/CA 轮换；mTLS 可选 |
| 16 | 恢复时 secrets 缺失会改 `root_id` | 旧档案全部硬失败；`root backup --include-secrets` 可保住根身份，默认备份不含 secrets |

## 3. 槽

- 包：`.zip` + `slot-manifest.json`（name、version、entry、requirements、命令声明、参数 schema、结果路径）。
- 安装 `type=slot-install` → `$DATA/slots/<name>/<version>/`；同版本唯一；校验清单、入口、路径（拒绝绝对路径与 `..`）、可选签名。
- 卸载 `type=slot-uninstall`：活动任务引用该槽版本时拒绝并列出（胶囊头不阻止；删槽后旧胶囊运行会明确报缺槽）；只删槽目录与登记。
- 槽无队列、无常驻：一次指令一进程；槽不能装算子、不能嵌套槽。

## 4. 算子库

- 开发者 `operon library build <dir> --out dist/` → 确定性 `py3-none-any.whl`（排序、固定时间戳、同输入同 sha256）；校验 manifest、SDK、算子声明、引用、机密。
- 安装 `type=library-install` → `$DATA/libraries/<name>/<version>/`；多版本共存；同版本唯一。
- 卸载：被图引用时拒绝并列引用（胶囊已嵌源码，不算引用；运行不依赖库）；只删库目录与登记。
- 算子目录：`库:版本/算子名 → 外壳、schema、说明、声明槽版本`；按需查询，不读整库。

## 5. 资产计划

- `asset-plan/1`：entries（path、target、source、kind、mode、size、sha256、present、processed、selected）、roots、conflicts、created_at。
- 来源：local、git、http(s)、rsync、scp；未来 OCI。
- 工作区：`$DATA/workspaces/<account>/`（安装时创建）；本地来源规范化后必须落在该子树，拒绝 `..`、绝对路径逃逸、越界符号链接，拒绝 `$DATA/{accounts,remote,mailbox,receipts}`、`$SECRETS`、`$ROOT/releases`、`~/.ssh`、`/etc`；http(s) 拒绝 userinfo 与 fragment；N14 覆盖上述用例。
- 凭据由执行根持有，不进计划/胶囊/日志；跨根源不对/不通/文件变必须显式失败。
- 资产回执写 `$DATA/receipts/asset/`，含每 source 成败与 digest。

## 6. 图与胶囊

### 6.1 图

- 节点只存 `{library, library_version, operator}` 三个字段；槽名与槽版本由算子声明派生，不是用户输入。
- 建图 UI/CLI 只让用户选“库:版本 + 算子”；该库必须已安装且清单可读（否则 `library_not_installed`）。
- 算子 manifest 的 `"slot": {"name": ..., "version": ...}` 是**权威声明**：节点采用该算子即采用其槽名与槽版本；声明缺失或格式非法拒绝（`slot_invalid`）。
- 同一图内所有算子声明的槽版本必须一致；不一致在**建图时即拒绝**（`mixed_slot_versions`），`capsule-build` 再防御性复校验一次。
- 参数为字面值；无变量引用、无节点间数据传递。
- 建图只做静态校验（字段、类型、版本格式、算子声明、槽一致性）；不检查槽运行时是否安装/可用，运行前由根预检。
- `capsule-build` 从节点算子声明自动确定 `slot_version`，校验图内一致后写入胶囊头；拒绝计划中任何用户另行覆盖的 `slot_version`；头部不含 `slot_name`。最小示例：`docs/design/examples/operator-manifest-slot.json`。
- 保存/更新带 `expected_revision`，冲突显式返回。

### 6.2 胶囊

- 槽名不出现在头部；头部只保证 `slot_version` 与 `asset_plan` 固定存在，槽名由 B 用 `slot_version` 在本地槽注册表反查。
- 头部固定：`capsule_id`、名称、版本、生成端、时间、origin、`slot_version`、`asset_plan`、`entry`、`params`、`payload`（规范化 JSON）、`payload_sha256`、`capsule_sha256`（整文件）；`capsule_id` 无字段时=文件 sha256，两种形式格式永不改变。
- `slot_version` 由节点算子声明确定、构建时校验图内一致后写入；`asset_plan` 随图；两字段格式永不因协议演进改变。
- 构建 `type=capsule-build`：只需图，可带资产计划；UI/CLI/MCP 同一实现。
- 本地运行 `type=run`；跨根 `type=run-remote`：A 只发“槽版本 + 资产计划” → B 预检/试组装 → 成功才传胶囊 → B 执行 → 回执/结果回 A；失败回 A 失败清单，不传胶囊。
- 预检前置：头部可解析且含 `slot_version` 与 `asset_plan`（不要求 `slot_name`；B 用 `slot_version` 在 B 槽注册表反查槽名）；预检只查三项：槽版本存在且可启动、资产可组装（dry-run 不落盘）、环境可启动（dry-run）；**不查库/算子存在性**（源码已嵌，且允许跨根库版本不同）；失败直接展示清单，不传胶囊。
- 跨根一跳；B 不转发，服务端推导 hop 并拒绝嵌套远端目标。

## 7. 邮箱与模块

### 7.1 目录

```
$DATA/mailbox/<module>/<version>/
├─ inbox/     仅根服务可写（目录 0700）
├─ running/
└─ done/
```

- 每模块每版本一个邮箱；读取方只有根。
- 写入者是“应用层调用者”而非任意本地进程：用户通过 UI/CLI/MCP 调用根服务，根验证会话、角色后由根进程写入并盖章提交账号；直接落盘的文件没有会话戳，drain 拒绝并记审计。同一 OS 用户的任意进程可读 `$SECRETS/` 并伪造会话戳，此边界见风险 12。
- 非管理员提交写 `inbox/instructions/`，根按指令类型校验角色，通过后移入 `inbox/`；不通过写拒绝回执，不执行。
- 根可作为 UI/API 常驻进程接收命令，但**不轮询邮箱、不为每个模块起监听线程或定时器**：命令到达 → 根校验 → 写计划 + inbox → 同步调用模块解释器一次 → 写回执。邮箱只是持久记录与崩溃恢复（启动时一次性恢复扫描或显式 `drain`），不是常驻工作队列。
- “一次性”指每个计划只执行一次（`plan_id` + 回执去重）；模块解释器由根按需一次性拉起，不常驻、不自己轮询邮箱。
- 临时文件写在 `$DATA/mailbox/.staging/`，`os.replace` 原子入箱；drain 校验 schema；按 `plan_id` 去重，完成日志防重放。

### 7.2 模块

- 每个模块 `module.json`：用途、命令、schema、角色要求、日志目录。
- 根只做鉴权、转发、调度一次、记录；业务由模块解释器一次执行；无轮询。
- `module help/describe` 按需返回；MCP 工具描述从 `module.json` 生成。
- 网关（`$ROOT/gateway`）只是本机回环生命周期组件：随根服务启动，监听 `127.0.0.1` 随机端口，本地 TLS 自签证书固定；负责服务启停/升级切换/健康检查，不承载业务、不对外监听、不存凭据。

## 8. 运行与回执

- 命令路径：命令到达 → 鉴权/schema 校验 → 写计划与 inbox → 同步调用模块解释器一次 → 写回执；无轮询、无空闲扫描，崩溃恢复用启动时一次性 drain。
- `run`：校验头部与槽版本、检查资产、启动、捕获原始控制台、写结果与回执。
- 回执 `receipt/1`：id、kind、status、actor、origin、plan_id、detail、created_at；`$DATA/receipts/<kind>/`。
- 结果 `$DATA/runs/<run_id>/`：执行端算摘要，接收端校验；默认本人+管理员。
- 失败不包装成功；错误、退出码、日志路径一并回；可手动重试。
- 取消运行停止子进程并记取消回执。

## 9. UI

- 一种用户面（本机即根面），无“部署根面/用户面”之分；权限一致。
- 区域：根概览、库与槽、资产与算子、图与胶囊、运行与日志、账号、设置、远程连接、服务与安装。
- 浏览器只打开本机根；远程业务经本地根。
- 状态变更请求校验 Origin/Host、SameSite=Strict + CSRF；破坏性操作二次确认。

## 10. 安装、升级、卸载

### 10.1 安装器

- 同源：一个共享 payload（`payload-<version>.tar.zst` + `manifest.sha256`），三端 wrapper 共用；发布清单记录各产物 sha256。
- Windows：`OperonSetup-x64.exe`（Inno，签名），GUI 向导；默认用户级，目录可选；静默 `OperonSetup-x64.exe /VERYSILENT /DIR="D:\Operon"`；`install.ps1 -Dir <路径>` 为同参数薄包装；静默初始化密码写入安装目录 `admin-password.txt`（Windows 仅当前用户 ACL；POSIX 0600），首次成功登录或改密后立即删除，排除备份/导出；E2E 步骤 1 断言文件已不存在。
- macOS：`.pkg` 用户级主路径（安装器界面可选目录，默认 `~/Applications/Operon`；postinstall 首启向导设数据目录/端口）；发布前 `codesign --deep`、`notarytool submit --wait`、`stapler staple`、`spctl -a -vv`；`.dmg` 为便携备选。卸载用 `pkgutil --files` 清单删除 payload 再 `--forget`。
- Linux：`.run` 为用户级主路径（zenity/kdialog，无桌面文本回退；`--dir`）；`.deb`/`.rpm` 为系统包（程序装到只读 `/opt/operon`，数据根=运行服务的 OS 用户 `~/.local/share/operon`，升级/卸载交给包管理器）；验收按 `.run` 路径执行，系统包另测。
- 先下载、校验 `.sha256`、再安装；损坏包拒绝；离线安装用整包。
- 目标目录内不落 C: 临时文件；安装器自解包使用 OS 临时目录属已知例外（见不变式 13），安装完成清理；运行数据/日志/用户临时文件不落 C:。
- 服务器装根：用户 `ssh` 登录后本机执行安装器；**不支持以主机参数指定远端安装**。

### 10.2 根升级

- 状态机：`planned → downloaded → verified → applying → switching → done`，失败 `failed` 并按阶段回滚。
- 日志：`$DATA/upgrade-journal.json`（操作号、阶段、产物 sha256、时间、结果），重启按操作号续做或回滚。
- 校验：先校验包 sha256 与签名，再解到 `releases/<version>/`；`current` 用原子替换（Windows `MoveFileEx` / POSIX `rename`）。
- 切换前快照数据；切换失败恢复旧 `current` 与快照；旧版本保留 1 个。
- 用户级执行不需要系统管理员；系统级安装是可选路径、需要超级用户（`sudo`/管理员），装完仍以服务 OS 用户运行。
- 升级/重装语义：`root update` 与保留数据的重装保持 `root_id`（`$SECRETS/root-key` 不动）；只有“全新安装/恢复且 secrets 被清空”才产生新 `root_id`，旧档案硬失败。验收用 `6.0.1` 测试包。
- 备份：`operon root backup --out FILE` 默认备份 `$DATA`（不含 `$SECRETS`，不含 `$DATA/remote/`）；`--include-secrets` 显式把 `$SECRETS/root-key` 等纳入并警告（含根私钥的备份可伪造该根）。`operon root restore FILE [--include-secrets]`；带 secrets 恢复保持 `root_id`，不带则新 `root_id`、旧档案硬失败（风险 16）。

### 10.3 卸载

- Windows：GUI 卸载器（用户级，`OperonSetup-x64.exe /UNINSTALL` 同语义）；macOS：安装器内“卸载 Operon”，或按 `pkgutil --files` 清单删除 payload → `pkgutil --forget` → 删除 `~/Applications/Operon`，数据目录按确认保留或删除；Linux：`.run --uninstall` 或包管理器。
- 只保留一条用户路径：`operon root uninstall` 委托给本机卸载器，不另写逻辑。
- 数据默认保留；交互确认；不支持 `--remote` 卸载根。
- 槽/库经模块卸载：库被图引用时拒绝（胶囊已嵌源码，不算引用）；槽被活动任务引用时拒绝（胶囊头不阻止）。

## 11. 验收与发行

- Windows 本地 + 服务器：25 操作（23 步 + 5b/5c）+ 3 准备；物理安装/卸载中 1、19、23 为 UI+CLI，4 为服务器无头 CLI，5b/5c 为 CLI；其余 19 步 UI/MCP/CLI 各一次（66 次操作 + 4 条准备记录，见 E2E）。
- 边界用例 28 条（N1–N28，见 E2E；26 条负向 + 2 条正向对照：N20 https/vpn 成功、N26 解锁成功），结果全部与预期一致，才允许发行。
- 平台安装门禁 3 项（M1 Windows、M2 macOS、M3 Linux）各自留下载 + sha256 + 安装/升级/卸载记录；任一失败不得发行。
- README 发行目录：表格列 = 产品（根/槽/算子库）| 版本 | 产物 | sha256 | 大小 | 发行指针；根 `6.0.0` 按五个平台产物分五行，加槽 `1.0.0`、库 `1.0.0` 共七行，`docs/release-manifest.json` 为唯一来源，README 由它生成。
- 全过统一发行 `6.0.0`。

## 12. 不变式

1. 算子只来自库；槽无算子；图节点只存 `库:版本 + 算子`，槽版本由算子声明自动确定、构建校验一致后写入胶囊。
2. 胶囊头 `slot_version` + `asset_plan` 固定；头部不含 `slot_name`。
3. 跨根预检在 B 执行；成功才传胶囊，失败不传、只回清单；一跳，hop 服务端推导。
4. 邮箱每模块每版本一个；仅根写 inbox；角色校验后执行；一次性指令；命令到达即同步执行一次，无轮询、无空闲扫描。
5. 根命令含账号管理；业务无根级捷径。
6. 登录必须密码；MCP 用可撤销 scoped 会话；会话可过期、可撤销。
7. 远端只能经本地根；无裸远端 UI；非回环仅 API + 必选根密钥签名（mTLS 可选加强）。
8. 保底密码应用层不可见，存 `$SECRETS/`，首次改密删除，reset 不复活。
9. 根管理员应用内全权（账号、库、槽、根升级/备份/恢复、数据维护）；系统管理员只兜底网络层（特权端口、防火墙/NAT、VPN/DNS/证书）；系统级安装为可选路径、需超级用户；装槽/库=OS 用户代码执行，如实声明。
10. 日志按模块/版本存原文并脱敏；审计哈希链不可应用内删除。
11. 三端安装器同源、目录可选、先下载后安装。
12. 资产计划由执行根解析；凭据不进胶囊；本地来源限工作区。
13. 根进程及其启动的模块把 TEMP/TMP 重定向到 `$DATA/tmp`，运行数据/日志/用户临时文件不写 C:；装槽/库引入的第三方代码不受此约束（风险 4），验收用探针槽 N21；安装器自解包为已记录例外。
