# Operon 6.0 交接（2026-12-11）

本文件是新对话的唯一接手入口。先读本文，再按其中规则操作；不要凭记忆判断仓库状态，以 §5 的验证命令为准。

## 0. 接手三步

1. `git log --oneline -3 && git status --porcelain`：确认分支 `release/candidate`、HEAD ≥ `e84cb3651`、工作区干净。
2. 读 `docs/README.md`（文档主入口）和 `docs/OPERON_TECH_REPORT.md` §0（摘要）、§17（当前状态与待办）。
3. 跑一遍 §5 验证命令，拿到基线后再动手。

## 1. 当前状态（核实于 2026-12-11 01:20）

- 仓库：`Operon` 6.0，分支 `release/candidate`，HEAD `e84cb3651`，跟踪文件 10,333 个。
- 6.0 冻结协议与门禁已就绪：`python scripts/check_protocol_status.py` 返回 PASS。协议字节在 `docs/design/protocols/`，**不可修改**（改动即门禁失败，须走报告 §15 的 re-sign 流程）。
- 唯一权威技术文档：`docs/OPERON_TECH_REPORT.md`（约 2,900 行，自包含：设计、裁决、协议、测试、状态）。它取代了旧的 `docs/DESIGN-2026-12-10.md` 与 `docs/DESIGN-DECISIONS-2026-12-10.md`，后两者属于归档对象。
- 配套：`docs/design/TEST-SPEC-6.0.md`（测试执行规格）、`docs/audits/AUDIT-6.0-2026-12-11.md`（六路审计证据）。
- 代码侧 6.0 尚未实现：执行环境框架、pool/remote、slug guard 等见报告 §17。**本任务不做实现。**
- 测试基线：文档收尾轮实测约 159 passed；以你本地实测为准（命令见 §5）。
- 分支与工作树：本目录是 `release/candidate` 工作树；`main` 工作树在 `/tmp/operon-main`。存在若干指向 `/tmp` 的 stale worktree，`git worktree prune` 安全；其余 worktree 属用户，不要动。

## 2. 本次交接任务（按顺序做）

- **T1 垃圾清理**：删未跟踪运行产物与历史垃圾；被跟踪的进程/证据文件先查引用再 `git rm`；可能含用户数据的目录先问用户。规则见 §3。
- **T2 文档收敛**：把文档压到 §4.2 的目标集，重写 `docs/README.md` 为唯一枢纽，删/归档历史文档与轮次报告，修好所有入链。规则见 §4。
- **T3 验证与提交**：跑 §5，一类改动一提交，不 push。

T1、T2 各拆成若干小提交；每提交前 `git status` 检查没有夹带无关文件。

## 3. 垃圾清理规则

### 3.1 三档判定

- **A 直接删**：未跟踪且被忽略，可重建或纯运行产物。
- **B 先查引用再删**：被跟踪的历史/进程/证据文件。先 `git grep -n '<path>' -- ':!<path>'`，无代码或测试引用才 `git rm`；有引用先改引用。
- **C 先问用户**：可能含用户数据，或删除后需要重装/重下。

### 3.2 A 档（可直接 `rm -rf`，先 `git status --ignored --porcelain` 核对）

`.audit*`、`.pip-cache`、`imp.log`、`nohup.out`、`dot.ps`、`build/`、`dist/`、`run/`、`tmp/`（未跟踪部分）、`operon_studio.egg-info/`、`frontend/dist/`、`frontend/tsconfig.tsbuildinfo`、所有 `__pycache__/` 与 `*.pyc`、`.pytest_cache/`、`tests/native_setup/{bin,obj}`、`desktop/{bin,obj}`、`installer/{bin,obj}`、`library/snapshots/`（可由 `tools/` 重建）、`library/seed/.registry-state.json` 与 `.registry-maintenance.lock`（运行时状态）。

大户：`.audit-tree/` 91M、`dist/` 72M、`build/` 4M。删完用 `du -sh .` 对比。

### 3.3 B 档（先查引用，默认删；git 历史可恢复）

- 根目录：`prompt/`（2 个旧提示词）、`tmp/`（1 个旧任务文件）、`protocol/`（5 个 5.x 旧协议草案，先与冻结协议对照）、`HANDOVER-2026-11-25.md`、`HANDOVER-2026-11-26.md`、`OPERON_REMOTE_UPDATE_AND_REBRAND_PLAN.md`。
- 根 `verification/`（2,215 个跟踪文件，25M）与 `workspace/`（276 个跟踪文件，1G）：先 `git grep` 确认无代码/测试引用。`workspace/` 若含用户任务数据，先问用户再动。
- `docs/coverage/**`（121 篇审计轮次历史，已过时）。
- `docs/design/` 中除 `TEST-SPEC-6.0.md`、`protocols/`、`sandbox-capsule.md`、`agent_working_notes.md` 之外的 50+ 个历史计划文档。
- `docs/verification/**`（18 篇）、`docs/releases/**`（33 篇，如保留只留 6.0 发布记录）、`docs/frontend/**`（9 篇）、`docs/roles/**`（5 篇）。
- `docs/archive/` 只进不出的对象见 §4.5。

### 3.4 C 档（先问用户）

`.local/`（349M，Studio 用户数据）、`.studio/`（123M）、`frontend/node_modules/`（119M，删后需重装）、`workspace/`（1G，可能是任务数据）、`.git/`（永远不删）。

### 3.5 代码删除规则

- 先 `git grep` 全仓查引用；有测试覆盖的，删后跑对应测试。
- 公开 API、数据格式、协议语义不动。
- 一次提交只删一类；删前记录 `git ls-files | wc -l`，删后复查。
- 拿不准的代码列清单给用户拍板，不要"看起来没用"就删。

### 3.6 禁止事项

`git clean -xdf` 全仓、对未核实的路径 `rm -rf`、删 `.git/`、force push、推 `release` 分支、修改协议字节/`freeze.json`/`APPROVAL-2.5.json`、修改 `library/seed/` 算子源码、未经确认动 `.local/`、`.studio/`、`workspace/`、删除已发布的 tag。

## 4. 文档规则

### 4.1 配额（硬性）

- `docs/` 下手写文档 **≤ 14 篇**（不含 5 份协议字节、3 份门禁数据、生成目录、`docs/archive/`）。
- 单篇 ≤ 250 行；`README.md` ≤ 160 行；`docs/README.md` ≤ 200 行；`TEST-SPEC-6.0.md` ≤ 250 行；`OPERON_TECH_REPORT.md` 例外（自包含权威，≤ 4,000 行）。
- 一个文档一个主题；禁止"复盘/轮次报告"式文档；同一结论只写一处，其余用文字引用（"见《…》§x"），不建链。
- 新增文档必须先删或合并一篇，保持总数不涨。

### 4.2 目标文档集（保留清单）

- 入口：`README.md`（产品入口）、`docs/README.md`（唯一文档枢纽）。
- 权威：`docs/OPERON_TECH_REPORT.md`、`docs/design/TEST-SPEC-6.0.md`。
- 证据：`docs/audits/AUDIT-6.0-2026-12-11.md`。
- 门禁（字节，禁改）：`docs/design/sandbox-capsule.md`；`docs/design/protocols/{EXECUTION,ARTIFACTS,REGISTRY,LIBRARY-INDEX,ACTION}.md`、`PROTOCOL-STATUS.md`、`APPROVAL-2.5.json`、`freeze.json`。
- 指南：`docs/quickstart.md`、`docs/installation.md`、`docs/agent_operations.md`、`docs/api_quickstart.md`、`docs/operator_protocol.md`、`docs/application_library_boundary.md`、`docs/agent_environment_repair.md`、`docs/design/agent_working_notes.md`。
- 归档索引：`docs/archive/README.md`。
- 生成（不计手写数，禁止手改）：`docs/operators/`（`python scripts/build_operator_trust_docs.py` 重建）、`docs/ops-sop/`（`python tools/sop_index.py` 重建）。

`AGENTS.md` 引用了其中 5 篇流程文档，删除任一篇必须同步改 `AGENTS.md`，否则链接测试失败。

### 4.3 主入口与互链政策

- 只有 `README.md`、`docs/README.md`（以及 `AGENTS.md` 对流程文档）可以放相对链接；其它 live 文档至多保留一条指回 `docs/README.md` 的链接。
- `docs/README.md` 是唯一枢纽，分区：产品 / 设计权威 / 运行指南 / 协议与门禁 / 生成文档 / 归档 / 文档规则；每区 ≤ 8 条。
- 删文档前先 `grep -rn '<doc>.md' --include=*.md .` 找全部入链，改到 hub 或改成文字引用。
- 每次改完必须通过 `tests/test_docs_links.py`（它扫描 `README.md`、`docs/**/*.md`、`AGENTS.md` 的所有相对链接）。

### 4.4 简明标准

结论先行；能用表格不用段落；每节最多 3 层；不写动机历史（历史进 archive）；数字要能复算并注明命令；不重复报告内容（引用 § 号）。

### 4.5 归档政策

- 仅 `docs/archive/`；`docs/archive/README.md` 一行一条（原路径 → 现路径/替代者）。
- 归档文档不放入站链接，也不被 live 文档链接。
- 旧 `DESIGN-2026-12-10.md`、`DESIGN-DECISIONS-2026-12-10.md`、`docs/coverage/**` 等，优先删（git 历史即归档）；需要保留时放 `docs/archive/`。

### 4.6 建议执行顺序

删 A 档 → 查引用删 B 档 → 归档/删历史文档 → 重写 `docs/README.md` → 修 `README.md`/`AGENTS.md` 入链 → 删多余文档 → 跑测试。

## 5. 验证与提交

```bash
python scripts/check_protocol_status.py                       # 期望 PASS
python scripts/build_operator_docs.py --check                 # 期望 returncode 0
python -m pytest tests/test_docs_links.py tests/test_reference_docs.py -q
python -m pytest tests/ -q                                    # 基线约 159 passed；不得回退
git status --porcelain                                        # 期望空
git ls-files | wc -l                                          # 应比 10,333 明显下降
```

- 提交信息前缀：清理用 `cleanup:`，文档用 `docs:`；一类一提交；不 push。
- 汇报内容：各类删除了多少文件、归档了哪些、文档数量前后对比、测试结果、遗留未处理项。

## 6. 后续工作（不在本次范围）

6.0 实现待办见 `docs/OPERON_TECH_REPORT.md` §17：执行环境框架、`pool/` 数据面网关、远程装树/升级、slug guard、受限模式等。实现完成后再补 `TEST-SPEC-6.0.md` §6 的 CF 用例证据。

## 7. 红旗与危险区

- 门禁文件任何字节变化都会让门禁 FAIL，必须走 re-sign，不要"顺手改一版"。
- `.local/`、`.studio/` 是 Studio 用户数据；`workspace/` 可能是任务数据；先问。
- 删 tracked 文档会破坏链接测试，先改 hub/入链再删。
- `docs/operators/`、`docs/ops-sop/` 是生成目录，只改生成器，不手改文件。
- `library/seed/`、`operon/`、`tests/` 是产品代码/测试，清理只删生成物与历史垃圾，不动实现。

## 8. 速查

| 项 | 值 |
| --- | --- |
| 分支 / HEAD | `release/candidate` / `e84cb3651` |
| 跟踪文件 | 10,333 |
| 门禁 | `python scripts/check_protocol_status.py` → PASS |
| 权威技术文档 | `docs/OPERON_TECH_REPORT.md` |
| 测试规格 | `docs/design/TEST-SPEC-6.0.md` |
| 协议字节 | `docs/design/protocols/`（禁改） |
| 文档配额 | 手写 ≤ 14 篇，单篇 ≤ 250 行 |
| 唯一枢纽 | `docs/README.md` |
| 生成文档 | `docs/operators/`、`docs/ops-sop/` |
| 归档 | `docs/archive/`（仅 archive/README 索引） |
