# Operon 6.0.0 产品技术报告独立审计

审计对象：`docs/coverage/PRODUCT-TECH-REPORT-2026-12-10.md`（704 行）  
设计基线：`docs/design/sandbox-capsule.md` 2.5 与 `docs/design/protocols/*-v1.md`  
审计方式：通读报告，按报告中的路径/数字/字段逐项对照报告声明的代码基线与当前 worktree；运行协议与版本门禁；抽查安装器、算子/Reader 样例、测试与文档清单。  
审计基线：报告声明代码基线 `96b7ce6e`（r11）；审计时 HEAD 为 `5108218da`，且 `installer/InstallEngine.cs` 有未提交修改。安装器证据按当前工作树行号给出，并注明与报告基线的差异；这些未提交修改不改变报告基线处的结论。  
审计限制：最多读 25 个文件；未运行完整 pytest、Windows 安装器与真实双端 E2E；未修改代码、设计或其它文档。

## 结论

**REJECT。**

共确认 **5 个 P0**、**9 个 P1**。P0 集中在四件事：树身份（`tree_fp`）与设计 2.5 冲突、卸载会删除所有版本树和 assets、报告宣称的唯一删除命令不存在、以及 §24 的容量数字没有 Operon 文档来源。§20 的“2.5 安装器”还有多处把设计目标写成已实现。

报告不是“全部细节都可复核”：算子库主计数（1,073/108/43）和多数模块行数是对的，但安装器、树注册表、卸载、CLI、文档总量、测试证据和若干模块计数存在系统性偏差。建议按 P0 修复后重新审计，不能以当前版本作为 6.0.0 的验收基线。

## P0（阻断）

### P0-1 `tree_fp` 公式与设计 2.5 冲突，代码实现的是报告公式

**位置**：报告 §10.1（L269）；§20（L467 起）；`docs/design/sandbox-capsule.md` §7.4（L270-275）；`installer/InstallEngine.cs:1605-1610`（当前 worktree；报告基线 `96b7ce6e` 尚无 `TreeFingerprint`）。

**问题**：报告写：

```text
tree_fp = SHA256("tree-v1\n" + version + "\n" + payload_sha256 + "\n" + machine_id)
```

设计 2.5 明确写：

```text
tree_fp = "tf-" + sha256(machine_id + install_uuid)[:32]
```

并要求 `tree_fp` 存入树内 `installation.json` 和 `<fixed-root>/trees.json`；`install_uuid` 是每次树安装生成的，因此同一台机器、同一版本安装两次必须是两棵不同的树。报告公式不含 `install_uuid`、不含 `tf-` 前缀，且把 `version`/`payload_sha256` 纳入身份：同一版本同 payload 的两次安装会得到同一个 `tree_fp`，不同 payload 又会改变身份，和设计 2.5 的“每次安装一个稳定身份”相反。当前 worktree 的 `InstallEngine.TreeFingerprint`（L1605-1610）实现的正是报告公式；报告声明的基线 `96b7ce6e` 尚无该实现，但按当前树核对仍是代码与设计基线一起偏离。

**影响**：树目录、`trees.json`、回执、租约、升级/回滚都以 `tree_fp` 为主键；身份不唯一会使多树注册、回执归属和“同版本多树”场景不可靠。

**建议修复**：按设计 2.5 改为 `"tf-" + sha256(machine_id + install_uuid)[:32]`；安装时生成并持久化 `install_uuid`，把 `tree_fp` 写入树内 `installation.json` 和 `trees.json`；增加“同版本安装两次得到不同 `tree_fp`”与“重装后 `machine_id` 保留、`install_uuid` 变化”的契约测试。报告 §10.1/§20 同步改写。

### P0-2 卸载语义与代码、设计 2.5 均冲突：会删除所有版本树与 assets

**位置**：报告 §10.1（L275）、§20（L485-486）；`installer/InstallEngine.cs:849-850`（逐版本 `CleanVersion`）、`:871`（`RemoveRootExceptWorkspace`）、`:966-985`（删除范围）；设计 2.5（L486-499）。

**问题**：报告称“卸载只针对被调用的树：停该树的进程/租约、迁移共享数据、删该树目录与注册项；其它树、`data/`、`assets/`、`workspace/` 保留”。实际 `InstallEngine.Uninstall` 读取 `receipt.Versions` 后对**每个版本**调用 `CleanVersion`，然后 `RemoveRootExceptWorkspace(root)` 删除 `versions/`、`assets/`、`pool/`、`trees.json`、`run/`、`current`，只保留 `workspace/`、`environments/`、`data/`。设计 2.5 的卸载契约是保留 `versions/*`、`data/`、`assets/`、`workspace/`，只有 `tree forget --delete` 才删除树。

**影响**：多树固定根上卸载一棵树会连带删除其它版本树和共享 assets，属于数据破坏；报告却把它描述成安全的“只删当前树”。

**建议修复**：卸载只移除被调用树的注册、服务、`current`（仅当它指向该树）和该树自己的目录；保留 `versions/*`、`assets/`、`data/`、`workspace/`。删除整棵树只能走 `tree forget --delete`，并加“两棵树，卸载一棵，另一棵仍可运行且 assets 仍在”的集成测试。

### P0-3 `tree forget --delete` 在 CLI 中不存在

**位置**：报告 §10.1（L275）、§20（L486 附近）；设计 2.5 §14（L776）；`operon/cli.py` 子命令解析器；`operon/tree_registry.py` L85。

**问题**：报告把 `tree forget --delete` 称为“唯一删除路径”。实际 `operon/cli.py` 的解析器有 32 个子命令（help、serve、service、migrate、bootstrap、registry、sessions、context、operators、workflow、environment、resources、engine、pool、script、graph、events、run、jobs、artifacts、browse、canvas、capabilities、library、mcp、plugin、routes、schema、servers、storage、viewers、plan），没有 `tree`。`operon/tree_registry.py` 只有 Python 方法 `forget()`，没有 CLI 适配。

**影响**：用户按报告执行会直接失败；退役树没有文档承诺的删除入口，而普通卸载又会删除所有版本树（见 P0-2），组合起来是“删不掉单棵树，却能误删全部”。

**建议修复**：实现 `operon tree list/status/forget --delete`（含 `--force`、租约检查、审计记录），或删除该承诺并修改设计/报告；增加 CLI 契约测试与“有活动租约时拒绝删除”的负例。

### P0-4 §24 的“4.7 万/1 亿/5000 万级池”没有 Operon 文档来源

**位置**：报告 §24（L530）。

**问题**：原文称“设计文档声称 4.7 万与 1 亿规模账户可运行（5000 万级池），这是文档口径；本报告未重新压测，标为未验证。”但 `docs/` 下没有任何 4.7 万、1 亿或 5000 万级池的表述；`docs/design/sandbox-capsule.md` 讨论的是树、池准入、租约与容量字段，不是证券账户规模。把外部账户规模写成 Operon 设计文档的容量结论，属于无来源断言，且“未验证”不能抵消“设计文档声称”这一归属错误。

**影响**：这是报告唯一的容量结论，会误导容量规划与验收；也说明作者在无法复核的数字上使用了“设计文档”作为权威来源。

**建议修复**：删除该句；如确需容量结论，改为可复核的实测：固定根/池的并发树数、单树并发作业数、队列深度、磁盘/内存上限、压测命令与原始输出。外部业务规模只能标注为“与本报告无关的背景”，不能写成设计口径。

### P0-5 §20 的“2.5 安装器”多处把设计目标写成已实现

**位置**：报告 §20（L467-486）、§10.1（L260-290）；`installer/InstallEngine.cs:106`（`installation.json` 路径）、`:521`（版本目录命名）、`:607`（`RegisterTree`）、`:849-850`/`:871`/`:966-985`（卸载）、`:1605-1610`（`TreeFingerprint`）、`:1627-1650`（`RegisterTree` 字段）；`installer/` 目录清单。

**问题**：按报告声明的基线 `96b7ce6e`，以下 2.5 路径大多尚未实现；当前 worktree 有未提交的部分实现（`TreeFingerprint`/`RegisterTree`/版本目录命名），但核对后仍与设计不符。具体如下：

1. 入口写成 `installer/OperonSetup.cs`；该文件不存在，实际是 `installer/InstallEngine.cs`（以及 `Program.cs`/`OperonSetup.csproj`）。
2. 称“写 `installation.json`”在 `versions/<version>-<tree_fp>/`；实际写在 `data/installation.json`（`ReceiptPath`，`installer/InstallEngine.cs:106`），树内没有该文件。
3. 称升级成功时“旧树标 `retired`”；`RegisterTree` 只把新树写成 `state: active`，没有把旧树改成 `retired`，`trees.json` 里旧条目仍是 `active`。
4. 称写 `run/<tree_fp>.json`；安装器没有该写入路径，`grep run` 只命中注释/日志，未见端点文件。
5. 称“注册树内 `Operon_Uninstall.exe`”；实际卸载器写在固定根 `Path.Combine(root, "Operon_Uninstall.exe")`。
6. `RegisterTree` 的 `tree_fp` 来自目录名 `Path.GetFileName(relative).Split('-')[^1]`（L1652），不是从树内 `installation.json` 读取；这与“安装时写入、注册时读取”的 2.5 流程不一致。

**影响**：§20 被当作 6.0.0 安装器的现状说明，但实际是部分实现 + 设计目标；读者无法据此复现安装、升级或卸载行为。

**建议修复**：先决定 §20 是“现状”还是“目标”。若现状，按代码重写并明确“未实现项”；若目标，移到设计/路线图并标注未实现。补 `installation.json` 位置、`retired` 状态、`run` 端点、树内/根卸载器、`tree_fp` 注册来源的集成测试后再宣称 2.5。

## P1（重大）

### P1-1 报告头写协议基线 2.4，正文与门禁是 2.5

**位置**：报告 L3；§10.1/§29；`docs/design/protocols/PROTOCOL-STATUS.md`；`scripts/check_protocol_status.py` 输出。

**问题**：L3 写“协议基线 `c65d223e...`（2.4 冻结/批准）”，但 §10.1 和 §29 以 2.5 为基线，门禁输出也是 `protocols consistent: 2.5 (5 frozen)`。`PROTOCOL-STATUS.md` 还残留“this file pins the 2.4 row”的 gate 说明。读者无法判断报告到底审的是 2.4 还是 2.5。

**建议修复**：头改为 2.5，列明 approval commit 与 design commit；把 2.4 标为已 superseded；清掉 `PROTOCOL-STATUS.md` 的 2.4 gate 文案。

### P1-2 `APPROVAL-2.5.json` 只记录 D15，报告却称 D15/D19/D20 决策

**位置**：报告 §29（L594）；`docs/design/protocols/APPROVAL-2.5.json`。

**问题**：报告称审批记录“保存 D15/D19/D20 决策”。实际 JSON 的 `decisions` 只有 D15；`approval_ref` 文本提到 owner approved D19/D20，但没有对应 decision 条目、时间或签名材料。可以认为 D19/D20 被引用，不能认为已被该审批文件正式记录。

**建议修复**：在 `decisions` 中补 D19/D20 的 decision id、owner、时间、scope；或把报告改成“D15 已记录，D19/D20 见 approval_ref 说明，尚无独立 decision”。

### P1-3 §1/§7 的 192 个 JSON 与“每路由四文件”不成立

**位置**：报告 §1（L25）、§7（L183）。

**问题**：

- `192` 不是 `route.json/task.yaml/parameters.json` 三类之和。实测：79 个 `route.json` + 74 个 `parameters.json` + 39 个 `meta.json` = 192；`task.yaml` 是 YAML，共 79 个，不应计入 JSON。
- “每个目录四个文件”不成立：79 个路由目录中 `parameters.json` 只有 74 个、`README.md` 只有 55 个；`meta.json` 39 个。至少 5 个路由缺参数文件、24 个缺 README。

**影响**：算子库“模板完整性”被高估；按报告无法判断哪些路由不可直接运行。

**建议修复**：改写为 `79 route.json + 74 parameters.json + 39 meta.json + 79 task.yaml`；列出缺参数/README 的路由，或说明它们是合法变体。

### P1-4 CLI 子命令数 27/30/32 三重矛盾

**位置**：报告 §19（L457）、§30（L637）；`operon/cli.py` 解析器。

**问题**：报告两处写“27 个子命令”，但 §19 的列表实际有 30 项（help/guide 合并计一项）；解析器实际 32 个（含 `bootstrap`、`plan`，列表未列）。§30 又重复 27。无论按列表还是按解析器，27 都不成立。

**建议修复**：以解析器为准写 32，列全 `bootstrap`/`plan`；如 help/guide 算一个命令，明确说明。加一个从 parser 生成命令清单的测试，避免文档漂移。

### P1-5 代码规模/模块数多处错误，cluster 执行器层被漏掉

**位置**：报告 §11（L304）、§12（L322）、§13（L342）、§17（L435）、§30（L634/L639）。

**问题**：

| 对象 | 报告 | 实测 | 说明 |
| --- | --- | --- | --- |
| `desktop/` C# | §11 13 个“C# 文件”；§30 23 个 | 10 个 `.cs` | 13 个条目中 3 个是 `.csproj`/`.manifest`/`.json`，不是 C# |
| `src/web/` | §13 33 个模块、约 13,000 行；§30 63 个 | 32 个 `.py`、11,832 行 | 32 与 33/63 均不符 |
| `operon/cluster/` | §17 16 个模块、3,117 行 | 顶层 13 个 `.py`/3,117 行；含 `executors/` 共 17 个/3,629 行 | 3,117 只覆盖顶层，漏掉 `executors/*` 4 个文件/512 行；模块数 16 也不对 |
| `frontend/src` | §12 116 个 `.ts/.tsx` | 117 个 | 少 1 |
| 内置环境 | §1/§30 20 个 | 21 个 JSON | 少 1 |

**影响**：§30 自称“实测”，但多处与 §11/§13/§17 自相矛盾；cluster 的 Slurm/SSH pool/allocation worker 执行器层被行数统计排除，属于远端/集群章节的实质遗漏。

**建议修复**：用统一口径重算（顶层源文件 vs 含子包；C# 只算 `.cs`；环境只算 `environments/*.json`），在 §30 标注口径；把 `executors/` 纳入 cluster 清单和行数。

### P1-6 文档总量与 verification 数量错误，且引用了不存在的 architecture 目录

**位置**：报告 §31（L643-644）、§28 模块索引。

**问题**：报告写 `docs/` 1,488 个 md、`docs/verification/` 16 个；实测 1,374 个和 18 个。`docs/design/` 53、`docs/operators/` 1,064、`docs/ops-sop/` 52、`docs/releases/` 32、`docs/frontend/` 9 是对的。另外 §28 模块索引引用 `docs/design/architecture/`，该目录不存在。

**影响**：文档体系“1,488 篇”的总量被高估 114 篇；verification 少算 2 篇；architecture 路径无法打开，证据链断裂。

**建议修复**：重算并写明统计口径（是否含 `docs/coverage/`、是否排除生成物）；删除不存在的 `docs/design/architecture/` 或补该目录；`HANDOVER-2026-12-10.md` 实际在 `docs/coverage/`，清单中应给准确路径。

### P1-7 “129 passed / 9 个测试文件”不可复核，且与 §31 的 6 文件命令矛盾

**位置**：报告 §25（L536）、§31 证据表（L650-657）。

**问题**：§25 称“最近一次定向套件 129 passed（9 个测试文件）”，但 §31 给出的命令只列 6 个文件：`test_assets_*.py`、`test_capsule_*.py`、`test_receipt_chain.py`、`test_scheduling.py`、`test_tree_registry.py`、`test_pool_runtime.py`。仓库 `tests/` 下实际有 1,070 个 `test_*.py`、5,752 个 `def test_`；129/9 既没有 9 文件清单，也没有 junit/终端原始输出。§31 的“安装器 106 PASS”“安装冒烟 200/6.0.0”同样没有日志或时间戳。

**影响**：读者无法判断“单元/契约层”到底跑了什么；把定向子集写成测试证据，会高估测试覆盖。

**建议修复**：给出 9 个文件的完整路径、命令、commit、日期和原始输出；或改成“6 文件定向冒烟，129 例通过”。安装器 106/冒烟 200 附日志；E2E 仍标 `not_run`（报告已诚实标注，保留）。

### P1-8 `trees.json` 被写成含端口/capabilities/headroom，实际注册表没有这些字段

**位置**：报告 §10.1（树注册表段落）；`installer/InstallEngine.cs:1627-1650`（当前 worktree 的 `RegisterTree`）；设计 2.5 §7.4/池准入。

**问题**：报告称 `trees.json` 记录 `tree_fp`、版本、payload、状态、端口、capabilities、headroom。实际 `RegisterTree` 只写 `tree_fp`、`version`、`payload`、`app_root`、`state`、`installed_at` 六个字段；没有端口、capabilities、headroom。设计 2.5 把 headroom/capabilities 作为池查询/准入时的数据，不是固定根注册表的持久字段。

**影响**：读者会以为安装器已持久化容量/能力信息，从而误判调度与代理选择的数据来源。

**建议修复**：按实际 schema 改写；明确 headroom/capabilities 由池服务查询，不写入 `trees.json`；如确需持久化，先改设计和迁移。

### P1-9 §28 的复核命令不能复现报告数字

**位置**：报告 §28（L565-575）。

**问题**：

- `ls frontend/src/*.tsx frontend/src/*.ts | wc -l` 只匹配 `frontend/src/` 顶层，无法得到 116/117 的全树计数；实际全树是 117。
- `python3 -m pytest tests/test_*.py -q` 会收集 1,070 个测试文件，不是 §25 的 129/9 定向套件。
- 模块索引里的 `docs/design/architecture/` 不存在。
- `grep -c '@app\.'` 与 `grep -c '@server.tool'` 分别得到 124/151，这两条是对的；但不能支撑“全部数字都实测”的方法声明。

**影响**：§28 是报告的可复核性承诺，但关键命令不可复现；读者按命令跑会得到不同结果。

**建议修复**：改用 `find frontend/src -type f \( -name '*.ts' -o -name '*.tsx' \) | wc -l`；定向 pytest 明确列 6/9 个文件；删除或补齐 architecture 目录；给每条数字附命令与输出。

## 重大遗漏

1. **安装器现状**：§20 没有描述 `InstallEngine` 的真实状态（`data/installation.json`、无 `retired`、无 `run` 端点、根卸载器、目录名取 `tree_fp`），而是把 2.5 目标写成现状。见 P0-5。
2. **集群执行器层**：`operon/cluster/executors/` 的 `slurm.py`、`ssh_pool.py`、`allocation_worker.py` 共 4 文件/512 行未进入 §17 的模块数和行数；§17 的 3,117 行只覆盖顶层 13 文件。见 P1-5。
3. **文档体系**：总量少算 114 篇、verification 少算 2 篇；`docs/design/architecture/` 被引用但不存在；`HANDOVER` 实际在 `docs/coverage/` 而非 design 目录。见 P1-6。
4. **路由完整性**：5 个路由缺 `parameters.json`、24 个缺 `README.md`，报告却称“每个目录四个文件”。见 P1-3。
5. **测试证据**：129/9 与 §31 的 6 文件命令矛盾；1,070 个测试文件/5,752 个 test 函数没有被代表性抽样说明；安装器 106/冒烟 200 无原始日志。见 P1-7。
6. **应用模块清单**：`src/web` 32 个模块被写成 33/63；桌面 10 个 C# 被写成 13/23；环境 21 个被写成 20；这些不是单纯四舍五入，而是清单口径没有统一。见 P1-5。

## 已核对通过的部分

以下数字/描述与审计基线及当前 checkout 一致（安装器除外，见 P0-5），审计中未发现 P0/P1：

- 算子索引 1,073 个算子、108 个 Reader、43 个分类；分类计数与报告一致（Statistics 277、ML 255、Omics 93、Structure 60、Genome 54、Sequence 43、QC 25、Epigenomics 24、Proteomics 19、Data 17、Pop genetics 17、数据整理 16、Phylogenetics 16、Metagenomics 15、analysis 13、other 28 = 264）。
- 1,079 个 step Markdown、1,079 个 parameter JSON、1,238 个 step `.py`；Reader 111 个 md、120 个 py；79 个路由目录；7 个随包算子包。
- `operon/` 237 个 Python 文件/57,899 行；`operon/remote/` 11 个/4,561 行；`operon/engine/` 24 个/8,496 行；`operon/control_api.py` 124 个 `@app.` 路由装饰器；MCP 151 个 `@server.tool`；前端 46 个测试文件。
- `docs/design/` 53 个 md；`docs/operators/` 1,064；`docs/ops-sop/` 52；`docs/releases/` 32；`docs/frontend/` 9。
- `check_protocol_status.py`：PASS 2.5（五协议哈希一致，approval commit `a91b81f6fa29`，design commit `4a89add84390`）；`check_version_consistency.py --strict`：6.0.0 / 2.5 PASS。
- ACF 示例的 `acf.py`/`acf.AcfStep.md`/`acf.AcfStep.parameters.json` 文件形态、`Form`/`StepError` 导入、参数三件套与文档章节描述基本一致；AB1 Reader 的 `info["sequence"]` 契约存在；isolated worker 的 `\x1eOperon:<dir>\x1f` 标记、`request.json` 与 `read/read_to_disk/probe/estimate/run` 操作在 `library/runtime/isolated_worker.py` 中可找到。
- §10.1 的池准入、`env_score` 查询时计算、`compute_score = min(headroom)`、选择顺序 `env_score > compute_score > recent success`、回执行字段与 owner 校验方向，整体与设计 2.5 一致；问题集中在树身份、卸载和注册表字段，而不是整个 §10.1 都错。

## 复核命令（关键项）

```bash
# 算子/Reader/分类
python3 - <<'EOF'
import json
o=json.load(open('library/seed/operator_index.json'))
r=json.load(open('library/seed/reader_index.json'))
print(len(o), len(r), len({x['category'] for x in o}))
EOF

# 路由文件完整性
for f in route.json task.yaml parameters.json README.md meta.json; do
  printf "%s " "$f"; find library/seed/routes -name "$f" | wc -l
done

# 代码规模
wc -l src/web/*.py | tail -1
find desktop -maxdepth 1 -name '*.cs' | wc -l
find operon/cluster -name '*.py' | wc -l
wc -l operon/cluster/*.py | tail -1
wc -l operon/cluster/executors/*.py | tail -1
ls library/seed/environments/*.json | wc -l

# 文档
find docs -name '*.md' | wc -l
find docs/design -name '*.md' | wc -l
find docs/verification -name '*.md' | wc -l

# 测试体量
find tests -name 'test_*.py' | wc -l
grep -R '^def test_' tests --include='test_*.py' | wc -l

# 协议/版本门禁
python3 scripts/check_protocol_status.py
python3 scripts/check_version_consistency.py --strict
```

安装器关键证据：

```bash
grep -n "TreeFingerprint\|RegisterTree\|InstallationJsonPath\|Operon_Uninstall\|RemoveRootExceptWorkspace\|receipt.Versions" installer/InstallEngine.cs
grep -n "tree_fp = \"tf-\"" docs/design/sandbox-capsule.md
grep -n "def forget" operon/tree_registry.py
```

## 建议的修复顺序

1. **先修 P0-1/P0-2/P0-3**：树身份、单树卸载、`tree forget` CLI。这三项决定多树模型是否成立，必须先有契约测试再改报告。
2. **再修 P0-5/P1-8**：安装器现状与 `trees.json` schema；要么实现 2.5，要么把 §20 降级为“设计目标/部分实现”。
3. **删除 P0-4**：容量数字换成实测或删除，不再引用不存在的“设计文档口径”。
4. **统一计数口径**：以脚本生成 §1/§11/§12/§13/§17/§30/§31 的数字，避免同一对象在不同章节出现 10/13/23、32/33/63、13/16/17 这类三重值。
5. **补测试证据**：129/9 给出 9 文件清单与原始输出；安装器 106/冒烟 200 附日志；E2E 保持 `not_run` 直到驱动落地。
6. 修复后重新审计；在 P0 清零前不应把本报告作为 6.0.0 验收或后续工作提纲。

---

审计结论：**REJECT**。报告的大框架和多数算子库主计数可用，但安装器/多树模型/卸载/容量/测试证据存在阻断性事实错误，不能按“完整产品技术报告”发布。
