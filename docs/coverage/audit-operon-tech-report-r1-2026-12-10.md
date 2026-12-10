# 独立审计：Operon 6.0 技术主报告（r1）

- 审计对象：`docs/OPERON_TECH_REPORT.md`（blob `cadab96f…`），基线 `6a22d663a`（任务指定 HEAD）。
- 规范基线（优先级）：`docs/design/protocols/*`（frozen 2.5）> `docs/design/sandbox-capsule.md`（revision 2.5）> `docs/design/test-spec-*.md` > 本报告。
- 方法：在 `/tmp/operon-clone` 干净克隆 `6a22d663a` 做只读核对（`git show`、`git grep`、grep、选定 pytest 子集、门禁脚本）。主工作树已推进到 `b99f70560` 且含未跟踪产物，但 `docs/OPERON_TECH_REPORT.md` 在该提交仍是同一 blob；本审计以任务指定的 `6a22d663a` 为准。
- 本次只新增本文件，未修改仓库其他文件、未 commit。

## Verdict

**FAIL — P0 4 / P1 10 / P2 8。**

结论：报告的可执行面计数、安装根、owner 轮询、build 派生、池排序、native 证据等大量事实是准确的；但它把 2.5 尚未实现/尚未定义的执行器、槽、权限模型写成 6.0.0 现行事实，并在 D24 角色模型、receipt 状态机、`pool:control` 三处与规范直接冲突。按“PASS 需 0 P0 且 0 P1”，判 FAIL。

---

## P0（发布阻断：与规范矛盾或把未实现写成已实现）

### P0-1 §1 的 own/execute/serve_pool/bridge 角色与 `trees.json` 的 `caps/grants` 违反 D24

- 报告 `docs/OPERON_TECH_REPORT.md:22-25`：四角色，且“角色是请求时的授权与能力”；“能力差异只来自授权（`trees.json` 的 caps/grants）与宿主条件”；“远端 Linux 树默认只有 execute+serve_pool”。
- 规范 `docs/design/sandbox-capsule.md:983-989`（D24）逐字规定：所有安装运行同一应用、同一状态机，**没有 owner/executor 角色标志**；capabilities 是发布时发现的**宿主事实**（platforms、interpreters、dependencies、resource headroom、desktop shell 是否存在），缺失的能力按能力报告、**不能变成另一种模式**，其余所有树是等价 peer。
- 事实：树注册表发布字段是 `tree_fp/host/port/capabilities/headroom/pid/updated_at`（`operon/tree_registry.py:214-226`），不存在 `caps`/`grants`；`git grep 'caps/grants\|serve_pool'` 在代码/设计/协议中零命中。
- 影响：把 D24 明确取消的“角色/授权决定能力”重新引入，等于在文档层恢复第二运行状态；后续实现若照此做会与单运行状态设计冲突。

### P0-2 §4/§10/§11/§14 的 `pool:control`、`pool_permission_required` 与权限矩阵没有规范或实现依据

- 报告 `docs/OPERON_TECH_REPORT.md:57`（“连接与授权（D21）…`pool:control` 需显式授予”）、`:116`、`:124`（权限矩阵“连接应用 需 `pool:control`”）、`:129`（错误码 `pool_permission_required`）、`:159`（“能力借用、`pool:control` 跨应用授权**已建模**”）。
- 规范 D21（`docs/design/sandbox-capsule.md:933-940`）只定义 pool broker（准入与定位、唯一写者、惰性触发、不执行任务），**没有连接授权**；D21a/D25（`:941-950`、`:979-982`）只定义 owner 主动轮询回执。
- 事实：`pool:control` / `pool_permission_required` 全仓只出现在本报告这 5 行；设计、五协议、`operon/`、`scripts/`、`installer/`、测试全部零命中。§11 的 `owner/连接应用/executor` 三列矩阵没有对应实现或协议。
- 影响：这是安全/权限语义的凭空发明，且 §14 把它列为“已建模、未全打通”，会让读者以为代码路径存在、只差接线。

### P0-3 §6 的 receipt 状态机与 frozen `RECEIPT-STATE-v1` 冲突

- 报告 `docs/OPERON_TECH_REPORT.md:82`：“queued/running/verifying/committing/done/failed/cancelled”。
- frozen `docs/design/protocols/RECEIPT-STATE-v1.md:54-60` 的步骤状态是 `dispatched/started/effect_begin/effect_committed/succeeded/failed/cancelled/interrupted/recovery_required/superseded`；`:71` 的运行事件是 `run_started/run_completed/run_failed/run_cancelled/run_superseded`。
- `queued`、`verifying`、`committing`、`done` 在 frozen 协议中不存在。按报告优先级，frozen 协议高于本报告，报告必须服从；照此实现会直接违反回执状态机（含 effect_begin/effect_committed 的提交边界）。

### P0-4 缺少 D15 发布范围覆盖：把 M3/M4/M5 写成 6.0.0 现行能力

- 报告 `docs/OPERON_TECH_REPORT.md:79-84` 把执行器、`slots/`、admission、回执推进写成现行；`:107` 写“环境（M4）”；`:114` 写远端树；全文没有 D15、6.0.1、6.1.0（`grep 'D15\|6\.0\.1\|6\.1\.0'` 零命中）。
- 规范 D15（`docs/design/sandbox-capsule.md:900-904`）：“6.0.0 = M0+M1+M2+M2.5 (F1/F2/F3/F5)；**6.0.1 = M3+M4；M5 = 6.1.0**；F4/F6 是 6.1.0 门禁，6.0.0 记红。”`:800` 明确 slot packaging（`slot_main.py`、`operon_slot/`、`slots/<abi>/<ver>/`）是 **M3**，`:826` 再次写明 M3 是 slot and receipt。
- 事实：`git ls-files | grep -iE 'slot_main|operon_slot|(^|/)slots/'` = **0**；仓库只有 `docs/design/protocols/SLOT-ABI-v1.md`。`/api/v1/execution/plan`、`/resources`（`operon/control_api.py:910,916`）是 5.x 工作流编译接口，不是胶囊执行器 admission。报告 §2/§4 声称的 `/receipts/{run_id}?since_seq` 也不存在：代码是 5.x 的 `POST/GET /api/v1/receipts/delta`（`from_seq`，`:1290,1336`）与全量 `/receipts/{run_id}`（`:1354`）。
- 影响：D15 是 2.5 的新决定，报告对其**零覆盖**，反而把 6.0.1/6.1.0 的能力写成 6.0.0 已交付；这是最容易被下游当作“已实现”引用的一类错误。

---

## P1（严重事实错误：数字/语义/派生关系错误）

### P1-1 §2 路由清单包含 5 条不存在的路由，并漏掉 `/receipts/delta`

- 报告 `docs/OPERON_TECH_REPORT.md:33-34` 列 `/api/v1/trees/register|publish|activate|state|forget`、`/api/v1/pool/{status,query,admit,assets,logs}`、`/api/v1/receipts/{run_id}`（GET，按 `since_seq`）。
- 实际（`operon/control_api.py`）：trees 只有 `GET /trees`（:1211）、`GET /trees/{tree_fp}`（:1218）、`POST /trees/{tree_fp}/state`（:1228）、`POST /trees/{tree_fp}/forget`（:1243）；pool 只有 `GET /pool/status`（:1260）、`POST /pool/query`（:1269）、`POST /pool/admit`（:1279）；receipts 有 `POST /receipts/delta`（:1290）、`GET /receipts/delta`（:1336）、`GET /receipts/{run_id}`（:1354，无 `since_seq` 参数）。
- `register`、`publish`、`activate`、`pool/assets`、`pool/logs` 均不存在；`since_seq` 也不存在（delta 用 `from_seq`）。报告把 133 条总数写对，但细目清单不可用。

### P1-2 §2/§10 的 `operon bridge run` 不存在

- 报告 `docs/OPERON_TECH_REPORT.md:35`（“远程桥（`operon bridge run`）”）、`:114`（远端树在 6.0.0 用 `operon bridge run` 当 owner）。
- `operon/cli.py` 没有 `bridge` 子命令（`grep -n "bridge" operon/cli.py` 零命中）；`operon/bridge.py` 是本地 agent gateway 的 `Bridge` 类，不是远程 CLI。`operon/remote/` 也没有 `__main__` 或 `bridge run` 入口。

### P1-3 §3 固定根布局把 workspace 放进 `data/`，违反 D16，且与同段“兄弟目录”自相矛盾

- 报告 `:42` 列 `data/`（library/**workspace**/environments/history/identity）又列顶层 `workspace/`；`:47` 却说 workspace“默认是固定根的兄弟目录”。
- 规范 D16（`docs/design/sandbox-capsule.md:905-907`）与代码 `operon/installation.py:299-331`：workspace 是 **APP_ROOT 的兄弟**（`base.parent/'workspace'`），注释明确“moving it inside `data/` would tie user data to the removable application tree (D16)”。
- 同一段先说在 `data/`、再说兄弟目录，读者无法得到唯一布局；按前一种读法会做错安装/迁移。

### P1-4 §8 把库称为 M5，并把旧安装的 `main-v2.2.5` 写成默认发布标签

- 报告 `:100-101`：“库（M5）…默认从 GitHub releases 拉 `main-v2.2.5` 等标签”。
- 规范：F5 restore/库安装是 **M2.5**（`docs/design/sandbox-capsule.md:651`），M5 是远程执行（`:826`、D15 `:900-904`）。
- 事实：仓库 release tag 解析是 `library-v<semver>`（`operon/github_release.py:158,306`），当前索引记录的是 `main-v2.6.x`（如 `docs/coverage/operator-verification-2026-12-07.json:6` 的 `main-v2.6.22`）；`main-v2.2.5` 只作为 E2E 宿主上装过的旧库（`docs/coverage/PRODUCT-TECH-REPORT-2026-12-10.md:664`）和测试夹具出现，没有任何“默认拉取”的代码依据。

### P1-5 §9 “环境矩阵由真实 E2E 验证”与 §13“E2E 9 例全部 not_run”矛盾

- 报告 `:110` 声明环境矩阵已由真实 E2E 验证；同一报告 `:149-150` 写明 TC-DSK-330..338 九例**全部 not_run**，原因是缺 5.13.x 宿主、v6.0.0 release 和带 python3 的远端主机。
- 规范测试文档把九例标为 `not_run`（`docs/design/test-spec-desktop.md` 的 TC-DSK-330..338；该文档自身声明“No case … has been executed”）。因此“由真实 E2E 验证”是不成立的证据夸大。

### P1-6 §10 的 `trunk` 单写者模型没有规范或代码依据

- 报告 `:118`：“单写者：trunk（owner）由 install/upgrade 切换；服务器只读 trunk 的安装树。”
- 设计 D20（`:917-925`）只定义 owner/executor/proxy 的提交、回执与查询；`trunk` 一词在设计、协议、代码、安装器中零命中（仅本报告与无关的 `docs/large_resources.md`）。远程面代码是 `operon/remote/` 的 client/provision/handshake，不存在 trunk 安装树单写者。

### P1-7 §12 的“槽集合 `3.11/3.12`”与 D3 未决状态及代码不符

- 报告 `:134`：“槽集合 `3.11/3.12`；Python ≥3.11。”
- 设计 D3（`:871`）仍是 proposed：“latest minor of every supported major, at least ABI 1”；`operon/version.py:40` 只有 `SLOT_MINORS = {1: ("1.0.0",)}`。`3.11/3.12` 若指槽 ABI，与 D3/代码冲突；若指 Python 版本，安装器与设计也没有该“槽集合”依据（`grep '3\.11\|3\.12' docs/design/sandbox-capsule.md` 零命中）。

### P1-8 §13 的“契约套件全绿”没有可复核记录，给出的命令在本树不可复现

- 报告 `:143-145` 写“`pytest tests/test_*.py`；本轮……契约套件全绿（**命令与摘要见本节记录**）”。但 §13 没有任何命令记录或摘要；该句是 `6a22d663a` 相对前一版把“146 passed”替换后的表述（`git show 6a22d663a -- docs/OPERON_TECH_REPORT.md`）。
- 在审计树按该命令执行得到 **24 个 collection error**（缺 `networkx`、内置路由库文件、R 依赖等），并非全绿；而聚焦的契约子集（capsule/assets/receipt/tree/pool/install/maintenance/API）为 **252 passed, 2 skipped, exit 0**——后者可以支持报告的结论，但报告既未给出该子集，也未给出摘要。证据链不成立，属证据夸大而非“全绿”本身为假。

### P1-9 §0/§15 的派生方向写反

- 报告 `:13`：“派生方向：本报告 → 设计文档 → 测试文档 → 交接与产品报告”；`:165` 称设计是本报告 §1–§11 的“规范来源”；`:167-169` 称 test-spec“从 §2/§3/§10 派生”“从 §4–§7 派生”，HANDOVER“从本报告 §12–§14 派生”；`:173` 变更顺序也是本报告→设计/协议。
- 事实相反：`docs/design/test-spec-sandbox.md:7-9` 的输入是 `sandbox-capsule.md`（revision 2.5）与五协议；`docs/design/test-spec-desktop.md:4-8` 以 `fe33914b2` 为基线、从实际代码/文档派生；`docs/coverage/HANDOVER-2026-12-10.md:3` 让读者先读设计与五协议，而不是本报告。并且 §12 反过来引用 HANDOVER §0 作为 A/B/C 身份来源，`:168` 又说 HANDOVER 从 §12–§14 派生，形成循环。§0 的“报告是唯一文本入口”与“spec 优先”可以并存，但“派生方向”不能写成报告在前。

### P1-10 §6 的槽路径 `slots/<platform>/<major.minor>` 与设计/实现不符

- 报告 `:79`：“槽 `slots/<platform>/<major.minor>`”。
- 设计 `docs/design/sandbox-capsule.md:67`（并在 `:106` 重复）：`<APP_ROOT>/versions/<APP_VERSION>-<tree_fp>/slots/<slot_abi>/<slot_version>/`；槽身份是 `slot_abi`/`slot_version`（ABI 1.0.0），不是 platform/major.minor。代码中 `slots/` 尚无实现（P0-4 已述），但报告连目标路径也与设计不一致。

---

## P2（需修正，但不单独阻断）

1. **§3:45 `run/<tree_fp>.json` 字段 `token`/`started` 不存在。** 实际发布键为 `tree_fp/host/port/capabilities/headroom/pid/updated_at`（`operon/tree_registry.py:214-226`）。
2. **§3:42 固定根的 `assets/` 与实现不一致。** 资产存储默认是 APP_ROOT 兄弟的 `Operon-assets/`（`operon/assets/store.py:39`），不是固定根内 `assets/`；设计布局 `:108-126` 与代码也有同类漂移，报告应写代码事实或明确标注设计目标。
3. **§9:109 的环境状态 `not_installed` 无 2.5 依据。** 代码/设计 2.5 无此状态；只有旧交接 `docs/coverage/HANDOVER-2026-12-09.md:35,203` 与远端 `server_not_installed`（`operon/remote/provision.py:216,233`）使用相近词。
4. **§13:151 的 “test 3 P1” 数字错误。** 同期 `docs/coverage/audit-test-2026-12-10.md` 有 7 条 P1（`grep -c '^| P1'` = 7；未跟踪的 r21 test 审计为 5 条）；报告写 3 条，且与 doc 17/code 8/plan 8 并列，容易被当成已核对数字。
5. **§15:170 的 `AUDIT-*.md` 通配只匹配大写文件。** 实际独立审计是小写 `docs/coverage/audit-*.md`；大写只有 `AUDIT-CLOSURE-2026-12-10.md`。按该 glob 找不到 §13 引用的审计。
6. **§15:165 把设计主体标成 “（D19–D25）”。** 设计覆盖 D1–D25，2.5 的新决定至少还有 D15/D16/D17/D18；标成 D19–D25 会漏掉 D15 这条发布范围决定（正是 P0-4）。
7. **§7:90 的 `environment_score` 语义写偏。** 报告写“owner 向 executor 发起的查询”；代码 `operon/scheduling.py:30-60` 是按 executor 已发布的 capabilities/headroom 本地计算，设计 D20 也只说“query-time answer”。不影响排序结论，但语义不是一次 RPC。
8. **§2:35 的“机器人（本地 UI 代理）”无仓库词条。** `robot` 在代码/文档零命中；若指桌面 agent/UI 代理，应使用仓库实际名称，避免引入不存在的组件。

---

## 已核对为正确的点

以下与规范/代码/证据一致，审计确认：

1. **§0:9-11 规范优先级**（frozen protocols > design > test-spec > 报告）与任务给的口径一致。
2. **§2 三个总数**：`scripts/guard_api.py` PASS 133 条声明路由；`operon/mcp_server.py` 151 个 `@server.tool`；`operon/cli.py` 32 个可见 `add_parser`；隐藏 `tree` 分派存在（`operon/cli.py:988-990`）。
3. **§3:39 安装器默认根** `%LOCALAPPDATA%\Programs\Operon Studio`（`installer/Program.cs:64`）；`:40` 列出的 flags（`--quiet --cli --install-dir --payload --result --no-register --force --keep-data --purge-data`）都在 `Program.cs:21-31,47` 中，`--keep-data` 默认、`--purge-data` 删除稳定数据根。
4. **§3:43 安装/升级/卸载语义**：只新增树并切 `current`、旧树 `retired` 不自动删除、`tree forget --delete` 显式删、uninstall 只删调用树（D19 `:910-916`；`installer/InstallEngine.cs:618-722`）。
5. **§3:45 的 per-tree 租约与 `tree_instance_running`** 语义正确（`operon/tree_registry.py:198-211`），只是路径/字段细节有 P2 偏差。
6. **§4 owner 主动轮询、无回调/心跳/receipt_delta push、owner 记录 `origin`、截断显式 `receipt_truncated`** 与 D21a/D25 及 `operon/run_history.py:33,90,101-117,123,132` 一致。`since_seq` 是设计 D21a 的参数名，但代码尚未实现（已计入 P0-4/P1-1）。
7. **§5 capsule `required_*` 与 build 派生**：`operon/capsule/build.py:21-25` 的 `sbx1_`+plan_sha256、`:152-168` 从 `environment.lock` 与 slots 派生 `required_dependencies/required_slots/required_resources`；admission 错误码 `needs_slot/dependency_not_available/resource_unavailable` 与 frozen `CAPSULE-MANIFEST-v1.md:110-113` 一致（报告服从了最高优先级协议）。
8. **§6 运行历史路径与签名/合并**：`data/history/runs/<run_id>/{events.log,anchor.json}`、executor 本地签名追加、owner 校验签名并按 `origin` 过滤（`operon/run_history.py:33,90,101-117`）。
9. **§7 池排序与 broker 语义全部正确**：唯一写者、`compute_score=min(free cpu/mem/concurrency)`、`environment_score` 查询时计算、顺序 environment→compute→recency→tree_fp、池只做准入/定位不执行（D21 `:933-940`；`operon/scheduling.py:21-67`）。
10. **§8 M1 资产模块与校验**：manifest/lock/index/store/download/materialize 存在，内容寻址/只读/quota/inode/symlink/exec-bit 路径有实现与测试；库安装/恢复路由 `POST /api/v1/libraries/install`、`/restore` 存在（`operon/control_api.py:310,321`）。仅“M5”“main-v2.2.5 默认标签”两处错误（P1-4）。
11. **§12 版本与门禁**：APP 6.0.0、协议 revision 2.5、五协议 frozen、`check_protocol_status.py`/`check_version_consistency.py --strict`/`guard_api.py`/`guard_release.py`/`guard_adversarial.py`/`test_plan_contract.py` 在 `6a22d663a` 干净克隆均 PASS；A=46cfb670b、B=73e6e7cc0、C=1b1a6f6ad 都存在且是 HEAD 祖先，HANDOVER §0 只记录 A/B/C 不自引。
12. **§13 native 证据**：`tests/native_setup/last-run.json` 精确为 `PASS: 106 native installer checks`、`installer_sha256=fdef5280a694fcd6aff9bd97d93726339115b22a67cbf8bd759688fc699064f9`、`recorded_at=2026-12-10T09:33:25.0635704Z`，与报告 `:146-147` 一致；E2E `not_run` 的诚实声明也与测试规范一致。
13. **§14 缺口 1–3**：E2E 未执行、owner 侧进度 UI/poll TTL orphan 未接、`env_score` 选择链未接入生产路径（`scheduling` 未被生产代码 import）均属实。
14. **§15 的测试用例数**：桌面 126（`test-spec-desktop.md:17`）、沙箱 112（`test-spec-sandbox.md:130-131`，从 107 增到 112）正确；A/B/C 身份链与 HANDOVER §0 也对。
15. **§3 的 `--payload` 等安装器 flag** 确实存在（`installer/Program.cs:31,48`），不是虚构。

---

## 修复建议（按优先级）

1. 先改 P0：§1 删除四角色与 `caps/grants`，改回 D24 的 host-facts/peer 语义；§4/§10/§11 删除或降级 `pool:control` 与权限矩阵到“未定/未实现”；§6 回执状态改为 frozen 步骤/运行事件；新增 D15 范围表，把 M3/M4 标 6.0.1、M5 标 6.1.0，并注明 6.0.0 不含执行器/槽/远端。
2. 再改 P1：路由清单按 `guard_api.py` 实际声明逐条重写；删除 `operon bridge run`；workspace/assets 布局以 D16 与代码为准；库标签改为 `library-v*`/实际安装 ref；删除 E2E 已验证表述；删除 trunk；槽集合改为 ABI 1.0.0 并标 D3 未定；§13 记录真实命令/摘要（聚焦子集 252 passed）或删“全绿”；§0/§15 派生方向改为“设计/协议→报告→HANDOVER/PRODUCT”。
3. 最后处理 P2 数字与措辞；P2 可与下一轮 r22 审计合并。

## 审计限制

- E2E 九例没有执行环境（缺 5.13.x 宿主、v6.0.0 release、带 python3 的远端），只能核对测试规范的状态，不能产生新回执。
- 当前主工作树已推进到 `b99f70560`，并在 2.5 重签中改写了设计/协议（“no-capability model”）；本审计证据固定在 `6a22d663a`。若以新设计为基线，P0-1 关于能力声明的表述会更严重（设计已移除 capability declarations，而报告仍写 `caps/grants`），但需按新哈希重跑门禁后再定稿。
- 主工作树另有 `b99f70560` 新增的 `docs/OPERON-TECHNICAL-REPORT-2026-12-10.md`（另一份单文件报告），不在本次审计范围；本次只审任务指定的 `docs/OPERON_TECH_REPORT.md`。
