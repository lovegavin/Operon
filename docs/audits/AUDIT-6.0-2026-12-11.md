# Operon 6.0 审计汇总（2026-12-11）

**本文回答**：6.0 审计发现了哪些缺口、每项如何处置。文中路径按 2026-12-11 清理前的树记录，已移除的页面只存在于 git 历史。
六路只读静态审计，基线 `2b6e998f0` + 工作树改动；实测计数：`operon/control_api.py` 133 唯一路由装饰器、
`operon/mcp_server.py` 151 `@server.tool`（全带 `operon_` 前缀）、`operon/cli.py` 32 个 `add_parser`
+ 1 个隐藏 `operon tree`（`operon/cli.py:989`）。本文件是处置工作清单；审计结论为只读推断，未经运行验证。

## 0. 冻结门禁
`python scripts/check_protocol_status.py` 实测 **FAIL**：
`FAIL: design changed since approval; the owner must re-approve this revision` /
`FAIL: design: sha256 drift from freeze.json`。
`scripts/check_protocol_status.py:17` 的 `DESIGN = docs/design/sandbox-capsule.md`，文件实测 sha256 `0b96b1fd…`，
而 `docs/design/protocols/freeze.json` 与 `APPROVAL-2.5.json` 记 `93be536c…`；五份协议字节与 freeze 一致，
漂的是被保护的设计文件本身（来自已提交 `b74fcf99f`）。`--write` 要求 problems 为空，形成"重签先于刷新"的死结：
必须先由 owner 更新 APPROVAL 的 `design_sha256` 并重签，再 `--write` 刷 freeze。

## 1. 协议一致性（P0）
1. 设计自称 `PASS 2.5` 为假 → 已改为 FAIL 说明（DESIGN §0.1）。
2. `docs/design/protocols/CAPSULE-MANIFEST-v1.md:31` 要求 MUST `sbx1_`；DESIGN 曾定 `cap1_`（D45），已裁决不采纳（2.5 冻结协议优先）→
   设计已标注"2.6 签署前输出 `sbx1_`"。代码 `operon/capsule/build.py:21-25` `capsule_id_for()` 仍 `sbx1_`，
   `operon/capsule/identity.py:28` 硬编码切片 `[5:]`。
3. DESIGN §2.7 回执字段表（`v,seq,ts,run_id,capsule_id,stage,…`）与 `docs/design/protocols/RECEIPT-STATE-v1.md:24-31`
   （`v,seq,ts,epoch,origin,executor,node_id,executed_by,holder,step_id,attempt,state,input_sha256,output_sha256,
   tree_sha256,effect,prev_sha256,sha256,signature`）不符、且设计版缺 `sha256` → 已按协议重写。
4. `docs/design/protocols/ASSET-MANIFEST-v1.md:50-51` 是 normative MUST（realpath 在库根内，逃逸
   `asset_link_escape`），与 D46"不审逃逸"相反 → 2.6 必改项（§14 第 8 行）。
5. `executor_tree_fp` 三方互斥：DESIGN §2.5 必填 / §2.6 owner 不选树（D49）/ `REMOTE-CAPSULE-v1.md:19-22`
   accept 必带 → 定为"网关填入并校验"，DESIGN §2.5 已改。

## 2. 协议一致性（P1/P2）
- `anchor.json` 协议是 `head_sha256` + `updated_at`；DESIGN 原写 `hash` 且缺 `updated_at` → 已改。
- `control.json` 协议四字段 `{cancel_requested, epoch, reason, updated_at}`；DESIGN 写"仅 cancel_requested 与 epoch" → 已改。
- 回执路径：协议 `data/history/runs/<run_id>/`，D40 目标 `root/history/<tree_fp>/<run_id>/` → 2.6 第 5 行。
- 错误码四套叫法 → 收敛为 `slot_missing` / `dependency_missing` / `resource_missing` / `compute_insufficient`。
- `required_dependencies`：协议是字符串 id 列表（`CAPSULE-MANIFEST-v1.md:101`），DESIGN §2.5 是对象数组 → 2.6 项。
- `REMOTE-CAPSULE-v1.md:145` "is pushed by the executor" 与 `RECEIPT-STATE-v1.md:102`
  "the executor never pushes and never calls back" 冲突 → 2.6 项。
- `REMOTE-CAPSULE-v1.md:53` 排序键含 `env_score`，D30 已删 → 2.6 项。
- `ASSET-MANIFEST-v1.md:43` 与 `:59` 都编号 `## 3.`，且 `links=[{path,target_sha256,mode}]` 不在 entry schema → 2.6 项。
- `docs/design/sandbox-capsule.md:380` 引 `env_score_query (REMOTE §6)`，实际在 §10 → 2.6 项（冻结文件不静默改）。
- `docs/design/operon-6.0-design.md:13`、`:114` 仍写 `data/slots/` → 已按 D29 改为 `versions/<name>/slots/`。

## 3. 可实现性：D49 池网关
- `operon/pool_broker.py:5-6` 只拥有 `pool/broker/index.json` 与 `leases.json`；`:10/:196` 本机 `AF_UNIX`；
  `:20` 无条件 `import fcntl`。`operon/control_api.py:1284-1311` 只有 `pool/status|query|admit`；
  `operon/pool_client.py:25` 只连本机 socket。全仓无 `pool/dispatch|readiness|receipts|transfer`、
  无 `pool/state.json`、无 `pool_state_token` → D49 七件事（网关、唤醒、staging、传输、回执、readiness、epoch）
  无落点，需**新建** `pool_gateway.py` 而非复用 broker。
- 远程 dispatch 无认证：若监听非回环，任何主机可 dispatch 并上传归档。定 **A 方案**：网关只绑
  `127.0.0.1`，远程经 SSH 端口转发（D48 无鉴权层的直接推论）。
- `staging` 无 schema；`operon/remote/transfers.py:267-270` 的 token 只在内存（TTL 300s），重启即失效。
- capsule 解压无入口（`operon/capsule/` 无 archive 模块），`build.py:86-87` 目标非空即拒绝 → 需
  `extract_capsule()` 落 `workspace/.staging/<dispatch_id>/` 再原子 rename，per-capsule FileLock。
- dispatch 响应无 `run_id`；网关按 `dispatch_id` 读 `workspace/capsules/<capsule_id>/runs/<dispatch_id>/<run_id>/run.json` 精确匹配建立映射（无回调，D49；缺 → `run_not_found`）。
- `operon/run_history.py:87-104` append 无锁无 epoch 比对；`receipt_stale_epoch` 不存在；lease TTL 600s 无续租、
  `release_lease` 无条件删 → 需 `FileLock(events.lock)` + `(epoch, head_seq)` CAS + 旧 epoch 拒写。
- readiness 与 `compute_score` 矛盾（一处"只展示"、一处"参与排序"）→ 定为：readiness 展示每树分数，
  `dispatch` 用它排序；stopped 树 `eligible:false`，readiness 不唤醒。
- 网关与树必须同主机同安装根（`workspace/` 共享），跨机改为树从网关拉归档。

## 4. 安全与运维（代码级）
- **P0** `operon/bridge.py:82-90` `/api/agent/connect`：校验 `x-operon-bridge` 与 discovery secret 后，
  签发 caller 自选 `scopes` 的 bearer token（默认 `["context","edit"]`，可含 `run`/`plugins`）→ 同账户任意进程
  可放大到"派发执行 + SSH 远端装树"。胶囊代码同账户即可达。修：`scopes` 由服务端配置、忽略 payload；secret 0400 且只经 stdin 交付。
- **P0** `operon/assets/store.py:98-132` `gc`：`relative = resolved.relative_to(self.root.resolve())` 后
  `if self.root.exists(): shutil.rmtree(self.root)` —— 根解析为自己时 `relative_to` 返回 `.` 不抛异常 → 删整个库根。
  修：`if not resolved.relative_to(root).parts: raise`；只接受 `blobs/<2hex>/<sha>`、`index`、`trash` 形状。
- **P0** HTTP 暴露：`src/web/api.py:101-108` 的 `local_boundary` 用 `Host` 判断，客户端加 `Host: localhost` 即绕过；
  `/api/v1/*`、`/api/agent/*` 被排除在检查外。修：默认绑回环；对外用前置代理 mTLS/bearer；`local_boundary` 改为
  "绑定地址是回环才信任 Host"。
- **P0 模型前提**：胶囊代码与 executor 同账户同权限 → 可读 executor 私钥、改 `events.log`、改 `index.json`，
  回执/签名对"同机同账户"不是防线。文档须把"回执可作审计证据"限定为跨机/跨账户；实现侧最小动作是 slot 独立 uid。
- **P1** `operon/assets/index.py:33-40` 无锁读改写 + 固定 `.tmp` 名 + 无 fsync → 多安装根共享库时丢条目。
- **P1** `operon/assets/download.py:101-109` 校验与 `os.replace` 之间无 fd 绑定（TOCTOU）。
- **P1** `operon/assets/materialize.py:144-195` 物化不比对 payload 摘要 → 与上一条串联即"同锁不同字节"。
- **P1** `operon/assets/manifest.py:159-178` 依赖 `floor_seq`，但 `floor.json` 不存在 → 重放检查形同虚设。
- **P1** `operon/control_api.py:140-160` 回执读允许 `?peer_token=`（进日志），且同树读无凭据。
- **P1** `operon/pool_broker.py:194-197` socket 抢注无 `SO_PEERCRED`；`operon/pool_broker.py:58,70` 目录非 0700。
- **P1** `operon/remote/provision.py:161-170` 直接写最终路径（非原子）、只有 `sha256sum -c`、无 bundle 签名。
- **P2** `operon/assets/download.py:61-78` 空 allowlist 放行任意 https；`operon/bridge.py:36-39` secret 先落盘后 chmod；
  `operon/assets/store.py:136-155` Windows 不走 ACL；`src/web/pool_api.py:22,52` `/api/pool` 未走 `/api/v1` 鉴权。

## 5. 数据与环境模型（代码级）
- **P0** `operon/capsule/build.py:45` `"created_at": created_at` 写进 plan 树并被 `plan_digest()` 覆盖 →
  同一 plan 两次构建得到不同 `capsule_id`，幂等失效。修：`created_at` 只进 identity。
- **P0** `operon/environment_store/service.py:108-111` 指针在锁内读、`binding()` 在锁外；`collect`（`:259-277`）可并发删 →
  一次删除即永久 `environment_corrupt`，无重建分支。
- **P0** `operon/environment_store/service.py:259-277` 只认 `leases/` 文件，而 lease 在 `acquire` 才建 →
  "已 prepare 未 acquire"窗口会被回收；`_manifest` 对损坏目录 raise → 损坏 generation 永远删不掉。
- **P0** `operon/capsule/receipt.py:107-121` `verify_chain` 按 `origin` 各自从 1 计 seq；`operon/run_history.py:108-118`
  按全文件线性计 seq → 两个 origin 汇入后两份校验器必有一方报 `receipt_chain_invalid`；且 `run_id` 不参与链/签名 →
  跨 run 整链复制验不出。定：**run 级全局 seq**，`run_id` 进 2.6 行 schema。
- **P0** `operon/tree_registry.py:33-41` `machine_id` 落在 `data/`、缺失即静默重建 → `tree_fp` 漂移；
  整根拷贝可冒充同一棵树。修：`machine_id` 进 `root/`，缺失即拒绝；`run/<tree_fp>.json` 记公钥指纹。
- **P1** `operon/run_history.py:33` 仍 `data/history/runs`；`operon/capsule/receipt.py:184` docstring 也写旧路径。
- **P1** `operon/control_api.py:1361` 跨机回执剥掉 `signature` → 远端无法复核签名。
- **P1** `operon/capsule/verify.py:69-72` 无 identity 时静默 `trust="built-local"` → 删 identity 即洗白来源。
- **P1** `operon/assets/store.py:117-128` `pop` 在路径校验失败后仍执行 → 条目丢失、文件成孤儿。
- **P1** `operon/assets/index.py:25-27` 无 `store.json` 概念，"认库"规则未落地；`references` 只存 workspace 字符串，refcount 不可判定。
- **P1** `operon/capsule/paths.py:14-15` 1200 字节上限 + `build.py:28-31` 裸 `open()` → POSIX 构建的胶囊在 Windows 上物化失败并留半成品。
- **P1** `operon/assets/manifest.py:151` 只按 `/` 切分、未拒 `\`/盘符/UNC → 条目名可逃出库根。
- **P1** `operon/control_api.py:1231-1233` `_fixed_root()` 用目录名 `'data'` 猜根，Windows 大小写不敏感下得到两套注册。
- **P2** `operon/capsule/receipt.py:116` 首行不校验 `prev_sha256 == "0"*64`；`operon/run_history.py:51-52` anchor 的 owner 取自 `__file__`。

## 6. 能力覆盖（四适配器）
- 5.x 面：作业/计划/画布/算子/库/环境基本齐全；**更新与偏好设置 CLI 缺、UI 缺**。
- 6.0 新面几乎全断头：树 install/activate/remove（只有隐藏 `tree list`/`forget`）、卸载整根、胶囊
  create/dispatch/cancel/import/export、资产 plan/install/status/gc、回执本地与跨树、池 readiness/dispatch/transfer、
  远程 upgrade/install-tree/remove-tree/assets/selfcheck、自检 selfcheck/repair、settings network（仅 HTTP）。
- `operon/capabilities/index.json` 只有 5 条（`assets.materialize`、`assets.restore`、`trees.list`、`trees.forget`、
  `trees.state`），2 条指向不存在的路由/子命令，缺 §2.11 要求的 11 个键；`tests/test_capability_parity.py` 与
  `capabilities/index.schema.json` 不存在；`tests/test_capabilities.py` 只断言 5 个 id 存在。
- §2.11 路由清单与 133 不是一一对应：多列 6 族不存在（`compute/nodes`、`envs`、`capsules`、
  `pool/readiness|dispatch|transfer`、`maintenance/selfcheck`、`pool/receipts`），漏 `remotes/*` 34 条与 `pool/query|admit`。
- D38 未落地：`docs/design/generated/counts.md` 不存在、无 `gen_doc_facts.py`；5 处计数里 4 处仍手写。
- UI：`frontend/src` 对 `/api/v1/(trees|receipts|capsules)`、`pool/*`、`maintenance|assets|settings/network` 全部 0 调用。
- 命名不一致：资产写 `install/materialize/restore/import` 四名；远程升级 `upgrade` vs `update --apply`；
  远程装树 `install-tree` vs `trees`；池 `query/admit` vs `readiness/dispatch`；
  树动词 `remove` vs `forget` vs `set-state`；`remote status` 单目标 vs 列表。

## 7. 文档结构
- D34（§7）卸载语义已被 D42（§19）取代但无标记 → 已加取代标记并删旧卸载段。
- D46-4/D47-1 的"HTTP 只读"被 D48 取代 → 已加 D48 取代标记，DESIGN 两处改为"同一套薄适配器"。
- 裁决范围三套（D46/D48/D49）、重签数量三值（8/9/10）→ 统一 D28–D49、十三处（DECISIONS §14 为唯一清单）。
- 报告两处与政策相反：`trees.json` 的 caps/grants（不存在）、"拒绝符号链接"（D46 已取消逃逸审查）→ 已改。
- 库版本四个值（README `2.1.3`、`library/README.md` v5.0.0、`library/pyproject.toml` 2.6.19、`library/release.json` 2.6.24）
  → 以 `library/release.json` 为唯一来源。
- `.studio/` 未进 §2.1 布局；"应用根"一词两义（`versions/` 整体 vs 单棵树）→ 已加"树目录"叫法。
- `docs/README.md` 未收录 6.0 三文档；`OPERON-TECHNICAL-REPORT-2026-12-10.md` 是 952 B 的重复存根。

## 8. 处置状态（截至 2026-12-11 00:30）
已修：冻结门禁陈述、回执字段表、anchor/control 字段、错误码收敛、D28–D49、D34/D46/D47 取代标记、
DESIGN 路由/权限矛盾、baseline `data/slots`、报告 caps/grants 与符号链接、报告 D 范围与"九处"。
待办见 `docs/OPERON_TECH_REPORT.md` §2.16（实现差距）、§2.17（能力地图）与 §14 重签清单。

## 9. 复审计次（2026-12-11 00:30–00:52，第四至八轮）

审计循环的规则：每轮只报"仍阻断"的条目，修完再跑，直到六路全 PASS。

### 9.1 第三轮（协议/文档/覆盖/可行性/数据）
- 协议：run 映射（`runs/<dispatch_id>/<run_id>/` + `run.json` 精确匹配 `run_not_found`）、复用比较用
  `identity.archive_sha256`（缺 identity → `capsule_untrusted`）、trust 单调 `min()`、plan 摘要改协议 §6 原文、
  preimage 小写 hex、TEST-SPEC 为 CF 权威——已改。
- 文档：卸载用例口径（不要求空根）、归因"十二处"、REPORT 悬挂引用与两行能力措辞、资产库路径与 fixture、
  `next_cursor`、runs 路径含 `dispatch_id`、跨机层改 pytest——已改。
- 覆盖：能力地图 8 行按现实改写，A21/A22 入 §2.16，TEST-SPEC 补 settings PUT/update→upgrade/UI 清单/自检触发/
  503/401/续传——已改。
- 可行性：lease 移出根历史、`.part` 与 staging、网关→树回环触发、`receipt_url`、reservation 字段与全局锁扣减、
  `env_state`→`root/environments/`、采样归网关、`pool_gateway.py` 落点——已改。
- 数据：plan 摘要、run_id 全局 UUIDv7、`tree_identity_conflict`、references schema、Windows ACL、UNC、machine_id——已改。

### 9.2 第四轮（新引入矛盾）
- 协议 6 条（gate 未签、网关解包无 identity、自执行无 dispatch_id、DECISIONS 第 12 项自相矛盾、
  反向路由未入重签范围、摘要表旧排序）——5 条已改；gate 需按 §14 四步签 2.6，属发布动作，非文档缺陷。
- 安全 3 条（D46 旧"网络只读"残留、"共享库合法"与 0700 冲突、不存在的 owner 判据）——已改：
  §2.9.1 共享同账户、§2.9.2 只做 EACCES 预检不做 uid 白名单、loopback token 落点与 reservation 断言。
- 可行性 2 P0 + 5 P1（identity 写入、lease 路径/接管、反向路由登记与去重、stopped 树采样、reservation 释放、
  网关落点、回执本地读例外）——全部已改，见 §2.8/§2.4/§2.6。

### 9.3 第五轮
- 覆盖：仅回执路径（`GET` 为准）→ 已改，回 PASS。
- 文档：2 P0（`run_id` 唯一性两文档相反、TEST-SPEC 扫描取最新）+ 1 P1（§14 归因枚举与十三行不一致）
  → 统一 `run_id` 全局 UUIDv7、TEST-SPEC 改精确匹配、:36 改"除 §14 十三处所涉裁决外"。
- 数据：3 条（plan tree 成员、`run_id` 唯一性、`capsule_untrusted` 双码）→ 已改并回 PASS。
- 安全：PASS（`root/` 0700、网关独占 `pool/` 与回执、单账户 L1 已澄清）。
- 可行性：FAIL 5 P1（容量字段、连接边界、token 落点、启动幂等/失败路径、staging 先验证后发布）→ 已改，待复核。
- 协议：仍 FAIL——全部为 2.6 待签事项（gate 冻结文本），文档层已无其他阻断。

### 9.4 第六至八轮（收口）
- 文档：PASS（`run_id` 全局唯一、TEST-SPEC 精确匹配、§14 归因、反向例外唯一；§0 `:37` 的“覆盖”清单
  仍列 D35/D48，已改“涉及”并删去两者，与 §14 十三行一致）。
- 数据：PASS（plan tree 成员与 §14 第 13 项一致、`run_id` 三处全局唯一、`capsule_untrusted` 与
  `capsule_identity_mismatch` 分工同源）。
- 覆盖：PASS（回执路径改 `GET`）。
- 安全：PASS（`root/` 0700、网关独占 `pool/` 与回执、单账户 L1）。
- 可行性：第八轮 PASS（`verify_capsule_content` 与 `verify_capsule(require_identity=True)` 拆分、
  安装时写 `capacity` + 无容量 stopped 树的确定性兜底、`.claim` 先分配 `run_id` 并回 `state:"starting"`）。
- 协议：文档层 PASS；仅剩 2.6 重签（`scripts/check_protocol_status.py` 当前 FAIL 为冻结文本与
  `freeze.json` 的既有漂移，需按 `PROTOCOL-STATUS.md` 流程随 2.6 一次解决，不是文档缺陷）。

