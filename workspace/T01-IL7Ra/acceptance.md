# T01 IL-7Rα 的 de novo minibinder：设计-验证闭环 验收标准（本任务专用）

> 主智能体提示词只给指引；真正判定本任务是否完成，用本文件与同目录 `route.json`。路由是**固定**的：reader、算子、参数、输入文件、断言都不得替换、删减或换数据；任一步做不到就记 blocked 并贴原始错误，不许换数据集或算子绕过去。

## 0. 数据门槛
- 输入必须来自 `datasets.json` 列出的真实数据源，由 `python fetch_data.py` 下载到 `input/`；禁止合成、随机或占位数据。
- 本任务路由只读下列文件，文件名必须逐字一致：

| 文件 | reader |
| --- | --- |
| `3DI3.cif` | `MmcifReader` |

- `input/` 里每个被路由引用的文件都要能被对应 reader 打开；打开失败贴原文错误。
- 记录下载后文件大小；与 `datasets.json` 声明的量级不符时在报告里写明原因。

## 1. 固定线路（不得改动）

1. 读入 `3DI3.cif` → `MmcifReader` → 变量 `complex_cif`（文件必须来自 `input/`，不得替换）
2. `structure_extract_chain` 输入 `complex_cif`，参数 `{"chain": "B"}`，输出 `target`；断言：target 为 B 链 21–213 的蛋白坐标，原子数 1400–1700
3. `rfdiffusion_design` 输入 `target`，参数 `{"contigs": "B21-213/0 58", "design_index": 0, "num_designs": 4}`，输出 `designs`；断言：得到 4 个 58 aa binder 骨架，且每个骨架与 target 最小原子间距 ≤ 6 Å
4. `proteinmpnn_design` 输入 `designs`，参数 `{"design_index": 1, "num_seq_per_target": 2, "sampling_temp": "0.1"}`，输出 `sequences`；断言：每个设计 2 条序列，序列长度 58
5. `colabfold_predict` 输入 `sequences`，参数 `{"model_type": "alphafold2_multimer_v3", "msa_host": "https://api.colabfold.com", "msa_mode": "mmseqs2_uniref_env", "num_models": 1, "partner_fasta": "P16871.fasta", "sequence_index": 1}`，输出 `folds`；断言：binder 与伙伴链折成异源二聚体（multimer_v3），输出含 pLDDT 与 ipTM
6. `minibinder_interface` 输入 `folds`，参数 `{"binder_chain": "A"}`，输出 `complex_interface`；断言：折叠复合物中 binder 链与非 binder 链的接触数、最小原子间距、界面埋面积
7. `minibinder_interface` 输入 `complex_cif`、`designs`，参数 `{"binder_chain": "B"}`，输出 `interface_metrics`；断言：输出界面接触数、最小原子间距、界面埋面积三列
8. `protein_instability` 输入 `sequences`，参数 `{}`，输出 `instability`；断言：每条序列一个 instability_index 与 stable 标记
9. `protein_properties` 输入 `sequences`，参数 `{}`，输出 `protein_properties`；断言：给出 GRAVY、等电点、分子量与芳香性
10. `export_results` 输入 `folds`、`sequences`、`designs`，参数 `{}`，输出 `exports`；断言：导出 4 个设计 PDB + 4 个 FASTA + 8 个折叠 PDB

允许的偏差只有两种：①同一算子的可选参数按 `route.json` 给出值使用；②某步在远端环境缺少依赖时，记为 `blocked` 并贴原始错误，等主控修复后重跑同一线路。**不得**换算子、换文件、换阈值、跳过步骤。

判定指标（必须逐条给出数值与来源 job id）：

- `design_count`：`count(designs) == 4`
- `plddt_median`：`median(plddt) >= 60.0`
- `interface_distance`：`min(interface_min_distance_angstrom) <= 6.0`
- `complex_interface_distance`：`min(complex_interface_min_distance_angstrom) <= 6.0`
- `instability`：`min(instability_index) < 45.0`

## 2. 交付门槛
图（4 张，缺一不可）：
- 设计几何：binder-靶标最小距离、Rg、端到端距离（修复前后）
- 序列复杂度与 MPNN score
- pLDDT×界面×instability 排序散点
- MD RMSD/Rg 轨迹

表（2 张）：
- 候选表（design/seq、min-distance、Rg、pLDDT、界面、GRAVY、instability）
- 缺陷对照表（坐标坍缩/MPNN 退化/单序列 vs MSA）

报告与论文：
- `evidence/report.md`：数据来源、方法、结果、限制，每个数字可追溯到 job id。
- Methods（配方与判废阈值）· Results（几何-序列-置信度三层筛选）· Discussion（单链 pLDDT 的局限）

## 3. 覆盖门槛
- 主链算子 8 个必须全部真实调用（见上表）；本任务共分配 52 个算子，其余算子可在覆盖时登记，但**不得替换主链算子**。
- 在 `coverage.json` 的 `executed` 段登记每个实际调用（算子/reader、job id、用途、成功或失败）。

## 4. 任务特异门槛
- 至少 4 条设计序列不是低复杂度同聚物（用 `sequence_complexity` 或等价指标，熵 > 2.5 bit）。
- 至少 2 条设计的 binder–靶标最小原子距离 < 6 Å（用 `interface_contact_map` 或 `analyze_contacts`）。
- 至少 1 个折叠的 pLDDT ≥ 70；若全部低于 70，报告必须给出原因（例如 MSA 缺失）。

## 5. 回报格式
1. 结论（3 句内回答科学问题）
2. 数据与方法（来源、样本量、关键参数）
3. 结果（关键数字 → 图表编号 → job id）
4. 未完成项与原因（只列真实原因）

## 6. 已知缺口（写报告时必须照抄进限制一节）
- 已知缺口：复合物折叠的两条链 MSA 由 ColabFold 服务端 MMseqs2（`msa_host`）分别生成；库内还没有把两条 AF2 原生 a3m（jackhmmer/hhblits）注入 colabfold_batch 的算子，所以复合物折叠不是 AF2 原生 MSA。单链折叠可用 `alphafold2_msa_search` 产出 a3m。
