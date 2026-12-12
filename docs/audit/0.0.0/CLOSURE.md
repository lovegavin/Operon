# 0.0.0 Phase B 闭环复核

复核对象：`docs/design/OPERON-MODEL-0.0.0.md`（1757 行，冻结候选）对照
`docs/design/OPERON-0.0.0-GOALS.md`（393 行）、`docs/audit/0.0.0/GAPS.md`、
四份审计与 23 条矛盾。所有行号来自本次复核亲自读到的当前文件。

## 1. 结论

**BLOCKED。** 22 个 P0 全部 CLOSED（22/22，0 PARTIAL，0 OPEN）；23 条矛盾
22 CLOSED / 1 PARTIAL（C23）；D1–D27 24 落实 / 1 PARTIAL（D14）/ 2 N/A。
但复核发现 **2 个新 P0**，都属“冻结门禁”性质而非设计方向问题：

- **NP0-1 命令 catalog 未闭合**：§13/§14 引用了没有归属模块的命令
  （`receipt.*`、`mailbox.ls`、`operator.*`、`slot-pack.pack`、`mcp serve`），
  D14 要求的 `account unlock`、`mailbox put` 在模型中完全不存在。D27 的
  “命令 catalog 是唯一事实源”因此无法生成，C9/AC4/AC9 无从实现。
- **NP0-2 协议注册表与上级文档冲突**：模型 §1.2 的 `slot-manifest/1`、
  `envelope/1` 等与 GOALS §1.2 的 `slot/1`、`plan/1`、`mailbox/1` 名称不一致，
  而模型第 6–7 行声明“与 goals 冲突时 goals 优先”。冻结门禁要求“新读者只看
  spec 即可实现”，该条目前不成立。

其余 12 个 P1 / 9 个 P2 见 §5；全部为补条款、补命名、补矩阵，不改设计口径。
按 §6 修正后即可重判 FROZEN，预计改动 2 份文档、约 40 行。

## 2. P0 关闭矩阵

| P0 | 状态 | 模型章节+行号 | 具体条款 | 对应 AC | 残余风险 |
| --- | --- | --- | --- | --- | --- |
| P0-1 | CLOSED | §2.4:244-261；§13:1350-1359 | 登录签发会话、每请求解析 actor、矩阵逐行给角色；`auth_required` 401 | AC3、AC10 | 会话强制点落在 C4 实现 |
| P0-2 | CLOSED | §2.3:233-237；§2.9:328 | 恢复口令只存 sha256；“no built-in default, no plaintext constant, no alternate login function” | AC2、AC18 | 旧常量删除属 C7 |
| P0-3 | CLOSED | §11.1:1202-1210；§11.4:1241-1253 | “There is no separate authorization object between roots”，对端账号即授权 | AC7 | 未写“删除 grant 文件/命令”，仅由 D9 约束 |
| P0-4 | CLOSED | §1.2:85；§7.5:816-840；§13.9:1478-1480 | `mcp-token/1` 签名单据 + issue/list/revoke；签票双绑定见 §2.5 | AC8、AC10 | 令牌 UI 页在 C8 |
| P0-5 | CLOSED | §2.8:308-320；§10.4:1161-1171；§10.5:1173-1187 | backup/restore/uninstall 命令、flags、审计 | 无 AC（见 NP1-9） | AC 缺口使验收无落点 |
| P0-6 | CLOSED | §8.1:885-901；§13.8:1462-1464；§9.2:1009 | 一个 `run.run`，`target local\|remote:<profile>`，cancel/resume | AC11 | 远程执行细节在 C4/C5 |
| P0-7 | CLOSED | §1.1:41-62；§1.2:64-94；§17:1656-1673 | 产品 0.0.0、协议注册表、`operon version --json` | AC1 | 旧字面量清除在 C1 |
| P0-8 | CLOSED | §3.6:449-455；§4.4:515-521；§13.4-§13.5 | slot/library 的 build/install/uninstall/list 及角色 | AC5、AC13 | 词表与生成器在 C9 |
| P0-9 | CLOSED | §9.3:1021-1059 | `ui/1` 面板词表、安装/重载时校验、失效降级 | AC9 | 渲染器实现 C8 |
| P0-10 | CLOSED | §2.4:255-256；§9.5:1076-1083；§13 | actor 来自会话；owner/admin/agent/anonymous 逐行 | AC3、AC10 | 与 NP1-2 的 agent 口径冲突需先定 |
| P0-11 | CLOSED | §2.5:263-282；§9.4:1066-1070；§13 | 一次性 ≤10min 票、双绑定、四类失败码、UI step-up | AC10、AC19 | 无 |
| P0-12 | CLOSED | §9.4:1071-1072；§9.7:1103 | “UI never writes files … the API is the only path” | AC9 | 直写路由删除在 C8 |
| P0-13 | CLOSED | §5.4:580-596；§5.5:598-609；§13.6:1441-1443 | 仅 `workspaces/<account>/`、realpath 校验、不拷贝、`share` | AC6 | 共享挂载声明缺命令（NP2-5） |
| P0-14 | CLOSED | §11.2:1214-1222；§11.4:1241-1253；§11.6:1277-1283 | 四通道同一 API/握手/签名；`__remote-exec` 被 HTTP API 取代 | AC7 | 签名公钥交换缺失（NP1-6） |
| P0-15 | CLOSED | §7.5:822-830；§7.1:752 | 每次调用先验 token 五点，再按角色查 capability | AC8 | 无 |
| P0-16 | CLOSED | §7.5:822；§1.2:85 | 授权来自签名 token，不是 argv flags | AC8 | 模型未显式写“删除 argv flags”（C6 执行） |
| P0-17 | CLOSED | §7.5:818-821；§7.7:876-877 | 危险内置不暴露；模块不得越过邮箱/回执写根状态 | AC4、AC9 | 13 个旧工具删除在 C6 |
| P0-18 | CLOSED | §2.3:225-229；§10.2:1132-1136；§13.1:1365；X01-X03:1587-1589 | 安装器写 0600 一次性 token，bootstrap 消费；UI 仅零账号显示 | AC16 | 无宿主进程生命周期（NP1-1） |
| P0-19 | CLOSED | §11.4:1241-1252；§11.6:1281；§13.3:1411 | 密码换 7 天可撤销 session token，存 secrets，改密/禁用即撤销 | AC17 | 与 D20“remote add 即交换”顺序不同（NP1-6 附注） |
| P0-20 | CLOSED | §5.4:580-596；§13.6:1441-1443；X17-X18:1603-1604 | D22 路径规则、`asset add/remove/resolve`、跨根 `asset_unavailable_on_target` | AC6、AC8 | 无 |
| P0-21 | CLOSED | §2.3:230-237；§13.1:1372-1373；X05:1591 | 恢复尝试计入同一锁定计数、审计、指南可写 | AC2、AC18 | 无 |
| P0-22 | CLOSED | §1.1:55-57；§3.2:362-363；§3.4:389-400；X14:1600 | 槽自带 semver，`protocol == major(version)`，1.x/2.x 并存 | AC5 | 无 |

## 3. 矛盾关闭矩阵

| C | 解决方式 | 状态 | 证据（模型行号） |
| --- | --- | --- | --- |
| C01 首次管理员三来源 | D19：唯一 token 路径 | CLOSED | §2.3:225-229；§10.2:1134；§13.1:1365；X01-X03 |
| C02 恢复被禁写却要求新手恢复 | D11/D23：摘要 + 指南可写 | CLOSED | §2.3:233-237；§2.7:302；§13.1:1372-1373 |
| C03 恢复绕过锁定 | 同一锁定计数 | CLOSED | §2.3:230-232；X05:1591 |
| C04 无签票入口 | D21：`elevated issue/list/revoke` | CLOSED | §2.5:268-271；§9.4:1066-1070；§13.2:1398-1400 |
| C05 内置命令无 plan 可绑 | 双绑定形状 | CLOSED | §2.5:272-279；§13:1482-1488 |
| C06 远程无第二凭据 | D20 session token + `remote login` | CLOSED | §11.4:1248-1252；§11.6:1281；§13.3:1411 |
| C07 grant 已删但仍在模型流程 | 模型无 grant 对象 | CLOSED | §11.1:1202-1210；§12:1325-1327 |
| C08 本地引用两个根 | D22：仅 `workspaces/<account>/` | CLOSED | §5.4:580-596；X17:1603 |
| C09 两个槽版本不可能 | D24：槽独立 semver | CLOSED | §1.1:55-57；§3.2:362-363；AC5 映射:1727 |
| C10 胶囊无 export/目的地 | `capsule export/list` | CLOSED | §6.5:718-722；§13.7:1453-1455 |
| C11 胶囊头字段歧义 | 每步 `{name,protocol}` + 并集 | CLOSED | §6.3:687-689；§6.4:699 |
| C12 resume 无 checkpoint | journal + resume 规则 | CLOSED | §8.3:926-929；§8.6:965-970；X29:1615 |
| C13 卸载仅交互却要 `--json` | 显式 flags + 非 TTY 契约 | CLOSED | §10.4:1163；§2.3:240-242 | 
| C14 restore 前提未写 | 空 data dir、schema、`--adopt-identity` | CLOSED | §10.5:1179-1184；X08:1594 |
| C15 `ui/1` 安装时校验不可能 | 模块安装/重载时校验 | CLOSED | §9.3:1055-1057 |
| C16 内置命令不在 manifest 源 | `builtin.json` + 同 schema | CLOSED | §7.1:740-744；§7.2:767 |
| C17 `--json` vs 交互提示 | `--password-stdin`/`--yes`/exit 2 | CLOSED | §2.3:240-242；§7.6:846 |
| C18 “wire ports”无数据流 | 图含 edges，step 有 inputs | CLOSED | §6.1:640-650；§6.3:687-689 |
| C19 https/vpn 无信任流程 | D25 TLS bootstrap + pinning | CLOSED | §11.3:1224-1234；§11.4:1241-1253 |
| C20 UI 不持密码 vs 签票 | 瞬时输入、不落 React state | CLOSED | §9.4:1066-1070；§9.6:1085-1095 |
| C21 headless 首启无 UI | 同一 token，silent 安装 | CLOSED | §2.3:229；§10.2:1138 | 
| C22 卸载三平台路径 | 平台卸载器传同一 flags | CLOSED | §10.4:1170-1171 | 指南仍需三屏（AC14） |
| C23 D14 命令表不完整 | 模型补了多数，仍缺 2 条 | **PARTIAL** | 缺 `account unlock`、`mailbox put`：§13:1361-1377 无行；`mailbox.ls` 仅 §14:1565 |

## 4. 决策落实检查

| D | 模型体现 | 被后续修正覆盖 | 备注 |
| --- | --- | --- | --- |
| D1 | §1.1:41-62 | 否 | 产品 0.0.0、四段 0.0.0.0、build 独立 |
| D2 | §1.2:64-94 | 否 | 注册表集中；但命名与 goals 冲突（NP0-2） |
| D3 | §3:339-464 | 否 | 槽独立安装、多版本、(name,version) 唯一 |
| D4 | §6.3:671-689 | 否 | 头含 steps/slot 并集/sdk/env/requirements |
| D5 | §5.4:580-596 | D22 细化 | 本地引用仅 workspaces、不拷贝、跨根显式失败 |
| D6 | §8.1:885-901 | 否 | 单引擎 target 维度；run-remote 删除 |
| D7 | §3.5:402-445 | 否 | `slot-interpreter/1` 逐算子 stdio |
| D8 | §11.2:1212-1222 | D25 细化 | 四通道同 API/握手/签名 |
| D9 | §11.1:1202-1210 | 否 | 对端账号即授权、无 grant |
| D10 | §7.5:816-840 | D21 拆分 | token 验签 + 危险操作再验票 |
| D11 | §2.3:233-237 | D23 细化 | 摘要、锁定计数、审计、可写文档 |
| D12 | §9:985-1111 | 子修正:384-387 | 外壳 + 内置编辑器 + `ui/1`，无 iframe |
| D13 | §7.1:738-758 | D27 明确 | 一份 catalog 驱动三面 |
| D14 | §13/§14 | 子修正:384-393 | **PARTIAL**：缺 `account unlock`、`mailbox put` |
| D15 | §19:1695-1712 | 否 | 英文技术文档；指南由 goals §10 管辖 |
| D16 | §16:1626-1652；App A:1734 | 否 | 预算可测；测试计划在 goals |
| D17 | §10.1:1117-1125 | 否 | release manifest 含 0.0.0/build/protocols/sha256 |
| D18 | 不适用 | — | 审计流程，非模型内容；审计产物已存在 |
| D19 | §2.3:225-229；§10.2:1134-1136 | 否 | token 文件 0600/24h/一次消费；UI 零账号才显示 |
| D20 | §11.4:1241-1252；§11.6:1281 | 否 | 机制完整；与“add 即交换”的措辞顺序不同（P1 附注） |
| D21 | §2.5:263-282；§7.3:787-795；§13.2:1398-1400 | 否 | 双绑定、单次消费、审计 |
| D22 | §5.4:580-596；§13.6:1441-1443 | 否 | 路径/realpath/share/跨根失败 |
| D23 | §2.3:230-237；§13.1:1372-1373 | 否 | 恢复与登录同锁定计数 |
| D24 | §1.1:55-57；§3.2:362-363 | 否 | 槽 semver、major(version) |
| D25 | §11.3:1224-1234；§11.4:1241-1253 | 否 | CA/叶/pin/rotate；VPN 仅绑定验证 |
| D26 | §6.3:687-689；§6.4:699 | 否 | 每步 slot + 并集，无 slot_version |
| D27 | §7.1:740-744；§7.2:760-777 | 否 | builtin.json + module manifests 合并 |

## 5. 新发现的问题

### P0（2）

1. **NP0-1 命令 catalog 不闭合**（阻断 D27/AC4/AC9/C9）。
   证据：§7.2:772-777 核心模块只有 10 个、未列 `receipt`/`mailbox`/`operator`/
   `slot-pack`；而 §13.8:1465-1467 与 §9.2:1009 使用 `receipt.ls/show/wait`，
   §14:1565 使用 `mailbox.ls`，§13.5:1432-1433 与 §14:1538 使用
   `operator.list/show`，§13.4:1422 保留 `slot-pack.pack`（§3.6:455 也保留
   `slot pack`），§7.5:818 的 `operon mcp serve` 不在任何 catalog 中；
   D14 要求的 `account unlock` 与 `mailbox put` 在 §13 无行。
   影响：无法从 catalog 生成 CLI/MCP/UI；生成器会产出未定义命令。
   修法：显式声明内置命令族（auth/account/root/remote/mcp-token/elevated/
   receipt/mailbox/operator）为 `module:"root"` 的 builtin 描述；`slot-pack` 行
   改为 `slot-build` 的内部命令或删除；补 `account.unlock`、`mailbox.put`
   或修订 D14 说明其移除。
2. **NP0-2 协议注册表与 GOALS §1.2 冲突**。
   证据：模型 §1.2:71-89 用 `slot-manifest/1`、`envelope/1`，并新增
   `asset-store/1`、`env-lock/1`、`operon-data/1`、`operon.graph/1`、
   `operon.builtin/1`，不含 `mailbox/1`；GOALS §1.2:48-63 用 `slot/1`、`plan/1`、
   `mailbox/1`；模型第 4-7 行声明 goals 优先。§3.3:367、§6.3:671、§7.3:779
   又按模型命名引用。AC1 的“协议集”因此无唯一答案。
   修法：二选一并同步一处：建议改 GOALS §1.2 表采用模型命名（模型内部自洽），
   同时在 §1.2 注明 `operon.release/1`（§10.1:1120 使用但未登记）。

### P1（12）

1. **NP1-1 宿主进程生命周期缺失**：§2.2:182-186 声明 API host 是唯一 inbox
   写者，但全文没有 `host start/attach` 命令，§10.2:1136 “print next steps”
   未说启动服务；headless 安装后 `account bootstrap`（AC16:1738）无宿主可用。
2. **NP1-2 agent 角色与可调用命令冲突**：§2.3:220 定义 agent 只读，但
   §13.8:1462-1464 的 run/resume/cancel、§14:1508/1512/1518/1522-1523/1528
   都允许 M；§14 规则 (2):1572-1573 又说 agent 只看到读行。需二选一。
3. **NP1-3 内置命令回执口径矛盾**：§2.2:200-204 说内置命令“durable record is
   the audit line”，§8.4:950-953 说每次调用都产生 receipt，§13 的 receipt 列
   （如 §13.1:1365-1373）写“yes”。
4. **NP1-4 resume 与槽升级自相矛盾**：§8.3:926-929 规定槽版本变化即拒绝
   resume；X28:1614 规定 1.0.0→1.1.0 同协议升级后 resume 继续。
5. **NP1-5 错误码表不完整/重名**：§7.6:842-868 缺约 18 个已使用码
   （`not_initialized` X01:1587、`clock_skew` X04:1590、`account_disabled`
   X06:1592、`data_unwritable` X10:1596、`audit_unwritable` X30:1616、
   `ticket_plan_mismatch` X33:1619 等）；同一含义双名：
   `permission_denied`（§13:1484、§14:1573、X35:1621）vs `capability_denied`
   （§7.6:849）；`data_schema_newer`（§1.1:62）vs `data_schema_unsupported`
   （§17:1664）；`asset_reference_outside_workspace`（X17:1603）vs
   `asset_path_denied`（§5.4:588、§7.6:864）；`remote_unauthorized`（GOALS
   AC17:267）vs `remote_auth_required`（§11.4:1253、§11.7:1297）。
6. **NP1-6 请求签名公钥无交换机制**：§11.5:1267-1271 要求用“握手时登记的
   caller 公钥”验签，但 §11.4:1244-1248 的握手文档不含公钥，响应也不含；
   X12:1598 又假设可比较公钥。需在 `remote-handshake/1` 增加字段。
7. **NP1-7 §13 与 §14 角色/命令矩阵不一致**：`root.audit --bundle` §13.2:1391
   O only vs §14:1568 O/A/M；`account.recover --set` §13.1:1372 “O, or self”
   vs §14:1550 O；`mailbox.ls` 仅出现在 §14:1565。
8. **NP1-8 `env lock` 是不存在的命令**：§6.2:665 说环境锁“supplied by
   `env lock`”，catalog 只有 `env.resolve`（§13.9:1477）；§9.2:1001-1019 与
   §14 也没有 env 页/行。
9. **NP1-9 AC 覆盖有洞且 GAPS 映射错误**：backup/restore/uninstall（P0-5）、
   slot/library build（P0-8）、升级比较（J-26）均无 AC；GAPS:28-41 的
   acceptance 列多处错配（如 P0-1→AC2、P0-3→AC6、P0-5→AC7、P0-13→AC8）。
10. **NP1-10 夜间 GC 与“无定时器”不变式冲突**：§2.2:189-194 与 §12.3:1321-1322
    声明无调度器/无空闲扫描，§8.5:963 又要求 “nightly GC”，且
    `root.audit --gc` 不在 §13.2:1391 的命令形参里。
11. **NP1-11 schema/注册表缺字段**：§3.5:433-435 引用 `stateful:false`，但
    §3.3:367-385 的 `slot-manifest/1` 无此字段；`operon.release/1`
    （§10.1:1120）不在 §1.2 注册表。
12. **NP1-12 `receipt.show --remote` 参数不一致**：§11.6:1283 与 §13.3:1412
    用 `receipt.show --remote NAME ID`，§13.8:1466 的签名只有 `PLAN_ID`。

### P2（9）

1. 第 4 行写 “AC1–AC15”，附录 A:1718 与 B-01:1751 写 AC1–AC19。
2. §9.1:987 标题 “Two layers”，正文列了 3 层（989-999）。
3. §2.1:145-171 的 data 布局缺 `runs/`（§8.5:957）与 `backup/`（§10.3:1149）。
4. §2.3:221 允许 anonymous 读 “public root.status fields”，§13.2:1389 的
   root.status 只列 O/A/M。
5. §5.4:592-596 的 `share:"shared"` 依赖“admin-declared shared mount”，
   但无声明命令/设置项（§13.6 无）。
6. §11.4:1248 的 `rses1_<64 hex>` 前缀未在 §1.3 标识符表（109）登记。
7. §13.4:1420 的 install 行漏 `--replace`，§3.6:452 有。
8. §2.7:306 说第三方模块安装需 ticket，§7.2:774-777 说 0.0.0 不支持第三方模块。
9. §8.5:955-963 的留存策略（30 天/2 GB/root）无命令或测试落点。

## 6. 建议的最小修改

只列文件与行号，不改设计口径。

**`docs/design/OPERON-0.0.0-GOALS.md`**

1. §1.2 表（46-63）：与模型 §1.2 对齐（`slot-manifest/1`、`envelope/1`，删
   `mailbox/1`，补 `asset-store/1`、`env-lock/1`、`operon-data/1`、
   `operon.graph/1`、`operon.builtin/1`、`operon.release/1`），或反向改模型；
   二选一后全文统一。
2. §6（215-275）：补 AC20（backup/restore/uninstall 往返）、AC21（slot/library
   build 产物 + 升级 build 整数比较），或在 AC13/AC15 中显式覆盖。
3. D14（89）：决定 `account unlock`、`mailbox put` 的归属并同步模型 §13。
4. D20（375）：把“remote add 即换 token”改为“add 建档案、connect 发现身份、
   `remote login` 换 token”，与模型 §11.6:1277-1281 一致（或反向改模型）。

**`docs/design/OPERON-MODEL-0.0.0.md`**

5. 第 4 行：`AC1–AC15` → `AC1–AC19`。
6. §2.2:182-206：补宿主生命周期（headless service 的安装/启动/CLI 自动附着），
   并明确内置命令是否产生 receipt（与 §8.4:950、§13 的 receipt 列一致）。
7. §2.3:216-222：明确 agent 是否可 invoke（run/resume/cancel 等）；同步
   §13.8:1462-1464 与 §14:1508/1512/1518/1522-1528、§14 规则 1572-1573。
8. §3.3:367-385：加 `stateful`（默认 false）。
9. §5.4:592-596：补 shared mount 的声明命令（可并为
   `root.shared-mount add/list` 或 `remote` 子命令）。
10. §6.2:665：`env lock` → `env.resolve`，并在 §9.2 补 env 页或说明由
    capsule build 内部调用（§13.9:1477）。
11. §7.2:772-777：登记内置命令族（auth/account/root/remote/mcp-token/
    elevated/receipt/mailbox/operator），把 §13.4:1422 的 `slot-pack.pack`
    改为 `slot-build` 内部命令或删除，并给 §7.5:818 的 `mcp serve` 加描述符。
12. §7.6:842-868：补齐 X01–X36 与 §13 使用的错误码；统一
    capability_denied/permission_denied、data_schema_newer/unsupported、
    asset_path_denied/asset_reference_outside_workspace、
    remote_auth_required/remote_unauthorized。
13. §8.3:926-929 与 X28:1614：统一 resume 对同协议槽升级的规则。
14. §8.5:963：把 nightly GC 改为显式命令（或标注为唯一允许的维护定时器），
    并在 §13.2:1391 的 audit 行登记 `--gc`。
15. §11.4:1244-1248：在握手请求/响应中加入 caller 公钥与指纹字段，
    闭合 §11.5:1267-1271。
16. §11.6:1283、§13.3:1412、§13.8:1466：统一 `receipt.show` 的 `--remote` 参数。
17. §13.1:1361-1377：补 `account.unlock`、`mailbox.put/ls` 行（若 D14 采用）。
18. §13.2:1391 与 §14:1568：统一 `root.audit --bundle` 角色。
19. §1.2:71-89：登记 `operon.release/1`；§10.1:1120 引用之。
20. §2.1:145-171：补 `runs/` 与 `backup/`。
21. §9.1:987：标题改为 “Three layers”。

**`docs/audit/0.0.0/GAPS.md`**

22. 28-41、79-86：修正 P0 行的 acceptance 列（P0-1→AC3/AC10、P0-3→AC7、
    P0-5→新 AC20、P0-8→AC5/AC13、P0-13→AC6、P0-14→AC7）。
23. 91-108：C23 行改为 PARTIAL，注明待 D14 补两条命令后关闭。

---

## Re-judgment 2026-12-12B

复核时间：2026-12-12 15:0x；对象为磁盘现状：`docs/design/OPERON-0.0.0-GOALS.md`（408 行）、
`docs/design/OPERON-MODEL-0.0.0.md`（1843 行）、`docs/audit/0.0.0/GAPS.md`（118 行）。
本节取代上文 §2–§4 作为当前判定；上文保留为第一轮历史。除注明外，证据行号均指
`docs/design/OPERON-MODEL-0.0.0.md`。

### R0 判定

**Phase B FROZEN.**

- P0：22 / 22 **CLOSED**（0 PARTIAL，0 OPEN）。
- 矛盾 C01–C23：23 / 23 **CLOSED**（C23 按文档实体证据关闭；代码漂移测试归 Phase C，见 R8）。
- 决策 D1–D27：25 落实 + 2 N/A（D16 测试计划、D18 审计流程属阶段事项）。
- 新 P0：**0**；阻断项：**0**。
- 6 项非阻断文档残余见 R7（均为 1–4 行编辑，不改变机制、权限或协议；建议 C1 首日修）。

### R1 上一轮两个新 P0 的复核

- **NP0-1 CLOSED（命令归属闭合）**。§7.2:794-808 新增 ownership 表：root built-ins 覆盖
  `auth.*`/`account.*`/`root.*`/`host.*`/`elevated.*`/`remote.*`/`receipt.*`/`mailbox.*`/
  `operator.*`/`mcp.*`（:798），modules 覆盖 `asset.*`…`library-build.*`（:799）；:801-808
  明确 `host.*` 五条、`account.unlock`、`mailbox.put`、`operator.list/show` 为 built-in，
  `mcp.serve` 是本地进程入口而非可执行命令，`slot-pack` 不是命令（打包是 `slot-build.build`
  的内部步骤）。§13 对应行齐全：`account.unlock` §13.1:1442，`mailbox.put/ls`
  §13.8:1543-1544，`host.*` §13.2:1473-1475，`root.gc` :1471，`root.shared-mount` :1472，
  `operator.*` §13.5:1509-1510；§13.4 已无 `slot-pack` 行。§14 有 unlock:1629、
  mailbox.ls:1645、gc:1649、shared-mount:1650。
- **NP0-2 CLOSED（注册表逐行一致）**。GOALS §1.2:48-67 与 MODEL §1.2:71-90 均为 18 个 id
  且同序：`operator-sdk/1`、`slot-interpreter/1`、`slot-manifest/1`、`capsule/1`、
  `asset-requirements/1`、`asset-plan/1`、`asset-store/1`、`envelope/1`、`receipt/1`、
  `remote-handshake/1`、`mcp-token/1`、`ui/1`、`module/1`、`graph/1`、`env-lock/1`、
  `builtin/1`、`release/1`、`data/1`。全文检索 `slot/1`、`plan/1`、`mailbox/1` 均为 0
  命中；`asset-plan/1` 合法（§1.2:78、§5.5:619）。

### R2 12 条 P1 的复核

| # | 项 | 结果 | 当前证据 |
| --- | --- | --- | --- |
| 1 | 宿主生命周期 | CLOSED（附 1 处非阻断，R7.4） | §2.2:193-198；§10.2:1200-1202；§13.2:1473-1475；GOALS D14:93；AC22 GOALS:291-294、MODEL:1827 |
| 2 | agent 角色 | CLOSED（§9.5 措辞待修，R7.2） | §2.3:231；§13.8:1539-1541；§14 规则 (2):1654 |
| 3 | 内置命令回执 | CLOSED | §2.2:211-215；§8.4:1012-1015；§13 图例:1424-1427 |
| 4 | resume 与槽升级 | CLOSED | §8.3:986-991；X28:1697 |
| 5 | 错误码完整性 | PARTIAL（4 个未登记，R7.1） | §7.6:880-929 已统一 `permission_denied`、`data_schema_unsupported`、`asset_path_denied`、`remote_unauthorized`、`ticket_consumed` 等 |
| 6 | 握手 caller 公钥 | CLOSED | §11.4:1310 `caller_pubkey`、:1314-1318 `root_pubkey`/签名/登记；§11.5:1335-1337 |
| 7 | §13 与 §14 矩阵 | CLOSED | bundle §13.2:1464 = §14:1648（O/A）；recover --set §13.1:1445 = §14:1630（O/A）；mailbox.put/ls §13.8:1543-1544、§14:1645；slot-build §13.4:1497/§14:1610；library-build §13.5:1506/§14:1614；unlock §13.1:1442/§14:1629 |
| 8 | `env lock` 清除 | CLOSED | 全文 0 处 `env lock`；§6.2:682 与 §13.9:1556 均为 `env.resolve --lock FILE` |
| 9 | AC 覆盖与 GAPS acceptance | CLOSED（GAPS 两处 nit，R7.6） | AC1–AC22 GOALS:221-294（AC20:280-285、AC21:286-290、AC22:291-294）；GAPS acceptance 列已更新（P0-1:28、P0-5:32、P0-8:35、P0-13:40） |
| 10 | GC 定时器不变式 | CLOSED | §8.5:1023-1027；§7.4:845-847；§12.3:1390-1393；root.gc §13.2:1471、§14:1649；`root.audit --gc` 已删除 |
| 11 | `stateful` 字段 | CLOSED | §3.3:391；§3.5:447-449 |
| 12 | release/1 与 receipt.show 参数 | CLOSED | §1.2:89、§10.1:1184；receipt.show §11.6:1352、§13.3:1490、§13.8:1545 均为 `ID [--remote NAME]` |

### R3 9 条 P2 的复核

| # | 项 | 结果 | 当前证据 |
| --- | --- | --- | --- |
| 1 | 第 4 行 AC 区间 | CLOSED | MODEL:4 已是 `D1–D27, AC1–AC22` |
| 2 | §9.1 层数 | CLOSED | §9.1:1051 “Three layers” |
| 3 | 数据布局 `runs/`、`backup/` | CLOSED | §2.1:171（`runs/<run_id>/`）、:172（`backup/`） |
| 4 | anonymous 可见字段 | PARTIAL（R7.3） | §2.3:232 仍称 `public:true` 字段；§13.2:1462 root.status 仅 O/A/M，全文无 `public:true` 标注 |
| 5 | shared-mount 命令 | CLOSED | §2.8:332；§5.4:610-613；§13.2:1472；§14:1650 |
| 6 | `rses1_` 标识符 | CLOSED | §1.3:111 已登记 remote_session |
| 7 | install `--replace` | CLOSED | §13.4:1498、§13.5:1507 |
| 8 | 第三方模块错误码 | CLOSED | §2.7:317、§7.2:812 均用 `module_unsupported`；§7.6:925 另列未使用的 `module_untrusted`（R7.6） |
| 9 | 留存策略挂 `root.gc` | CLOSED | §8.5:1025-1027 |

### R4 P0 矩阵（当前行号，22/22 CLOSED）

| P0 | 状态 | 当前证据（MODEL 行号） |
| --- | --- | --- |
| P0-1 | CLOSED | §2.4:257-267；§13:1422-1431；`auth_required`:890 |
| P0-2 | CLOSED | §2.3:244-248；§2.9:341；AC2:1807 |
| P0-3 | CLOSED | §11.1:1268-1276；§12.5:1397-1399 |
| P0-4 | CLOSED | §1.2:83；§7.5:853-874；§13.9:1557-1559 |
| P0-5 | CLOSED | §2.8:321-333；§10.4:1227-1237；§10.5:1239-1253；§13.2:1467-1469；AC20:1825 |
| P0-6 | CLOSED | §8.1:946-962；§13.8:1539-1541；§9.2:1073 |
| P0-7 | CLOSED | §1.1:41-62；§1.2:64-90；§17:1741-1756 |
| P0-8 | CLOSED | §3.6:461-469；§4.4:527-535；§13.4:1492-1499；§13.5:1501-1510；AC21:1826 |
| P0-9 | CLOSED | §9.3:1085-1123 |
| P0-10 | CLOSED | §2.3:227-232；§2.4:266-267；§9.5:1140-1147 |
| P0-11 | CLOSED | §2.5:274-293；§9.4:1125-1138；§13.2:1476-1478 |
| P0-12 | CLOSED | §9.4:1135-1136；§9.7:1167 |
| P0-13 | CLOSED | §5.4:594-613；§5.5:615-626；§13.6:1512-1520 |
| P0-14 | CLOSED | §11.2:1278-1288；§11.3:1290-1300；§11.4:1302-1321；§11.6:1342-1352 |
| P0-15 | CLOSED | §7.5:860-865；§7.1:764-776 |
| P0-16 | CLOSED | §7.5:858-860；§1.2:83 |
| P0-17 | CLOSED | §7.5:857-859；§7.7:933-940 |
| P0-18 | CLOSED | §2.3:236-240；§10.2:1198-1202；§13.1:1437；X01-X03:1670-1672；AC16:1821 |
| P0-19 | CLOSED | §11.4:1302-1321；§11.6:1350；§13.3:1489；AC17:1822 |
| P0-20 | CLOSED | §5.4:594-613；§13.6:1518-1520；X17-X18:1686-1687；AC6:1811 |
| P0-21 | CLOSED | §2.3:241-248；§13.1:1445-1446；X05:1674；AC18:1823 |
| P0-22 | CLOSED | §1.1:55-57；§3.2:373-376；§3.4:403-414；X14:1683；AC5:1810 |

### R5 矛盾矩阵（23/23 CLOSED）

| C | 状态 | 当前证据 |
| --- | --- | --- |
| C01 | CLOSED | §2.3:236-240；§10.2:1198-1202；X01-X03:1670-1672 |
| C02 | CLOSED | §2.3:244-248；§2.7:313；§13.1:1445 |
| C03 | CLOSED | §2.3:241-243；X05:1674 |
| C04 | CLOSED | §2.5:274-293；§9.4:1130-1134；§13.2:1476-1478 |
| C05 | CLOSED | §2.5:283-293；§13 规则:1565-1567 |
| C06 | CLOSED | §11.4:1302-1321；§11.6:1350；§13.3:1489 |
| C07 | CLOSED | §11.1:1268-1276 |
| C08 | CLOSED | §5.4:594-613；X17-X18:1686-1687 |
| C09 | CLOSED | §1.1:55-57；§3.2:373-376 |
| C10 | CLOSED | §6.5:732-740；§13.7:1530-1533 |
| C11 | CLOSED | §6.3:689-707；§6.4:717 |
| C12 | CLOSED | §8.3:986-991；§8.6:1029-1034；X29:1698 |
| C13 | CLOSED | §10.4:1229-1237；§2.3:251-253 |
| C14 | CLOSED | §10.5:1245-1250；X08:1677 |
| C15 | CLOSED | §9.3:1119-1121 |
| C16 | CLOSED | §7.1:758-762；§7.2:778-792 |
| C17 | CLOSED | §2.3:251-253；§7.6:884 |
| C18 | CLOSED | §6.1:657-667；§6.3:705-707 |
| C19 | CLOSED | §11.3:1290-1300；§11.4:1302-1321 |
| C20 | CLOSED | §9.4:1130-1136；§9.6:1151-1159 |
| C21 | CLOSED | §2.3:240；§10.2:1200-1202 |
| C22 | CLOSED | §10.4:1236-1237 |
| C23 | CLOSED | §13.1:1442；§13.8:1543-1544；§14:1629；§7.2:801-808；GOALS D14:93 |

### R6 决策矩阵（D1–D27：25 CLOSED，2 N/A）

| D | 状态 | 当前证据 / 说明 |
| --- | --- | --- |
| D1 | CLOSED | §1.1:41-62 |
| D2 | CLOSED | §1.2:64-90（与 GOALS:48-67 逐行一致） |
| D3 | CLOSED | §3:352-478 |
| D4 | CLOSED | §6.3:689-707 |
| D5 | CLOSED | §5.4:594-613（D22 细化） |
| D6 | CLOSED | §8.1:946-962 |
| D7 | CLOSED | §3.5:416-459 |
| D8 | CLOSED | §11.2:1278-1288 |
| D9 | CLOSED | §11.1:1268-1276 |
| D10 | CLOSED | §7.5:853-874 |
| D11 | CLOSED | §2.3:244-248 |
| D12 | CLOSED | §9:1049-1175 |
| D13 | CLOSED | §7.1:756-776 |
| D14 | CLOSED | §13:1422-1567；GOALS:93（含 host/mcp/mailbox/unlock） |
| D15 | CLOSED | §19:1778-1795；GOALS:94 |
| D16 | N/A | 测试计划属 Phase D 流程（GOALS D16 行） |
| D17 | CLOSED | §10.1:1181-1189 |
| D18 | N/A | 审计流程；四份审计与本节即产物 |
| D19 | CLOSED | §2.3:236-240；§10.2:1198-1202；§13.1:1437 |
| D20 | CLOSED | §11.4:1302-1321；§11.6:1344-1352；GOALS:395 |
| D21 | CLOSED | §2.5:274-293；§7.3:814-830；§13.2:1476-1478 |
| D22 | CLOSED | §5.4:594-613；§13.6:1518-1520 |
| D23 | CLOSED | §2.3:241-243；§13.1:1445-1446 |
| D24 | CLOSED | §1.1:55-57；§3.2:373-376 |
| D25 | CLOSED | §11.3:1290-1300；§11.4:1302-1321 |
| D26 | CLOSED | §6.3:689-707；§6.4:717 |
| D27 | CLOSED | §7.1:756-776；§7.2:778-808 |

### R7 非阻断残余（不改变 FROZEN；建议 C1 首日修）

1. **R7.1 四个错误码未登记**：`library_missing`（X13:1682）、`graph_invalid`（X16:1685）、
   `update_downgrade`（§10.3:1222）、`output_truncated`（§3.5:453）均未进 §7.6:880-929。
   修法：在 §7.6 增加 4 行（404/409/409/409）。
2. **R7.2 §9.5 agent 行过期**：§9.5:1146 仍写 “read-only pages, no write buttons”，与
   §2.3:231（agent 可提交 run、resume/cancel）及 §14 规则 (2):1654 冲突。修法：改为
   “read pages plus run submission and own-run resume/cancel”。
3. **R7.3 anonymous 可见字段**：§2.3:232 称 `root.status` 的 `public:true` 字段可读，
   但 §13.2:1462 的 root.status 仅 O/A/M，全文无 `public:true` 标注。修法：给字段加标注，
   或删掉 anonymous 的 root.status 读权限。
4. **R7.4 宿主首启循环**：§2.2:193-198 说 CLI“starts the installed service when it is not
   running”，但 `host.service install` 本身是 built-in（§13.2:1475），需要已运行的宿主。
   修法：在 §2.2 补一句“`host.service`/`host.run` 是 CLI 本地进程命令，是唯一不经宿主执行的
   built-in 例外”。
5. **R7.5 GOALS 权威句指向旧文档**：GOALS:4-5 仍写 “this file plus
   `docs/design/OPERON-MODEL-6.0.0.md` for semantics not changed here”。修法：改为
   `OPERON-MODEL-0.0.0.md`，与 D15 的“self-contained”一致。
6. **R7.6 GAPS/错误码两处 nit**：GAPS:109 仍标 C23 PARTIAL（应为 CLOSED）；GAPS:84
   P0-20 的 acceptance “AC6, AC8” 中 AC8 是 MCP token（应为 AC6）；§7.6:925 的
   `module_untrusted` 已无使用者，可删或改用。

### R8 进入 Phase C 前必须由代码测试关闭的条目

仅一项，即 C23 的代码侧：

- `tests/` 增加 catalog drift test，断言：(a) `account.unlock`、`mailbox.put`、`mailbox.ls`
  出现在 §13 相应表与生成的 catalog 描述中；(b) `mcp.serve` 仅作为本地进程入口，不作为
  可执行 operation command 暴露；(c) 不存在 `slot-pack` 命令；(d) §13/§14 的每个 command id
  都能在 `builtin.json` + module manifests 中找到。其余无。

TASK AS OF THIS BLOCK：第二轮复核完成，`Phase B FROZEN`；下一阶段 C1（版本/协议重置、
6.0.0 代码清除、新骨架），本文件不再改动，除非冻结被推翻。
