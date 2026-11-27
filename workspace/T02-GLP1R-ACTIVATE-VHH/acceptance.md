# T02 GLP-1R 的 de novo minibinder：跨靶标可迁移性 验收标准（本任务专用）

> 主智能体提示词只给指引；真正判定本任务是否完成，用本文件与同目录 `route.json`。路由是**固定**的：reader、算子、参数、输入文件、断言都不得替换、删减或换数据；任一步做不到就记 blocked 并贴原始错误，不许换数据集或算子绕过去。

## 0. 数据门槛
- 输入必须来自 `datasets.json` 列出的真实数据源，由 `python fetch_data.py` 下载到 `input/`；禁止合成、随机或占位数据。
- 本任务路由只读下列文件，文件名必须逐字一致：

| 文件 | reader |
| --- | --- |
| `6X18.cif` | `MmcifReader` |

- `input/` 里每个被路由引用的文件都要能被对应 reader 打开；打开失败贴原文错误。
- 记录下载后文件大小；与 `datasets.json` 声明的量级不符时在报告里写明原因。

## 1. 固定线路（不得改动）

1. 读入 `6X18.cif` → `MmcifReader` → 变量 `complex_cif`（文件必须来自 `input/`，不得替换）
2. `structure_extract_chain` 输入 `complex_cif`，参数 `{"chain": "F"}`，输出 `epitope`；断言：F 链 38–138 的受体片段，原子数 780–860
3. `rfdiffusion_design` 输入 `epitope`，参数 `{"contigs": "F38-138/0 58", "design_index": 0, "num_designs": 4}`，输出 `backbones`；断言：4 个 58 aa 骨架，最小原子间距 ≤ 6 Å
4. `proteinmpnn_design` 输入 `backbones`，参数 `{"design_index": 1, "num_seq_per_target": 2, "sampling_temp": "0.1"}`，输出 `sequences`；断言：每骨架 2 条序列
5. `antibody_numbering_kabat` 输入 `sequences`，参数 `{}`，输出 `kabat`；断言：每条序列给出 Kabat 编号与 CDR1/CDR2/CDR3 区段
6. `colabfold_predict` 输入 `sequences`，参数 `{"model_type": "alphafold2_multimer_v3", "msa_host": "https://api.colabfold.com", "msa_mode": "mmseqs2_uniref_env", "num_models": 1, "partner_fasta": "P43220.fasta", "sequence_index": 1}`，输出 `folds`；断言：binder 与伙伴链折成异源二聚体（multimer_v3），输出含 pLDDT 与 ipTM
7. `minibinder_interface` 输入 `folds`，参数 `{"binder_chain": "A"}`，输出 `complex_interface`；断言：折叠复合物中 binder 链与非 binder 链的接触数、最小原子间距、界面埋面积
8. `antibody_developability` 输入 `sequences`，参数 `{}`，输出 `developability`；断言：输出聚集倾向、净电荷、疏水斑块三类指标
9. `protein_properties` 输入 `sequences`，参数 `{}`，输出 `protein_properties`；断言：给出 GRAVY、等电点、分子量与芳香性
10. `protein_instability` 输入 `sequences`，参数 `{}`，输出 `protein_instability`；断言：给出 instability index 与 stable 判定
11. `export_results` 输入 `folds`、`sequences`，参数 `{}`，输出 `exports`；断言：4 个设计 PDB + 4 个 FASTA + 8 个折叠 PDB

允许的偏差只有两种：①同一算子的可选参数按 `route.json` 给出值使用；②某步在远端环境缺少依赖时，记为 `blocked` 并贴原始错误，等主控修复后重跑同一线路。**不得**换算子、换文件、换阈值、跳过步骤。

判定指标（必须逐条给出数值与来源 job id）：

- `vhh_length`：`all(120 <= len(seq) <= 140 for seq in sequences)`
- `cdr3_length`：`all(5 <= cdr3_len <= 20)`
- `plddt_median`：`median(plddt) >= 60.0`
- `interface_distance`：`min(interface_min_distance_angstrom) <= 6.0`
- `complex_interface_distance`：`min(complex_interface_min_distance_angstrom) <= 6.0`

## 2. 交付门槛
图（3 张，缺一不可）：
- 两靶标几何对比
- 两靶标序列复杂度对比
- 两靶标 pLDDT/界面散点

表（2 张）：
- 跨靶标候选表
- 配方参数对照表

报告与论文：
- `evidence/report.md`：数据来源、方法、结果、限制，每个数字可追溯到 job id。
- Methods（同配方）· Results（一致性）· Discussion（可迁移性）

## 3. 覆盖门槛
- 主链算子 10 个必须全部真实调用（见上表）；本任务共分配 52 个算子，其余算子可在覆盖时登记，但**不得替换主链算子**。
- 在 `coverage.json` 的 `executed` 段登记每个实际调用（算子/reader、job id、用途、成功或失败）。

## 4. 任务特异门槛
- 至少 4 条 VHH 设计通过 CDR 长度与框架检查（`antibody_cdr_length_profile`、`antibody_developability`）。
- 至少 1 个设计–GLP-1R 复合物界面距离 < 6 Å，且界面残基数 ≥ 8。
- 可开发性：每个设计都要报 aggregation-prone 位点数与净电荷。

## 5. 回报格式
1. 结论（3 句内回答科学问题）
2. 数据与方法（来源、样本量、关键参数）
3. 结果（关键数字 → 图表编号 → job id）
4. 未完成项与原因（只列真实原因）

## 6. 已知缺口（写报告时必须照抄进限制一节）
- 已知缺口：与 T01 相同，复合物折叠走 ColabFold multimer_v3 的服务端 MMseqs2 MSA（两条链各一份），不是 AF2 原生 jackhmmer/hhblits a3m；不得把该步骤改写为单序列折叠。
