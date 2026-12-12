# Operon 6.0.0 端到端验收矩阵

- 配套：`docs/design/OPERON-MODEL-6.0.0.md`
- 范围：Windows 本地根 + 远端服务器根
- 结论口径：全部通过才允许发行 6.0.0

## 口径

- 25 个操作步骤（23 步 + 5b/5c）+ 3 个准备步骤（P1 本地安装包下载校验；P2 服务器 SSH 与安装包上传；P3 平台门禁）+ 2 个资产计划阶段（A1 只在本地提取唯一资产计划；A2 把同一计划分发本地根与服务器根执行）
- 入口规则：步骤 4（服务器装根）仅 CLI（服务器无头）；步骤 1、19、23（装/卸根）只有 UI + CLI（安装前无 MCP、卸载后无 MCP）；5b/5c 仅 CLI；其余 19 步 UI、MCP、CLI 各一次。
- 执行次数：19×3 + 3×2 + 1×1 + 2×1 = 66 次操作执行；准备记录 4 条（P1 UI/CLI、P2 CLI、P3 CLI）；A1 三条入口（UI/MCP/CLI）、A2 两条入口（CLI/MCP）共 5 条；B、C、D 每组三接口各一条共 9 条；E 组四条各三接口共 12 条；合计 96 条记录。
- 全量操作覆盖：根命令 32 条 + 模块命令 12 条 + UI 操作 51 条 = 95 个唯一用户操作；按接口/分支拆分为矩阵 101 行，新增 90 条 O 记录；动作目录 399 条另设 31 条 F 目录一致性记录。全量执行记录 = 96 + 90 + 31 = 217 条。
- 业务命令一律经模块邮箱；下表给出根命令与 `--remote` 后的完整投递命令（`--module`/`--version`/`--kind`/`--file` 逐项写明）。

## 验收顺序（唯一执行顺序，S0–S15）

下表是**唯一执行顺序**；“操作表”里的 1–23/5b/5c 只是证据卷宗编号，不代表先后。每个阶段必须在目标接口各自完整跑一遍（同一流水线内不得换接口），前一阶段通过才进入下一阶段。

> 资产顺序固定为：本地准备算子库 → 本地从库并集提取唯一 asset plan → 同一计划分发给本地根与服务器根执行。服务器不再单独准备算子库或单独提取计划。

| 阶段 | 顺序 | 行为 | 接口 | 通过标准 |
|---|---|---|---|---|
| S0 准备与门禁 | P1→P2→P3 | 本地包下载校验；服务器 SSH/上传；平台门禁 | P1 UI+CLI；P2、P3 CLI | 哈希一致；ssh 免交互；M1 留证，M2/M3 未执行不得记通过 |
| S1 本地安装与首登 | 装根→首登改密→账号→日志 | 安装向导/静默；首次密码；管理员随机密码与 [legacy fallback password] 保底（应用层不可见、首改密删除）；建管理员/普通用户；日志目录 | UI/CLI（首装无 MCP）；账号三接口 | 根启动、登录成功、保底密码不可见、账号增删改可用、日志按模块/版本落盘 |
| S2 服务器根 | ssh 上机安装→登录→服务 | 无 `--host`，ssh 到服务器本机安装；生成管理员；loopback 监听 | CLI（无头） | 服务监听正确、管理员生成、登录成功 |
| S3 资产计划提取（本地唯一） ★ | 本地库并集→计划→probe→本地执行 | 只在本地生成一份 asset plan：逐条 probe 源、标注 ≤5GB/>5GB、sha/大小/来源；本地按该计划执行安装（≤5GB 全装，>5GB 跳过留原因） | UI/MCP/CLI | 计划内每条 source 有结论；计划文件可原样给服务器复用；本地 ≤5GB 资产就绪；>5GB 明确跳过 |
| S4 资产计划分发执行（本地+服务器） | 同一计划→本地根→服务器根 | 把本地提取的同一份计划分别投递本地根与服务器根执行：服务器全量（已有旧资源链接并 samefile 校验；缺失 ≤5GB 下载；>5GB 且无旧资源也下载）；断点续传实测；逐条状态核对 | 本地 UI/MCP/CLI；服务器 CLI/MCP | 两端每条都有 installed/linked/skipped/failed 结论；服务器无缺失；>5GB 无旧资源源已完整下载；续传有“中止→续传→sha 一致”记录 |
| S5 库多版本 | 装 2.0.0→装 2.0.1→同版本重装→显式卸载 | 新旧版本同存；同版本禁止共存；旧版本原地保留；只有显式卸载才删除 | UI/MCP/CLI | 两版本目录与登记同时存在；同版本重复安装被拒；卸载旧版后新版不受影响 |
| S6 槽与模块 | 槽 6.0.0→槽 6.0.1→模块 v1 | 槽多版本共存、默认最高版本；模块安装/启用/health；邮箱与回执 | UI/MCP/CLI | 清单/入口校验通过；v1 目录与登记平权保留；回执 ok |
| S7 模块解释器原子升级（B） | 本地+服务器各占槽→装 v2→立建新胶囊→运行 | 用 v1 构建大胶囊并在本地与服务器各启动一次占住槽；安装 v2（同版本禁共存、旧版本原地留）；立即用同一图重新构建胶囊（应选 v2）并运行；在途 v1 继续跑完 | UI/MCP/CLI | 在途 v1 完成且未被 v2 影响；新胶囊头部 slot_version=v2 且确实由 v2 执行；旧版本目录仍在；回滚恢复 v1；无半版本 |
| S8 图与胶囊 | 建图→生成胶囊→本地运行 | 节点只选 `库:版本 + 算子`；`slot_version` 由算子声明自动确定；`asset_plan` 固定；build；预检/执行/日志/回执 | UI/MCP/CLI | 节点三字段齐全；头部内容与声明一致；预检通过、回执 ok、日志落盘 |
| S9 远端跨根 | 四通道→头预检→传胶囊→远端运行 | remote add 回环/https/vpn/ssh（地址+账户+密码）；先传头部预检，成功才传胶囊，只一跳 | 本地 UI/MCP/CLI + 服务器 CLI | 四通道各自连通并各跑一次业务；预检失败不传胶囊；成功仅一跳；令牌保存 |
| S10 根运行中升级与连接恢复（C） | 有任务与连接时升级→重启→重连→扫邮箱/模块状态 | `root update --check` / `--apply --installer <安装包>`（`--status` 查状态）：旁路安装+原子切换；升级后直接连接之前已连接过的根（无需重新 remote add），扫描根解释器邮箱（`mailbox ls`）与模块解释器状态（`module list`/`env status`）；token 保持；任务完成或可重放；失败回滚 | UI/CLI/MCP | 旧 remote 记录直接可用；邮箱扫描与模块状态返回一致；升级中任务不丢；token 不失效；回滚可用 |
| S11 胶囊运行中断与恢复（D） | 运行中杀根/槽→interrupted→resume | 中断留下 interrupted 回执；resume 续跑；结果与不中断一致；无重复副作用；重复 resume 幂等 | UI/MCP/CLI | interrupted/resumed 回执链完整；结果 sha 一致；两次日志可查；重复 resume 不重复执行 |
| S12 权限差异（E） | 管理员 vs 普通用户四象限 | 账号管理；安装/删除；remote 与授权；运行与日志。CLI `forbidden`、MCP `permission_denied`、UI 管理员面板不渲染 | 三接口 | 每个越权都被拒并审计；UI 隐藏不等于授权，后端仍拒绝 |
| S13 升级/回滚/显式删除 | 模块→槽→根升级、回滚、逐项删除 | 升级均保留旧版本；显式删除模块/槽/库/账号/remote/回执；删除后不可用 | UI/MCP/CLI | 未显式删除的版本一律仍在且平权；删除后引用先拒后删 |
| S14 查询/审计/帮助/通知 | list/status/logs/receipt/mailbox/help/notify | 查询、分页、权限过滤、审计 | 三接口 | 结果一致、权限过滤正确、审计可查 |
| S15 全量覆盖补齐 | 101 行矩阵 + N1–N35 + F31 | 逐行补齐未覆盖接口与边界 | 按行 | 全部记录进 `docs/e2e-6.0.0/INDEX.md` |


## 准备

| # | 步骤 | 入口 | 内容 | 通过标准 |
|---|---|---|---|---|
| P1 | 下载并校验本地安装包 | UI：浏览器下载；CLI：`curl`/`Invoke-WebRequest` | 下载 `.exe` 与 `.sha256`，校验通过 | 哈希一致；损坏包被拒绝 |
| P2 | 服务器准备 | CLI（ssh） | SSH 登录、上传安装包与 `.whl`/`.zip` 到工作目录 | 目录可写；`ssh` 免交互可用 |
| P3 | 平台门禁 | CLI | 按“平台安装矩阵”逐平台检查：Windows `Get-FileHash` 校验 + `/VERYSILENT` 静默安装 + `/UNINSTALL` 卸载 + `admin-password.txt` 已删除；macOS `spctl`/`pkgutil`；Linux `dpkg`/`rpm`；各平台留下载+sha256+安装/升级/卸载记录 | M1 执行并留证；M2/M3 本次未执行（无 macOS/Linux 制品），不得记通过 |

## 操作表

| # | 步骤 | 执行端 | 入口 | 通过标准 |
|---|---|---|---|---|
| 1 | 本地安装根 | 本地 | UI：`OperonSetup-x64.exe` 向导（选目录、端口）；CLI：`install.ps1 -Dir D:\Operon` 或 `/VERYSILENT /DIR=` | 根启动、初始密码只显示一次、登录成功、`admin-password.txt` 已删除 |
| 2 | 本地安装算子库 | 本地 | UI：库页导入 `.whl`；CLI/MCP：`mailbox put --module library-installer`（`library-install` 计划） | 版本登记、算子目录可查、回执 ok |
| 3 | 本地安装槽 | 本地 | UI：槽页导入 `.zip`；CLI/MCP：`mailbox put --module slot-installer` | 版本登记、清单/入口校验通过 |
| 4 | 服务器安装根 | 服务器 | CLI（无 UI）：`ssh` 登录后本机 `OperonSetup-x64.exe /VERYSILENT /DIR`（Windows）或 `.run --dir`（Linux） | loopback 启动、管理员生成 |
| 5 | 本地连接服务器 | 本地 | UI：远程页；CLI/MCP：`operon remote add --name srv --channel ssh --ssh-host srv --account lihj --target 127.0.0.1:8443` | root_id 交换、B 已建 grant 校验通过、令牌保存、连通 |
| 5b | 本地登记 https 通道 | 本地 | CLI：`operon remote add --name srv-https --channel https --target https://127.0.0.1:8443 --account <acct>` | 根已开启非回环监听并确认；指纹核对、令牌保存；执行一次业务并记通道 |
| 5c | 本地登记 vpn 通道 | 本地 | CLI：`operon remote add --name srv-vpn --channel vpn --target <私网IP>:8443 --account <acct>` | 根已开启非回环监听并确认；指纹核对、令牌保存；执行一次业务并记通道=vpn |
| 6 | 服务器执行资产计划（无需服务器库） | 服务器 | CLI/MCP：（计划由本地生成并分发） | 服务器按计划逐条 installed/linked/skipped/failed；不安装算子库；无旧资源的 >5GB 源完整下载；续传记录一致 |
| 7 | 服务器安装槽 | 服务器 | CLI/MCP：`operon mailbox put --module slot-installer --version 1 --kind slot-install --file /tmp/slot-install.json --remote srv` | 服务器槽登记、版本一致 |
| 8 | 本地提取资产清单 | 本地 | UI：资产计划页；CLI/MCP：`mailbox put --module asset`（`asset-plan`） | 计划含目录结构、选中项、来源 |
| 9 | 发布给服务器 | 本地→服务器 | UI：远程资产页；CLI/MCP：`operon mailbox put --module asset --version 1 --kind asset-plan --file /tmp/asset-plan.json --remote srv` | 服务器回执 ok、计划可见 |
| 10 | 检查服务器资产准备 | 服务器 | UI：资产状态；CLI/MCP：`operon mailbox put --module asset --version 1 --kind asset-query --file /tmp/asset-query.json --remote srv` | 每个 source 就绪/缺失明确 |
| 11 | 本地建图 | 本地 | UI：画布；CLI/MCP：`mailbox put --module graph` | 用户逐节点只选 `库:版本 + 算子`；节点三字段齐全；该库已安装、算子声明可读；槽版本由声明派生，同图声明不一致即拒绝 |
| 12 | 本地生成胶囊 | 本地 | UI：生成；CLI/MCP：`mailbox put --module capsule-build` | 头部 `slot_version` 由算子声明自动确定（图内一致校验通过），另固定 `asset_plan`；不含 `slot_name`；sha 可查 |
| 13 | 服务器生成胶囊 | 服务器 | UI：远程生成；CLI/MCP：`operon mailbox put --module graph --version 1 --kind publish --file /tmp/graph.json --remote srv`，再 `operon mailbox put --module capsule-build --version 1 --kind build --file /tmp/graph.json --remote srv`；产物用 `operon mailbox put --module capsule-import --version 1 --kind capsule-import --file /tmp/capsule.operon --remote srv` 回传 | 服务器侧复校验槽版本一致后构建，头部同上；产物回传本地 |
| 14 | 本地运行胶囊 | 本地 | UI：运行；CLI/MCP：`mailbox put --module run` | 预检通过、执行、回执、日志、结果 |
| 15 | 服务器运行胶囊 | 服务器 | UI：远程运行；CLI/MCP：`operon mailbox put --module run-remote --version 1 --kind run --file /tmp/run-remote.json --remote srv` | A 只发槽版本+资产计划；B 预检/试组装成功才传胶囊；B 执行，回执/结果回 A；失败展示清单、不传胶囊 |
| 16 | 服务器删算子库 | 服务器 | UI/MCP/CLI：先 `operon mailbox put --module graph --version 1 --kind delete --file /tmp/graph-delete.json --remote srv` 删除步骤 13 发布的服务器图，再 `operon mailbox put --module library-installer --version 1 --kind library-uninstall --file /tmp/library-uninstall.json --remote srv` | 无图引用后删除并登记消失；有引用时先拒绝并列出 |
| 17 | 服务器删槽 | 服务器 | UI/MCP/CLI：`operon mailbox put --module slot-installer --version 1 --kind uninstall --file /tmp/slot-uninstall.json --remote srv` | 活动任务引用时拒绝；无引用时删除 |
| 18 | 服务器升级 | 服务器 | UI：服务页；CLI：`root update --check`、`root update --apply --installer <包> --version <版本>`；MCP：`operon_root_command(['root','update',...])` | 旁路安装、指针切换、数据保留、失败回滚 |
| 19 | 服务器卸载 | 服务器 | UI：本机卸载页；CLI：`root uninstall` | 程序移除、数据保留（默认） |
| 20 | 本地删算子库 | 本地 | UI/MCP/CLI：先 `graph` 邮箱删除本地图，再 `library-uninstall` | 无图引用后删除；有引用时先拒绝并列出 |
| 21 | 本地删槽 | 本地 | UI/MCP/CLI：`operon mailbox put --module slot-installer --version 1 --kind uninstall --file /tmp/slot-uninstall.json` | 引用检查、删除 |
| 22 | 本地升级 | 本地 | UI：服务页；CLI：`root update`；MCP：`operon_root_command(['root','update',...])`（`--status` 查状态） | 版本切换、数据保留、失败回滚 |
| 23 | 本地卸载 | 本地 | UI：卸载页；CLI：`root uninstall` | 程序移除、数据保留 |

## 全量操作覆盖矩阵（按执行顺序）

本节把“暴露给用户的操作”按执行顺序逐条列出，作为 25 步主链、P/A/B/C/D、N1–N35 之外的**覆盖层**：主链证明业务闭环，本节证明没有漏测的入口。

- 枚举口径：根命令面 32 条 + 模块命令 12 条 + UI 页面操作 51 条 = **95 个唯一用户操作**；按接口/分支拆分为 **101 行**（每行一个可执行操作；同一操作的多接口写在同一行接口列，破坏性分支单独成行）。
- 记录口径：已有 96 条记录覆盖的行标“步骤 k / A1 / B1–B3”等；未覆盖的接口新增 **90 条 O 记录**（按操作行计，一行内各接口共用一条记录；仅补 MCP 接口的行带 `-MCP` 后缀）；目录一致性另设 **31 条 F 记录**（每个动作组一条）；O 系列是本次新增记录序列，与 P/A/B/C/D/N 语义隔离、编号不冲突。全量合计 **217 条**。
- 行内 `Rnn` 指本表行号，`Onn` 为新增记录号；O 记录的证据与步骤记录同目录归档（`docs/e2e-6.0.0/`）。

模块方法（12 个）有两种等价调用：`operon <module> <command>` 与 `mailbox put --module <module> --version 1 --kind <kind> --file <json>`。下表统一写 mailbox 形式并给出 kind，执行时可用前者简化；对应关系为 `asset status`=`asset-query`、`capsule build`=`capsule-build`、`env status`=`env-status`、`graph save`=`graph`、`graph delete`=`graph-delete`、`library-installer install`=`library-install`、`library-installer uninstall`=`library-uninstall`、`run run`=`run`、`run remote`=`run-remote`、`slot-installer install`=`slot-install`、`slot-installer uninstall`=`slot-uninstall`、`slot-pack pack`=`slot-pack`；`slot-run` 清单无命令，只有模块生命周期。

### 阶段 0：安装、首次登录与根状态

| 序号 | 操作（真实命令 / action id / UI 页面） | 接口 | 前置 | 通过判据 | 记录号 |
|---|---|---|---|---|---|
| 1 | 本地安装根：`OperonSetup-x64.exe` 向导（目录 `D:\Operon`、端口）或 `install.ps1 -Dir D:\Operon`；`/VERYSILENT /DIR=` 静默安装 | UI / CLI | P1 安装包与 sha256 已校验 | 根启动；初始密码只显示一次；`admin-password.txt` 已删除 | 步骤1 |
| 2 | 首次登录：UI 登录页；`operon login --user admin --password-stdin`；MCP `operon_root_command(["login","--user","admin","--password-stdin"])` | UI / CLI / MCP | 步骤1 已安装 | 会话建立；错误密码被拒 | 步骤1 + O01-MCP |
| 3 | 登出：`operon logout`；MCP 壳命令 `logout` | CLI / MCP | 已登录 | 令牌失效；随后调用被拒 | O02 |
| 4 | 会话查询：`operon profile`；MCP 壳命令 `profile` | CLI / MCP | 已登录 | 用户名/角色/root_id/会话剩余时间正确 | O03 |
| 5 | 根状态：UI 服务页“状态”；`operon root status`；MCP 壳命令 `root status` | UI / CLI / MCP | 根运行中 | version/root_id/监听地址/通道与 UI 一致 | O04 |
| 6 | 根暴露模式：`operon root mode`；`operon root mode public --confirm-external`；`operon root mode loopback`；MCP 壳命令 `root mode` | CLI / MCP | R5 已完成 | 模式切换生效；非回环必须显式确认（N9/N19） | O05 |
| 7 | 帮助与发现：`operon help`、`operon --version`；MCP `operon_actions` / `operon_guide` | CLI / MCP | 已登录 | 命令树与 6.0.0 目录一致；未知命令/动作报错 | O06 |

验收勾选：
- [ ] 安装根后 `admin-password.txt` 不存在，初始密码只出现一次
- [ ] 登录/登出/`profile` 三态可复现
- [ ] `root status` 三接口一致

### 阶段 1：账号、身份与权限

| 序号 | 操作（真实命令 / action id / UI 页面） | 接口 | 前置 | 通过判据 | 记录号 |
|---|---|---|---|---|---|
| 1 | 账号引导：UI 首次向导；`operon account bootstrap --user admin`；MCP 壳命令 `account bootstrap` | UI / CLI / MCP | 步骤4 服务器根首次启动 | admin 创建；重复 bootstrap 被拒 | O07 |
| 2 | 账号列表：`operon account list`；MCP 壳命令；UI 用户页“刷新身份” | UI / CLI / MCP | 已登录 admin | 账号/角色/状态与 UI 一致 | O08 |
| 3 | 创建账号：`operon account create lihj --role admin`；MCP 壳命令；UI 用户页新建 | UI / CLI / MCP | admin 已登录 | 用户名唯一；弱密码被拒（N24） | O09 |
| 4 | 禁用账号：`operon account disable lihj`；MCP 壳命令 | CLI / MCP | 账号已创建 | 禁用后登录失败；已有会话失效 | O10 |
| 5 | 启用账号：`operon account enable lihj`；MCP 壳命令 | CLI / MCP | 账号被禁用 | 可重新登录 | O11 |
| 6 | 重置密码：`operon account reset lihj`；MCP 壳命令 | CLI / MCP | 账号存在 | 一次性密码只显示一次；旧密码失效 | O12 |
| 7 | 解锁账号：`operon account unlock lihj`；MCP 壳命令 | CLI / MCP | 连续失败已锁定（N26 前置） | 解锁后可登录；未锁定账号返回明确状态 | O13 |
| 8 | 修改密码：`operon account password --user lihj`；MCP 壳命令 | CLI / MCP | 以目标账号登录 | 新密码生效；旧密码失效 | O14 |
| 9 | 授权：`operon grant add --account lihj --client-root-id <root_id> --ttl 3600`（跨机加 `--remote srv`）；MCP 壳命令 | CLI / MCP | 步骤5 已交换 root_id | 授权记录生成；越权调用被拒（N2） | O15 |
| 10 | 授权列表：`operon grant list [--remote srv]`；MCP 壳命令 | CLI / MCP | 已有授权 | 与 add 一致；过期项不显示 | O16 |
| 11 | 撤销授权：`operon grant revoke --grant-id <id> [--remote srv]`；MCP 壳命令 | CLI / MCP | 授权存在 | 撤销后调用返回 403；重复撤销幂等 | O17 |

验收勾选：
- [ ] bootstrap 只能执行一次；重复执行返回稳定错误
- [ ] 账号八种状态变更均有 CLI/MCP 记录
- [ ] grant 越权与撤销各留一条负向证据

### 阶段 2：库、槽与模块

| 序号 | 操作（真实命令 / action id / UI 页面） | 接口 | 前置 | 通过判据 | 记录号 |
|---|---|---|---|---|---|
| 1 | 模块列表：`operon module list`；MCP 壳命令 | CLI / MCP | 根运行中 | 9 个模块齐全：asset/capsule/env/graph/library-installer/run/slot-installer/slot-pack/slot-run | O18 |
| 2 | 模块帮助：`operon module help library-installer`；MCP 壳命令 | CLI / MCP | 模块已登记 | kind/参数/权限/示例完整 | O19 |
| 3 | 模块描述：`operon module describe library-installer`；MCP 壳命令 | CLI / MCP | 模块已登记 | manifest 字段完整；未知模块报错（N7） | O20 |
| 4 | 构建算子库：UI 库页“构建算子库” | UI | 库源码就绪 | 构建任务入队；进度与日志可见 | O21 |
| 5 | 取消构建：UI 库页“取消构建” | UI | 构建运行中 | 状态 cancelled；无残留进程 | O22 |
| 6 | 导入 .whl：UI 库页；`operon mailbox put --module library-installer --version 1 --kind library-install --file D:\OperonVerify\library-install.json`；MCP 工具 `library-installer__install` | UI / CLI / MCP | P1/P2；库包 sha256 已记录 | 版本登记；回执 ok；指纹一致 | 步骤2 + O23-MCP |
| 7 | 本地浏览库：UI 库页“本地浏览” | UI | 库已安装 | 算子/版本/依赖可见 | O24 |
| 8 | 远端检查：UI 库页“远端检查” | UI | 连接 srv 已建立 | 远端库版本对比结果正确 | O25 |
| 9 | 远端同步：UI 库页“远端同步” | UI | R26 已完成 | 差异清零；回执 ok | O26 |
| 10 | 槽安装：UI 槽页；`operon mailbox put --module slot-installer --version 1 --kind slot-install --file D:\OperonVerify\slot-install.json`；MCP 工具 `slot-installer__install` | UI / CLI / MCP | 步骤2 算子库已装 | 清单/入口校验；active 槽登记 | 步骤3 + O27-MCP |
| 11 | 槽打包：`operon mailbox put --module slot-pack --version 1 --kind slot-pack --file D:\OperonVerify\slot-pack.json`；MCP 工具 `slot-pack__pack` | CLI / MCP | 槽已安装 | 产物 sha256 稳定；清单一致 | O28 |

验收勾选：
- [ ] 9 个模块全部出现在 `module list`
- [ ] 库/槽安装回执的 sha256 与安装包一致
- [ ] 删库/删槽前的依赖检查留证

### 阶段 3：资产准备与发布

| 序号 | 操作（真实命令 / action id / UI 页面） | 接口 | 前置 | 通过判据 | 记录号 |
|---|---|---|---|---|---|
| 1 | 资产状态：UI 资产页“刷新资产库”；`operon mailbox put --module asset --version 1 --kind asset-query --file D:\OperonVerify\asset-query.json [--remote srv]`；MCP 工具 `asset__status` | UI / CLI / MCP | 步骤6/10 资产已装 | 资产清单/缺失项与 UI 一致 | 步骤10 + O29-MCP |
| 2 | 资产计划并集：`operon assets plan union --library-root <library_root>`；MCP 动作 `assets_plan` | CLI / MCP | 步骤2 算子库已装 | 并集清单；重复/冲突项标注 | A1 |
| 3 | 资产安装与探测：`operon assets install --max-bytes 5368709120`；`operon assets probe`；MCP 同动作 | CLI / MCP | R31 已生成清单 | 字节上限生效；probe 全绿；超限拒绝（N5） | A1 |
| 4 | 资产计划发布：`operon mailbox put --module asset --version 1 --kind asset-plan --file D:\OperonVerify\asset-plan.json --remote srv`；MCP 动作 `asset_plan` | CLI / MCP | R31 已完成 | 服务器计划 ok；指纹一致 | 步骤9 + O30-MCP |

验收勾选：
- [ ] 资产计划并集与发布计划 sha256 一致
- [ ] 字节上限负向用例（N5）留证
- [ ] 服务器计划与本地计划指纹一致

### 阶段 4：图、计划与胶囊

| 序号 | 操作（真实命令 / action id / UI 页面） | 接口 | 前置 | 通过判据 | 记录号 |
|---|---|---|---|---|---|
| 1 | 画布编辑：UI 图页拖拽节点/连线 | UI | 算子已安装 | 可增删节点/连线；revision 递增 | 步骤11 |
| 2 | 图保存：`operon mailbox put --module graph --version 1 --kind graph --file D:\OperonVerify\graph.json`；MCP 工具 `graph__save` | CLI / MCP | R34 画布有内容 | revision 冲突被拒（N14）；回执 ok | 步骤11 + O31-MCP |
| 3 | 图删除：`operon mailbox put --module graph --version 1 --kind graph-delete --file D:\OperonVerify\graph-delete.json`；MCP 工具 `graph__delete` | CLI / MCP | 图已保存 | 删除后不可读；被计划/胶囊引用时拒绝 | 步骤16 + O32-MCP |
| 4 | 算子搜索：UI 算子页搜索框 | UI | 库已安装 | 关键词命中；空结果有提示 | O33 |
| 5 | 查看绑定：UI 算子详情“绑定” | UI | 库已安装 | 参数/端口/资源绑定可见 | O34 |
| 6 | 计划新建草稿：UI 计划页“新建” | UI | 图已保存 | 生成草稿 id | O35 |
| 7 | 计划保存：UI 计划页“保存” | UI | R39 草稿存在 | 版本 +1；并发冲突有提示 | O36 |
| 8 | 计划判就绪：UI 计划页“判就绪” | UI | R40 已保存 | 缺参/缺资产给出具体原因（N16） | O37 |
| 9 | 计划发布：UI 计划页“发布” | UI | R41 就绪通过 | 发布版本不可变；回滚点保留 | O38 |
| 10 | 编辑资源来源：UI 计划页“资源来源” | UI | R39 草稿存在 | 来源保存；非法路径被拒（N17） | O39 |
| 11 | 胶囊封装：UI 胶囊页“封装”；`operon actions capsule.repack`；MCP 工具 `capsule_repack` | UI / CLI / MCP | R42 计划已发布 | 新胶囊 id；内容 sha 记录 | O40 |
| 12 | 胶囊构建：UI 胶囊页“构建”；`operon mailbox put --module capsule --version 1 --kind build --file D:\OperonVerify\graph.json`；MCP 工具 `capsule__build` | UI / CLI / MCP | R35 图已保存 | 产物 sha256；构建日志完整 | 步骤12 + O41-MCP |
| 13 | 胶囊导出：UI 胶囊页“导出”；`operon actions capsule.export`；MCP 工具 `capsule_export` | UI / CLI / MCP | R45 构建成功 | 导出包可校验；跨机 sha 一致 | O42 |
| 14 | 胶囊接受：UI 胶囊页“接受”；`operon actions capsule.accept`；MCP 工具 `capsule_accept` | UI / CLI / MCP | R45 构建成功 | 状态 accepted；重复接受幂等 | O43 |
| 15 | 胶囊拒绝：UI 胶囊页“拒绝”；`operon actions capsule.reject`；MCP 工具 `capsule_reject` | UI / CLI / MCP | R45 构建成功 | 状态 rejected；原件不删除 | O44 |
| 16 | 胶囊导入：`operon actions capsule.import --file D:\OperonVerify\capsule.zip`；MCP 工具 `capsule_import`（G4：无 `capsule-import` 模块） | CLI / MCP | R46 导出包存在 | 导入校验；指纹不一致拒绝（N15） | O45 |
| 17 | 胶囊列表与检视：`operon actions capsule.list`、`capsule.inspect`；MCP 同名工具 | CLI / MCP | 已有胶囊 | 与 UI 列表一致；字段完整 | O46 |

验收勾选：
- [ ] 图 revision 冲突（N14）留证
- [ ] 胶囊构建/导出/接受/拒绝四态齐全
- [ ] 计划就绪失败原因可复现

### 阶段 5：本地/服务器运行与恢复

| 序号 | 操作（真实命令 / action id / UI 页面） | 接口 | 前置 | 通过判据 | 记录号 |
|---|---|---|---|---|---|
| 1 | 本地运行：UI 运行页；`operon mailbox put --module run --version 1 --kind run --file D:\OperonVerify\run.json`；MCP 工具 `run__run` | UI / CLI / MCP | R45 胶囊构建成功 | 回执 ok；结果 sha 与不中断运行一致 | 步骤14 + O47-MCP |
| 2 | 服务器运行：`operon mailbox put --module run --version 1 --kind run-remote --file D:\OperonVerify\run-remote.json --remote srv`；MCP 工具 `run__remote` | CLI / MCP | 步骤6 服务器库已装 | 服务器回执；结果回传 sha 一致 | 步骤15 + O48-MCP |
| 3 | 任务刷新：UI 任务页“刷新” | UI | R51 已提交任务 | 状态流转可见 | O49 |
| 4 | 任务筛选：UI 任务页筛选器 | UI | 存在多状态任务 | 按状态/入口过滤准确 | O50 |
| 5 | 查看控制台：UI 任务页“控制台” | UI | 任务运行中 | 流式输出；断线重连后补齐 | O51 |
| 6 | 结果刷新：UI 结果页“刷新” | UI | R51 完成 | 结果与 sha 可下载 | O52 |
| 7 | 环境刷新：UI 环境页“刷新” | UI | 根运行中 | 组件/版本/状态可见 | O53 |
| 8 | 环境准备/安装：UI 环境页“准备 安装” | UI | R57 已列出缺失组件 | 依赖安装成功；失败可重试 | O54 |
| 9 | 环境重试：UI 环境页“重试” | UI | 一次安装失败 | 重试幂等；不重复写坏 | O55 |
| 10 | 环境取消：UI 环境页“取消” | UI | 安装进行中 | 取消后无半装残留 | O56 |
| 11 | 查看环境日志：UI 环境页“日志” | UI | R58 已执行 | 日志可定位失败步骤 | O57 |
| 12 | 环境状态：`operon mailbox put --module env --version 1 --kind env-status --file D:\OperonVerify\env-status.json`；MCP 工具 `env__status` | CLI / MCP | 根运行中 | 与 UI 一致；缺依赖给清单 | O58 |
| 13 | 运行期韧性：按 B1–B3 / C1–C3 / D1–D3 原文执行（C 用 `update.check/apply`，D 的 `capsule resume` 见 G2） | UI / CLI / MCP | 见 B/C/D 各组 | 按各组通过标准 | B1–B3、C1–C3、D1–D3 |

验收勾选：
- [ ] 本地与服务器运行结果 sha 一致
- [ ] B/C/D 九条记录齐全
- [ ] 控制台断线重连补齐

### 阶段 6：远端、通道与文件树

| 序号 | 操作（真实命令 / action id / UI 页面） | 接口 | 前置 | 通过判据 | 记录号 |
|---|---|---|---|---|---|
| 1 | 添加远端：UI 远程页；`operon remote add --name srv --channel ssh --ssh-host srv --account lihj --target 127.0.0.1:8443`；MCP 壳命令 `remote add` | UI / CLI / MCP | 步骤4 服务器根已装 | root_id 交换；grant 校验；令牌保存 | 步骤5 + O59-MCP |
| 2 | 列出远端：`operon remote list`；MCP 壳命令；UI 连接页“刷新连接” | UI / CLI / MCP | R64 已登记 | 与配置一致；敏感字段脱敏 | O60 |
| 3 | 查看远端：`operon remote show srv`；MCP 壳命令 | CLI / MCP | R64 已登记 | 通道/目标/指纹完整 | O61 |
| 4 | 连接探测：`operon remote connect srv`；MCP 壳命令；UI 连接页“连接” | UI / CLI / MCP | R64 已登记 | 握手成功；错误主机被拒（N8） | O62 |
| 5 | 断开连接：UI 连接页“断开” | UI | R67 已连接 | 状态 disconnected；本地任务不受影响 | O63 |
| 6 | 树刷新：UI 树页“刷新树” | UI | R67 已连接 | 根目录懒加载 | O64 |
| 7 | 懒加载目录：UI 树页展开目录 | UI | R69 已刷新 | 只取当前层；大目录不阻塞 | O65 |
| 8 | 树搜索：UI 树页搜索 | UI | R69 已刷新 | 命中/超时提示清晰 | O66 |
| 9 | 预览文件：UI 树页预览 | UI | R69 已刷新 | 文本/二进制区分；不落盘 | O67 |

验收勾选：
- [ ] srv/srv-https/srv-vpn 三通道各一次业务
- [ ] 断开后本地任务不受影响
- [ ] 树懒加载不整树物化

### 阶段 7：升级与回滚

| 序号 | 操作（真实命令 / action id / UI 页面） | 接口 | 前置 | 通过判据 | 记录号 |
|---|---|---|---|---|---|
| 1 | 检查更新：UI 服务页；`operon actions update.check`；MCP 工具 `update_check` | UI / CLI / MCP | 步骤2 库已装 | 当前版本/可用版本/通道正确 | 步骤18 |
| 2 | 更新状态：`operon actions update.state`；MCP 工具 `update_state` | CLI / MCP | R74 已检查 | 下载/校验/切换进度可见 | O68 |
| 3 | 下载更新：`operon actions update.download`；MCP 工具 `update_download` | CLI / MCP | R74 有可用版本 | 包 sha256 校验；断点续传 | O69 |
| 4 | 应用更新：UI 服务页“升级”；`operon actions update.apply`；MCP 工具 `update_apply` | UI / CLI / MCP | R76 下载完成 | 原子切换；失败回滚（N12） | 步骤18 |

验收勾选：
- [ ] `update.check` 与 `update.apply` 各三接口
- [ ] 升级失败自动回滚（N12）留证
- [ ] 升级前后版本与进程启动时间留证

### 阶段 8：卸载与清理（破坏性）

| 序号 | 操作（真实命令 / action id / UI 页面） | 接口 | 前置 | 通过判据 | 记录号 |
|---|---|---|---|---|---|
| 1 | 槽卸载：UI 槽页删除；`operon mailbox put --module slot-installer --version 1 --kind slot-uninstall --file D:\OperonVerify\slot-uninstall.json`；MCP 工具 `slot-installer__uninstall` | UI / CLI / MCP | R29 已安装；无运行中任务 | 槽移除；数据保留策略生效 | 步骤17/21 |
| 2 | 库卸载：UI 库页删除；`operon mailbox put --module library-installer --version 1 --kind library-uninstall --file D:\OperonVerify\library-uninstall.json`；MCP 工具 `library-installer__uninstall` | UI / CLI / MCP | 无运行中任务 | 版本移除；依赖检查拒绝危险删除 | 步骤16/20 |
| 3 | 删除账号：`operon account delete lihj`；MCP 壳命令 | CLI / MCP | 非最后 admin | 删除后令牌失效；最后 admin 拒绝（N22） | O70 |
| 4 | 移除远端：`operon remote remove srv`；MCP 壳命令 | CLI / MCP | 无在途任务 | 配置删除；本地令牌清理 | O71 |
| 5 | 卸载根：UI 卸载页；`OperonSetup-x64.exe /UNINSTALL`（G1：无 `operon root uninstall`） | UI / CLI | 数据已备份 | 服务停止；数据默认保留；端口释放 | 步骤19/23 |
| 6 | 残留检查：`Test-Path D:\Operon`、`Get-Process operon*`、`ss -ltnp` | CLI | R82 已卸载 | 无进程/端口/临时文件；数据目录保留 | O72 |
| 7 | 卸载后登录拒绝：`operon login --user admin --password-stdin` | CLI | R82 已卸载 | 连接失败而非 500；错误信息明确 | O73 |

验收勾选：
- [ ] 卸载后端口/进程/临时文件清零，数据目录保留
- [ ] 最后 admin 删除被拒（N22）
- [ ] 卸载后登录返回连接错误而非 500

### 阶段 9：审计、回执、日志与查询

| 序号 | 操作（真实命令 / action id / UI 页面） | 接口 | 前置 | 通过判据 | 记录号 |
|---|---|---|---|---|---|
| 1 | 通用投递：`operon mailbox put --module run --version 1 --kind run --file D:\OperonVerify\run.json`；MCP 壳命令 | CLI / MCP | 模块已装 | 幂等键生效；重复投递去重（N6） | 步骤2（代表） |
| 2 | 邮箱列表：`operon mailbox ls --module run --version 1 --state inbox`；MCP 壳命令 | CLI / MCP | R85 已投递 | 状态筛选准确；分页正确 | O74 |
| 3 | 回执列表：UI 回执页“刷新”；`operon receipt ls [--plan-id]`；MCP 壳命令 | UI / CLI / MCP | R85 已投递 | 与投递一一对应 | O75 |
| 4 | 回执详情：`operon receipt show <plan_id>`；MCP 壳命令 | CLI / MCP | 回执存在 | 状态链/错误码/产物 sha 完整 | O76 |
| 5 | 等待回执：`operon receipt wait <plan_id> --timeout 60`；MCP 壳命令 | CLI / MCP | 回执存在 | 超时非 0；成功返回 ok | O77 |
| 6 | 根审计：`operon root audit`；MCP 壳命令；UI 服务页审计 | UI / CLI / MCP | 已产生多类操作 | 事件齐全；顺序与时间戳正确 | O78 |
| 7 | 通知诊断刷新：UI 通知页“刷新诊断” | UI | 根运行中 | 通道/队列状态可见 | O79 |
| 8 | 模板刷新：UI 模板页“刷新” | UI | 根运行中 | 模板清单/版本正确 | O80 |
| 9 | 解析脚本：UI 发布页“解析脚本” | UI | 脚本文件就绪 | AST/参数解析结果与源码一致 | O81 |
| 10 | 发布算子：UI 发布页“发布” | UI | R93 解析通过 | 发布版本生成；回滚点保留 | O82 |
| 11 | 刷新查看器：UI 发布页“刷新查看器” | UI | R94 已发布 | 新版本可见 | O83 |
| 12 | 浏览算子库：UI 发布页“浏览” | UI | 库已安装 | 搜索/分页正确 | O84 |
| 13 | 查看参数/脚本/依赖：UI 发布页三视图 | UI | R96 已选中算子 | 三视图与源码一致 | O85 |
| 14 | 读取源码：UI 发布页“源码” | UI | R96 已选中算子 | 只读；大文件截断提示 | O86 |
| 15 | 存储刷新：UI 存储页“刷新” | UI | 根运行中 | 用量/配额准确 | O87 |
| 16 | 索引刷新：UI 索引页“刷新” | UI | 根运行中 | 索引状态/重建入口可用 | O88 |
| 17 | 示例刷新：UI 示例页“刷新” | UI | 根运行中 | 示例清单正确 | O89 |
| 18 | 打开示例图：UI 示例页“打开” | UI | R101 已刷新 | 载入画布；只读提示 | O90 |

验收勾选：
- [ ] 查询类操作 UI/CLI/MCP 各一次（见 9.1）
- [ ] 回执状态链完整
- [ ] `root audit` 事件顺序正确

### 9.1 查询类操作按接口各测一次

| 查询操作 | UI | CLI | MCP | 记录 |
|---|---|---|---|---|
| 根状态 | 服务页“状态” | `root status` | `root status` | O04 |
| 账号列表 | 用户页“刷新身份” | `account list` | `account list` | O08 |
| 模块列表 | —（无模块页，用 `help`） | `module list` | `module list` | O18 |
| 模块描述 | — | `module describe <m>` | `module describe <m>` | O20 |
| 资产状态 | 资产页“刷新资产库” | `mailbox put --module asset --kind asset-query` | `asset__status` | 步骤10 + O29-MCP |
| 图列表 | 画布/库页 | `mailbox ls --module graph --state done` | `graph` 工具族 | 步骤11 + O31-MCP |
| 计划列表 | 计划页列表 | `operon actions workflow.list` | `workflow_list` | F13 |
| 胶囊列表 | 胶囊页列表 | `operon actions capsule.list` | `capsule_list` | O46 |
| 任务/结果 | 任务页、结果页 | `receipt ls` | `receipt ls` | O49 / O52 |
| 环境状态 | 环境页“刷新” | `env__status` 投递 | `env__status` | O58 |
| 回执 | 回执页“刷新” | `receipt ls/show/wait` | `receipt ls/show/wait` | O75 / O76 / O77 |
| 审计 | 服务页“审计” | `root audit` | `root audit` | O78 |
| 通知诊断 | 通知页“刷新诊断” | —（无 CLI，见缺口 G6） | — | O79 |
| 日志 | 环境页“日志”、任务控制台 | `receipt show` + 日志文件 | `receipt show` | O57 / O51 |

> 上表记录号见主表对应行；查询操作不新增业务副作用，每条只需在三个接口各取一次响应并比对字段。

### 9.2 无 UI / 无头场景与 CLI 覆盖

- 服务器根（`root mode public` 且非回环）：无浏览器、无 UI 服务，所有操作只走 CLI/MCP；矩阵中“UI”列对服务器侧一律记为“服务器无 UI”，由同行的 CLI/MCP 记录替代。
- 安装前（步骤1/4 之前）与卸载后（步骤19/23 之后）：没有 MCP 服务，只测 CLI；矩阵中对应行的 MCP 记录记为“不适用”，不得记通过。
- 5b/5c（https/vpn 通道登记）：设计上仅 CLI；UI 无对应入口，矩阵不重复列。
- 无头 Linux 服务器：文件树/预览类 UI 操作无替代，明确记为“未执行”，不得以 CLI 结果冒充。

### 9.3 与现有 B/C/D 命令口径的差异（实现缺口 G1–G7）

| 缺口 | 文档写法 | 源码事实 | 矩阵处理 |
|---|---|---|---|
| G1 | 步骤19/23 与 8.5 写 `operon root uninstall` | `root_cli.py` 无 uninstall 命令；动作目录 399 条中无 uninstall | 卸载只按安装器 `/UNINSTALL` + UI 卸载页测，CLI 记“不适用”并注明缺口 |
| G2 | D1–D3 写 `operon run resume --file run.json`（payload: capsule + run） | 根 `run resume` 已实现（run-resume 计划；中断/失败可续跑，幂等）；`operon capsule resume` 不存在，文档不得再引用该命令 | resume 已实现，D 组按本表实测；未实测前不得记通过 |
| G3 | C1 写 `operon root update --apply --wheel` | 已实现 `operon root update --check/--apply --installer <包>` 与 `--status`；MCP 走 `operon_root_command`；单测 tests/test_root_cli_update.py（22 passed）| C 组按 `root update --check` 再 `--apply --installer` 执行；失败回执与回滚保留 |
| G4 | 步骤13 写 `--module capsule-import` | 9 个模块清单无 capsule-import | 改用 `operon actions capsule.import` / MCP `capsule_import` |
| G5 | B1 写 `module execute` / `module install` | 根命令只有 `module list/help/describe`；安装走模块包 + `module` 清单 | B 组执行改用模块包安装流程与模块方法调用 |
| G6 | 通知诊断只有 UI 按钮 | 动作目录无通知诊断的 cli/mcp 面 | 只测 UI，记“单接口” |
| G7 | UI 设置页（网络/偏好/查看器）属于暴露入口 | `UI-ACTION-MANIFEST.json` 的 19 个页面、51 个动作不含设置页；`settings.*`(2)、`preferences.*`(4)、`viewer.*`(3) 只声明了 ui 面、没有页面动作 | 用 `operon actions settings.network_settings`、`settings.set_network_settings`、`preferences.read_preferences`/`write_preferences`、`viewer.viewers`/`set_default` 的 CLI+MCP 各测一次（F16/F29 保目录一致），UI 设置页只做人工点检并注明“未纳入清单” |

### 9.4 目录一致性与唯一操作数核对

动作目录共 **399** 条 action（`ui`+`cli`+`mcp` 三面），按 31 个组各做一次目录一致性记录（F01–F31）：

| 记录 | 组 | 动作数 | 执行 |
|---|---|---|---|
| F01 | `assets` | 14 | `operon actions --list --group assets` + 逐条 `--describe` + MCP 工具存在性 + `python -m operon.action_registry --check` |
| F02 | `browser` | 1 | `operon actions --list --group browser` + 逐条 `--describe` + MCP 工具存在性 + `python -m operon.action_registry --check` |
| F03 | `capsule` | 13 | `operon actions --list --group capsule` + 逐条 `--describe` + MCP 工具存在性 + `python -m operon.action_registry --check` |
| F04 | `diagnostic` | 15 | `operon actions --list --group diagnostic` + 逐条 `--describe` + MCP 工具存在性 + `python -m operon.action_registry --check` |
| F05 | `environment` | 18 | `operon actions --list --group environment` + 逐条 `--describe` + MCP 工具存在性 + `python -m operon.action_registry --check` |
| F06 | `examples` | 4 | `operon actions --list --group examples` + 逐条 `--describe` + MCP 工具存在性 + `python -m operon.action_registry --check` |
| F07 | `execution` | 4 | `operon actions --list --group execution` + 逐条 `--describe` + MCP 工具存在性 + `python -m operon.action_registry --check` |
| F08 | `gateway` | 3 | `operon actions --list --group gateway` + 逐条 `--describe` + MCP 工具存在性 + `python -m operon.action_registry --check` |
| F09 | `graph` | 13 | `operon actions --list --group graph` + 逐条 `--describe` + MCP 工具存在性 + `python -m operon.action_registry --check` |
| F10 | `library` | 20 | `operon actions --list --group library` + 逐条 `--describe` + MCP 工具存在性 + `python -m operon.action_registry --check` |
| F11 | `nodes` | 2 | `operon actions --list --group nodes` + 逐条 `--describe` + MCP 工具存在性 + `python -m operon.action_registry --check` |
| F12 | `operator` | 4 | `operon actions --list --group operator` + 逐条 `--describe` + MCP 工具存在性 + `python -m operon.action_registry --check` |
| F13 | `plan` | 9 | `operon actions --list --group plan` + 逐条 `--describe` + MCP 工具存在性 + `python -m operon.action_registry --check` |
| F14 | `plugin` | 13 | `operon actions --list --group plugin` + 逐条 `--describe` + MCP 工具存在性 + `python -m operon.action_registry --check` |
| F15 | `pool` | 10 | `operon actions --list --group pool` + 逐条 `--describe` + MCP 工具存在性 + `python -m operon.action_registry --check` |
| F16 | `preferences` | 4 | `operon actions --list --group preferences` + 逐条 `--describe` + MCP 工具存在性 + `python -m operon.action_registry --check` |
| F17 | `publish` | 7 | `operon actions --list --group publish` + 逐条 `--describe` + MCP 工具存在性 + `python -m operon.action_registry --check` |
| F18 | `receipt` | 1 | `operon actions --list --group receipt` + 逐条 `--describe` + MCP 工具存在性 + `python -m operon.action_registry --check` |
| F19 | `remote` | 84 | `operon actions --list --group remote` + 逐条 `--describe` + MCP 工具存在性 + `python -m operon.action_registry --check` |
| F20 | `resource` | 15 | `operon actions --list --group resource` + 逐条 `--describe` + MCP 工具存在性 + `python -m operon.action_registry --check` |
| F21 | `routes` | 8 | `operon actions --list --group routes` + 逐条 `--describe` + MCP 工具存在性 + `python -m operon.action_registry --check` |
| F22 | `run` | 40 | `operon actions --list --group run` + 逐条 `--describe` + MCP 工具存在性 + `python -m operon.action_registry --check` |
| F23 | `script` | 3 | `operon actions --list --group script` + 逐条 `--describe` + MCP 工具存在性 + `python -m operon.action_registry --check` |
| F24 | `settings` | 2 | `operon actions --list --group settings` + 逐条 `--describe` + MCP 工具存在性 + `python -m operon.action_registry --check` |
| F25 | `storage` | 7 | `operon actions --list --group storage` + 逐条 `--describe` + MCP 工具存在性 + `python -m operon.action_registry --check` |
| F26 | `studio` | 51 | `operon actions --list --group studio` + 逐条 `--describe` + MCP 工具存在性 + `python -m operon.action_registry --check` |
| F27 | `tree` | 6 | `operon actions --list --group tree` + 逐条 `--describe` + MCP 工具存在性 + `python -m operon.action_registry --check` |
| F28 | `update` | 5 | `operon actions --list --group update` + 逐条 `--describe` + MCP 工具存在性 + `python -m operon.action_registry --check` |
| F29 | `viewer` | 3 | `operon actions --list --group viewer` + 逐条 `--describe` + MCP 工具存在性 + `python -m operon.action_registry --check` |
| F30 | `workflow` | 12 | `operon actions --list --group workflow` + 逐条 `--describe` + MCP 工具存在性 + `python -m operon.action_registry --check` |
| F31 | `workspace` | 8 | `operon actions --list --group workspace` + 逐条 `--describe` + MCP 工具存在性 + `python -m operon.action_registry --check` |

唯一操作数：**95**（32 根命令 + 12 模块命令 + 51 UI 操作 = 95 个枚举项，按接口/分支拆分为 101 行）；记录数：主链 96 + 新增 90 + 目录 31 = **217**。
## 资产准备（独立考核项）

资产准备不是步骤 8–10 的附属动作，而是独立验收项：本地与远程都要把官方算子库的全部资产准备到可用，并用平台接口留下证据。

| # | 项 | 执行端 | 入口 | 内容 | 通过标准 |
|---|---|---|---|---|---|
| A1 | 本地资产准备 | 本地 | UI：资产页；CLI：`operon assets plan union`、`assets probe`、`assets install --max-bytes`；MCP：同一组 Action | 由官方库建并集计划；安装本地资源（只装 ≤5GB，>5GB 记录跳过原因）；已有实体用 link 模式安装并校验 samefile；全部 http(s) 源 probe；断点续传演练 | store 全部 ready；>5GB 项有 `asset_over_max_bytes` 记录且未下载；probe 报告 reachable/status/accept_ranges；链接 samefile 校验通过；续传后 sha 一致 |
| A2 | 远程资产准备 | 服务器 | CLI/MCP：`operon mailbox put --module asset ... --remote srv`（资产计划/状态/安装经服务器根邮箱） | 服务器全量安装（≤5GB 也装；>5GB 无旧资源也必须下载；已有旧资源用 link）；probe 不可下载项；资产状态清点 | 服务器资产库齐全；旧资源链接校验通过；不可下载项有 probe 证据（reachable=false + code）；回执与日志落服务器模块/版本目录 |

A1 在 UI、MCP、CLI 三条流水线各执行一次；A2 在 CLI、MCP 两条流水线各执行一次（服务器无 UI）。A1/A2 的证据按步骤号归档到 `docs/e2e-6.0.0/`。

## 运行期韧性验收（B/C/D）

运行期韧性验收与 25 步主链、资产准备并列，独立留证；每组在 UI、MCP、CLI 三条流水线各执行一次，同一条流水线内不得换接口。

### B. 槽版本原子升级（B1–B3）

槽是版本化执行容器；同一槽版本允许并发运行，每个运行在启动时固定所用版本。升级只允许旁路原子切换：新版本先全量落到 `slots/<slot_abi>/<slot_version>/` → 校验清单/入口 → 原子切换选择；在途运行继续在旧版本完成，新运行落新版本；旧版本**永不自动回收**，保留可回滚，只有管理员在无引用时显式删除；失败保持旧版本，不留半成品。

| # | 项 | 入口 | 内容 | 通过标准 |
|---|---|---|---|---|
| B1 | 槽版本原子升级 CLI | CLI | 装槽 v1 并起大胶囊长任务占住 v1；`mailbox put --module slot-installer --kind slot-install --file /tmp/slot-v2.json` 装 v2；再跑新胶囊 | 长任务回执 slot_version=v1 正常完成；新运行 v2；v1 目录保留且不自动回收；坏包安装后 active 仍 v1；日志按槽/版本分目录 |
| B2 | 槽版本原子升级 UI | UI | 槽页上传 v2 包安装，运行新胶囊；观察版本列表 | 页面 active=v2；v1 仍在列表且标记“保留”；v1 长跑不受影响；坏包 active 仍 v1 |
| B3 | 槽版本原子升级 MCP | MCP | 经根 MCP 壳命令 `mailbox put --module slot-installer` + `module execute` | 同 B1 标准；MCP 响应显示 `active_version` 与 `slot_version` |

### C. 根运行中升级与连接恢复（C1–C3）

根升级旁路安装 → 原子切换指针 → 重启服务；已有四通道连接短暂断开后自动恢复，会话令牌保留；在途模块任务续跑或给出可恢复回执；失败回滚且数据不动。

| # | 项 | 入口 | 内容 | 通过标准 |
|---|---|---|---|---|
| C1 | 根运行中升级 CLI | CLI | 模块长任务运行时执行 `operon root update --check` 后 `operon root update --apply --installer <新根安装包> --version <新版本>`；客户端连接因根重启断开 | 版本切换成功；root_id 不变；客户端自动重连；令牌仍有效；在途任务完成或给出可恢复回执；升级前后两次启动日志齐全 |
| C2 | 根运行中升级 UI | UI | 服务页触发升级；断线后刷新页面 | 页面恢复登录态；升级后版本显示正确；任务结果可取 |
| C3 | 根运行中升级 MCP | MCP | 经 MCP `root_update` 升级 | 重连后 MCP 调用恢复；key/令牌仍有效；结果一致 |

### D. 胶囊运行中断与恢复（D1–D3）

运行中 kill 模块或根；回执标记 interrupted；重启后 `operon run resume --file run.json`（payload: capsule + run）（UI/MCP 同）续跑；结果与不中断运行一致（结果 sha 相同），不重复副作用（幂等键 = 回执 id + 步骤）。

| # | 项 | 入口 | 内容 | 通过标准 |
|---|---|---|---|---|
| D1 | 胶囊运行中断与恢复 CLI | CLI | 启动可中断测试胶囊，杀模块进程后重启并 resume | 回执 interrupted→resumed→ok；结果 sha 与不中断运行一致；日志含两次尝试；无重复写入 |
| D2 | 胶囊运行中断与恢复 UI | UI | 同场景，用 UI 观察中断并恢复 | 页面显示中断状态；恢复按钮可用；结果一致 |
| D3 | 胶囊运行中断与恢复 MCP | MCP | 同场景，用 MCP 运行并 resume | 回执状态链一致；结果一致 |

### E. 权限差异验收（E1–E4）

管理员（admin）与普通用户（user）的能力差异必须端到端验证。管理员专属：账号创建/禁用/删除/改角色、库导入/删除、槽安装/升级/删除、模块安装/删除、资产安装/下载/发布/link、remote add/授权/吊销、服务与端口修改、根升级/卸载、日志清理。普通用户：登录/改自己密码、只读查看、运行被授权胶囊、查看自己的回执与日志。

UI 上管理员专属面板对普通用户整体不渲染（不是仅置灰），只显示“仅管理员”提示；后端仍必须返回 forbidden/permission_denied，不能只靠前端隐藏。

| # | 项 | 入口 | 内容 | 通过标准 |
|---|---|---|---|---|
| E1 | 管理员建普通用户 | UI/MCP/CLI | 管理员登录 → 账号页 / `account create user1 --role user` → 普通用户登录 | 账号创建成功；普通用户可登录；管理员看到账号管理面板 |
| E2 | 普通用户越权被拒 | UI/MCP/CLI | user1 尝试删除库/槽/模块、资产下载/安装、账号创建、remote add、根升级；同时观察 UI | CLI 退出非 0 且 `forbidden`；MCP `permission_denied`；UI 不显示管理面板且显示只读提示；无任何状态变化；审计有成对记录 |
| E3 | 管理员同操作成功 | UI/MCP/CLI | 管理员执行 E2 中同一操作（安装/删除/下载/账号管理） | 成功；UI 面板可见；审计记录 actor=admin |
| E4 | 禁用与令牌吊销后 | UI/MCP/CLI | 管理员禁用 user1 / 吊销会话；user1 再登录与再调用 | 登录被拒；旧令牌/MCP key 立即失效；错误码稳定；不泄露其它账号信息 |

## 边界用例（N1–N35：33 条负向 + 2 条正向对照）

N1–N35 是 35 条边界用例：其中 33 条为负向，必须按预期拒绝；N20 与 N26 是正向对照（N20 在 https/vpn 两个通道各成功执行一次业务，N26 解锁成功），必须按预期成功。35 条的统一通过条件是**结果与预期一致**；“期望”列给出稳定错误码，没有对应错误码的写状态并注明“无错误码”。

| # | 用例 | 期望（错误码/状态） | 判据 |
| --- | --- | --- | --- |
| N1 | 非管理员向 inbox 直写或伪造 actor | `not_authorized` | drain 拒绝、审计记录、不执行 |
| N2 | 普通账号提交 `library-install`/`root update` | `insufficient_role` | 拒绝回执、不执行 |
| N3 | `[legacy fallback password]` 出现在 UI/CLI/MCP/日志/导出/列表中 | 状态：全部不可见（无错误码） | UI/CLI/MCP/日志/导出/列表 grep 为空 |
| N4 | 管理员首次改主密码后 | `wrong_password` | 保底密码删除；再登录失败；`reset` 不复活 |
| N5 | recovery 登录 | 状态：审计 + 告警（无错误码）；首改后 `wrong_password` | 告警含来源通道/地址；权限与普通登录一致；首改主密码后 `[legacy fallback password]` 失败 |
| N6 | 跨根 hop>1 / 计划携带远端目标 | `invalid_plan_type` | B 拒绝、回执记录 |
| N7 | 跨根预检失败 | 状态：预检失败清单（无错误码） | 不传输胶囊；失败清单回 A |
| N8 | 服务器根重装（root_id 变化） | `fingerprint_mismatch` | 旧档案硬失败，不自动重登记 |
| N9 | 浏览器直接打开服务器根 UI | `not_loopback` | 拒绝（非回环仅 API/证书） |
| N10 | 同版本重复安装库/槽 | `invalid_version` | 拒绝 |
| N11 | 有引用/有活动任务时删库/槽 | `slot_constraint`（槽）/ 预期拒绝（见说明）（库） | 拒绝并列出引用 |
| N12 | 升级中杀进程后重启 | 状态：续做或回滚（无错误码） | 回滚到一致 `current`；无半成品 |
| N13 | 损坏胶囊/篡改头部 | `payload_sha_mismatch` / `invalid_envelope` | 预检或运行时拒绝 |
| N14 | 资产计划指向 `$SECRETS`、`$DATA/accounts` | `path_escape` | 拒绝 |
| N24 | 目标根无 `(A root_id, 账号)` grant 时 `remote add` | `grant_required` | 拒绝；不建档案 |
| N25 | 特权计划缺 elevated token、token 过期或重用 | `bad_approval_token` | 拒绝、回执 failed、审计 |
| N26 | 唯一管理员被锁后 `account unlock`（CLI/OS，MCP 无此命令） | 状态：解锁成功（正向对照） | 审计；之后登录正常；15 分钟自动解锁 |
| N27 | SSH 档案公钥未授权 | 预期拒绝（见说明） | key 认证失败；不存密码、不自动改 authorized_keys |
| N28 | 图内节点选了不同槽版本 | `mixed_slot_versions` | 建图即拒绝；`capsule-build` 防御性复校验 |
| N15 | 令牌/密码落入日志 | 状态：脱敏（无错误码） | 密码从不落日志 |
| N16 | 用户 B 已知用户 A 的 `plan_id` | `not_authorized` | 读不到 A 的日志/结果/资产（ACL 与路径均按账号） |
| N17 | 会话撤销/过期、MCP key 轮换/撤销后 | `token_expired` | 立即失效；重新登录或换 key 才能继续 |
| N18 | 应用内删除/改写审计记录 | 状态：拒绝 + 哈希链校验（无错误码） | 哈希链校验可发现篡改 |
| N19 | 非回环 API 缺根密钥签名（或启用 mTLS 后无客户端证书） | `not_authorized` / `tls_verify_failed` | 拒绝；cookie 登录、静态资源、UI 路由全部禁用 |
| N20 | 按步骤 5b/5c 登记 https 与 vpn 后各执行一次业务 | 状态：成功（正向对照） | 审计记录通道与来源；证书/指纹错误硬失败 |
| N21 | 全流程 Procmon（Windows）+ 探针槽写 TEMP | 状态：通过（无错误码） | 根与模块数据/日志/临时不落 C:（安装器自解包、第三方代码除外） |
| N22 | 静默安装后首次登录/改密 | 状态：`admin-password.txt` 已删除（无错误码） | 备份/导出不含 |
| N23 | 工作区越界来源（`~/.ssh`、`/etc`、绝对路径、符号链接） | `path_escape` | 拒绝，审计记录 |
| N35 | 升级后旧版本仍在；显式删除仍被引用的旧版本 | 删除拒绝并列出引用（无错误码或 `slot_constraint`） | 旧版本不自动回收；无引用才允许显式删除 |
| N29 | 槽升级时仍有在途大胶囊 | 状态：旧版本完成 + 新运行进新版本（无错误码） | 无半切换；回执 slot_version 正确；失败包不改 active |
| N30 | 坏槽包（缺清单/入口/摘要不符）安装 | 拒绝（实现返回的清单错误码） | active 仍旧版本；无半成品目录；在途运行可继续 |
| N31 | 根升级中 kill 安装进程后重启 | 状态：续做或回滚（无错误码） | 根可启动；会话令牌仍有效；数据不变 |
| N32 | 运行期断线后重试同一业务投递 | 状态：不产生重复回执（幂等） | 回执/结果唯一；日志记录重试 |
| N33 | 胶囊 resume 时工件截断/篡改 | `payload_sha_mismatch` | 拒收；旧回执保留可审计；结果不产生 |
| N34 | 同一回执连续 resume 两次 | 状态：幂等（无错误码） | 不重复执行副作用；结果一致 |


## 平台安装矩阵（发行门禁，独立于 217 条操作记录）

| # | 平台 | 产物 | 检查 |
|---|---|---|---|
| M1 | Windows | `OperonSetup-x64.exe` | `Get-FileHash` 或 `sha256sum -c`、向导/`/VERYSILENT` 安装、升级、`/UNINSTALL` 卸载、数据默认保留、`admin-password.txt` 已删除 |
| M2 | macOS | `Operon-6.0.0.pkg`（公证；`.dmg` 便携备选） | `spctl -a -vv`、`pkgutil --check-signature`、安装/升级/卸载、`pkgutil --files` 清理 |
| M3 | Linux | `Operon-6.0.0.run`、`.deb`、`.rpm` | `sha256sum -c`、`dpkg -i`/`rpm -i` 安装与升级、数据根 `~/.local/share/operon`、卸载 |

各平台产物均留下载 + sha256 + 安装/升级/卸载记录；任一失败不得发行。

6.0 的实际状态：本次开发环境为 Windows/WSL，只产出并执行了 M1（Windows）；**macOS 与 Linux 制品未产出**，打包脚本位于 `scripts/`，M2/M3 记为**未执行**，不得写通过。

协议门禁：`python scripts/check_protocol_status.py` 当前为 **FAIL**（协议文本与批准哈希漂移）；设计冻结 2.5 待 owner 签署，门禁记为**待决**，本次不得记通过。

## 证据要求

每次执行记录：步骤号、入口、操作人、`plan_id`、回执 id、时间戳、控制台 sha256、相关产物 sha256（胶囊/包）、日志路径；UI 行另附截图/录屏，MCP 行另附 request/response，CLI 行另附完整命令+输出。证据索引 `docs/e2e-6.0.0/INDEX.md` 按步骤×入口归档；安装器另留 `sha256sum -c`、`ss -ltnp`、`spctl`/`pkgutil`/`dpkg`/`rpm` 输出。B/C/D 另附：升级前后 active 版本、模块/根 PID 与启动时间、断线重连日志、interrupted/resumed 回执链、两次运行结果 sha 对比。

## 通过条件

1. 217 条操作记录（主链 96 条：25 步 66 次 + P1–P3 四条 + A1/A2 五条 + B/C/D 九条 + E 组 12 条；操作覆盖矩阵新增 90 条 O 记录；目录一致性 31 条 F 记录）全部通过；其中 **S3“服务器资产全量部署完成”必须逐条给出结论**，缺失清单为空；
2. 35 条边界用例（33 条负向 + 2 条正向对照）结果与预期一致；
3. README 发行目录与发行清单一致；
4. 独立审计通过；
5. 统一发行 `6.0.0`。

## 附录 A　动作目录 399 条（按组，含权限）

机器生成，来源 `operon/action_registry.py` + `operon/action_routes_generated.py`；每条动作 `ui`/`cli`/`mcp` 三面具备（`python -m operon.action_registry --check` 输出 `actions=399 ... errors=0`）。`tree.install`、`remote.install_tree` 为 blocked，仅登记不执行。

- **assets** (14)：assets.begin_upload(write)、assets.cancel_upload(write)、assets.complete_upload(write)、assets.delete_asset_plan(write)、assets.install_asset_plan(write)、assets.plan_publish(assets:write)、assets.plan_show(read)、assets.plan_status(read)、assets.plans_list(read)、assets.preflight_asset_plan(write)、assets.update_asset_plan(write)、assets.upload(write)、assets.upload_reference(write)、assets.verify_asset_plan(write)
- **browser** (1)：browser.browse_directory(write)
- **capsule** (13)：capsule.accept(edit)、capsule.asset_plan(read)、capsule.build(edit)、capsule.export(edit)、capsule.identity(read)、capsule.import(edit)、capsule.inspect(read)、capsule.library_check(read)、capsule.list(read)、capsule.reject(edit)、capsule.remove(edit)、capsule.repack(edit)、capsule.run(run)
- **diagnostic** (15)：diagnostic.capabilities(read)、diagnostic.engine(read)、diagnostic.engine_events(read)、diagnostic.guide_topic(read)、diagnostic.guides(read)、diagnostic.health(read)、diagnostic.openapi(read)、diagnostic.ready(read)、diagnostic.service(read)、diagnostic.stop(write)、diagnostic.updates_apply(plugins)、diagnostic.updates_check(read)、diagnostic.updates_state(read)、diagnostic.version(read)、diagnostic.version_get(read)
- **environment** (18)：environment.cancel(plugins)、environment.cancel_post(write)、environment.check(write)、environment.check_environment(write)、environment.dependency(plugins)、environment.download_dependency(write)、environment.list(read)、environment.list_environments(read)、environment.log(read)、environment.prepare(plugins)、environment.prepare_environment(write)、environment.prepare_post(write)、environment.read_log(read)、environment.repair(plugins)、environment.repair_environment(write)、environment.retry(plugins)、environment.retry_post(write)、environment.status(read)
- **examples** (4)：examples.get(read)、examples.list(read)、examples.open(write)、examples.verify(write)
- **execution** (4)：execution.plan(write)、execution.plan_post(write)、execution.resources(read)、execution.resources_get(read)
- **gateway** (3)：gateway.drain(write)、gateway.handshake(read)、gateway.health(read)
- **graph** (13)：graph.analyze_contracts(write)、graph.apply(edit)、graph.contracts(write)、graph.diff(read)、graph.export(write)、graph.export_post(write)、graph.get(read)、graph.import(edit)、graph.import_yaml(write)、graph.redo(edit)、graph.undo(edit)、graph.validate(write)、graph.validate_post(write)
- **library** (20)：library.catalog(read)、library.catalog_entry(read)、library.catalog_install(plugins)、library.collection_delete(plugins)、library.collections(read)、library.import_archive(plugins)、library.import_collection(plugins)、library.install(plugins)、library.install_library(write)、library.list(read)、library.list_libraries(read)、library.manage(plugins)、library.manage_library(write)、library.package_library(write)、library.package_library_job(read)、library.remove(plugins)、library.remove_library(write)、library.restore(plugins)、library.state(read)、library.state_get(read)
- **nodes** (2)：nodes.detail(read)、nodes.inventory(read)
- **operator** (4)：operator.describe(write)、operator.operators(read)、operator.search(read)、operator.source(read)
- **plan** (9)：plan.artifact_files(read)、plan.artifact_open(read)、plan.artifact_preview(read)、plan.binding_options(write)、plan.compile_plan(write)、plan.export_cancel(write)、plan.export_details(read)、plan.lookup_export(read)、plan.submit_export(write)
- **plugin** (13)：plugin.check_plugin_dependencies(write)、plugin.declarations(write)、plugin.dependencies(write)、plugin.install(write)、plugin.manage(write)、plugin.manage_plugin(write)、plugin.open_folder(write)、plugin.operation(read)、plugin.plugins(read)、plugin.refresh(write)、plugin.refresh_plugins(write)、plugin.remove(write)、plugin.remove_plugin(write)
- **pool** (10)：pool.admit(run)、pool.instruction_issue(write)、pool.plan_get(read)、pool.plan_list(read)、pool.plan_publish(write)、pool.plan_revoke(write)、pool.query(write)、pool.status(read)、pool.status_get(read)、pool.stop(write)
- **preferences** (4)：preferences.read_preferences(read)、preferences.read_preferences_get(read)、preferences.write_preferences(write)、preferences.write_preferences_post(write)
- **publish** (7)：publish.operator_source(read)、publish.routes_register(plugins)、publish.script(plugins)、publish.script_extract(write)、publish.script_inspect(write)、publish.workflow(edit)、publish.workflow_import(plugins)
- **receipt** (1)：receipt.receipts_delta(write)
- **remote** (84)：remote.browse(write)、remote.browse_post(write)、remote.build(read)、remote.cancel_environment(write)、remote.capsule_fetch(run)、remote.capsule_receipt(read)、remote.capsule_status(read)、remote.capsule_submit(run)、remote.check_library(write)、remote.connect(run)、remote.connect_post(write)、remote.connection_connect(edit)、remote.connection_list(read)、remote.connection_reconnect(run)、remote.connection_roots(read)、remote.connection_test(context)、remote.dependency_download(write)、remote.disconnect(write)、remote.disconnect_remote(write)、remote.ensure_remote(write)、remote.environment_cancel(write)、remote.environment_dependency(write)、remote.environment_log(read)、remote.environment_log_get(read)、remote.environment_repair(write)、remote.environment_repair_post(write)、remote.environment_retry(write)、remote.environment_retry_post(write)、remote.environments(read)、remote.environments_get(read)、remote.environments_prepare(plugins)、remote.install(plugins)、remote.install_library(write)、remote.install_post(write)、remote.install_tree(read)、remote.job(read)、remote.job_cancel(write)、remote.jobs(read)、remote.library_check(plugins)、remote.library_install(plugins)、remote.library_plan(read)、remote.library_plan_get(read)、remote.library_status(read)、remote.library_status_get(read)、remote.library_sync(plugins)、remote.list(read)、remote.plan_check(context)、remote.plan_download(run)、remote.plan_environment(read)、remote.plan_status(read)、remote.plan_upload(edit)、remote.pool(read)、remote.pool_get(read)、remote.pool_stop(run)、remote.pool_stop_post(write)、remote.prepare_environments(write)、remote.profiles(read)、remote.refresh(write)、remote.refresh_remote(write)、remote.remove(write)、remote.remove_remote(write)、remote.resource_cancel(write)、remote.resource_download(write)、remote.resource_link(plugins)、remote.resource_link_post(write)、remote.resource_log(read)、remote.resource_unlink(plugins)、remote.resource_unlink_delete(write)、remote.resources(read)、remote.resources_cancel(write)、remote.resources_download(write)、remote.resources_get(read)、remote.resources_log(read)、remote.save(plugins)、remote.save_post(write)、remote.setup(read)、remote.setup_get(read)、remote.source(write)、remote.source_post(write)、remote.summary(read)、remote.summary_get(read)、remote.sync_library(write)、remote.trust(write)、remote.trust_remote(write)
- **resource** (15)：resource.cancel_download(write)、resource.download(write)、resource.large_resource_cancel(write)、resource.large_resource_download(write)、resource.large_resource_link(write)、resource.large_resource_log(read)、resource.large_resource_operation(read)、resource.large_resource_unlink(write)、resource.large_resources(read)、resource.link_resource(write)、resource.list_resources(read)、resource.log(read)、resource.operation_status(read)、resource.resources(read)、resource.unlink_resource(write)
- **routes** (8)：routes.import_collection(write)、routes.import_route_archive(write)、routes.invalid_routes(read)、routes.list_route_collections(read)、routes.read_routes(read)、routes.register_routes(write)、routes.remove_route_collection(write)、routes.routes(read)
- **run** (40)：run.artifact(read)、run.artifact_file(read)、run.artifact_file_get(read)、run.artifact_table(read)、run.cancel(write)、run.console(read)、run.details(read)、run.download(read)、run.events(read)、run.export_download(read)、run.figure(read)、run.figure_get(read)、run.history(read)、run.job(read)、run.job_artifacts(read)、run.job_cancel(run)、run.job_export(read)、run.job_logs(read)、run.job_post(write)、run.job_results(read)、run.jobs(read)、run.open_viewer(write)、run.options(read)、run.parameters(read)、run.plan(read)、run.plan_artifacts(read)、run.plan_attempts(read)、run.plan_cancel(run)、run.plan_events(read)、run.plan_logs(read)、run.prepare(write)、run.preview(read)、run.preview_get(read)、run.receipt(read)、run.receipts_delta(read)、run.report(read)、run.result_file(read)、run.step_export(read)、run.submit_job(run)、run.submit_plan(run)
- **script** (3)：script.extract(write)、script.inspect(write)、script.publish(write)
- **settings** (2)：settings.network_settings(read)、settings.set_network_settings(write)
- **storage** (7)：storage.browse(write)、storage.cancel(write)、storage.close_session(write)、storage.preview(write)、storage.roots(read)、storage.stat(write)、storage.status(read)
- **studio** (51)：studio.bootstrap(read)、studio.cancel(write)、studio.capsule_accept(write)、studio.capsule_asset_plan(read)、studio.capsule_build(write)、studio.capsule_compose(write)、studio.capsule_export(read)、studio.capsule_import(write)、studio.capsule_reject(write)、studio.capsule_run(write)、studio.capsule_show(read)、studio.capsules(read)、studio.catalog(read)、studio.diagnostics(read)、studio.download_archive(read)、studio.execute(write)、studio.history(read)、studio.identity(read)、studio.library_build_job(write)、studio.library_job(read)、studio.library_job_cancel(write)、studio.library_job_resume(write)、studio.library_jobs(read)、studio.library_state(read)、studio.library_sync(write)、studio.login(write)、studio.logout(write)、studio.objects(read)、studio.open_capsule(read)、studio.outcome(read)、studio.plan_create(write)、studio.plan_import(write)、studio.plan_publish(write)、studio.plan_readiness(read)、studio.plan_save(write)、studio.plan_save_put(write)、studio.plan_show(read)、studio.plan_validate(write)、studio.plans(read)、studio.prepare(write)、studio.published_show(read)、studio.read_state(read)、studio.remote_inventory(read)、studio.remote_jobs(read)、studio.session(read)、studio.status(read)、studio.store(read)、studio.tree_file(read)、studio.tree_files(read)、studio.upload(write)、studio.write_state(write)
- **tree** (6)：tree.forget(plugins)、tree.install(read)、tree.list(read)、tree.remove(plugins)、tree.show(read)、tree.verify(write)
- **update** (5)：update.apply(write)、update.check(read)、update.download(write)、update.state(read)、update.updates_download(write)
- **viewer** (3)：viewer.configure(write)、viewer.set_default(write)、viewer.viewers(read)
- **workflow** (12)：workflow.export(write)、workflow.export_public_yaml(write)、workflow.export_workflow(write)、workflow.get_workflow(read)、workflow.import_workflow(write)、workflow.prepare(write)、workflow.prepare_environment(write)、workflow.prepare_workflow(write)、workflow.save_workflow(write)、workflow.saved_workflows(read)、workflow.workflow(read)、workflow.workflows(read)
- **workspace** (8)：workspace.read_workspace(read)、workspace.save_workspace(write)、workspace.task_scaffold(write)、workspace.workspace(read)、workspace.write_workspace(write)、workspace.write_workspace_binary(write)、workspace.write_workspace_file(write)、workspace.write_workspace_stream(write)
