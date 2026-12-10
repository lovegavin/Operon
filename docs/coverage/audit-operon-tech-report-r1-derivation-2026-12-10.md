# 派生关系审计 r1 — Operon 6.0 技术主报告

- 审计日期：2026-12-10（Asia/Shanghai）
- 审计对象：`docs/OPERON_TECH_REPORT.md` §0（`:9-15`）与 §15（`:161-173`）
- 仓库/基线：`/home/gavin/Operon`，任务派发时 `HEAD=6a22d663a`（`Add the 6.0 technical report`）
- 方式：只读文档审计；`git archive 6a22d663a` 解包到 `/tmp/r1deriv` 复核，在 pin 的 clean clone 上重跑门禁；计数用脚本复算；未修改工作树（本文件除外），未 commit
- 结论：**FAIL — 0 P0 / 6 P1 / 4 P2**

> 判定规则：PASS 需 0 P0 且 0 P1。审计期间工作树被推进到 `1bfd6208c`，并出现未提交改动（见附录 A）；本报告所有判定以 `6a22d663a` 为准，HEAD 的后续改动不改变结论，只单列其影响。

## 0. 基线证据

| 项目 | 实测（`6a22d663a`） | 结果 |
| --- | --- | --- |
| `git rev-parse HEAD` | `6a22d663a3b9…`（pin 由调用方给定） | 已固定 |
| 报告规模 | 173 行 | — |
| `python3 scripts/check_protocol_status.py`（pin 的 clean clone） | `PASS protocol status 2.5`；approval `73e6e7cc0`、design `46cfb670b`，approved `2026-12-10T08:40:55Z` | PASS |
| A/B/C 提交链 | A `46cfb670b` 18:26:11；B `73e6e7cc0` 18:26:46；C `1b1a6f6ad` 18:26:52 | 三者均为 pin 祖先 |
| `python3 scripts/guard_api.py` | `PASS guard_api (133 declared routes)` | PASS |
| 下游文档回引 `OPERON_TECH_REPORT` | design/protocols/test-specs/HANDOVER/PRODUCT 合计 **0** 处 | 见 P1-02/P1-04 |

门禁原始输出（clean clone，节选）：

```text
ok design d9114b2b…
ok CAPSULE-MANIFEST-v1.md 96799b855695
ok RECEIPT-STATE-v1.md 4b2aa336c43d
ok SLOT-ABI-v1.md 46209815e5bb
ok REMOTE-CAPSULE-v1.md bd46547e3b23
ok ASSET-MANIFEST-v1.md 315154fbae7d
PASS protocol status 2.5 (approved 2026-12-10T08:40:55Z by owner;
approval commit 73e6e7cc0, design commit 46cfb670b)
```

结论：报告 §12 声称的门禁 PASS 与 A/B/C 链在 pin 上可复现；§15 的“身份”部分不是本次发现的缺陷来源。

## 1. §15 逐行核对

| 行 | 文档 | 存在/规模 | 角色与计数 | “关系”栏 | pin 回引 | 判定 |
| --- | --- | --- | --- | --- | --- | --- |
| `:165` | `docs/design/sandbox-capsule.md` | 989 行 | “设计主体（D19–D25）”只标注 2.5 delta，全文为 D1–D25 | 本报告 §1–§11 的**规范来源** | 0 | P1-01 / P2-04 |
| `:166` | `docs/design/protocols/*`（五协议） | 8 个文件（5 协议 + `APPROVAL-2.5.json` + `freeze.json` + `PROTOCOL-STATUS.md`） | “五协议（2.5 冻结）” | 最高优先级；本报告服从 | 0 | P1-02 / P2-01 |
| `:167` | `docs/design/test-spec-desktop.md` | 646 行；126 用例（117+9） | 计数正确 | “从 §2/§3/§10 派生” | 0 | P1-04 |
| `:168` | `docs/design/test-spec-sandbox.md` | 776 行；112 用例（唯一 ID 112） | 计数正确 | “从 §4–§7 派生” | 0 | P1-04 |
| `:169` | `docs/coverage/HANDOVER-2026-12-10.md` | 278 行 | “交接与身份” | “从本报告 §12–§14 派生” | 0 | P1-03 |
| `:170` | `docs/coverage/PRODUCT-TECH-REPORT-2026-12-10.md` | 845 行 | “产品报告 / 本报告的产品化版本”低估了其体量与独立性 | 产品化版本 | 0 | P2-02 |
| `:171` | `docs/coverage/AUDIT-*.md` | 大写 glob 仅匹配 `AUDIT-CLOSURE-2026-12-10.md`；独立审计均为小写 `audit-*`；r21 只有 doc/code/plan 三份 | “审计；结论以 §13 为准” | 只读证据 | 0 | P1-06 |

补充：五份协议均在各自 `:3` 以 `Status: frozen at 2.5` 开头；设计在 `docs/design/sandbox-capsule.md:3-6` 声明规范地位与“协议优先”。这两处是 P1-02 的证据，不是缺陷本身。

## 2. P0

无。没有发现会直接导致错误发布或错误数据操作的文档事实；§15 的缺陷是派生方向/证据链的可信度问题，归 P1。

## 3. P1

### P1-01 派生方向与规范优先级自相矛盾

证据：

- `docs/OPERON_TECH_REPORT.md:13`：“派生方向：本报告 → 设计文档（表述与决策索引）→ 测试文档（test-spec-desktop / test-spec-sandbox）→ 交接（HANDOVER）与产品报告（PRODUCT）。”
- `docs/OPERON_TECH_REPORT.md:11`：“规范优先级：frozen protocols > `sandbox-capsule.md`（设计主体）> test-spec > 本报告。”
- `docs/OPERON_TECH_REPORT.md:14-15`：“规范变化必须先经协议重签，再回写本报告。”
- `docs/OPERON_TECH_REPORT.md:165`：设计行“本报告 §1–§11 的规范来源”。
- `docs/OPERON_TECH_REPORT.md:173`：“变更顺序：本报告 → 设计/协议（改重签）→ test-spec → HANDOVER/PRODUCT → 审计。”

事实：`:13` 说本报告派生设计；`:11`、`:14-15`、`:165` 说设计与协议是上游、报告是下游；`:173` 又把报告放在设计/协议之前，既不是派生顺序，也违背 `:14-15` 的“先重签协议、再回写报告”。三处不能同时为真。

影响：读者按 `:13` 会把设计当报告的索引，按 `:11`/`:165` 会把报告当规范的从属表述；`§0` 的“唯一文本入口”（`:9-10`）本意是阅读顺序，被误写成了派生方向。

最小改动建议（只写建议，不改文件）：

1. 保留 `:11` 的优先级；把 `:13` 改为“阅读顺序：本报告 → 设计/协议 → test-spec → HANDOVER/PRODUCT；规范派生方向相反：协议/设计 → 本报告”。
2. 把 §15 标题“派生文档”改为“关联文档（含方向）”，并在表中增加“方向”列：设计/协议 = 上游规范来源；test-spec/HANDOVER/PRODUCT = 下游索引/表述；审计 = 独立证据。
3. 把 `:173` 改为真实变更顺序：“设计/协议（重签）→ 本报告 → test-spec → HANDOVER/PRODUCT → 审计”。

### P1-02 设计与协议对主报告零回引，派生链在“设计/协议”层未落地

证据：

- `docs/design/sandbox-capsule.md:3-6`：声明本文件是 normative、协议优先，但全文没有 `docs/OPERON_TECH_REPORT.md`。
- `docs/design/protocols/CAPSULE-MANIFEST-v1.md:3`（其余四协议同）：`Status: frozen at 2.5`；协议正文没有主报告指针。
- pin 上 `grep -rn 'OPERON_TECH_REPORT' docs/design` 结果为 0。
- 时间：设计/协议最后提交 `46cfb670b`（18:26:11）早于报告 `6a22d663a`（18:27:49），且已冻结，客观上无法回引。

事实：§15 `:165-166` 把设计与协议列为“规范来源/最高优先级”，方向本身是“上游 → 报告”，因此**设计要求它们回引报告在逻辑上不成立**；缺陷是 §15 把它们和下游文档一起叫“派生文档”，让读者以为存在“报告 → 设计”的回引链。按任务口径，这属于派生链未落地。

影响：从设计/协议入口阅读的人永远不知道主报告存在；§15 的“派生”在最重要的两个上游层没有任何落地证据。

最小改动建议：

1. 不修改冻结件。把 `:165`/`:166` 的“关系”改为“上游规范来源（frozen；早于本报告，不回引）”。
2. 若必须让上游可发现报告，只能在可变的 `docs/design/protocols/PROTOCOL-STATUS.md` 或设计 §0 增加一行“叙述索引见 `docs/OPERON_TECH_REPORT.md`”；不要把回引写进五份冻结协议正文，否则需要新的 approval/freeze 提交。

### P1-03 HANDOVER 身份记录的派生方向倒置（HEAD 已成字面环）

证据：

- `docs/OPERON_TECH_REPORT.md:138-139`：“HANDOVER §0 只记录 A/B/C，不引用自身提交。当前：A=46cfb670b、B=73e6e7cc0、C=1b1a6f6ad（PASS）。”
- `docs/coverage/HANDOVER-2026-12-10.md:9-11`：§0 记录的正是 A/B/C 三个提交（“内容/设计提交”“审批提交/冻结提交”“门禁”）。
- `docs/OPERON_TECH_REPORT.md:169`：HANDOVER 行“从本报告 §12–§14 派生”。
- HEAD `1bfd6208c` 的 `docs/coverage/HANDOVER-2026-12-10.md:3`：“汇总入口：`docs/OPERON_TECH_REPORT.md`（技术主文档，§15 给出全部派生文档）。”

事实：pin 上报告 §12 反过来以 HANDOVER §0 为身份记录，而 §15 说 HANDOVER 从报告 §12–§14 派生——这是概念性倒置，但还不是字面引用环（HANDOVER 在 pin 上不引用报告）。HEAD 的 `:3` 加上后，HANDOVER → 报告 → HANDOVER 成为字面环。

影响：身份（A/B/C）的单一权威源未定义；两份文件一旦漂移，审批者无法判断以哪份为准。报告 `:139` 用 A/B/C 简写，HANDOVER `:9-11` 用中文标签，已经出现表述漂移。

最小改动建议：

1. pin 口径：把 `:169` 改为“身份记录（本报告 §12 引用其 §0）”，明确 HANDOVER §0 是权威记录，报告只做摘要。
2. HEAD 口径：删除 `HANDOVER:3` 的“汇总入口/§15 给出全部派生文档”表述，或降级为“另见”，避免“派生”措辞形成环。
3. 二选一后，在 §15 的关系列统一用“上游记录/下游摘要”，不要再用“派生”。

### P1-04 test-spec 的真实输入是设计与协议，不是报告 §2/§3/§10 / §4–§7

证据：

- `docs/design/test-spec-sandbox.md:8`：“Design input | `docs/design/sandbox-capsule.md` (revision 2.5, frozen…)”
- `docs/design/test-spec-sandbox.md:9`：“Protocol inputs | `CAPSULE-MANIFEST-v1.md`, `RECEIPT-STATE-v1.md`, `SLOT-ABI-v1.md`, `REMOTE-CAPSULE-v1.md`, `ASSET-MANIFEST-v1.md`”
- `docs/design/test-spec-desktop.md:5`：“Baseline under specification: `fe33914b2` … M1/M2 code landed in `b46012301`”
- `docs/design/test-spec-desktop.md:15`：“Every case below derives from code or documentation that was actually read.”
- `docs/design/test-spec-desktop.md:17`：“126 cases: 117 functional and contract cases plus the 9 end-to-end cases.”
- 提交时间：desktop spec 最后提交 `48b9fa1dd` 18:20:18；sandbox spec `4a0bcf198` 17:52:57；报告 `6a22d663a` 18:27:49。
- 报告侧主张：`docs/OPERON_TECH_REPORT.md:167-168` “从 §2/§3/§10 派生” / “从 §4–§7 派生”。

事实：两份 test-spec 都成文于报告之前，且各自列明输入是设计 2.5 与五协议；它们不是从报告 §2/§3/§10 或 §4–§7 派生的。报告在这条链上是索引/汇总，不是来源。另：`docs/design/test-spec-desktop.md:25` 把 `H§n.m` 映射到已被取代的 `docs/coverage/HANDOVER-2026-12-09.md`。

影响：§15 的派生链把“规范 → 报告 → 测试”写成了“报告 → 测试”；按报告追溯用例的读者在报告里找不到规范条款。HEAD 的修复进一步把 test-spec 第 3 行写成“派生来源：docs/OPERON_TECH_REPORT.md §…”，与 test-spec 自己的输入表直接冲突（附录 A）。

最小改动建议：

1. `:167-168` 改为“上游输入：设计 §… / 五协议；本报告 §2/§3/§10 与 §4–§7 仅作索引”。
2. 若保留“派生”一词，只用于“报告中的索引段落派生自 test-spec 的 covers/evidence 结构”，不要用于用例来源。
3. 顺手把 `docs/design/test-spec-desktop.md:25` 的 `HANDOVER-2026-12-09` 更新为 `HANDOVER-2026-12-10`。

### P1-05 派生文档计数与主报告不一致，且 closure 把旧值标成 FIXED

证据：

- `docs/coverage/HANDOVER-2026-12-10.md:194`：“126 条用例（114 条功能/契约用例 + §3.24 的 8 个 E2E 用例 + §3.23.1 的 TC-DSK-338…）” → 114+8+1 = **123**。
- `docs/coverage/HANDOVER-2026-12-10.md:195`：“112 个用例（90 base IDs + 11 矩阵 + 2 安全 + 1 资产链接 + 3 安全/版本 + C-SBX-30 池可见性/仅准入 3 行）” → **110**。
- `docs/coverage/AUDIT-CLOSURE-2026-12-10.md:18`：“P1-3 stale counts | FIXED | handover §5 states desktop 123 cases, sandbox 112 cases”
- `docs/coverage/AUDIT-CLOSURE-2026-12-10.md:167`：“桌面 123 条（114 条功能/契约 + 8 条 E2E…）；sandbox 112 条；§1 计数行同步为 123/112”
- 对照：`docs/design/test-spec-desktop.md:17` 为 126 = 117+9；`docs/design/test-spec-sandbox.md` 唯一 `SBX-\d{3}` 为 112。

事实：主报告 `:167`/`:168` 的 126/112 与 test-spec 的实测一致；但派生文档 HANDOVER 自己写出的组成式只有 123/110，closure 又把 123/112 标为 FIXED。r21 文档审计（`docs/coverage/audit-doc-r21-2026-12-10.md` 的 P1-04/P1-05）已指出同一问题，到 pin 仍未修复。

影响：§15 声称的计数在“派生文档”层不可复算；closure 的 FIXED 使问题在台账上消失，下一轮审计若只看 closure 会误判为已修。

最小改动建议：

1. `HANDOVER:194` 改为“126 = 117 功能/契约 + 9 E2E（8 驱动 + TC-DSK-338）”，删除 114。
2. `HANDOVER:195` 改为与 sandbox spec 一致的、能求和的分解（当前分解为 110，需补 2 项或改为“见 sandbox spec §1 的 112 个 ID”）。
3. `AUDIT-CLOSURE:18`/`:167` 改为 126/112；把 r13 的 123 标注为“历史快照（r13）”而不是 FIXED，并写明“r21 P1-04/P1-05 仍开”。

### P1-06 §15 的 `AUDIT-*` 指向错误，且“r21 四审计”缺一份

证据：

- `docs/OPERON_TECH_REPORT.md:150`：“审计：r21 四审计均 FAIL（doc 17 P1、code 8 P1、plan 8 P1、test 3 P1）。”
- pin 的 `docs/coverage/` 只有 `audit-doc-r21-2026-12-10.md`、`audit-code-r21-2026-12-10.md`、`audit-plan-r21-2026-12-10.md`；**没有** `audit-test-r21-2026-12-10.md`。
- `docs/OPERON_TECH_REPORT.md:171`：“`docs/coverage/AUDIT-*.md` | 审计 | 只读证据；结论以 §13 为准。” 该大小写敏感 glob 在 pin 上只匹配 `AUDIT-CLOSURE-2026-12-10.md`；独立审计均为小写 `audit-*`。
- `docs/coverage/AUDIT-CLOSURE-2026-12-10.md:18` 把仍为 123 的计数标 FIXED（见 P1-05）。

事实：§15 指向的不是四份独立审计，而是一个 closure 台账；报告 §13 声称的“test 3 P1”在 pin 没有对应文件。`AUDIT-CLOSURE` 本身是派生台账，不是独立审计。

影响：“结论以 §13 为准”在证据层是循环的——§13 的审计摘要正是被审计对象；读者按 §15 找不到 r21 原始审计，也无法复核 test 审计的 3 P1。

最小改动建议：

1. `:171` 改为显式清单：`docs/coverage/audit-{doc,code,plan,test}-r2*-2026-12-10.md`（独立审计）+ `AUDIT-CLOSURE-2026-12-10.md`（派生台账）；角色写“独立证据 / 台账”。
2. `:150` 要么补交 `audit-test-r21-2026-12-10.md`，要么改为“r21 三审计（test 审计缺失）”；不要在没有文件时写“四审计”。
3. `AUDIT-CLOSURE:18` 的 FIXED 按 P1-05 更正；否则 §15 的“结论以 §13 为准”会把 closure 的错误当成结论。

## 4. P2

### P2-01 协议行漏列 APPROVAL/FREEZE/STATUS

证据：`docs/OPERON_TECH_REPORT.md:166` 只写“`docs/design/protocols/*`（五协议）”；pin 的 `docs/design/protocols/` 实有 8 个文件（5 协议 + `APPROVAL-2.5.json` + `freeze.json` + `PROTOCOL-STATUS.md`）。

影响：审批与冻结记录是 §12 身份链的关键证据，§15 未列会降低可发现性。

建议：在 §15 增加一行“`APPROVAL-2.5.json` / `freeze.json` / `PROTOCOL-STATUS.md` | 审批与冻结记录 | 身份链证据”。

### P2-02 PRODUCT 角色被低估，且 native 证据已过期

证据：`docs/OPERON_TECH_REPORT.md:170` 称 PRODUCT 为“本报告的产品化版本”；但 PRODUCT 有 845 行，含独立实测与章节。`docs/coverage/PRODUCT-TECH-REPORT-2026-12-10.md:781` 记录 native `installer_sha256 5d6402e9…，2026-12-10T08:29Z`，而报告 `:147` 与 `tests/native_setup/last-run.json` 为 `fdef5280…，09:33:25Z`。

影响：§15 的关系描述会让读者以为 PRODUCT 只是报告的摘编；native 哈希不一致会让人怀疑哪次运行是发布依据。

建议：角色改为“独立产品技术报告（本报告为其索引）”；PRODUCT 的 native 行刷新到 `fdef5280…/09:33:25Z`，或明确标注“历史快照 08:29Z”。

### P2-03 desktop spec 的 H§ 指针已过期

证据：`docs/design/test-spec-desktop.md:25`：“`H§n.m` | `docs/coverage/HANDOVER-2026-12-09.md` section.” 当前交接为 `HANDOVER-2026-12-10.md`。

影响：按 H§ 追溯的用例会落到已被取代的交接。

建议：改为 `docs/coverage/HANDOVER-2026-12-10.md`。

### P2-04 设计角色只写 2.5 delta

证据：`docs/OPERON_TECH_REPORT.md:165` 写“设计主体（D19–D25）”；`docs/design/sandbox-capsule.md:864` 的 §22 列 D1–D25（`:866` 起），全文 989 行。

影响：读者会以为设计只覆盖 D19–D25，忽略 D1–D18 的规范内容。

建议：改为“设计主体（D1–D25；2.5 delta 为 D19–D25）”。

## 5. 计数核对

| 计数 | 报告声明 | pin 实测 | 判定 |
| --- | --- | --- | --- |
| 路由 | 133（`:31`） | `guard_api.py`：`PASS (133 declared routes)` | PASS |
| MCP 工具 | 151（`:34`） | `tests/test_mcp_server.py:136` `assert len(names) == 151`；静态工具列表 151 | PASS |
| CLI 可见子命令 | 32（`:34`） | 32 个 `add_parser`；隐藏 `tree` 在 `operon/cli.py:988-990` | PASS |
| native 检查 | 106（`:146-147`） | `tests/native_setup/last-run.json`：`PASS: 106`，`fdef5280a694…`，`2026-12-10T09:33:25Z` | PASS |
| desktop 用例 | 126（`:167`） | 唯一 `TC-DSK-\d{3}` ID 126（出现行 133）；文件 646 行 | PASS（报告）；HANDOVER 组成式 123 → P1-05 |
| sandbox 用例 | 112（`:168`） | 唯一 `SBX-\d{3}` ID 112（最大 130）；文件 776 行 | PASS（报告）；HANDOVER 组成式 110 → P1-05 |
| desktop 行数 | 未声明 | 646 行 | 记录 |
| sandbox 行数 | 未声明 | 776 行 | 记录 |

结论：报告自身四个主计数（路由/MCP/CLI/native）与两个用例总数（126/112）都可复算；问题全部在“派生文档对同一计数的复述”（P1-05）。

## 6. 反向依赖与环的结论

- pin（`6a22d663a`）：没有字面引用环。设计/协议/test-spec/HANDOVER/PRODUCT 对 `OPERON_TECH_REPORT` 的引用数为 0；HANDOVER 也不引用报告。存在的是**方向倒置**：报告 §15 说 HANDOVER/测试从报告派生，而报告 §12 又引用 HANDOVER §0 的身份记录（P1-03），test-spec 的输入表写的是设计与协议（P1-04）。
- HEAD（`1bfd6208c`）：HANDOVER `:3` 新增“汇总入口…§15 给出全部派生文档”，与报告 `:169` 构成字面环；test-spec 第 3 行新增“派生来源”，与自身 `:8-9` 输入表冲突。见附录 A。
- 自引用：报告 `:138-139` 与 HANDOVER `:11` 都声明“不引用自身提交”，这一点本身成立；本报告未发现文件哈希自身的问题。

## 7. 方法与局限

- 只读：所有读取均通过 `git show`/`git archive`/`grep`/`sed`/`wc`；未运行测试、未启动 MCP server、未运行 native 安装器；`native 106` 以 `last-run.json` 与报告一致为准，未独立重跑。
- 计数：`TC-DSK-\d{3}` 去重 126；`SBX-\d{3}` 去重 112；`add_parser` 计数 32；路由以 `guard_api.py` 输出为准；MCP 151 以 `tests/test_mcp_server.py:136` 的断言 + 静态列表为准。
- 溯源的判断依据是文档自述输入表、提交时间与冻结状态，不是作者意图；因此 P1-02/P1-04 的结论限定在“文档证据不足以支持 §15 的方向声明”，而不是否认报告作者掌握设计内容。
- 工作树在审计期间被推进（`1bfd6208c`）且有未提交改动；为避免 9p 工作树漂移，pin 的证据全部取自 `git archive 6a22d663a`。本文件是本轮唯一新增文件。

## 附录 A：HEAD 漂移（`1bfd6208c`）

- 任务派发后 HEAD 由 `6a22d663a` 推进到 `1bfd6208c`（`Point the test specifications at the technical report`），其父为 `af9234b05`（`Wire the derived documents to the consolidated technical report`）。
- `docs/OPERON_TECH_REPORT.md` 在 `6a22d663a..1bfd6208c` 无 diff；`:13` 的方向句、§15 表、`:150`、`:171` 均未改。因此 P1-01/P1-05/P1-06 的文字基础不变。
- 新增 4 处回引：`HANDOVER:3`、`PRODUCT:3`、`test-spec-desktop:3`、`test-spec-sandbox:3`。设计/协议仍为 0（`git grep OPERON_TECH_REPORT 1bfd6208c -- docs/design` 只命中两个 test-spec）。
- `HANDOVER:3` 的“汇总入口…§15 给出全部派生文档” + 报告 `:169` = 字面环（P1-03 升级）。
- test-spec 第 3 行的“派生来源：docs/OPERON_TECH_REPORT.md §…”与 `test-spec-sandbox.md:8-9`、`test-spec-desktop.md:5` 的输入表直接冲突；这是新增的**虚假 provenance 声明**，不是修复（P1-04 加重）。
- HANDOVER 的 123/110 组成式在 HEAD 仍为 `:195-196`（行号因 `:3` 插入而下移 1）。
- 审计时（18:39）工作树出现未跟踪的 `docs/coverage/audit-test-r21-2026-12-10.md`；它不在 `6a22d663a` 的任何提交中，故不修复 pin 的 P1-06“缺一份”证据。即使提交，§15 `:171` 的 glob 错误与 closure 的 FIXED 误标仍在。
- 结论：在 HEAD 重审仍为 FAIL；P1-01/02/03/04/05/06 全部存在，其中 P1-03/P1-04 因新增回引而更严重。

## 8. 结论

基线 `6a22d663a` 的 §0/§15 派生关系不能成立，原因不是单处措辞，而是三层同时失配：

1. **方向层**：`:13` 的“报告 → 设计”与 `:11`/`:14-15`/`:165` 的“设计/协议 → 报告”互相否定（P1-01）。
2. **落地层**：设计/协议零回引（P1-02）；test-spec 的真实输入是设计与协议而非报告（P1-04）；HANDOVER 身份记录与报告 §12 互为来源（P1-03）。
3. **复述层**：HANDOVER 把 126/112 写成 123/110，closure 又把旧值标 FIXED（P1-05）；§15 的 `AUDIT-*` 指向 closure 而非独立审计，且 r21 test 审计缺失（P1-06）。

报告自身的四个主计数（133/151/32/106）与两个用例总数（126/112）经复算均正确；缺陷集中在“派生”叙事与下游复述。0 P0 说明没有直接的危险操作指引；6 P1 足以否定 §15 的派生链，因此不满足 PASS（0 P0 且 0 P1）。

建议修复顺序：P1-01（先统一方向定义）→ P1-02/P1-04（上游/下游分层）→ P1-03（身份单一权威源）→ P1-05/P1-06（计数与审计证据）。每项修复必须同时回写 §0、§15 与所有被引用文档；只改一处会留下新的“FIXED 但旧事实还在”。

Verdict: **FAIL — 0 P0 / 6 P1 / 4 P2**
