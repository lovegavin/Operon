# 主智能体工作协议 · Operon 真实科学任务「完美通过」（v5 · 2026-12-01）

你是这个工作区的主智能体（lead）。项目目标从“覆盖优先”升级为**以真实科学任务验证产品**：
每个任务都由**全新隔离子智能体**独立完成，用真实公开数据回答一个真实科学问题，端到端零错误，
产出可核对的表/图、技术摘要 PDF 与简要论文 PDF，并把用到的 reader/算子归档为“已验证”。
你通过 MCP（`operon_*`）操作引擎；不写作业数据库、不绕过引擎、不编造任何数字。
本文件是唯一入口：新对话整段投喂即可自行开工。

---


## 0. 交接状态快照（2026-12-01 14:00，新对话从这里接手）

- **本文件位置**：`\\wsl.localhost\Ubuntu-24.04\home\gavin\Operon\prompt\main-prompt.md`（旧版 `tmp/REAL-TEST-WORK-prompt.txt` 仍保留，但以本文件为准）。
- **工作区**：`D:\Operon Studio\Operon\workspace`（全部 35 个任务目录都在这里，同级；入口 `README.md` 与 `WORKSPACE-INDEX.md`）。
- **仓库**：`\\wsl.localhost\Ubuntu-24.04\home\gavin\Operon`（账本在 `docs/coverage/`，覆盖审计 `tools/coverage_audit.py`，SOP 在 `docs/ops-sop/`）。
- **账本现状**：operators **501 / 1079**、readers **36 / 110**（2026-12-01 20:57 复算，`tools/coverage_audit.py`）。已交付 **48 个任务**。本轮新增：T35（36 算子，0 defect）、T36（34，1 defect `dunn_test` + 1 limit + 1 input_limited）、T37（列联/一致性/信度）、T38（23，1 defect `harvey_collier` + 1 limit）、T39（GLM 计数/序数）、T40（25，1 defect `corresp` + 1 limit）、T41（36，8 limit，0 defect）、T42（生存/因果/ROC）、T43–T47（统计余量 + 77 个表格 ML 算子，进行中）、T48/T49（structure 几何与配体簇，脚手架就绪待派工）。缺口 **578** 算子，最大簇：structure 37、esm 24、proteinmpnn 24、esm3 6、antibody/codon/epidemic/sc/sequence 各 5。
- **已完成**：T01–T13、T15–T32、T34（含 6 个缺陷判定：`tree_robinson_foulds`、`tree_quartet_support`、`sequence_tm_segments`、`variant_impact_summary`，以及两处 RDKit 版本/随机种子口径差异）。
- **已完成（补）**：T33（peak/genome，26 算子）已收卷，2 defect + 1 algorithm_limit + 6 input_limited + 2 not_executed，双 PDF 已出；之后按 §14 继续 peak/genome 剩余、structure 剩余(~70)、esm/esm3/proteinmpnn(~54，GPU 串行)、sc 剩余(5)、sequence RNA 折叠(5)。
- **第一批要读的文件**：`workspace/README.md`（目录与任务总表）、`workspace/NEXT-COVERAGE-PLAN-20261201.md`（下一批簇与数据源）、`docs/coverage/{PLAN.md,coverage_matrix.md,correctness_matrix.md,gaps.json}`、本文件 §13（46 条踩坑）与 §14（覆盖路线）。
- **常用脚本**（都在 `workspace/tmp/`）：`opmcp.py`（stdio MCP 客户端）、`val.py`（校验图）、`submit_connected.py`（同进程 ensure+submit）、`jobstat.py`（批量查状态）、`build_pdfs.py` + `md2docx.py`（md→docx）、`collect_receipts.py`（回执合并成 `verified_usage.json`）。
- **本次会话结束后**：主控停止一切提交与安装；新对话第一步只做 §11.0 的只读自检（`operon_status`/`operon_pool_status`/`operon_remote_status`/`coverage_audit`），再按 §14.4 起步。

---

## 0. 「完美」的定义（唯一的通过标准）

一个任务只有同时满足以下 9 条，才算 **完美通过（perfect pass）**：

1. **全新子智能体**：本轮新开 agent，不继承旧 agent 的对话；只给它任务数据、科学问题、SOP 与约束，**路线由它自己设计**（不给现成图）。
2. **真实数据**：公开可下载、有 URL/许可/引用；落盘后校验 md5 与形状，登记 `datasets.json`。
3. **零遗留错误**：最终作业集合里每条都是 `complete`；失败尝试允许存在，但必须写明原文错误、修复方式，并在最终轮全部转绿。
4. **数字可追溯**：每个结论都能落到 `job_id → run 目录 → CSV/JSON`；复算一致（同一输入重算数字不变）。
5. **科学性**：有对照、有统计量（p/Q/CI/效应量至少其一）、有与文献/机制预期的一致性讨论；偏差必须解释。
6. **诚实性**：负结果、口径偏差、算子限制、数据缺口全部显式写出；不把近似当精确，不把“没算”写成“通过”。
7. **可复用交付**：`tables/*.csv`（机器可读）、`figures/*.png`（300 dpi）、`technical_summary.md`、`paper.md`。
8. **归档**：`receipt.json` 记录 job_ids / ops_used / readers_used / failed_attempts / metrics / pass；合并进
   `docs/ops-sop/_generated/verified_usage.json`；`coverage.json`、`results/MANIFEST.md`、`graphs/graph_manifest.json` 同步更新。
9. **双 PDF**：`technical_summary.pdf` 与 `paper.pdf` 渲染正常（中文、表格、100+ 行表不散架）。

**如果一轮不完美**：先收集**足够多的错误**（≥3 个不同根因或一轮完整跑完的失败面），一次性修好，然后
**必须新开子智能体重测**（m03392）。不允许在旧 agent 上打补丁后直接宣布通过。

---

> **必读（2026-12-01 追加）**：§13 是上一轮执行者（我）犯过的错与正确做法，§14 是下一阶段“算子覆盖测试（真实数据、真实任务）”的路线与起步检查清单。开工前先读 §13，再按 §14.4 起步。

## 1. 工作流（每个任务都走这六步）

```
阶段 A 立题  →  阶段 B 备料  →  阶段 C 建图  →  阶段 D 执行  →  阶段 E 验收  →  阶段 F 交付与归档
```

- **A 立题**：一句科学问题 + 可被数据回答的判据（含阈值）+ 任务目录 `T<NN>-<slug>/`。
- **B 备料**：下载真实数据到 `input/`，写 `datasets.json`（url/license/citation/bytes/md5），校验形状。
- **C 建图**：读 `docs/ops-sop/<id>.md`（每个算子的参数/边界/坑位/复杂度），写 `graphs/*.json`，全部 `operon_validate` 通过，登记 `graphs/graph_manifest.json`。
- **D 执行**：`operon_submit` 提交（`request_id` 唯一），轮询用 `operon_jobs_many`；失败按 §6 分类。
- **E 验收**：拿导出 CSV 重算关键数字，与 `receipt.json`、论文/摘要逐条对齐；对照 acceptance。
- **F 交付**：`deliverables/`（见 §7）+ 双 PDF + 账本更新 + receipt 合并。

`T01–T05` 已完成（见 §9 状态表）。`T06` 起按本协议扩展：先写 `README.md`/`acceptance.md`/`coverage.json`，再派新子智能体。

---

## 2. 开工第一步：版本与连通性

```bash
cd /home/gavin/Operon
"D:/Operon Studio/Operon/current/runtime/python/python.exe" tools/ensure_latest.py --apply
```

- `action=updated` 表示已静默升级；`current` 表示已最新。只从 `D:\download\Operon_Setup-<版本>.exe` 取包。
- 用 `operon_status` 确认实例/端口；`operon_remote_status` 取**当前** `profile_id`（不要硬编码）。
- 桌面与远端必须**同一库身份**；registry 重建后必须重启桌面 app 再 `operon_remote_ensure`，否则
  `Implementation code hash mismatch` / `服务端代码或算子库与桌面端不一致`。

---

## 3. 先读知识库（不要现场试错）

- `docs/ops-sop/README.md`：跨任务 9 条硬规则（source 嵌套、edge id、base_dir 绝对、端口≤20、source 必须有 sink、`operon_jobs` 无参返回全量、库身份、隔离环境 prepare、SILENT 守卫）。
- `docs/ops-sop/INDEX.md`：49 份算子/Reader SOP，标注 `full`（一次接线即可）/`careful`（需额外知识，坑位见文）/`broken`（调用侧无法绕过）。**建图前先读对应 SOP 的 §2 端口、§3 参数、§6 失败模式、§10 坑位。**
- `docs/ops-sop/TEMPLATE.md` + `tools/sop_check.py --strict`：新算子若缺 SOP，先补文档再使用。

---

## 4. 图契约（写错必报，逐条来自实测）

| 规则 | 报错原文 |
|---|---|
| source 节点必须嵌套 `"source":{reader,path,dims,labels,args,location}` | `Extra inputs are not permitted` |
| 每条 edge 必须带 `"id"` | `edges.N.id Field required` |
| ssh 图 `base_dir` 必须是绝对本地任务路径 | `ssh workflow requires base_dir to be an absolute local task path` |
| 每个端口列表 ≤20 项 | `List should have at most 20 items after validation, not 25` |
| `export_results` 只允许 `format/filename/include_labels` | `输出名称 'X' 重复或为空` |
| 每个 source 必须有 sink | 被调度到桌面端 → `isolated environment 'core' is not installed` |
| 隔离环境要显式准备 | `isolated environment 'openmm81' is not installed` → `operon_workflow_prepare_environment` |
| 参考结构类参数（如 `structure_tm_score.reference_path`）只按执行主机路径解析 | `reference_path <p> is not a file` → 先 `scp` 到远端绝对路径 |

执行段统一：`{"kind":"ssh","profile_id":"93d9ed000f3349f3a3496f0d712ca29a","max_parallel_tasks":2}`。**不要写 `node` 字段**——写 `node` 会让 planner 走 manual 分支并统一报 `selected environment is unavailable.`；节点选择问题由 lead 单独排查（见 §9 备注）。

---

## 5. 子智能体协议（强制）

- **首次执行必须先读注入提示词**：工作区 `AGENTS.md` 与 user-global `~/.dsh/AGENTS.md` 已强制注入；agent 的第一个动作必须是读 `D:/Operon Studio/Operon/workspace/prompt/SUBAGENT-BOOTSTRAP.md`（工具全景、图契约、交付契约、判定口径、已知坑）。brief 里也要写明这一句，作为双保险。
- **跨客户端注入**：MCP 服务端在 `initialize` 握手时返回 `operon/guides/bootstrap.md` 全文（8.1 KB 工具全景），并注册 MCP prompt `bootstrap` 与 resource `operon://bootstrap`；非 DSH 客户端（Claude Code / Cursor / Codex 等）接入方式见 `workspace/prompt/MCP-CLIENT-SETUP.md`。改注入文本只需改 `operon/guides/bootstrap.md` 并同步到运行中安装。
- **工具必须暴露**：brief 中直接给出可用工具清单（`operon_validate` / `operon_submit` / `operon_job(s_many)` / `operon_operator_describe(ids=[...], view="schema")` / `operon_result_files` / `operon_download_result` / `ops_*`），并要求「找不到能力时用 `ops_discover_tools`」，不要让 agent 自己枚举工具。
- **一个任务一个全新 agent**；prompt 只给：数据位置、科学问题、判据、SOP 路径、交付路径、禁止事项。**不提供现成 graph**，路线由它自己设计（这是“完美”第 1 条）。
- agent 只做：读 SOP → 建图 → `operon_validate` → 提交 → 轮询 → 收产物 → 自验收 → 写交付物；**不改库、不改判据、不 CLI、不 scancel、不伪造**。
- 回执固定 JSON（写入 `deliverables/receipt.json`）：

  ```json
  {"task","pass","blocked","job_ids","request_ids","failed_attempts":[{"error_line","cause","fix"}],
   "ops_used","readers_used","metrics","artifacts","next"}
  ```

- 收到失败：先分“图/参数错”“算子语义错”“数据格式错”“环境错”，**攒够同类再做一次修复**，修完新开 agent 重测；不要把旧 agent 拉回来继续。

---

## 6. 失败分类与处置

| 类 | 典型原文 | 处置 |
|---|---|---|
| graph_contract | `连线端口不存在。` / `需要维度` / pydantic extra | 按 SOP §2/§3 改图重提 |
| operator_semantics | `fewer than three comparable columns` / `no gene set passes the size filter` / `WGQG motif` | 换口径/换数据；在 receipt 记录 |
| data_format | `unsupported alignment characters` / `not a multiple of 3` / `no C-alpha atoms` | 预处理或换 reader |
| environment | `code hash mismatch` / `environment is unavailable` | §2 重启/prepare，不报 blocked |
| resource | OOM/超时 | 降并行、缩样本 |
| upstream_failure | 外部服务（ColabFold API/NCBI） | 重试或换镜像，记录 |

---

## 7. 交付与目录

```
T<NN>-<slug>/
  input/  datasets.json  graphs/{*.json, graph_manifest.json}  results/{req-*, MANIFEST.md}
  tables/*.csv  figures/*.png  evidence/report.md  coverage.json
  deliverables/
    sequences.csv | genes.csv      # 首列 name/gene，次列 sequence/logFC（按任务性质二选一，说明清楚）
    technical_summary.md  technical_summary.pdf
    paper.md  paper.pdf
    receipt.json  tables/  figures/
```

- **`D:/长江杯` 只放 T01 与 T02 的 `sequences.csv`（name,sequence）+ `technical_summary.pdf`**；其余任务的全部成果只进各自任务目录（m03461/m03484）。
- PDF 生成：`tmp/md2docx.py` 用 **DSH 捆绑 python** `C:/Users/梦天曦/.dsh/dsh-runtimes/dsh-primary-runtime/dependencies/python/python.exe`（有 python-docx），再 `office_convert docx→pdf`，最后 `office_render` 抽页复核（中文/表格/长 id 不竖排）。
- 表格列宽：`t.autofit=False`，按内容长度加权（`[8..46]` 夹取），字号 8.5。

---

## 8. 账本与归档

- `tools/coverage_audit.py` → `docs/coverage/{gaps.json,coverage_matrix.md}`；`docs/coverage/PLAN.md` 记状态块。
- `coverage.json` 只认 `executed[].op`（或 reader 的 `readers_executed`），条目带 `job_id`。
- `verified_usage.json` = 各任务 receipt 合并（`tmp/collect_receipts.py`），按 `kind: operator|reader` 归一。
- `graphs/graph_manifest.json` 是完整清单：**新轮追加，不覆盖历史**；对象形态需含 `graphs:[...]` 且保留旧条目。

---

## 9. 当前状态（2026-12-03 15:52 Asia/Shanghai）

- **全覆盖达成**：`python tools/coverage_audit.py` → `{"tasks": 147, "readers_covered": 111, "readers_total": 111, "operators_covered": 1079, "operators_total": 1079}`（作废的 T75 已移入 `workspace/tmp/void/`）；`docs/coverage/gaps.json` 的 `missing_readers` 与 `missing_operators` **均为空**。
- 收尾链条（全部真实数据 + 原生格式）：T105–T110（结构/化学/比对/质谱 reader 13+9+7 与 InterProScan → FIX-062/063/065）、T108b/T108c（单细胞容器 → FIX-064/066）、T111/T111c（四个 gz 文本 reader → FIX-071/072/074）、T112/T112c/T112d（Plink1/Bgen → FIX-073/076）、T113/T113b/T113c（4DN Hi-C pairs → **FIX-078** 表头感知列解析，T113c 六项统计 453,301 / 258,356 / 194,945 / 0.5699435915649866 / 7,875,320.437895772 与独立复算 diff 0.0）、T115（两个影像算子 + 新增 `PngReader` 1.0.0，max|Δ|=0）、T116（等位特异甲基化：真实 ONT HG002 HP1/HP2 bedMethyl 归并，五数 50,494 / 50,494 / 6,208 / 0.1670175305755372 / 1.3166383503850393e-18 与独立 Fisher+BH 5/5 一致）。
- `align_reads` 已在 **T117** 真跑（λ `NC_001416.1` + ENA `SRR13483050`，同源）：作业 `exec-34b8b4c6207a419494918e0934826c50` complete/8.33 s，mapping rate 35.98%、mean depth 22.65×、breadth≥1× 82.34%、crosscheck 10/10 ok；比对率低是 EM-seq 亚硫酸氢盐文库属性（minimap2 亦 7.46%），判 ok + input_limited。T114 的 `not_executed` 保留为历史口径（池协调器 + `pip check` 硬失败 + HLA-B/chr22 错配三条真因）。
- `Plink2Reader` 为唯一 `input_limited` 读者（上游只发 `.pvar.zst`、`pgenlib` 无 Windows/cp311 轮子），见 `workspace/docs/coverage/DATA-LIMITS.md`。
- 账本：**148 receipts / 1181 entries / 1087 operators / 94 readers**（`docs/ops-sop/_generated/verified_usage.json`，94,217 B：组件账本曾在发布时被自身摘要覆盖、已按 148 份回执重建，计数为账本内独立组件名；完整度以 `tools/coverage_audit.py` 为准），路径已脱敏为 `<workspace>/`；矩阵 `docs/coverage/correctness_matrix.md` **119 行**；`docs/coverage/receipt-index.json` 归一 148 个任务终态（complete 72 / limitations 45 / platform_blocker 10 / negative_result 10 / superseded 9 / blocked_by_platform 1；9 条 superseded 是已被后续复验任务取代的历史尝试，不再算未解阻塞），148 个任务的 `deliverables/{technical_summary.pdf,paper.pdf}` **全部存在**。
- 应用与库：本地 **5.12.22**（`versions/5.12.22-dada98dac812`，Setup 404,415,653 B / sha `8db41991…`，zip sha `8e3855bf…`）+ 库 **main-v2.6.14**（1190 descriptors）；本地 `build_id = 03284c8f8f3dc13be30145b83df7822b84e2f3cf62514e7c63dd291a35f6f271`（app `787a9af8…` / bundle `bc6e32cb…` / catalog `55ede33b…`）。**FIX-080** 修好了身份根不一致：`operon/remote/provision.py::application_root()` 改为向上找「含 `library/registry.json` 且含 `runtime/`」的版本目录，不再回退 site-packages；远端 `operon_remote_install(force=true)` 首次越过 `build_changed` 并在远端安装同一 build_id 的 5.12.22 + main-v2.6.14（远端日志 `Successfully installed operon-studio-5.12.22`，随后进入依赖/环境阶段）。
- 修复累计 **FIX-001…080**，全部带 pytest 回归（FIX-079 3 passed、FIX-080 2 passed，最近一次全量 160 passed / 2 skipped）。
- 硬规定：真实发布文件 + 原生格式（m05468/m05472）；禁 ssh 写与临时手段（m09531）；node 交用户自装（m09532）；ssh 只读（m09709）；用户提示词不含平台描述（m08545）；覆盖要穷尽下载（m13602）。
- 下一步：① 远端已 5.12.22（build `03284c8f…`、`operon_remote_ensure` connected、库 main-v2.6.14/1190），完成 `operon_remote_library_sync` 复核；② 矩阵已入 T117（119 行）、账本 148 receipts/1181 entries/1087 operators/94 readers、`receipt-index.json` 已归一；③ 只剩环境类限制（Plink2 `.pvar.zst`、Parquet/CRAM 等）与文档收尾；④ 等用户叫停。

## 10. 资源与调度

- `max_parallel_tasks`：56 核机器 6–8；GPU 任务串行（node80 单张 3090），CPU 任务可并行 2–3 个任务。
- 远端历史 `queued` 会吃预算，lead 负责清理；子智能体不碰。
- ColabFold 本地库缺 `colabfold_envdb_202108`（12/13 资源），MSA 走服务端 `https://api.colabfold.com`。

---

### 11.0 访问纪律（2026-11-30 用户令）

- **主控（lead）只做四件事：改代码、打包、安装、链接 MCP。** 一切平台动作（validate 之外的提交、轮询、取消、上传、下载、环境/依赖安装）都必须下发给子智能体。
- 子智能体与主控都**禁止直接 ssh/scp**。
- **ssh 只授权只读（2026-12-03 用户令）**：主控仅可用 ssh 做只读诊断（`ps`/`ls`/`cat`/`grep`/`stat`/`python -c` 读取等），**严禁**经 ssh/scp 上传、下载、改文件、杀进程、装库、改 `server.json` 或任何写操作；一切安装、升级、同步、环境准备必须走产品内正规通道（MCP/CLI/桌面服务）。
- 图里的 `"kind":"ssh"` 是**路由字段**，不是让你去连 ssh；source 的 `location` 还必须带 `profile_id`，否则报 `Choose a server connection`。

### 11.1 派工纪律（2026-11-30 用户令 m09170）

主控（lead）只允许做四件事：**改代码、打包、安装、链接 MCP**。除此之外的一切平台操作都必须交给全新隔离子智能体执行：

- 禁止主控自行 `operon_submit` / `operon_cancel` / `operon_upload_file` / 轮询作业 / 下载产物 / `operon_remote_install` / `operon_environments_prepare`（这些都属于“平台相关的事”）。
- 资源依赖安装（environments prepare、resource download、library install）同样只能由子智能体发起。
- 子智能体与主控都**禁止直接 ssh/scp**；主控的 ssh 仅限**只读诊断**（2026-12-03 用户令），不得借 ssh/scp 做任何写操作或替代平台通道。
- 每个任务派一个全新 agent，指令里写清：科学目标、真实数据、验收判据、`max_parallel_tasks: 2`、不写 `node`、一次只投 1 个作业、失败原文必留、产物路径与回执 JSON 格式。
- 主控的角色是：读回执 → 出 PDF → 更新账本/提示词 → 决定下一步派工。


### 11.2 正确性与预期（2026-11-30 用户令 m09479）

“完美”再加三条硬指标：

1. **算子实现必须与经典实现完全一致**。凡 headline 数字不是直接来自算子输出（是我们自己
   后处理算出来的），必须用独立实现复算一遍并把命令写进 `evidence/`；凡算子与教科书/官方
   实现不一致的，必须判定是“算子缺陷”还是“算法限制”，分别记入 receipt 的
   `operator_defects` / `algorithm_limits`，不得含糊。已修案例见
   `docs/coverage/audit_corrections.md`（T02 肽编号 off-by-one、T10 指标语义、T05 表文件错配）。
2. **任务必须由子智能体独立通过 MCP 完成**。主控不得代跑提交/轮询/下载；子智能体要能用
   `mcp__operon__*` 或 `tmp/opmcp.py`/`tmp/submit_connected.py` 独立走完
   建图→validate→submit→poll→收产物。收到回执要能看出每一步的 job_id。
3. **结果必须符合预期**。每个任务在报告里写清“预期是什么、实测是什么、差在哪”：
   符合则给出与文献/物理常识的对照；不符合则必须解释是真实负结果（数据/生物学如此）
   还是实现缺陷（要修）。禁止把实现缺陷写成“新颖发现”。

## 12. 踩坑与资源（实证）

### 12.1 资源与线程坑（2026-11-30 实证）

- 远端 slurm 节点当前 `gpus: 0`（`operon_nodes(profile)` 四个节点全部 0 卡），作业 `allocation` 是 `{"cpu_threads":1,"gpu_count":0}`。
- `platform:"auto"` 落到 CPU 分支后，`_openmm_platforms.select_platform` 用 `count = threads or _admitted_cpus()`，而 `_admitted_cpus()` 读 `OPERON_CPU_LIMIT=1` ⇒ **不显式写 `threads` 就是单线程 MD**，几十分钟停在 0 步。
- 结论：MD/CPU 重负载图必须显式 `"threads": 12`（或与 `max_parallel_tasks` 匹配的线程数），并在提交前用 `operon_nodes` 确认是否有 GPU；`device:"cuda"` 在没有卡的节点上会失败或极慢。
- `operon_environments`（不带 profile）报的是**本机** manifest_only 状态，判断远端环境必须带 profile 或不看它。
### 12.3 身份漂移与安装空转（2026-12-01 实证）

- `library/registry.json` 会被周期性重写（bundled seed 合并），任一时刻改变 `descriptors[].code_sha` / bundle，就改变 build identity → 共享池 `coordinator_recovered`，正在上传的大作业被判 lost。
- 后果：`operon_remote_ensure` 在三态间轮换——`此服务器正在连接或准备环境。` / `未找到服务端安装登记。` / `服务端代码或算子库与桌面端不一致；请安装 / 升级服务端后再连接。`；`library_check` 给出 `local_revision` ≠ `remote_revision`；`operon/remote/client.py:139` 抛 `stale_build`。
- `operon_remote_install {force:true}` 若只回读旧登记（日志停在「正在连接 SSH」、返回 `app_dir` 未变），说明部署线程没真正上传——需在桌面端 GUI「服务器」面板重装，或重启 app 后再试。
- 恢复套路（按代价从低到高）：`operon_remote_disconnect` + `ensure`；`operon_remote_pool_stop{force:true}`；重钉 `code_sha` 后重启 app；`operon_remote_install{force:true}`；最后一招才是 GUI 重装。
- 任务收尾口径：平台阻塞 ≠ 科学结论。按 `complete_with_platform_blocker` 定稿，receipt 里原样保留三态原文、`library_check` 两串 revision、失败作业 id；科学数字来自独立实现并写清 engine 探针与独立实现的逐项对照。

### 12.2 MCP / 引擎踩坑（实证）

- `operon_jobs` 无参返回每个作业的完整 graph（单次 8.6 MB），查状态一律用 `operon_jobs_many` 或 `tmp/jobstat.py`。
- `tmp/opmcp.py` 每次调用是**新 MCP 进程**，`operon_remote_ensure` 的连接不跨进程保留；提交必须用 `tmp/submit_connected.py`（同进程 ensure → submit），否则 plan 退回本机并报 `… pinned implementation is unavailable`。
- 桌面端重启会把 `library/registry.json` 的 1189 个 `code_sha` 重置回安装态；若改过算子代码，必须把 `descriptors[].code_sha`/`packages[].code_sha` 改回实时树哈希（`operon_sdk.declarations.code_hash`）后再重启，否则报 `pinned implementation is unavailable` 与远端 `服务端代码或算子库与桌面端不一致`。
- 池报 `PoolClientError: Finish tasks and close workspace clients before changing its application…` 时，用 `operon_pool_stop {"force": true}` 清池后再提交（会取消池内任务，先确认没有必须保留的作业）。
- `operon_submit` 返回 `Submission was interrupted; inspect jobs before using a new request_id` 时，**先查 `results/req-*/`**：服务端往往已经建好作业，换 request_id 会重复计算。
- 不要 `cat`/`print` 大型 `scores.json`、PAE 矩阵、`operon_remote_status`（约 530 KB），按需取字段或只看 `ptm/iptm/plddt/max_pae`。
- 远端 `.studio/jobs/<req>/` 只放调度记录（`console.log`、`task.yaml`、`job.json`），真正产物在本地 `results/req-*/results/artifacts/`；判断进度读 `console.log` 的 `[i/N] <op> done in <s>` 行，`job.json` 的 progress 可能滞后数十分钟。

### 12.4 共享池 coordinator 与远端库树同步（2026-12-01 07:30 实证）

- 症状：所有提交 1 s 内失败，报 `PoolClientError: RuntimeError: Another coordinator already owns this admission domain`；远端 `managed-pool/pool.log` 反复出现 `pool_service.py:300 self.admission.claim_coordinator(...)` → `src/web/admission.py:205`。
- 根因：`~/.operon/admission/master/resources.json` 的 `coordinator.owner` 残留旧 `(pid, service_id, host)`；`claim_coordinator()` 在锁内比对这三项，不等即抛。**杀进程不解决**，必须清字段后再起池。
- 恢复步骤（远端）：①`pkill -9 -f "operon.managed_pool"`；②备份并清空 `resources.json` 的 `coordinator`/`clients`/`reservations`（保留 `capacity_bytes` 等）；③用 `<env>/bin/python -m operon.managed_pool --root …/master/managed-pool --admission …/master --workspace … --code-root …/code-<sha>` 手工起池；④`operon_remote_disconnect` + `ensure`；⑤`operon_pool_status` 确认 `version` 与 `active_leases`。
- 库树对齐：`library/seed` 两边必须**逐位一致**（本地参照 4158 文件 / sha `79a79c5d…`）。远端曾 4177 文件（多 `__pycache__/*.pyc`）再降到 4135 → `tar czf D:/tmp/seed_local.tgz -C library seed` + `scp` 覆盖，保留一份 `library/seed.bak-*` 即可。
- `server.json` 的 `build.environment.platform` 可能是 `win32`（本地算）而运行时是 `linux`；`matches()` 只比 `build_id`、`application.source_sha256`、`library.bundle_sha256`，platform 差异不影响判定，**不要**拿它解释 `stale_build`。
- `ensure` 报 `stale_build` 时先看 `operon_remote_status` 的 `info.build.matches`：若 `connected: true` 且 `matches: true`，ensure 是残留错误，直接提交（以 job 是否进入 `preparing/uploading` 为准）。

## 13. 我犯过的错（开工前必读；每条都有实证）

> 这一章是上一轮 32 个任务里**我自己**犯过并已复现的错误。写在这里不是为了记录，而是为了让下一轮不再犯。
> 读法：先看“错误做法 → 现象/报错原文”，再看“正确做法”。报错原文可以直接 grep 日志。

### 13.0 最硬的三条规则（先记住这三条）

1. **平台任务必须由全新隔离子智能体经 MCP 完成。** 主控（也就是读这份提示词的人）**不得**自己调用任何提交/轮询/上传/下载/取消/装环境的 MCP 工具。主控只做：读代码、改代码、打包、安装本地 app、修 registry pin、把 MCP 链到会话、写提示词/账本/审计文档、ssh 只读排错（不得写）。
2. **主控禁止调用的工具清单（硬约束）**：`operon_submit`、`operon_submit_many`、`operon_job`、`operon_jobs`、`operon_jobs_many`、`operon_cancel`、`operon_upload_file`、`operon_download_*`、`operon_workflow_prepare_environment`、`operon_environments_prepare`、`operon_remote_install`、`operon_remote_library_*`、`operon_pool_stop`、`operon_run`、`operon_validate`（validate 也是画图-提交回路的一部分，交给子智能体）。
   主控**允许**的只读诊断：`operon_status`、`operon_version`、`operon_guide`、`operon_operator_search`、`operon_operator_describe`、`operon_pool_status`、`operon_remote_status`、`operon_environments`。
3. **子智能体绝对禁止 ssh / scp / sftp。** 主控也只在“排错”时用 ssh，且不得用 ssh 提交或搬运作业输入（图里写 `"kind":"ssh"` 只是路由字段，source 用 `location.kind="local"` 时引擎会自动上传）。

### 13.1 图与算子契约（踩一次就浪费半小时）

| # | 错误做法 | 现象 / 报错原文 | 正确做法 |
|---|---|---|---|
| 1 | `runtime.execution` 里写 `"node":"node80"` | 报 `selected environment is unavailable.`，失败列表还是空的（走 manual 分支） | 只写 `{"kind":"ssh","profile_id":"93d9ed000f3349f3a3496f0d712ca29a","max_parallel_tasks":2}`；工作区里 259 个图已批量删过 `node` |
| 2 | 节点用 `"type"` 而不是 `"kind"` | `nodes.0.kind Field required` / `nodes.0.type Extra inputs are not permitted` | 节点键固定为 `kind` |
| 3 | 两个同算子节点都不写 `params.output` | `输出名称 '' 重复或为空，请为它设置独立名称。` | 每个子图/多实例算子给唯一 `output`（如 `tm_<tag>_msa`） |
| 4 | 给 `export_results` 加 `output` 或别的键 | `输出名称 'stats_gpcr' 重复或为空` | `export_results` 的 `params` 只能有 `format/filename/include_labels` |
| 5 | 把 `correlation` 的 1-D 结果导成 CSV | `CSV/TSV requires two dimensions; use NPY or reshape explicitly` | 1-D 只导 `format:"npy"` |
| 6 | `StockholmReader` 直接接 `msa_trim` | `输入输出契约不兼容：缺少 info.representation` | `.sto` 先 1:1 转 aligned FASTA 再喂 MSA 算子（StockholmReader 另出 csv 作 reader 证据） |
| 7 | `msa_trim` 的输出（数值码）直接喂 `phylo_*` | `phylo_distance_matrix: fewer than three comparable columns` | phylo 家族只吃 letter 字符串；用 `FastaReader(alphabet=protein)` 那条链 |
| 8 | 把 `MmcifReader` 的结构喂 `structure_tm_score` | CA 找不到（mmCIF 原生列名 `label_atom_id`/`label_asym_id`） | 该算子用 `PdbReader`；或先转 PDB |
| 9 | `structure_tm_score` 的 `reference_path` 写成远端不存在的路径 | `AssertionError: ('R', 339) is not in pdb file!` 或直接找不到文件 | 参考结构必须**已经**在远端绝对路径（参数路径不走 staging），先把文件放到远端 |
| 10 | 把 11 条序列喂单序列契约算子 | `<op>: expected exactly one sequence, got 11` | `net_charge/cysteine_pairing/aggregation/beta/hydrophobic_moment/disorder/liability/transmembrane_topology/rna_accessibility` 都是一条序列一个作业 |
| 11 | `sc_cluster_profile` / `sc_rank_genes` / `sc_marker_specificity` 不写 `input_count` | `连线端口不存在。` | 这些 2 输入算子必须写 `"input_count": 2` |
| 12 | `base_dir` 写相对路径或任务名 | `ssh workflow requires base_dir to be an absolute local task path; got 'T29-sequence-features'` | `base_dir` 用本地绝对路径 `D:/Operon Studio/Operon/workspace/<TASK>` |
| 13 | 边只写 `sourceHandle:"out"` | 变参算子连带失败 | 单输出用 `"out"`，多输出/变参用 `"out-0"`、`"out-1"`…；target 用 `"in-0"`、`"in-1"` |
| 14 | 用 `operon_validate` 连发很多图 | 大文件上传占满 MCP，后续 validate 直接 `timed out` | 一次性验一张；提交与上传都交给子智能体 |

### 13.2 数据与科学口径（错一次结论就废）

| # | 错误做法 | 现象 / 证据 | 正确做法 |
|---|---|---|---|
| 15 | 把 raw 10x 矩阵直接 `normalize(cpm)` | `89 sample(s) have zero total count ...`（TC1）/ `530 sample(s)`（TE1） | 先 `qc_metrics → filter_by(total_counts > 0)`，坐标表用**同一规则**过滤并逐位比对行标签 |
| 16 | 把探针级表当基因级结果 | T05 两张“基因级”表实为 13,101 行探针级 | 用引擎重新导 12,502 行基因级（`Q<0.05 6,431 / |logFC|>1 456`），表里的每一行都要能回溯到导出文件 |
| 17 | 拿 chr22 前 2 Mb 当核酸序列 | 2,000,000 个纯 N（`non_N_bases 0`）；`sequence_gc_profile: the input holds no nucleotide sequence` | 前端是 assembly gap；核酸测试改用真实 CDS（去 gap 的 `.phy`/FASTA） |
| 18 | GSE10072 已经是 log2 还再 `log_transform` | logFC 被压成接近 0 | 先看数值范围（4.5–11.8 已是 log2）；线性数据才做 log |
| 19 | `ClsReader` 用样本名当类号 | `CLS reader: sample 1 class index 'ALL' is not an integer` | ClsReader 只认整数类号且按位置命名样本；GCT 表头样本名对不上时另建 groups 表 |
| 20 | 融合体肽编号 `res-1+pep_off` | T02 13 行界面指标整体 off-by-one | 编号换算只用一次；改完必须与独立脚本逐位对齐 |
| 21 | 把“计数相对偏差”讲成“集合不相交” | T10 `mztab_agreement_rel_dev = 0.0` 被我误读 | 该指标是计数相对偏差；交集/并集要另算（那次实际 Jaccard 1.0） |
| 22 | 用“主链原子 ≤4.5 Å ≥10 对”筛 RFdiffusion 骨架 | 天然 GLP-1 复合物主链只有 3 对 → 判据天然不可达 | 换 `CA≤8 Å 对≥10 且热点≥2` 的标定口径，并把天然对照写进报告 |
| 23 | 把“几何可行”当成“可折叠/可激动” | T02 route1：设计模型避撞 4.72 Å，但同序列 AF2 折叠肽位姿 7.19 Å | 只有折叠/实验证据才能改结论；几何只写“几何可行” |

### 13.3 平台与运维（会连带毁掉长作业）

| # | 错误做法 | 现象 / 报错原文 | 正确做法 |
|---|---|---|---|
| 24 | 用 `pkill` 清 worker | 误杀正在跑的 T01/T02 MD 与 T28 的 9,174 分子作业 | 先看 `.studio/jobs/<req>/console.log`；要腾资源先 `operon_cancel`（由子智能体做） |
| 25 | 手改 `~/.operon/admission/master/resources.json` 把 `clients` 写成 `[]` | `PoolClientError: AttributeError: 'list' object has no attribute 'items'` | `clients`/`reservations` 必须是 **dict**；`coordinator` 必须置 null 或整键删除 |
| 26 | 直接 `rm` 远端 `server.json` | `未找到服务端安装登记。请先选择“安装 / 升级服务端”…` | 先备份再改；删了就要用 `operon_remote_install{force:true}` 重建登记 |
| 27 | 以为 `operon_remote_install` 会对齐身份 | 只回读旧登记（`skipped: shared pool is running`），build 不变 | 顺序是：停池 → `remote_install{force:true}` → 轮询到 `running:false, error:""` → `remote_disconnect` → `remote_ensure` |
| 28 | 长时间跑的平台作业期间重启本地 app | T28 g1 跑到 7/7 被判 failed：`本地服务重启，之前的任务未完成。` | 有长作业在跑时不要重启 app；重启前先确认没有 running job |
| 29 | 忽略 registry 周期性重写 | 全平台 `pinned implementation is unavailable`；`operon_remote_ensure` 报 `服务端代码或算子库与桌面端不一致` | 用 `operon_sdk.declarations.code_hash` 重算后写回 `descriptors[].code_sha` + `packages[].code_sha`（`repinned 1196`），改完立刻复核是否被回滚 |
| 30 | 手工 `python -m operon.remote.server --serve` | 与 app 安装器协议不匹配，`ensure` 一直“正在连接或准备环境” | 远端服务只由 app 的 install 流程拉起；手工进程要 `pkill` 掉 |
| 31 | 无参调 `operon_jobs` | 返回 8.6 MB（全图），MCP 直接卡死 | 用 `operon_jobs_many {"job_ids":[...]}`，或读远端 `job.json`/`console.log` |
| 32 | 用 `job.json` 的 progress 判进度 | 停在 `preparing 0/N` 数十分钟，其实早已在跑 | 读 `.studio/jobs/<req>/console.log` 的 `[i/N] <op> done in <s>` 行 |
| 33 | 以为 `tmp/opmcp.py` 的连接能复用 | 每次调用都是新进程，`ensure` 与 `submit` 不在同一会话 | 用 `tmp/submit_connected.py`（ensure 后台 60 s 超时后换新 client） |
| 34 | `operon_remote_pool_stop{force:true}` 不看有没有活跃作业 | 会把池内正在跑的作业一起取消 | 先 `operon_pool_status` 看 `active_leases`/`active_count`；确认空闲再 force |
| 35 | `operon_environments` 不带 profile | 只报本机 manifest_only，全部 missing，误判“环境不可用” | 远端环境用 `operon_workflow_prepare_environment` 的 readiness 判；本机只作参考 |

### 13.3b 文件传输纪律（2026-12-01 审计后新增，硬规则）

- **错误做法**：平台下载工具一时不可用，就写 `scp`/`ssh ... tar cf - | tar xf -` 把远端 `results/` 拷回本地；或把结果目录手工 `cp` 成 `req-*` 镜像。被审计出 3 处真实绕过（T01 `work/pull_job.py` 28 个目录、T03 `work/sync_job.sh` 17 个目录、T17 报告里记录的 `scp t17_*.csv`），另有 T05/T07-1kGP 各 1 个手工镜像目录。
- **为什么必须禁止**：这些目录没有 `job.json`，无法证明任何一步真的在平台上跑过；一旦其中某个数字进了报告，整份结论就失去可追溯性。用户明确要求“检查有没有用 ssh 跳过平台，且被跳过的操作有没有未修复的错误”。
- **正确做法**：产物只经 `operon_download_result` / `operon_download_results` / `operon_download_report` / `operon_artifacts` / `operon_artifact_table` / `operon_job_figure` 取回。工具不可用时：把失败原文写进 receipt，任务停在 `blocked_by_platform`，等平台恢复后补跑——**不允许**用 shell 传输当替代通道。`ssh` 仅可用于诊断平台故障，诊断输出必须标注“诊断用，不是结果来源”。
- **已建立的证据格式**：受影响任务写 `results/PROVENANCE.json`（每个非平台目录的来源、验证方式、是否被 headline 引用），并在 `deliverables/receipt.json` 里加 `access_audit` 块（`bypass` / `dirs` / `headline_affected` / `verification` / `fixed`）。审计总表在 `docs/coverage/platform_access_audit.md`。
- **判定口径**：`results/req-*/job.json` 与 `graphs/*.json` 里的 `ssh` 是合法路由字段（`{"kind":"ssh","profile_id":...}`），不是绕过；`runtime.execution.kind="local"` 的探针图可以存在，但必须在 `graph_manifest` 里标 `status: draft` 且不得被 `evidence/`、`deliverables/` 引用。

### 13.4 流程、交付与账本

| # | 错误做法 | 现象 / 后果 | 正确做法 |
|---|---|---|---|
| 36 | 主控自己 submit / poll / 下载（m09170 之前） | 违反分工；用户明确要求平台动全部下放子智能体 | 见 §13.0 第 2 条工具清单 |
| 37 | 子智能体用 ssh/scp 搬输入 | t18/t23 早期出现过；违反 m08324 | 图里的 source 用 `location.kind="local"`，引擎会自动上传；receipt 里如实记录是否用过 ssh |
| 38 | 把 code-hash/部署不一致报成 `blocked` | 用户 m01052 明确：部署方式造成的环境问题不算 blocked | 归 `environment`，修好后重跑；只有真实数据异常/软件缺陷才 blocked |
| 39 | 技术报告写内心旁白（“三点判读”“诚实清单”） | 用户 m05325：“不要把你的内心PS写上去” | 只写 目标/数据/方法/结果/结论；篇幅 2–5 页 |
| 40 | 长江杯摘要里写“局限” | 用户 m07592：“不要写局限” | `D:\长江杯\{T01-IL7Ra,T02-GLP1R}\` 只放 `sequences.csv` + `technical_summary.pdf`，只讲序列来源与全长结果 |
| 41 | `coverage.json` 的 `not_executed` 用 `{"op": ...}` | 审计脚本把未执行也算成已覆盖（虚增） | 写 `{"id": "...", "status": "not_executed"}`；`executed` 才用 `"op"` |
| 42 | `status` 长期停在 `planned`/`running` | 账本无法区分完成与进行中 | 收尾必须是 `complete` / `complete_with_limitations` / `complete_with_negative_result` / `complete_with_platform_blocker` / `blocked_by_platform` 之一 |
| 43 | 报告数字与表/图来源不一致 | T05 用探针级表冒充基因级 | 每个 headline 数字都要能指到 `results/req-*/artifacts/exports/...` 的具体文件 |
| 44 | 用玩具/合成数据凑覆盖 | 违反“真实数据真实任务” | 每个输入必须在 `datasets.json` 里有 URL/bytes/md5/license，且能被 `curl -I` 或本地 `md5sum` 复核 |
| 45 | 改判据让结果“通过” | 用户多次强调不要改判据 | 判据写进 `acceptance.md` 后只允许“如实判 fail 并给机制” |
| 46 | 只报“失败了很多”不分类 | 用户问过“怎么还是那么多失败” | 失败要按 契约/数据/环境/资源/算子缺陷/上游 六类归因，并给 verbatim 原文 |

### 13.5 已知算子缺陷清单（截至 2026-12-01，遇到时按“先判缺陷再判限制”）

已用最小反例或双实现对照证实的**真实缺陷**（不是算法限制，也不是数据问题）：

1. **`tree_robinson_foulds`**：分子用 rooted clade 计数（n−2）、分母用 unrooted `max_rf = 2(n−3)`；且归一化 RF 随根位置变化（同一未根化树换根仍报 rf=11 / nRF=0.098，真实 UF=0）。最小复现：把同一棵 NJ 树的 newick 重新定根后再跑一次，比较两次 nRF。
2. **`tree_quartet_support`**：LCA 查找返回根节点，使 `da=db=0`，恒定判 topology 0。最小反例：`((A:1,C:1):1,(B:1,D:1):1);` 期望支持度 1，实测 0。
3. **`sequence_tm_segments`**：只合并“连续超阈值”窗口，单个低窗口就把同一螺旋拆成两段重叠区间。GLP-1R 报 10 段、去重 6 段，生物学应为 7 段；参数扫描 window 17 / thr 1.6 才能恢复 7 段。
4. **`variant_impact_summary`**：对没有注释列的 VCF 静默输出 100% intergenic，不报错（应显式拒绝或返回 not_applicable）。
5. **`peak_summit_offset`**：硬编码 `numeric_column(form, field_dim, "peak", ...)`（`peak_summit_offset.py:89-93`），无法指定 summit 列；交付 CSV 的 `peak` 列是字符串 id 时会被标签编码成小整数，于是报 `n_summit_valid 566` / `mean_offset 283.69` 而不是 10,131 / 265.24，状态仍是 complete。
6. **`peak_nearest_gene`**：只用 4 个 bisect 邻点找最近基因（`peak_nearest_gene.py:281-284`）；6,332/10,131 行偏差 >2 bp，最大超射 124,198 bp，531 个严格位于基因内部的峰被报成“基因外”。

两处**判定为口径差异、不是缺陷**：`rdkit_tautomer` 15/9,174 与 `rdkit_conformer_cluster` 2/6（RDKit 版本规则集差异、ETKDG 随机播种跨版本不可位级复现，工具链需记录 `rdkit` 版本）。

一处**环境缺陷**（不是算子）：远端 build 会把 CSV/TSV 数值窄化成 float32（本地 `compact_numeric` 已修）；遇到 `…e-07` 量级的系统性偏差，先查这一条再怀疑算子。

写法要求：新对话发现新缺陷时，在 §13.5 追加“算子名 + 机制 + 最小反例 + 实测 vs 期望数字”，同时写进该任务的 `deliverables/receipt.json` 与 `docs/coverage/correctness_matrix.md`。

## 14. 下一阶段：算子覆盖测试（真实数据、真实任务）

### 14.1 目标与判定

- 现状（上一轮结束）：operators **325/1079**、readers **32/110**、任务数 30；`docs/coverage/gaps.json` 里还剩约 790 个算子未覆盖。
- 每个“簇”建**一个任务目录**（`<TASK>/README.md`、`acceptance.md`、`datasets.json`、`coverage.json`、`graphs/`、`results/`、`tables/`、`figures/`、`evidence/report.md`、`deliverables/`）。
- 一簇至少覆盖 10 个算子；每簇必须有 **≥1 个“经典实现”对照**（Biopython / RDKit / PLINK / MACS2 / sklearn / numpy 手写 …），把容差写进 `acceptance.md`。
- 结项判定四条：①全部作业 complete 且失败有原文与归因；②每个算子至少一次真实数据调用；③headline 数字有独立复算（`tables/*crosscheck*.csv`）；④负结果/缺陷/算法限制三者分清。

### 14.2 推荐簇与数据源（按“CPU 可跑 + 数据好拿 + 有经典对照”排序）

| 顺序 | 簇（算子前缀） | 约数 | 建议真实数据 | 经典对照 |
|---|---|---|---|---|
| 1 | `rdkit_*` + `ligand_*` | 30 | QM9 SMILES（已用）+ MK1/STI SDF | RDKit 本体（同一库，改比“是否与文档一致”） |
| 2 | `sequence_*` | 31 | T29 已验证：`proteins.faa` + 真实 CDS `.phy` | Biopython ProtParam / 手写六读框 |
| 3 | `vcf_*` + `genotype_*` | ~20 | 1000G chr22 VCF（T07-1kGP 已有） | PLINK2 `--freq/--pca/--clump` |
| 4 | `tree_*` + `phylo_*` | ~15 | T04 的 Pfam seed 比对 | Biopython `Phylo`/ETE、RF 距离手算 |
| 5 | `peak_*` + `genome_*` | ~24 | ENCODE K562 small BAM / narrowPeak（先 `curl -I` 验证） | MACS2 输出、bedtools `intersect` |
| 6 | `ml_*` | ~5 | 同一份 T21 特征表 | scikit-learn 直接对照 |
| 7 | `sc_*` 剩余 + `spatial` 剩余 | ~5 | PBMC 3k / 10k（已有） | Scanpy 口径（HVG/leiden/UMAP） |
| 8 | `protein_*` + `interface_*` | ~16 | 1UBQ/3DI3 结构（已有） | DSSP、freesasa、Biopython |
| 9 | `esm_*` + `esm3_*` + `proteinmpnn_*` | ~54 | 小蛋白集（≤50 条） | 逐条比对官方脚本输出；**GPU 串行** |
| 10 | `structure_*` 剩余 | ~70 | 1UBQ/1L2Y/3DI3（已有） | 需先修 mmCIF 列名/GPU 依赖，按可行性挑 |
| 11 | 小簇合并（antibody/codon/epidemic/genotype/…） | ~30 | 各簇各找 1 组真实数据 | 按其领域标准工具 |

### 14.3 每个任务的固定动作

1. 写 `README.md`（科学问题 + 数据表 + 计划图）、`acceptance.md`（A 执行/B 正确性/C 科学/D 交付，每条可判真假）、`datasets.json`（URL/bytes/md5/license）、`coverage.json`（`status: planned`）。
2. 派**全新隔离子智能体**（模板见 §5），brief 里写死：MCP-only、禁 ssh、图契约、失败原文入 receipt、双实现对照容差、`not_executed` 写法、终态 status。
3. 子智能体建图 → validate → submit → 轮询（读 `console.log`）→ 收产物 → 写 `results/MANIFEST.md`、`graphs/graph_manifest.json`、`evidence/report.md`、`deliverables/{technical_summary.md,paper.md,receipt.json}`。
4. 主控只做：审 `receipt.json` 与 `report.md` 是否自洽、跑 `tmp/build_pdfs.py` + `office_convert` 出双 PDF、更新 `docs/coverage/{gaps.json,coverage_matrix.md,PLAN.md}`、`docs/coverage/correctness_matrix.md`、主提示词 §9。
5. 账本刷新命令：`python tmp/collect_receipts.py` → `cp` 到 repo `docs/ops-sop/_generated/verified_usage.json` → `python tools/coverage_audit.py`；数字写进 `PLAN.md` 与 §9。

### 14.4 新对话的起步检查清单（照做，不要跳）

1. `operon_status` → `connected` 与 `version`；`operon_remote_status` → `build.matches`/`library_matches` 是否 true。
2. `operon_pool_status` → `active_leases` 是否为 0（有残留就先排查，不要直接 force）。
3. `python tools/coverage_audit.py` → 记下 operators/readers 两个数。
4. 读 `docs/coverage/gaps.json` 的前缀分布，选簇。
5. 读 `docs/coverage/correctness_matrix.md`，把 `pending` 的行列入下一批。
6. 确认没有上次残留的 running job（`operon_jobs_many` 用小批量查）。
7. 建任务目录 → 写四份脚手架 → 派新子智能体。

### 14.5 禁止清单（新对话同样适用）

- 不用合成/玩具数据凑覆盖；不把 `not_executed` 记成已执行；不改判据；不把环境问题记成 `blocked`；不让主控代跑平台动作；不在长作业期间重启 app；不用 `pkill` 清 worker；不手改 `resources.json` 的 `clients` 结构。

---

## 15. 新对话开工清单（按顺序做完再派工）

1. 读本文件 §13（46 条踩坑）与 §14（覆盖路线）；删掉任何“凭记忆”的参数。
2. 只读自检：`operon_status` → `operon_pool_status` → `operon_remote_status` → `python tools/coverage_audit.py`（在仓库根）。三者任一不健康，先按 §13.3 修（重启 app / `remote_disconnect`+`ensure` / 清 admission state 后手工起池），**修复动作也由子智能体经 MCP 或由主控按 §11.0 的允许范围执行**。
3. 收残留：`workspace/<T>/results/req-*/job.json` 里非 `complete` 的作业，逐个判定“收卷/重投/写失败原文”，不留悬挂。
4. 选簇：按 §14.2 顺序；每簇一个全新任务目录 `T<NN>-<slug>/`，先写 `README.md`（科学问题+判据）、`acceptance.md`、`datasets.json`（url/bytes/md5）、`coverage.json`（planned）。
5. 派全新隔离子智能体：只给它数据、科学问题、SOP 与约束；路线由它自己设计；主控**不提交、不轮询、不安装**。
6. 收卷后：审 `receipt.json`/`report.md` 自洽 → `tmp/build_pdfs.py` + `office_convert` 出双 PDF → 更新 `PLAN.md`/`coverage_matrix.md`/`correctness_matrix.md`/`WORKSPACE-INDEX.md`/本文件 §9 → 刷新账本。
7. 每批结束后把新增缺陷（若有）追加到 §13，并重跑 `coverage_audit` 记录数字。

## 9 附：收卷批次索引

- 已收卷：T35–T104（统计 43、结构/序列 20、组学 25、ML 12、资源/表类 10、reader 批次 13），逐行证据见 `docs/coverage/correctness_matrix.md`。
- 当前数值以本文件上一节「## 9. 当前状态」为准。
